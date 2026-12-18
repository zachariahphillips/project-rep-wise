"""
Phase R4 regression: energy moments.

Finishing a workout lands on a "Session complete" screen (volume, sets,
exercises, minutes, and any PRs under a lime "New PR!" burst) instead of a
one-line flash. Today rotates a fixed greeting line by date and shows this
week's sessions as plates. Copy is in the RepWise voice: no exclamation
marks except on PRs, no guilt. Every animation stops under
prefers-reduced-motion.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pytest
from flask import render_template_string

import records
from conftest import ROOT, sign_up
from records import LoggedSet
from test_phase_3c import _body, _exercise_id, _ids, _log_workout
from test_phase_r1 import DARK, LIGHT, _contrast

CSS_SOURCE = (ROOT / "assets" / "css" / "app.css").read_text()
CSS_BUILT = (ROOT / "static" / "css" / "app.css").read_text()
TEMPLATES = ROOT / "templates"


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


def _workout(app, workout_id):
    from extensions import db
    from models import Workout
    return db.session.get(Workout, workout_id)


# ---- records.volume ---------------------------------------------------------

def test_volume_sums_weight_times_reps():
    assert records.volume([LoggedSet(100, "lb", 5), LoggedSet(105, "lb", 3)], "lb") == 815


def test_volume_converts_to_the_requested_unit():
    assert records.volume([LoggedSet(100, "kg", 1)], "lb") == 220
    assert records.volume([LoggedSet(220, "lb", 1)], "kg") == 100


def test_volume_skips_bodyweight_and_empty_sets():
    sets = [LoggedSet(None, "lb", 15), LoggedSet(50, "lb", None), LoggedSet(0, "lb", 10)]
    assert records.volume(sets, "lb") == 0


def test_volume_rounds_to_a_whole_number():
    assert records.volume([LoggedSet(22.5, "kg", 3)], "lb") == 149  # 148.8


# ---- finish lands on the complete screen -----------------------------------

def _open_workout(app, c) -> int:
    """An unfinished workout with one done set of goblet squats."""
    resp = c.post("/workouts/start")
    workout_id = int(resp.headers["Location"].rsplit("/", 1)[1])
    resp = c.post(f"/workouts/{workout_id}/exercises",
                  data={"exercise_id": _exercise_id(app, "goblet-squat")})
    we_id = int(resp.headers["Location"].rsplit("-", 1)[1])
    c.post(f"/workouts/{workout_id}/sets/{_ids(app, we_id)[0]}", htmx=True,
           data={"weight": "50", "reps": "10", "completed": "y"})
    return workout_id


HEADLINE = re.compile(r'<div id="complete-headline".*?</div> <dl')


def test_finish_redirects_to_the_complete_screen(app, alice):
    workout_id = _open_workout(app, alice)
    resp = alice.post(f"/workouts/{workout_id}/finish")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith(f"/workouts/{workout_id}/complete")


def test_finish_no_longer_flashes(app, alice):
    _, resp = _log_workout(app, alice, [("goblet-squat", [(50, 10)])])
    assert "data-flash" not in _body(resp)


def test_empty_finish_still_discards_to_today(app, alice):
    _, resp = _log_workout(app, alice, [])
    body = _body(resp)
    assert "Nothing was logged, so the workout was discarded." in body
    assert "Session complete" not in body


def test_complete_screen_404s_while_open_or_for_someone_else(app, two_clients):
    a, b = two_clients
    sign_up(a, "alice@example.com", "Alice")
    sign_up(b, "bob@example.com", "Bob")
    open_id = _open_workout(app, a)
    assert a.get(f"/workouts/{open_id}/complete").status_code == 404
    a.post(f"/workouts/{open_id}/finish")
    assert a.get(f"/workouts/{open_id}/complete").status_code == 200
    assert b.get(f"/workouts/{open_id}/complete").status_code == 404


def test_complete_screen_needs_login(app, client):
    assert client.get("/workouts/1/complete").status_code == 302


def test_complete_screen_stats(app, alice):
    from extensions import db
    workout_id, _ = _log_workout(app, alice, [("goblet-squat", [(50, 10), (55, 8)]),
                                              ("push-up", [(None, 15)])])
    with app.app_context():
        w = _workout(app, workout_id)
        w.started_at = w.finished_at - timedelta(minutes=42, seconds=30)
        db.session.commit()
    body = _body(alice.get(f"/workouts/{workout_id}/complete"))
    assert re.search(r'<h1 class="font-display text-display-sm font-black uppercase">Session complete</h1>', body)
    headline = HEADLINE.search(body).group(0)
    assert "Total volume" in headline and '<span class="sr-only">940</span>' in headline
    assert ">lb</span>" in headline
    stats = re.search(r'<dl id="complete-stats".*?</dl>', body).group(0)
    for value, label in [(3, "sets"), (2, "exercises"), (42, "minutes")]:
        assert re.search(rf'<dt[^>]*>{label}</dt> <dd[^>]*><span class="sr-only">{value}</span>', stats), label
    assert "Saved to History: 2 exercises, 3 sets." in body
    assert f'href="/history/{workout_id}"' in body
    assert re.search(r'<a id="complete-done" href="/today" class="btn btn-primary btn-lg w-full">Done</a>', body)


def test_volume_is_in_the_users_unit(app, client):
    sign_up(client, "kim@example.com", "Kim", unit_pref="kg")
    workout_id, _ = _log_workout(app, client, [("goblet-squat", [(20, 10)])])
    headline = HEADLINE.search(_body(client.get(f"/workouts/{workout_id}/complete"))).group(0)
    assert '<span class="sr-only">200</span>' in headline and ">kg</span>" in headline


def test_bodyweight_session_shows_total_reps(app, alice):
    workout_id, resp = _log_workout(app, alice, [("push-up", [(None, 15), (None, 12)])])
    headline = HEADLINE.search(_body(resp)).group(0)
    assert "Total reps" in headline and '<span class="sr-only">27</span>' in headline
    assert "Total volume" not in headline


def test_singular_labels(app, alice):
    body = _body(_log_workout(app, alice, [("goblet-squat", [(50, 10)])])[1])
    assert "Saved to History: 1 exercise, 1 set." in body
    stats = re.search(r'<dl id="complete-stats".*?</dl>', body).group(0)
    assert ">set</dt>" in stats and ">exercise</dt>" in stats


def test_no_pr_session_has_no_burst_and_no_exclamation(app, alice):
    body = _body(_log_workout(app, alice, [("goblet-squat", [(50, 10)])])[1])
    assert "complete-prs" not in body and "pr-burst" not in body
    main = re.search(r"<main.*?</main>", body).group(0)
    assert "!" not in re.sub(r"<[^>]+>", "", main)


def test_pr_session_cheers_and_counts(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    body = _body(_log_workout(app, alice, [("goblet-squat", [(55, 10)])])[1])
    assert "Nice work, that's 2 PRs!" in body
    prs = re.search(r'<section id="complete-prs".*?</section>', body).group(0)
    assert 'class="pr-burst"' in prs
    assert "Heaviest 55 lb · Est. 1RM 73 lb</p>" in prs
    assert re.search(r'class="[^"]*bg-volt-ink[^"]*text-pr[^"]*">New PR!</span>', prs)


def test_one_pr_is_singular(app, alice):
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])], days_ago=3)
    body = _body(_log_workout(app, alice, [("goblet-squat", [(55, 3)])])[1])
    assert "Nice work, that's a PR!" in body  # heaviest only: 55 × 3 estimates less


@pytest.mark.parametrize("mode, tokens", [("light", LIGHT), ("dark", {**LIGHT, **DARK})],
                         ids=["light", "dark"])
@pytest.mark.parametrize("fg, bg", [("pr", "volt-ink"), ("pr-ink", "pr")])
def test_pr_card_text_contrast(mode, tokens, fg, bg):
    assert _contrast(tokens[fg], tokens[bg]) >= 4.5


# ---- count_up ---------------------------------------------------------------

def _count_up(app, value):
    with app.test_request_context():
        return " ".join(render_template_string(
            '{% from "_macros.html" import count_up %}{{ count_up(v) }}', v=value).split())


def test_count_up_splits_comma_groups(app):
    out = _count_up(app, 12450)
    assert '<span class="sr-only">12,450</span>' in out
    assert re.findall(r'class="([^"]+)" style="--to: (\d+)"', out) == [
        ("count-up-group", "12"), ("count-up-group count-up-pad", "450")]
    assert '<span aria-hidden="true" data-count-up="12,450">' in out


def test_count_up_pads_inner_groups(app):
    """1,005 draws 1 and 005: the second group's --to is 5, pad3 adds zeros."""
    assert re.findall(r'style="--to: (\d+)"', _count_up(app, 1005)) == ["1", "5"]


