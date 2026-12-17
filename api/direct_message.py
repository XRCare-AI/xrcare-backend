"""Authenticated direct-message API."""
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request
from flask_restful import Api, Resource

from api.jwt_authorize import token_required
from model.direct_message import DirectMessage, DirectMessageConversation, public_user
from model.user import User
from __init__ import db


direct_message_api = Blueprint("direct_message_api", __name__, url_prefix="/api/dm")
api = Api(direct_message_api)
MAX_MESSAGE_LENGTH = 4000


def conversation_for_user(conversation_id):
    conversation = DirectMessageConversation.query.get(conversation_id)
    if conversation is None:
        return None, ({"message": "Conversation not found"}, 404)
    if not conversation.includes(g.current_user.id):
        return None, ({"message": "You are not a participant in this conversation"}, 403)
    return conversation, None


class UserSearch(Resource):
    @token_required()
    def get(self):
        query = (request.args.get("q") or "").strip()
        users = User.query.filter(User.id != g.current_user.id)
        if query:
            pattern = f"%{query}%"
            users = users.filter((User._uid.ilike(pattern)) | (User._name.ilike(pattern)))
        return jsonify([public_user(user) for user in users.order_by(User._name).limit(25).all()])


class Conversations(Resource):
    @token_required()
    def get(self):
        user_id = g.current_user.id
        conversations = DirectMessageConversation.query.filter(
            (DirectMessageConversation.participant_a_id == user_id)
            | (DirectMessageConversation.participant_b_id == user_id)
        ).order_by(DirectMessageConversation.updated_at.desc()).all()
        return jsonify([conversation.read(user_id) for conversation in conversations])

    @token_required()
    def post(self):
        body = request.get_json(silent=True) or {}
        recipient = None
        if body.get("recipient_id") is not None:
            try:
                recipient = User.query.get(int(body["recipient_id"]))
            except (TypeError, ValueError):
                recipient = None
        if recipient is None and body.get("recipient_uid"):
            recipient = User.query.filter_by(_uid=str(body["recipient_uid"]).strip().lower()).first()
        if recipient is None:
            return {"message": "Choose a valid user"}, 400
        if recipient.id == g.current_user.id:
            return {"message": "You cannot start a conversation with yourself"}, 400

        conversation = DirectMessageConversation.find_for_users(g.current_user.id, recipient.id)
        if conversation is None:
            a_id, b_id = DirectMessageConversation.ordered_pair(g.current_user.id, recipient.id)
            conversation = DirectMessageConversation(participant_a_id=a_id, participant_b_id=b_id)
            db.session.add(conversation)
            db.session.commit()
        return conversation.read(g.current_user.id), 201


class ConversationMessages(Resource):
    @token_required()
    def get(self, conversation_id):
        conversation, error = conversation_for_user(conversation_id)
        if error:
            return error
        messages = DirectMessage.query.filter_by(conversation_id=conversation.id) \
            .order_by(DirectMessage.sent_at.asc(), DirectMessage.id.asc()).all()
        return jsonify([message.read() for message in messages])

    @token_required()
    def post(self, conversation_id):
        conversation, error = conversation_for_user(conversation_id)
        if error:
            return error
        body = request.get_json(silent=True) or {}
        message_text = str(body.get("body") or "").strip()
        if not message_text:
            return {"message": "Message text is required"}, 400
        if len(message_text) > MAX_MESSAGE_LENGTH:
            return {"message": f"Messages must be {MAX_MESSAGE_LENGTH} characters or fewer"}, 400

        recipient_id = conversation.other_user_id(g.current_user.id)
        message = DirectMessage(
            conversation_id=conversation.id,
            sender_id=g.current_user.id,
            recipient_id=recipient_id,
            body=message_text,
        )
        conversation.updated_at = datetime.now(timezone.utc)
        db.session.add(message)
        db.session.commit()
        return message.read(), 201


class ConversationRead(Resource):
    @token_required()
    def post(self, conversation_id):
        conversation, error = conversation_for_user(conversation_id)
        if error:
            return error
        marked = DirectMessage.mark_read_for(conversation.id, g.current_user.id)
        return {"conversation_id": conversation.id, "marked_read": marked}


api.add_resource(UserSearch, "/users")
api.add_resource(Conversations, "/conversations")
api.add_resource(ConversationMessages, "/conversations/<int:conversation_id>/messages")
api.add_resource(ConversationRead, "/conversations/<int:conversation_id>/read")
