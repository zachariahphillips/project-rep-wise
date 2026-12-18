"""
Phase 4B regression: start a workout from a template.

Starting creates the open workout linked to the template, with its
exercises in order. Every row is a suggestion, not a logged set (the 3B
rule): reps at the top of the range, weight from the same set of your last
session. Each card shows its target, copied onto the workout so later
template edits don't rewrite it. Archived exercises are skipped, and
starting is blocked while another workout is open.
"""
from __future__ import annotations

import re
import sqlite3

import pytest

from conftest import sign_up
from test_phase_4a import _body, _exercise_id, _log_workout, _save


def _template_id(app, name=None) -> int:
    from models import Template
    with app.app_context():
        query = Template.query if name is None else Template.query.filter_by(name=name)
        return query.one().id


def _start(c, template_id, **kwargs):
    return c.post(f"/templates/{template_id}/start", **kwargs)


def _open_workout(app):
    from models import Workout
    with app.app_context():
        w = Workout.query.filter(Workout.finished_at.is_(None)).one_or_none()
        if w is None:
            return None
        return {
            "id": w.id,
            "template_id": w.template_id,
            "rows": [(we.exercise.slug, we.target,
                      [(s.weight, s.reps, s.suggested_weight, s.suggested_reps, s.unit)
                       for s in we.sets])
                     for we in w.exercises],
        }


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def template(app, alice):
    """Goblet squat 2 × 8–10 and push-up 2 × 12–15, saved from a workout."""
    workout = _log_workout(app, alice, [("goblet-squat", [(50, 10), (55, 8)]),
                                        ("push-up", [(None, 15), (None, 12)])], days_ago=3)
    _save(alice, workout, "Full body A")
    return _template_id(app)


def _set_row(app, template_id, position, **values):
    from extensions import db
    from models import Template
    with app.app_context():
        row = db.session.get(Template, template_id).exercises[position]
        for field, value in values.items():
            setattr(row, field, value)
        db.session.commit()


# ---- starting ---------------------------------------------------------------

def test_today_lists_templates_to_start(alice, template):
    body = _body(alice.get("/today"))
    section = re.search(r'<section id="start-from-template".*?</section>', body).group(0)
    assert f'action="/templates/{template}/start"' in section
    assert "Full body A" in section and "2 exercises" in section


def test_today_hides_templates_while_a_workout_is_open(alice, template):
    alice.post("/workouts/start")
    assert 'id="start-from-template"' not in _body(alice.get("/today"))


def test_today_without_templates_has_no_section(alice):
    assert 'id="start-from-template"' not in _body(alice.get("/today"))


def test_start_creates_a_linked_workout_of_suggestions(app, alice, template):
    resp = _start(alice, template)
    workout = _open_workout(app)
    assert resp.headers["Location"].endswith(f"/workouts/{workout['id']}")
    assert workout["template_id"] == template
    assert workout["rows"] == [
        ("goblet-squat", "2 × 8–10", [(None, None, 50.0, 10, "lb"), (None, None, 55.0, 10, "lb")]),
        ("push-up", "2 × 12–15", [(None, None, None, 15, "lb"), (None, None, None, 15, "lb")]),
    ]


def test_weights_come_from_the_newest_session(app, alice, template):
    _log_workout(app, alice, [("goblet-squat", [(60, 5)])], days_ago=1)
    _start(alice, template)
    assert [s[2] for s in _open_workout(app)["rows"][0][2]] == [60.0, 60.0]


def test_extra_sets_reuse_the_last_sets_weight(app, alice, template):
    _set_row(app, template, 0, sets=4)
    _start(alice, template)
    assert [s[2] for s in _open_workout(app)["rows"][0][2]] == [50.0, 55.0, 55.0, 55.0]


def test_kg_sessions_suggest_kg(app, alice):
    from extensions import db
    from models import WorkoutSet
    workout = _log_workout(app, alice, [("goblet-squat", [(20, 10)])], days_ago=2)
    with app.app_context():
        for s in WorkoutSet.query.all():
            s.unit = "kg"
        db.session.commit()
    _save(alice, workout, "Metric")
    _start(alice, _template_id(app))
    assert _open_workout(app)["rows"][0][2] == [(None, None, 20.0, 10, "kg")]


def test_warmups_dont_set_the_weight(app, alice, template):
    from extensions import db
    from models import Workout
    with app.app_context():
        squat = Workout.query.one().exercises[0]
        squat.sets[0].is_warmup = True
        db.session.commit()
    _start(alice, template)
    assert [s[2] for s in _open_workout(app)["rows"][0][2]] == [55.0, 55.0]


