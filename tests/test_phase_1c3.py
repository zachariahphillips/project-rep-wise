"""
Phase 1C3 regression: workout history.

`/history` lists finished workouts newest first; `/history/<id>` shows one
and allows editing or deleting its sets after the fact; a whole workout can
be deleted. A finished set must stay logged (reps, and a weight unless the
exercise is rep-progressed), so history never holds rows that finishing
would have dropped, and deleting the last set deletes the workout.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta

import pytest

from conftest import sign_up


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _exercise_id(app, slug) -> int:
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(slug=slug).one().id


def _log_workout(app, c, entries):
    """Log and finish a workout through the real routes. `entries` is
    [(slug, [(weight, reps), ...])]. Returns (workout_id, {slug: [set_ids]})."""
    resp = c.post("/workouts/start")
    workout_id = int(re.search(r"/workouts/(\d+)$", resp.headers["Location"]).group(1))
    set_ids = {}
    for slug, sets in entries:
        resp = c.post(f"/workouts/{workout_id}/exercises",
                      data={"exercise_id": _exercise_id(app, slug)})
        we_id = int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))
        for _ in sets[1:]:
            c.post(f"/workouts/{workout_id}/exercises/{we_id}/sets", htmx=True)
        ids = _set_ids_for(app, we_id)
        for set_id, (weight, reps) in zip(ids, sets):
            c.post(f"/workouts/{workout_id}/sets/{set_id}", htmx=True,
                   data={"weight": "" if weight is None else str(weight), "reps": str(reps)})
        set_ids[slug] = ids
    c.post(f"/workouts/{workout_id}/finish")
    return workout_id, set_ids


def _set_ids_for(app, we_id):
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [s.id for s in db.session.get(WorkoutExercise, we_id).sets]


def _set(app, set_id):
    from extensions import db
    from models import WorkoutSet
    with app.app_context():
        s = db.session.get(WorkoutSet, set_id)
        return None if s is None else (s.weight, s.reps)


def _workout_exists(app, workout_id) -> bool:
    from extensions import db
    from models import Workout
    with app.app_context():
        return db.session.get(Workout, workout_id) is not None


def _make_finished(app, email, started_at, minutes=45):
    """Insert a finished one-set workout directly (fast, for list tests)."""
    from extensions import db
    from models import Exercise, User, Workout, WorkoutExercise, WorkoutSet
    with app.app_context():
        user = User.query.filter_by(email=email).one()
        w = Workout(user_id=user.id, started_at=started_at,
                    finished_at=started_at + timedelta(minutes=minutes))
        we = WorkoutExercise(exercise=Exercise.query.filter_by(slug="push-up").one(), position=0)
        we.sets.append(WorkoutSet(position=0, reps=10))
        w.exercises.append(we)
        db.session.add(w)
        db.session.commit()
        return w.id


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def squat_day(app, alice):
    """A finished workout: squat 185x5, 185x5 and pull-ups (bodyweight) x8."""
    return _log_workout(app, alice, [
        ("barbell-back-squat", [(185, 5), (185, 5)]),
        ("pull-up", [(None, 8)]),
    ])


class TestList:
    def test_empty_state(self, alice):
        body = _body(alice.get("/history"))
        assert "No finished workouts yet" in body
        assert 'href="/today"' in body

    def test_shows_counts_duration_and_exercise_names(self, alice, squat_day):
        workout_id, _ = squat_day
        body = _body(alice.get("/history"))
        assert f'href="/history/{workout_id}"' in body
        assert "2 exercises · 3 sets" in body
        assert "Barbell Back Squat, Pull-Up" in body
        assert "under 1 min" in body

    def test_newest_first(self, app, alice):
        now = datetime.utcnow()
        old = _make_finished(app, "alice@example.com", now - timedelta(days=7))
        new = _make_finished(app, "alice@example.com", now - timedelta(days=1))
        mid = _make_finished(app, "alice@example.com", now - timedelta(days=3))
        ids = [int(i) for i in re.findall(r'id="history-workout-(\d+)"',
                                          alice.get("/history").get_data(as_text=True))]
        assert ids == [new, mid, old]

    def test_open_workout_is_not_listed(self, app, alice, squat_day):
        alice.post("/workouts/start")
        ids = re.findall(r'id="history-workout-(\d+)"', alice.get("/history").get_data(as_text=True))
        assert ids == [str(squat_day[0])]

    def test_dates_render_for_local_time_rewrite(self, app, alice):
        started = datetime(2026, 11, 30, 16, 45)
        _make_finished(app, "alice@example.com", started)
        body = _body(alice.get("/history"))
        assert '<time datetime="2026-11-30T16:45:00Z" data-local="date"' in body
        assert "localizeTimes" in body

    def test_pagination(self, app, alice):
        now = datetime.utcnow()
        ids = [_make_finished(app, "alice@example.com", now - timedelta(days=d)) for d in range(21)]
        first = alice.get("/history").get_data(as_text=True)
        assert len(re.findall(r'id="history-workout-', first)) == 20
        assert 'href="/history?page=2"' in first and "Newer" not in first
        second = alice.get("/history?page=2").get_data(as_text=True)
        assert re.findall(r'id="history-workout-(\d+)"', second) == [str(ids[-1])]
        assert 'href="/history?page=1"' in second and "Older workouts" not in second

    @pytest.mark.parametrize("page", ["0", "-3", "abc"])
    def test_bad_page_falls_back_to_first(self, app, alice, page):
        _make_finished(app, "alice@example.com", datetime.utcnow())
        assert 'id="history-workout-' in alice.get(f"/history?page={page}").get_data(as_text=True)

    def test_past_the_end_says_so(self, alice):
        assert "There are no older workouts." in _body(alice.get("/history?page=5"))

    def test_only_your_workouts(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "alice@example.com", "Alice")
        sign_up(b, "bob@example.com", "Bob")
        _log_workout(app, a, [("push-up", [(None, 10)])])
        assert "No finished workouts yet" in _body(b.get("/history"))


class TestDetail:
    def test_shows_every_exercise_and_set(self, alice, squat_day):
        workout_id, ids = squat_day
        body = _body(alice.get(f"/history/{workout_id}"))
        assert "Barbell Back Squat" in body and "Pull-Up" in body
        for set_id in ids["barbell-back-squat"]:
            assert f'id="set-{set_id}"' in body
        assert body.count('value="185"') == 2
        assert "2 exercises · 3 sets" in body

    def test_rows_post_to_history_routes(self, alice, squat_day):
        workout_id, ids = squat_day
        body = alice.get(f"/history/{workout_id}").get_data(as_text=True)
        set_id = ids["barbell-back-squat"][0]
        assert f'hx-post="/history/{workout_id}/sets/{set_id}"' in body
        assert f'hx-post="/history/{workout_id}/sets/{set_id}/delete"' in body
        assert f"/workouts/{workout_id}/" not in body

    def test_no_adding_or_removing_exercises(self, alice, squat_day):
        body = _body(alice.get(f"/history/{squat_day[0]}"))
        assert "+ Add set" not in body
        assert "+ Add exercise" not in body
        assert "Remove Barbell Back Squat" not in body

    def test_deleting_a_past_set_asks_first(self, alice, squat_day):
        body = _body(alice.get(f"/history/{squat_day[0]}"))
        assert 'hx-confirm="Delete set 1 of Barbell Back Squat?"' in body

    def test_open_workout_is_not_in_history(self, alice):
        resp = alice.post("/workouts/start")
        workout_id = resp.headers["Location"].rsplit("/", 1)[1]
        assert alice.get(f"/history/{workout_id}").status_code == 404

    def test_unknown_is_404(self, alice):
        assert alice.get("/history/9999").status_code == 404


class TestEditSet:
    def test_edit_is_204_and_persists(self, app, alice, squat_day):
        workout_id, ids = squat_day
        set_id = ids["barbell-back-squat"][1]
        resp = alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                          data={"weight": "190", "reps": "4"})
        assert resp.status_code == 204
        assert _set(app, set_id) == (190, 4)

    def test_edit_keeps_the_original_logged_time(self, app, alice, squat_day):
        from extensions import db
        from models import WorkoutSet
        workout_id, ids = squat_day
        set_id = ids["barbell-back-squat"][0]
        with app.app_context():
            before = db.session.get(WorkoutSet, set_id).logged_at
        alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                   data={"weight": "190", "reps": "5"})
        with app.app_context():
            assert db.session.get(WorkoutSet, set_id).logged_at == before

    @pytest.mark.parametrize("slug, weight, reps, message", [
        ("barbell-back-squat", "185", "", "Enter reps, or delete the set."),
        ("barbell-back-squat", "185", "0", "Enter reps, or delete the set."),
        ("barbell-back-squat", "", "5", "Enter a weight, or delete the set."),
        ("barbell-back-squat", "abc", "5", "Weight must be a number."),
        ("pull-up", "", "", "Enter reps, or delete the set."),
    ])
    def test_a_past_set_must_stay_logged(self, app, alice, squat_day, slug, weight, reps, message):
        workout_id, ids = squat_day
        set_id = ids[slug][0]
        before = _set(app, set_id)
        resp = alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                          data={"weight": weight, "reps": reps})
        assert resp.status_code == 200
        assert message in _body(resp)
        assert _set(app, set_id) == before

    def test_bodyweight_set_can_drop_its_weight(self, app, alice, squat_day):
        workout_id, ids = squat_day
        set_id = ids["pull-up"][0]
        alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                   data={"weight": "25", "reps": "6"})
        assert alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                          data={"weight": "", "reps": "9"}).status_code == 204
        assert _set(app, set_id) == (None, 9)

    def test_edit_without_htmx_redirects_back_to_history(self, alice, squat_day):
        workout_id, ids = squat_day
        resp = alice.post(f"/history/{workout_id}/sets/{ids['barbell-back-squat'][0]}",
                          data={"weight": "190", "reps": "5"})
        assert resp.status_code == 302
        assert re.search(rf"/history/{workout_id}#workout-exercise-\d+$", resp.headers["Location"])

    def test_error_row_still_posts_to_history(self, alice, squat_day):
        workout_id, ids = squat_day
        set_id = ids["barbell-back-squat"][0]
        body = _body(alice.post(f"/history/{workout_id}/sets/{set_id}", htmx=True,
                                data={"weight": "185", "reps": ""}))
        assert f'hx-post="/history/{workout_id}/sets/{set_id}"' in body


class TestDeleteSet:
    def test_delete_returns_card_without_the_set(self, app, alice, squat_day):
        workout_id, ids = squat_day
        first, second = ids["barbell-back-squat"]
        resp = alice.post(f"/history/{workout_id}/sets/{first}/delete", htmx=True)
        assert resp.status_code == 200
        body = _body(resp)
        assert f'id="set-{first}"' not in body and f'id="set-{second}"' in body
        assert _set(app, first) is None

    def test_deleting_an_exercises_last_set_removes_the_exercise(self, app, alice, squat_day):
        workout_id, ids = squat_day
        resp = alice.post(f"/history/{workout_id}/sets/{ids['pull-up'][0]}/delete", htmx=True)
        assert resp.status_code == 200
        assert resp.get_data() == b""
        body = _body(alice.get(f"/history/{workout_id}"))
        assert "Pull-Up" not in body
        assert "1 exercise · 2 sets" in body

    def test_deleting_the_last_set_deletes_the_workout(self, app, alice):
        workout_id, ids = _log_workout(app, alice, [("push-up", [(None, 10)])])
        resp = alice.post(f"/history/{workout_id}/sets/{ids['push-up'][0]}/delete", htmx=True)
        assert resp.headers["HX-Redirect"] == "/history"
        assert not _workout_exists(app, workout_id)
        assert "That was the last set, so the workout was deleted." in _body(alice.get("/history"))

    def test_last_set_without_htmx_redirects(self, app, alice):
        workout_id, ids = _log_workout(app, alice, [("push-up", [(None, 10)])])
        resp = alice.post(f"/history/{workout_id}/sets/{ids['push-up'][0]}/delete")
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/history")
        assert not _workout_exists(app, workout_id)

    def test_delete_without_htmx_redirects(self, app, alice, squat_day):
        workout_id, ids = squat_day
        resp = alice.post(f"/history/{workout_id}/sets/{ids['barbell-back-squat'][0]}/delete")
        assert resp.status_code == 302
        assert re.search(rf"/history/{workout_id}#workout-exercise-\d+$", resp.headers["Location"])


class TestDeleteWorkout:
    def test_delete_removes_workout_and_sets(self, app, alice, squat_day):
        from models import WorkoutExercise, WorkoutSet
        workout_id, _ = squat_day
        resp = alice.post(f"/history/{workout_id}/delete", follow_redirects=True)
        assert resp.request.path == "/history"
        body = _body(resp)
        assert "Workout deleted." in body and "No finished workouts yet" in body
        with app.app_context():
            assert WorkoutExercise.query.count() == 0
            assert WorkoutSet.query.count() == 0

    def test_delete_asks_first(self, alice, squat_day):
        body = alice.get(f"/history/{squat_day[0]}").get_data(as_text=True)
        assert "return confirm('Delete this workout" in body

    def test_open_workout_cant_be_deleted_from_history(self, app, alice):
        resp = alice.post("/workouts/start")
        workout_id = int(resp.headers["Location"].rsplit("/", 1)[1])
        assert alice.post(f"/history/{workout_id}/delete").status_code == 404
        assert _workout_exists(app, workout_id)

    def test_delete_requires_post(self, alice, squat_day):
        assert alice.get(f"/history/{squat_day[0]}/delete").status_code == 405


class TestOwnership:
    @pytest.fixture
    def setup(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "alice@example.com", "Alice")
        sign_up(b, "bob@example.com", "Bob")
        alice_workout, alice_sets = _log_workout(app, a, [("push-up", [(None, 10)])])
        bob_workout, _ = _log_workout(app, b, [("push-up", [(None, 12)])])
        return b, alice_workout, alice_sets["push-up"][0], bob_workout

    @pytest.mark.parametrize("method, path", [
        ("get", "/history/{aw}"),
        ("post", "/history/{aw}/delete"),
        ("post", "/history/{aw}/sets/{s}"),
        ("post", "/history/{aw}/sets/{s}/delete"),
    ])
    def test_someone_elses_workout_is_404(self, app, setup, method, path):
        b, aw, s, _ = setup
        resp = getattr(b, method)(path.format(aw=aw, s=s))
        assert resp.status_code == 404
        assert _workout_exists(app, aw) and _set(app, s) == (None, 10)

    @pytest.mark.parametrize("path", ["/history/{bw}/sets/{s}", "/history/{bw}/sets/{s}/delete"])
    def test_own_workout_with_someone_elses_set_is_404(self, app, setup, path):
        b, _, s, bw = setup
        resp = b.post(path.format(bw=bw, s=s), data={"weight": "", "reps": "99"})
        assert resp.status_code == 404
        assert _set(app, s) == (None, 10)

    def test_open_workout_sets_cant_be_edited_through_history(self, app, alice):
        resp = alice.post("/workouts/start")
        workout_id = int(resp.headers["Location"].rsplit("/", 1)[1])
        resp = alice.post(f"/workouts/{workout_id}/exercises",
                          data={"exercise_id": _exercise_id(app, "push-up")})
        we_id = int(resp.headers["Location"].rsplit("-", 1)[1])
        set_id = _set_ids_for(app, we_id)[0]
        assert alice.post(f"/history/{workout_id}/sets/{set_id}",
                          data={"weight": "", "reps": "5"}).status_code == 404


class TestFormatting:
    @pytest.mark.parametrize("minutes, expected", [
        (0, "under 1 min"), (1, "1 min"), (45, "45 min"),
        (60, "1 hr"), (65, "1 hr 5 min"), (150, "2 hr 30 min"),
    ])
    def test_duration(self, minutes, expected):
        from app import _format_duration
        assert _format_duration(timedelta(minutes=minutes, seconds=30)) == expected

    def test_day_label(self):
        from app import _day_label
        now = datetime(2026, 11, 30, 12, 0)
        assert _day_label(datetime(2026, 11, 3, 9, 0), now) == "Tue, Nov 3"
        assert _day_label(datetime(2025, 12, 31, 9, 0), now) == "Wed, Dec 31, 2025"


class TestTabBar:
    def _active(self, c, path):
        body = c.get(path).get_data(as_text=True)
        return re.search(r'aria-current="page"[^>]*>.*?</svg>\s*(\w+)', body, re.DOTALL).group(1)

    def test_history_tab_is_active_on_list_and_detail(self, alice, squat_day):
        assert self._active(alice, "/history") == "History"
        assert self._active(alice, f"/history/{squat_day[0]}") == "History"

    def test_three_tabs_in_order(self, alice):
        body = alice.get("/today").get_data(as_text=True)
        nav = re.search(r'<nav aria-label="Main".*?</nav>', body, re.DOTALL).group(0)
        assert re.findall(r'href="(/[a-z]+)"', nav) == ["/today", "/history", "/exercises"]
