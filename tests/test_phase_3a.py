"""
Phase 3A regression: "Last time" on exercise cards and recent sessions on
the exercise page.

An open workout's card shows the sets from your most recent *finished*
workout with that exercise ("Last time, Tue, Dec 1: 175 lb × 8, 8, 7"),
linking to it in History. The exercise page lists your last few sessions.
Only your own finished workouts count, in History's order (started_at).
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from conftest import sign_up


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _exercise_id(app, slug) -> int:
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(slug=slug).one().id


def _set_ids_for(app, we_id):
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [s.id for s in db.session.get(WorkoutExercise, we_id).sets]


def _start(c) -> int:
    resp = c.post("/workouts/start")
    return int(re.search(r"/workouts/(\d+)$", resp.headers["Location"]).group(1))


def _add(app, c, workout_id, slug) -> int:
    resp = c.post(f"/workouts/{workout_id}/exercises",
                  data={"exercise_id": _exercise_id(app, slug)})
    return int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))


def _log_sets(app, c, workout_id, we_id, sets):
    for _ in sets[1:]:
        c.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    for set_id, (weight, reps) in zip(_set_ids_for(app, we_id), sets):
        resp = c.post(f"/workouts/{workout_id}/sets/{set_id}", htmx=True,
                      data={"weight": "" if weight is None else str(weight), "reps": str(reps)})
        assert resp.status_code == 204


def _log_workout(app, c, entries, started_at=None) -> int:
    """Log and finish a workout through the real routes. `entries` is
    [(slug, [(weight, reps), ...])]; a slug may repeat (two cards)."""
    workout_id = _start(c)
    for slug, sets in entries:
        _log_sets(app, c, workout_id, _add(app, c, workout_id, slug), sets)
    c.post(f"/workouts/{workout_id}/finish")
    if started_at is not None:
        _set_started_at(app, workout_id, started_at)
    return workout_id


def _set_started_at(app, workout_id, started_at):
    from extensions import db
    from models import Workout
    with app.app_context():
        w = db.session.get(Workout, workout_id)
        w.started_at = started_at
        w.finished_at = started_at + timedelta(minutes=45)
        db.session.commit()


def _set_unit_pref(app, email, unit):
    from extensions import db
    from models import User
    with app.app_context():
        User.query.filter_by(email=email).one().unit_pref = unit
        db.session.commit()


def _open_card(app, c, slug):
    """Start a workout, add `slug`, return (workout_id, we_id, page body)."""
    workout_id = _start(c)
    we_id = _add(app, c, workout_id, slug)
    return workout_id, we_id, _body(c.get(f"/workouts/{workout_id}"))


def _last_time_line(body: str, we_id: int) -> str:
    m = re.search(rf'<p id="last-time-{we_id}"[^>]*>(.*?)</p>', body)
    assert m, f"no last-time line for card {we_id}"
    return re.sub(r"<[^>]+>", "", m.group(1)).strip()


# ---- formatting -------------------------------------------------------------

def _sets(*rows):
    return [SimpleNamespace(weight=w, unit=u, reps=r) for w, u, r in rows]


@pytest.mark.parametrize("rows,optional,expected", [
    ([(175, "lb", 8), (175, "lb", 8), (175, "lb", 7)], False, "175 lb × 8, 8, 7"),
    ([(135, "lb", 10), (155, "lb", 8), (155, "lb", 8)], False, "135 lb × 10 · 155 lb × 8, 8"),
    ([(135, "lb", 5), (155, "lb", 5), (135, "lb", 5)], False,
     "135 lb × 5 · 155 lb × 5 · 135 lb × 5"),
    ([(62.5, "kg", 5)], False, "62.5 kg × 5"),
    ([(0, "lb", 10)], False, "0 lb × 10"),
    ([(100, "lb", 5), (45, "kg", 5)], False, "100 lb × 5 · 45 kg × 5"),
    ([(None, "lb", 12), (None, "lb", 10)], True, "BW × 12, 10"),
    ([(25, "lb", 8)], True, "+25 lb × 8"),
    ([(None, "lb", 12), (10, "lb", 8)], True, "BW × 12 · +10 lb × 8"),
])
def test_format_sets(rows, optional, expected):
    """Consecutive sets at one weight share it; any change (weight or unit)
    starts a new group, even back to an earlier weight. Rep-progressed moves
    read BW, or +load for added weight."""
    from app import _format_sets
    assert _format_sets(_sets(*rows), optional) == expected


# ---- the card in an open workout --------------------------------------------

def test_first_time_says_so(app, client):
    sign_up(client, "a@example.com", "A")
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert _last_time_line(body, we_id) == "First time logging this."


def test_shows_last_finished_session(app, client):
    sign_up(client, "a@example.com", "A")
    last_id = _log_workout(app, client, [("goblet-squat", [(45, 10), (45, 10), (50, 8)])])
    _, we_id, body = _open_card(app, client, "goblet-squat")
    line = _last_time_line(body, we_id)
    assert line.startswith("Last time, ")
    assert line.endswith(": 45 lb × 10, 10 · 50 lb × 8")
    assert f'href="/history/{last_id}"' in body


def test_most_recent_means_started_at_not_id(app, client):
    """History orders by started_at; a backdated workout logged later
    mustn't count as "last time"."""
    sign_up(client, "a@example.com", "A")
    now = datetime.utcnow()
    _log_workout(app, client, [("goblet-squat", [(55, 8)])], started_at=now - timedelta(days=1))
    _log_workout(app, client, [("goblet-squat", [(35, 12)])], started_at=now - timedelta(days=9))
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert _last_time_line(body, we_id).endswith(": 55 lb × 8")


