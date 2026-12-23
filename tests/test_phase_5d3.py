"""
Phase 5D3 regression: rebuilding a plan, and Today's plan card.

Once your answers differ from the ones your plan was built from, the goals
page offers "Rebuild my plan" behind a confirm. Rebuilding abandons the old
plan (its rows and workouts stay) and builds a new one. Unchanged answers
never rebuild. Today shows one of three plan states: the questionnaire card
(no answers), "Build my plan" (answers, no plan), or the next-up day of
your plan.
"""
from __future__ import annotations

import re
from datetime import datetime

import pytest

from conftest import log_out, sign_up
from test_phase_3c import _body
from test_phase_5d1 import _finish, _set_profile, _user


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def answered(app, alice):
    with app.app_context():
        _set_profile(_user())
    return alice


@pytest.fixture
def built(app, answered):
    answered.post("/plan/build")
    return answered


def _programs(app):
    """Every plan of alice's, oldest first, as (id, status, name, goal)."""
    from models import Program
    with app.app_context():
        return [(p.id, p.status, p.name, p.inputs_snapshot["goal"])
                for p in Program.query.filter_by(user_id=_user().id).order_by(Program.id)]


def _edit(client, step, data):
    return client.post(f"/plan/setup/{step}?edit=1", data=data)


# ---- answers_changed ---------------------------------------------------------------

def test_answers_changed_ignores_list_order(app, built):
    from extensions import db
    from programs import active_program, answers_changed
    with app.app_context():
        user = _user()
        program = active_program(user)
        assert not answers_changed(program, user.training_profile)
        program.inputs_snapshot = {**program.inputs_snapshot,
                                   "equipment": list(reversed(program.inputs_snapshot["equipment"]))}
        db.session.commit()
        assert not answers_changed(program, user.training_profile)
        _set_profile(user, minutes_per_session=45)
        assert answers_changed(program, user.training_profile)


def test_answers_changed_sees_limitations(app, built):
    from programs import active_program, answers_changed
    with app.app_context():
        user = _user()
        _set_profile(user, limitations=["knees"])
        assert answers_changed(active_program(user), user.training_profile)


# ---- the goals page ---------------------------------------------------------------

def test_unchanged_answers_offer_no_rebuild(built):
    body = _body(built.get("/plan/goals"))
    assert 'id="rebuild-plan"' not in body
    assert 'action="/plan/rebuild"' not in body
    assert 'id="view-plan" href="/plan"' in body
    assert "View your plan" in body


def test_editing_an_answer_offers_rebuild(built):
    resp = _edit(built, "goal", {"goal": "muscle"})
    assert resp.headers["Location"].endswith("/plan/goals")
    body = _body(built.get("/plan/goals"))
    assert "Saved. Your plan still uses your old answers until you rebuild it." in body
    assert 'id="rebuild-plan"' in body
    assert 'action="/plan/rebuild"' in body and "Rebuild my plan" in body
    assert "Keep my current plan" in body
    assert 'id="build-plan"' not in body


def test_rebuild_asks_to_confirm(built):
    _edit(built, "goal", {"goal": "muscle"})
    body = _body(built.get("/plan/goals"))
    form = re.search(r'<form action="/plan/rebuild"[^>]*>', body).group(0)
    assert "onsubmit=\"return confirm(" in form
    assert ("Rebuild your plan? Your current plan ends here. "
            "Its workouts stay in History.") in form.replace("&#34;", '"')


def test_editing_back_hides_rebuild(built):
    _edit(built, "goal", {"goal": "muscle"})
    assert 'id="rebuild-plan"' in _body(built.get("/plan/goals"))
    _edit(built, "goal", {"goal": "strength"})
    body = _body(built.get("/plan/goals"))
    assert 'id="rebuild-plan"' not in body
    assert "until you rebuild" not in body
    assert "Saved." in body


def test_saving_unchanged_answers_never_rebuilds(app, built):
    before = _programs(app)
    _edit(built, "goal", {"goal": "strength"})
    _edit(built, "days", {"days_per_week": "4"})
    assert _programs(app) == before
    assert "until you rebuild" not in _body(built.get("/plan/goals"))


def test_editing_without_a_plan_says_saved(answered):
    _edit(answered, "goal", {"goal": "muscle"})
    body = _body(answered.get("/plan/goals"))
    assert "Saved." in body and "until you rebuild" not in body
    assert 'id="build-plan"' in body


def test_editing_never_rebuilds_on_its_own(app, built):
    before = _programs(app)
    _edit(built, "goal", {"goal": "muscle"})
    assert _programs(app) == before


# ---- rebuilding -----------------------------------------------------------------------

def test_rebuild_abandons_the_old_plan_and_builds_a_new_one(app, built):
    _edit(built, "days", {"days_per_week": "3"})
    resp = built.post("/plan/rebuild", follow_redirects=True)
    assert resp.request.path == "/plan"
    plans = _programs(app)
    assert [status for _, status, _, _ in plans] == ["abandoned", "active"]
    assert plans[0][2] == "Upper/Lower × 2" and plans[1][2] != plans[0][2]
    body = _body(resp)
    assert "New plan ready. First up:" in body
    assert "Your old plan&#39;s workouts stay in History." in body or \
        "Your old plan's workouts stay in History." in body
    assert "3 days a week" in body


