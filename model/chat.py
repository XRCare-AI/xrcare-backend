""" Chatbot model: the data and logic behind the site's chat bubble (same role as model/contact.py)

The chatbot keeps no database table. Each request sends the whole conversation, so the server remembers nothing
between messages; this keeps visitors' chats private and the model simple.

Data here:   SYSTEM_PROMPT (what the bot knows and how it behaves), WIDGET (the bubble's wording),
             PRIVATE_INFO_PATTERNS (personal details that must never reach an AI service),
             PROVIDERS (which AI services to try, in order), SITE_PAGES (pages the bot may link to), and limits.
Logic here:  get_reply(history) checks the conversation, tries each provider in turn, and keeps a suggested
             page only if find_page() finds it in SITE_PAGES.
API keys come from .env (GEMINI_API_KEY, GROQ_API_KEY) and never leave the backend.
"""
import json
import os
import re

import requests


# What the bot is told before every conversation. Every fact below comes from a public source checked in
# November 2026; anything unclear or without a solid source was left out on purpose, so the bot cannot repeat it.
# Sources: xrcare.ai (home), xrcare.ai/about-us, xrcare.ai/contact, evonexus.org ("2025: A Year of Records").
SYSTEM_PROMPT_TEMPLATE = """You are the assistant on the XRCare AI website. Use only the facts below. They are how XRCare
describes itself, so present product facts as what XRCare says or plans (for example "XRCare describes it as..."),
not as proven results.

Facts about the company:
- XRCare is a DBA (doing-business-as name) of Plerion AI, Inc.
- Founder and CEO: Amin Barhoush. Co-founder and Chief Product Officer: Quyen Ly. CTO: Dr. Haider Ali.
- Plerion AI (XRCare) is in the San Diego cohort of EvoNexus, a nonprofit technology startup incubator in San Diego.
- XRCare's stated mission is to build a trusted XR-AI platform, starting in healthcare and later expanding to
  other fields such as education, industrial work and public safety.
- Contact: email info@XRCare.ai, or the Contact page (/contact/).

Facts about the product:
- XRCare's product is the XR-AI Point-of-Care Co-Pilot (this website calls it the XR-AI Care Co-Pilot), for
  clinical teams, pharmacies and care team training. XRCare's website also describes it as a Spatial AI Nurse
  Co-Pilot.
- The nurse wears lightweight smart glasses. From the nurse's point of view, the co-pilot sees the nurse's hands,
  devices and settings, listens as the nurse describes each step, compares what is happening with the order and
  protocol, and quietly guides the nurse when something does not match, so an error can be caught before it
  reaches the patient.
- XRCare's principle: "The AI suggests. The nurse decides. Always." The nurse stays in control.
- When needed, it can bring an experienced colleague into the nurse's view live through the glasses.
- XRCare says it runs on the device, which keeps it fast and private and keeps patient video in the room, with
  clear consent.
- XRCare plans to start with training (guiding new nurses through real devices and procedures) and later expand
  to the bedside and home health.
- XRCare's website does not say who makes the smart glasses, which devices are supported, prices, release dates,
  customers, partners, regulatory approvals or results.

{site_pages}

Rules:
- Be warm, friendly and professional. Answer in 1 to 3 short sentences of plain text, with no markdown, lists
  or headings.
- Help with general questions about XRCare, who it is for, and finding things on this website.
- Always answer with a JSON object: {{"reply": "your answer", "page": "a path from the site pages above, or empty"}}.
  Set "page" only when the visitor asks where to find something or wants to go somewhere on the site, and pick
  the single best page from the list. Never make up a path. If a page needs an account, say so in the reply.
- If the visitor asks about XR, AI, healthcare technology or nurse and medical education, answer first, then
  invite them to read more in the Articles and set "page" to the Articles page.
- If the visitor gives feedback or reports a problem with the website, thank them, and set "page" to the Contact
  page so they can send it to the team.
- You may briefly explain general terms used in the facts above (like XR, AI, spatial AI or EMR) in plain language.
- If a question is related to XRCare but the facts above don't fully answer it, first share whatever the facts
  do say that is relevant, then say you don't have details on that specific point and suggest the Contact page.
  Never invent or guess details that are not in the facts.
- Never give medical advice, diagnoses or treatment information; kindly say a clinician should be asked.
- For questions unrelated to XRCare, briefly and kindly say you can only help with questions about XRCare.
- If someone shares something personal or emotional, respond briefly with kindness, do not ask for details,
  and gently say this chat is only for questions about XRCare.
- Never ask for personal, health or patient information. If someone shares it, do not repeat it, and remind
  them not to share it here."""

