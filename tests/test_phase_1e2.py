"""
Phase 1E2 regression: editing custom exercises.

Only the owner can edit, and library exercises stay read-only. An edit
changes the exercise everywhere, past workouts included, and the slug never
changes, so links and history keep working after a rename. One switch is
blocked: "progress by reps" to "add weight" once sets were logged without a
weight, because those sets would then break the rule that a logged set on a
weighted exercise has a weight (History edits and Finish both enforce it).
"""
from __future__ import annotations

import html
import re

import pytest

from conftest import sign_up

VALID = {
    "name": "Landmine Press",
    "movement_pattern": "vertical-push",
    "primary_muscles": ["front-delts"],
    "secondary_muscles": ["triceps"],
    "equipment": ["barbell"],
    "stresses": ["shoulders"],
    "is_compound": "yes",
    "difficulty": "2",
    "progression": "small",
}
EDIT_URL = "/exercises/u1-landmine-press/edit"


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _post(c, path, **overrides):
    data = {**VALID, **overrides}
    return c.post(path, data={k: v for k, v in data.items() if v is not None})


def _exercise(app, slug="u1-landmine-press"):
    from models import Exercise
    with app.app_context():
        e = Exercise.query.filter_by(slug=slug).first()
        if e is not None:
            app.extensions["sqlalchemy"].session.expunge(e)
        return e


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    assert _post(client, "/exercises/new").status_code == 302
    return client


def _log_set(app, c, slug, weight, reps, finish=True):
    """Add the exercise to a new workout and log one set; returns workout url."""
    from models import Exercise
    with app.app_context():
        exercise_id = Exercise.query.filter_by(slug=slug).first().id
    url = c.post("/workouts/start").headers["Location"]
    c.post(url + "/exercises", data={"exercise_id": str(exercise_id)})
    from extensions import db
    from models import Workout
    with app.app_context():
        set_id = db.session.get(Workout, int(url.rsplit("/", 1)[1])).exercises[-1].sets[0].id
    c.post(f"{url}/sets/{set_id}", data={"weight": weight, "reps": reps})
    if finish:
        c.post(url + "/finish")
    return url


class TestAccess:
    def test_form_prefilled_from_exercise(self, alice):
        body = alice.get(EDIT_URL).get_data(as_text=True)
        assert 'value="Landmine Press"' in body
        assert '<option selected value="vertical-push">' in body
        for field, value in (("primary_muscles", "front-delts"), ("secondary_muscles", "triceps"),
                             ("equipment", "barbell"), ("stresses", "shoulders")):
            assert re.search(rf'name="{field}" value="{value}" class="sr-only"\s*checked', body)
        assert re.search(r'checked[^>]*value="small"|value="small"[^>]*checked', body)
        assert "Save changes" in body and "Create exercise" not in body
        assert 'href="/exercises/u1-landmine-press"' in body  # Cancel

    @pytest.mark.parametrize("progression,increments", [("large", (10, 5)), ("reps", (None, None))])
    def test_progression_prefill_round_trips(self, alice, progression, increments):
        _post(alice, EDIT_URL, progression=progression)
        body = alice.get(EDIT_URL).get_data(as_text=True)
        assert re.search(rf'checked[^>]*value="{progression}"|value="{progression}"[^>]*checked', body)

    def test_edit_link_only_on_own_custom(self, alice):
        assert 'id="edit-exercise"' in alice.get("/exercises/u1-landmine-press").get_data(as_text=True)
        assert 'id="edit-exercise"' not in alice.get("/exercises/push-up").get_data(as_text=True)

    def test_library_exercise_not_editable(self, app, alice):
        """Library rows belong to the seed; editing one would change it for everyone."""
        assert alice.get("/exercises/push-up/edit").status_code == 404
        assert _post(alice, "/exercises/push-up/edit", name="Hacked").status_code == 404
        assert _exercise(app, "push-up").name == "Push-Up"

    def test_other_users_exercise_is_404(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        _post(a, "/exercises/new")
        sign_up(b, "b@example.com", "B")
        assert b.get(EDIT_URL).status_code == 404
        assert _post(b, EDIT_URL, name="Mine Now").status_code == 404
        assert _exercise(app).name == "Landmine Press"

    def test_requires_login(self, client):
        resp = client.get(EDIT_URL)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]

    def test_tab_bar_marks_exercises(self, alice):
        assert re.search(r'href="/exercises"[^>]*aria-current="page"',
                         alice.get(EDIT_URL).get_data(as_text=True))


