"""
Phase 5D2 regression: the plan screen.

"Build my plan" (a POST from the goals page or the empty /plan) runs
programs.build_program and lands on /plan, which shows "Week N of 8" and
the plan's days in order, each with its exercises and targets. The next
day to train is highlighted, and a day that lost slots says so in one
line. Rebuilding an active plan is 5D3, so Build is a no-op while one is
active.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import log_out, sign_up
from test_phase_3c import _body
from test_phase_5a import _complete
from test_phase_5d1 import _finish, _set_profile, _user

TEMPLATE = Path(__file__).resolve().parent.parent / "templates" / "plan.html"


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


def _program(app, email="alice@example.com"):
    """The active plan as plain data, read inside an app context."""
    from programs import active_program
    with app.app_context():
        program = active_program(_user(email))
        if program is None:
            return None
        days = [{"position": d.position, "name": d.name,
                 "slots": [(s.exercise.name, s.target, s.rest_seconds) for s in d.slots]}
                for d in program.days]
        return {"id": program.id, "reasons": program.reasons,
                "inputs": program.inputs_snapshot, "days": days}


def _finish_days(app, indexes, start=datetime(2026, 12, 1, 7)):
    from programs import active_program
    with app.app_context():
        program = active_program(_user())
        for i, index in enumerate(indexes):
            _finish(program, index, start + timedelta(days=i))


def _day_cards(body):
    return re.findall(r'<li id="plan-day-(\d+)" class="([^"]+)"', body)


def _card(body, position):
    start = body.index(f'id="plan-day-{position}"')
    end = body.find('<li id="plan-day-', start + 1)
    return body[start:end if end != -1 else body.index('id="plan-goals-link"')]


# ---- empty states ----------------------------------------------------------

def test_plan_requires_login(client):
    resp = client.get("/plan")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    assert client.post("/plan/build").status_code in (302, 400)


def test_no_answers_points_to_the_questionnaire(alice):
    body = _body(alice.get("/plan"))
    assert 'id="plan-empty"' in body
    assert 'href="/plan/setup"' in body
    assert 'action="/plan/build"' not in body
    assert 'id="plan-days"' not in body


def test_answers_but_no_plan_offers_build(answered):
    body = _body(answered.get("/plan"))
    assert 'id="plan-empty"' in body
    assert 'action="/plan/build"' in body and "Build my plan" in body
    assert 'name="csrf_token"' in body


def test_build_without_answers_goes_to_setup(app, alice):
    resp = alice.post("/plan/build")
    assert resp.headers["Location"].endswith("/plan/setup")
    assert _program(app) is None


def test_build_is_post_only(answered):
    assert answered.get("/plan/build").status_code == 405


def test_build_needs_csrf(app, answered):
    resp = answered.post("/plan/build", data={"csrf_token": "bogus"})
    assert resp.status_code == 400
    assert _program(app) is None


# ---- building ---------------------------------------------------------------

def test_build_saves_a_plan_and_lands_on_it(app, answered):
    resp = answered.post("/plan/build", follow_redirects=True)
    body = _body(resp)
    assert resp.request.path == "/plan"
    program = _program(app)
    assert program is not None
    assert f"Your plan is ready. First up: {program['days'][0]['name']}." in body
    assert "Week 1 of 8" in body


def test_build_twice_keeps_the_one_plan(app, built):
    from models import Program
    first = _program(app)["id"]
    resp = built.post("/plan/build")
    assert resp.headers["Location"].endswith("/plan")
    with app.app_context():
        assert Program.query.count() == 1
    assert _program(app)["id"] == first


def test_full_questionnaire_then_build(app, alice):
    _complete(alice)
    assert 'action="/plan/build"' in _body(alice.get("/plan/goals"))
    alice.post("/plan/build")
    program = _program(app)
    assert program["inputs"]["goal"] == "muscle"
    assert program["inputs"]["equipment"] == ["dumbbells"]


# ---- goals page ---------------------------------------------------------------

def test_goals_offers_build_until_a_plan_exists(answered):
    body = _body(answered.get("/plan/goals"))
    assert 'id="build-plan"' in body and 'action="/plan/build"' in body
    assert 'id="view-plan"' not in body
    answered.post("/plan/build")
    body = _body(answered.get("/plan/goals"))
    assert 'id="build-plan"' not in body
    assert 'id="view-plan" href="/plan"' in body


# ---- the plan screen -------------------------------------------------------------

def test_days_in_order_with_every_exercise(app, built):
    days = _program(app)["days"]
    body = _body(built.get("/plan"))
    assert [int(p) for p, _ in _day_cards(body)] == [d["position"] for d in days]
    assert "4 days a week" in body
    assert "Your plan · Upper/Lower × 2" in body
    for day in days:
        card = _card(body, day["position"])
        assert f">{day['name']}</h2>" in card
        assert f"{len(day['slots'])} exercises" in card
        for ex_name, target, rest in day["slots"]:
            assert ex_name in card
            assert f"{target} · rest {_format(rest)}" in card
        assert card.count('class="pattern-dot ') >= len(day["slots"])


def _format(seconds):
    from app import _format_rest
    return _format_rest(seconds)


def test_target_and_rest_text(app, built):
    body = _body(built.get("/plan"))
    assert re.search(r"\d+ × \d+–\d+ · rest (\d+ s|\d+ min)", body)


@pytest.mark.parametrize("seconds, text", [
    (45, "45 s"), (60, "60 s"), (90, "90 s"), (119, "119 s"),
    (120, "2 min"), (150, "150 s"), (180, "3 min"), (300, "5 min"),
])
def test_rest_format(seconds, text):
    from app import _format_rest
    assert _format_rest(seconds) == text


def test_first_day_is_next_up_before_any_workout(app, built):
    cards = _day_cards(_body(built.get("/plan")))
    assert cards[0][1] == "card-volt"
    assert all(cls == "card overflow-hidden" for _, cls in cards[1:])
    body = _body(built.get("/plan"))
    assert body.count("Next up") == 1
    assert body.count('aria-current="step"') == 1
    assert "Next up" in _card(body, cards[0][0])


def test_next_up_follows_finished_workouts(app, built):
    _finish_days(app, [0, 1])
    third = _program(app)["days"][2]["position"]
    cards = _day_cards(_body(built.get("/plan")))
    assert [p for p, cls in cards if cls == "card-volt"] == [str(third)]


def test_next_up_wraps_after_the_last_day(app, built):
    _finish_days(app, [0, 1, 2, 3])
    cards = _day_cards(_body(built.get("/plan")))
    assert cards[0][1] == "card-volt"


def test_week_number_advances(app, built):
    _finish_days(app, [0, 1, 2, 3, 0])
    body = _body(built.get("/plan"))
    assert "Week 2 of 8" in body
    weeks = re.search(r'<ol id="plan-weeks".*?</ol>', body, re.S).group(0)
    assert weeks.count("<li") == 8
    assert weeks.count("bg-volt") == 1 and weeks.count("bg-charge") == 1


def test_full_plan_has_no_skipped_note(built):
    assert "data-skipped" not in _body(built.get("/plan"))


def test_dropped_slots_get_one_line(app, alice):
    with app.app_context():
        _set_profile(_user(), equipment_choice="bodyweight", limitations=["lower-back"],
                     goal="general", experience="beginner")
    alice.post("/plan/build")
    program = _program(app)
    dropped = {}
    for r in program["reasons"]:
        if r["code"] == "dropped":
            dropped.setdefault(r["facts"]["day"], []).append(r["facts"]["pattern"])
    body = _body(alice.get("/plan"))
    assert body.count("data-skipped") == len(dropped)
    days = {d["name"]: d["position"] for d in program["days"]}
    card = _card(body, days["Upper A"])
    note = re.search(r"<p data-skipped[^>]*>(.*?)</p>", card, re.S).group(1)
    n = len(dropped["Upper A"])
    assert " ".join(note.split()).startswith(f"Skipped {n} slot{'' if n == 1 else 's'}: nothing for")
    assert "vertical pull" in note and "fits your answers." in note


def test_skipped_by_day_groups_dropped_reasons():
    from types import SimpleNamespace

    from app import _skipped_by_day
    program = SimpleNamespace(reasons=[
        {"code": "split", "facts": {}},
        {"code": "dropped", "facts": {"day": "Upper A", "pattern": "vertical-pull"}},
        {"code": "fallback", "facts": {"day": "Upper A", "pattern": "squat"}},
        {"code": "dropped", "facts": {"day": "Lower B", "pattern": "calves"}},
        {"code": "dropped", "facts": {"day": "Upper A", "pattern": "arms"}},
    ])
    assert _skipped_by_day(program) == {"Upper A": ["vertical-pull", "arms"], "Lower B": ["calves"]}


def test_abandoned_plan_is_not_shown(app, built):
    from extensions import db
    from models import PROGRAM_ABANDONED, Program
    with app.app_context():
        Program.query.update({"status": PROGRAM_ABANDONED})
        db.session.commit()
    body = _body(built.get("/plan"))
    assert 'id="plan-empty"' in body and 'action="/plan/build"' in body


def test_other_users_plan_is_not_shown(app, built):
    log_out(built)
    sign_up(built, "bob@example.com", "Bob")
    body = _body(built.get("/plan"))
    assert 'id="plan-empty"' in body
    assert 'id="plan-days"' not in body
    assert _program(app, "bob@example.com") is None


def test_links_back_to_goals_and_today(built):
    body = _body(built.get("/plan"))
    assert 'id="plan-goals-link" href="/plan/goals"' in body
    assert 'href="/today"' in body


def test_today_tab_is_active_on_the_plan(built):
    body = _body(built.get("/plan"))
    nav = re.search(r'<nav aria-label="Main".*?</nav>', body, re.S).group(0)
    assert re.search(r'<a[^>]*href="/today"[^>]*aria-current="page"', nav)


# ---- house rules ------------------------------------------------------------------

def test_template_follows_house_rules():
    source = TEMPLATE.read_text()
    assert "!" not in re.sub(r"\{[{%#].*?[}%#]\}", "", source, flags=re.S).replace("<!--", "")
    assert "dark:" not in source
    assert 'class="font-display text-display-sm font-black uppercase"' in source


def test_phase_marker():
    from app import APP_PHASE
    assert APP_PHASE == "5D2"
