"""
Phase 5C regression: filling the skeleton's slots with exercises.

fill_slots(skeleton, profile, exercises, seed) keeps exercises you have the
equipment for, that carry none of your limitations, and that fit your
experience; it never repeats an exercise within a day, spreads picks across
the week, prefers loadable compound lifts for main slots, falls back to the
closest pattern, and drops (with a reason) what it still can't fill. The
sweep below runs every questionnaire combination for the four equipment
profiles and each limitation against the real library.
"""
from __future__ import annotations

import itertools
import json
import random
from dataclasses import asdict, replace

import pytest

from exercise_library import EXERCISES
from exercise_vocab import EQUIPMENT_PROFILES, STRESSES
from planner.fill import DIFFICULTY_CAP, FALLBACK, allowed, fill_slots, load_rank, plan_seed
from planner.skeleton import build_skeleton
from planner.types import MAIN, Exercise, Profile

LIBRARY = [Exercise.from_spec(spec) for spec in EXERCISES]
BY_SLUG = {e.slug: e for e in LIBRARY}

GOALS = ("strength", "muscle", "general", "endurance")
EXPERIENCE = ("beginner", "intermediate", "advanced")
DAYS = (2, 3, 4, 5, 6)
MINUTES = (30, 45, 60, 90)


def _profile(equipment="full-gym", limitations=(), goal="strength", experience="intermediate",
             days=4, minutes=60):
    return Profile(goal=goal, experience=experience, days_per_week=days,
                   minutes_per_session=minutes,
                   equipment=tuple(sorted(EQUIPMENT_PROFILES[equipment])),
                   limitations=tuple(limitations))


def _plan(profile, exercises=LIBRARY, user_id=1):
    return fill_slots(build_skeleton(profile), profile, exercises, plan_seed(user_id, profile))


def _slugs(day):
    return [s.exercise.slug for s in day.slots]


def _day(plan, name):
    return next(d for d in plan.days if d.name == name)


def _reasons(plan, code):
    return [dict(r.facts) for r in plan.reasons if r.code == code]


# ---- records and filters -----------------------------------------------------

def test_exercise_from_a_library_spec():
    e = BY_SLUG["barbell-back-squat"]
    assert e == Exercise(slug="barbell-back-squat", name="Barbell Back Squat", pattern="squat",
                         equipment=("barbell", "rack"), stresses=("knees", "lower-back"),
                         primary_muscles=("quads", "glutes"), difficulty=2, is_compound=True)
    assert Exercise.from_spec(EXERCISES[0], id=7).id == 7


def test_equipment_filter_needs_every_piece():
    bench = BY_SLUG["barbell-bench-press"]  # barbell, bench, rack
    assert allowed(bench, _profile("home-gym"))
    assert not allowed(bench, replace(_profile("home-gym"), equipment=("barbell", "bench")))
    assert allowed(BY_SLUG["push-up"], _profile("bodyweight"))


@pytest.mark.parametrize("stress", STRESSES)
def test_limitation_filter(stress):
    stressed = [e for e in LIBRARY if stress in e.stresses]
    assert stressed, f"no library exercise stresses {stress}"
    profile = _profile(limitations=(stress,))
    assert not any(allowed(e, profile) for e in stressed)
    assert all(allowed(e, profile) for e in LIBRARY
               if stress not in e.stresses and e.difficulty <= 3)


def test_difficulty_cap_by_experience():
    assert DIFFICULTY_CAP == {"beginner": 2, "intermediate": 3, "advanced": 3}
    pull_up = BY_SLUG["pull-up"]  # difficulty 3
    assert not allowed(pull_up, _profile(experience="beginner"))
    assert allowed(pull_up, _profile(experience="intermediate"))
    assert allowed(pull_up, _profile(experience="advanced"))


def test_fallback_table_covers_every_pattern_with_a_different_one():
    from exercise_vocab import MOVEMENT_PATTERNS
    assert set(FALLBACK) == set(MOVEMENT_PATTERNS)
    assert all(FALLBACK[p] in MOVEMENT_PATTERNS and FALLBACK[p] != p for p in FALLBACK)