def test_date_renders_as_local_time(app, client):
    """Same <time data-local> convention as History, so base.html rewrites
    the UTC fallback into the device's timezone."""
    sign_up(client, "a@example.com", "A")
    when = datetime(2026, 3, 3, 18, 30)
    _log_workout(app, client, [("goblet-squat", [(45, 10)])], started_at=when)
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert re.search(rf'<p id="last-time-{we_id}".*?<time datetime="2026-03-03T18:30:00Z" '
                     r'data-local="date">Tue, Mar 3', body)


def test_current_workout_doesnt_count_as_last_time(app, client):
    """Sets logged in the open workout aren't "last time"; only finished
    workouts are."""
    sign_up(client, "a@example.com", "A")
    workout_id, we_id, _ = _open_card(app, client, "goblet-squat")
    _log_sets(app, client, workout_id, we_id, [(45, 10)])
    body = _body(client.get(f"/workouts/{workout_id}"))
    assert _last_time_line(body, we_id) == "First time logging this."


def test_other_users_history_is_private(app, two_clients):
    a, b = two_clients
    sign_up(a, "a@example.com", "A")
    sign_up(b, "b@example.com", "B")
    _log_workout(app, a, [("goblet-squat", [(45, 10)])])
    _, we_id, body = _open_card(app, b, "goblet-squat")
    assert _last_time_line(body, we_id) == "First time logging this."


def test_deleted_workout_stops_counting(app, client):
    sign_up(client, "a@example.com", "A")
    now = datetime.utcnow()
    _log_workout(app, client, [("goblet-squat", [(40, 10)])], started_at=now - timedelta(days=5))
    newest = _log_workout(app, client, [("goblet-squat", [(50, 10)])],
                          started_at=now - timedelta(days=1))
    client.post(f"/history/{newest}/delete")
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert _last_time_line(body, we_id).endswith(": 40 lb × 10")


def test_other_exercises_in_that_workout_are_ignored(app, client):
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(45, 10)]), ("push-up", [(None, 15)])])
    _, we_id, body = _open_card(app, client, "goblet-squat")
    line = _last_time_line(body, we_id)
    assert line.endswith(": 45 lb × 10") and "BW" not in line


def test_two_cards_last_time_are_combined(app, client):
    """If the exercise was on two cards last time, all of its sets count."""
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(45, 10)]), ("push-up", [(None, 15)]),
                               ("goblet-squat", [(55, 6)])])
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert _last_time_line(body, we_id).endswith(": 45 lb × 10 · 55 lb × 6")


def test_unit_is_shown_as_logged(app, client):
    """Weights keep their unit; switching preference doesn't relabel history."""
    sign_up(client, "a@example.com", "A", unit_pref="kg")
    _log_workout(app, client, [("goblet-squat", [(20, 10)])])
    _set_unit_pref(app, "a@example.com", "lb")
    _, we_id, body = _open_card(app, client, "goblet-squat")
    assert _last_time_line(body, we_id).endswith(": 20 kg × 10")


def test_bodyweight_exercise(app, client):
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("push-up", [(None, 15), (None, 12), (10, 8)])])
    _, we_id, body = _open_card(app, client, "push-up")
    assert _last_time_line(body, we_id).endswith(": BW × 15, 12 · +10 lb × 8")