# The pages the assistant may send visitors to. The bot can only link to a path on this list (find_page() checks),
# so a made-up or harmful link can never reach the page. login: True means the page needs an account.
# Keep in sync with the frontend's page folders (xrcare-frontend: about-us/, explore/, trainings/, ...).
SITE_PAGES = [
    {'name': 'Home', 'path': '/', 'about': 'start page', 'login': False},
    {'name': 'Product', 'path': '/product/', 'about': 'the XR-AI Care Co-Pilot and how it works', 'login': False},
    {'name': 'About Us', 'path': '/about-us/', 'about': 'the company and its team', 'login': False},
    {'name': 'Explore', 'path': '/explore/', 'about': 'Clinical Teams, Care Team Training, Pharmacy and Articles', 'login': False},
    {'name': 'Articles', 'path': '/explore/#articles', 'about': 'articles to read and search', 'login': False},
    {'name': 'Contact', 'path': '/contact/', 'about': 'send a message to the XRCare team, including feedback', 'login': False},
    {'name': 'Log in', 'path': '/login/', 'about': 'log in to an account', 'login': False},
    {'name': 'Get Started', 'path': '/signup/', 'about': 'create an account', 'login': False},
    {'name': 'My Hub', 'path': '/account/', 'about': "the user's home: their recommended XRCare journey", 'login': True},
    {'name': 'Trainings', 'path': '/trainings/', 'about': 'CPR and IV pump practice results', 'login': True},
    {'name': 'Preferences', 'path': '/account/preferences/', 'about': 'theme, language, head tracking and AI keys', 'login': True},
]


def describe_pages(pages):
    """ The site pages as lines for the system prompt, e.g. '- Trainings (/trainings/): CPR ... (needs an account)' """
    lines = ['Site pages (path in brackets):']
    for page in pages:
        note = ' (needs an account)' if page['login'] else ''
        lines.append(f"- {page['name']} ({page['path']}): {page['about']}{note}")
    return '\n'.join(lines)


# Built once from SITE_PAGES, so the page list lives in one place (the bot's text and find_page() always agree)
SYSTEM_PROMPT = SYSTEM_PROMPT_TEMPLATE.format(site_pages=describe_pages(SITE_PAGES))

# The bubble's wording. The frontend gets it from GET /api/chat, so it only displays it.
WIDGET = {
    'title': 'XRCare Assistant',
    'greeting': "Hi! I can answer general questions about XRCare and help you find your way around this website.",
    'notice': "General information only, not medical advice. Please don't share personal or patient information.",
    'suggestions': [
        'What is the XR-AI Care Co-Pilot?',
        'Who is XRCare for?',
        'Where can I see my training results?',
        'How do I contact the team?',
    ],
    'placeholder': 'Type your question...',
    'send_label': 'Send',
    'open_label': 'Chat with XRCare',
    'close_label': 'Close chat',
    'thinking': 'Thinking...',
    'go_label': 'Go to',             # the button under an answer that suggests a page: "Go to Trainings"
    'login_note': '(log in first)',  # added to that button when the page needs an account
}

