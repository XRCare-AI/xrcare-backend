# XRCare AI API

Flask backend for the [XRCare AI site](https://github.com/XRCare-AI/xrcare-frontend). It uses the same split as the Open Coding Society [pages](https://github.com/Open-Coding-Society/pages) (frontend) and [flask](https://github.com/Open-Coding-Society/flask) (backend) repos.

The backend holds the site's **data**: user accounts, first-login survey answers, articles, newsletters (and every member's inbox) and contact messages. The site's own content (pages, wording, menu, images) lives in the frontend (`_data/`), so the frontend works on its own; only log in / sign up, the survey, My Hub, articles and the contact form need this API.

## Run locally
```bash
make            # creates .venv, installs requirements, starts the API on http://localhost:8620
make stop       # stops it
```
Then run `make` in the xrcare-frontend repo and visit `http://localhost:4100`.

To run it by hand:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py      # creates instance/volumes/user_management.db and starts the API
```

## Accounts
`initUsers()` creates these accounts when the API starts. Admins are listed in `ADMINS` and users in `USERS` in `__init__.py`. Each starting password comes from `<UID>_PASSWORD` in `.env`:

| Name | Username | Role | Password in `.env` |
| --- | --- | --- | --- |
| Toby | `toby` | Admin | `TOBY_PASSWORD` |
| Adya Shipekar | `adyashipekar` | User | `ADYASHIPEKAR_PASSWORD` |
| Rohan Chandra | `rohanchandra` | User | `ROHANCHANDRA_PASSWORD` |

To add someone, add `('Name', 'username')` to `ADMINS` or `USERS` and a `USERNAME_PASSWORD=...` line to `.env`, then restart. Existing accounts keep their password; only their role is updated to match the list they are in. Toby is the only admin: on start, any other account with the Admin role is made a User.

- **Admins** can manage articles, newsletters and contact messages through the API, use the backend's own admin pages, and see every user's trainings (My Hub's "Team trainings").
- **Users** can log in on the site (`/login/` on the frontend).

## Structure
- `main.py`: entry point. Registers the APIs, creates the database, accounts and articles, and runs the server.
- `__init__.py`: Flask `app`, CORS (allowed frontend origins), accounts, settings, and `db`.
- `model/user.py`, `api/user.py`: `User` model, `initUsers()`, and the REST API for sign up, log in/out, profile and the first-login survey. `GET /api/id` includes `survey` and `needs_survey`; columns added since a database was made are added on start.
- `model/survey.py`: the first-login survey's questions (`QUESTIONS`, served at `GET /api/survey`) and `validate_survey()` for a user's answers.
- `model/preferences.py`: what a user's site preferences may hold (`DEFAULTS` = the site as designed, the allowed `FONTS`, `BUTTON_STYLES`, `LANGUAGES`) and `clean_preferences()`, which checks a set from the browser. Stored as JSON in `users._preferences` and returned in `GET /api/id` as `preferences`. Keep the lists in step with the frontend's `js/theme.js`.
- `model/ai_theme.py`: "Create with AI" on the Preferences page: asks the chat bubble's AI services (`ask_providers()` in `model/chat.py`) for a theme and makes sure its text is readable.
- `api/jwt_authorize.py`: `@token_required` JWT cookie guard.
- `model/article.py`, `api/article.py`: articles (blog posts) with categories, archives, search and popular posts.
- `model/training.py`, `api/training.py`: XR training sessions (`training_sessions`) for CPR learning (`cpr`) and IV machine regulation (`iv`): score, errors made/caught, AI prompts, an error breakdown and per-training skill metrics. On first start `adyashipekar` gets three weeks of simulated sessions. Labels live in the frontend's `_data/site.yml` (`trainings`).
- `model/newsletter.py`, `api/newsletter.py`: newsletters and the member inbox. An admin writes a newsletter (`newsletters`, or starts one from an article) and sends it to every member or to the ones they pick: each recipient gets an `inbox_messages` row, which the site shows as a pop-up on the member's next page, an unread count on the account menu, and in `/inbox/`. Every view and interaction is a `newsletter_events` row (`delivered`, `opened`, `popup_shown`, `popup_opened`, `popup_dismissed`, `click` with the link, `read_complete`); `opened` is only ever logged by the server when a member opens a message, so it can't be inflated from the browser. `Newsletter.stats()` and `GET /api/newsletters/<id>/stats` add them up. Deleting a user empties their inbox and keeps their past events without a name.
- `model/contact.py`, `api/contact.py`: the "Ready to Transform Your Care Team?" form. `FIELDS` defines the form; messages are stored in `contact_messages`.
- `model/chat.py`, `api/chat.py`: the public chat bubble. The model holds the bot's instructions (`SYSTEM_PROMPT`), its wording (`WIDGET`), the personal details it blocks (`PRIVATE_INFO_PATTERNS`) and the AI services to try (`PROVIDERS`: Gemini, then Groq); `get_reply(history)` checks the conversation and tries each service in turn.
- `model/api_keys.py`, `api/ai_keys.py`: personal AI keys. Logged-in users save their own Gemini/Groq key (Preferences > AI keys); it is checked with the provider, encrypted with `API_KEY_SECRET` and stored in its own `user_api_keys` table. `key_order()` in `model/chat.py` tries personal keys first, then XRCare's.
- `model/rate_limit.py`: limits each visitor (by IP) to 10 chat messages a minute; adapted from OCS flask's `throttled()`.
- `api/admin.py`, `templates/`: admin pages served by the backend (same home and login pages as OCS flask): users, articles, contact messages, newsletters (with their numbers).
- `.env`: secret key and account passwords (not committed).
- `instance/volumes/user_management.db`: SQLite database (created on first run, not committed).
- `Dockerfile`, `docker-compose.yml`: production server (gunicorn on port 8620).

Images are files in the frontend repo (`images/`); articles store their paths (`/images/articles/...`).

Databases made before the site content moved to the frontend still have `site_settings`, `nav_links`, `pages` and `sections` tables. Nothing uses them any more; they can be dropped or left alone.

## API
| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/api/articles` | Articles, newest first. Filter with `?category=<slug>`, `?author=<slug>`, `?month=YYYY-MM` or `?s=<words>` |
| GET | `/api/articles/sidebar` | `{recent, archives, categories, popular}` |
| GET | `/api/articles/<slug>` | One article with its `body`, plus the `newer` and `older` articles (counts a view) |
| POST | `/api/articles` | Admin only: add `{slug, title, author, body, excerpt, categories, tags, image, thumbnail, published}` |
| PUT | `/api/articles/<slug>` | Admin only: change any of those fields |
| DELETE | `/api/articles/<slug>` | Admin only: delete it |
| GET | `/api/inbox` | The logged-in member's newsletters `{messages, unread}`, newest first; `?box=archived` for archived ones |
| PUT | `/api/inbox` | `{read: true}`: mark every message read |
| GET | `/api/inbox/summary` | `{unread, popup, more}`: the unread count and the newest message whose pop-up hasn't been shown |
| GET | `/api/inbox/<id>` | One message with its newsletter's `body` and featured `article` (counts a view) |
| PUT | `/api/inbox/<id>` | `{read?, archived?}` |
| POST | `/api/inbox/<id>/events` | Report an interaction `{type, detail?}`: `popup_shown`, `popup_opened`, `popup_dismissed`, `click` (detail = link), `read_complete` |
| GET | `/api/newsletters` | Admin only: every newsletter with its `stats` (recipients, opened, open_rate, views, clicks, clickers, click_rate, read_complete, popup_shown/opened/dismissed, archived) |
| POST | `/api/newsletters` | Admin only: new draft `{title, body, summary?, article_slug?, author?}`, or `{from_article: <slug>}` to copy an article |
| GET | `/api/newsletters/<id>` | Admin only: one newsletter with its body and stats |
| PUT | `/api/newsletters/<id>` | Admin only: change any of those fields |
| DELETE | `/api/newsletters/<id>` | Admin only: delete it (it leaves every inbox too) |
| GET | `/api/newsletters/members` | Admin only: every member `{id, name, uid}` (not admins: they write newsletters and never get them), for choosing who gets one |
| POST | `/api/newsletters/<id>/send` | Admin only: send it to every member (`{}`, admins excluded), or only some (`{user_ids: [...]}`); sending again reaches only those who don't have it yet |
| GET | `/api/newsletters/<id>/stats` | Admin only: `{stats, recipients: [one row per member], links: [{url, clicks}], views_by_day}` |
| GET | `/api/trainings` | The logged-in user's training sessions `{user, cpr: [...], iv: [...]}`, oldest first |
| GET | `/api/trainings?uid=<uid>` | Admin only: another user's training sessions (403 for anyone else) |
| GET | `/api/trainings/users` | Admin only: every user with a summary per training (sessions, completed, average and last score, errors caught, last session) |
| GET | `/api/contact/form` | The contact form's fields |
| POST | `/api/contact` | Send the contact form `{first_name, last_name, email, phone?, organization?, comment?}` (anyone) |
| GET | `/api/contact` | Admin only: every message, newest first |
| PUT | `/api/contact` | Admin only: mark a message handled `{id, handled}` |
| GET | `/api/chat` | The chat bubble's wording and `available` (true if an AI key is set) |
| POST | `/api/chat` | Ask the assistant `{messages: [{role: "user"\|"assistant", content}]}`; returns `{reply, provider, link}` (`link` is `{name, path, login}` when the answer points to a site page from `SITE_PAGES`, else `null`). Anyone; 10 per minute per visitor (429 after that), no limit for users chatting on their own keys |
| GET | `/api/user/ai-keys` | Which personal keys the logged-in user has saved: `{storage_available, gemini, groq}` (true/false, never the keys) |
| PUT | `/api/user/ai-keys` | Save a personal key `{provider: "gemini"\|"groq", key}` after checking it with the provider (logged in) |
| DELETE | `/api/user/ai-keys` | Remove a saved key `{provider}` (logged in) |
| POST | `/api/authenticate` | Log in `{uid, password}` (uid can be the username or email); sets an httpOnly JWT cookie |
| DELETE | `/api/authenticate` | Log out |
| GET | `/api/id` | Current user's profile |
| POST | `/api/user` | Sign up `{name, uid, email?, phone?, password}` and log in |
| PUT | `/api/user` | Update `{name, uid, email, phone}` and/or `{current_password, new_password}` (accounts in ADMINS/USERS keep their username) |
| GET | `/api/survey` | The first-login survey's questions (anyone) |
| GET | `/api/user/survey` | Current user's first-login survey answers, and `needs_survey` |
| PUT | `/api/user/survey` | Save `{answers: {question_id: option_id or [option_ids]}}`; checked against `model/survey.py` |
| GET | `/api/user/preferences` | Current user's site preferences (theme colors, font, text size, button style, language, voice, head tracking, saved themes) |
| PUT | `/api/user/preferences` | Save the whole set; checked by `model/preferences.py` (400 with a message if a value isn't allowed) |
| DELETE | `/api/user/preferences` | Back to the site as designed |
| POST | `/api/user/preferences/ai-theme` | `{prompt}` -> `{name, description, bg, text, accent, selectionColor, font, buttonStyle}`; logged-in users, 10 per minute |
| GET | `/api/user` | Admin only: list every user |
| DELETE | `/api/user` | Admin only: delete a user `{uid}` |

## Chatbot
A public chat bubble on every page answers general questions about XRCare. It only appears when at least one AI key is in `.env`:
```
GEMINI_API_KEY=...   # tried first (aistudio.google.com)
GROQ_API_KEY=...     # backup if Gemini fails (console.groq.com)
GEMINI_MODEL=...     # optional, default gemini-3.5-flash-lite
GROQ_MODEL=...       # optional, default openai/gpt-oss-20b
```
Keys stay in the backend's `.env` and are never committed. The bot is told to give general information only (no medical advice, no prices or unsupported claims), and messages containing obvious personal details (email, phone, ID numbers, dates, medical record or insurance terms) are refused before reaching Gemini or Groq. That check cannot catch names or described conditions, so the bubble also asks visitors not to share them.

The backend log shows which service answered each message (`Chat: answered by gemini`) and why one failed (`Chat: gemini failed: ...`).

**Rate limit:** 10 messages per minute per IP address. One IP can be shared (a school or office network) or changed (switching networks), and the counts reset when the server restarts. When the backend is deployed behind a proxy, wrap the app in Werkzeug's `ProxyFix` so `request.remote_addr` is the visitor's IP rather than the proxy's.

### Personal AI keys
Logged-in users can save their own Gemini or Groq key on the Preferences page (AI keys tab), like Open Coding Society's AI Connections. The chat bubble then tries keys in this order: **personal Gemini → personal Groq → XRCare Gemini → XRCare Groq**, and those users have no per-minute limit.

Keys are encrypted before they are stored, so the database alone is useless to anyone who copies it. Set the encryption secret in `.env` (generate it once, keep it private, and use the same value on the deployed server; if it changes, saved keys can't be read and users must save them again):
```
API_KEY_SECRET=...   # .venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
Without `API_KEY_SECRET` the feature is switched off (the Preferences tab says so). Keys never appear in API responses, logs or the frontend; the admin user table only shows which providers a user has saved a key for. Deleting an account deletes its keys.

### Admin pages
Log in at `http://localhost:8620/login` with an Admin account, then use the **Data** menu:
`/users/table2` (users), `/articles/` (articles), `/contacts/` (contact messages), `/newsletters/` (newsletters and their numbers).
