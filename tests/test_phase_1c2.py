"""
Phase 1C2 regression: logging sets on the active workout screen.

Covers the exercise picker (the 1B3 list in "add" mode), adding / editing /
deleting sets over htmx with a plain-form fallback, input parsing, removing
an exercise, and ownership of every nested id. Edits answer htmx with a 204
on success so a late reply can't overwrite what the user is typing; only a
rejected edit re-renders the row.
"""
from __future__ import annotations

import html
import re

import pytest

from conftest import sign_up


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _start(c) -> int:
    resp = c.post("/workouts/start")
    return int(re.search(r"/workouts/(\d+)$", resp.headers["Location"]).group(1))


def _exercise_id(app, slug) -> int:
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(slug=slug).one().id


def _add_exercise(app, c, workout_id, slug):
    """Pick an exercise; returns (workout_exercise_id, first_set_id)."""
    resp = c.post(f"/workouts/{workout_id}/exercises",
                  data={"exercise_id": _exercise_id(app, slug)})
    assert resp.status_code == 302
    we_id = int(re.search(r"#workout-exercise-(\d+)$", resp.headers["Location"]).group(1))
    return we_id, _set_ids(app, we_id)[0]


def _set_ids(app, we_id):
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [s.id for s in db.session.get(WorkoutExercise, we_id).sets]


def _sets(app, we_id):
    from extensions import db
    from models import WorkoutExercise
    with app.app_context():
        return [(s.weight, s.reps, s.completed, s.unit)
                for s in db.session.get(WorkoutExercise, we_id).sets]


def _update(c, workout_id, set_id, weight="", reps="", completed=False, htmx=True):
    data = {"weight": weight, "reps": reps}
    if completed:
        data["completed"] = "y"
    return c.post(f"/workouts/{workout_id}/sets/{set_id}", data=data, htmx=htmx)


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def workout(alice):
    return _start(alice)


class TestPicker:
    def test_picker_lists_exercises_as_add_buttons(self, alice, workout):
        body = _body(alice.get(f"/workouts/{workout}/add"))
        assert 'aria-label="Add Barbell Back Squat"' in body
        assert f'action="/workouts/{workout}/exercises"' in body
        assert 'href="/exercises/barbell-back-squat"' not in body

    def test_browse_screen_still_links_to_detail(self, alice):
        body = _body(alice.get("/exercises"))
        assert 'href="/exercises/barbell-back-squat"' in body
        assert "Add Barbell Back Squat" not in body

    def test_htmx_search_returns_picker_partial(self, alice, workout):
        resp = alice.get(f"/workouts/{workout}/add?q=goblet", htmx=True)
        body = _body(resp)
        assert body.startswith('<div id="exercise-list">')
        assert "<html" not in body
        assert 'aria-label="Add Goblet Squat"' in body
        assert "Barbell Back Squat" not in body

    def test_plain_get_search_works_without_htmx(self, alice, workout):
        body = _body(alice.get(f"/workouts/{workout}/add?q=goblet"))
        assert "<html" in body and "Add Goblet Squat" in body
        assert "Barbell Back Squat" not in body

    def test_picker_keeps_today_tab_active(self, alice, workout):
        body = alice.get(f"/workouts/{workout}/add").get_data(as_text=True)
        current = re.search(r'aria-current="page"[^>]*>.*?</svg>\s*(\w+)', body, re.DOTALL)
        assert current.group(1) == "Today"

    def test_workout_screen_links_to_picker(self, alice, workout):
        assert f'href="/workouts/{workout}/add"' in _body(alice.get(f"/workouts/{workout}"))


