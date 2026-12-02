""" Training API: XR training history (same pattern as api/contact.py)

GET /api/trainings             the logged-in user's sessions {user, cpr: [...], iv: [...]}, oldest first
GET /api/trainings?uid=<uid>   Admin only: the same for another user
GET /api/trainings/users       Admin only: every user with a summary per training (model/training.py summarize())
"""
from flask import Blueprint, g, jsonify, request
from flask_restful import Api, Resource

from api.jwt_authorize import token_required
from model.training import TrainingSession
from model.user import User


training_api = Blueprint('training_api', __name__, url_prefix='/api')
api = Api(training_api)


class TrainingAPI:
    class _Sessions(Resource):
        @token_required()
        def get(self):
            user = g.current_user
            uid = (request.args.get('uid') or '').strip().lower()
            if uid and uid != user.uid:
                # Only an admin may look at someone else's training
                if not user.is_admin():
                    return {"message": "Only an admin can see other users' trainings.", "error": "Forbidden"}, 403
                user = User.query.filter_by(_uid=uid).first()
                if user is None:
                    return {"message": "User not found"}, 404
            return jsonify({"user": {"uid": user.uid, "name": user.name}, **TrainingSession.for_user(user)})

    class _Users(Resource):
        @token_required("Admin")
        def get(self):
            return jsonify(TrainingSession.summaries())

    api.add_resource(_Sessions, '/trainings')
    api.add_resource(_Users, '/trainings/users')
