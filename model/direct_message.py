"""Direct-message conversations and messages.

Conversations use the Open Coding Society pattern: the two participant IDs are
stored in ascending order, so a pair can only have one conversation. Messages
keep sender and recipient IDs, which makes authorization and unread state
explicit instead of trusting values supplied by the browser.
"""
from datetime import datetime, timezone

from sqlalchemy import UniqueConstraint

from __init__ import app, db
from model.user import User


def public_user(user):
    """The minimum identity needed to choose a DM recipient."""
    return {
        "id": user.id,
        "name": user.name,
        "uid": user.uid,
        "role": user.role,
    } if user else None


class DirectMessageConversation(db.Model):
    __tablename__ = "direct_message_conversations"
    __table_args__ = (
        UniqueConstraint("participant_a_id", "participant_b_id", name="uq_dm_participants"),
    )

    id = db.Column(db.Integer, primary_key=True)
    participant_a_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    participant_b_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    @staticmethod
    def ordered_pair(first_id, second_id):
        return tuple(sorted((int(first_id), int(second_id))))

    @classmethod
    def find_for_users(cls, first_id, second_id):
        a_id, b_id = cls.ordered_pair(first_id, second_id)
        return cls.query.filter_by(participant_a_id=a_id, participant_b_id=b_id).first()

    def includes(self, user_id):
        return user_id in (self.participant_a_id, self.participant_b_id)

    def other_user_id(self, user_id):
        if user_id == self.participant_a_id:
            return self.participant_b_id
        if user_id == self.participant_b_id:
            return self.participant_a_id
        return None

    def read(self, viewer_id):
        other = User.query.get(self.other_user_id(viewer_id))
        last_message = DirectMessage.query.filter_by(conversation_id=self.id) \
            .order_by(DirectMessage.sent_at.desc(), DirectMessage.id.desc()).first()
        unread = DirectMessage.query.filter_by(
            conversation_id=self.id, recipient_id=viewer_id, read_at=None
        ).count()
        return {
            "id": self.id,
            "other_user": public_user(other),
            "last_message": last_message.read() if last_message else None,
            "unread_count": unread,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class DirectMessage(db.Model):
    __tablename__ = "direct_messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("direct_message_conversations.id"), nullable=False, index=True
    )
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    recipient_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    sent_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    read_at = db.Column(db.DateTime, nullable=True)

    def read(self):
        sender = User.query.get(self.sender_id)
        recipient = User.query.get(self.recipient_id)
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "sender_id": self.sender_id,
            "sender_name": sender.name if sender else "Unknown user",
            "recipient_id": self.recipient_id,
            "recipient_name": recipient.name if recipient else "Unknown user",
            "body": self.body,
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
            "read_at": self.read_at.isoformat() if self.read_at else None,
        }

    @classmethod
    def mark_read_for(cls, conversation_id, user_id):
        now = datetime.now(timezone.utc)
        messages = cls.query.filter_by(
            conversation_id=conversation_id, recipient_id=user_id, read_at=None
        ).all()
        for message in messages:
            message.read_at = now
        if messages:
            db.session.commit()
        return len(messages)


def initDirectMessages():
    """Create DM tables without altering existing user/content tables."""
    with app.app_context():
        db.create_all()