def test_load_rank():
    assert [load_rank(BY_SLUG[s]) for s in (
        "barbell-back-squat", "goblet-squat", "kettlebell-swing", "leg-press",
        "lat-pulldown", "pull-up", "bodyweight-squat")] == [0, 1, 1, 2, 2, 3, 3]


# ---- the sweep: every combination × equipment profile × limitation -----------

SWEEP = [(eq, lim) for eq in EQUIPMENT_PROFILES for lim in (None, *STRESSES)]


def _check_plan(profile, plan):
    skeleton = build_skeleton(profile)
    pool = [e for e in LIBRARY if allowed(e, profile)]
    dropped = {(r["day"], r["position"]) for r in _reasons(plan, "dropped")}
    fallbacks = {(r["day"], r["position"]): r for r in _reasons(plan, "fallback")}
    assert [d.name for d in plan.days] == [d.name for d in skeleton.days]
    for sk_day, day in zip(skeleton.days, plan.days):
        filled = {s.slot.position: s for s in day.slots}
        picked = []
        for slot in sk_day.slots:
            where = (day.name, slot.position)
            free = lambda pattern: [e for e in pool if e.pattern == pattern and e not in picked]
            if slot.position not in filled:
                assert where in dropped, f"{where} vanished without a reason"
                assert not free(slot.pattern) and not free(FALLBACK[slot.pattern])
                continue
            assert where not in dropped
            fs = filled[slot.position]
            assert fs.slot == slot
            e = fs.exercise
            assert allowed(e, profile), f"{where}: {e.slug} isn't allowed"
            assert e not in picked, f"{where}: {e.slug} twice in a day"
            if e.pattern == slot.pattern:
                assert where not in fallbacks
            else:
                assert not free(slot.pattern), f"{where}: fell back with {slot.pattern} left"
                assert e.pattern == FALLBACK[slot.pattern]
                assert fallbacks[where] == {"day": day.name, "position": slot.position,
                                            "pattern": slot.pattern, "used": e.pattern,
                                            "exercise": e.slug}
            if slot.role == MAIN and any(c.is_compound for c in free(e.pattern)):
                assert e.is_compound, f"{where}: {e.slug} isn't compound"
            picked.append(e)
    assert len(dropped) == sum(len(d.slots) for d in skeleton.days) - sum(
        len(d.slots) for d in plan.days)


@pytest.mark.parametrize("equipment, limitation", SWEEP,
                         ids=[f"{eq}-{lim or 'none'}" for eq, lim in SWEEP])
def test_every_combination_follows_the_rules(equipment, limitation):
    limitations = (limitation,) if limitation else ()
    for goal, experience, days, minutes in itertools.product(GOALS, EXPERIENCE, DAYS, MINUTES):
        profile = _profile(equipment, limitations, goal, experience, days, minutes)
        _check_plan(profile, _plan(profile))


def test_full_gym_never_drops_or_falls_back():
    for goal, experience, days, minutes in itertools.product(GOALS, EXPERIENCE, DAYS, MINUTES):
        plan = _plan(_profile("full-gym", (), goal, experience, days, minutes))
        assert not _reasons(plan, "dropped") and not _reasons(plan, "fallback")


# ---- picks -------------------------------------------------------------------

def test_main_lifts_prefer_the_barbell():
    lower = _day(_plan(_profile("home-gym", days=4)), "Lower A")
    assert [load_rank(s.exercise) for s in lower.slots[:2]] == [0, 0]
    assert _slugs(lower)[0] == "barbell-back-squat"
    full_body = _day(_plan(_profile("home-gym", experience="beginner", days=3)), "Full body A")
    assert _slugs(full_body)[:2] == ["barbell-back-squat", "barbell-bench-press"]


def test_no_barbell_means_goblet_squat():
    day = _day(_plan(_profile("dumbbells-only", experience="beginner", days=3)), "Full body A")
    assert _slugs(day)[0] == "goblet-squat"


def test_beginners_never_get_advanced_lifts():
    for goal, days, minutes in itertools.product(GOALS, DAYS, MINUTES):
        plan = _plan(_profile("full-gym", (), goal, "beginner", days, minutes))
        assert all(s.exercise.difficulty <= 2 for d in plan.days for s in d.slots)


