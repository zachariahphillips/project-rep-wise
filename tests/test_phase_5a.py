"""
Phase 5A regression: the goals questionnaire.

Six questions, one per screen, answered in order. Answers live in the
session until the last step saves a TrainingProfile; the summary page edits
one answer at a time. Today offers "Build me a plan" until there's a
profile, and "Not now" hides it. Choices are validated server-side.
"""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path

import pytest

from conftest import log_in, log_out, sign_up
from test_phase_4a import _body

ANSWERS = [
    ("goal", {"goal": "muscle"}),
    ("experience", {"experience": "beginner"}),
    ("days", {"days_per_week": "4"}),
    ("minutes", {"minutes_per_session": "60"}),
    ("equipment", {"equipment_choice": "dumbbells-only"}),
    ("limitations", {"limitations": ["lower-back", "knees"]}),
]


def _profile(app, email="alice@example.com"):
    from extensions import db
    from models import TrainingProfile, User
    with app.app_context():
        user = db.session.query(User).filter_by(email=email).one()
        p = db.session.query(TrainingProfile).filter_by(user_id=user.id).one_or_none()
        if p is None:
            return None
        return {"goal": p.goal, "experience": p.experience, "days": p.days_per_week,
                "minutes": p.minutes_per_session, "equipment_choice": p.equipment_choice,
                "equipment": p.equipment, "limitations": p.limitations}


def _profile_count(app):
    from extensions import db
    from models import TrainingProfile
    with app.app_context():
        return db.session.query(TrainingProfile).count()


def _checked(body, value):
    """True if the input with this value is checked, whatever the attribute order."""
    return any("checked" in tag for tag in re.findall(r"<input[^>]*>", body)
               if f'value="{value}"' in tag)


def _answer(c, step, data):
    return c.post(f"/plan/setup/{step}", data=data)


def _complete(c, overrides=None):
    c.get("/plan/setup")
    resp = None
    for step, data in ANSWERS:
        resp = _answer(c, step, (overrides or {}).get(step, data))
    return resp


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def answered(app, alice):
    _complete(alice)
    return alice


# ---- the planner package stays pure ------------------------------------------

def test_planner_package_has_no_app_imports():
    forbidden = {"flask", "flask_sqlalchemy", "flask_login", "sqlalchemy", "models",
                 "extensions", "app", "forms"}
    for path in (Path(__file__).resolve().parent.parent / "planner").glob("*.py"):
        tree = ast.parse(path.read_text())
        imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree)
                    if isinstance(n, ast.Import)}
        imported |= {n.module.split(".")[0] for n in ast.walk(tree)
                     if isinstance(n, ast.ImportFrom) and n.module}
        assert not imported & forbidden, path.name


def test_equipment_choices_resolve_to_vocabulary_lists():
    from exercise_vocab import EQUIPMENT
    from planner import vocab
    assert vocab.equipment_for("full-gym") == list(EQUIPMENT)
    assert vocab.equipment_for("dumbbells-only") == ["dumbbells"]
    assert vocab.equipment_for("bodyweight") == []
    assert vocab.equipment_for("home-gym", ["cable"]) == [
        "barbell", "rack", "bench", "dumbbells", "pull-up-bar"], "custom ticks ignored"
    assert vocab.equipment_for("custom", ["pull-up-bar", "dumbbells"]) == [
        "dumbbells", "pull-up-bar"], "vocabulary order"
    assert vocab.describe_equipment("custom", []) == "No equipment"
    assert vocab.describe_equipment("custom", ["pull-up-bar"]) == "Pull-up bar"
    assert vocab.describe_limitations([]) == "None"
    assert vocab.describe_limitations(["lower-back"]) == "Lower back"


# ---- Today -------------------------------------------------------------------

def test_today_offers_build_me_a_plan(alice):
    body = _body(alice.get("/today"))
    assert 'id="plan-card"' in body
    assert "Build me a plan" in body
    assert 'href="/plan/setup"' in body
    assert 'action="/plan/hide-card"' in body
    assert 'id="plan-link"' not in body


