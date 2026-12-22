"""
SQLAlchemy models. See PLAN.md "Data model" for where this is headed.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from flask_login import UserMixin
from sqlalchemy import text
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db

UNIT_CHOICES = ("lb", "kg")
DEFAULT_UNIT = "lb"


def format_target(sets: int, rep_min: int, rep_max: int) -> str:
    """e.g. "3 × 8–10", or "3 × 8" when the range is one number."""
    reps = str(rep_min) if rep_min == rep_max else f"{rep_min}–{rep_max}"
    return f"{sets} × {reps}"


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    # Display/entry preference only. Logged sets store their own unit, so
    # flipping this never rewrites history.
    unit_pref = db.Column(db.String(2), nullable=False, default=DEFAULT_UNIT)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # "Not now" on Today's "Build me a plan" card.
    plan_card_hidden_at = db.Column(db.DateTime, nullable=True)

    training_profile = db.relationship(
        "TrainingProfile", uselist=False, cascade="all, delete-orphan",
        backref="user",
    )

    def set_password(self, password: str) -> None:
        # Werkzeug 3 defaults to scrypt, which macOS system Python (LibreSSL)
        # lacks, so pbkdf2 is pinned explicitly.
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.name.strip() else self.name

    def __repr__(self) -> str:
        return f"<User {self.email!r} (id={self.id})>"


class Exercise(db.Model):
    """A movement in the library. Tag values come from exercise_vocab.

    Global exercises (owner_user_id NULL) are managed by seed_exercises.py;
    custom ones belong to a single user. Slugs are unique across both;
    custom slugs live in their own `u<id>-` space (app.CUSTOM_SLUG_RE).
    """
    __tablename__ = "exercises"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(80), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    movement_pattern = db.Column(db.String(32), nullable=False, index=True)
    primary_muscles = db.Column(db.JSON, nullable=False, default=list)
    secondary_muscles = db.Column(db.JSON, nullable=False, default=list)
    equipment = db.Column(db.JSON, nullable=False, default=list)
    stresses = db.Column(db.JSON, nullable=False, default=list)
    difficulty = db.Column(db.Integer, nullable=False)
    is_compound = db.Column(db.Boolean, nullable=False)
    # NULL increments mean the exercise progresses by reps, not load.
    increment_lb = db.Column(db.Float, nullable=True)
    increment_kg = db.Column(db.Float, nullable=True)
    is_custom = db.Column(db.Boolean, nullable=False, default=False)
    owner_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    # Set instead of deleting a custom exercise with logged sets: hidden from
    # lists, the picker, and plans, but past workouts still point at it.
    archived_at = db.Column(db.DateTime, nullable=True)

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    @property
    def is_bodyweight(self) -> bool:
        return not self.equipment

    @property
    def weight_is_optional(self) -> bool:
        """Rep-progressed moves (push-ups, pull-ups, planks) can be logged
        without a weight; any weight entered is added load."""
        return self.increment_lb is None

    def increment_for(self, unit: str):
        return self.increment_kg if unit == "kg" else self.increment_lb

    def __repr__(self) -> str:
        return f"<Exercise {self.slug!r} (id={self.id})>"


class Workout(db.Model):
    """One training session. finished_at NULL means in progress."""
    __tablename__ = "workouts"
    __table_args__ = (
        # Backstops the "resume instead of start a second" rule against a
        # double-tapped Start button.
        db.Index(
            "uq_one_open_workout_per_user", "user_id", unique=True,
            sqlite_where=text("finished_at IS NULL"),
            postgresql_where=text("finished_at IS NULL"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    started_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    finished_at = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    # The template it was started from. SQLite doesn't enforce the
    # ON DELETE here, so deleting a template nulls this in app code.
    template_id = db.Column(
        db.Integer, db.ForeignKey("templates.id", ondelete="SET NULL"), nullable=True,
    )
    # The plan day it was started from (5E). Plans are abandoned, never
    # deleted, so this keeps pointing at a real day.
    program_day_id = db.Column(
        db.Integer, db.ForeignKey("program_days.id", ondelete="SET NULL"), nullable=True,
    )

    user = db.relationship("User", backref=db.backref("workouts", lazy="dynamic"))
    template = db.relationship("Template")
    program_day = db.relationship("ProgramDay")
    exercises = db.relationship(
        "WorkoutExercise", backref="workout",
        order_by="WorkoutExercise.position",
        cascade="all, delete-orphan",
    )

    @property
    def is_open(self) -> bool:
        return self.finished_at is None

    @property
    def duration(self):
        return (self.finished_at or datetime.utcnow()) - self.started_at

    @property
    def set_count(self) -> int:
        return sum(len(we.sets) for we in self.exercises)

    def prune_unlogged(self) -> int:
        """Drop sets that weren't actually logged, then exercises left with
        no sets. Returns the number of sets kept."""
        for we in list(self.exercises):
            for s in list(we.sets):
                if not s.is_logged:
                    we.sets.remove(s)
            if not we.sets:
                self.exercises.remove(we)
        return self.set_count

    def __repr__(self) -> str:
        return f"<Workout id={self.id} user={self.user_id} open={self.is_open}>"


class WorkoutExercise(db.Model):
    """An exercise within a workout, so it keeps its place before any sets
    are logged."""
    __tablename__ = "workout_exercises"

    id = db.Column(db.Integer, primary_key=True)
    workout_id = db.Column(
        db.Integer, db.ForeignKey("workouts.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    exercise_id = db.Column(db.Integer, db.ForeignKey("exercises.id"), nullable=False)
    position = db.Column(db.Integer, nullable=False)
    # Copied from the template (or plan) it started from, so editing that
    # later doesn't rewrite this workout. All NULL for exercises added by hand.
    target_sets = db.Column(db.Integer, nullable=True)
    target_rep_min = db.Column(db.Integer, nullable=True)
    target_rep_max = db.Column(db.Integer, nullable=True)

    exercise = db.relationship("Exercise")
    sets = db.relationship(
        "WorkoutSet", backref="workout_exercise",
        order_by="WorkoutSet.position",
        cascade="all, delete-orphan",
    )

    @property
    def target(self):
        if self.target_sets is None:
            return None
        return format_target(self.target_sets, self.target_rep_min, self.target_rep_max)


class WorkoutSet(db.Model):
    __tablename__ = "workout_sets"

    id = db.Column(db.Integer, primary_key=True)
    # Generated by the client in Phase 9 so a retried offline sync can't
    # insert the same set twice.
    client_id = db.Column(
        db.String(36), unique=True, nullable=False,
        default=lambda: str(uuid.uuid4()),
    )
    workout_exercise_id = db.Column(
        db.Integer, db.ForeignKey("workout_exercises.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    weight = db.Column(db.Float, nullable=True)
    # Stored per set so changing the user's unit preference never rewrites history.
    unit = db.Column(db.String(2), nullable=False, default=DEFAULT_UNIT)
    reps = db.Column(db.Integer, nullable=True)
    completed = db.Column(db.Boolean, nullable=False, default=False)
    is_warmup = db.Column(db.Boolean, nullable=False, default=False)
    # Shown greyed out (last time's numbers, or the row above). They only
    # become weight/reps when the row is touched, so a row you skipped is
    # still blank and dropped on finish.
    suggested_weight = db.Column(db.Float, nullable=True)
    suggested_reps = db.Column(db.Integer, nullable=True)
    logged_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    @property
    def is_logged(self) -> bool:
        """Kept on finish: has reps, and a weight unless the exercise is
        rep-progressed. Checked-off state doesn't matter."""
        if not self.reps or self.reps <= 0:
            return False
        if self.weight is None:
            return self.workout_exercise.exercise.weight_is_optional
        return self.weight >= 0


