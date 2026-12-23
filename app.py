"""
RepWise — Flask app factory and routes.

Routes are grouped by feature: public pages, auth, then the signed-in app.
See PLAN.md for the roadmap.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import unicodedata
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, redirect, render_template, request, session,
                   url_for)
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import event, inspect as sa_inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from werkzeug.middleware.proxy_fix import ProxyFix

import exercise_vocab
import programs
import records
from extensions import csrf, db, login_manager
from forms import (CUSTOM_EXERCISE_NAME_MAX, CustomExerciseForm, DaysForm, EquipmentForm,
                   ExperienceForm, GoalForm, LimitationsForm, LoginForm, MinutesForm,
                   SignupForm, TemplateNameForm)
from models import (Exercise, ProgramSlot, Template, TemplateExercise, TrainingProfile, User,
                    Workout, WorkoutExercise, WorkoutSet)
from planner import vocab as plan_vocab
from seed_exercises import seed_exercises

load_dotenv()

log = logging.getLogger(__name__)

APP_PHASE = "5D3"

# The browser bar in volt (the icon's background, from scripts/make_icons.py)
# or, in dark mode, the dark header's surface. The splash uses the light
# canvas so it matches the first painted frame. Hex copies of the tokens in
# assets/css/app.css.
THEME_COLOR = "#ff4d1f"
THEME_COLOR_DARK = "#1d1a27"
MANIFEST_BACKGROUND_COLOR = "#f6f3ee"

# The one place a movement pattern gets its color. Full class names, so
# Tailwind's content scan of this file keeps them in the build.
PATTERN_COLORS = {
    "squat": "pattern-legs",
    "hinge": "pattern-legs",
    "single-leg": "pattern-legs",
    "calves": "pattern-legs",
    "horizontal-push": "pattern-push",
    "vertical-push": "pattern-push",
    "horizontal-pull": "pattern-pull",
    "vertical-pull": "pattern-pull",
    "arms": "pattern-arms",
    "core": "pattern-core",
    "conditioning": "pattern-conditioning",
}

STYLEGUIDE_THEMES = ("light", "dark")
STYLEGUIDE_TILE_SCREENS = ("today", "workout", "palette")

EXERCISE_SEARCH_MAX_LENGTH = 80
HISTORY_PAGE_SIZE = 20
RECENT_SESSIONS_SHOWN = 5
WEIGHT_MAX = 2000
REPS_MAX = 999
TEMPLATE_SETS_MAX = 10
TEMPLATE_REST_MAX = 600
# A new row's starting point: a common hypertrophy prescription.
TEMPLATE_ROW_DEFAULT = {"sets": 3, "rep_min": 8, "rep_max": 12}

_PLACEHOLDER_SECRET_KEY = "dev-secret-change-me-in-env"

SQLITE_BUSY_TIMEOUT_SECONDS = 15
SQLITE_JOURNAL_MODE_ENV = "SQLITE_JOURNAL_MODE"
SQLITE_DEFAULT_JOURNAL_MODE = "WAL"
# PythonAnywhere's free tier runs on a network filesystem where WAL sidecar
# files are unreliable, so its deploy sets SQLITE_JOURNAL_MODE=DELETE.
SQLITE_ALLOWED_JOURNAL_MODES = {"WAL", "DELETE"}


def _is_sqlite_database_url(database_url: str) -> bool:
    return database_url.startswith("sqlite:")


def _sqlite_journal_mode() -> str:
    requested = os.environ.get(
        SQLITE_JOURNAL_MODE_ENV, SQLITE_DEFAULT_JOURNAL_MODE,
    ).strip().upper()
    if requested in SQLITE_ALLOWED_JOURNAL_MODES:
        return requested
    return SQLITE_DEFAULT_JOURNAL_MODE


def _configure_sqlite_journal_mode(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(f"PRAGMA journal_mode={_sqlite_journal_mode()}")
    finally:
        cursor.close()


# Columns added after their table first shipped: (table, column, SQL type).
# db.create_all() only creates missing tables, so deployed databases need
# these added explicitly. Append only; never edit or reorder.
ADDED_COLUMNS = (
    ("exercises", "archived_at", "DATETIME"),
    ("workout_sets", "suggested_weight", "FLOAT"),
    ("workout_sets", "suggested_reps", "INTEGER"),
    ("workouts", "template_id", "INTEGER"),
    ("workout_exercises", "target_sets", "INTEGER"),
    ("workout_exercises", "target_rep_min", "INTEGER"),
    ("workout_exercises", "target_rep_max", "INTEGER"),
    ("users", "plan_card_hidden_at", "DATETIME"),
    ("workouts", "program_day_id", "INTEGER"),
)


def _add_missing_columns() -> None:
    """Idempotent: runs on every boot and only alters what's missing."""
    inspector = sa_inspect(db.engine)
    for table, column, sql_type in ADDED_COLUMNS:
        if column not in {c["name"] for c in inspector.get_columns(table)}:
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
            log.info("Added column %s.%s", table, column)


def _is_production_env() -> bool:
    return os.environ.get("FLASK_ENV", "").lower() == "production"


def _configure_production_cookie_security(app: Flask) -> None:
    app.config.update(
        SESSION_COOKIE_SECURE=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_SECURE=True,
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE="Lax",
    )


def create_app() -> Flask:
    app = Flask(__name__)

    app.config["SECRET_KEY"] = os.environ.get(
        "FLASK_SECRET_KEY", _PLACEHOLDER_SECRET_KEY
    )
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", "sqlite:///repwise.sqlite3"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    if _is_sqlite_database_url(app.config["SQLALCHEMY_DATABASE_URI"]):
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            "connect_args": {"timeout": SQLITE_BUSY_TIMEOUT_SECONDS},
        }

    if _is_production_env():
        _configure_production_cookie_security(app)
        # A well-known key would make session cookies forgeable and CSRF
        # tokens predictable, so production refuses to boot without a real one.
        if (not app.config["SECRET_KEY"]
                or app.config["SECRET_KEY"] == _PLACEHOLDER_SECRET_KEY):
            raise RuntimeError(
                "FLASK_SECRET_KEY is unset or is the default placeholder, "
                "but FLASK_ENV=production. Refusing to start. Set a real "
                "FLASK_SECRET_KEY in the deploy environment or server-side "
                ".env file, then reload the app."
            )

    # Trust exactly one upstream proxy hop (the host's edge) so
    # request.is_secure and url_for(_external=True) see HTTPS.
    app.wsgi_app = ProxyFix(
        app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1,
    )

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "info"

    with app.app_context():
        if _is_sqlite_database_url(app.config["SQLALCHEMY_DATABASE_URI"]):
            event.listen(db.engine, "connect", _configure_sqlite_journal_mode)
        db.create_all()
        _add_missing_columns()
        # Keeps a deployed library in sync with seed_exercises.py on reload,
        # with no manual step. Idempotent, and a no-op write when unchanged.
        seed_exercises()

    @login_manager.user_loader
    def load_user(user_id: str):
        return db.session.get(User, int(user_id))

    app.jinja_env.filters["tag_label"] = exercise_vocab.label
    app.jinja_env.filters["relative_time"] = _relative_time
    app.jinja_env.filters["duration"] = _format_duration
    app.jinja_env.filters["day_label"] = _day_label
    app.jinja_env.filters["rest"] = _format_rest
    app.jinja_env.globals["difficulty_labels"] = exercise_vocab.DIFFICULTY_LABELS
    app.jinja_env.globals["last_session"] = _last_session
    app.jinja_env.globals["workout_prs"] = _workout_prs
    app.jinja_env.globals["pattern_colors"] = PATTERN_COLORS
    app.jinja_env.globals["theme_colors"] = (THEME_COLOR, THEME_COLOR_DARK)
    app.jinja_env.filters["pattern_color"] = PATTERN_COLORS.get

    _register_routes(app)
    return app


def _is_safe_next_url(next_url: str) -> bool:
    r"""
    A `?next=` URL is safe only if it's a same-origin path with no scheme
    and no host:
      - `/today`          → safe
      - `//evil.com`      → unsafe (protocol-relative)
      - `/\evil.com`      → unsafe (browsers normalize \ to /, so this
                            becomes //evil.com even though urlsplit sees
                            an empty netloc)
      - `http://evil`     → unsafe (full URL)
      - `javascript:…`    → unsafe (scheme)
    """
    if not next_url:
        return False
    if "\\" in next_url:
        return False
    parsed = urlsplit(next_url)
    return not parsed.netloc and not parsed.scheme


