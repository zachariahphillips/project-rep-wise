"""
Phase 4A regression: save a finished workout as a template.

"Save as template" on a History workout names a `Template` whose rows are
the workout's exercise cards in order, each with its working-set count and
the fewest-to-most reps logged. A Templates screen (linked from Today)
lists them; each one can be renamed or deleted. Templates are per user,
and an exercise in a template is archived rather than deleted.
"""
from __future__ import annotations

import html
import re
import sqlite3
from datetime import datetime, timedelta

import pytest

from conftest import sign_up


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _exercise_id(app, slug) -> int:
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(slug=slug).one().id


def _ids(app, we_id):
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [s.id for s in db.session.get(WorkoutExercise, we_id).sets]


def _log_workout(app, c, entries, days_ago=None):
    """Log and finish a workout through the real routes; `entries` is
    [(slug, [(weight, reps)])]. Returns the workout id."""
    from extensions import db
    from models import Workout
    resp = c.post("/workouts/start")
    workout_id = int(re.search(r"/workouts/(\d+)$", resp.headers["Location"]).group(1))
    for slug, sets in entries:
        resp = c.post(f"/workouts/{workout_id}/exercises",
                      data={"exercise_id": _exercise_id(app, slug)})
        we_id = int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))
        while len(_ids(app, we_id)) < len(sets):
            c.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
        ids = _ids(app, we_id)
        for set_id in ids[len(sets):]:
            c.post(f"/workouts/{workout_id}/sets/{set_id}/delete", htmx=True)
        for set_id, (weight, reps) in zip(ids, sets):
            c.post(f"/workouts/{workout_id}/sets/{set_id}", htmx=True, data={
                "weight": "" if weight is None else str(weight), "reps": str(reps),
                "completed": "y"})
    if days_ago is not None:
        with app.app_context():
            w = db.session.get(Workout, workout_id)
            w.started_at = datetime.utcnow() - timedelta(days=days_ago)
            db.session.commit()
    c.post(f"/workouts/{workout_id}/finish")
    return workout_id


def _templates(app):
    from models import Template
    with app.app_context():
        return [(t.name, [(r.exercise.slug, r.sets, r.rep_min, r.rep_max) for r in t.exercises])
                for t in Template.query.order_by(Template.id)]


def _save(c, workout_id, name):
    return c.post(f"/history/{workout_id}/save-template", data={"name": name})


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def workout(app, alice):
    return _log_workout(app, alice, [("goblet-squat", [(50, 10), (50, 9), (55, 8)]),
                                     ("push-up", [(None, 15), (None, 12)])])


# ---- saving -----------------------------------------------------------------

def test_history_detail_offers_save_as_template(alice, workout):
    body = _body(alice.get(f"/history/{workout}"))
    assert f'id="save-template" href="/history/{workout}/save-template"' in body


def test_save_page_previews_the_rows(alice, workout):
    body = _body(alice.get(f"/history/{workout}/save-template"))
    preview = re.search(r'<div id="template-preview">.*?</ol>', body).group(0)
    assert re.search(r"Goblet Squat.*3 × 8–10.*Push-Up.*2 × 12–15", preview)


def test_saving_copies_set_counts_and_rep_ranges(app, alice, workout):
    resp = _save(alice, workout, "  Legs and push  ")
    template_id = int(re.search(r"/templates/(\d+)$", resp.headers["Location"]).group(1))
    assert _templates(app) == [("Legs and push", [("goblet-squat", 3, 8, 10), ("push-up", 2, 12, 15)])]
    body = _body(alice.get(f"/templates/{template_id}"))
    assert "Saved template Legs and push." in body
    # 4C made this page the editor, so the rows show as inputs.
    values = re.findall(r'name="(sets|rep_min|rep_max)"[^>]*value="(\d+)"', body)
    assert values == [("sets", "3"), ("rep_min", "8"), ("rep_max", "10"),
                      ("sets", "2"), ("rep_min", "12"), ("rep_max", "15")]


def test_one_rep_count_shows_as_a_single_number(app, alice):
    workout = _log_workout(app, alice, [("goblet-squat", [(50, 8), (50, 8)])])
    _save(alice, workout, "Fives")
    from models import Template
    with app.app_context():
        assert Template.query.one().exercises[0].target == "2 × 8"