def test_not_now_hides_the_card_for_good(app, alice):
    resp = alice.post("/plan/hide-card", follow_redirects=True)
    body = _body(resp)
    assert resp.request.path == "/today"
    assert 'id="plan-card"' not in body
    assert 'id="plan-link" href="/plan/setup"' in body, "still reachable"
    log_out(alice)
    log_in(alice, "alice@example.com")
    assert 'id="plan-card"' not in _body(alice.get("/today"))


def test_card_hidden_while_a_workout_is_open(alice):
    alice.post("/workouts/start")
    body = _body(alice.get("/today"))
    assert 'id="plan-card"' not in body
    assert 'id="plan-link"' in body


def test_today_links_to_goals_once_answered(answered):
    body = _body(answered.get("/today"))
    assert 'id="plan-card"' not in body
    assert 'id="plan-link" href="/plan/goals"' in body
    assert "Your goals" in body


def test_hide_card_is_post_only(alice):
    assert alice.get("/plan/hide-card").status_code == 405


# ---- the questionnaire -------------------------------------------------------

def test_setup_starts_at_the_first_question(alice):
    resp = alice.get("/plan/setup")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/plan/setup/goal")
    body = _body(alice.get("/plan/setup/goal"))
    assert "What&#39;s your main goal?" in body or "What's your main goal?" in body
    assert "Question 1 of 6" in body
    assert "Build muscle" in body and "Moderate weights in the 6–15 rep range." in body
    assert 'id="setup-back" href="/today"' in body


def test_full_run_saves_a_profile(app, alice):
    resp = _complete(alice)
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/plan/goals")
    assert _profile(app) == {
        "goal": "muscle", "experience": "beginner", "days": 4, "minutes": 60,
        "equipment_choice": "dumbbells-only", "equipment": ["dumbbells"],
        "limitations": ["knees", "lower-back"],
    }
    body = _body(alice.get("/plan/goals"))
    assert "Saved your answers." in body


def test_nothing_is_saved_before_the_last_step(app, alice):
    alice.get("/plan/setup")
    for step, data in ANSWERS[:-1]:
        _answer(alice, step, data)
    assert _profile_count(app) == 0
    assert "Question 6 of 6" in _body(alice.get("/plan/setup/limitations"))


def test_each_step_moves_to_the_next(alice):
    alice.get("/plan/setup")
    for (step, data), (nxt, _) in zip(ANSWERS, ANSWERS[1:]):
        resp = _answer(alice, step, data)
        assert resp.headers["Location"].endswith(f"/plan/setup/{nxt}")


def test_cannot_skip_ahead(alice):
    alice.get("/plan/setup")
    resp = alice.get("/plan/setup/minutes")
    assert resp.headers["Location"].endswith("/plan/setup/goal")
    _answer(alice, "goal", {"goal": "strength"})
    resp = alice.post("/plan/setup/limitations", data={"limitations": ["none"]})
    assert resp.headers["Location"].endswith("/plan/setup/experience")


def test_back_keeps_earlier_answers(alice):
    alice.get("/plan/setup")
    _answer(alice, "goal", {"goal": "endurance"})
    body = _body(alice.get("/plan/setup/experience"))
    assert 'id="setup-back" href="/plan/setup/goal"' in body
    assert "Question 2 of 6" in body
    assert _checked(_body(alice.get("/plan/setup/goal")), "endurance")


@pytest.mark.parametrize("step,data,message", [
    ("goal", {}, "Pick a goal."),
    ("goal", {"goal": "bulk"}, "Pick a goal."),
])
def test_first_step_rejects_bad_answers(app, alice, step, data, message):
    alice.get("/plan/setup")
    resp = _answer(alice, step, data)
    assert resp.status_code == 200
    assert message in _body(resp)


