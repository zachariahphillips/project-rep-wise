"""
Phase 1D regression: equipment and muscle filter chips on /exercises and the
workout picker.

Equipment chips mean "what I have": an exercise shows when every piece it
needs is selected, so bodyweight moves always fit, and the "Bodyweight" chip
alone means "nothing". That is the same rule the Phase 5 planner will apply
through `exercise_vocab.fits_equipment`, which the profile test pins. Muscle
chips match main muscles only. Chips widen within a group and narrow across
groups, and they combine with the search box.
"""
from __future__ import annotations

import html
import re

import pytest

import exercise_vocab
from conftest import ROOT, sign_up

_SOURCE_CSS = ROOT / "assets" / "css" / "app.css"

ROW_RE = re.compile(r'id="exercise-row-([a-z0-9-]+)"')


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _listed(c, path) -> set:
    return set(ROW_RE.findall(c.get(path).get_data(as_text=True)))


def _library(app):
    """{slug: (equipment set, primary muscles set)} for global exercises."""
    from models import Exercise
    with app.app_context():
        return {e.slug: (set(e.equipment), set(e.primary_muscles))
                for e in Exercise.query.filter_by(owner_user_id=None)}


def _query(eq=(), muscle=(), q=None) -> str:
    parts = [f"eq={t}" for t in eq] + [f"muscle={t}" for t in muscle]
    if q is not None:
        parts.append(f"q={q}")
    return "?" + "&".join(parts)


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def picker(alice):
    resp = alice.post("/workouts/start")
    return resp.headers["Location"] + "/add"


class TestChips:
    @pytest.mark.parametrize("path", ["/exercises", "picker"])
    def test_every_chip_renders(self, alice, picker, path):
        body = _body(alice.get(picker if path == "picker" else path))
        for tag in ("bodyweight", *exercise_vocab.EQUIPMENT):
            assert f'name="eq" value="{tag}"' in body
        for tag in exercise_vocab.MUSCLES:
            assert f'name="muscle" value="{tag}"' in body
        assert "Equipment I have" in body and "Main muscle" in body
        assert "Pull-up bar" in body and "Upper back" in body

    def test_selected_chips_come_back_checked(self, alice):
        body = _body(alice.get("/exercises" + _query(eq=["dumbbells"], muscle=["chest"])))
        assert re.search(r'name="eq" value="dumbbells"[^>]*checked', body)
        assert re.search(r'name="muscle" value="chest"[^>]*checked', body)
        assert not re.search(r'name="eq" value="barbell"[^>]*checked', body)

    def test_chips_are_thumb_sized(self, alice):
        body = alice.get("/exercises").get_data(as_text=True)
        chip = re.search(r'<label class="([^"]*)">\s*<input type="checkbox" name="eq"', body)
        assert chip.group(1) == "chip"
        assert re.search(r"\.chip \{\s*@apply [^;]*\bh-11\b", _SOURCE_CSS.read_text())

    def test_one_form_drives_search_and_chips(self, alice):
        """Typing and tapping go through one request, with the URL kept in
        sync and a stale reply replaced by the newest."""
        body = alice.get("/exercises").get_data(as_text=True)
        form = re.search(r'<form method="get"[^>]*>', body).group(0)
        for attr in ('hx-get="/exercises"', 'hx-trigger="input delay:200ms, submit"',
                     'hx-target="#exercise-list"', 'hx-replace-url="true"',
                     'hx-sync="this:replace"'):
            assert attr in form
        search = re.search(r'<input id="exercise-search"[^>]*>', body).group(0)
        assert "hx-get" not in search

    def test_chip_rows_scroll_instead_of_widening_the_page(self, alice):
        """A fieldset's default min-width: min-content stretched it to fit
        all 18 muscle chips, scrolling the whole page sideways on a phone."""
        body = alice.get("/exercises").get_data(as_text=True)
        fieldsets = re.findall(r'<fieldset class="([^"]*)"', body)
        assert len(fieldsets) == 2
        assert all("min-w-0" in f.split() for f in fieldsets)
        # The sr-only checkbox is absolutely positioned; without a positioned
        # chip it escapes the row's clipping and widens the page anyway.
        chips = re.findall(r'<label class="([^"]*)">\s*<input type="checkbox"', body)
        assert len(chips) == 28 and all(c == "chip" for c in chips)
        assert re.search(r"\.chip \{\s*@apply relative\b", _SOURCE_CSS.read_text())

    def test_works_without_javascript(self, alice):
        body = _body(alice.get("/exercises"))
        assert "<noscript>" in body and "Apply filters" in body


class TestEquipment:
    def test_what_i_have_semantics(self, app, alice):
        listed = _listed(alice, "/exercises" + _query(eq=["dumbbells"]))
        assert {"goblet-squat", "push-up", "dumbbell-floor-press"} <= listed
        assert "barbell-back-squat" not in listed
        assert "dumbbell-bench-press" not in listed, "needs a bench too"

    def test_bodyweight_chip_means_no_gear(self, app, alice):
        listed = _listed(alice, "/exercises" + _query(eq=["bodyweight"]))
        expected = {s for s, (gear, _) in _library(app).items() if not gear}
        assert listed == expected and listed

    def test_more_gear_widens(self, alice):
        dumbbells = _listed(alice, "/exercises" + _query(eq=["dumbbells"]))
        with_bench = _listed(alice, "/exercises" + _query(eq=["dumbbells", "bench"]))
        assert dumbbells < with_bench
        assert "dumbbell-bench-press" in with_bench

    @pytest.mark.parametrize("profile", sorted(exercise_vocab.EQUIPMENT_PROFILES))
    def test_matches_planner_profiles(self, app, alice, profile):
        """Selecting a profile's gear shows exactly what the planner may use."""
        gear = exercise_vocab.EQUIPMENT_PROFILES[profile]
        listed = _listed(alice, "/exercises" + _query(eq=sorted(gear) or ["bodyweight"]))
        expected = {s for s, (need, _) in _library(app).items()
                    if exercise_vocab.fits_equipment(need, gear)}
        assert listed == expected


