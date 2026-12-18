"""
Phase 3C regression: personal records.

`records.find_prs()` replays finished sessions oldest first and reports
heaviest-weight, estimated-1RM (Epley, ≤12 reps), and rep PRs (more reps
than ever at that weight or heavier). The app derives them on every request
from History's order: "New PR!" on the finish screen (a flash before R4), a badge in the History
list, a PR line on History's exercise cards, and a pill on the exercise
page's recent sessions.
"""
from __future__ import annotations

import ast
import html
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import records
from conftest import sign_up
from records import E1RM, REPS, WEIGHT, LoggedSet, Session

ROOT = Path(__file__).resolve().parent.parent


# ---- records.find_prs -------------------------------------------------------

def _sessions(*workouts, rep_progressed=False, exercise="squat"):
    """Each workout is a list of (weight, reps) or (weight, reps, unit)."""
    out = []
    for i, sets in enumerate(workouts):
        out.append(Session(i, exercise, rep_progressed,
                           [LoggedSet(s[0], s[2] if len(s) > 2 else "lb", s[1]) for s in sets]))
    return out


def _labels(found, workout, exercise="squat"):
    return [pr.label for pr in found.get(workout, {}).get(exercise, [])]


def _kinds(found, workout, exercise="squat"):
    return [pr.kind for pr in found.get(workout, {}).get(exercise, [])]


def test_first_session_sets_no_prs():
    """Nothing to beat yet, or every first workout would be all PRs."""
    assert records.find_prs(_sessions([(100, 5), (120, 3)])) == {}


def test_heavier_weight_is_a_pr():
    found = records.find_prs(_sessions([(100, 5)], [(110, 1)]))
    assert "Heaviest 110 lb" in _labels(found, 1)


def test_ties_are_not_prs():
    assert records.find_prs(_sessions([(100, 5)], [(100, 5)])) == {}


def test_e1rm_pr_without_a_weight_pr():
    """95 × 8 estimates 120 lb against 100 × 5's 117 lb; 8 reps also beats
    the 5 done at 100, which is heavier."""
    found = records.find_prs(_sessions([(100, 5)], [(95, 8)]))
    assert _labels(found, 1) == ["Est. 1RM 120 lb", "8 reps at 95 lb"]


def test_e1rm_ignores_high_rep_sets():
    """80 × 20 would estimate 133 lb; Epley isn't trusted past 12 reps."""
    found = records.find_prs(_sessions([(100, 5)], [(80, 20)]))
    assert _kinds(found, 1) == [REPS]


def test_rep_pr_needs_more_reps_than_at_any_heavier_weight():
    assert records.find_prs(_sessions([(55, 10)], [(50, 9)])) == {}
    assert _labels(records.find_prs(_sessions([(55, 10)], [(50, 11)])), 1) == ["11 reps at 50 lb"]


def test_rep_pr_reports_the_heaviest_qualifying_set():
    found = records.find_prs(_sessions([(60, 5)], [(50, 12), (55, 8)]))
    assert _labels(found, 1) == ["8 reps at 55 lb"]


def test_new_heaviest_set_is_not_also_a_rep_pr():
    found = records.find_prs(_sessions([(50, 10)], [(60, 12)]))
    assert _kinds(found, 1) == [WEIGHT, E1RM]


def test_units_are_compared_in_pounds():
    """100 kg is 220.5 lb: 220 lb isn't a PR, 225 lb is, shown in lb."""
    assert records.find_prs(_sessions([(100, 1, "kg")], [(220, 1)])) == {}
    found = records.find_prs(_sessions([(100, 1, "kg")], [(225, 1)]))
    assert _labels(found, 1) == ["Heaviest 225 lb", "Est. 1RM 225 lb"]


def test_kg_estimates_round_to_half_kilos_upward():
    """37.5 × 3 estimates exactly 41.25 kg; halves round up, not to even."""
    found = records.find_prs(_sessions([(35, 3, "kg")], [(37.5, 3, "kg")]))
    assert _labels(found, 1) == ["Heaviest 37.5 kg", "Est. 1RM 41.5 kg"]


def test_bodyweight_moves_only_get_rep_prs():
    found = records.find_prs(_sessions([(None, 15)], [(None, 16)], [(10, 8)], [(10, 9)],
                                       rep_progressed=True))
    assert _labels(found, 1) == ["16 reps at BW"]
    assert 2 not in found, "first time with added load isn't a PR"
    assert _labels(found, 3) == ["9 reps at +10 lb"]


def test_exercises_are_tracked_separately():
    sessions = (_sessions([(100, 5)], [(110, 5)], exercise="squat")
                + [Session(1, "bench", False, [LoggedSet(80, "lb", 5)])])
    found = records.find_prs(sessions)
    assert "bench" not in found[1] and "squat" in found[1]


def test_each_session_only_competes_with_earlier_ones():
    found = records.find_prs(_sessions([(100, 5)], [(110, 5)], [(105, 5)]))
    assert 1 in found and 2 not in found


def test_records_module_is_pure_python():
    """Planner-style rule code stays testable without Flask or a database."""
    tree = ast.parse((ROOT / "records.py").read_text())
    imported = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"flask", "flask_sqlalchemy", "sqlalchemy", "models", "extensions", "app"}


