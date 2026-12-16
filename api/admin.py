""" Admin pages served by the backend itself (same home and login pages as Open Coding Society flask)

Uses a signed Flask session cookie, separate from the frontend's JWT cookie, and only lets Admin users in.
"""
from functools import wraps

from flask import Blueprint, render_template, request, redirect, url_for, session

from model.api_keys import providers_by_user
from model.article import Article
from model.contact import ContactMessage
from model.newsletter import Newsletter
from model.user import User


admin = Blueprint('admin', __name__)


def current_admin():
    ''' The admin logged in to the backend pages, or None '''
    user = User.query.filter_by(_uid=session.get('admin_uid')).first() if session.get('admin_uid') else None
    # A password change (token_version bump) or losing the Admin role ends the session
    if user is None or not user.is_admin() or session.get('token_version') != user.token_version:
        return None
    return user


@admin.app_context_processor
def inject_current_user():
    return {"current_user": current_admin()}


def admin_required(func):
    @wraps(func)
    def decorated(*args, **kwargs):
        if current_admin() is None:
            return redirect(url_for('admin.login', next=request.path))
        return func(*args, **kwargs)
    return decorated


def safe_next(next_page):
    # Only redirect within this site, never to another domain
    if next_page and next_page.startswith('/') and not next_page.startswith('//'):
        return next_page
    return url_for('index')


@admin.route('/login', methods=['GET', 'POST'])
def login():
    next_page = request.values.get('next', '')
    error = None
    if request.method == 'POST':
        login_id = request.form.get('username', '').strip().lower()
        user = User.query.filter((User._uid == login_id) | (User._email == login_id)).first()
        if user is None or not user.is_password(request.form.get('password', '')):
            error = 'Invalid username or password'
        elif not user.is_admin():
            error = 'Admin access only'
        else:
            session.clear()
            session['admin_uid'] = user.uid
            session['token_version'] = user.token_version
            return redirect(safe_next(next_page))
    elif current_admin():
        return redirect(safe_next(next_page))
    return render_template('login.html', error=error, next_page=next_page), (401 if error else 200)


@admin.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))


@admin.route('/users/table2')
@admin_required
def utable():
    columns = [('ID', 'id'), ('Name', 'name'), ('User ID', 'uid'), ('Email', 'email'),
               ('Phone', 'phone'), ('Role', 'role'), ('AI keys', 'ai_keys'), ('Created', 'created')]
    rows = [user.read() for user in User.query.order_by(User.id).all()]
    keys = providers_by_user()   # which providers each user saved a key for: names only, never the keys
    for row in rows:
        row['created'] = (row['created_at'] or '')[:10]
        row['ai_keys'] = ', '.join(name.title() for name in keys.get(row['id'], [])) or 'None'
    return render_template('table.html', title='User Management', columns=columns, rows=rows)


@admin.route('/articles/')
@admin_required
def articles():
    columns = [('ID', 'id'), ('Slug', 'slug'), ('Title', 'title'), ('Author', 'author'), ('Categories', 'category_names'),
               ('Published', 'published'), ('Views', 'views')]
    rows = [article.read() for article in Article.query.order_by(Article._published.desc()).all()]
    for row in rows:
        row['category_names'] = ', '.join(c['name'] for c in row['categories'])
    return render_template('table.html', title='Articles', columns=columns, rows=rows)


@admin.route('/contacts/')
@admin_required
def contacts():
    columns = [('ID', 'id'), ('Name', 'name'), ('Email', 'email'), ('Phone', 'phone'),
               ('Organization', 'organization'),
               ('Comment', 'comment'), ('Handled', 'handled'), ('Received', 'received')]
    rows = [message.read() for message in ContactMessage.query.order_by(ContactMessage.id.desc()).all()]
    for row in rows:
        row['received'] = (row['created_at'] or '')[:10]
    return render_template('table.html', title='Contact Messages', columns=columns, rows=rows)


@admin.route('/newsletters/')
@admin_required
def newsletters():
    columns = [('ID', 'id'), ('Title', 'title'), ('Status', 'status'), ('Sent', 'sent'), ('Recipients', 'recipients'),
               ('Opened', 'opened'), ('Open rate', 'open_rate'), ('Views', 'views'), ('Clicks', 'clicks'),
               ('Read to end', 'read_complete'), ('Pop-up shown / opened / closed', 'popup')]
    rows = []
    for newsletter in Newsletter.query.order_by(Newsletter.created_at.desc()).all():
        row, stats = newsletter.read(), newsletter.stats()
        row.update(stats)
        row['sent'] = (row['sent_at'] or '')[:10]
        row['open_rate'] = f"{stats['open_rate']}%"
        row['popup'] = f"{stats['popup_shown']} / {stats['popup_opened']} / {stats['popup_dismissed']}"
        rows.append(row)
    return render_template('table.html', title='Newsletters', columns=columns, rows=rows)
