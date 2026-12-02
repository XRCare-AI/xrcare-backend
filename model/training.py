""" XR training sessions (same pattern as model/contact.py)

One row per practice session a user runs in the XRCare headset. Two trainings are tracked:
    cpr  CPR learning: adult chest compressions with real-time feedback
    iv   IV machine regulation: programming and running an infusion pump

Every session records what XRCare's AI co-pilot measures during a scenario:
    score             0-100 overall result
    duration_seconds  time in the scenario
    steps_done/total  checklist steps completed
    errors_made       every mistake in the session
    errors_caught     mistakes the trainee noticed and fixed on their own (the rest were flagged by the AI)
    ai_prompts        times the co-pilot stepped in with guidance
    errors            {error_type: count} breakdown of errors_made
    metrics           skill measures for that training (METRICS below)

Labels for trainings, metrics and error types are site wording, so they live in the frontend (_data/site.yml
"trainings"); this file only uses their keys. Keep METRICS and ERROR_TYPES in step with that file.
"""
import json
import random
from datetime import datetime, timedelta, timezone

from __init__ import app, db
from model.user import User


TRAININGS = ('cpr', 'iv')

# Skill measures per training (keys only; labels, units and targets are in the frontend)
METRICS = {
    'cpr': ('compression_rate', 'depth_accuracy', 'recoil', 'compression_fraction', 'time_to_compressions'),
    'iv': ('programming_accuracy', 'verification', 'line_trace', 'alarm_response', 'time_to_infusion'),
}
ERROR_TYPES = {
    'cpr': ('too_shallow', 'rate_off', 'incomplete_recoil', 'long_pause', 'hand_position'),
    'iv': ('wrong_rate', 'vtbi_mismatch', 'skipped_line_trace', 'missed_id_check', 'alarm_unresolved'),
}
SCENARIOS = {
    'cpr': ('Adult cardiac arrest, single rescuer', 'Adult cardiac arrest, two rescuers', 'In-hospital arrest with AED'),
    'iv': ('Maintenance fluids, primary line', 'Antibiotic piggyback', 'Heparin infusion, weight-based'),
}
STEPS_TOTAL = {'cpr': 12, 'iv': 16}


class TrainingSession(db.Model):
    """
    TrainingSession Model

    Attributes:
        id (Column): Primary key.
        user_id (Column): The user who trained.
        _training (Column): "cpr" or "iv".
        _scenario (Column): The scenario played.
        started_at (Column): When the session began.
        duration_seconds, score, steps_done, steps_total, errors_made, errors_caught, ai_prompts (Column): see above.
        _errors (Column): JSON {error_type: count}.
        _metrics (Column): JSON {metric: value}.
    """
    __tablename__ = 'training_sessions'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    _training = db.Column(db.String(16), nullable=False)
    _scenario = db.Column(db.String(255), nullable=False)
    started_at = db.Column(db.DateTime, nullable=False)
    duration_seconds = db.Column(db.Integer, nullable=False)
    score = db.Column(db.Integer, nullable=False)
    steps_done = db.Column(db.Integer, nullable=False)
    steps_total = db.Column(db.Integer, nullable=False)
    errors_made = db.Column(db.Integer, nullable=False)
    errors_caught = db.Column(db.Integer, nullable=False)
    ai_prompts = db.Column(db.Integer, nullable=False)
    _errors = db.Column(db.Text, nullable=False, default='{}')
    _metrics = db.Column(db.Text, nullable=False, default='{}')

    def __init__(self, user_id, training, scenario, started_at, duration_seconds, score, steps_done, steps_total,
                 errors_made, errors_caught, ai_prompts, errors, metrics):
        self.user_id = user_id
        self._training = training
        self._scenario = scenario
        self.started_at = started_at
        self.duration_seconds = duration_seconds
        self.score = score
        self.steps_done = steps_done
        self.steps_total = steps_total
        self.errors_made = errors_made
        self.errors_caught = errors_caught
        self.ai_prompts = ai_prompts
        self._errors = json.dumps(errors)
        self._metrics = json.dumps(metrics)

    def read(self):
        return {
            "id": self.id,
            "training": self._training,
            "scenario": self._scenario,
            "started_at": self.started_at.replace(tzinfo=timezone.utc).isoformat(),
            "duration_seconds": self.duration_seconds,
            "score": self.score,
            "steps_done": self.steps_done,
            "steps_total": self.steps_total,
            "errors_made": self.errors_made,
            "errors_caught": self.errors_caught,
            "ai_prompts": self.ai_prompts,
            "errors": json.loads(self._errors or '{}'),
            "metrics": json.loads(self._metrics or '{}'),
        }

    @staticmethod
    def for_user(user):
        """ A user's sessions grouped by training, oldest first """
        rows = TrainingSession.query.filter_by(user_id=user.id).order_by(TrainingSession.started_at).all()
        return {key: [r.read() for r in rows if r._training == key] for key in TRAININGS}

    @staticmethod
    def summaries():
        """ Admin view: every user with a short summary per training (see summarize()), by name """
        rows = TrainingSession.query.order_by(TrainingSession.started_at).all()
        by_user = {}
        for row in rows:
            by_user.setdefault(row.user_id, []).append(row)
        result = []
        for user in User.query.order_by(User._name).all():
            mine = by_user.get(user.id, [])
            result.append({
                "uid": user.uid,
                "name": user.name,
                "role": user.role,
                "trainings": {key: summarize([r for r in mine if r._training == key]) for key in TRAININGS},
            })
        return result