# ---- in the app -------------------------------------------------------------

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


def _log_workout(app, c, entries, days_ago=None, finish=True):
    """Log a workout through the real routes; `entries` is [(slug, [(weight, reps)])].
    Returns (workout_id, finish response)."""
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
    resp = c.post(f"/workouts/{workout_id}/finish", follow_redirects=True)
    return workout_id, resp


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


# R4: the finish screen announces PRs; it used to be a "New PR!" flash.

def test_finish_screen_lists_new_prs(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    _, resp = _log_workout(app, alice, [("goblet-squat", [(55, 8)]), ("push-up", [(None, 15)])])
    body = _body(resp)
    assert "Saved to History: 2 exercises, 2 sets." in body
    prs = re.search(r'<section id="complete-prs".*?</section>', body).group(0)
    assert "New PR!" in prs
    assert "Goblet Squat</p> <p class=\"text-sm font-semibold\">Heaviest 55 lb · Est. 1RM 70 lb" in prs
    assert "Push-Up" not in prs, "first push-up session has nothing to beat"


def test_first_workout_has_no_pr(app, alice):
    _, resp = _log_workout(app, alice, [("goblet-squat", [(50, 10)])])
    assert "New PR!" not in _body(resp)


def test_pr_card_is_lime(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    _, resp = _log_workout(app, alice, [("goblet-squat", [(55, 10)])])
    assert re.search(r'<section id="complete-prs" class="[^"]*bg-pr[^"]*"', _body(resp))


def test_history_list_counts_prs(app, alice):
    first, _ = _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    second, _ = _log_workout(app, alice, [("goblet-squat", [(55, 10)])])
    body = _body(alice.get("/history"))
    row = lambda wid: re.search(rf'<li id="history-workout-{wid}">.*?</li>', body).group(0)  # noqa: E731
    assert "2 PRs" in row(second)
    assert " PR" not in row(first)


def test_history_card_shows_prs_once_per_exercise(app, alice):
    """Two cards of the same exercise share one PR line, on the first card."""
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    second, _ = _log_workout(app, alice, [("goblet-squat", [(55, 10)]),
                                          ("push-up", [(None, 10)]),
                                          ("goblet-squat", [(45, 12)])])
    body = _body(alice.get(f"/history/{second}"))
    lines = re.findall(r'<p id="prs-(\d+)".*?</p>', body)
    assert len(lines) == 1
    line = re.search(r'<p id="prs-\d+".*?</p>', body).group(0)
    assert "Heaviest 55 lb · Est. 1RM 73 lb" in line


def test_history_card_pr_line_survives_an_htmx_swap(app, alice):
    from extensions import db
    from models import Workout
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    second, _ = _log_workout(app, alice, [("goblet-squat", [(55, 10), (40, 10)])])
    with app.app_context():
        we = db.session.get(Workout, second).exercises[0]
        we_id, light = we.id, we.sets[1].id
    resp = alice.post(f"/history/{second}/sets/{light}/delete", htmx=True)
    assert f'<p id="prs-{we_id}"' in _body(resp)


def test_prs_are_derived_so_deleting_history_updates_them(app, alice):
    """No stored PR flags: delete the workout a PR beat, and it's no longer one."""
    first, _ = _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    second, _ = _log_workout(app, alice, [("goblet-squat", [(55, 10)])])
    alice.post(f"/history/{first}/delete")
    assert "PR" not in re.search(rf'<li id="history-workout-{second}">.*?</li>',
                                 _body(alice.get("/history"))).group(0)


def test_backdated_workout_competes_with_earlier_ones_only(app, alice):
    """History's order (started_at) decides, not the order things were logged."""
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=5)
    newest, _ = _log_workout(app, alice, [("goblet-squat", [(55, 10)])], days_ago=1)
    middle, _ = _log_workout(app, alice, [("goblet-squat", [(52, 10)])], days_ago=3)
    body = _body(alice.get("/history"))
    for wid in (newest, middle):
        assert "PR" in re.search(rf'<li id="history-workout-{wid}">.*?</li>', body).group(0)


def test_other_users_lifts_dont_count(app, two_clients):
    a, b = two_clients
    sign_up(a, "a@example.com", "A")
    sign_up(b, "b@example.com", "B")
    _log_workout(app, b, [("goblet-squat", [(20, 10)])], days_ago=3)
    _, resp = _log_workout(app, a, [("goblet-squat", [(50, 10)])])
    assert "New PR!" not in _body(resp)


def test_exercise_page_marks_pr_sessions(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    _log_workout(app, alice, [("goblet-squat", [(50, 12)])])
    section = re.search(r'<section id="recent-sessions".*?</section>',
                        _body(alice.get("/exercises/goblet-squat"))).group(0)
    assert section.count('data-badge="pr"') == 1
    assert "Est. 1RM 70 lb · 12 reps at 50 lb" in section


def test_open_workout_cards_show_no_pr_line(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    resp = alice.post("/workouts/start")
    assert 'id="prs-' not in _body(alice.get(resp.headers["Location"]))
