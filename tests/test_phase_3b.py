"""
Phase 3B regression: new sets pre-fill from last time, as suggestions.

Adding an exercise creates one row per set you did last time, showing those
numbers greyed out (`suggested_weight` / `suggested_reps`), not as real
values. Touching a row (typing in it or ticking Done) adopts the suggestion
for whatever is still blank; untouched rows stay blank and are dropped on
finish, so a set you skipped is never saved. "+ Add set" suggests the row
above instead of copying it.
"""
from __future__ import annotations

import html
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import sign_up

ROOT = Path(__file__).resolve().parent.parent


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _exercise_id(app, slug) -> int:
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(slug=slug).one().id


def _start(c) -> int:
    resp = c.post("/workouts/start")
    return int(re.search(r"/workouts/(\d+)$", resp.headers["Location"]).group(1))


def _add(app, c, workout_id, slug) -> int:
    resp = c.post(f"/workouts/{workout_id}/exercises",
                  data={"exercise_id": _exercise_id(app, slug)})
    return int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))


def _rows(app, we_id):
    """[(id, weight, reps, completed, unit, suggested_weight, suggested_reps)]"""
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [(s.id, s.weight, s.reps, s.completed, s.unit,
                 s.suggested_weight, s.suggested_reps)
                for s in db.session.get(WorkoutExercise, we_id).sets]


def _values(app, we_id):
    return [(w, r, done) for _, w, r, done, *_ in _rows(app, we_id)]


def _suggestions(app, we_id):
    return [(sw, sr) for *_, sw, sr in _rows(app, we_id)]


def _ids(app, we_id):
    return [row[0] for row in _rows(app, we_id)]


def _save(c, workout_id, set_id, weight="", reps="", completed=False):
    data = {"weight": weight, "reps": reps}
    if completed:
        data["completed"] = "y"
    return c.post(f"/workouts/{workout_id}/sets/{set_id}", data=data, htmx=True)


def _log_workout(app, c, entries, days_ago=1) -> int:
    """Log and finish a workout. `entries` is [(slug, [(weight, reps), ...])]."""
    from extensions import db
    from models import Workout
    workout_id = _start(c)
    for slug, sets in entries:
        we_id = _add(app, c, workout_id, slug)
        # Rows may already exist from an earlier session; match them up.
        while len(_ids(app, we_id)) < len(sets):
            c.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
        ids = _ids(app, we_id)
        for set_id in ids[len(sets):]:
            c.post(f"/workouts/{workout_id}/sets/{set_id}/delete", htmx=True)
        for set_id, (weight, reps) in zip(ids, sets):
            resp = _save(c, workout_id, set_id, "" if weight is None else str(weight),
                         str(reps), completed=True)
            assert resp.status_code == 204
    c.post(f"/workouts/{workout_id}/finish")
    with app.app_context():
        w = db.session.get(Workout, workout_id)
        w.started_at = datetime.utcnow() - timedelta(days=days_ago)
        w.finished_at = w.started_at + timedelta(minutes=45)
        db.session.commit()
    return workout_id


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def squat_history(app, alice):
    """Last time: goblet squat 50 × 10, 50 × 10, 55 × 7."""
    return _log_workout(app, alice, [("goblet-squat", [(50, 10), (50, 10), (55, 7)])])


@pytest.fixture
def squat_card(app, alice, squat_history):
    """(workout_id, we_id) of goblet squat freshly added to a new workout."""
    workout_id = _start(alice)
    return workout_id, _add(app, alice, workout_id, "goblet-squat")


# ---- rows created from last time -------------------------------------------

def test_rows_match_last_time_as_suggestions(app, squat_card):
    """One row per set last time, numbers suggested but not entered."""
    _, we_id = squat_card
    assert _suggestions(app, we_id) == [(50, 10), (50, 10), (55, 7)]
    assert _values(app, we_id) == [(None, None, False)] * 3


