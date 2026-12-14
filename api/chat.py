""" Chat API: the site's chat bubble (same pattern as api/contact.py). Routes only; the work is in model/.

GET  /api/chat   the bubble's wording, and whether the assistant can answer (any key to try)
POST /api/chat   send {messages: [{role: "user"|"assistant", content}]}, get {reply, provider, link}
                 (link: {name, path, login} when the answer points to a site page, else null)
                 Public (no login). Logged-in users who saved their own AI keys (Preferences > AI keys) use those
                 first and have no per-minute limit; everyone else is limited to model/rate_limit.py's LIMIT
                 messages per minute per visitor.
"""
from flask import Blueprint, request, jsonify
from flask_restful import Api, Resource

from api.jwt_authorize import current_user_or_none
from model.api_keys import personal_keys
from model.chat import WIDGET, ChatError, get_reply, is_available
from model.rate_limit import seconds_until_allowed


chat_api = Blueprint('chat_api', __name__, url_prefix='/api')
api = Api(chat_api)


def keys_of_visitor():
    """ The logged-in user's own AI keys, or {} for visitors (the chat works either way) """
    user = current_user_or_none()
    return personal_keys(user.id) if user else {}


class ChatAPI:
    class _Chat(Resource):
        def get(self):
            return jsonify({**WIDGET, 'available': is_available(keys_of_visitor())})

        def post(self):
            """ Anyone can chat, logged in or not, like the contact form """
            keys = keys_of_visitor()
            # Users chatting on their own keys spend their own quota, so only shared-key visitors are limited.
            # The visitor's IP address: once the backend is deployed behind a proxy (e.g. nginx), every request
            # would come from the proxy's IP, so the proxy must be trusted with Werkzeug's ProxyFix first.
            if not keys:
                wait = seconds_until_allowed(request.remote_addr or 'unknown')
                if wait:
                    # Same reply as OCS's throttled(): 429 Too Many Requests, plus how long to wait
                    return {"message": f"Too many messages. Please wait {wait} seconds and try again."}, 429, \
                        {'Retry-After': str(wait)}

            body = request.get_json(silent=True) or {}
            try:
                return jsonify(get_reply(body.get('messages'), keys))
            except ChatError as error:
                return {"message": str(error)}, error.status

    api.add_resource(_Chat, '/chat')