def test_an_exercise_never_logged_suggests_only_reps(app, client):
    sign_up(client, "kim@example.com", "Kim", unit_pref="kg")
    workout = _log_workout(app, client, [("push-up", [(None, 10)])])
    _save(client, workout, "Then bench")
    from extensions import db
    from models import Exercise, Template, TemplateExercise
    with app.app_context():
        bench = Exercise.query.filter(Exercise.slug != "push-up",
                                      Exercise.owner_user_id.is_(None)).first()
        template = db.session.get(Template, _template_id(app))
        template.exercises.append(TemplateExercise(
            position=1, exercise_id=bench.id, sets=1, rep_min=5, rep_max=5))
        db.session.commit()
    _start(client, _template_id(app))
    assert _open_workout(app)["rows"][1][1:] == ("1 × 5", [(None, None, None, 5, "kg")])


def test_untouched_rows_are_dropped_and_touched_ones_kept(app, alice, template):
    """Ticking Done on a row saves its suggestion; the rest never happened."""
    _start(alice, template)
    workout = _open_workout(app)
    from extensions import db
    from models import Workout
    with app.app_context():
        first_set = db.session.get(Workout, workout["id"]).exercises[0].sets[0].id
    resp = alice.post(f"/workouts/{workout['id']}/sets/{first_set}", htmx=True,
                      data={"weight": "", "reps": "", "completed": "y"})
    assert resp.status_code == 204
    resp = alice.post(f"/workouts/{workout['id']}/finish", follow_redirects=True)
    assert "Saved to History: 1 exercise, 1 set." in _body(resp)


def test_finished_workout_keeps_its_template_and_targets(app, alice, template):
    _start(alice, template)
    workout_id = _open_workout(app)["id"]
    from extensions import db
    from models import Workout
    with app.app_context():
        first_set = db.session.get(Workout, workout_id).exercises[0].sets[0].id
    alice.post(f"/workouts/{workout_id}/sets/{first_set}", htmx=True,
               data={"weight": "52", "reps": "9", "completed": "y"})
    alice.post(f"/workouts/{workout_id}/finish")
    with app.app_context():
        assert db.session.get(Workout, workout_id).template_id == template
    assert re.search(r"Target <span[^>]*>2 × 8–10</span>", _body(alice.get(f"/history/{workout_id}")))


# ---- the workout screen -----------------------------------------------------

def test_cards_show_targets_and_the_template_name(app, alice, template):
    _start(alice, template)
    workout_id = _open_workout(app)["id"]
    body = _body(alice.get(f"/workouts/{workout_id}"))
    assert '<span id="from-template">Full body A</span> · Started' in body
    assert re.search(r'id="target-\d+"[^>]*> Target <span[^>]*>2 × 8–10</span>', body)
    assert re.search(r'id="target-\d+"[^>]*> Target <span[^>]*>2 × 12–15</span>', body)
    assert "Last time," in body


def test_target_survives_an_htmx_swap(app, alice, template):
    _start(alice, template)
    workout_id = _open_workout(app)["id"]
    from extensions import db
    from models import Workout
    with app.app_context():
        we_id = db.session.get(Workout, workout_id).exercises[0].id
    resp = alice.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    assert f'id="target-{we_id}"' in _body(resp)


def test_exercises_added_by_hand_have_no_target(app, alice, template):
    _start(alice, template)
    workout_id = _open_workout(app)["id"]
    alice.post(f"/workouts/{workout_id}/exercises",
               data={"exercise_id": _exercise_id(app, "goblet-squat")})
    assert [row[1] for row in _open_workout(app)["rows"]] == ["2 × 8–10", "2 × 12–15", None]


def test_empty_workouts_show_no_template_or_targets(app, alice):
    alice.post("/workouts/start")
    body = _body(alice.get(f"/workouts/{_open_workout(app)['id']}"))
    assert 'id="from-template"' not in body and 'id="target-' not in body


def test_editing_the_template_later_doesnt_change_the_workout(app, alice, template):
    _start(alice, template)
    _set_row(app, template, 0, sets=5, rep_min=3, rep_max=5)
    assert _open_workout(app)["rows"][0][1] == "2 × 8–10"


def test_deleting_the_template_keeps_the_started_workout(app, alice, template):
    _start(alice, template)
    alice.post(f"/templates/{template}/delete")
    workout = _open_workout(app)
    assert workout["template_id"] is None
    assert workout["rows"][0][1] == "2 × 8–10"
    assert 'id="from-template"' not in _body(alice.get(f"/workouts/{workout['id']}"))