class Template(db.Model):
    """A reusable routine: exercises with target sets and a rep range, no
    weights. Phase 5's plan generator produces the same shape."""
    __tablename__ = "templates"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name = db.Column(db.String(60), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    exercises = db.relationship(
        "TemplateExercise", backref="template",
        order_by="TemplateExercise.position",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Template {self.name!r} (id={self.id})>"


class TemplateExercise(db.Model):
    __tablename__ = "template_exercises"

    id = db.Column(db.Integer, primary_key=True)
    template_id = db.Column(
        db.Integer, db.ForeignKey("templates.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    exercise_id = db.Column(db.Integer, db.ForeignKey("exercises.id"), nullable=False)
    sets = db.Column(db.Integer, nullable=False)
    rep_min = db.Column(db.Integer, nullable=False)
    rep_max = db.Column(db.Integer, nullable=False)
    rest_seconds = db.Column(db.Integer, nullable=True)

    exercise = db.relationship("Exercise")

    @property
    def target(self) -> str:
        return format_target(self.sets, self.rep_min, self.rep_max)


class TrainingProfile(db.Model):
    """Questionnaire answers the plan builder reads. Values come from
    planner.vocab; `equipment` is resolved from `equipment_choice` on save,
    so the generator never needs to know about profiles."""
    __tablename__ = "training_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, unique=True,
    )
    goal = db.Column(db.String(16), nullable=False)
    experience = db.Column(db.String(16), nullable=False)
    days_per_week = db.Column(db.Integer, nullable=False)
    minutes_per_session = db.Column(db.Integer, nullable=False)
    equipment_choice = db.Column(db.String(16), nullable=False)
    equipment = db.Column(db.JSON, nullable=False, default=list)
    limitations = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow,
                           onupdate=datetime.utcnow, nullable=False)

    def __repr__(self) -> str:
        return f"<TrainingProfile user={self.user_id} {self.goal} {self.days_per_week}d>"


PROGRAM_ACTIVE = "active"
PROGRAM_FINISHED = "finished"
PROGRAM_ABANDONED = "abandoned"
PROGRAM_STATUSES = (PROGRAM_ACTIVE, PROGRAM_FINISHED, PROGRAM_ABANDONED)


class Program(db.Model):
    """A generated plan (5D1, programs.build_program). Like a template with
    days, plus what it was built from: the answers, the rules version, the
    seed, and the planner's reasons, so "Why this plan" explains this plan
    even after the rules change. Never edited after building except by a
    slot swap (5F); new answers mean a new program."""
    __tablename__ = "programs"
    __table_args__ = (
        # Backstops "one active plan per user" against a double-tapped Build.
        db.Index(
            "uq_one_active_program_per_user", "user_id", unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name = db.Column(db.String(60), nullable=False)
    status = db.Column(db.String(16), nullable=False, default=PROGRAM_ACTIVE)
    inputs_snapshot = db.Column(db.JSON, nullable=False)
    rules_version = db.Column(db.Integer, nullable=False)
    # Text: planner seeds use all 64 bits, past SQLite's signed INTEGER.
    seed = db.Column(db.String(20), nullable=False)
    reasons = db.Column(db.JSON, nullable=False, default=list)
    start_date = db.Column(db.Date, nullable=False)
    weeks = db.Column(db.Integer, nullable=False, default=8)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    user = db.relationship("User", backref=db.backref("programs", lazy="dynamic"))
    days = db.relationship(
        "ProgramDay", backref="program",
        order_by="ProgramDay.position",
        cascade="all, delete-orphan",
    )

    @property
    def is_active(self) -> bool:
        return self.status == PROGRAM_ACTIVE

    def finished_workouts(self):
        """Finished workouts started from this plan's days, oldest first."""
        return (Workout.query
                .join(ProgramDay, Workout.program_day_id == ProgramDay.id)
                .filter(ProgramDay.program_id == self.id, Workout.finished_at.isnot(None))
                .order_by(Workout.finished_at, Workout.id))

    def next_day(self) -> "ProgramDay":
        """The rotation, not the calendar: the day after the last one you
        finished, wrapping around; day 1 before any. A missed day waits."""
        last = self.finished_workouts().order_by(None).order_by(
            Workout.finished_at.desc(), Workout.id.desc()).first()
        if last is None:
            return self.days[0]
        position = next(i for i, d in enumerate(self.days) if d.id == last.program_day_id)
        return self.days[(position + 1) % len(self.days)]

    def week_number(self) -> int:
        """Finished sessions ÷ days per week, counting from week 1, never
        past the plan's length."""
        done = self.finished_workouts().count()
        return min(done // len(self.days) + 1, self.weeks)

    def __repr__(self) -> str:
        return f"<Program {self.name!r} user={self.user_id} {self.status}>"


class ProgramDay(db.Model):
    __tablename__ = "program_days"

    id = db.Column(db.Integer, primary_key=True)
    program_id = db.Column(
        db.Integer, db.ForeignKey("programs.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(30), nullable=False)

    slots = db.relationship(
        "ProgramSlot", backref="day",
        order_by="ProgramSlot.position",
        cascade="all, delete-orphan",
    )


class ProgramSlot(db.Model):
    """One exercise of a plan day with its targets. `position` is the
    planner's slot position, so a dropped slot leaves a gap that its
    "dropped" reason points at."""
    __tablename__ = "program_slots"

    id = db.Column(db.Integer, primary_key=True)
    program_day_id = db.Column(
        db.Integer, db.ForeignKey("program_days.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    position = db.Column(db.Integer, nullable=False)
    exercise_id = db.Column(db.Integer, db.ForeignKey("exercises.id"), nullable=False)
    # The slot's pattern, which differs from the exercise's after a fallback.
    movement_pattern = db.Column(db.String(32), nullable=False)
    role = db.Column(db.String(16), nullable=False)
    sets = db.Column(db.Integer, nullable=False)
    rep_min = db.Column(db.Integer, nullable=False)
    rep_max = db.Column(db.Integer, nullable=False)
    rest_seconds = db.Column(db.Integer, nullable=False)
    progression_model = db.Column(db.String(16), nullable=False)
    # Phase 7 (progression) fills these; NULL until then.
    target_weight = db.Column(db.Float, nullable=True)
    target_unit = db.Column(db.String(2), nullable=True)

    exercise = db.relationship("Exercise")

    @property
    def target(self) -> str:
        return format_target(self.sets, self.rep_min, self.rep_max)
