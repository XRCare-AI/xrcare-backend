""" Personal AI keys: logged-in users can save their own Gemini or Groq API key (same idea as Open Coding Society's
AI Connections), so the chat bubble uses their quota first and XRCare's shared keys last.

Data here:   UserApiKey, one row per user per provider, holding the key ENCRYPTED; VERIFY_URLS, a cheap call each
             provider answers only for a working key.
Logic here:  save_key / remove_key / key_status for the Preferences page, personal_keys for the chat bubble.

Why encrypted, not hashed like passwords: a password only has to be checked, but a key has to be sent to Gemini or
Groq, so the server must be able to read it back. Fernet (from the cryptography library) encrypts with the secret
API_KEY_SECRET from .env: the database alone is useless to anyone who copies it. Without that secret the feature
is switched off rather than storing keys unprotected. Keys are never returned, logged or sent to the frontend:
routes only ever say WHETHER a key is saved.
"""
import os
from datetime import datetime, timezone

import requests
from cryptography.fernet import Fernet, InvalidToken

from __init__ import app, db
from model.chat import PROVIDERS, describe_error


SECRET_ENV = 'API_KEY_SECRET'
PROVIDER_NAMES = [provider['name'] for provider in PROVIDERS]   # gemini, groq: the same list the chat bubble uses
KEY_LENGTH = (20, 200)    # real keys are about 40-60 characters; anything far outside this is a paste mistake
VERIFY_TIMEOUT = 15       # seconds

# Listing a provider's models needs a working key and costs nothing, so it is how a key is checked before saving
VERIFY_URLS = {
    'gemini': ('https://generativelanguage.googleapis.com/v1beta/models', lambda key: {'x-goog-api-key': key}),
    'groq': ('https://api.groq.com/openai/v1/models', lambda key: {'Authorization': f'Bearer {key}'}),
}


class ApiKeyError(Exception):
    """ Raised with a message that is safe to show the user, and the HTTP status the API should send """
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class UserApiKey(db.Model):
    """ One saved key: which user, which provider, and the key encrypted with API_KEY_SECRET.
    Its own table (not columns on users) so this feature does not change the User model. """
    __tablename__ = 'user_api_keys'
    __table_args__ = (db.UniqueConstraint('user_id', 'provider'),)   # at most one key per provider per user

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    provider = db.Column(db.String(20), nullable=False)
    _encrypted_key = db.Column(db.Text, nullable=False)
    saved_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


def _cipher():
    """ The Fernet cipher made from API_KEY_SECRET, or None if the secret is missing or not a valid Fernet key """
    secret = os.environ.get(SECRET_ENV)
    if not secret:
        return None
    try:
        return Fernet(secret.encode())
    except ValueError:
        print(f"API keys: {SECRET_ENV} is not a valid Fernet key, so personal keys are switched off", flush=True)
        return None


def storage_available():
    """ True when keys can be saved: API_KEY_SECRET is set and valid """
    return _cipher() is not None


def key_status(user_id):
    """ What the Preferences page shows: whether storage works and which providers have a saved key.
    Never includes a key. e.g. {'storage_available': True, 'gemini': True, 'groq': False} """
    saved = {row.provider for row in UserApiKey.query.filter_by(user_id=user_id)}
    return {'storage_available': storage_available(), **{name: name in saved for name in PROVIDER_NAMES}}


def verify_key(provider, key):
    """ Ask the provider whether the key works. Raises ApiKeyError if it does not, or if the check can't be made. """
    url, headers = VERIFY_URLS[provider]
    try:
        response = requests.get(url, headers=headers(key), timeout=VERIFY_TIMEOUT)
    except requests.RequestException as error:
        print(f"API keys: could not reach {provider} to check a key: {describe_error(error)}", flush=True)
        raise ApiKeyError(f"Couldn't reach {provider.title()} to check the key. Please try again.", 503)
    if response.status_code in (400, 401, 403):
        raise ApiKeyError(f"{provider.title()} didn't accept that key. Check that you copied all of it.")
    if not response.ok:
        print(f"API keys: {provider} key check failed: {response.status_code}", flush=True)
        raise ApiKeyError(f"Couldn't check the key with {provider.title()} right now. Please try again.", 503)


def save_key(user_id, provider, key):
    """ Check, encrypt and save one key, replacing any saved key for that provider. Returns the new key_status. """
    if provider not in PROVIDER_NAMES:
        raise ApiKeyError("Choose Gemini or Groq.")
    cipher = _cipher()
    if cipher is None:
        raise ApiKeyError("Personal keys aren't available on this server yet.", 503)
    key = str(key or '').strip()
    if not KEY_LENGTH[0] <= len(key) <= KEY_LENGTH[1] or any(c.isspace() for c in key):
        raise ApiKeyError("That doesn't look like an API key. Paste the whole key, with no spaces.")

    verify_key(provider, key)   # only working keys are stored

    row = UserApiKey.query.filter_by(user_id=user_id, provider=provider).first() or \
        UserApiKey(user_id=user_id, provider=provider)
    row._encrypted_key = cipher.encrypt(key.encode()).decode()
    row.saved_at = datetime.now(timezone.utc)
    db.session.add(row)
    db.session.commit()
    return key_status(user_id)


def remove_key(user_id, provider):
    """ Delete one saved key (the user should also revoke it with the provider). Returns the new key_status. """
    if provider not in PROVIDER_NAMES:
        raise ApiKeyError("Choose Gemini or Groq.")
    UserApiKey.query.filter_by(user_id=user_id, provider=provider).delete()
    db.session.commit()
    return key_status(user_id)


def remove_all_keys(user_id):
    """ Called when an account is deleted, so no keys are left behind """
    UserApiKey.query.filter_by(user_id=user_id).delete()
    db.session.commit()


def personal_keys(user_id):
    """ The user's decrypted keys for the chat bubble, e.g. {'gemini': 'AIza...'}; {} if none or storage is off.
    Only used inside the server for the moment a provider is called. """
    cipher = _cipher()
    if cipher is None:
        return {}
    keys = {}
    for row in UserApiKey.query.filter_by(user_id=user_id):
        try:
            keys[row.provider] = cipher.decrypt(row._encrypted_key.encode()).decode()
        except InvalidToken:
            # Saved with a different API_KEY_SECRET: unreadable, so the user has to save the key again
            print(f"API keys: a saved {row.provider} key for user {user_id} can't be decrypted "
                  f"({SECRET_ENV} changed?)", flush=True)
    return keys


def providers_by_user():
    """ For the admin user table: {user_id: ['gemini', 'groq']} for users with saved keys (names only, never keys) """
    result = {}
    for row in UserApiKey.query.order_by(UserApiKey.provider):
        result.setdefault(row.user_id, []).append(row.provider)
    return result


def initApiKeys():
    """ Create the user_api_keys table if it doesn't exist (existing tables are left alone) """
    with app.app_context():
        UserApiKey.__table__.create(db.engine, checkfirst=True)