# ---- when starting is refused ----------------------------------------------

def test_blocked_while_a_workout_is_open(app, alice, template):
    alice.post("/workouts/start")
    open_id = _open_workout(app)["id"]
    assert 'id="start-blocked"' in _body(alice.get(f"/templates/{template}"))
    resp = _start(alice, template, follow_redirects=True)
    assert "You already have a workout in progress. Finish or discard it first." in _body(resp)
    assert _open_workout(app) == {"id": open_id, "template_id": None, "rows": []}


def test_template_page_offers_start_when_nothing_is_open(alice, template):
    body = _body(alice.get(f"/templates/{template}"))
    assert f'id="start-template" action="/templates/{template}/start"' in body
    assert 'id="start-blocked"' not in body


def _custom(app, c, name="Landmine Press"):
    c.post("/exercises/new", data={
        "name": name, "movement_pattern": "vertical-push", "primary_muscles": ["chest"],
        "is_compound": "yes", "difficulty": "2", "progression": "small"})
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(name=name).one().slug


def test_archived_exercises_are_skipped_with_a_note(app, alice):
    slug = _custom(app, alice)
    workout = _log_workout(app, alice, [(slug, [(45, 10)]), ("push-up", [(None, 15)])])
    _save(alice, workout, "Mixed")
    alice.post(f"/exercises/{slug}/delete")
    resp = _start(alice, _template_id(app), follow_redirects=True)
    assert "Skipped Landmine Press: archived." in _body(resp)
    assert [row[0] for row in _open_workout(app)["rows"]] == ["push-up"]


def test_all_archived_starts_nothing(app, alice):
    slug = _custom(app, alice)
    workout = _log_workout(app, alice, [(slug, [(45, 10)])])
    _save(alice, workout, "Only custom")
    alice.post(f"/exercises/{slug}/delete")
    resp = _start(alice, _template_id(app), follow_redirects=True)
    assert "Every exercise in this template is archived" in _body(resp)
    assert _open_workout(app) is None


def test_empty_template_starts_nothing(app, alice, template):
    from extensions import db
    from models import Template
    with app.app_context():
        row = db.session.get(Template, template)
        row.exercises.clear()
        db.session.commit()
    resp = _start(alice, template, follow_redirects=True)
    assert "This template has no exercises yet." in _body(resp)
    assert _open_workout(app) is None


def test_someone_elses_template_is_a_404(app, alice, template):
    alice.post("/logout")
    sign_up(alice, "mallory@example.com", "Mallory")
    assert _start(alice, template).status_code == 404
    assert _open_workout(app) is None


# ---- migration --------------------------------------------------------------

def test_adds_target_columns_to_an_existing_database(tmp_path, monkeypatch):
    """A pre-4B workout_exercises table gains the three target columns on
    boot and keeps its rows. It's rebuilt without them rather than using
    DROP COLUMN, which older SQLite builds lack."""
    db_file = tmp_path / "old.sqlite3"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("FLASK_SECRET_KEY", "test")
    from app import create_app
    create_app()
    new = ("target_sets", "target_rep_min", "target_rep_max")
    con = sqlite3.connect(db_file)
    con.execute("INSERT INTO users (email, name, password_hash, unit_pref, created_at) "
                "VALUES ('o@example.com', 'O', 'x', 'lb', '2026-01-01')")
    con.execute("INSERT INTO workouts (user_id, started_at, finished_at) "
                "VALUES (1, '2026-01-01', '2026-01-01')")
    con.execute("INSERT INTO workout_exercises (workout_id, exercise_id, position) VALUES (1, 1, 0)")
    cols = ", ".join(row[1] for row in con.execute("PRAGMA table_info(workout_exercises)")
                     if row[1] not in new)
    con.executescript(f"""
        CREATE TABLE workout_exercises_old AS SELECT {cols} FROM workout_exercises;
        DROP TABLE workout_exercises;
        ALTER TABLE workout_exercises_old RENAME TO workout_exercises;
    """)
    con.commit()
    con.close()

    create_app()
    create_app()  # idempotent
    con = sqlite3.connect(db_file)
    assert set(new) <= {row[1] for row in con.execute("PRAGMA table_info(workout_exercises)")}
    assert con.execute("SELECT workout_id, target_sets FROM workout_exercises").fetchall() == [(1, None)]
    con.close()