def test_two_cards_of_one_exercise_stay_two_rows(app, alice):
    workout = _log_workout(app, alice, [("goblet-squat", [(50, 10)]),
                                        ("push-up", [(None, 15)]),
                                        ("goblet-squat", [(30, 15), (30, 12)])])
    _save(alice, workout, "Squat sandwich")
    assert _templates(app)[0][1] == [("goblet-squat", 1, 10, 10), ("push-up", 1, 15, 15),
                                     ("goblet-squat", 2, 12, 15)]


def test_set_count_is_capped(app, alice):
    """4C's editor allows 1–10 sets, so a saved template can't start outside that."""
    workout = _log_workout(app, alice, [("push-up", [(None, 10)] * 12)])
    _save(alice, workout, "Lots")
    assert _templates(app)[0][1] == [("push-up", 10, 10, 10)]


def test_warmups_dont_count(app, alice, workout):
    from extensions import db
    from models import Workout
    with app.app_context():
        squat = db.session.get(Workout, workout).exercises[0]
        squat.sets[0].is_warmup = True
        squat.sets[0].reps = 20
        db.session.commit()
    _save(alice, workout, "No warmups")
    assert _templates(app)[0][1][0] == ("goblet-squat", 2, 8, 9)


def test_name_is_required_and_capped(app, alice, workout):
    assert "Give it a name." in _body(_save(alice, workout, "   "))
    assert "Keep it under 60 characters." in _body(_save(alice, workout, "x" * 61))
    assert _templates(app) == []


def test_names_are_unique_per_user_ignoring_case(app, alice, workout):
    _save(alice, workout, "Push day")
    resp = _save(alice, workout, "push DAY")
    assert resp.status_code == 200
    assert "You already have a template called push DAY." in _body(resp)
    assert len(_templates(app)) == 1


def test_open_and_foreign_workouts_cant_be_saved(app, alice, workout):
    open_id = int(re.search(r"/workouts/(\d+)$",
                            alice.post("/workouts/start").headers["Location"]).group(1))
    assert alice.get(f"/history/{open_id}/save-template").status_code == 404
    alice.post("/logout")
    sign_up(alice, "mallory@example.com", "Mallory")
    assert alice.get(f"/history/{workout}/save-template").status_code == 404
    assert _save(alice, workout, "Mine now").status_code == 404
    assert _templates(app) == []


# ---- the Templates screen ---------------------------------------------------

def test_today_links_to_templates(alice):
    assert 'id="templates-link" href="/templates"' in _body(alice.get("/today"))
    alice.post("/workouts/start")
    assert 'id="templates-link" href="/templates"' in _body(alice.get("/today"))


def test_empty_state_points_to_history(alice):
    body = _body(alice.get("/templates"))
    assert "No templates yet" in body and 'href="/history"' in body


def test_list_is_alphabetical_and_shows_exercises(app, alice, workout):
    _save(alice, workout, "upper B")
    _save(alice, workout, "Lower")
    _save(alice, workout, "Upper A")
    body = _body(alice.get("/templates"))
    names = re.findall(r'<li id="template-\d+">.*?<p class="min-w-0 truncate font-display[^"]*">(.*?)</p>', body)
    assert names == ["Lower", "Upper A", "upper B"]
    assert "2 exercises" in body and "Goblet Squat, Push-Up" in body


def test_other_users_templates_are_invisible(app, alice, workout):
    _save(alice, workout, "Alice's")
    from models import Template
    with app.app_context():
        template_id = Template.query.one().id
    alice.post("/logout")
    sign_up(alice, "mallory@example.com", "Mallory")
    assert "Alice's" not in _body(alice.get("/templates"))
    assert alice.get(f"/templates/{template_id}").status_code == 404
    assert alice.post(f"/templates/{template_id}", data={"name": "Mine"}).status_code == 404
    assert alice.post(f"/templates/{template_id}/delete").status_code == 404
    assert _templates(app)[0][0] == "Alice's"