def test_every_card_gets_its_own_line(app, client):
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(45, 10)])])
    workout_id = _start(client)
    squat = _add(app, client, workout_id, "goblet-squat")
    push = _add(app, client, workout_id, "push-up")
    squat_again = _add(app, client, workout_id, "goblet-squat")
    body = _body(client.get(f"/workouts/{workout_id}"))
    assert _last_time_line(body, squat).endswith(": 45 lb × 10")
    assert _last_time_line(body, squat_again).endswith(": 45 lb × 10")
    assert _last_time_line(body, push) == "First time logging this."


def test_line_survives_htmx_card_swaps(app, client):
    """Adding or deleting a set re-renders the whole card over htmx; the
    line has to come back with it."""
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(45, 10)])])
    workout_id, we_id, _ = _open_card(app, client, "goblet-squat")
    resp = client.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
    assert _last_time_line(_body(resp), we_id).endswith(": 45 lb × 10")
    set_id = _set_ids_for(app, we_id)[-1]
    resp = client.post(f"/workouts/{workout_id}/sets/{set_id}/delete", htmx=True)
    assert _last_time_line(_body(resp), we_id).endswith(": 45 lb × 10")


def test_line_survives_removing_another_exercise(app, client):
    """Removing an exercise swaps the whole list; the others keep their line."""
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(45, 10)])])
    workout_id = _start(client)
    squat = _add(app, client, workout_id, "goblet-squat")
    push = _add(app, client, workout_id, "push-up")
    resp = client.post(f"/workouts/{workout_id}/exercises/{push}/delete", htmx=True)
    assert _last_time_line(_body(resp), squat).endswith(": 45 lb × 10")


def test_not_shown_in_history(app, client):
    """A finished workout's cards are the history; "last time" would just
    point at an older entry."""
    sign_up(client, "a@example.com", "A")
    _log_workout(app, client, [("goblet-squat", [(40, 10)])])
    second = _log_workout(app, client, [("goblet-squat", [(45, 10)])])
    assert 'id="last-time-' not in _body(client.get(f"/history/{second}"))


# ---- the exercise page --------------------------------------------------------

def _sessions_section(body: str) -> str:
    m = re.search(r'<section id="recent-sessions".*?</section>', body)
    assert m, "no recent-sessions section"
    return m.group(0)


def test_exercise_page_empty_state(app, client):
    sign_up(client, "a@example.com", "A")
    section = _sessions_section(_body(client.get("/exercises/goblet-squat")))
    assert "You haven't logged this yet." in section


def test_exercise_page_lists_newest_five(app, client):
    sign_up(client, "a@example.com", "A")
    now = datetime.utcnow()
    ids = [_log_workout(app, client, [("goblet-squat", [(30 + 5 * i, 10)])],
                        started_at=now - timedelta(days=10 - i)) for i in range(6)]
    section = _sessions_section(_body(client.get("/exercises/goblet-squat")))
    shown = [int(i) for i in re.findall(r'href="/history/(\d+)"', section)]
    assert shown == list(reversed(ids[1:]))
    assert "55 lb × 10" in section and "30 lb × 10" not in section
    assert "You haven't logged this yet." not in section


def test_exercise_page_is_private(app, two_clients):
    a, b = two_clients
    sign_up(a, "a@example.com", "A")
    sign_up(b, "b@example.com", "B")
    _log_workout(app, a, [("goblet-squat", [(45, 10)])])
    section = _sessions_section(_body(b.get("/exercises/goblet-squat")))
    assert "You haven't logged this yet." in section and "/history/" not in section


def test_archived_exercise_page_keeps_its_sessions(app, client):
    """Archiving keeps history (1E3), so the page still shows it."""
    sign_up(client, "a@example.com", "A")
    client.post("/exercises/new", data={
        "name": "Landmine Press", "movement_pattern": "vertical-push",
        "primary_muscles": ["chest"], "is_compound": "yes",
        "difficulty": "2", "progression": "small",
    })
    from models import Exercise
    with app.app_context():
        slug = Exercise.query.filter_by(name="Landmine Press").one().slug
    _log_workout(app, client, [(slug, [(45, 10)])])
    client.post(f"/exercises/{slug}/delete")
    body = _body(client.get(f"/exercises/{slug}"))
    assert 'id="archived-notice"' in body
    assert "45 lb × 10" in _sessions_section(body)
