"""
Phase 5B: profile → plan skeleton (days of movement-pattern slots with
targets, no exercises yet). Every rule is a table below; PLAN.md "Plan
builder rules" describes them in words. Bump RULES_VERSION whenever a table
changes what a profile produces.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from planner.types import ACCESSORY, DOUBLE, LINEAR, MAIN, Day, Profile, Reason, Skeleton, Slot

RULES_VERSION = 1

# The first slots of each day carry main-lift volume; the rest are accessories.
MAIN_SLOTS_PER_DAY = 2

# Each day is an ordered pattern list, trimmed to the session's slot count,
# so the most important patterns survive a short session.
DAY_TEMPLATES: Dict[str, Tuple[str, ...]] = {
    "Full body A": ("squat", "horizontal-push", "vertical-pull", "hinge",
                    "arms", "core", "calves", "single-leg"),
    "Full body B": ("hinge", "vertical-push", "horizontal-pull", "single-leg",
                    "arms", "core", "calves", "squat"),
    "Full body C": ("single-leg", "horizontal-push", "horizontal-pull", "hinge",
                    "vertical-push", "arms", "core", "calves"),
    "Full body": ("squat", "horizontal-push", "horizontal-pull", "hinge",
                  "vertical-push", "arms", "core", "calves"),
    "Upper A": ("horizontal-push", "horizontal-pull", "vertical-push", "vertical-pull",
                "arms", "arms", "core", "horizontal-push"),
    "Upper B": ("vertical-push", "vertical-pull", "horizontal-push", "horizontal-pull",
                "arms", "arms", "core", "vertical-pull"),
    "Lower A": ("squat", "hinge", "single-leg", "calves", "core", "single-leg", "hinge", "core"),
    "Lower B": ("hinge", "squat", "single-leg", "core", "calves", "single-leg", "squat", "core"),
    "Push A": ("horizontal-push", "vertical-push", "horizontal-push", "vertical-push",
               "arms", "core", "arms"),
    "Push B": ("vertical-push", "horizontal-push", "vertical-push", "horizontal-push",
               "arms", "core", "arms"),
    "Pull A": ("vertical-pull", "horizontal-pull", "horizontal-pull", "vertical-pull",
               "arms", "core", "arms"),
    "Pull B": ("horizontal-pull", "vertical-pull", "vertical-pull", "horizontal-pull",
               "arms", "core", "arms"),
    "Legs A": ("squat", "hinge", "single-leg", "calves", "core", "single-leg", "calves"),
    "Legs B": ("hinge", "squat", "single-leg", "core", "calves", "single-leg", "core"),
}

# Rule 1: days per week → (split name, day names). Three days splits by
# experience; everything else is fixed.
SPLITS = {
    2: ("Full body A/B", ("Full body A", "Full body B")),
    3: ("Full body A/B/C", ("Full body A", "Full body B", "Full body C")),
    4: ("Upper/Lower × 2", ("Upper A", "Lower A", "Upper B", "Lower B")),
    5: ("Upper/Lower + Push/Pull/Legs", ("Upper A", "Lower A", "Push A", "Pull A", "Legs A")),
    6: ("Push/Pull/Legs × 2", ("Push A", "Pull A", "Legs A", "Push B", "Pull B", "Legs B")),
}
THREE_DAY_PAST_BEGINNER = ("Upper/Lower/Full", ("Upper A", "Lower A", "Full body"))

# Rule 2: goal → volume. Sets are (beginner, everyone else); rest in seconds.
VOLUME = {
    "strength": {MAIN: {"sets": (3, 5), "reps": (3, 6), "rest": 180},
                 ACCESSORY: {"sets": (3, 3), "reps": (8, 10), "rest": 120}},
    "muscle": {MAIN: {"sets": (3, 4), "reps": (6, 10), "rest": 120},
               ACCESSORY: {"sets": (3, 3), "reps": (10, 15), "rest": 60}},
    "general": {MAIN: {"sets": (3, 3), "reps": (8, 12), "rest": 90},
                ACCESSORY: {"sets": (2, 3), "reps": (12, 15), "rest": 60}},
    "endurance": {MAIN: {"sets": (2, 3), "reps": (12, 15), "rest": 60},
                  ACCESSORY: {"sets": (2, 2), "reps": (15, 20), "rest": 30}},
}

# Rule 3: experience → progression. Advanced is treated as intermediate in
# v1. Beginners progress main lifts linearly; accessories use the rep range.
PROGRESSION = {
    "beginner": {MAIN: LINEAR, ACCESSORY: DOUBLE},
    "intermediate": {MAIN: DOUBLE, ACCESSORY: DOUBLE},
    "advanced": {MAIN: DOUBLE, ACCESSORY: DOUBLE},
}

# Rule 4: minutes → exercises per session (low, high). The muscle goal gets
# the high end ("more accessory slots"); every other goal the low end.
SLOT_COUNTS = {30: (3, 4), 45: (4, 5), 60: (5, 6), 90: (6, 8)}
HIGH_SLOT_GOALS = {"muscle"}

# Fat loss / general: the last slot of a day with at least this many slots
# becomes a conditioning finisher.
FINISHER_GOALS = {"general"}
FINISHER_MIN_SLOTS = 4
FINISHER_PATTERN = "conditioning"


def split_for(profile: Profile) -> Tuple[str, Tuple[str, ...]]:
    if profile.days_per_week == 3 and profile.experience != "beginner":
        return THREE_DAY_PAST_BEGINNER
    return SPLITS[profile.days_per_week]


def slot_count_for(profile: Profile) -> int:
    low, high = SLOT_COUNTS[profile.minutes_per_session]
    return high if profile.goal in HIGH_SLOT_GOALS else low


def _slot(position: int, pattern: str, profile: Profile) -> Slot:
    role = MAIN if position < MAIN_SLOTS_PER_DAY else ACCESSORY
    volume = VOLUME[profile.goal][role]
    beginner_sets, other_sets = volume["sets"]
    return Slot(
        position=position, pattern=pattern, role=role,
        sets=beginner_sets if profile.experience == "beginner" else other_sets,
        rep_min=volume["reps"][0], rep_max=volume["reps"][1],
        rest_seconds=volume["rest"],
        progression=PROGRESSION[profile.experience][role],
    )


def build_skeleton(profile: Profile) -> Skeleton:
    split, day_names = split_for(profile)
    wanted = slot_count_for(profile)
    reasons: List[Reason] = [
        Reason("split", {"days_per_week": profile.days_per_week,
                         "experience": profile.experience, "split": split}),
        Reason("volume", {"goal": profile.goal, "experience": profile.experience}),
        Reason("slot-count", {"minutes_per_session": profile.minutes_per_session,
                              "goal": profile.goal, "slots": wanted}),
        Reason("progression", {"experience": profile.experience}),
    ]
    finisher = profile.goal in FINISHER_GOALS and wanted >= FINISHER_MIN_SLOTS
    if finisher:
        reasons.append(Reason("finisher", {"goal": profile.goal}))

    days = []
    capped = []
    for day_position, name in enumerate(day_names):
        template = DAY_TEMPLATES[name]
        patterns = list(template[:wanted])
        if len(patterns) < wanted:
            capped.append(name)
        if finisher:
            patterns[-1] = FINISHER_PATTERN
        days.append(Day(position=day_position, name=name,
                        slots=tuple(_slot(i, p, profile) for i, p in enumerate(patterns))))
    if capped:
        reasons.append(Reason("slot-cap", {"days": capped, "slots": wanted}))
    return Skeleton(split=split, days=tuple(days), reasons=tuple(reasons),
                    rules_version=RULES_VERSION)