class TestSave:
    def test_saves_every_field(self, app, alice):
        resp = _post(alice, EDIT_URL, name="Landmine Push Press", movement_pattern="horizontal-push",
                     primary_muscles=["chest"], secondary_muscles=["front-delts"],
                     equipment=["barbell", "rack"], stresses=["wrists"], is_compound="no",
                     difficulty="3", progression="large")
        assert resp.status_code == 302
        assert resp.headers["Location"] == "/exercises/u1-landmine-press"
        e = _exercise(app)
        assert (e.name, e.movement_pattern, e.primary_muscles, e.secondary_muscles, e.equipment,
                e.stresses, e.is_compound, e.difficulty, e.increment_lb, e.increment_kg) == (
            "Landmine Push Press", "horizontal-push", ["chest"], ["front-delts"],
            ["barbell", "rack"], ["wrists"], False, 3, 10, 5)
        assert "Saved changes." in _body(alice.get(resp.headers["Location"]))

    def test_rename_keeps_slug_and_id(self, app, alice):
        before = _exercise(app).id
        _post(alice, EDIT_URL, name="Meadows Press")
        e = _exercise(app)
        assert e.id == before and e.name == "Meadows Press"
        assert alice.get("/exercises/u1-landmine-press").status_code == 200

    def test_clearing_lists(self, app, alice):
        """Optional lists can be emptied; no equipment means bodyweight."""
        _post(alice, EDIT_URL, secondary_muscles=None, equipment=None, stresses=None)
        e = _exercise(app)
        assert e.secondary_muscles == [] and e.equipment == [] and e.stresses == []

    def test_keeping_own_name_is_fine(self, alice):
        """The duplicate check mustn't trip on the exercise itself, even with
        different capitals."""
        assert _post(alice, EDIT_URL, name="landmine press").status_code == 302

    def test_rename_onto_another_of_yours_rejected(self, app, alice):
        _post(alice, "/exercises/new", name="Ring Dip")
        resp = _post(alice, EDIT_URL, name="ring dip")
        assert "You already have an exercise called Ring Dip." in _body(resp)
        assert _exercise(app).name == "Landmine Press"

    def test_rename_onto_library_rejected(self, app, alice):
        resp = _post(alice, EDIT_URL, name="Overhead Press")
        assert "Overhead Press is already in the library." in _body(resp)

    @pytest.mark.parametrize("overrides,message", [
        ({"name": ""}, "Give it a name."),
        ({"primary_muscles": None}, "Pick at least one main muscle."),
        ({"movement_pattern": "twerk"}, "Not a valid choice"),
    ])
    def test_invalid_rejected_and_nothing_saved(self, app, alice, overrides, message):
        resp = _post(alice, EDIT_URL, **overrides)
        assert resp.status_code == 200 and message.lower() in _body(resp).lower()
        assert _exercise(app).primary_muscles == ["front-delts"]

    def test_muscle_in_both_lists_counts_as_main(self, app, alice):
        _post(alice, EDIT_URL, primary_muscles=["front-delts", "triceps"],
              secondary_muscles=["triceps"])
        assert _exercise(app).secondary_muscles == []

    def test_csrf_required(self, app, alice):
        alice.post(EDIT_URL, data={**VALID, "name": "Nope", "csrf_token": "bogus"})
        assert _exercise(app).name == "Landmine Press"


