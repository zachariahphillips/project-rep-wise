"""
Phase 5C: skeleton + exercises → plan. Each slot gets one exercise from the
records passed in (the library plus the user's custom ones); nothing here
reads the database. PLAN.md "Plan builder rules" §5 describes the rules in
words. Every table here is part of RULES_VERSION.

Picking a slot's exercise:
1. Hard filters: every piece of equipment available, none of the user's
   limitations among its stresses, difficulty within the experience cap,
   and not already in that day.
2. Nothing left → the same filters on FALLBACK[pattern]; still nothing →
   the slot is dropped with a "dropped" reason.
3. Preferences, in order: compound for main lifts; fewest picks so far
   this week, which is what makes Upper A and Upper B differ; no primary
   muscle shared with an exercise already picked for that pattern that day
   (two arms slots get a curl and a triceps move); and for main lifts the
   most loadable equipment (LOAD_RANK), so a barbell beats a goblet squat
   when you have one.
4. A tie is broken by a choice seeded from the plan seed, the day, and the
   slot, over candidates sorted by slug.
"""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence

from planner.types import (MAIN, Exercise, FilledDay, FilledSlot, Plan, Profile, Reason,
                           Skeleton, Slot)

DIFFICULTY_CAP = {"beginner": 2, "intermediate": 3, "advanced": 3}

# The closest pattern to try when a slot has no candidate. One step only:
# a fallback never falls back again.
FALLBACK: Dict[str, str] = {
    "squat": "single-leg",
    "single-leg": "squat",
    "hinge": "single-leg",
    "horizontal-push": "vertical-push",
    "vertical-push": "horizontal-push",
    "horizontal-pull": "vertical-pull",
    "vertical-pull": "horizontal-pull",
    "arms": "horizontal-pull",
    "core": "conditioning",
    "calves": "single-leg",
    "conditioning": "core",
}


# Main lifts: lower loads heavier and progresses longer. An exercise ranks by
# its best piece of equipment; bodyweight (and bars and stations) rank last.
LOAD_RANK = {"barbell": 0, "dumbbells": 1, "kettlebell": 1, "machine": 2, "cable": 2}
BODYWEIGHT_RANK = 3


def load_rank(exercise: Exercise) -> int:
    return min((LOAD_RANK.get(e, BODYWEIGHT_RANK) for e in exercise.equipment),
               default=BODYWEIGHT_RANK)


def plan_seed(user_id: int, profile: Profile) -> int:
    """The same user with the same answers always gets the same seed, so
    rebuilding an unchanged profile gives the same plan."""
    key = "|".join([str(user_id), profile.goal, profile.experience,
                    str(profile.days_per_week), str(profile.minutes_per_session),
                    ",".join(sorted(profile.equipment)), ",".join(sorted(profile.limitations))])
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big")


def allowed(exercise: Exercise, profile: Profile) -> bool:
    """The filters that don't depend on the day: equipment, limitations,
    and difficulty. 5F's swap list uses the same test."""
    return (set(exercise.equipment) <= set(profile.equipment)
            and not set(exercise.stresses) & set(profile.limitations)
            and exercise.difficulty <= DIFFICULTY_CAP[profile.experience])


def _narrow(candidates: List[Exercise], keep) -> List[Exercise]:
    """A preference: keep the matching candidates, unless none match."""
    kept = [e for e in candidates if keep(e)]
    return kept or candidates


def _pick(slot: Slot, candidates: List[Exercise], picked_today: Sequence[Exercise],
          week_counts: Counter, rng: random.Random) -> Exercise:
    if slot.role == MAIN:
        candidates = _narrow(candidates, lambda e: e.is_compound)
    fewest = min(week_counts[e.slug] for e in candidates)
    candidates = [e for e in candidates if week_counts[e.slug] == fewest]
    same_pattern = [e for e in picked_today if e.pattern == candidates[0].pattern]
    used_muscles = {m for e in same_pattern for m in e.primary_muscles}
    candidates = _narrow(candidates, lambda e: not set(e.primary_muscles) & used_muscles)
    if slot.role == MAIN:
        best = min(load_rank(e) for e in candidates)
        candidates = [e for e in candidates if load_rank(e) == best]
    return rng.choice(sorted(candidates, key=lambda e: e.slug))


def fill_slots(skeleton: Skeleton, profile: Profile, exercises: Iterable[Exercise],
               seed: int) -> Plan:
    by_pattern: Dict[str, List[Exercise]] = {}
    for exercise in sorted(exercises, key=lambda e: e.slug):
        if allowed(exercise, profile):
            by_pattern.setdefault(exercise.pattern, []).append(exercise)

    reasons: List[Reason] = list(skeleton.reasons)
    reasons.append(Reason("exercise-filter", {
        "equipment": sorted(profile.equipment), "limitations": sorted(profile.limitations),
        "difficulty_cap": DIFFICULTY_CAP[profile.experience]}))
    week_counts: Counter = Counter()
    days = []
    for day in skeleton.days:
        picked: List[Exercise] = []
        filled = []
        for slot in day.slots:
            choice: Optional[Exercise] = None
            for pattern in (slot.pattern, FALLBACK[slot.pattern]):
                candidates = [e for e in by_pattern.get(pattern, ()) if e not in picked]
                if candidates:
                    rng = random.Random(f"{seed}:{day.position}:{slot.position}")
                    choice = _pick(slot, candidates, picked, week_counts, rng)
                    break
            facts = {"day": day.name, "position": slot.position, "pattern": slot.pattern}
            if choice is None:
                reasons.append(Reason("dropped", {
                    **facts, "tried": [slot.pattern, FALLBACK[slot.pattern]]}))
                continue
            if choice.pattern != slot.pattern:
                reasons.append(Reason("fallback", {
                    **facts, "used": choice.pattern, "exercise": choice.slug}))
            picked.append(choice)
            week_counts[choice.slug] += 1
            filled.append(FilledSlot(slot=slot, exercise=choice))
        days.append(FilledDay(position=day.position, name=day.name, slots=tuple(filled)))
    return Plan(split=skeleton.split, days=tuple(days), reasons=tuple(reasons),
                rules_version=skeleton.rules_version, seed=seed)