class TestMuscles:
    def test_matches_main_muscles_only(self, alice):
        listed = _listed(alice, "/exercises" + _query(muscle=["biceps"]))
        assert {"barbell-curl", "dumbbell-curl", "chin-up"} <= listed
        assert "pull-up" not in listed and "barbell-row" not in listed

    def test_muscle_chips_widen(self, app, alice):
        listed = _listed(alice, "/exercises" + _query(muscle=["chest", "lats"]))
        expected = {s for s, (_, main) in _library(app).items() if main & {"chest", "lats"}}
        assert listed == expected


class TestCombining:
    def test_groups_narrow_each_other(self, app, alice):
        listed = _listed(alice, "/exercises" + _query(eq=["dumbbells"], muscle=["chest"]))
        expected = {s for s, (gear, main) in _library(app).items()
                    if gear <= {"dumbbells"} and "chest" in main}
        assert listed == expected
        assert "push-up" in listed and "barbell-bench-press" not in listed

    def test_filters_and_search_combine(self, app, alice):
        searched = _listed(alice, "/exercises" + _query(q="press"))
        combined = _listed(alice, "/exercises" + _query(eq=["dumbbells"], q="press"))
        library = _library(app)
        assert combined == {s for s in searched if library[s][0] <= {"dumbbells"}}
        assert "dumbbell-floor-press" in combined
        assert "barbell-bench-press" in searched and "barbell-bench-press" not in combined

    def test_unknown_values_are_ignored(self, alice):
        everything = _listed(alice, "/exercises")
        body = alice.get("/exercises" + _query(eq=["laser"], muscle=["wings"]))
        assert body.status_code == 200
        assert set(ROW_RE.findall(body.get_data(as_text=True))) == everything
        assert "Clear filters" not in _body(body)


class TestResultsHeader:
    def test_no_header_when_unfiltered(self, alice):
        body = _body(alice.get("/exercises"))
        assert "Clear filters" not in body and 'id="match-count"' not in body

    def test_count_and_clear_link_when_filtered(self, alice):
        resp = alice.get("/exercises" + _query(eq=["bodyweight"], muscle=["abs"]))
        body = _body(resp)
        count = len(ROW_RE.findall(resp.get_data(as_text=True)))
        assert f'<span id="match-count">{count} exercise' in body
        assert 'href="/exercises"' in body and "Clear filters" in body

    def test_htmx_returns_list_with_header(self, alice):
        resp = alice.get("/exercises" + _query(muscle=["calves"]), htmx=True)
        body = _body(resp)
        assert body.startswith('<div id="exercise-list">')
        assert "Clear filters" in body and "<html" not in body

    def test_empty_state_for_filters_only(self, alice):
        body = _body(alice.get("/exercises" + _query(eq=["bodyweight"], muscle=["forearms"])))
        assert "No exercises match these filters" in body
        assert "Try removing a filter." in body

    def test_empty_state_for_search_plus_filters(self, alice):
        body = _body(alice.get("/exercises" + _query(eq=["bodyweight"], q="deadlift")))
        assert 'No exercises match "deadlift" with these filters' in body


class TestPicker:
    def test_filters_work_in_the_picker(self, app, alice, picker):
        resp = alice.get(picker + _query(eq=["bodyweight"], muscle=["chest"]))
        body = resp.get_data(as_text=True)
        listed = set(ROW_RE.findall(body))
        assert listed == {s for s, (gear, main) in _library(app).items()
                          if not gear and "chest" in main}
        assert 'aria-label="Add Push-Up"' in body
        assert f'hx-get="{picker}"' in body
        assert f'href="{picker}"' in _body(resp), "Clear filters stays in the picker"

    def test_htmx_partial_keeps_add_buttons(self, alice, picker):
        body = _body(alice.get(picker + _query(muscle=["calves"]), htmx=True))
        assert body.startswith('<div id="exercise-list">')
        assert 'aria-label="Add Standing Calf Raise"' in body


class TestCustomExercises:
    def test_filters_apply_to_your_custom_exercises_only(self, app, two_clients):
        from extensions import db
        from models import Exercise, User
        a, b = two_clients
        sign_up(a, "alice@example.com", "Alice")
        sign_up(b, "bob@example.com", "Bob")
        with app.app_context():
            alice_id = User.query.filter_by(email="alice@example.com").one().id
            db.session.add(Exercise(
                slug="towel-curl", name="Towel Curl", movement_pattern="arms",
                primary_muscles=["biceps"], secondary_muscles=[], equipment=[],
                stresses=[], difficulty=1, is_compound=False,
                is_custom=True, owner_user_id=alice_id))
            db.session.commit()
        path = "/exercises" + _query(eq=["bodyweight"], muscle=["biceps"])
        assert "towel-curl" in _listed(a, path)
        assert "towel-curl" not in _listed(b, path)