class TestAddExercise:
    def test_adds_exercise_with_one_blank_set(self, app, alice, workout):
        we_id, _ = _add_exercise(app, alice, workout, "barbell-back-squat")
        assert _sets(app, we_id) == [(None, None, False, "lb")]

    def test_blank_set_uses_the_users_unit(self, app, client):
        sign_up(client, "kim@example.com", "Kim", unit_pref="kg")
        we_id, _ = _add_exercise(app, client, _start(client), "barbell-back-squat")
        assert _sets(app, we_id)[0][3] == "kg"

    def test_redirect_scrolls_to_the_new_card(self, app, alice, workout):
        resp = alice.post(f"/workouts/{workout}/exercises",
                          data={"exercise_id": _exercise_id(app, "pull-up")})
        assert re.search(rf"/workouts/{workout}#workout-exercise-\d+$", resp.headers["Location"])

    def test_exercises_appear_in_the_order_added(self, app, alice, workout):
        for slug in ("overhead-press", "barbell-back-squat", "pull-up"):
            _add_exercise(app, alice, workout, slug)
        body = _body(alice.get(f"/workouts/{workout}"))
        positions = [body.index(n) for n in ("Overhead Press", "Barbell Back Squat", "Pull-Up")]
        assert positions == sorted(positions)

    def test_same_exercise_can_be_added_twice(self, app, alice, workout):
        a, _ = _add_exercise(app, alice, workout, "push-up")
        b, _ = _add_exercise(app, alice, workout, "push-up")
        assert a != b

    def test_missing_exercise_id_is_400(self, alice, workout):
        assert alice.post(f"/workouts/{workout}/exercises", data={}).status_code == 400

    def test_unknown_exercise_is_404(self, alice, workout):
        resp = alice.post(f"/workouts/{workout}/exercises", data={"exercise_id": 99999})
        assert resp.status_code == 404

    def test_someone_elses_custom_exercise_is_404(self, app, two_clients):
        from extensions import db
        from models import Exercise, User
        a, b = two_clients
        sign_up(a, "alice@example.com", "Alice")
        sign_up(b, "bob@example.com", "Bob")
        with app.app_context():
            bob = User.query.filter_by(email="bob@example.com").one()
            custom = Exercise(slug="bobs-curl", name="Bob's Curl", movement_pattern="arms",
                              primary_muscles=["biceps"], secondary_muscles=[], equipment=[],
                              stresses=[], difficulty=1, is_compound=False,
                              is_custom=True, owner_user_id=bob.id)
            db.session.add(custom)
            db.session.commit()
            custom_id = custom.id
        resp = a.post(f"/workouts/{_start(a)}/exercises", data={"exercise_id": custom_id})
        assert resp.status_code == 404
        assert b.post(f"/workouts/{_start(b)}/exercises",
                      data={"exercise_id": custom_id}).status_code == 302