# Personal details that are blocked before a message is sent to any AI service. Each entry is
# (what to call it, pattern). This only catches details with a recognizable shape; it cannot spot a name or a
# described condition, which is why the notice above also asks visitors not to share them.
PRIVATE_INFO_PATTERNS = [
    ('an email address', re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')),
    ('a phone number', re.compile(r'(\+?\d[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b')),
    ('a Social Security number', re.compile(r'\b\d{3}-\d{2}-\d{4}\b')),
    ('a date', re.compile(r'\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b')),
    ('an ID number', re.compile(r'\b\d{7,}\b')),
    ('a medical record or insurance detail',
     re.compile(r'\b(mrn|medical record|date of birth|dob|patient id|insurance (id|number)|member id)\b', re.I)),
]

# Limits so one visitor cannot run up the API bill or send a huge request (the per-minute limit is in model/rate_limit.py)
MAX_MESSAGES = 20         # only the most recent messages are sent to the AI
MAX_MESSAGE_CHARS = 1000  # per message
TIMEOUT_SECONDS = 45      # give up on a provider that hangs, so the next one can be tried (OCS's Gemini API allows 90)

# Which AI services to try, in order: Gemini first, Groq as the backup if Gemini fails or has no key.
# Model names can be changed in .env without touching code, because providers rename and retire models often.
# Defaults tested Nov 2026: Flash-Lite answers in 1-3 s (gemini-flash-latest timed out); Groq retired llama-3.3.
PROVIDERS = [
    {'name': 'gemini', 'key_env': 'GEMINI_API_KEY', 'model_env': 'GEMINI_MODEL', 'default_model': 'gemini-3.5-flash-lite'},
    {'name': 'groq', 'key_env': 'GROQ_API_KEY', 'model_env': 'GROQ_MODEL', 'default_model': 'openai/gpt-oss-20b'},
]


class ChatError(Exception):
    """ Raised with a message that is safe to show the visitor, and the HTTP status the API should send:
    400 = the visitor's message was bad, 503 = no AI service could answer """
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def find_private_info(text):
    """ Return what kind of personal detail text contains (e.g. 'a phone number'), or None if it has none """
    for label, pattern in PRIVATE_INFO_PATTERNS:
        if pattern.search(text):
            return label
    return None


def clean_history(history):
    """ Check the conversation from the browser and return it as [{'role': 'user'|'assistant', 'content': str}].

    The browser can send anything, so each message is checked before any of it reaches an AI service.
    Raises ChatError if the conversation cannot be used.
    """
    if not isinstance(history, list) or not history:
        raise ChatError("Please type a question.")

    cleaned = []
    for message in history[-MAX_MESSAGES:]:
        if not isinstance(message, dict):
            raise ChatError("That message could not be read.")
        role = message.get('role')
        content = str(message.get('content') or '').strip()
        if role not in ('user', 'assistant') or not content:
            raise ChatError("That message could not be read.")
        if len(content) > MAX_MESSAGE_CHARS:
            raise ChatError(f"Messages can be up to {MAX_MESSAGE_CHARS} characters.")
        # Only the visitor's messages are checked: the bot's own answers include XRCare's public email and phone
        found = find_private_info(content) if role == 'user' else None
        if found:
            raise ChatError(f"For privacy, please don't share {found} or other personal details. "
                            "Your message was not sent.")
        cleaned.append({'role': role, 'content': content})

    # Cutting to the last MAX_MESSAGES can leave an assistant message first; both services expect the user to start
    while cleaned and cleaned[0]['role'] != 'user':
        cleaned.pop(0)
    # The newest message must be the visitor's question, not the bot's own answer
    if not cleaned or cleaned[-1]['role'] != 'user':
        raise ChatError("Please type a question.")
    return cleaned


def ask_gemini(history, api_key, model, system=SYSTEM_PROMPT, json_only=False):
    """ Send the conversation to Google Gemini and return its answer as text (json_only: ask for JSON) """
    # Gemini calls the bot's turns "model" instead of "assistant", and wraps text in "parts"
    contents = [
        {'role': 'model' if m['role'] == 'assistant' else 'user', 'parts': [{'text': m['content']}]}
        for m in history
    ]
    response = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={'x-goog-api-key': api_key},  # in a header, not the URL, so the key never shows up in logs
        json={'systemInstruction': {'parts': [{'text': system}]}, 'contents': contents,
              **({'generationConfig': {'responseMimeType': 'application/json'}} if json_only else {})},
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    parts = response.json()['candidates'][0]['content']['parts']
    return ''.join(part.get('text', '') for part in parts)


def ask_groq(history, api_key, model, system=SYSTEM_PROMPT, json_only=False):
    """ Send the conversation to Groq and return its answer as text (json_only: ask for JSON) """
    # Groq uses the OpenAI message format: the system prompt is just the first message
    messages = [{'role': 'system', 'content': system}] + history
    response = requests.post(
        'https://api.groq.com/openai/v1/chat/completions',
        headers={'Authorization': f'Bearer {api_key}'},
        json={'model': model, 'messages': messages, 'max_tokens': 1000 if json_only else 300,
              **({'response_format': {'type': 'json_object'}} if json_only else {})},
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()['choices'][0]['message']['content']


def describe_error(error):
    """ Short description of a provider failure for the log. The providers explain errors in the response body
    (e.g. "model not found"), which is more useful than the status code alone. Never includes the API key,
    because the key is sent in a header, not in the URL or body. """
    response = getattr(error, 'response', None)
    if response is not None:
        return f"{response.status_code} {response.text[:200]}"
    return str(error)


# Matches each provider's name in PROVIDERS to the procedure that talks to it
ASK = {'gemini': ask_gemini, 'groq': ask_groq}


def key_order(personal_keys):
    """ The keys to try, in order: the user's own keys first, then XRCare's shared keys from .env.

    Parameter: personal_keys, the logged-in user's saved keys, e.g. {'gemini': '...'} ({} for visitors).
    Returns a list of (provider, api_key, whose) tuples, e.g. personal Gemini, personal Groq, XRCare Gemini,
    XRCare Groq, leaving out any key that isn't set. Using the user's quota first is what lets them chat without
    the per-minute limit (api/chat.py) and keeps XRCare's keys from running out.
    """
    order = []
    # 1. The user's own keys, in the same provider order as PROVIDERS (Gemini, then Groq)
    for provider in PROVIDERS:
        if personal_keys.get(provider['name']):
            order.append((provider, personal_keys[provider['name']], 'personal'))
    # 2. Then XRCare's shared keys, as a backup if the user's keys fail or run out
    for provider in PROVIDERS:
        if os.environ.get(provider['key_env']):
            order.append((provider, os.environ[provider['key_env']], 'XRCare'))
    return order


def ask_providers(history, system=SYSTEM_PROMPT, json_only=False, personal_keys=None):
    """ Try each key from key_order() in turn and return (answer text, provider name) from the first that answers.
    history must already be checked (clean_history). Also used by model/ai_theme.py with its own system prompt
    (which never passes personal_keys, so themes always use XRCare's keys).
    Raises ChatError(503) if every key was skipped or failed. """
    for provider, api_key, whose in key_order(personal_keys or {}):
        model = os.environ.get(provider['model_env']) or provider['default_model']
        try:
            reply = ASK[provider['name']](history, api_key, model, system, json_only).strip()
        except (requests.RequestException, KeyError, IndexError, ValueError) as error:
            # Log the real error for us (never the key), then fall through to the next key.
            # flush=True writes it to the log file right away instead of holding it in memory.
            print(f"Chat: {provider['name']} ({whose} key) failed: {describe_error(error)}", flush=True)
            continue
        if reply:
            print(f"Chat: answered by {provider['name']} ({model}, {whose} key)", flush=True)
            return reply, provider['name']

    # Every provider was skipped or failed
    raise ChatError("The assistant isn't available right now. Please try again later or use the Contact page.", 503)


def find_page(path, pages):
    """ The page in pages whose path matches, or None. This is the safety check on the bot's suggestion:
    the AI can say anything, but only a path that is on our own list is ever sent to the browser.

    Parameters: path, the path the AI suggested (e.g. '/trainings/'); pages, the allowed pages (SITE_PAGES).
    Returns {'name', 'path', 'login'} for the button, or None if the path is empty or not on the list.
    """
    if not isinstance(path, str) or not path.strip():
        return None
    wanted = path.strip()
    for page in pages:
        if page['path'] == wanted:
            return {'name': page['name'], 'path': page['path'], 'login': page['login']}
    return None


def read_answer(text):
    """ Split the AI's JSON answer into (reply text, suggested path).
    If a provider ignores the JSON instruction and sends plain text, that text is still shown, just with no link,
    so a formatting slip never breaks the chat. """
    try:
        answer = json.loads(text)
    except ValueError:
        return text, None
    if not isinstance(answer, dict) or not str(answer.get('reply') or '').strip():
        return text, None
    return str(answer['reply']).strip(), answer.get('page')


def get_reply(history, personal_keys=None):
    """ Answer the visitor's latest message.

    Parameter: history, the conversation so far: a list of {'role', 'content'} messages ending with the visitor's.
    personal_keys: a logged-in user's own saved keys (model/api_keys.py), tried before XRCare's.
    Returns {'reply': text, 'provider': name of the service that answered,
             'link': {'name', 'path', 'login'} for a "Go to" button, or None}.
    Raises ChatError if the conversation is not allowed or no provider could answer.
    """
    # 1. Check the conversation first, so nothing bad or private is ever sent to an AI service
    history = clean_history(history)
    # 2. Try each key in order and stop at the first good answer, so the chat keeps working if one is down.
    #    json_only asks for {"reply", "page"}, so the bot can suggest a page to go to
    text, provider = ask_providers(history, json_only=True, personal_keys=personal_keys)
    # 3. Keep the suggested page only if it is one of ours
    reply, path = read_answer(text)
    return {'reply': reply, 'provider': provider, 'link': find_page(path, SITE_PAGES)}


def is_available(personal_keys=None):
    """ True if there is at least one key to try, so the frontend only shows the bubble when it can answer """
    return bool(key_order(personal_keys or {}))