@pytest.mark.parametrize("days, pairs", [
    (4, [("Upper A", "Upper B"), ("Lower A", "Lower B")]),
    (6, [("Push A", "Push B"), ("Pull A", "Pull B"), ("Legs A", "Legs B")]),
    (2, [("Full body A", "Full body B")]),
])
def test_matching_days_pick_different_exercises(days, pairs):
    """A and B days share an exercise only when the week asks for more of
    that pattern than the pool holds (a 90-minute week has six core slots;
    a beginner's full gym has five core moves)."""
    for goal, experience, minutes in itertools.product(GOALS, EXPERIENCE, MINUTES):
        profile = _profile("full-gym", (), goal, experience, days, minutes)
        plan = _plan(profile)
        week = [s.exercise.pattern for d in plan.days for s in d.slots]
        for a, b in pairs:
            for slug in set(_slugs(_day(plan, a))) & set(_slugs(_day(plan, b))):
                pattern = BY_SLUG[slug].pattern
                pool = sum(1 for e in LIBRARY if e.pattern == pattern and allowed(e, profile))
                assert week.count(pattern) > pool, (
                    f"{goal}/{experience}/{minutes}m: {a} and {b} share {slug}")


def test_upper_a_and_b_share_nothing_on_a_full_gym():
    plan = _plan(_profile("full-gym", (), "muscle", "intermediate", 4, 90))
    assert not set(_slugs(_day(plan, "Upper A"))) & set(_slugs(_day(plan, "Upper B")))


def test_repeats_only_when_a_pattern_runs_out():
    """Bodyweight has one push-up: Upper A and Upper B both get it."""
    plan = _plan(_profile("bodyweight", experience="beginner", days=4))
    assert "push-up" in _slugs(_day(plan, "Upper A")) and "push-up" in _slugs(_day(plan, "Upper B"))


def test_two_arms_slots_hit_different_muscles():
    plan = _plan(_profile("full-gym", goal="muscle", days=4, minutes=90))
    for name in ("Upper A", "Upper B"):
        arms = [s.exercise for s in _day(plan, name).slots if s.slot.pattern == "arms"]
        assert len(arms) == 2
        assert not set(arms[0].primary_muscles) & set(arms[1].primary_muscles), name


def test_custom_exercises_compete_and_keep_their_id():
    custom = Exercise(slug="u1-sandbag-squat", name="Sandbag Squat", pattern="squat",
                      primary_muscles=("quads",), difficulty=1, is_compound=True, id=901)
    profile = _profile("bodyweight", experience="beginner", days=4)
    only = [e for e in LIBRARY if e.slug != "bodyweight-squat"] + [custom]
    picked = [s.exercise for d in _plan(profile, only).days for s in d.slots]
    assert custom in picked and all(e.id == 901 for e in picked if e.slug == custom.slug)


def test_no_exercises_drops_everything():
    profile = _profile()
    plan = _plan(profile, [])
    assert all(not d.slots for d in plan.days)
    assert len(_reasons(plan, "dropped")) == sum(len(d.slots) for d in build_skeleton(profile).days)


# ---- the profile that has to fall back and drop ------------------------------

def test_bodyweight_with_a_bad_lower_back():
    """No pull-up bar, so no vertical pulls; the one horizontal pull without
    a barbell (prone Y-T-W) fills the first pull slot of each upper day, and
    the second has nowhere to go."""
    profile = _profile("bodyweight", ("lower-back",), "general", "beginner", 4, 60)
    plan = _plan(profile)
    assert _slugs(_day(plan, "Upper A")) == ["push-up", "prone-ytw-raise", "pike-push-up",
                                             "jumping-jack"]
    assert _slugs(_day(plan, "Upper B")) == ["pike-push-up", "prone-ytw-raise", "push-up",
                                             "burpee"]
    assert _reasons(plan, "fallback") == [
        {"day": "Upper B", "position": 1, "pattern": "vertical-pull",
         "used": "horizontal-pull", "exercise": "prone-ytw-raise"}]
    assert _reasons(plan, "dropped") == [
        {"day": "Upper A", "position": 3, "pattern": "vertical-pull",
         "tried": ["vertical-pull", "horizontal-pull"]},
        {"day": "Upper B", "position": 3, "pattern": "horizontal-pull",
         "tried": ["horizontal-pull", "vertical-pull"]}]
    assert not any("lower-back" in s.exercise.stresses for d in plan.days for s in d.slots)


