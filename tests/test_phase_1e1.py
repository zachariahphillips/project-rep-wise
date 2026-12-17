"""
Phase 1E1 regression: creating custom exercises.

A custom exercise must be indistinguishable from a library one to the rest
of the app (list, picker, filters, logging, and later the planner), so the
form only accepts tags from exercise_vocab and the saved row must pass
`validate_exercise`. It is visible only to its owner. Custom slugs carry a
`u<id>-` prefix that no library slug may use, so a future library addition
can never collide with someone's custom exercise and break the startup seed.
"""
from __future__ import annotations

import html
import re

import pytest

import exercise_vocab
from conftest import sign_up

ROW_RE = re.compile(r'id="exercise-row-([a-z0-9-]+)"')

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


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _create(c, path="/exercises/new", **overrides):
    data = {**VALID, **overrides}
    return c.post(path, data={k: v for k, v in data.items() if v is not None})


def _custom(app, **filters):
    from models import Exercise
    with app.app_context():
        return Exercise.query.filter_by(is_custom=True, **filters).all()


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def workout_url(alice):
    return alice.post("/workouts/start").headers["Location"]


class TestForm:
    def test_requires_login(self, client):
        """Signed-out users are sent to log in, not shown the form."""
        resp = client.get("/exercises/new")
        assert resp.status_code == 302 and "/login" in resp.headers["Location"]

    def test_form_offers_every_vocab_tag(self, alice):
        """Each tag group renders exactly the vocabulary, so a custom
        exercise can be tagged with anything the planner understands."""
        body = alice.get("/exercises/new").get_data(as_text=True)
        for field, vocab in (("primary_muscles", exercise_vocab.MUSCLES),
                             ("secondary_muscles", exercise_vocab.MUSCLES),
                             ("equipment", exercise_vocab.EQUIPMENT),
                             ("stresses", exercise_vocab.STRESSES)):
            assert re.findall(rf'name="{field}" value="([a-z-]+)"', body) == list(vocab)
        for pattern in exercise_vocab.MOVEMENT_PATTERNS:
            assert f'<option value="{pattern}">' in body

    def test_tab_bar_marks_exercises(self, alice):
        body = alice.get("/exercises/new").get_data(as_text=True)
        assert re.search(r'href="/exercises"[^>]*aria-current="page"', body)

    def test_prefill_from_search_and_chips(self, alice):
        """The list's search text and chips carry into the form; unknown or
        bodyweight values are dropped."""
        body = alice.get("/exercises/new?name=Landmine+Press&eq=barbell&eq=bodyweight"
                         "&eq=laser&muscle=chest").get_data(as_text=True)
        assert 'value="Landmine Press"' in body
        assert re.findall(r'name="equipment" value="([a-z-]+)" class="sr-only"\s*checked', body) == ["barbell"]
        assert re.findall(r'name="primary_muscles" value="([a-z-]+)" class="sr-only"\s*checked', body) == ["chest"]

    def test_chip_groups_wrap_and_contain_their_checkboxes(self, alice):
        """Same layout trap as 1D: chips wrap rather than scroll, and each
        sr-only checkbox has a positioned label so nothing widens the page."""
        body = alice.get("/exercises/new").get_data(as_text=True)
        assert "overflow-x-auto" not in body.split('<form method="post"')[1]
        labels = re.findall(r'<label class="([^"]*)">\s*<input type="checkbox"', body)
        assert len(labels) == 2 * len(exercise_vocab.MUSCLES) + len(exercise_vocab.EQUIPMENT) \
            + len(exercise_vocab.STRESSES)
        # .chip is positioned (test_phase_1d checks the CSS).
        assert set(labels) == {"chip"}

    def test_form_is_novalidate(self, alice):
        """Server-side validation only, so errors render consistently."""
        assert '<form method="post" novalidate' in alice.get("/exercises/new").get_data(as_text=True)