def test_count_up_small_and_zero(app):
    for value in (0, 7, 999):
        out = _count_up(app, value)
        assert re.findall(r'class="([^"]+)" style="--to: (\d+)"', out) == [("count-up-group", str(value))]


# ---- CSS: motion -------------------------------------------------------------

def test_count_up_is_css_only():
    assert re.search(r'@property --n\s*\{\s*syntax: "<integer>";', CSS_SOURCE)
    assert re.search(r"@counter-style pad3\s*\{\s*system: extends decimal;\s*pad: 3 \"0\";", CSS_SOURCE)
    for needle in ("@property --n{", "@counter-style pad3{", "@keyframes count-up{", "@keyframes pr-burst{",
                   ".count-up-group{", ".count-up-pad:after{", ".pr-burst:before{", ".week-plate{"):
        assert needle in CSS_BUILT, needle


def test_animations_are_short():
    """300 ms is the design-system ceiling; the count-up is the one 600 ms exception."""
    durations = {sel.strip(): int(ms) for sel, ms in
                 re.findall(r"([.\w:-]+)\s*\{[^}]*?animation: [\w-]+ (\d+)ms", CSS_SOURCE)}
    assert durations == {".count-up-group": 600, ".pr-burst::before": 300}


def test_every_animation_stops_under_reduced_motion():
    block = re.search(r"prefers-reduced-motion: reduce\)\s*\{(.*?)\n  \}", CSS_SOURCE, re.S).group(1)
    stopped = re.search(r"([^{}]+)\{\s*animation: none;", block).group(1)
    animated = set(re.findall(r"([.\w:-]+)\s*\{[^}]*?animation: [\w-]+ \d+ms", CSS_SOURCE))
    assert animated and animated == {s.strip() for s in stopped.split(",")}