def test_no_history_is_one_blank_row(app, alice):
    workout_id = _start(alice)
    we_id = _add(app, alice, workout_id, "goblet-squat")
    assert _suggestions(app, we_id) == [(None, None)]
    body = _body(alice.get(f"/workouts/{workout_id}"))
    assert "data-suggested" not in body


def test_suggestions_render_as_placeholders(app, alice, squat_card):
    """Greyed-out placeholders, empty values, and data-suggested for the
    browser-side fill."""
    workout_id, we_id = squat_card
    body = _body(alice.get(f"/workouts/{workout_id}"))
    first = _ids(app, we_id)[0]
    row = re.search(rf'<form id="set-{first}" data-set-row.*?</form>', body).group(0)
    assert re.search(r'name="weight"[^>]*value=""[^>]*placeholder="50"[^>]*data-suggested="50"', row)
    assert re.search(r'name="reps"[^>]*value=""[^>]*placeholder="10"[^>]*data-suggested="10"', row)


def test_decimal_suggestion_renders_cleanly(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(22.5, 8)])])
    workout_id = _start(alice)
    _add(app, alice, workout_id, "goblet-squat")
    body = _body(alice.get(f"/workouts/{workout_id}"))
    assert 'placeholder="22.5" data-suggested="22.5"' in body


def test_bodyweight_suggestions(app, alice):
    """BW sets suggest reps only (weight stays 'BW'); added load is suggested."""
    _log_workout(app, alice, [("push-up", [(None, 15), (10, 8)])])
    workout_id = _start(alice)
    we_id = _add(app, alice, workout_id, "push-up")
    assert _suggestions(app, we_id) == [(None, 15), (10, 8)]
    body = _body(alice.get(f"/workouts/{workout_id}"))
    first, second = _ids(app, we_id)
    row1 = re.search(rf'<form id="set-{first}".*?</form>', body).group(0)
    row2 = re.search(rf'<form id="set-{second}".*?</form>', body).group(0)
    assert re.search(r'name="weight"[^>]*placeholder="BW"', row1)
    assert not re.search(r'name="weight"[^>]*data-suggested', row1)
    assert re.search(r'name="weight"[^>]*placeholder="10" data-suggested="10"', row2)


def test_rows_keep_last_times_unit(app, alice):
    """Suggestions are in the unit they were logged in, so the rows use it
    too; a kg weight must never be suggested as lb."""
    from extensions import db
    from models import User
    with app.app_context():
        User.query.filter_by(email="alice@example.com").one().unit_pref = "kg"
        db.session.commit()
    _log_workout(app, alice, [("goblet-squat", [(20, 10)])])
    with app.app_context():
        User.query.filter_by(email="alice@example.com").one().unit_pref = "lb"
        db.session.commit()
    workout_id = _start(alice)
    we_id = _add(app, alice, workout_id, "goblet-squat")
    assert [row[4] for row in _rows(app, we_id)] == ["kg"]


def test_only_your_finished_workouts_seed_rows(app, two_clients):
    a, b = two_clients
    sign_up(a, "a@example.com", "A")
    sign_up(b, "b@example.com", "B")
    _log_workout(app, a, [("goblet-squat", [(50, 10), (50, 10)])])
    workout_id = _start(b)
    we_id = _add(app, b, workout_id, "goblet-squat")
    assert _suggestions(app, we_id) == [(None, None)]


def test_same_exercise_twice_in_open_workout_uses_finished_history(app, alice, squat_card):
    """A second card of the exercise in the same open workout still seeds
    from the last finished workout, not from the first card."""
    workout_id, we_id = squat_card
    _save(alice, workout_id, _ids(app, we_id)[0], "60", "5", completed=True)
    second = _add(app, alice, workout_id, "goblet-squat")
    assert _suggestions(app, second) == [(50, 10), (50, 10), (55, 7)]