def summarize(rows):
    """ One user's sessions of one training (oldest first) in a few numbers:
        sessions     how many sessions they ran
        completed    sessions where every checklist step was done
        avg_score    average score over all sessions (None with no sessions)
        last_score   score of the latest session
        catch_rate   share of their errors they caught themselves, 0-100
        last_at      when the latest session started """
    made = sum(r.errors_made for r in rows)
    return {
        "sessions": len(rows),
        "completed": sum(1 for r in rows if r.steps_done >= r.steps_total),
        "avg_score": round(sum(r.score for r in rows) / len(rows)) if rows else None,
        "last_score": rows[-1].score if rows else None,
        "catch_rate": round(100 * sum(r.errors_caught for r in rows) / made) if made else None,
        "last_at": rows[-1].started_at.replace(tzinfo=timezone.utc).isoformat() if rows else None,
    }


# ---------------------------------------------------------------------------------------------------------------
# Simulated data: three weeks of practice for the demo account, improving over time
# ---------------------------------------------------------------------------------------------------------------

def _between(rng, low, high, digits=0):
    value = rng.uniform(low, high)
    return round(value, digits) if digits else int(round(value))


def _session(rng, user_id, training, started_at, progress):
    """ One plausible session. progress runs 0 (first day) to 1 (last day): errors fall, accuracy rises. """
    skill = min(1.0, max(0.0, progress + rng.uniform(-0.15, 0.15)))   # good and bad days
    weights = {
        'cpr': {'too_shallow': 3.0, 'rate_off': 2.0, 'incomplete_recoil': 2.2, 'long_pause': 1.4, 'hand_position': 0.8},
        'iv': {'wrong_rate': 2.4, 'vtbi_mismatch': 1.6, 'skipped_line_trace': 2.6, 'missed_id_check': 1.2,
               'alarm_unresolved': 1.0},
    }[training]
    # Errors: ~9 early on, ~2 by the end
    errors_made = max(0, round(9 - 7 * skill + rng.uniform(-1.2, 1.2)))
    errors = {key: 0 for key in ERROR_TYPES[training]}
    for _ in range(errors_made):
        errors[rng.choices(list(weights), weights=list(weights.values()))[0]] += 1
    # Share caught by the trainee rises from ~25% to ~80%; the AI flags the rest
    errors_caught = min(errors_made, round(errors_made * (0.25 + 0.55 * skill + rng.uniform(-0.08, 0.08))))
    steps_total = STEPS_TOTAL[training]
    steps_done = min(steps_total, round(steps_total * (0.72 + 0.28 * skill + rng.uniform(-0.03, 0.03))))
    score = max(40, min(100, round(58 + 38 * skill - 1.5 * (errors_made - errors_caught) + rng.uniform(-3, 3))))
    ai_prompts = max(0, round(7 - 6 * skill + rng.uniform(-1, 1)))

    if training == 'cpr':
        # Rate drifts into the 100-120 target band; depth, recoil and compression fraction climb
        rate = 132 - 22 * skill + rng.uniform(-4, 4) if rng.random() < 0.6 else 96 + 12 * skill + rng.uniform(-3, 3)
        metrics = {
            'compression_rate': round(rate),
            'depth_accuracy': _between(rng, 52 + 38 * skill, 58 + 38 * skill),
            'recoil': _between(rng, 60 + 32 * skill, 66 + 32 * skill),
            'compression_fraction': _between(rng, 62 + 24 * skill, 66 + 24 * skill),
            'time_to_compressions': _between(rng, 24 - 14 * skill, 30 - 16 * skill),
        }
        duration = _between(rng, 420, 660)
    else:
        metrics = {
            'programming_accuracy': _between(rng, 68 + 30 * skill, 72 + 28 * skill),
            'verification': _between(rng, 60 + 38 * skill, 66 + 34 * skill),
            'line_trace': _between(rng, 50 + 48 * skill, 58 + 42 * skill),
            'alarm_response': _between(rng, 38 - 26 * skill, 46 - 30 * skill),
            'time_to_infusion': _between(rng, 340 - 150 * skill, 380 - 160 * skill),
        }
        duration = _between(rng, 600, 960)
    for key in metrics:
        if key not in ('compression_rate', 'time_to_compressions', 'alarm_response', 'time_to_infusion'):
            metrics[key] = min(100, metrics[key])

    return TrainingSession(
        user_id=user_id, training=training, scenario=rng.choice(SCENARIOS[training][:1 + round(2 * progress)]),
        started_at=started_at, duration_seconds=duration, score=score, steps_done=steps_done, steps_total=steps_total,
        errors_made=errors_made, errors_caught=errors_caught, ai_prompts=ai_prompts, errors=errors, metrics=metrics)


