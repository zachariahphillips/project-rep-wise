"""
Phase 5B regression: the plan skeleton.

build_skeleton(profile) turns questionnaire answers into training days of
movement-pattern slots with sets, reps, rest, and a progression model. No
exercises yet (5C). Expected values are written out from PLAN.md "Plan
builder rules" rather than read from planner tables, so a wrong table
fails here instead of agreeing with itself.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import asdict

import pytest

from planner.skeleton import RULES_VERSION, build_skeleton
from planner.types import Profile

GOALS = ("strength", "muscle", "general", "endurance")
EXPERIENCE = ("beginner", "intermediate", "advanced")
DAYS = (2, 3, 4, 5, 6)
MINUTES = (30, 45, 60, 90)

EXPECTED_SPLIT = {
    2: ("Full body A/B", ["Full body A", "Full body B"]),
    4: ("Upper/Lower × 2", ["Upper A", "Lower A", "Upper B", "Lower B"]),
    5: ("Upper/Lower + Push/Pull/Legs", ["Upper A", "Lower A", "Push A", "Pull A", "Legs A"]),
    6: ("Push/Pull/Legs × 2", ["Push A", "Pull A", "Legs A", "Push B", "Pull B", "Legs B"]),
}

# goal -> role -> (sets for beginner, sets otherwise, rep_min, rep_max, rest)
EXPECTED_VOLUME = {
    "strength": {"main": (3, 5, 3, 6, 180), "accessory": (3, 3, 8, 10, 120)},
    "muscle": {"main": (3, 4, 6, 10, 120), "accessory": (3, 3, 10, 15, 60)},
    "general": {"main": (3, 3, 8, 12, 90), "accessory": (2, 3, 12, 15, 60)},
    "endurance": {"main": (2, 3, 12, 15, 60), "accessory": (2, 2, 15, 20, 30)},
}

EXPECTED_SLOTS = {30: (3, 4), 45: (4, 5), 60: (5, 6), 90: (6, 8)}

MAIN_PATTERNS = {"squat", "hinge", "single-leg", "horizontal-push", "vertical-push",
                 "horizontal-pull", "vertical-pull"}

ALL_PROFILES = [Profile(goal=g, experience=e, days_per_week=d, minutes_per_session=m)
                for g, e, d, m in itertools.product(GOALS, EXPERIENCE, DAYS, MINUTES)]


def _id(p):
    return f"{p.goal}-{p.experience}-{p.days_per_week}d-{p.minutes_per_session}m"


def _expected_split(p):
    if p.days_per_week == 3:
        if p.experience == "beginner":
            return "Full body A/B/C", ["Full body A", "Full body B", "Full body C"]
        return "Upper/Lower/Full", ["Upper A", "Lower A", "Full body"]
    return EXPECTED_SPLIT[p.days_per_week]


def _expected_slot_count(p):
    low, high = EXPECTED_SLOTS[p.minutes_per_session]
    return high if p.goal == "muscle" else low


# ---- every combination -------------------------------------------------------

@pytest.mark.parametrize("profile", ALL_PROFILES, ids=_id)
def test_every_profile_gets_the_right_shape(profile):
    sk = build_skeleton(profile)
    split, names = _expected_split(profile)
    assert sk.split == split
    assert [d.name for d in sk.days] == names
    assert [d.position for d in sk.days] == list(range(len(names)))
    assert sk.rules_version == RULES_VERSION

    wanted = _expected_slot_count(profile)
    for day in sk.days:
        # Push/pull/legs days have seven patterns, so 8-slot days stop there.
        assert len(day.slots) == (min(wanted, 7) if day.name[:4] in ("Push", "Pull", "Legs")
                                  else wanted), day.name
        assert [s.position for s in day.slots] == list(range(len(day.slots)))

        for slot in day.slots:
            role = "main" if slot.position < 2 else "accessory"
            assert slot.role == role
            b_sets, o_sets, rmin, rmax, rest = EXPECTED_VOLUME[profile.goal][role]
            assert slot.sets == (b_sets if profile.experience == "beginner" else o_sets)
            assert (slot.rep_min, slot.rep_max, slot.rest_seconds) == (rmin, rmax, rest)
            assert slot.rep_min <= slot.rep_max
            expected_model = ("linear" if profile.experience == "beginner" and role == "main"
                              else "double")
            assert slot.progression == expected_model


@pytest.mark.parametrize("profile", ALL_PROFILES, ids=_id)
def test_main_lifts_are_compound_patterns(profile):
    for day in build_skeleton(profile).days:
        for slot in day.slots[:2]:
            assert slot.pattern in MAIN_PATTERNS, (day.name, slot.pattern)


# ---- specific rules ----------------------------------------------------------

def test_four_day_upper_and_lower_patterns_match_the_rules():
    sk = build_skeleton(Profile("muscle", "intermediate", 4, 60))
    upper, lower = sk.days[0], sk.days[1]
    assert [s.pattern for s in upper.slots][:5] == [
        "horizontal-push", "horizontal-pull", "vertical-push", "vertical-pull", "arms"]
    assert [s.pattern for s in lower.slots][:4] == ["squat", "hinge", "single-leg", "calves"]


def test_two_day_full_body_has_squat_or_hinge_push_and_pull():
    for day in build_skeleton(Profile("general", "beginner", 2, 30)).days:
        patterns = [s.pattern for s in day.slots]
        assert {"squat", "hinge"} & set(patterns)
        assert any(p.endswith("push") for p in patterns)
        assert any(p.endswith("pull") for p in patterns)


def test_short_sessions_keep_the_most_important_patterns():
    short = build_skeleton(Profile("strength", "intermediate", 4, 30))
    long = build_skeleton(Profile("strength", "intermediate", 4, 90))
    for s_day, l_day in zip(short.days, long.days):
        assert [s.pattern for s in s_day.slots] == [s.pattern for s in l_day.slots][:3]


def test_general_goal_ends_with_a_conditioning_finisher():
    sk = build_skeleton(Profile("general", "beginner", 3, 45))
    for day in sk.days:
        assert day.slots[-1].pattern == "conditioning"
        assert day.slots[-1].role == "accessory"
        assert sum(s.pattern == "conditioning" for s in day.slots) == 1
    assert "finisher" in {r.code for r in sk.reasons}


def test_finisher_only_for_general_goal():
    for goal in ("strength", "muscle", "endurance"):
        sk = build_skeleton(Profile(goal, "beginner", 3, 45))
        assert all(s.pattern != "conditioning" for d in sk.days for s in d.slots)
        assert "finisher" not in {r.code for r in sk.reasons}


def test_advanced_is_planned_like_intermediate():
    for days, minutes in itertools.product(DAYS, MINUTES):
        adv = build_skeleton(Profile("strength", "advanced", days, minutes))
        mid = build_skeleton(Profile("strength", "intermediate", days, minutes))
        assert adv.days == mid.days


def test_three_days_splits_by_experience():
    assert build_skeleton(Profile("muscle", "beginner", 3, 60)).split == "Full body A/B/C"
    assert build_skeleton(Profile("muscle", "intermediate", 3, 60)).split == "Upper/Lower/Full"


# ---- reasons and determinism -------------------------------------------------

def test_reasons_record_the_rules_that_fired():
    sk = build_skeleton(Profile("muscle", "beginner", 6, 90))
    by_code = {r.code: r.facts for r in sk.reasons}
    assert by_code["split"] == {"days_per_week": 6, "experience": "beginner",
                                "split": "Push/Pull/Legs × 2"}
    assert by_code["volume"] == {"goal": "muscle", "experience": "beginner"}
    assert by_code["slot-count"] == {"minutes_per_session": 90, "goal": "muscle", "slots": 8}
    assert by_code["progression"] == {"experience": "beginner"}
    assert by_code["slot-cap"] == {"days": ["Push A", "Pull A", "Legs A",
                                            "Push B", "Pull B", "Legs B"], "slots": 8}


def test_no_slot_cap_reason_when_every_day_fits():
    sk = build_skeleton(Profile("strength", "beginner", 6, 60))
    assert "slot-cap" not in {r.code for r in sk.reasons}


def test_skeleton_survives_a_json_round_trip():
    """5D stores reasons with each program; they must be plain values."""
    for profile in (Profile("general", "intermediate", 5, 90), Profile("muscle", "beginner", 6, 90)):
        for reason in build_skeleton(profile).reasons:
            assert json.loads(json.dumps(asdict(reason))) == asdict(reason), reason.code


def test_same_profile_same_skeleton():
    p = Profile("endurance", "intermediate", 4, 45)
    assert build_skeleton(p) == build_skeleton(Profile("endurance", "intermediate", 4, 45))


# ---- the profile -------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    {"goal": "bulk"}, {"experience": "pro"}, {"days_per_week": 7}, {"minutes_per_session": 20},
])
def test_profile_rejects_unknown_answers(kwargs):
    base = {"goal": "muscle", "experience": "beginner", "days_per_week": 3,
            "minutes_per_session": 45}
    with pytest.raises(ValueError):
        Profile(**{**base, **kwargs})


def test_profile_from_saved_answers():
    p = Profile.from_answers({"goal": "strength", "experience": "advanced",
                              "days_per_week": 4, "minutes_per_session": 60,
                              "equipment_choice": "custom",
                              "equipment": ["dumbbells"], "limitations": ["knees"]})
    assert p == Profile("strength", "advanced", 4, 60, ("dumbbells",), ("knees",))


def test_profile_from_a_saved_training_profile(app, client):
    """The 5A questionnaire's stored values build a Profile as-is."""
    from conftest import sign_up
    from test_phase_5a import _complete
    sign_up(client, "alice@example.com", "Alice")
    _complete(client)
    from app import _profile_answers
    from extensions import db
    from models import TrainingProfile
    with app.app_context():
        saved = db.session.query(TrainingProfile).one()
        sk = build_skeleton(Profile.from_answers(_profile_answers(saved)))
    assert sk.split == "Upper/Lower × 2"