def test_rename(app, alice, workout):
    _save(alice, workout, "Old")
    _save(alice, workout, "Taken")
    from models import Template
    with app.app_context():
        template_id = Template.query.filter_by(name="Old").one().id
    resp = alice.post(f"/templates/{template_id}", data={"name": "taken"})
    assert "You already have a template called taken." in _body(resp)
    alice.post(f"/templates/{template_id}", data={"name": "old"})  # its own name, new case
    resp = alice.post(f"/templates/{template_id}", data={"name": "New name"},
                      follow_redirects=True)
    assert "Renamed." in _body(resp)
    assert [t[0] for t in _templates(app)] == ["New name", "Taken"]


def test_delete_keeps_workouts_started_from_it(app, alice, workout):
    """4B links workouts to their template; deleting it just unlinks them."""
    from extensions import db
    from models import Template, Workout
    _save(alice, workout, "Gone soon")
    with app.app_context():
        template_id = Template.query.one().id
        db.session.get(Workout, workout).template_id = template_id
        db.session.commit()
    resp = alice.post(f"/templates/{template_id}/delete", follow_redirects=True)
    assert "Deleted template Gone soon." in _body(resp)
    with app.app_context():
        assert Template.query.count() == 0
        assert db.session.get(Workout, workout).template_id is None
        assert db.session.execute(db.text("SELECT COUNT(*) FROM template_exercises")).scalar() == 0


def test_delete_confirm_escapes_the_name(app, alice, workout):
    _save(alice, workout, "</script>'\"")
    from models import Template
    with app.app_context():
        template_id = Template.query.one().id
    raw = alice.get(f"/templates/{template_id}").get_data(as_text=True)
    assert "</script>'\"" not in raw


# ---- archived exercises -----------------------------------------------------

def _custom(app, c, name="Landmine Press"):
    c.post("/exercises/new", data={
        "name": name, "movement_pattern": "vertical-push", "primary_muscles": ["chest"],
        "is_compound": "yes", "difficulty": "2", "progression": "small"})
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(name=name).one().slug


def test_archived_exercises_stay_in_templates_marked(app, alice):
    slug = _custom(app, alice)
    workout = _log_workout(app, alice, [(slug, [(45, 10)])])
    _save(alice, workout, "With custom")
    alice.post(f"/exercises/{slug}/delete")
    from models import Template
    with app.app_context():
        template_id = Template.query.one().id
    body = _body(alice.get(f"/templates/{template_id}"))
    assert re.search(r"Landmine Press</span>\s*<span[^>]*>Archived</span>", body)


def test_exercise_in_a_template_is_archived_not_deleted(app, alice):
    """Its logged sets are gone, but the template still needs it."""
    slug = _custom(app, alice)
    workout = _log_workout(app, alice, [(slug, [(45, 10)])])
    _save(alice, workout, "Keeps it")
    alice.post(f"/history/{workout}/delete")
    body = _body(alice.get(f"/exercises/{slug}"))
    assert "Archive exercise" in body
    assert "It's in 1 of your templates, so it'll be archived instead of deleted" in body
    resp = alice.post(f"/exercises/{slug}/delete", follow_redirects=True)
    assert "your past workouts, templates, and plans keep it." in _body(resp)
    assert _templates(app)[0][1] == [(slug, 1, 10, 10)]


# ---- migration --------------------------------------------------------------

def test_adds_template_id_to_an_existing_database(tmp_path, monkeypatch):
    """A pre-4A workouts table gains the column on boot and keeps its rows.
    It's rebuilt without the column rather than using DROP COLUMN, which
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
    cols = ", ".join(row[1] for row in con.execute("PRAGMA table_info(workouts)")
                     if row[1] != "template_id")
    con.executescript(f"""
        CREATE TABLE workouts_old AS SELECT {cols} FROM workouts;
        DROP TABLE workouts;
        ALTER TABLE workouts_old RENAME TO workouts;
    """)
    con.commit()
    con.close()

    create_app()
    create_app()  # idempotent
    con = sqlite3.connect(db_file)
    assert "template_id" in {row[1] for row in con.execute("PRAGMA table_info(workouts)")}
    assert con.execute("SELECT user_id, template_id FROM workouts").fetchall() == [(1, None)]
    con.close()