def _relative_time(when: datetime, now: datetime = None) -> str:
    """'just now', '5 min ago', '2 hr ago', 'yesterday', '3 days ago' for a
    naive UTC datetime."""
    seconds = int(((now or datetime.utcnow()) - when).total_seconds())
    if seconds < 60:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hr ago"
    days = hours // 24
    return "yesterday" if days == 1 else f"{days} days ago"


def _open_workout_for(user):
    return Workout.query.filter_by(user_id=user.id, finished_at=None).first()


def _get_open_workout_or_404(workout_id: int) -> Workout:
    """404 for someone else's workout too, so ids don't leak existence."""
    workout = db.session.get(Workout, workout_id)
    if workout is None or workout.user_id != current_user.id or not workout.is_open:
        abort(404)
    return workout


def _get_workout_exercise_or_404(workout: Workout, workout_exercise_id: int) -> WorkoutExercise:
    we = db.session.get(WorkoutExercise, workout_exercise_id)
    if we is None or we.workout_id != workout.id:
        abort(404)
    return we


def _get_set_or_404(workout: Workout, set_id: int) -> WorkoutSet:
    s = db.session.get(WorkoutSet, set_id)
    if s is None or s.workout_exercise.workout_id != workout.id:
        abort(404)
    return s


def _parse_weight(raw: str):
    """(value, error). Blank is None; a comma decimal ("62,5") is accepted."""
    raw = (raw or "").strip().replace(",", ".")
    if not raw:
        return None, None
    try:
        value = float(raw)
    except ValueError:
        return None, "Weight must be a number."
    if not math.isfinite(value) or not 0 <= value <= WEIGHT_MAX:
        return None, f"Weight must be between 0 and {WEIGHT_MAX}."
    return round(value, 2), None


def _parse_reps(raw: str):
    """(value, error). Blank is None."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    if not re.fullmatch(r"[0-9]+", raw):
        return None, "Reps must be a whole number."
    value = int(raw)
    if value > REPS_MAX:
        return None, f"Reps must be {REPS_MAX} or fewer."
    return value, None


def _is_htmx() -> bool:
    # History restores also send HX-Request but replace the whole page.
    return bool(request.headers.get("HX-Request")
                and not request.headers.get("HX-History-Restore-Request"))


def _workout_url(workout: Workout, we: WorkoutExercise = None) -> str:
    anchor = f"workout-exercise-{we.id}" if we is not None else None
    return url_for("workout_active", workout_id=workout.id, _anchor=anchor)


def _get_finished_workout_or_404(workout_id: int) -> Workout:
    workout = db.session.get(Workout, workout_id)
    if workout is None or workout.user_id != current_user.id or workout.is_open:
        abort(404)
    return workout


def _history_url(workout: Workout, we: WorkoutExercise = None) -> str:
    anchor = f"workout-exercise-{we.id}" if we is not None else None
    return url_for("history_detail", workout_id=workout.id, _anchor=anchor)


def _save_set(workout: Workout, s: WorkoutSet):
    """Shared by the active workout and history. A finished workout's sets
    must stay logged, since finishing already dropped the blank ones."""
    we = s.workout_exercise
    weight, weight_error = _parse_weight(request.form.get("weight"))
    reps, reps_error = _parse_reps(request.form.get("reps"))
    error = weight_error or reps_error
    completed = bool(request.form.get("completed"))
    # Touching a row (typing in it or ticking Done) adopts its suggestions
    # for whatever is still blank. base.html does the same in the browser
    # before htmx sends, so the inputs show it without a swap; this covers
    # no-JS posts.
    touched = weight is not None or reps is not None or completed
    if workout.is_open and not error and touched:
        if weight is None:
            weight = s.suggested_weight
        if reps is None:
            reps = s.suggested_reps
    if not error and not workout.is_open:
        if not reps:
            error = "Enter reps, or delete the set."
        elif weight is None and not we.exercise.weight_is_optional:
            error = "Enter a weight, or delete the set."
    back_url = (_workout_url if workout.is_open else _history_url)(workout, we)
    if error:
        if _is_htmx():
            return render_template(
                "_set_row.html", workout=workout, we=we, s=s,
                number=we.sets.index(s) + 1, error=error,
                typed={"weight": request.form.get("weight", ""),
                       "reps": request.form.get("reps", "")},
            )
        flash(error, "error")
        return redirect(back_url)
    s.weight, s.reps = weight, reps
    s.completed = completed
    if workout.is_open:
        s.logged_at = datetime.utcnow()
    db.session.commit()
    if _is_htmx():
        if request.form.get("had_error"):
            return render_template("_set_row.html", workout=workout, we=we, s=s,
                                   number=we.sets.index(s) + 1)
        # No swap on success, so a reply landing mid-typing can't
        # overwrite the next field.
        return "", 204
    return redirect(back_url)


def _format_duration(delta) -> str:
    minutes = int(delta.total_seconds() // 60)
    if minutes < 1:
        return "under 1 min"
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} hr {minutes} min" if minutes else f"{hours} hr"


def _day_label(when: datetime, now: datetime = None) -> str:
    """UTC fallback for <time data-local>, which the browser rewrites in
    local time."""
    now = now or datetime.utcnow()
    label = f"{when:%a, %b} {when.day}"
    return label if when.year == now.year else f"{label}, {when.year}"


def _format_sets(sets, weight_is_optional: bool) -> str:
    """'175 lb × 8, 8, 7' — consecutive sets at the same weight share one
    weight; a change of weight starts a new group after ' · '. Rep-progressed
    moves show 'BW' with no weight and '+25 lb' with added load."""
    groups = []
    for s in sets:
        key = (s.weight, s.unit)
        if groups and groups[-1][0] == key:
            groups[-1][1].append(str(s.reps))
            continue
        if s.weight is None:
            load = "BW"
        else:
            load = f"{'+' if weight_is_optional else ''}{s.weight:g} {s.unit}"
        groups.append((key, [str(s.reps)], load))
    return " · ".join(f"{load} × {', '.join(reps)}" for _, reps, load in groups)


def _recent_workouts(user_id: int, exercise: Exercise, limit: int):
    """[(finished workout, its sets of the exercise)] newest first, in
    History's order. All of a workout's sets count, even across two cards."""
    workouts = (Workout.query
                .filter(Workout.user_id == user_id, Workout.finished_at.isnot(None),
                        Workout.exercises.any(WorkoutExercise.exercise_id == exercise.id))
                .order_by(Workout.started_at.desc(), Workout.id.desc())
                .options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets))
                .limit(limit)
                .all())
    return [(w, [s for we in w.exercises if we.exercise_id == exercise.id for s in we.sets])
            for w in workouts]


def _recent_sessions(user_id: int, exercise: Exercise, limit: int):
    """[(finished workout, one-line summary)] newest first."""
    return [(w, _format_sets(sets, exercise.weight_is_optional))
            for w, sets in _recent_workouts(user_id, exercise, limit)]


def _last_session(exercise: Exercise):
    """Template global for exercise cards. Cached per request, since every
    card of the same exercise asks and htmx swaps re-render cards."""
    cache = g.setdefault("last_sessions", {})
    if exercise.id not in cache:
        found = _recent_sessions(current_user.id, exercise, limit=1)
        cache[exercise.id] = found[0] if found else None
    return cache[exercise.id]


def _pr_index(user_id: int):
    """{workout_id: {exercise_id: [PR]}} over all of the user's finished
    workouts. Derived on every call (no cache table yet; see PLAN.md), in
    History's order so a workout only competes with ones before it."""
    workouts = (Workout.query
                .filter(Workout.user_id == user_id, Workout.finished_at.isnot(None))
                .order_by(Workout.started_at, Workout.id)
                .options(selectinload(Workout.exercises).selectinload(WorkoutExercise.sets),
                         selectinload(Workout.exercises).joinedload(WorkoutExercise.exercise))
                .all())
    sessions = []
    for w in workouts:
        by_exercise = {}
        for we in w.exercises:
            by_exercise.setdefault(we.exercise_id, (we.exercise, []))[1].extend(
                records.LoggedSet(s.weight, s.unit, s.reps) for s in we.sets if not s.is_warmup)
        sessions.extend(records.Session(w.id, exercise.id, exercise.weight_is_optional, sets)
                        for exercise, sets in by_exercise.values())
    return records.find_prs(sessions)