def test_later_steps_reject_bad_answers(app, alice):
    alice.get("/plan/setup")
    for step, data in ANSWERS[:2]:
        _answer(alice, step, data)
    assert "Pick how many days a week." in _body(_answer(alice, "days", {"days_per_week": "7"}))
    assert "Pick how many days a week." in _body(_answer(alice, "days", {"days_per_week": "x"}))
    _answer(alice, "days", {"days_per_week": "3"})
    assert "Pick how long each session is." in _body(
        _answer(alice, "minutes", {"minutes_per_session": "20"}))
    _answer(alice, "minutes", {"minutes_per_session": "45"})
    assert "Pick what you have." in _body(_answer(alice, "equipment", {"equipment_choice": "garage"}))
    _answer(alice, "equipment", {"equipment_choice": "full-gym"})
    assert _profile_count(app) == 0


def test_limitations_need_none_or_areas_but_not_both(app, alice):
    alice.get("/plan/setup")
    for step, data in ANSWERS[:-1]:
        _answer(alice, step, data)
    assert "Pick None if nothing bothers you." in _body(_answer(alice, "limitations", {}))
    assert "not both" in _body(_answer(alice, "limitations", {"limitations": ["none", "knees"]}))
    assert "not a valid choice" in _body(_answer(alice, "limitations", {"limitations": ["neck"]}))
    assert _profile_count(app) == 0
    _answer(alice, "limitations", {"limitations": ["none"]})
    assert _profile(app)["limitations"] == []


def test_custom_equipment(app, alice):
    _complete(alice, {"equipment": {"equipment_choice": "custom",
                                    "custom_equipment": ["pull-up-bar", "kettlebell"]}})
    p = _profile(app)
    assert p["equipment_choice"] == "custom"
    assert p["equipment"] == ["kettlebell", "pull-up-bar"]
    assert "Kettlebell, Pull-up bar" in _body(alice.get("/plan/goals"))


def test_custom_with_nothing_ticked_is_bodyweight(app, alice):
    _complete(alice, {"equipment": {"equipment_choice": "custom"}})
    assert _profile(app)["equipment"] == []


def test_custom_chips_ignored_for_a_preset(app, alice):
    _complete(alice, {"equipment": {"equipment_choice": "bodyweight",
                                    "custom_equipment": ["barbell"]}})
    assert _profile(app)["equipment"] == []


def test_custom_equipment_rejects_unknown_tags(app, alice):
    alice.get("/plan/setup")
    for step, data in ANSWERS[:4]:
        _answer(alice, step, data)
    resp = _answer(alice, "equipment", {"equipment_choice": "custom", "custom_equipment": ["sled"]})
    assert resp.status_code == 200 and "not a valid choice" in _body(resp)


def test_unknown_step_is_404(alice):
    assert alice.get("/plan/setup/weight").status_code == 404


def test_setup_requires_login(client):
    for path in ("/plan/setup", "/plan/setup/goal", "/plan/goals"):
        resp = client.get(path)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]


# ---- the summary and editing -------------------------------------------------

def test_goals_page_shows_answers_edit_links_and_disclaimer(answered):
    body = _body(answered.get("/plan/goals"))
    for slug, text in [("goal", "Build muscle"), ("experience", "New to lifting"),
                       ("days", "4 days"), ("minutes", "60 minutes"),
                       ("equipment", "Dumbbells only"), ("limitations", "Knees, Lower back")]:
        assert f'id="answer-{slug}" class="mt-0.5 font-semibold">{text}<' in body, slug
        assert f'href="/plan/setup/{slug}?edit=1"' in body
    assert 'id="health-disclaimer"' in body
    assert "isn&#39;t medical advice" in body or "isn't medical advice" in body
    assert 'id="setup-again" href="/plan/setup"' in body


def test_goals_page_without_answers_starts_setup(alice):
    resp = alice.get("/plan/goals")
    assert resp.headers["Location"].endswith("/plan/setup")


