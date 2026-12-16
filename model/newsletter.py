""" Newsletter and member inbox models (same pattern as model/article.py)

An admin writes a newsletter (from scratch, or starting from one of the site's articles) and sends it. Sending puts
one InboxMessage in every member's inbox; the site then shows a pop-up on the member's next page and an unread
count on the account menu. Every view and interaction is stored as a NewsletterEvent so admins can see how each
issue did (GET /api/newsletters/<id>/stats).

`body` is HTML limited to the same tags as articles (<p> <h2> <h3> <ul> <ol> <li> <b> <strong> <i> <em> <br> <a>);
the frontend removes anything else.
"""
from datetime import datetime, timezone

from __init__ import app, db


def now():
    return datetime.now(timezone.utc)


def iso(value):
    """ Stored datetimes come back from SQLite without a zone; they are all UTC """
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


# Interactions the site may report (POST /api/inbox/<id>/events). "opened" is logged by the server itself when a
# member opens a message (GET /api/inbox/<id>), so it cannot be inflated from the browser.
CLIENT_EVENTS = {
    'popup_shown',      # the "new newsletter" pop-up appeared on a page
    'popup_opened',     # ... and the member clicked "Read now"
    'popup_dismissed',  # ... or closed it
    'click',            # a link inside the newsletter was followed (detail = the link)
    'read_complete',    # the member scrolled to the end of the newsletter
}
SERVER_EVENTS = {'delivered', 'opened'}
EVENT_TYPES = CLIENT_EVENTS | SERVER_EVENTS


class Newsletter(db.Model):
    """
    Newsletter Model: one issue

    Attributes:
        id (Column): Primary key.
        _title (Column): Subject line, shown in the inbox and the pop-up.
        _summary (Column): One or two sentences under the title (inbox list and pop-up).
        _body (Column): The newsletter (HTML).
        _image (Column): No longer used (newsletters have no header image); kept so existing databases still load.
        _article_slug (Column): Optional article it features: a button named after the article links to it.
        _author (Column): Name shown as the sender.
        created_by (Column): The admin who wrote it.
        sent_at (Column): When it went out; None while it is a draft.
        created_at, updated_at (Column): Bookkeeping.
    """
    __tablename__ = 'newsletters'

    id = db.Column(db.Integer, primary_key=True)
    _title = db.Column(db.String(255), nullable=False)
    _summary = db.Column(db.Text, nullable=False, default='')
    _body = db.Column(db.Text, nullable=False, default='')
    _image = db.Column(db.String(512), nullable=True)
    _article_slug = db.Column(db.String(128), nullable=True)
    _author = db.Column(db.String(128), nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    sent_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=now)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)

    messages = db.relationship('InboxMessage', backref='newsletter', cascade='all, delete-orphan', lazy='dynamic')
    events = db.relationship('NewsletterEvent', backref='newsletter', cascade='all, delete-orphan', lazy='dynamic')

    EDITABLE = ('title', 'summary', 'body', 'article_slug', 'author')
    MAX_CHARS = {'title': 255, 'summary': 500, 'article_slug': 128, 'author': 128, 'body': 100_000}

    def __init__(self, title, author, summary='', body='', article_slug=None, created_by=None):
        self._title = title.strip()
        self._author = author.strip()
        self._summary = (summary or '').strip()
        self._body = body or ''
        self._article_slug = (article_slug or '').strip() or None
        self.created_by = created_by

    @property
    def is_sent(self):
        return self.sent_at is not None

    @staticmethod
    def validate(inputs, creating=False):
        """ Returns an error message for the first invalid field supplied, or None """
        if creating:
            for field in ('title', 'body'):
                if not str(inputs.get(field) or '').strip():
                    return f'{field} is required'
        for field in Newsletter.EDITABLE:
            if field not in inputs or inputs[field] is None:
                continue
            if not isinstance(inputs[field], str):
                return f'{field} must be text'
            if field in ('title', 'body', 'author') and not inputs[field].strip():
                return f'{field} cannot be empty'
            if len(inputs[field]) > Newsletter.MAX_CHARS[field]:
                return f'{field} can be up to {Newsletter.MAX_CHARS[field]} characters'
        return None

    def create(self):
        db.session.add(self)
        db.session.commit()
        return self

    def update(self, inputs):
        """ Change any EDITABLE field (validate first) """
        for field in self.EDITABLE:
            if field in inputs:
                value = inputs[field]
                if field == 'body':
                    self._body = value or ''
                elif field == 'article_slug':
                    setattr(self, '_' + field, (value or '').strip() or None)
                else:
                    setattr(self, '_' + field, (value or '').strip())
        db.session.commit()
        return self

    def send(self, users):
        """ Put this newsletter in each user's inbox (once each) and mark it sent. Returns how many were added. """
        already = {m.user_id for m in self.messages}
        when = now()
        added = 0
        for user in users:
            if user.id in already:
                continue
            db.session.add(InboxMessage(newsletter_id=self.id, user_id=user.id, delivered_at=when))
            db.session.add(NewsletterEvent(newsletter_id=self.id, user_id=user.id, type='delivered', created_at=when))
            added += 1
        self.sent_at = self.sent_at or when
        db.session.commit()
        return added

    def delete(self):
        db.session.delete(self)
        db.session.commit()

    def read(self, with_body=False):
        data = {
            "id": self.id,
            "title": self._title,
            "summary": self._summary,
            "article_slug": self._article_slug or "",
            "author": self._author,
            "status": "sent" if self.is_sent else "draft",
            "sent_at": iso(self.sent_at),
            "created_at": iso(self.created_at),
            "updated_at": iso(self.updated_at),
        }
        if with_body:
            data["body"] = self._body
        return data

    def stats(self):
        """ Totals for the admin list: how many got it, opened it, clicked in it, and what the pop-up did """
        messages = self.messages.all()
        recipients = len(messages)
        opened = sum(1 for m in messages if m.opened_at)
        counts = {t: 0 for t in EVENT_TYPES}
        people = {t: set() for t in EVENT_TYPES}
        for event in self.events:
            counts[event.type] = counts.get(event.type, 0) + 1
            if event.user_id is not None:
                people.setdefault(event.type, set()).add(event.user_id)
        rate = lambda n: round(100 * n / recipients) if recipients else 0
        return {
            "recipients": recipients,
            "opened": opened,                                   # members who opened it at least once
            "open_rate": rate(opened),                          # % of recipients
            "views": counts['opened'],                          # every time it was opened
            "clicks": counts['click'],                          # every link followed
            "clickers": len(people['click']),                   # members who followed a link
            "click_rate": rate(len(people['click'])),
            "read_complete": len(people['read_complete']),      # members who reached the end
            "popup_shown": counts['popup_shown'],
            "popup_opened": counts['popup_opened'],
            "popup_dismissed": counts['popup_dismissed'],
            "archived": sum(1 for m in messages if m.archived),
        }


