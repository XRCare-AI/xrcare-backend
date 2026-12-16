""" Newsletter and inbox API (model/newsletter.py)

Members (any logged-in user):
GET    /api/inbox                     {messages, unread}: the inbox, newest first (?box=archived for archived ones)
PUT    /api/inbox                     {read: true}: mark every message read
GET    /api/inbox/summary             {unread, popup, more}: for the header badge and the "new newsletter" pop-up
GET    /api/inbox/<id>                one message with its body (counts a view)
PUT    /api/inbox/<id>                {read?, archived?}
POST   /api/inbox/<id>/events         {type, detail?}: report an interaction (model/newsletter.py CLIENT_EVENTS)

Admins:
GET    /api/newsletters               every newsletter with its stats, newest first
GET    /api/newsletters/members       every member {id, name, uid}, for choosing who gets a newsletter
                                      (members only: admins write newsletters and never get them)
POST   /api/newsletters               new draft {title, body, summary?, article_slug?, author?}
                                      or {from_article: <slug>} to start from an article
GET    /api/newsletters/<id>          one newsletter with its body and stats
PUT    /api/newsletters/<id>          change any of those fields
DELETE /api/newsletters/<id>          delete it (and take it out of every inbox)
POST   /api/newsletters/<id>/send     send it: {} to every member, or {user_ids: [...]} to just those members
                                      (sending again only reaches members who don't have it yet)
GET    /api/newsletters/<id>/stats    stats, one row per recipient, links clicked and views per day
"""
from collections import Counter

from flask import Blueprint, request, jsonify, g
from flask_restful import Api, Resource

from __init__ import db
from api.jwt_authorize import token_required
from model.article import Article
from model.newsletter import Newsletter, InboxMessage, NewsletterEvent, CLIENT_EVENTS, iso
from model.user import User


newsletter_api = Blueprint('newsletter_api', __name__, url_prefix='/api')
api = Api(newsletter_api)


def my_message(message_id):
    """ The current user's inbox message, or None (someone else's message is "not found", never "forbidden") """
    message = db.session.get(InboxMessage, message_id)
    return message if message is not None and message.user_id == g.current_user.id else None


def unread_count(user):
    return InboxMessage.query.filter_by(user_id=user.id, archived=False, opened_at=None).count()


def members():
    """ Everyone who gets newsletters: every account except admins (they write them), by name """
    return [u for u in User.query.order_by(User._name).all() if not u.is_admin()]


def find_newsletter(newsletter_id):
    return db.session.get(Newsletter, newsletter_id)


def with_stats(newsletter, with_body=False):
    return {**newsletter.read(with_body=with_body), "stats": newsletter.stats()}


class InboxAPI:
    class _Inbox(Resource):
        @token_required()
        def get(self):
            archived = request.args.get('box') == 'archived'
            messages = (InboxMessage.query.filter_by(user_id=g.current_user.id, archived=archived)
                        .order_by(InboxMessage.delivered_at.desc(), InboxMessage.id.desc()).all())
            return jsonify({"messages": [m.read() for m in messages], "unread": unread_count(g.current_user)})

        @token_required()
        def put(self):
            body = request.get_json(silent=True) or {}
            if body.get('read') is not True:
                return {"message": "Send {read: true} to mark everything read"}, 400
            for message in InboxMessage.query.filter_by(user_id=g.current_user.id, opened_at=None).all():
                message.set_flags(read=True)
            return jsonify({"unread": unread_count(g.current_user)})

    class _Summary(Resource):
        @token_required()
        def get(self):
            """ The unread count, and the newest message whose pop-up hasn't been shown yet """
            waiting = (InboxMessage.query
                       .filter_by(user_id=g.current_user.id, archived=False, opened_at=None, popup_shown_at=None)
                       .order_by(InboxMessage.delivered_at.desc(), InboxMessage.id.desc()).all())
            return jsonify({
                "unread": unread_count(g.current_user),
                "popup": waiting[0].read() if waiting else None,
                "more": max(len(waiting) - 1, 0),
            })

    class _Message(Resource):
        @token_required()
        def get(self, message_id):
            message = my_message(message_id)
            if message is None:
                return {"message": "Message not found"}, 404
            message.mark_opened()
            data = message.read(with_body=True)
            slug = message.newsletter._article_slug
            article = Article.query.filter_by(_slug=slug).first() if slug else None
            data["article"] = {"slug": article.slug, "title": article._title} if article else None
            data["unread"] = unread_count(g.current_user)
            return jsonify(data)

        @token_required()
        def put(self, message_id):
            message = my_message(message_id)
            if message is None:
                return {"message": "Message not found"}, 404
            body = request.get_json(silent=True) or {}
            for key in ('read', 'archived'):
                if key in body and not isinstance(body[key], bool):
                    return {"message": f"{key} must be true or false"}, 400
            message.set_flags(read=body.get('read'), archived=body.get('archived'))
            return jsonify({**message.read(), "unread": unread_count(g.current_user)})

    class _Events(Resource):
        @token_required()
        def post(self, message_id):
            message = my_message(message_id)
            if message is None:
                return {"message": "Message not found"}, 404
            body = request.get_json(silent=True) or {}
            event_type = body.get('type')
            if event_type not in CLIENT_EVENTS:
                return {"message": f"type must be one of: {', '.join(sorted(CLIENT_EVENTS))}"}, 400
            detail = body.get('detail')
            if detail is not None and not isinstance(detail, str):
                return {"message": "detail must be text"}, 400
            if event_type == 'click' and not (detail or '').strip():
                return {"message": "A click needs the link in detail"}, 400
            message.log(event_type, detail)
            return {"message": "Logged"}, 201

    api.add_resource(_Inbox, '/inbox')
    api.add_resource(_Summary, '/inbox/summary')
    api.add_resource(_Message, '/inbox/<int:message_id>')
    api.add_resource(_Events, '/inbox/<int:message_id>/events')