class TestCreate:
    def test_creates_owned_custom_exercise(self, app, alice):
        resp = _create(alice)
        assert resp.status_code == 302
        assert resp.headers["Location"] == "/exercises/u1-landmine-press"
        (e,) = _custom(app)
        assert (e.name, e.movement_pattern, e.primary_muscles, e.secondary_muscles,
                e.equipment, e.stresses, e.is_compound, e.difficulty) == (
            "Landmine Press", "vertical-push", ["front-delts"], ["triceps"],
            ["barbell"], ["shoulders"], True, 2)
        assert e.owner_user_id == 1

    def test_saved_row_passes_vocab_validation(self, app, alice):
        """The planner will treat custom rows like library ones."""
        _create(alice)
        (e,) = _custom(app)
        spec = {c: getattr(e, c) for c in ("slug", "name", "movement_pattern",
                "primary_muscles", "secondary_muscles", "equipment", "stresses",
                "difficulty", "is_compound", "increment_lb", "increment_kg")}
        assert exercise_vocab.validate_exercise(spec) == []

    @pytest.mark.parametrize("progression,increments,optional", [
        ("small", (5, 2.5), False),
        ("large", (10, 5), False),
        ("reps", (None, None), True),
    ])
    def test_progression_sets_increments(self, app, alice, progression, increments, optional):
        """'Add reps' means weight is optional when logging, like push-ups."""
        _create(alice, progression=progression)
        (e,) = _custom(app)
        assert (e.increment_lb, e.increment_kg) == increments
        assert e.weight_is_optional is optional

    def test_no_equipment_means_bodyweight(self, app, alice):
        _create(alice, equipment=None)
        (e,) = _custom(app)
        assert e.equipment == [] and e.is_bodyweight

    def test_isolation_and_difficulty(self, app, alice):
        _create(alice, is_compound="no", difficulty="3")
        (e,) = _custom(app)
        assert e.is_compound is False and e.difficulty == 3

    def test_muscle_in_both_lists_counts_as_main(self, app, alice):
        """validate_exercise forbids overlap; the obvious intent is 'main'."""
        _create(alice, primary_muscles=["front-delts", "triceps"],
                secondary_muscles=["triceps", "upper-back"])
        (e,) = _custom(app)
        assert e.secondary_muscles == ["upper-back"]

    def test_success_flash_and_detail_page(self, alice):
        location = _create(alice, name="Cossack Squat", movement_pattern="single-leg",
                           primary_muscles=["adductors"]).headers["Location"]
        body = _body(alice.get(location))
        assert "Created Cossack Squat." in body
        assert "Cossack Squat" in body and "Custom" in body