def simulate_sessions(user, days=21, seed=7):
    """ Add `days` of practice ending today: 4-5 CPR and 3-4 IV sessions a week, mostly on weekdays """
    rng = random.Random(seed)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first = today - timedelta(days=days - 1)
    sessions = []
    for offset in range(days):
        day = first + timedelta(days=offset)
        weekend = day.weekday() >= 5
        progress = offset / (days - 1)
        for training, chance in (('cpr', 0.72), ('iv', 0.55)):
            if rng.random() < (chance * (0.35 if weekend else 1)):
                # Before a shift, at lunch or after work, Pacific time (stored as UTC: +8 hours)
                hour = rng.choice((7, 8, 12, 13, 17, 18, 19)) + 8
                started = day + timedelta(hours=hour, minutes=rng.randrange(60))
                if started > now:
                    continue
                sessions.append(_session(rng, user.id, training, started, progress))
    db.session.add_all(sessions)
    db.session.commit()
    return len(sessions)


# The account that gets simulated training history (Adya's seeded account in __init__.py)
DEMO_TRAINEE = 'adyashipekar'


def initTrainings():
    """ Create the training_sessions table and, the first time, three weeks of sessions for the demo trainee """
    with app.app_context():
        db.create_all()
        user = User.query.filter_by(_uid=DEMO_TRAINEE).first()
        if user is not None and TrainingSession.query.filter_by(user_id=user.id).count() == 0:
            simulate_sessions(user)