class TestAddSet:
    def test_add_set_suggests_the_previous_set(self, app, alice, workout):
        """The next set is usually the same weight and reps, so they're
        suggested (Phase 3B: greyed out, not saved until the row is touched;
        it used to copy them as real values, so a skipped row was kept)."""
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "185", "5", completed=True)
        resp = alice.post(f"/workouts/{workout}/exercises/{we_id}/sets", htmx=True)
        assert resp.status_code == 200
        assert _sets(app, we_id) == [(185, 5, True, "lb"), (None, None, False, "lb")]
        assert 'placeholder="185"' in _body(resp) and 'placeholder="5"' in _body(resp)
        body = _body(resp)
        assert body.startswith(f'<article id="workout-exercise-{we_id}"')
        assert body.count('name="weight"') == 2

    def test_add_set_to_empty_exercise_is_blank(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        alice.post(f"/workouts/{workout}/sets/{set_id}/delete", htmx=True)
        alice.post(f"/workouts/{workout}/exercises/{we_id}/sets", htmx=True)
        assert _sets(app, we_id) == [(None, None, False, "lb")]

    def test_add_set_without_htmx_redirects(self, app, alice, workout):
        we_id, _ = _add_exercise(app, alice, workout, "barbell-back-squat")
        resp = alice.post(f"/workouts/{workout}/exercises/{we_id}/sets")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith(f"#workout-exercise-{we_id}")


class TestUpdateSet:
    def test_htmx_save_is_204_and_persists(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        resp = _update(alice, workout, set_id, "135", "8", completed=True)
        assert resp.status_code == 204
        assert resp.get_data() == b""
        assert _sets(app, we_id) == [(135, 8, True, "lb")]

    def test_unchecking_clears_completed(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "135", "8", completed=True)
        _update(alice, workout, set_id, "135", "8", completed=False)
        assert _sets(app, we_id)[0][2] is False

    @pytest.mark.parametrize("raw, stored", [
        ("135", 135), ("132.5", 132.5), ("62,5", 62.5), (" 100 ", 100), ("0", 0), ("", None),
    ])
    def test_weight_parsing(self, app, alice, workout, raw, stored):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        assert _update(alice, workout, set_id, raw, "5").status_code == 204
        assert _sets(app, we_id)[0][0] == stored

    def test_blank_reps_are_saved_as_none(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "135", "5")
        _update(alice, workout, set_id, "135", "")
        assert _sets(app, we_id)[0][1] is None

    @pytest.mark.parametrize("weight, reps, message", [
        ("abc", "5", "Weight must be a number."),
        ("-5", "5", "Weight must be between 0 and 2000."),
        ("2001", "5", "Weight must be between 0 and 2000."),
        ("nan", "5", "Weight must be between 0 and 2000."),
        ("inf", "5", "Weight must be between 0 and 2000."),
        ("135", "5.5", "Reps must be a whole number."),
        ("135", "-1", "Reps must be a whole number."),
        ("135", "1000", "Reps must be 999 or fewer."),
    ])
    def test_bad_input_rerenders_row_and_changes_nothing(self, app, alice, workout,
                                                         weight, reps, message):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "100", "3")
        resp = _update(alice, workout, set_id, weight, reps, completed=True)
        assert resp.status_code == 200
        body = _body(resp)
        assert body.startswith(f'<form id="set-{set_id}"')
        assert message in body
        assert f'value="{weight}"' in body, "what the user typed should stay to fix"
        assert _sets(app, we_id) == [(100, 3, False, "lb")]

    def test_fixing_an_error_clears_the_message(self, app, alice, workout):
        """A 204 wouldn't swap, so the errored row asks for a fresh render."""
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        errored = _body(_update(alice, workout, set_id, "135", "abc"))
        assert 'name="had_error"' in errored
        resp = alice.post(f"/workouts/{workout}/sets/{set_id}",
                          data={"weight": "135", "reps": "8", "had_error": "1"}, htmx=True)
        assert resp.status_code == 200
        body = _body(resp)
        assert "Reps must be" not in body and 'name="had_error"' not in body
        assert 'value="8"' in body
        assert _sets(app, we_id)[0][:2] == (135, 8)

    def test_bad_input_without_htmx_flashes(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        resp = alice.post(f"/workouts/{workout}/sets/{set_id}",
                          data={"weight": "abc", "reps": "5"}, follow_redirects=True)
        assert "Weight must be a number." in _body(resp)
        assert _sets(app, we_id)[0][0] is None

    def test_save_without_htmx_redirects(self, app, alice, workout):
        we_id, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        resp = _update(alice, workout, set_id, "135", "5", htmx=False)
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith(f"#workout-exercise-{we_id}")
        assert _sets(app, we_id)[0][:2] == (135, 5)

    def test_saved_values_render_back(self, app, alice, workout):
        _, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "135", "5", completed=True)
        body = _body(alice.get(f"/workouts/{workout}"))
        assert f'id="set-{set_id}-weight"' in body and 'value="135"' in body
        assert re.search(rf'id="set-{set_id}-done"[^>]*checked', body)


class TestDeleteSet:
    def test_delete_returns_card_without_the_set(self, app, alice, workout):
        we_id, first = _add_exercise(app, alice, workout, "barbell-back-squat")
        alice.post(f"/workouts/{workout}/exercises/{we_id}/sets", htmx=True)
        resp = alice.post(f"/workouts/{workout}/sets/{first}/delete", htmx=True)
        assert resp.status_code == 200
        assert f'id="set-{first}"' not in _body(resp)
        assert len(_set_ids(app, we_id)) == 1

    def test_set_numbers_close_up_after_delete(self, app, alice, workout):
        we_id, first = _add_exercise(app, alice, workout, "barbell-back-squat")
        alice.post(f"/workouts/{workout}/exercises/{we_id}/sets", htmx=True)
        body = _body(alice.post(f"/workouts/{workout}/sets/{first}/delete", htmx=True))
        assert "Delete set 1" in body and "Delete set 2" not in body

    def test_delete_without_htmx_redirects(self, app, alice, workout):
        we_id, first = _add_exercise(app, alice, workout, "barbell-back-squat")
        resp = alice.post(f"/workouts/{workout}/sets/{first}/delete")
        assert resp.status_code == 302
        assert _set_ids(app, we_id) == []


class TestRemoveExercise:
    def test_remove_drops_exercise_and_its_sets(self, app, alice, workout):
        from models import WorkoutExercise, WorkoutSet
        squat, _ = _add_exercise(app, alice, workout, "barbell-back-squat")
        _add_exercise(app, alice, workout, "pull-up")
        resp = alice.post(f"/workouts/{workout}/exercises/{squat}/delete", htmx=True)
        body = _body(resp)
        assert body.startswith('<div id="workout-exercises"')
        assert "Barbell Back Squat" not in body and "Pull-Up" in body
        with app.app_context():
            assert WorkoutExercise.query.count() == 1
            assert WorkoutSet.query.count() == 1

    def test_removing_the_last_exercise_shows_empty_state(self, app, alice, workout):
        we_id, _ = _add_exercise(app, alice, workout, "barbell-back-squat")
        body = _body(alice.post(f"/workouts/{workout}/exercises/{we_id}/delete", htmx=True))
        assert "Nothing logged yet" in body

    def test_remove_asks_for_confirmation(self, app, alice, workout):
        _add_exercise(app, alice, workout, "barbell-back-squat")
        body = _body(alice.get(f"/workouts/{workout}"))
        assert 'hx-confirm="Remove Barbell Back Squat and its sets?"' in body


class TestOwnership:
    @pytest.fixture
    def setup(self, app, two_clients):
        """Alice has a workout with a squat set; Bob has an empty one."""
        a, b = two_clients
        sign_up(a, "alice@example.com", "Alice")
        sign_up(b, "bob@example.com", "Bob")
        a_workout, b_workout = _start(a), _start(b)
        we_id, set_id = _add_exercise(app, a, a_workout, "barbell-back-squat")
        return b, a_workout, b_workout, we_id, set_id

    @pytest.mark.parametrize("path", [
        "/workouts/{aw}/add",
        "/workouts/{aw}/exercises",
        "/workouts/{aw}/exercises/{we}/sets",
        "/workouts/{aw}/exercises/{we}/delete",
        "/workouts/{aw}/sets/{s}",
        "/workouts/{aw}/sets/{s}/delete",
    ])
    def test_someone_elses_workout_is_404(self, app, setup, path):
        b, aw, _, we, s = setup
        url = path.format(aw=aw, we=we, s=s)
        resp = b.get(url) if url.endswith("/add") else b.post(
            url, data={"exercise_id": _exercise_id(app, "pull-up"), "weight": "1", "reps": "1"})
        assert resp.status_code == 404
        assert _sets(app, we) == [(None, None, False, "lb")]

    @pytest.mark.parametrize("path", [
        "/workouts/{bw}/exercises/{we}/sets",
        "/workouts/{bw}/exercises/{we}/delete",
        "/workouts/{bw}/sets/{s}",
        "/workouts/{bw}/sets/{s}/delete",
    ])
    def test_own_workout_with_someone_elses_ids_is_404(self, app, setup, path):
        """Nested ids are checked against the workout in the URL, not just
        the workout's owner."""
        b, _, bw, we, s = setup
        resp = b.post(path.format(bw=bw, we=we, s=s), data={"weight": "1", "reps": "1"})
        assert resp.status_code == 404
        assert _sets(app, we) == [(None, None, False, "lb")]

    def test_finished_workout_sets_are_read_only_here(self, app, alice, workout):
        """Editing after the fact belongs to history (1C3)."""
        _, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, set_id, "135", "5")
        alice.post(f"/workouts/{workout}/finish")
        assert _update(alice, workout, set_id, "200", "5").status_code == 404