def test_new_custom_exercise_added_to_workout_has_one_blank_row(app, alice):
    """Creating from the picker adds it to the workout; with no history and
    no id yet there's nothing to look up."""
    workout_id = _start(alice)
    resp = alice.post(f"/exercises/new?workout_id={workout_id}", data={
        "name": "Ring Dip", "movement_pattern": "vertical-push",
        "primary_muscles": ["chest"], "is_compound": "yes",
        "difficulty": "2", "progression": "reps",
    })
    assert resp.status_code == 302
    we_id = int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))
    assert _suggestions(app, we_id) == [(None, None)]


# ---- touching a row adopts its suggestion ------------------------------------

def test_done_on_untouched_row_saves_the_suggestion(app, alice, squat_card):
    workout_id, we_id = squat_card
    resp = _save(alice, workout_id, _ids(app, we_id)[2], completed=True)
    assert resp.status_code == 204
    assert _values(app, we_id)[2] == (55, 7, True)


def test_typing_reps_adopts_the_suggested_weight(app, alice, squat_card):
    """The usual case: same weight, different reps."""
    workout_id, we_id = squat_card
    _save(alice, workout_id, _ids(app, we_id)[0], reps="12")
    assert _values(app, we_id)[0] == (50, 12, False)


def test_typing_weight_adopts_the_suggested_reps(app, alice, squat_card):
    workout_id, we_id = squat_card
    _save(alice, workout_id, _ids(app, we_id)[0], weight="55")
    assert _values(app, we_id)[0] == (55, 10, False)


def test_typed_values_win(app, alice, squat_card):
    workout_id, we_id = squat_card
    _save(alice, workout_id, _ids(app, we_id)[0], "60", "6", completed=True)
    assert _values(app, we_id)[0] == (60, 6, True)


def test_untouched_row_stays_blank(app, alice, squat_card):
    """Unticking Done with both fields cleared leaves the row blank, so the
    suggestion only sticks when you actually did the set."""
    workout_id, we_id = squat_card
    _save(alice, workout_id, _ids(app, we_id)[0])
    assert _values(app, we_id)[0] == (None, None, False)


def test_invalid_input_is_rejected_not_filled(app, alice, squat_card):
    workout_id, we_id = squat_card
    resp = _save(alice, workout_id, _ids(app, we_id)[0], weight="heavy", completed=True)
    assert resp.status_code == 200 and "Weight must be a number." in _body(resp)
    assert _values(app, we_id)[0] == (None, None, False)


def test_skipped_rows_are_dropped_on_finish(app, alice, squat_card):
    """The point of suggestions: rows you never touched aren't saved."""
    workout_id, we_id = squat_card
    ids = _ids(app, we_id)
    _save(alice, workout_id, ids[0], completed=True)
    _save(alice, workout_id, ids[1], reps="9")
    resp = alice.post(f"/workouts/{workout_id}/finish", follow_redirects=True)
    assert "Saved to History: 1 exercise, 2 sets." in _body(resp)


def test_all_skipped_discards_the_workout(app, alice, squat_card):
    workout_id, _ = squat_card
    resp = alice.post(f"/workouts/{workout_id}/finish", follow_redirects=True)
    assert "Nothing was logged, so the workout was discarded." in _body(resp)


def test_history_edits_never_use_suggestions(app, alice, squat_history):
    """Finished sets must stay complete; clearing reps in History is an
    error, not a silent refill from the old suggestion."""
    from extensions import db
    from models import Workout
    with app.app_context():
        set_id = db.session.get(Workout, squat_history).exercises[0].sets[0].id
    resp = alice.post(f"/history/{squat_history}/sets/{set_id}", htmx=True,
                      data={"weight": "50", "reps": ""})
    assert "Enter reps, or delete the set." in _body(resp)


# ---- + Add set ---------------------------------------------------------------