def test_no_javascript_animation():
    base = (TEMPLATES / "base.html").read_text()
    for needle in ("requestAnimationFrame", "setInterval", ".animate("):
        assert needle not in base


# ---- Today ------------------------------------------------------------------

def test_today_lines_rotate_by_date():
    from app import TODAY_LINES, _today_line
    start = date(2026, 12, 18)
    lines = [_today_line(start + timedelta(days=i)) for i in range(len(TODAY_LINES))]
    assert sorted(lines) == sorted(TODAY_LINES)
    assert _today_line(start) == _today_line(date(2026, 12, 18))


def test_today_lines_are_in_voice():
    from app import TODAY_LINES
    assert len(set(TODAY_LINES)) == len(TODAY_LINES) >= 7
    for line in TODAY_LINES:
        assert "!" not in line and len(line) <= 40
        assert not re.search(r"\b(miss|missed|skip|lazy|again)\b", line, re.I)


def test_today_shows_the_line(app, alice):
    from app import _today_line
    body = _body(alice.get("/today"))
    assert f'<p id="today-line" class="mt-1 text-ink-muted"> {_today_line(datetime.utcnow().date())} </p>' in body


def test_open_workout_replaces_the_line(app, alice):
    alice.post("/workouts/start")
    assert "You have a workout in progress." in _body(alice.get("/today"))


def _week(app, user_email, now):
    from app import _this_week
    from models import User
    with app.app_context():
        return _this_week(User.query.filter_by(email=user_email).one().id, now)


def _set_started(app, workout_id, when):
    from extensions import db
    with app.app_context():
        w = _workout(app, workout_id)
        w.started_at, w.finished_at = when, when + timedelta(minutes=40)
        db.session.commit()


