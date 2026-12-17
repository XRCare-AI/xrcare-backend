"""
XRCare AI API - entry point (same role as Open Coding Society flask main.py)

Run it with:
    python main.py

On start it creates the database (instance/volumes/user_management.db), adds the default users and
articles, and serves the API on http://localhost:8620. The site's own content (pages, wording, menu) lives
in the frontend, so the frontend works without this server except for log in, survey, My Hub, articles,
training history, the contact form and the newsletter inbox.
"""
from flask import render_template

from __init__ import app
from api.admin import admin
from api.ai_keys import ai_keys_api
from api.article import article_api
from api.chat import chat_api
from api.contact import contact_api
from api.direct_message import direct_message_api
from api.newsletter import newsletter_api
from api.training import training_api
from api.user import user_api
from model.api_keys import initApiKeys
from model.article import initArticles
from model.contact import initContacts
from model.direct_message import initDirectMessages
from model.newsletter import initNewsletters
from model.training import initTrainings
from model.user import initUsers


# Register URIs for API endpoints
app.register_blueprint(admin)
app.register_blueprint(user_api)
app.register_blueprint(ai_keys_api)
app.register_blueprint(contact_api)
app.register_blueprint(direct_message_api)
app.register_blueprint(article_api)
app.register_blueprint(chat_api)
app.register_blueprint(training_api)
app.register_blueprint(newsletter_api)


@app.route('/')
def index():
    # Same home page as Open Coding Society flask, with Login in the navbar for admin access
    return render_template('index.html')


# Create the database, default users and articles whenever the app starts (python main.py or gunicorn)
initUsers()
initApiKeys()
initContacts()
initDirectMessages()
initArticles()
initTrainings()
initNewsletters()

if __name__ == "__main__":
    print(f"Database: {app.config['SQLALCHEMY_DATABASE_URI']}")
    print(f"Server running: http://localhost:{app.config['FLASK_PORT']}")
    app.run(debug=True, host="0.0.0.0", port=app.config['FLASK_PORT'], use_reloader=False)
