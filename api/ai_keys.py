""" Personal AI keys API for the Preferences page's "AI keys" tab. Routes only; the work is in model/api_keys.py.

GET    /api/user/ai-keys   {storage_available, gemini: true|false, groq: true|false}: whether keys are saved, never keys
PUT    /api/user/ai-keys   {provider: "gemini"|"groq", key}: check the key with the provider, encrypt and save it
DELETE /api/user/ai-keys   {provider}: remove that saved key
All need a login: keys belong to an account.
"""
from flask import Blueprint, request, jsonify, g
from flask_restful import Api, Resource

from api.jwt_authorize import token_required
from model.api_keys import ApiKeyError, key_status, remove_key, save_key


ai_keys_api = Blueprint('ai_keys_api', __name__, url_prefix='/api')
api = Api(ai_keys_api)


class AIKeysAPI:
    class _Keys(Resource):
        @token_required()
        def get(self):
            return jsonify(key_status(g.current_user.id))

        @token_required()
        def put(self):
            body = request.get_json(silent=True) or {}
            try:
                return jsonify(save_key(g.current_user.id, body.get('provider'), body.get('key')))
            except ApiKeyError as error:
                return {"message": str(error)}, error.status

        @token_required()
        def delete(self):
            body = request.get_json(silent=True) or {}
            try:
                return jsonify(remove_key(g.current_user.id, body.get('provider')))
            except ApiKeyError as error:
                return {"message": str(error)}, error.status

    api.add_resource(_Keys, '/user/ai-keys')