def test_bad_knees_trade_squats_for_hinges_and_single_leg_rdls():
    plan = _plan(_profile("full-gym", ("knees",), days=4))
    lower = _day(plan, "Lower A")
    squat_slot = next(s for s in lower.slots if s.slot.pattern == "squat")
    assert squat_slot.exercise.slug == "single-leg-romanian-deadlift"
    assert {"day": "Lower A", "position": 0, "pattern": "squat", "used": "single-leg",
            "exercise": "single-leg-romanian-deadlift"} in _reasons(plan, "fallback")
    assert any(r["day"] == "Lower A" and r["pattern"] == "single-leg"
               for r in _reasons(plan, "dropped"))


def test_bad_shoulders_move_overhead_slots_to_horizontal_pushes():
    plan = _plan(_profile("full-gym", ("shoulders",), days=4))
    assert {r["pattern"] for r in _reasons(plan, "fallback")} >= {"vertical-push"}
    assert not any("shoulders" in s.exercise.stresses for d in plan.days for s in d.slots)


# ---- determinism ---------------------------------------------------------------

def test_plan_seed_is_stable_and_order_free():
    profile = _profile()
    assert plan_seed(1, profile) == plan_seed(1, profile)
    assert plan_seed(1, profile) == plan_seed(1, replace(profile, equipment=profile.equipment[::-1]))
    assert plan_seed(1, profile) == 10376746953356618620
    assert plan_seed(2, profile) != plan_seed(1, profile)
    for change in ({"goal": "muscle"}, {"experience": "beginner"}, {"days_per_week": 3},
                   {"minutes_per_session": 45}, {"equipment": ("dumbbells",)},
                   {"limitations": ("knees",)}):
        assert plan_seed(1, replace(profile, **change)) != plan_seed(1, profile), change


def test_same_inputs_same_plan_in_any_order():
    profile = _profile(goal="muscle", days=6, minutes=90)
    plan = _plan(profile)
    shuffled = LIBRARY[:]
    random.Random(5).shuffle(shuffled)
    assert _plan(profile, shuffled) == plan
    assert _plan(profile, list(reversed(LIBRARY))) == plan


def test_the_seed_decides_ties():
    profile = _profile(goal="muscle", days=6, minutes=90)
    skeleton = build_skeleton(profile)
    plans = {tuple(tuple(_slugs(d)) for d in fill_slots(skeleton, profile, LIBRARY, seed).days)
             for seed in range(20)}
    assert len(plans) > 1


# Written out once from the rules (and checked by hand) so a change to any
# fill table, or to how ties are broken, shows up as a diff here.
GOLDEN = {
    "Upper A": ["barbell-bench-press", "inverted-row", "overhead-press", "pull-up", "barbell-curl"],
    "Lower A": ["barbell-back-squat", "barbell-hip-thrust", "dumbbell-walking-lunge",
                "standing-calf-raise", "hanging-knee-raise"],
    "Upper B": ["dumbbell-shoulder-press", "assisted-pull-up", "cable-chest-fly",
                "chest-supported-dumbbell-row", "hammer-curl"],
    "Lower B": ["conventional-deadlift", "front-squat", "bulgarian-split-squat", "side-plank",
                "single-leg-dumbbell-calf-raise"],
}


def test_golden_plan():
    plan = _plan(_profile("full-gym", (), "strength", "intermediate", 4, 60))
    assert {d.name: _slugs(d) for d in plan.days} == GOLDEN


def test_plan_carries_the_skeleton_and_is_json_safe():
    profile = _profile("bodyweight", ("lower-back",), "general", "beginner", 4, 60)
    skeleton = build_skeleton(profile)
    plan = _plan(profile)
    assert plan.split == skeleton.split and plan.rules_version == skeleton.rules_version
    assert plan.seed == plan_seed(1, profile)
    assert plan.reasons[:len(skeleton.reasons)] == skeleton.reasons
    assert _reasons(plan, "exercise-filter") == [
        {"equipment": [], "limitations": ["lower-back"], "difficulty_cap": 2}]
    assert json.loads(json.dumps(asdict(plan)))["days"][0]["slots"][0]["exercise"]["slug"] == "push-up"