class NewsletterAPI:
    class _List(Resource):
        @token_required("Admin")
        def get(self):
            newsletters = Newsletter.query.order_by(Newsletter.created_at.desc(), Newsletter.id.desc()).all()
            return jsonify([with_stats(n) for n in newsletters])

        @token_required("Admin")
        def post(self):
            body = request.get_json(silent=True) or {}
            slug = body.get('from_article')
            if slug:
                # Start from one of the site's articles: its title, excerpt and body, with a link back to it
                article = Article.query.filter_by(_slug=str(slug)).first()
                if article is None:
                    return {"message": "Article not found"}, 404
                body = {'title': article._title, 'summary': article._excerpt, 'body': article._body,
                        'article_slug': article.slug, 'author': article._author, **{
                            k: v for k, v in body.items() if k in Newsletter.EDITABLE and v}}
            error = Newsletter.validate(body, creating=True)
            if error:
                return {"message": error}, 400
            fields = {k: body[k] for k in Newsletter.EDITABLE if body.get(k) is not None}
            fields.setdefault('author', g.current_user.name)
            newsletter = Newsletter(**fields, created_by=g.current_user.id).create()
            return with_stats(newsletter, with_body=True), 201

    class _One(Resource):
        @token_required("Admin")
        def get(self, newsletter_id):
            newsletter = find_newsletter(newsletter_id)
            if newsletter is None:
                return {"message": "Newsletter not found"}, 404
            return jsonify(with_stats(newsletter, with_body=True))

        @token_required("Admin")
        def put(self, newsletter_id):
            newsletter = find_newsletter(newsletter_id)
            if newsletter is None:
                return {"message": "Newsletter not found"}, 404
            body = request.get_json(silent=True) or {}
            error = Newsletter.validate(body)
            if error:
                return {"message": error}, 400
            return jsonify(with_stats(newsletter.update(body), with_body=True))

        @token_required("Admin")
        def delete(self, newsletter_id):
            newsletter = find_newsletter(newsletter_id)
            if newsletter is None:
                return {"message": "Newsletter not found"}, 404
            newsletter.delete()
            return {"message": f"Deleted newsletter {newsletter_id}"}

    class _Send(Resource):
        @token_required("Admin")
        def post(self, newsletter_id):
            newsletter = find_newsletter(newsletter_id)
            if newsletter is None:
                return {"message": "Newsletter not found"}, 404
            body = request.get_json(silent=True) or {}
            ids = body.get('user_ids')
            if ids is None:
                users = members()
            else:
                if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
                    return {"message": "user_ids must be a list of member ids (leave it out to send to everyone)"}, 400
                users = [u for u in members() if u.id in set(ids)]
                if len(users) != len(set(ids)):
                    return {"message": "Some of those aren't members (deleted accounts, or admins, who don't get newsletters)"}, 400
            added = newsletter.send(users)
            word = 'member' if added == 1 else 'members'
            already = "Every member already has" if ids is None else "The chosen members already have"
            message = f"Sent to {added} {word}." if added else f"{already} this newsletter."
            return jsonify({"message": message, "sent": added, "newsletter": with_stats(newsletter, with_body=True)})

    class _Members(Resource):
        @token_required("Admin")
        def get(self):
            return jsonify([{"id": u.id, "name": u.name, "uid": u.uid} for u in members()])

    class _Stats(Resource):
        @token_required("Admin")
        def get(self, newsletter_id):
            newsletter = find_newsletter(newsletter_id)
            if newsletter is None:
                return {"message": "Newsletter not found"}, 404
            events = newsletter.events.order_by(NewsletterEvent.created_at).all()
            per_user = {}
            for event in events:
                if event.user_id is not None:
                    per_user.setdefault(event.user_id, Counter())[event.type] += 1
            recipients = []
            for message in newsletter.messages.all():
                user = db.session.get(User, message.user_id)
                counts = per_user.get(message.user_id, Counter())
                recipients.append({
                    "name": user.name if user else "Deleted account",
                    "uid": user.uid if user else "",
                    "delivered_at": iso(message.delivered_at),
                    "opened_at": iso(message.opened_at),
                    "last_opened_at": iso(message.last_opened_at),
                    "views": message.open_count,
                    "clicks": counts['click'],
                    "read_complete": counts['read_complete'] > 0,
                    "popup": ("opened" if counts['popup_opened'] else "dismissed" if counts['popup_dismissed']
                              else "shown" if counts['popup_shown'] else ""),
                    "archived": message.archived,
                })
            recipients.sort(key=lambda r: (r["opened_at"] is None, r["name"].lower()))
            links = Counter(e.detail for e in events if e.type == 'click' and e.detail)
            days = Counter(e.created_at.date().isoformat() for e in events if e.type == 'opened')
            return jsonify({
                "newsletter": newsletter.read(),
                "stats": newsletter.stats(),
                "recipients": recipients,
                "links": [{"url": url, "clicks": n} for url, n in links.most_common()],
                "views_by_day": [{"date": d, "views": days[d]} for d in sorted(days)],
            })

    api.add_resource(_List, '/newsletters')
    api.add_resource(_Members, '/newsletters/members')
    api.add_resource(_One, '/newsletters/<int:newsletter_id>')
    api.add_resource(_Send, '/newsletters/<int:newsletter_id>/send')
    api.add_resource(_Stats, '/newsletters/<int:newsletter_id>/stats')