class TestValidation:
    @pytest.mark.parametrize("overrides,message", [
        ({"name": "   "}, "Give it a name."),
        ({"name": "x" * 81}, "Keep it under 80 characters."),
        ({"movement_pattern": ""}, "Pick the movement it's closest to."),
        ({"movement_pattern": "twerk"}, "Not a valid choice"),
        ({"primary_muscles": None}, "Pick at least one main muscle."),
        ({"primary_muscles": ["chest", "wings"]}, "not a valid choice"),
        ({"equipment": ["hoverboard"]}, "not a valid choice"),
        ({"stresses": ["ego"]}, "not a valid choice"),
        ({"difficulty": "9"}, "Not a valid choice"),
        ({"is_compound": "maybe"}, "Not a valid choice"),
        ({"progression": "magic"}, "Not a valid choice"),
    ])
    def test_rejected_with_message(self, app, alice, overrides, message):
        """Bad input re-renders the form with an error and saves nothing."""
        resp = _create(alice, **overrides)
        assert resp.status_code == 200
        assert message.lower() in _body(resp).lower()
        assert _custom(app) == []

    def test_rejected_form_keeps_choices(self, alice):
        """A fix-one-field retry shouldn't make you re-tick every chip."""
        body = _create(alice, movement_pattern="").get_data(as_text=True)
        assert 'value="Landmine Press"' in body
        assert re.search(r'name="equipment" value="barbell" class="sr-only"\s*checked', body)
        assert re.search(r'name="stresses" value="shoulders" class="sr-only"\s*checked', body)

    def test_duplicate_of_own_name_rejected(self, app, alice):
        _create(alice)
        resp = _create(alice, name="  landmine PRESS ")
        assert "You already have an exercise called Landmine Press." in _body(resp)
        assert len(_custom(app)) == 1

    def test_duplicate_of_library_name_rejected(self, app, alice):
        """Two 'Push-Up' rows in the picker would be confusing."""
        resp = _create(alice, name="push-up")
        assert "Push-Up is already in the library." in _body(resp)
        assert _custom(app) == []

    def test_other_users_names_dont_count(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        sign_up(b, "b@example.com", "B")
        assert _create(a).status_code == 302
        assert _create(b).status_code == 302
        assert sorted(e.slug for e in _custom(app)) == ["u1-landmine-press", "u2-landmine-press"]

    def test_csrf_required(self, app, alice):
        resp = alice.post("/exercises/new", data={**VALID, "csrf_token": "bogus"})
        assert resp.status_code in (200, 400)
        assert _custom(app) == []


class TestSlugs:
    def test_library_never_uses_custom_prefix(self):
        """If a library slug looked like u<id>-…, a seed could collide with a
        user's custom exercise and stop the app from booting."""
        from app import CUSTOM_SLUG_RE
        from exercise_library import EXERCISES
        assert not [e["slug"] for e in EXERCISES if CUSTOM_SLUG_RE.match(e["slug"])]

    @pytest.mark.parametrize("name,slug", [
        ("Landmine Press", "u1-landmine-press"),
        ("  Z-Press (seated)!! ", "u1-z-press-seated"),
        ("Übung Nummer 1", "u1-ubung-nummer-1"),
        ("!!!", "u1-exercise"),
        ("深蹲", "u1-exercise"),
    ])
    def test_slug_from_name(self, app, alice, name, slug):
        assert _create(alice, name=name).status_code == 302
        assert [e.slug for e in _custom(app)] == [slug]

    def test_long_name_slug_fits_column(self, app, alice):
        _create(alice, name="Very " * 15 + "Long")
        (e,) = _custom(app)
        assert len(e.slug) <= 80 and not e.slug.endswith("-")

    def test_colliding_slugs_get_suffixes(self, app, alice):
        """Different names can slug the same ('Z Press' vs 'Z-Press')."""
        for name in ("Z Press", "Z-Press", "Z.Press"):
            assert _create(alice, name=name).status_code == 302
        assert sorted(e.slug for e in _custom(app)) == [
            "u1-z-press", "u1-z-press-2", "u1-z-press-3"]

    def test_custom_survives_reseed(self, app, alice):
        """The startup seed only touches library rows."""
        from seed_exercises import seed_exercises
        _create(alice)
        with app.app_context():
            seed_exercises()
        assert [e.slug for e in _custom(app)] == ["u1-landmine-press"]


class TestVisibility:
    def test_listed_with_badge_and_filterable(self, alice):
        """A custom exercise behaves like a library one in search and chips."""
        _create(alice)
        assert "u1-landmine-press" in ROW_RE.findall(
            alice.get("/exercises?eq=barbell&muscle=front-delts").get_data(as_text=True))
        assert "u1-landmine-press" not in ROW_RE.findall(
            alice.get("/exercises?eq=dumbbells").get_data(as_text=True))
        body = alice.get("/exercises?q=landmine").get_data(as_text=True)
        row = body.split('id="exercise-row-u1-landmine-press"')[1].split("</li>")[0]
        assert ">Custom</span>" in row

    def test_library_rows_have_no_badge(self, alice):
        body = alice.get("/exercises?q=push-up").get_data(as_text=True)
        assert ">Custom</span>" not in body

    def test_invisible_to_other_users(self, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        sign_up(b, "b@example.com", "B")
        _create(a)
        assert "u1-landmine-press" not in ROW_RE.findall(
            b.get("/exercises?q=landmine").get_data(as_text=True))
        assert b.get("/exercises/u1-landmine-press").status_code == 404

    def test_other_user_cannot_add_it_to_a_workout(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        sign_up(b, "b@example.com", "B")
        _create(a)
        (e,) = _custom(app)
        url = b.post("/workouts/start").headers["Location"]
        assert b.post(url + "/exercises", data={"exercise_id": str(e.id)}).status_code == 404


class TestCreateLinks:
    def test_new_button_on_exercises_page(self, alice):
        assert 'href="/exercises/new"' in alice.get("/exercises").get_data(as_text=True)

    def test_footer_link_carries_filters(self, alice):
        body = html.unescape(alice.get("/exercises?q=press&eq=barbell&eq=bench&eq=rack&eq=bodyweight&muscle=chest",
                                       htmx=True).get_data(as_text=True))
        href = re.search(r'id="create-exercise" href="([^"]+)"', body).group(1)
        assert href.startswith("/exercises/new?")
        assert set(href.split("?")[1].split("&")) == {"name=press", "eq=barbell", "eq=rack", "eq=bench", "muscle=chest"}

    def test_empty_search_offers_create_with_name(self, alice):
        body = html.unescape(alice.get("/exercises?q=landmine", htmx=True).get_data(as_text=True))
        m = re.search(r'id="create-exercise-empty" href="([^"]+)"[^>]*>\s*Create "landmine"', body)
        assert m and m.group(1) == "/exercises/new?name=landmine"

    def test_picker_links_include_workout(self, alice, workout_url):
        workout_id = workout_url.rsplit("/", 1)[1]
        body = html.unescape(alice.get(workout_url + "/add?q=zzz", htmx=True).get_data(as_text=True))
        href = re.search(r'id="create-exercise-empty" href="([^"]+)"', body).group(1)
        assert f"workout_id={workout_id}" in href and "name=zzz" in href


class TestCreateFromPicker:
    def test_adds_to_workout_with_blank_set(self, app, alice, workout_url):
        workout_id = workout_url.rsplit("/", 1)[1]
        resp = _create(alice, path=f"/exercises/new?workout_id={workout_id}")
        assert resp.status_code == 302
        assert resp.headers["Location"].startswith(workout_url + "#workout-exercise-")
        body = _body(alice.get(workout_url))
        assert "Created Landmine Press and added it to your workout." in body
        assert "Landmine Press" in body
        from extensions import db
        from models import Workout
        with app.app_context():
            (we,) = db.session.get(Workout, int(workout_id)).exercises
            assert we.exercise.slug == "u1-landmine-press" and len(we.sets) == 1

    def test_cancel_returns_to_picker(self, alice, workout_url):
        workout_id = workout_url.rsplit("/", 1)[1]
        body = alice.get(f"/exercises/new?workout_id={workout_id}").get_data(as_text=True)
        assert f'href="{workout_url}/add"' in body
        assert "It'll be added to your workout." in _body(alice.get(
            f"/exercises/new?workout_id={workout_id}"))

    def test_finished_workout_id_is_ignored(self, app, alice, workout_url):
        """If the workout ended in another tab, still create the exercise
        rather than losing the form."""
        workout_id = workout_url.rsplit("/", 1)[1]
        alice.post(workout_url + "/discard")
        resp = _create(alice, path=f"/exercises/new?workout_id={workout_id}")
        assert resp.headers["Location"] == "/exercises/u1-landmine-press"

    def test_other_users_workout_id_is_ignored(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        sign_up(b, "b@example.com", "B")
        a_url = a.post("/workouts/start").headers["Location"]
        resp = _create(b, path=f"/exercises/new?workout_id={a_url.rsplit('/', 1)[1]}")
        assert resp.headers["Location"] == "/exercises/u2-landmine-press"
        from extensions import db
        from models import Workout
        with app.app_context():
            assert db.session.get(Workout, int(a_url.rsplit("/", 1)[1])).exercises == []

    def test_rejected_create_adds_nothing(self, app, alice, workout_url):
        workout_id = workout_url.rsplit("/", 1)[1]
        assert _create(alice, path=f"/exercises/new?workout_id={workout_id}",
                       primary_muscles=None).status_code == 200
        from extensions import db
        from models import Workout
        with app.app_context():
            assert db.session.get(Workout, int(workout_id)).exercises == []

    def test_logs_like_a_library_exercise(self, app, alice, workout_url):
        """A 'reps' custom exercise can be logged without a weight and survives
        Finish, the same as a push-up."""
        workout_id = workout_url.rsplit("/", 1)[1]
        _create(alice, path=f"/exercises/new?workout_id={workout_id}",
                name="Ring Dip", movement_pattern="vertical-push", equipment=None,
                primary_muscles=["chest"], progression="reps")
        from extensions import db
        from models import Workout
        with app.app_context():
            set_id = db.session.get(Workout, int(workout_id)).exercises[0].sets[0].id
        alice.post(f"{workout_url}/sets/{set_id}", data={"weight": "", "reps": "8"})
        alice.post(workout_url + "/finish")
        with app.app_context():
            w = db.session.get(Workout, int(workout_id))
            assert w.finished_at is not None and w.set_count == 1