def test_this_week_counts_monday_first(app, alice):
    now = datetime.utcnow()
    monday = datetime.combine(now.date() - timedelta(days=now.weekday()), datetime.min.time())
    for when in (monday + timedelta(hours=9), monday + timedelta(hours=18),
                 monday - timedelta(hours=1)):  # last Sunday: not this week
        workout_id, _ = _log_workout(app, alice, [("goblet-squat", [(50, 10)])])
        _set_started(app, workout_id, when)
    week = _week(app, "alice@example.com", now)
    assert [d["letter"] for d in week["days"]] == list("MTWTFSS")
    assert week["days"][0]["count"] == 2 and week["total"] == 2
    assert [d["today"] for d in week["days"]].index(True) == now.weekday()
    assert len(week["sessions"]) == 3, "the extra day lets the device's timezone decide"
    assert all(s.endswith("Z") for s in week["sessions"])


def test_this_week_skips_open_and_other_users(app, two_clients):
    a, b = two_clients
    sign_up(a, "alice@example.com", "Alice")
    sign_up(b, "bob@example.com", "Bob")
    _open_workout(app, a)
    _log_workout(app, b, [("goblet-squat", [(50, 10)])])
    assert _week(app, "alice@example.com", datetime.utcnow())["total"] == 0


def test_today_week_row(app, alice):
    body = _body(alice.get("/today"))
    week = re.search(r'<section id="this-week".*?</section>', body).group(0)
    assert '<p id="week-total" class="text-sm font-semibold text-ink-muted">Fresh week</p>' in week
    assert week.count('class="week-plate"') == 7
    assert week.count("data-today") == 1
    assert 'aria-hidden="true"' in week
    _log_workout(app, alice, [("goblet-squat", [(50, 10)])])
    week = re.search(r'<section id="this-week".*?</section>', _body(alice.get("/today"))).group(0)
    assert ">1 session</p>" in week
    assert 'data-count="1" data-today' in week
    assert re.search(r'data-sessions="\[&#34;\d{4}-\d\d-\d\dT[\d:.]+Z&#34;\]"',
                     alice.get("/today").get_data(as_text=True))


def test_week_script_mirrors_the_server():
    base = (TEMPLATES / "base.html").read_text()
    script = re.search(r"function lightWeek\(root\).*?\n    \}\n", base, re.S).group(0)
    for needle in ("(now.getDay() + 6) % 7", "Math.round(", "dataset.count", "'data-today'",
                   "'Fresh week'", "session${total === 1 ? '' : 's'}"):
        assert needle in script, needle
    assert "lightWeek(document)" in base


# ---- copy ------------------------------------------------------------------

def test_welcome_and_discard_copy(app, client):
    body = _body(sign_up(client, "alice@example.com", "Alice"))
    assert "Welcome to RepWise, Alice. Let's get to work." in body
    resp = client.post("/workouts/start")
    body = _body(client.post(resp.headers["Location"] + "/discard", follow_redirects=True))
    assert "Workout discarded. Nothing was saved." in body


def test_empty_states(app, alice):
    assert "No sessions yet" in _body(alice.get("/history"))
    assert "That's every session" in _body(alice.get("/history?page=3"))
    resp = alice.post("/workouts/start")
    assert "Nothing logged yet" in _body(alice.get(resp.headers["Location"]))
    assert "Nothing archived. Exercises you archive wait here." in _body(alice.get("/exercises/archived"))


EXCLAIM_OK = {"complete.html", "styleguide/index.html"}


@pytest.mark.parametrize("name", sorted(str(p.relative_to(TEMPLATES)) for p in TEMPLATES.rglob("*.html")))
def test_no_exclamation_marks_outside_prs(name):
    text = re.sub(r"<script.*?</script>|\{[%#{].*?[%#}]\}|<!doctype html>|<!--.*?-->|!=",
                  "", (TEMPLATES / name).read_text(), flags=re.S)
    if name in EXCLAIM_OK:
        text = text.replace("New PR!", "").replace("PR!", "").replace("PRs!", "")
    assert "!" not in text, name