class TestRendering:
    def test_inputs_bring_up_numeric_keypads(self, app, alice, workout):
        _add_exercise(app, alice, workout, "barbell-back-squat")
        body = _body(alice.get(f"/workouts/{workout}"))
        assert re.search(r'name="weight"[^>]*inputmode="decimal"', body)
        assert re.search(r'name="reps"[^>]*inputmode="numeric"', body)

    def test_browser_validation_cant_swallow_a_save(self, app, alice, workout):
        """htmx skips the request when a form fails browser validation, so a
        `pattern` on reps made "abc" vanish with no save and no message."""
        _, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        body = alice.get(f"/workouts/{workout}").get_data(as_text=True)
        row = re.search(rf'<form id="set-{set_id}"[^>]*>', body).group(0)
        assert "novalidate" in row
        assert "pattern=" not in body

    def test_rep_progressed_exercise_shows_bodyweight_hints(self, app, alice, workout):
        _add_exercise(app, alice, workout, "pull-up")
        body = _body(alice.get(f"/workouts/{workout}"))
        assert 'placeholder="BW"' in body
        assert "<span>+lb</span>" in body

    def test_weight_header_uses_the_sets_unit(self, app, client):
        sign_up(client, "kim@example.com", "Kim", unit_pref="kg")
        workout = _start(client)
        _add_exercise(app, client, workout, "barbell-back-squat")
        body = _body(client.get(f"/workouts/{workout}"))
        assert "<span>kg</span>" in body
        assert "weight in kg" in body

    def test_enter_saves_rather_than_deletes(self, app, alice, workout):
        """Implicit form submission uses the first submit button."""
        _, set_id = _add_exercise(app, alice, workout, "barbell-back-squat")
        body = alice.get(f"/workouts/{workout}").get_data(as_text=True)
        row = re.search(rf'<form id="set-{set_id}".*?</form>', body, re.DOTALL).group(0)
        buttons = re.findall(r'<button type="submit"([^>]*)>', row)
        assert "formaction" not in buttons[0]
        assert "formaction" in buttons[1]

    def test_all_workout_requests_are_serialized(self, app, alice, workout):
        """Queued through one element so an add-set can't race an unsaved edit."""
        _add_exercise(app, alice, workout, "barbell-back-squat")
        body = alice.get(f"/workouts/{workout}").get_data(as_text=True)
        hx_posts = len(re.findall(r"hx-post=", body))
        assert hx_posts == 4  # row save, set delete, add set, remove exercise
        assert body.count('hx-sync="#workout-exercises:queue all"') == hx_posts


class TestEndToEnd:
    def test_log_a_workout_from_start_to_finish(self, app, alice):
        workout = _start(alice)
        squat, s1 = _add_exercise(app, alice, workout, "barbell-back-squat")
        _update(alice, workout, s1, "185", "5", completed=True)
        alice.post(f"/workouts/{workout}/exercises/{squat}/sets", htmx=True)
        # 3B: the added set only suggests 185 × 5; ticking Done saves it.
        s2 = _set_ids(app, squat)[-1]
        _update(alice, workout, s2, "", "", completed=True)
        _, p1 = _add_exercise(app, alice, workout, "pull-up")
        _update(alice, workout, p1, "", "8")
        _add_exercise(app, alice, workout, "overhead-press")  # left blank
        resp = alice.post(f"/workouts/{workout}/finish", follow_redirects=True)
        assert "Saved to History: 2 exercises, 3 sets." in _body(resp)