def _workout_prs(workout: Workout) -> dict:
    """Template global: {exercise_id: [PR]} for a finished workout, computed
    once per request however many cards and list rows ask."""
    if "pr_index" not in g:
        g.pr_index = _pr_index(current_user.id)
    return g.pr_index.get(workout.id, {})


def _completion(workout: Workout) -> dict:
    """What the finish screen shows. Volume is in the user's unit; a
    bodyweight-only session shows total reps instead."""
    working = [s for we in workout.exercises for s in we.sets if not s.is_warmup]
    unit = current_user.unit_pref
    prs = _workout_prs(workout)
    names = {we.exercise_id: we.exercise.name for we in workout.exercises}
    return {
        "volume": records.volume(
            (records.LoggedSet(s.weight, s.unit, s.reps) for s in working), unit),
        "unit": unit,
        "reps": sum(s.reps or 0 for s in working),
        "sets": workout.set_count,
        "exercises": len(workout.exercises),
        "minutes": int(workout.duration.total_seconds() // 60),
        "prs": [(names[exercise_id], found) for exercise_id, found in prs.items()],
        "pr_count": sum(len(found) for found in prs.values()),
    }


# Today's line under the greeting: fixed, rotated by date, no guilt.
TODAY_LINES = (
    "Ready when you are.",
    "Bar's loaded.",
    "One good set at a time.",
    "Chalk up. Let's go.",
    "Small plates add up.",
    "Warm up, then get to work.",
    "Strong is built on ordinary days.",
    "Show up, log it, go home stronger.",
    "Same bar, stronger you.",
    "Lift, log, repeat.",
)


def _today_line(day) -> str:
    return TODAY_LINES[day.toordinal() % len(TODAY_LINES)]


WEEKDAY_LETTERS = ("M", "T", "W", "T", "F", "S", "S")


def _this_week(user_id: int, now: datetime) -> dict:
    """This week's (Monday first) finished sessions per day. Computed in
    UTC as the no-JS fallback; base.html's script redoes it in the device's
    timezone from `sessions`, which spans eight days so any offset fits."""
    recent = (Workout.query
              .filter(Workout.user_id == user_id, Workout.finished_at.isnot(None),
                      Workout.started_at >= now - timedelta(days=8))
              .order_by(Workout.started_at)
              .all())
    monday = now.date() - timedelta(days=now.weekday())
    counts = [0] * 7
    for w in recent:
        offset = (w.started_at.date() - monday).days
        if 0 <= offset < 7:
            counts[offset] += 1
    return {
        "sessions": [w.started_at.isoformat() + "Z" for w in recent],
        "days": [{"letter": WEEKDAY_LETTERS[i], "count": counts[i],
                  "today": i == now.weekday()} for i in range(7)],
        "total": sum(counts),
    }


def _visible_exercises_query(include_archived: bool = False):
    """Global exercises plus the signed-in user's own custom ones. Archived
    ones only when asked: their pages and past workouts still work, but
    lists and the picker never offer them."""
    query = Exercise.query.filter(db.or_(
        Exercise.owner_user_id.is_(None),
        Exercise.owner_user_id == current_user.id,
    ))
    if not include_archived:
        query = query.filter(Exercise.archived_at.is_(None))
    return query


def _exercise_search_text(exercise: Exercise) -> str:
    tags = [exercise.movement_pattern, *exercise.primary_muscles,
            *exercise.secondary_muscles, *exercise.equipment]
    if exercise.is_bodyweight:
        tags.append("bodyweight")
    return " ".join([exercise.name, *tags, *(t.replace("-", " ") for t in tags)]).lower()


def _search_exercises(exercises, query: str):
    """Every word in the query must appear in the name or a tag, so
    'dumbbell chest' narrows rather than widens."""
    words = query.lower().split()
    if not words:
        return list(exercises)
    return [e for e in exercises
            if all(w in _exercise_search_text(e) for w in words)]


def _group_by_pattern(exercises):
    """[(pattern, [exercises sorted by name])] in vocabulary order, empty
    groups omitted."""
    groups = {p: [] for p in exercise_vocab.MOVEMENT_PATTERNS}
    for e in exercises:
        groups.setdefault(e.movement_pattern, []).append(e)
    return [(p, sorted(items, key=lambda e: e.name.lower()))
            for p, items in groups.items() if items]


BODYWEIGHT_CHIP = "bodyweight"


def _filter_exercises(exercises, equipment, muscles):
    """Equipment chips mean "what I have": keep exercises whose required
    gear is all selected (bodyweight always fits). The "bodyweight" chip
    turns the filter on with no gear. Muscle chips match main muscles only.
    Chips widen within a group and narrow across groups."""
    if equipment:
        available = set(equipment) - {BODYWEIGHT_CHIP}
        exercises = [e for e in exercises
                     if exercise_vocab.fits_equipment(e.equipment, available)]
    if muscles:
        wanted = set(muscles)
        exercises = [e for e in exercises if wanted & set(e.primary_muscles)]
    return exercises


def _exercise_list_context(workout: Workout = None, template: Template = None) -> dict:
    query = (request.args.get("q") or "").strip()[:EXERCISE_SEARCH_MAX_LENGTH]
    # Unknown values are dropped, so a hand-edited URL can't break the page.
    equipment = [t for t in (BODYWEIGHT_CHIP, *exercise_vocab.EQUIPMENT)
                 if t in request.args.getlist("eq")]
    muscles = [t for t in exercise_vocab.MUSCLES if t in request.args.getlist("muscle")]
    matches = _filter_exercises(
        _search_exercises(_visible_exercises_query().all(), query), equipment, muscles)
    # The search and chips carry over as a starting point for the new exercise.
    create_url = url_for(
        "exercise_new", workout_id=workout.id if workout else None,
        template_id=template.id if template else None,
        name=query or None, eq=[t for t in equipment if t != BODYWEIGHT_CHIP],
        muscle=muscles)
    return {"groups": _group_by_pattern(matches), "query": query,
            "match_count": len(matches),
            "selected_equipment": equipment, "selected_muscles": muscles,
            "equipment_chips": (BODYWEIGHT_CHIP, *exercise_vocab.EQUIPMENT),
            "muscle_chips": exercise_vocab.MUSCLES,
            "create_url": create_url}


# Global slugs never start with this (test-enforced), so a library addition
# can't collide with a custom exercise and break the startup seed.
CUSTOM_SLUG_RE = re.compile(r"^u[0-9]+-")
_SLUG_BASE_MAX = 60


def _custom_slug(user, name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    base = f"u{user.id}-{words[:_SLUG_BASE_MAX].strip('-') or 'exercise'}"
    slug, n = base, 2
    while Exercise.query.filter_by(slug=slug).first() is not None:
        slug, n = f"{base}-{n}", n + 1
    return slug


def _name_taken_message(name: str, exclude: Exercise = None):
    folded = name.casefold()
    for e in _visible_exercises_query(include_archived=True):
        if e is not exclude and e.name.casefold() == folded:
            if e.is_archived:
                return f"You have an archived exercise called {e.name}. Restore it instead."
            if e.is_custom:
                return f"You already have an exercise called {e.name}."
            return f"{e.name} is already in the library."
    return None


def _get_own_custom_exercise_or_404(slug: str) -> Exercise:
    """Library exercises and other users' are both a 404: read-only, and
    ids shouldn't leak existence."""
    exercise = Exercise.query.filter_by(slug=slug, owner_user_id=current_user.id).first()
    if exercise is None:
        abort(404)
    return exercise


def _logged_set_count(exercise: Exercise) -> int:
    """Sets that Finish would keep, in any workout, open or finished."""
    sets = (WorkoutSet.query.join(WorkoutExercise)
            .filter(WorkoutExercise.exercise_id == exercise.id, WorkoutSet.reps > 0)
            .all())
    return sum(1 for s in sets if s.is_logged)


def _has_weightless_sets(exercise: Exercise) -> bool:
    """Sets with reps but no weight, including ones in an open workout,
    which Finish would otherwise silently drop."""
    return db.session.query(
        WorkoutSet.query.join(WorkoutExercise)
        .filter(WorkoutExercise.exercise_id == exercise.id,
                WorkoutSet.weight.is_(None), WorkoutSet.reps > 0)
        .exists()
    ).scalar()


def _target_workout():
    """The open workout a new exercise should be added to, if any. A stale
    or foreign id is ignored rather than a 404, so the form isn't lost."""
    workout_id = request.args.get("workout_id", type=int)
    if workout_id is None:
        return None
    workout = db.session.get(Workout, workout_id)
    if workout is None or workout.user_id != current_user.id or not workout.is_open:
        return None
    return workout


def _target_template():
    """Like _target_workout(), for "create your own" from a template's picker."""
    template_id = request.args.get("template_id", type=int)
    if template_id is None:
        return None
    template = db.session.get(Template, template_id)
    if template is None or template.user_id != current_user.id:
        return None
    return template


def _add_to_template(template: Template, exercise: Exercise) -> TemplateExercise:
    # A brand-new custom exercise may be pending; loading the rows must not
    # flush it outside the caller's IntegrityError handling.
    with db.session.no_autoflush:
        position = len(template.exercises)
    row = TemplateExercise(exercise=exercise, position=position, **TEMPLATE_ROW_DEFAULT)
    template.exercises.append(row)
    return row


def _parse_bounded_int(raw: str, low: int, high: int, message: str, required: bool = True):
    """(value, error). Blank is None, or an error when required."""
    raw = (raw or "").strip()
    if not raw:
        return None, (message if required else None)
    if not re.fullmatch(r"[0-9]+", raw) or not low <= int(raw) <= high:
        return None, message
    return int(raw), None


def _parse_template_row(form):
    """({sets, rep_min, rep_max, rest_seconds}, error) from a row's inputs."""
    sets, e1 = _parse_bounded_int(form.get("sets"), 1, TEMPLATE_SETS_MAX,
                                  f"Sets must be 1 to {TEMPLATE_SETS_MAX}.")
    rep_min, e2 = _parse_bounded_int(form.get("rep_min"), 1, REPS_MAX,
                                     f"Reps must be 1 to {REPS_MAX}.")
    rep_max, e3 = _parse_bounded_int(form.get("rep_max"), 1, REPS_MAX,
                                     f"Reps must be 1 to {REPS_MAX}.")
    rest, e4 = _parse_bounded_int(form.get("rest_seconds"), 0, TEMPLATE_REST_MAX,
                                  f"Rest must be 0 to {TEMPLATE_REST_MAX} seconds.",
                                  required=False)
    error = e1 or e2 or e3 or e4
    if not error and rep_min > rep_max:
        error = "The low end of the rep range can't be above the high end."
    return {"sets": sets, "rep_min": rep_min, "rep_max": rep_max, "rest_seconds": rest}, error


def _get_template_row_or_404(template: Template, row_id: int) -> TemplateExercise:
    row = db.session.get(TemplateExercise, row_id)
    if row is None or row.template_id != template.id:
        abort(404)
    return row


def _renumber(template: Template) -> None:
    for i, row in enumerate(template.exercises):
        row.position = i


def _template_rows_response(template: Template):
    if _is_htmx():
        return render_template("_template_rows.html", template=template)
    return redirect(url_for("template_detail", template_id=template.id))


def _add_to_workout(workout: Workout, exercise: Exercise) -> WorkoutExercise:
    we = WorkoutExercise(
        exercise=exercise,
        position=max((x.position for x in workout.exercises), default=-1) + 1,
    )
    # A brand-new custom exercise has no id or history yet, and querying
    # would autoflush it outside the caller's IntegrityError handling.
    last = _recent_workouts(current_user.id, exercise, 1) if exercise.id else []
    if last:
        for i, prev in enumerate(last[0][1]):
            we.sets.append(WorkoutSet(position=i, unit=prev.unit,
                                      suggested_weight=prev.weight,
                                      suggested_reps=prev.reps))
    else:
        # One blank set so the first row is ready to type into.
        we.sets.append(WorkoutSet(position=0, unit=current_user.unit_pref))
    workout.exercises.append(we)
    return we


def _suggestion_after(prev: WorkoutSet):
    """(weight, reps) to suggest for a set added after `prev`: what was
    entered if anything was, otherwise what was suggested for it."""
    if prev.weight is not None or prev.reps is not None:
        return prev.weight, prev.reps
    return prev.suggested_weight, prev.suggested_reps


def _get_own_template_or_404(template_id: int) -> Template:
    template = db.session.get(Template, template_id)
    if template is None or template.user_id != current_user.id:
        abort(404)
    return template


def _template_name_taken_message(name: str, exclude: Template = None):
    query = Template.query.filter(Template.user_id == current_user.id,
                                  db.func.lower(Template.name) == name.lower())
    if exclude is not None:
        query = query.filter(Template.id != exclude.id)
    if query.first() is not None:
        return f"You already have a template called {name}."
    return None


def _template_rows_from(workout: Workout):
    """One row per exercise card, in order: its working-set count (capped
    at TEMPLATE_SETS_MAX) and the fewest to most reps logged. Warm-ups
    and sets without reps don't count."""
    rows = []
    for we in workout.exercises:
        reps = [s.reps for s in we.sets if not s.is_warmup and s.reps]
        if reps:
            rows.append(TemplateExercise(
                position=len(rows), exercise=we.exercise,
                sets=min(len(reps), TEMPLATE_SETS_MAX),
                rep_min=min(reps), rep_max=max(reps)))
    return rows


def _fill_from_template(workout: Workout, template: Template):
    """Add the template's rows to a saved, empty workout. Every set is a
    suggestion (the 3B rule): reps at the top of the range, weight and
    unit from the same set of your last session (its last set if it had
    fewer). Archived exercises are skipped; returns their names."""
    skipped = []
    for row in template.exercises:
        if row.exercise.is_archived:
            skipped.append(row.exercise.name)
            continue
        last = _recent_workouts(current_user.id, row.exercise, 1)
        prev = [s for s in last[0][1] if not s.is_warmup] if last else []
        we = WorkoutExercise(exercise=row.exercise, position=len(workout.exercises),
                             target_sets=row.sets, target_rep_min=row.rep_min,
                             target_rep_max=row.rep_max)
        for i in range(row.sets):
            p = prev[min(i, len(prev) - 1)] if prev else None
            we.sets.append(WorkoutSet(
                position=i, unit=p.unit if p else current_user.unit_pref,
                suggested_weight=p.weight if p else None, suggested_reps=row.rep_max))
        workout.exercises.append(we)
    return skipped


def _user_templates():
    return (Template.query
            .filter(Template.user_id == current_user.id)
            .order_by(db.func.lower(Template.name), Template.id)
            .options(selectinload(Template.exercises)
                     .joinedload(TemplateExercise.exercise))
            .all())


def _template_use_count(exercise: Exercise) -> int:
    return TemplateExercise.query.filter_by(exercise_id=exercise.id).count()


def _skipped_by_day(program) -> dict:
    """Day name → the patterns of its dropped slots, from the stored reasons."""
    skipped = {}
    for reason in program.reasons:
        if reason["code"] == "dropped":
            skipped.setdefault(reason["facts"]["day"], []).append(reason["facts"]["pattern"])
    return skipped


def _format_rest(seconds: int) -> str:
    """"90 s", or whole minutes from two minutes up: "2 min"."""
    if seconds >= 120 and seconds % 60 == 0:
        return f"{seconds // 60} min"
    return f"{seconds} s"


def _plan_use_count(exercise: Exercise) -> int:
    """Slots in any of the user's plans, abandoned ones included: their
    rows stay so past workouts keep pointing at a real plan day."""
    return ProgramSlot.query.filter_by(exercise_id=exercise.id).count()


# Plan setup (5A): one question per screen, in this order. `keys` are the
# TrainingProfile columns each step answers; `layout` picks how the choices
# render in plan_setup.html.
SETUP_STEPS = (
    {"slug": "goal", "form": GoalForm, "field": "goal", "keys": ("goal",),
     "layout": "cards", "hints": plan_vocab.GOAL_HINTS, "summary": "Goal"},
    {"slug": "experience", "form": ExperienceForm, "field": "experience",
     "keys": ("experience",), "layout": "cards", "hints": plan_vocab.EXPERIENCE_HINTS,
     "summary": "Experience"},
    {"slug": "days", "form": DaysForm, "field": "days_per_week", "keys": ("days_per_week",),
     "layout": "grid", "unit": "days", "summary": "Days a week"},
    {"slug": "minutes", "form": MinutesForm, "field": "minutes_per_session",
     "keys": ("minutes_per_session",), "layout": "grid", "unit": "min",
     "summary": "Session length"},
    {"slug": "equipment", "form": EquipmentForm, "field": "equipment_choice",
     "keys": ("equipment_choice", "equipment"), "layout": "cards",
     "hints": plan_vocab.EQUIPMENT_CHOICE_HINTS, "summary": "Equipment"},
    {"slug": "limitations", "form": LimitationsForm, "field": "limitations",
     "keys": ("limitations",), "layout": "chips", "summary": "Go easy on",
     "help": "Exercises that load these areas heavily are left out of your plan."},
)
SETUP_STEP_INDEX = {step["slug"]: i for i, step in enumerate(SETUP_STEPS)}
PROFILE_KEYS = tuple(k for step in SETUP_STEPS for k in step["keys"])
# Answers so far, kept in the (signed cookie) session until the last step.
SETUP_SESSION_KEY = "plan_setup"


def _profile_answers(profile) -> dict:
    if profile is None:
        return {}
    return {key: getattr(profile, key) for key in PROFILE_KEYS}


def _first_unanswered_step(answers: dict):
    for i, step in enumerate(SETUP_STEPS):
        if not all(k in answers for k in step["keys"]):
            return i
    return None


def _save_training_profile(answers: dict) -> None:
    profile = current_user.training_profile
    if profile is None:
        profile = TrainingProfile(user_id=current_user.id)
        db.session.add(profile)
    for key in PROFILE_KEYS:
        setattr(profile, key, answers[key])
    db.session.commit()


def _step_answer_text(step: dict, a: dict) -> str:
    slug = step["slug"]
    if slug == "goal":
        return plan_vocab.GOAL_LABELS[a["goal"]]
    if slug == "experience":
        return plan_vocab.EXPERIENCE_LABELS[a["experience"]]
    if slug == "days":
        return f"{a['days_per_week']} days"
    if slug == "minutes":
        return f"{a['minutes_per_session']} minutes"
    if slug == "equipment":
        return plan_vocab.describe_equipment(a["equipment_choice"], a["equipment"])
    return plan_vocab.describe_limitations(a["limitations"])


def _register_routes(app: Flask) -> None:

    # --- Public -------------------------------------------------------------

    @app.route("/")
    def index():
        if current_user.is_authenticated:
            return redirect(url_for("today"))
        return render_template("index.html")

    # --- Auth ---------------------------------------------------------------

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        if current_user.is_authenticated:
            return redirect(url_for("today"))

        form = SignupForm()
        if form.validate_on_submit():
            email = form.email.data.strip().lower()
            if User.query.filter_by(email=email).first() is not None:
                flash("An account with that email already exists. Try signing in.", "error")
                return render_template("signup.html", form=form)

            user = User(
                email=email,
                name=form.name.data.strip(),
                unit_pref=form.unit_pref.data,
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()

            login_user(user, remember=True)
            flash(f"Welcome to RepWise, {user.first_name}. Let's get to work.", "success")
            return redirect(url_for("today"))

        return render_template("signup.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("today"))

        form = LoginForm()
        if form.validate_on_submit():
            email = form.email.data.strip().lower()
            user = User.query.filter_by(email=email).first()
            if user is None or not user.check_password(form.password.data):
                flash("Invalid email or password.", "error")
                return render_template("login.html", form=form)

            login_user(user, remember=form.remember.data)
            next_url = request.args.get("next")
            if next_url and _is_safe_next_url(next_url):
                return redirect(next_url)
            return redirect(url_for("today"))

        return render_template("login.html", form=form)

    @app.route("/logout", methods=["POST"])
    @login_required
    def logout():
        logout_user()
        flash("You've been signed out.", "info")
        return redirect(url_for("login"))

    # --- Signed-in app ------------------------------------------------------

    @app.route("/today")
    @login_required
    def today():
        open_workout = _open_workout_for(current_user)
        profile = current_user.training_profile
        show_plan_card = (open_workout is None and profile is None
                          and current_user.plan_card_hidden_at is None)
        program = programs.active_program(current_user) if profile else None
        now = datetime.utcnow()
        return render_template("today.html", open_workout=open_workout,
                               templates=[] if open_workout else _user_templates(),
                               profile=profile, show_plan_card=show_plan_card,
                               program=program,
                               next_day=program.next_day() if program else None,
                               today_line=_today_line(now.date()),
                               week=_this_week(current_user.id, now))

    @app.route("/workouts/start", methods=["POST"])
    @login_required
    def workout_start():
        workout = _open_workout_for(current_user)
        if workout is None:
            workout = Workout(user_id=current_user.id)
            db.session.add(workout)
            try:
                db.session.commit()
            except IntegrityError:
                # A concurrent Start won the unique-open-workout index.
                db.session.rollback()
                workout = _open_workout_for(current_user)
        return redirect(url_for("workout_active", workout_id=workout.id))

    @app.route("/workouts/<int:workout_id>")
    @login_required
    def workout_active(workout_id: int):
        return render_template("workout.html", workout=_get_open_workout_or_404(workout_id))

    @app.route("/workouts/<int:workout_id>/finish", methods=["POST"])
    @login_required
    def workout_finish(workout_id: int):
        workout = _get_open_workout_or_404(workout_id)
        kept = workout.prune_unlogged()
        if kept == 0:
            db.session.delete(workout)
            db.session.commit()
            flash("Nothing was logged, so the workout was discarded.", "info")
            return redirect(url_for("today"))
        workout.finished_at = datetime.utcnow()
        db.session.commit()
        return redirect(url_for("workout_complete", workout_id=workout.id))

    @app.route("/workouts/<int:workout_id>/complete")
    @login_required
    def workout_complete(workout_id: int):
        workout = _get_finished_workout_or_404(workout_id)
        return render_template("complete.html", workout=workout, done=_completion(workout))

    @app.route("/workouts/<int:workout_id>/discard", methods=["POST"])
    @login_required
    def workout_discard(workout_id: int):
        workout = _get_open_workout_or_404(workout_id)
        db.session.delete(workout)
        db.session.commit()
        flash("Workout discarded. Nothing was saved.", "info")
        return redirect(url_for("today"))

    @app.route("/workouts/<int:workout_id>/add")
    @login_required
    def workout_add(workout_id: int):
        workout = _get_open_workout_or_404(workout_id)
        context = _exercise_list_context(workout)
        context["pick_action"] = url_for("workout_add_exercise", workout_id=workout.id)
        if _is_htmx():
            return render_template("_exercise_list.html", **context)
        return render_template("workout_add.html", heading="Add exercise",
                               cancel_url=url_for("workout_active", workout_id=workout.id),
                               filter_url=url_for("workout_add", workout_id=workout.id),
                               **context)

    @app.route("/workouts/<int:workout_id>/exercises", methods=["POST"])
    @login_required
    def workout_add_exercise(workout_id: int):
        workout = _get_open_workout_or_404(workout_id)
        exercise_id = request.form.get("exercise_id", type=int)
        if exercise_id is None:
            abort(400)
        exercise = _visible_exercises_query().filter(Exercise.id == exercise_id).first()
        if exercise is None:
            abort(404)
        we = _add_to_workout(workout, exercise)
        db.session.commit()
        return redirect(_workout_url(workout, we))

    @app.route("/workouts/<int:workout_id>/exercises/<int:we_id>/delete", methods=["POST"])
    @login_required
    def workout_remove_exercise(workout_id: int, we_id: int):
        workout = _get_open_workout_or_404(workout_id)
        workout.exercises.remove(_get_workout_exercise_or_404(workout, we_id))
        db.session.commit()
        if _is_htmx():
            return render_template("_workout_exercises.html", workout=workout)
        return redirect(_workout_url(workout))

    @app.route("/workouts/<int:workout_id>/exercises/<int:we_id>/sets", methods=["POST"])
    @login_required
    def set_add(workout_id: int, we_id: int):
        workout = _get_open_workout_or_404(workout_id)
        we = _get_workout_exercise_or_404(workout, we_id)
        last = we.sets[-1] if we.sets else None
        suggested_weight, suggested_reps = _suggestion_after(last) if last else (None, None)
        we.sets.append(WorkoutSet(
            position=(last.position + 1) if last else 0,
            unit=last.unit if last else current_user.unit_pref,
            suggested_weight=suggested_weight,
            suggested_reps=suggested_reps,
        ))
        db.session.commit()
        if _is_htmx():
            return render_template("_workout_exercise.html", workout=workout, we=we)
        return redirect(_workout_url(workout, we))

    @app.route("/workouts/<int:workout_id>/sets/<int:set_id>", methods=["POST"])
    @login_required
    def set_update(workout_id: int, set_id: int):
        workout = _get_open_workout_or_404(workout_id)
        return _save_set(workout, _get_set_or_404(workout, set_id))

    @app.route("/workouts/<int:workout_id>/sets/<int:set_id>/delete", methods=["POST"])
    @login_required
    def set_delete(workout_id: int, set_id: int):
        workout = _get_open_workout_or_404(workout_id)
        s = _get_set_or_404(workout, set_id)
        we = s.workout_exercise
        we.sets.remove(s)
        db.session.commit()
        if _is_htmx():
            return render_template("_workout_exercise.html", workout=workout, we=we)
        return redirect(_workout_url(workout, we))

    # --- History ------------------------------------------------------------

    @app.route("/history")
    @login_required
    def history_list():
        page = max(request.args.get("page", 1, type=int), 1)
        rows = (Workout.query
                .filter(Workout.user_id == current_user.id,
                        Workout.finished_at.isnot(None))
                .order_by(Workout.started_at.desc(), Workout.id.desc())
                .options(selectinload(Workout.exercises)
                         .selectinload(WorkoutExercise.sets),
                         selectinload(Workout.exercises)
                         .joinedload(WorkoutExercise.exercise))
                .offset((page - 1) * HISTORY_PAGE_SIZE)
                .limit(HISTORY_PAGE_SIZE + 1)
                .all())
        return render_template("history.html", workouts=rows[:HISTORY_PAGE_SIZE],
                               page=page, has_more=len(rows) > HISTORY_PAGE_SIZE)

    @app.route("/history/<int:workout_id>")
    @login_required
    def history_detail(workout_id: int):
        return render_template("history_detail.html",
                               workout=_get_finished_workout_or_404(workout_id))

    @app.route("/history/<int:workout_id>/delete", methods=["POST"])
    @login_required
    def history_delete(workout_id: int):
        db.session.delete(_get_finished_workout_or_404(workout_id))
        db.session.commit()
        flash("Workout deleted.", "info")
        return redirect(url_for("history_list"))

    @app.route("/history/<int:workout_id>/sets/<int:set_id>", methods=["POST"])
    @login_required
    def history_set_update(workout_id: int, set_id: int):
        workout = _get_finished_workout_or_404(workout_id)
        return _save_set(workout, _get_set_or_404(workout, set_id))

    @app.route("/history/<int:workout_id>/sets/<int:set_id>/delete", methods=["POST"])
    @login_required
    def history_set_delete(workout_id: int, set_id: int):
        workout = _get_finished_workout_or_404(workout_id)
        s = _get_set_or_404(workout, set_id)
        we = s.workout_exercise
        we.sets.remove(s)
        exercise_removed = not we.sets
        if exercise_removed:
            workout.exercises.remove(we)
        if not workout.exercises:
            # History never keeps an empty workout.
            db.session.delete(workout)
            db.session.commit()
            flash("That was the last set, so the workout was deleted.", "info")
            if _is_htmx():
                return "", 200, {"HX-Redirect": url_for("history_list")}
            return redirect(url_for("history_list"))
        db.session.commit()
        if _is_htmx():
            if exercise_removed:
                return ""
            return render_template("_workout_exercise.html", workout=workout, we=we)
        return redirect(_history_url(workout, None if exercise_removed else we))

    @app.route("/history/<int:workout_id>/save-template", methods=["GET", "POST"])
    @login_required
    def history_save_template(workout_id: int):
        workout = _get_finished_workout_or_404(workout_id)
        form = TemplateNameForm()
        if form.validate_on_submit():
            name = form.name.data
            taken = _template_name_taken_message(name)
            rows = _template_rows_from(workout)
            if taken:
                form.name.errors.append(taken)
            elif not rows:
                flash("That workout has no sets with reps to save.", "error")
                return redirect(url_for("history_detail", workout_id=workout.id))
            else:
                template = Template(user_id=current_user.id, name=name, exercises=rows)
                db.session.add(template)
                db.session.commit()
                flash(f"Saved template {name}.", "success")
                return redirect(url_for("template_detail", template_id=template.id))
        return render_template("template_save.html", form=form, workout=workout,
                               rows=_template_rows_from(workout))

    # --- Templates ----------------------------------------------------------

    @app.route("/templates")
    @login_required
    def templates_list():
        return render_template("templates.html", templates=_user_templates())

    @app.route("/templates/<int:template_id>", methods=["GET", "POST"])
    @login_required
    def template_detail(template_id: int):
        """GET shows it; POST renames it."""
        template = _get_own_template_or_404(template_id)
        form = TemplateNameForm()
        if request.method == "GET":
            form.name.data = template.name
        elif form.validate_on_submit():
            taken = _template_name_taken_message(form.name.data, exclude=template)
            if taken:
                form.name.errors.append(taken)
            else:
                template.name = form.name.data
                db.session.commit()
                flash("Renamed.", "success")
                return redirect(url_for("template_detail", template_id=template.id))
        return render_template("template_detail.html", template=template, form=form,
                               open_workout=_open_workout_for(current_user))

    @app.route("/templates/<int:template_id>/start", methods=["POST"])
    @login_required
    def template_start(template_id: int):
        template = _get_own_template_or_404(template_id)
        workout = _open_workout_for(current_user)
        if workout is not None:
            flash("You already have a workout in progress. Finish or discard it first.", "info")
            return redirect(url_for("workout_active", workout_id=workout.id))
        if not template.exercises:
            flash("This template has no exercises yet.", "error")
            return redirect(url_for("template_detail", template_id=template.id))
        if all(row.exercise.is_archived for row in template.exercises):
            flash("Every exercise in this template is archived, so there's nothing to start.",
                  "error")
            return redirect(url_for("template_detail", template_id=template.id))
        # Saved before filling: the fill queries history, and an autoflush
        # there would hit the one-open-workout index outside this handler.
        workout = Workout(user_id=current_user.id, template_id=template.id)
        db.session.add(workout)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return redirect(url_for("workout_active",
                                    workout_id=_open_workout_for(current_user).id))
        skipped = _fill_from_template(workout, template)
        db.session.commit()
        if skipped:
            flash(f"Skipped {', '.join(skipped)}: archived.", "info")
        return redirect(url_for("workout_active", workout_id=workout.id))

    @app.route("/templates/<int:template_id>/delete", methods=["POST"])
    @login_required
    def template_delete(template_id: int):
        template = _get_own_template_or_404(template_id)
        # Workouts started from it stay, unlinked.
        Workout.query.filter_by(template_id=template.id).update({"template_id": None})
        name = template.name
        db.session.delete(template)
        db.session.commit()
        flash(f"Deleted template {name}.", "info")
        return redirect(url_for("templates_list"))

    @app.route("/templates/new", methods=["GET", "POST"])
    @login_required
    def template_new():
        form = TemplateNameForm()
        if form.validate_on_submit():
            taken = _template_name_taken_message(form.name.data)
            if taken:
                form.name.errors.append(taken)
            else:
                template = Template(user_id=current_user.id, name=form.name.data)
                db.session.add(template)
                db.session.commit()
                return redirect(url_for("template_add", template_id=template.id))
        return render_template("template_new.html", form=form)

    @app.route("/templates/<int:template_id>/add")
    @login_required
    def template_add(template_id: int):
        template = _get_own_template_or_404(template_id)
        context = _exercise_list_context(template=template)
        context["pick_action"] = url_for("template_add_exercise", template_id=template.id)
        if _is_htmx():
            return render_template("_exercise_list.html", **context)
        return render_template("workout_add.html", heading=f"Add to {template.name}",
                               cancel_url=url_for("template_detail", template_id=template.id),
                               filter_url=url_for("template_add", template_id=template.id),
                               **context)

    @app.route("/templates/<int:template_id>/exercises", methods=["POST"])
    @login_required
    def template_add_exercise(template_id: int):
        template = _get_own_template_or_404(template_id)
        exercise_id = request.form.get("exercise_id", type=int)
        if exercise_id is None:
            abort(400)
        exercise = _visible_exercises_query().filter(Exercise.id == exercise_id).first()
        if exercise is None:
            abort(404)
        row = _add_to_template(template, exercise)
        db.session.commit()
        return redirect(url_for("template_detail", template_id=template.id)
                        + f"#template-row-{row.id}")

    @app.route("/templates/<int:template_id>/rows/<int:row_id>", methods=["POST"])
    @login_required
    def template_row_update(template_id: int, row_id: int):
        template = _get_own_template_or_404(template_id)
        row = _get_template_row_or_404(template, row_id)
        values, error = _parse_template_row(request.form)
        if error:
            if _is_htmx():
                return render_template("_template_row.html", template=template, row=row,
                                       error=error, typed=request.form)
            flash(error, "error")
            return redirect(url_for("template_detail", template_id=template.id))
        for field, value in values.items():
            setattr(row, field, value)
        db.session.commit()
        if _is_htmx():
            if request.form.get("had_error"):
                return render_template("_template_row.html", template=template, row=row)
            # No swap on success, like set rows: a reply can't clobber typing.
            return "", 204
        return redirect(url_for("template_detail", template_id=template.id))

    @app.route("/templates/<int:template_id>/rows/<int:row_id>/move", methods=["POST"])
    @login_required
    def template_row_move(template_id: int, row_id: int):
        template = _get_own_template_or_404(template_id)
        row = _get_template_row_or_404(template, row_id)
        rows = list(template.exercises)
        i = rows.index(row)
        j = i - 1 if request.form.get("direction") == "up" else i + 1
        if 0 <= j < len(rows):
            rows[i], rows[j] = rows[j], rows[i]
            for position, r in enumerate(rows):
                r.position = position
            db.session.commit()
        return _template_rows_response(template)

    @app.route("/templates/<int:template_id>/rows/<int:row_id>/delete", methods=["POST"])
    @login_required
    def template_row_delete(template_id: int, row_id: int):
        template = _get_own_template_or_404(template_id)
        template.exercises.remove(_get_template_row_or_404(template, row_id))
        _renumber(template)
        db.session.commit()
        return _template_rows_response(template)

    # --- Plan setup ---------------------------------------------------------

    @app.route("/plan/setup")
    @login_required
    def plan_setup():
        session.pop(SETUP_SESSION_KEY, None)
        return redirect(url_for("plan_setup_step", step=SETUP_STEPS[0]["slug"]))

    @app.route("/plan/setup/<step>", methods=["GET", "POST"])
    @login_required
    def plan_setup_step(step: str):
        if step not in SETUP_STEP_INDEX:
            abort(404)
        index = SETUP_STEP_INDEX[step]
        meta = SETUP_STEPS[index]
        profile = current_user.training_profile
        # Editing one answer from the summary saves it straight away.
        editing = profile is not None and request.args.get("edit") == "1"
        draft = dict(session.get(SETUP_SESSION_KEY) or {})
        if not editing:
            first_open = _first_unanswered_step(draft)
            if first_open is not None and index > first_open:
                return redirect(url_for("plan_setup_step",
                                        step=SETUP_STEPS[first_open]["slug"]))

        form = meta["form"]()
        if form.validate_on_submit():
            answers = form.answers()
            if editing:
                for key, value in answers.items():
                    setattr(profile, key, value)
                db.session.commit()
                program = programs.active_program(current_user)
                if program is not None and programs.answers_changed(program, profile):
                    flash("Saved. Your plan still uses your old answers until you rebuild it.",
                          "success")
                else:
                    flash("Saved.", "success")
                return redirect(url_for("plan_goals"))
            draft.update(answers)
            if index + 1 < len(SETUP_STEPS):
                session[SETUP_SESSION_KEY] = draft
                return redirect(url_for("plan_setup_step",
                                        step=SETUP_STEPS[index + 1]["slug"]))
            _save_training_profile(draft)
            session.pop(SETUP_SESSION_KEY, None)
            flash("Saved your answers.", "success")
            return redirect(url_for("plan_goals"))
        if request.method == "GET":
            form.load({**_profile_answers(profile), **draft})

        if editing or index == 0:
            back_url = url_for("plan_goals") if profile else url_for("today")
        else:
            back_url = url_for("plan_setup_step", step=SETUP_STEPS[index - 1]["slug"])
        if editing:
            submit_label = "Save"
        elif index + 1 == len(SETUP_STEPS):
            submit_label = "Save answers"
        else:
            submit_label = "Next"
        return render_template("plan_setup.html", form=form, step=meta, index=index,
                               total=len(SETUP_STEPS), editing=editing, back_url=back_url,
                               submit_label=submit_label, plan_vocab=plan_vocab)

    @app.route("/plan/goals")
    @login_required
    def plan_goals():
        profile = current_user.training_profile
        if profile is None:
            return redirect(url_for("plan_setup"))
        answers = _profile_answers(profile)
        rows = [(step, _step_answer_text(step, answers)) for step in SETUP_STEPS]
        program = programs.active_program(current_user)
        return render_template("plan_goals.html", rows=rows, program=program,
                               changed=program is not None
                               and programs.answers_changed(program, profile))

    @app.route("/plan")
    @login_required
    def plan_view():
        program = programs.active_program(current_user)
        if program is None:
            return render_template("plan.html", program=None,
                                   has_answers=current_user.training_profile is not None)
        return render_template("plan.html", program=program, next_day=program.next_day(),
                               week=program.week_number(), skipped=_skipped_by_day(program))

    @app.route("/plan/build", methods=["POST"])
    @login_required
    def plan_build():
        if current_user.training_profile is None:
            return redirect(url_for("plan_setup"))
        if programs.active_program(current_user) is None:
            try:
                program = programs.build_program(current_user)
            except IntegrityError:
                # A double-tapped Build: the other request's plan won.
                db.session.rollback()
            else:
                flash(f"Your plan is ready. First up: {program.days[0].name}.", "success")
        return redirect(url_for("plan_view"))

    @app.route("/plan/rebuild", methods=["POST"])
    @login_required
    def plan_rebuild():
        profile = current_user.training_profile
        if profile is None:
            return redirect(url_for("plan_setup"))
        current = programs.active_program(current_user)
        if current is None or not programs.answers_changed(current, profile):
            return redirect(url_for("plan_view"))
        try:
            program = programs.build_program(current_user)
        except IntegrityError:
            db.session.rollback()
        else:
            flash(f"New plan ready. First up: {program.days[0].name}. "
                  "Your old plan's workouts stay in History.", "success")
        return redirect(url_for("plan_view"))

    @app.route("/plan/hide-card", methods=["POST"])
    @login_required
    def plan_hide_card():
        current_user.plan_card_hidden_at = datetime.utcnow()
        db.session.commit()
        flash("Hidden. You can still build a plan from the bottom of Today.", "info")
        return redirect(url_for("today"))

    # --- Exercises ----------------------------------------------------------

    @app.route("/exercises")
    @login_required
    def exercises_list():
        context = _exercise_list_context()
        if _is_htmx():
            return render_template("_exercise_list.html", **context)
        context["archived_count"] = Exercise.query.filter(
            Exercise.owner_user_id == current_user.id,
            Exercise.archived_at.isnot(None)).count()
        return render_template("exercises.html", **context)

    @app.route("/exercises/new", methods=["GET", "POST"])
    @login_required
    def exercise_new():
        workout = _target_workout()
        template = None if workout else _target_template()
        form = CustomExerciseForm()
        if request.method == "GET":
            form.name.data = (request.args.get("name") or "").strip()[:CUSTOM_EXERCISE_NAME_MAX]
            form.equipment.data = [t for t in exercise_vocab.EQUIPMENT
                                   if t in request.args.getlist("eq")]
            form.primary_muscles.data = [t for t in exercise_vocab.MUSCLES
                                         if t in request.args.getlist("muscle")]
        elif form.validate_on_submit():
            taken = _name_taken_message(form.name.data)
            if taken:
                form.name.errors.append(taken)
            else:
                spec = form.to_spec()
                spec["slug"] = _custom_slug(current_user, spec["name"])
                if exercise_vocab.validate_exercise(spec):
                    abort(400)
                exercise = Exercise(is_custom=True, owner_user_id=current_user.id, **spec)
                db.session.add(exercise)
                we = _add_to_workout(workout, exercise) if workout else None
                if template is not None:
                    _add_to_template(template, exercise)
                try:
                    db.session.commit()
                except IntegrityError:
                    # A double-submit raced us to the same slug.
                    db.session.rollback()
                    form.name.errors.append("That didn't save. Please try again.")
                else:
                    if we is not None:
                        flash(f"Created {exercise.name} and added it to your workout.", "success")
                        return redirect(_workout_url(workout, we))
                    if template is not None:
                        flash(f"Created {exercise.name} and added it to {template.name}.", "success")
                        return redirect(url_for("template_detail", template_id=template.id))
                    flash(f"Created {exercise.name}.", "success")
                    return redirect(url_for("exercise_detail", slug=exercise.slug))
        if workout:
            cancel_url = url_for("workout_add", workout_id=workout.id)
        elif template:
            cancel_url = url_for("template_add", template_id=template.id)
        else:
            cancel_url = url_for("exercises_list")
        return render_template("exercise_form.html", form=form, workout=workout,
                               template=template, cancel_url=cancel_url)

    @app.route("/exercises/<slug>/edit", methods=["GET", "POST"])
    @login_required
    def exercise_edit(slug: str):
        exercise = _get_own_custom_exercise_or_404(slug)
        form = CustomExerciseForm()
        if request.method == "GET":
            form.load(exercise)
        elif form.validate_on_submit():
            spec = form.to_spec()
            taken = _name_taken_message(spec["name"], exclude=exercise)
            if taken:
                form.name.errors.append(taken)
            elif (exercise.weight_is_optional and spec["increment_lb"] is not None
                  and _has_weightless_sets(exercise)):
                # Those sets would then fail the "logged needs a weight" rule.
                form.progression.errors.append(
                    "You've logged sets of this without a weight, so it has to keep "
                    "progressing by reps. Create a new exercise for the weighted version.")
            else:
                # The slug stays put on rename, so links and history keep working.
                spec["slug"] = exercise.slug
                if exercise_vocab.validate_exercise(spec):
                    abort(400)
                del spec["slug"]
                for field, value in spec.items():
                    setattr(exercise, field, value)
                db.session.commit()
                flash("Saved changes.", "success")
                return redirect(url_for("exercise_detail", slug=exercise.slug))
        return render_template("exercise_form.html", form=form, exercise=exercise,
                               workout=None,
                               cancel_url=url_for("exercise_detail", slug=exercise.slug))

    @app.route("/exercises/<slug>/delete", methods=["POST"])
    @login_required
    def exercise_delete(slug: str):
        exercise = _get_own_custom_exercise_or_404(slug)
        if exercise.is_archived:
            abort(404)
        name = exercise.name
        if (_logged_set_count(exercise) or _template_use_count(exercise)
                or _plan_use_count(exercise)):
            # Deleting would rip sets out of past workouts, or rows out of
            # templates and plans.
            exercise.archived_at = datetime.utcnow()
            db.session.commit()
            flash(f"Archived {name}. It's hidden from your lists, "
                  "and your past workouts, templates, and plans keep it.", "info")
        else:
            # Only unlogged rows remain (e.g. a blank set in an open
            # workout), which Finish would drop anyway.
            for we in WorkoutExercise.query.filter_by(exercise_id=exercise.id):
                db.session.delete(we)
            db.session.delete(exercise)
            db.session.commit()
            flash(f"Deleted {name}.", "info")
        return redirect(url_for("exercises_list"))

    @app.route("/exercises/<slug>/restore", methods=["POST"])
    @login_required
    def exercise_restore(slug: str):
        exercise = _get_own_custom_exercise_or_404(slug)
        exercise.archived_at = None
        db.session.commit()
        flash(f"Restored {exercise.name}.", "success")
        return redirect(url_for("exercise_detail", slug=exercise.slug))

    @app.route("/exercises/archived")
    @login_required
    def exercises_archived():
        archived = (Exercise.query
                    .filter(Exercise.owner_user_id == current_user.id,
                            Exercise.archived_at.isnot(None))
                    .order_by(Exercise.name).all())
        return render_template("exercises_archived.html", exercises=archived)

    @app.route("/exercises/<slug>")
    @login_required
    def exercise_detail(slug: str):
        exercise = (_visible_exercises_query(include_archived=True)
                    .filter(Exercise.slug == slug).first())
        if exercise is None:
            abort(404)
        is_own = exercise.owner_user_id == current_user.id
        deletable = is_own and not exercise.is_archived
        logged_sets = _logged_set_count(exercise) if deletable else 0
        template_uses = _template_use_count(exercise) if deletable else 0
        plan_uses = _plan_use_count(exercise) if deletable else 0
        return render_template(
            "exercise_detail.html", exercise=exercise, is_own=is_own,
            logged_sets=logged_sets, template_uses=template_uses, plan_uses=plan_uses,
            sessions=_recent_sessions(current_user.id, exercise, RECENT_SESSIONS_SHOWN))

    @app.route("/healthz")
    def healthz():
        try:
            db.session.execute(text("SELECT 1"))
        except Exception as e:
            log.warning("Health check database ping failed: %s", e)
            return {
                "status": "error",
                "phase": APP_PHASE,
                "database": "unavailable",
            }, 503
        return {"status": "ok", "phase": APP_PHASE}

    # --- Styleguide (development only) ----------------------------------

    @app.route("/styleguide")
    def styleguide():
        if _is_production_env():
            abort(404)
        return render_template("styleguide/index.html", themes=STYLEGUIDE_THEMES,
                               movement_patterns=exercise_vocab.MOVEMENT_PATTERNS)

    @app.route("/styleguide/tile")
    def styleguide_tile():
        if _is_production_env():
            abort(404)
        theme = request.args.get("theme")
        screen = request.args.get("screen")
        return render_template(
            "styleguide/tile.html",
            theme=theme if theme in STYLEGUIDE_THEMES else None,
            screen=screen if screen in STYLEGUIDE_TILE_SCREENS else STYLEGUIDE_TILE_SCREENS[0])

    # --- Installable app ----------------------------------------------------

    @app.route("/site.webmanifest")
    def webmanifest():
        def icon(filename, size, purpose="any"):
            return {"src": url_for("static", filename=f"icons/{filename}"),
                    "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}

        manifest = {
            "id": "/today",
            "name": "RepWise",
            "short_name": "RepWise",
            "description": "Build a training plan from your goals and log your lifts.",
            "start_url": "/today",
            "scope": "/",
            "display": "standalone",
            "orientation": "portrait",
            "background_color": MANIFEST_BACKGROUND_COLOR,
            "theme_color": THEME_COLOR,
            "icons": [
                icon("icon-192.png", 192),
                icon("icon-512.png", 512),
                icon("icon-maskable-512.png", 512, "maskable"),
            ],
        }
        return app.response_class(json.dumps(manifest, indent=2),
                                  mimetype="application/manifest+json")

    @app.route("/favicon.ico")
    def favicon():
        # Browsers request this path regardless of <link rel="icon">.
        return redirect(url_for("static", filename="icons/icon-32.png"), code=301)


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, port=5002, host="0.0.0.0")