class InboxMessage(db.Model):
    """
    InboxMessage Model: one newsletter in one member's inbox

    Attributes:
        id (Column): Primary key (the inbox address: /inbox/?id=<id>).
        newsletter_id, user_id (Column): What was sent to whom (unique together).
        delivered_at (Column): When it arrived.
        opened_at (Column): First time the member opened it (None = unread).
        last_opened_at (Column): Latest time they opened it.
        open_count (Column): How many times they opened it.
        popup_shown_at (Column): When the "new newsletter" pop-up was shown (so it only pops up once).
        archived (Column): The member moved it out of their inbox.
    """
    __tablename__ = 'inbox_messages'
    __table_args__ = (db.UniqueConstraint('newsletter_id', 'user_id', name='uq_inbox_newsletter_user'),)

    id = db.Column(db.Integer, primary_key=True)
    newsletter_id = db.Column(db.Integer, db.ForeignKey('newsletters.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    delivered_at = db.Column(db.DateTime, nullable=False, default=now)
    opened_at = db.Column(db.DateTime, nullable=True)
    last_opened_at = db.Column(db.DateTime, nullable=True)
    open_count = db.Column(db.Integer, nullable=False, default=0)
    popup_shown_at = db.Column(db.DateTime, nullable=True)
    archived = db.Column(db.Boolean, nullable=False, default=False)

    @property
    def is_read(self):
        return self.opened_at is not None

    def mark_opened(self):
        """ The member opened it: count the view and log it """
        when = now()
        self.opened_at = self.opened_at or when
        self.last_opened_at = when
        self.open_count = (self.open_count or 0) + 1
        db.session.add(NewsletterEvent(newsletter_id=self.newsletter_id, user_id=self.user_id, type='opened', created_at=when))
        db.session.commit()
        return self

    def set_flags(self, read=None, archived=None):
        """ Mark read / unread, archive / unarchive (marking read here is not counted as a view) """
        if read is not None:
            self.opened_at = (self.opened_at or now()) if read else None
        if archived is not None:
            self.archived = bool(archived)
        db.session.commit()
        return self

    def log(self, event_type, detail=None):
        """ Store an interaction the site reported (CLIENT_EVENTS) """
        when = now()
        if event_type == 'popup_shown':
            self.popup_shown_at = self.popup_shown_at or when
        db.session.add(NewsletterEvent(newsletter_id=self.newsletter_id, user_id=self.user_id, type=event_type,
                                       detail=(detail or '')[:512] or None, created_at=when))
        db.session.commit()
        return self

    def read(self, with_body=False):
        data = {
            "id": self.id,
            "newsletter": self.newsletter.read(with_body=with_body),
            "delivered_at": iso(self.delivered_at),
            "opened_at": iso(self.opened_at),
            "read": self.is_read,
            "archived": self.archived,
        }
        return data


class NewsletterEvent(db.Model):
    """
    NewsletterEvent Model: one view or interaction, for the admin's stats

    Attributes:
        id (Column): Primary key.
        newsletter_id (Column): Which newsletter.
        user_id (Column): Which member (None once their account is deleted; the event still counts).
        type (Column): One of EVENT_TYPES.
        detail (Column): Extra information: the link followed, for "click".
        created_at (Column): When it happened.
    """
    __tablename__ = 'newsletter_events'

    id = db.Column(db.Integer, primary_key=True)
    newsletter_id = db.Column(db.Integer, db.ForeignKey('newsletters.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    type = db.Column(db.String(32), nullable=False)
    detail = db.Column(db.String(512), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=now)

    def read(self):
        return {"type": self.type, "detail": self.detail or "", "user_id": self.user_id, "created_at": iso(self.created_at)}


def forget_user(user_id):
    """ Before a user is deleted: empty their inbox and keep their past events anonymously """
    InboxMessage.query.filter_by(user_id=user_id).delete()
    NewsletterEvent.query.filter_by(user_id=user_id).update({NewsletterEvent.user_id: None})
    db.session.commit()


def initNewsletters():
    """ Create the newsletters, inbox_messages and newsletter_events tables """
    with app.app_context():
        db.create_all()