def test_add_set_after_a_touched_row_suggests_its_values(app, alice):
    workout_id = _start(alice)
    we_id = _add(app, alice, workout_id, "goblet-squat")
    _save(alice, workout_id, _ids(app, we_id)[0], "45", "12", completed=True)
    alice.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    assert _values(app, we_id)[1] == (None, None, False)
    assert _suggestions(app, we_id)[1] == (45, 12)


def test_add_set_after_an_untouched_row_carries_its_suggestion(app, alice, squat_card):
    workout_id, we_id = squat_card
    alice.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    assert _suggestions(app, we_id)[-1] == (55, 7)
    assert _values(app, we_id)[-1] == (None, None, False)


def test_added_set_is_dropped_unless_touched(app, alice):
    """An accidental "+ Add set" no longer saves a duplicate set."""
    workout_id = _start(alice)
    we_id = _add(app, alice, workout_id, "goblet-squat")
    _save(alice, workout_id, _ids(app, we_id)[0], "45", "12", completed=True)
    alice.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    resp = alice.post(f"/workouts/{workout_id}/finish", follow_redirects=True)
    assert "Saved to History: 1 exercise, 1 set." in _body(resp)


# ---- the browser half and the migration ------------------------------------

def test_base_template_fills_suggestions_before_htmx_sends(client):
    """The JS mirror of the server rule: only data-set-row forms, only when
    something is typed or Done is ticked, only blank inputs."""
    body = client.get("/login").get_data(as_text=True)
    script = body[body.index("data-set-row") - 400: body.index("data-set-row") + 900]
    assert "htmx:configRequest" in script
    assert "input.dataset.suggested" in script
    assert "if (!typed && !done) return;" in script
    assert "event.detail.parameters[input.name] = input.value;" in script


def test_history_rows_have_no_suggestions(app, alice, squat_history):
    body = _body(alice.get(f"/history/{squat_history}"))
    assert "data-suggested" not in body


def test_adds_suggestion_columns_to_an_existing_database(tmp_path, monkeypatch):
    """A pre-3B database gains both columns on boot, keeping its sets. The
    old table is rebuilt without them rather than using DROP COLUMN, which
    older SQLite builds lack."""
    db_file = tmp_path / "old.sqlite3"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("FLASK_SECRET_KEY", "test")
    from app import create_app
    create_app()
    con = sqlite3.connect(db_file)
    con.execute("INSERT INTO users (email, name, password_hash, unit_pref, created_at) "
                "VALUES ('o@example.com', 'O', 'x', 'lb', '2026-01-01')")
    con.execute("INSERT INTO workouts (user_id, started_at, finished_at) "
                "VALUES (1, '2026-01-01', '2026-01-01')")
    con.execute("INSERT INTO workout_exercises (workout_id, exercise_id, position) VALUES (1, 1, 0)")
    con.execute("INSERT INTO workout_sets (client_id, workout_exercise_id, position, weight, unit, "
                "reps, completed, is_warmup, logged_at) "
                "VALUES ('c1', 1, 0, 100, 'lb', 5, 1, 0, '2026-01-01')")
    old = [row[1] for row in con.execute("PRAGMA table_info(workout_sets)")
           if row[1] not in ("suggested_weight", "suggested_reps")]
    cols = ", ".join(old)
    con.executescript(f"""
        CREATE TABLE workout_sets_old AS SELECT {cols} FROM workout_sets;
        DROP TABLE workout_sets;
        ALTER TABLE workout_sets_old RENAME TO workout_sets;
    """)
    con.commit()
    con.close()

    create_app()
    create_app()  # idempotent
    con = sqlite3.connect(db_file)
    columns = {row[1] for row in con.execute("PRAGMA table_info(workout_sets)")}
    assert {"suggested_weight", "suggested_reps"} <= columns
    assert con.execute("SELECT weight, reps FROM workout_sets").fetchall() == [(100.0, 5)]
    con.close()