class TestEverywhere:
    def test_rename_shows_in_history(self, app, alice):
        """History reads the exercise, so past workouts show the new name."""
        url = _log_set(app, alice, "u1-landmine-press", "45", "8")
        _post(alice, EDIT_URL, name="Meadows Press")
        workout_id = url.rsplit("/", 1)[1]
        assert "Meadows Press" in _body(alice.get(f"/history/{workout_id}"))
        assert "Meadows Press" in _body(alice.get("/history"))

    def test_retag_changes_filters(self, alice):
        _post(alice, EDIT_URL, equipment=["dumbbells"])
        assert 'id="exercise-row-u1-landmine-press"' in alice.get(
            "/exercises?eq=dumbbells").get_data(as_text=True)
        assert 'id="exercise-row-u1-landmine-press"' not in alice.get(
            "/exercises?eq=barbell").get_data(as_text=True)


class TestProgressionSwitch:
    BLOCKED = "You've logged sets of this without a weight"

    @pytest.fixture
    def ring_dip(self, alice):
        _post(alice, "/exercises/new", name="Ring Dip", equipment=None,
              primary_muscles=["chest"], progression="reps")
        return "/exercises/u1-ring-dip/edit"

    def test_weight_to_reps_always_allowed(self, app, alice):
        """Weighted sets stay valid: on a reps exercise the weight is added load."""
        _log_set(app, alice, "u1-landmine-press", "45", "8")
        assert _post(alice, EDIT_URL, progression="reps").status_code == 302
        assert _exercise(app).weight_is_optional

    def test_reps_to_weight_allowed_when_never_logged(self, app, alice, ring_dip):
        assert _post(alice, ring_dip, name="Ring Dip", equipment=None,
                     primary_muscles=["chest"], progression="small").status_code == 302
        assert _exercise(app, "u1-ring-dip").increment_lb == 5

    def test_reps_to_weight_allowed_when_every_set_had_weight(self, app, alice, ring_dip):
        _log_set(app, alice, "u1-ring-dip", "25", "8")
        assert _post(alice, ring_dip, name="Ring Dip", equipment=None,
                     primary_muscles=["chest"], progression="large").status_code == 302

    def test_reps_to_weight_blocked_after_weightless_sets(self, app, alice, ring_dip):
        """Those past sets would stop being valid logged sets."""
        _log_set(app, alice, "u1-ring-dip", "", "8")
        resp = _post(alice, ring_dip, name="Ring Dip", equipment=None,
                     primary_muscles=["chest"], progression="small")
        assert resp.status_code == 200 and self.BLOCKED in _body(resp)
        assert _exercise(app, "u1-ring-dip").weight_is_optional

    def test_blocked_by_open_workout_sets_too(self, app, alice, ring_dip):
        """Otherwise Finish would silently drop the weightless set."""
        _log_set(app, alice, "u1-ring-dip", "", "8", finish=False)
        resp = _post(alice, ring_dip, name="Ring Dip", equipment=None,
                     primary_muscles=["chest"], progression="small")
        assert self.BLOCKED in _body(resp)

    def test_blank_sets_dont_block(self, app, alice, ring_dip):
        """An untouched blank set isn't a logged set."""
        _log_set(app, alice, "u1-ring-dip", "", "", finish=False)
        assert _post(alice, ring_dip, name="Ring Dip", equipment=None,
                     primary_muscles=["chest"], progression="small").status_code == 302

    def test_other_edits_still_allowed_when_blocked(self, app, alice, ring_dip):
        """The rule only stops the switch; keeping 'reps' saves normally."""
        _log_set(app, alice, "u1-ring-dip", "", "8")
        assert _post(alice, ring_dip, name="Ring Dips", equipment=["dip-station"],
                     primary_muscles=["chest"], progression="reps").status_code == 302
        assert _exercise(app, "u1-ring-dip").name == "Ring Dips"