def test_rebuild_keeps_old_workouts_linked(app, built):
    from extensions import db
    from models import Workout
    from programs import active_program
    with app.app_context():
        workout_id = _finish(active_program(_user()), 0, datetime(2026, 12, 21, 7)).id
    _edit(built, "goal", {"goal": "muscle"})
    built.post("/plan/rebuild")
    with app.app_context():
        workout = db.session.get(Workout, workout_id)
        assert workout.program_day is not None
        assert workout.program_day.program.status == "abandoned"
        new = active_program(_user())
        assert new.next_day().position == new.days[0].position, "a new plan starts at day 1"


def test_rebuild_with_unchanged_answers_does_nothing(app, built):
    before = _programs(app)
    resp = built.post("/plan/rebuild")
    assert resp.headers["Location"].endswith("/plan")
    assert _programs(app) == before


def test_rebuild_without_a_plan_does_nothing(app, answered):
    resp = answered.post("/plan/rebuild")
    assert resp.headers["Location"].endswith("/plan")
    assert _programs(app) == []


def test_rebuild_without_answers_goes_to_setup(alice):
    assert alice.post("/plan/rebuild").headers["Location"].endswith("/plan/setup")


def test_rebuild_is_post_only_and_needs_csrf(app, built):
    assert built.get("/plan/rebuild").status_code == 405
    _edit(built, "goal", {"goal": "muscle"})
    assert built.post("/plan/rebuild", data={"csrf_token": "bogus"}).status_code == 400
    assert len(_programs(app)) == 1


def test_rebuild_requires_login(client):
    resp = client.post("/plan/rebuild")
    assert resp.status_code in (302, 400)
    if resp.status_code == 302:
        assert "/login" in resp.headers["Location"]


def test_rebuild_is_offered_once_then_gone(built):
    _edit(built, "goal", {"goal": "muscle"})
    built.post("/plan/rebuild")
    body = _body(built.get("/plan/goals"))
    assert 'id="rebuild-plan"' not in body
    assert 'id="view-plan" href="/plan"' in body


# ---- Today's three plan states -------------------------------------------------------

def test_today_without_answers_shows_the_questionnaire_card(alice):
    body = _body(alice.get("/today"))
    assert 'id="plan-card"' in body
    assert 'id="plan-build-card"' not in body and 'id="plan-next-card"' not in body


def test_today_with_answers_offers_build(answered):
    body = _body(answered.get("/today"))
    assert 'id="plan-build-card"' in body
    card = re.search(r'<section id="plan-build-card".*?</section>', body, re.S).group(0)
    assert 'action="/plan/build"' in card and 'name="csrf_token"' in card
    assert "Build my plan" in card
    assert 'id="plan-card"' not in body and 'id="plan-next-card"' not in body
    assert 'id="plan-link" href="/plan/goals"' in body, "the Your goals link stays"


def test_build_from_today_lands_on_the_plan(app, answered):
    resp = answered.post("/plan/build", follow_redirects=True)
    assert resp.request.path == "/plan"
    assert len(_programs(app)) == 1


def test_today_with_a_plan_shows_next_up(app, built):
    from programs import active_program
    with app.app_context():
        program = active_program(_user())
        first = program.days[0]
        name, count = first.name, len(first.slots)
    body = _body(built.get("/today"))
    card = re.search(r'<a id="plan-next-card".*?</a>', body, re.S).group(0)
    assert 'href="/plan"' in card
    assert f">{name}</h2>" in card
    assert f"{count} exercises" in card
    assert "Next up" in card and "Week 1 of 8" in card
    assert 'id="plan-card"' not in body and 'id="plan-build-card"' not in body
    assert 'id="plan-link" href="/plan/goals"' in body, "the Your goals link stays"


def test_today_next_up_follows_the_rotation(app, built):
    from programs import active_program
    with app.app_context():
        program = active_program(_user())
        _finish(program, 0, datetime(2026, 12, 21, 7))
        second = program.days[1].name
    card = re.search(r'<a id="plan-next-card".*?</a>', _body(built.get("/today")), re.S).group(0)
    assert f">{second}</h2>" in card


def test_plan_card_comes_before_start_empty_workout(built):
    body = _body(built.get("/today"))
    assert body.index('id="plan-next-card"') < body.index("Start empty workout")


def test_no_plan_card_while_a_workout_is_open(built, answered):
    built.post("/workouts/start")
    body = _body(built.get("/today"))
    assert 'id="plan-next-card"' not in body
    assert 'id="plan-link"' in body


def test_no_build_card_while_a_workout_is_open(answered):
    answered.post("/workouts/start")
    body = _body(answered.get("/today"))
    assert 'id="plan-build-card"' not in body


def test_abandoned_plan_falls_back_to_build(app, built):
    from extensions import db
    from models import Program
    with app.app_context():
        Program.query.update({"status": "abandoned"})
        db.session.commit()
    body = _body(built.get("/today"))
    assert 'id="plan-build-card"' in body and 'id="plan-next-card"' not in body


def test_other_users_plan_not_on_today(built):
    log_out(built)
    sign_up(built, "bob@example.com", "Bob")
    body = _body(built.get("/today"))
    assert 'id="plan-next-card"' not in body
    assert 'id="plan-card"' in body


def test_phase_marker():
    from app import APP_PHASE
    assert APP_PHASE == "5D3"