def test_editing_one_answer_saves_it_straight_away(app, answered):
    body = _body(answered.get("/plan/setup/days?edit=1"))
    assert "Question" not in body, "no progress bar while editing"
    assert 'id="setup-back" href="/plan/goals"' in body and "Cancel" in body
    assert _checked(body, "4")
    resp = answered.post("/plan/setup/days?edit=1", data={"days_per_week": "6"})
    assert resp.headers["Location"].endswith("/plan/goals")
    p = _profile(app)
    assert p["days"] == 6
    assert p["goal"] == "muscle" and p["limitations"] == ["knees", "lower-back"]


def test_editing_equipment_updates_the_list(app, answered):
    answered.post("/plan/setup/equipment?edit=1", data={"equipment_choice": "home-gym"})
    p = _profile(app)
    assert p["equipment_choice"] == "home-gym"
    assert p["equipment"] == ["barbell", "rack", "bench", "dumbbells", "pull-up-bar"]


def test_rejected_edit_changes_nothing(app, answered):
    resp = answered.post("/plan/setup/minutes?edit=1", data={"minutes_per_session": "120"})
    assert resp.status_code == 200 and "Pick how long each session is." in _body(resp)
    assert _profile(app)["minutes"] == 60


def test_edit_flag_without_a_profile_is_the_normal_flow(app, alice):
    resp = alice.get("/plan/setup/days?edit=1")
    assert resp.headers["Location"].endswith("/plan/setup/goal")


def test_running_setup_again_prefills_and_updates_in_place(app, answered):
    body = _body(answered.get("/plan/setup/goal"))
    assert _checked(body, "muscle")
    assert 'id="setup-back" href="/plan/goals"' in body
    _complete(answered, {"goal": {"goal": "strength"}})
    assert _profile_count(app) == 1
    assert _profile(app)["goal"] == "strength"


def test_starting_over_forgets_an_unfinished_run(app, answered):
    answered.get("/plan/setup")
    _answer(answered, "goal", {"goal": "endurance"})
    answered.get("/plan/setup")
    assert _checked(_body(answered.get("/plan/setup/goal")), "muscle")


def test_profiles_are_per_user(app, two_clients):
    a, b = two_clients
    sign_up(a, "alice@example.com", "Alice")
    sign_up(b, "bob@example.com", "Bob")
    _complete(a)
    assert _profile(app, "bob@example.com") is None
    assert b.get("/plan/goals").headers["Location"].endswith("/plan/setup")
    assert 'id="plan-card"' in _body(b.get("/today"))


# ---- migration ---------------------------------------------------------------

def test_plan_card_column_is_added_to_existing_users(tmp_path, monkeypatch):
    """A pre-5A users table gains plan_card_hidden_at and keeps its rows.
    Rebuilt without the column rather than using DROP COLUMN, which older
    SQLite builds lack."""
    db_file = tmp_path / "old.sqlite3"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("FLASK_SECRET_KEY", "test")
    from app import create_app
    create_app()
    con = sqlite3.connect(db_file)
    con.execute("INSERT INTO users (email, name, password_hash, unit_pref, created_at) "
                "VALUES ('o@example.com', 'O', 'x', 'lb', '2026-01-01')")
    cols = ", ".join(row[1] for row in con.execute("PRAGMA table_info(users)")
                     if row[1] != "plan_card_hidden_at")
    con.executescript(f"""
        CREATE TABLE users_old AS SELECT {cols} FROM users;
        DROP TABLE users;
        ALTER TABLE users_old RENAME TO users;
    """)
    con.commit()
    con.close()

    create_app()
    create_app()  # idempotent
    con = sqlite3.connect(db_file)
    assert "plan_card_hidden_at" in {row[1] for row in con.execute("PRAGMA table_info(users)")}
    assert con.execute("SELECT email, plan_card_hidden_at FROM users").fetchall() == [
        ("o@example.com", None)]
    con.close()
