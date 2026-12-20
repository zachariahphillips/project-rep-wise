"""
Plain data the planner reads and returns. Frozen so a generated plan can't
be edited by accident between building it and saving it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Tuple

from planner import vocab

MAIN = "main"
ACCESSORY = "accessory"
LINEAR = "linear"
DOUBLE = "double"


@dataclass(frozen=True)
class Profile:
    goal: str
    experience: str
    days_per_week: int
    minutes_per_session: int
    equipment: Tuple[str, ...] = ()
    limitations: Tuple[str, ...] = ()

    def __post_init__(self):
        problems = []
        if self.goal not in vocab.GOALS:
            problems.append(f"goal {self.goal!r}")
        if self.experience not in vocab.EXPERIENCE:
            problems.append(f"experience {self.experience!r}")
        if self.days_per_week not in vocab.DAYS_PER_WEEK:
            problems.append(f"days_per_week {self.days_per_week!r}")
        if self.minutes_per_session not in vocab.MINUTES_PER_SESSION:
            problems.append(f"minutes_per_session {self.minutes_per_session!r}")
        if problems:
            raise ValueError("Unknown " + ", ".join(problems))

    @classmethod
    def from_answers(cls, answers: Mapping) -> "Profile":
        """From TrainingProfile-shaped values (lists become tuples)."""
        return cls(goal=answers["goal"], experience=answers["experience"],
                   days_per_week=answers["days_per_week"],
                   minutes_per_session=answers["minutes_per_session"],
                   equipment=tuple(answers.get("equipment") or ()),
                   limitations=tuple(answers.get("limitations") or ()))


@dataclass(frozen=True)
class Slot:
    """One exercise's place in a day: a movement pattern plus its targets.
    5C picks the exercise."""
    position: int
    pattern: str
    role: str  # MAIN or ACCESSORY
    sets: int
    rep_min: int
    rep_max: int
    rest_seconds: int
    progression: str  # LINEAR or DOUBLE


@dataclass(frozen=True)
class Day:
    position: int
    name: str
    slots: Tuple[Slot, ...]


@dataclass(frozen=True)
class Reason:
    """A rule that fired, as data. 5F turns these into sentences; keep the
    facts plain values so they survive a JSON round trip."""
    code: str
    facts: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class Skeleton:
    split: str
    days: Tuple[Day, ...]
    reasons: Tuple[Reason, ...]
    rules_version: int


@dataclass(frozen=True)
class Exercise:
    """What the filler needs to know about one exercise: a library entry or
    a custom one. `id` is the database row, or None outside the app."""
    slug: str
    name: str
    pattern: str
    equipment: Tuple[str, ...] = ()
    stresses: Tuple[str, ...] = ()
    primary_muscles: Tuple[str, ...] = ()
    difficulty: int = 1
    is_compound: bool = False
    id: Optional[int] = None

    @classmethod
    def from_spec(cls, spec: Mapping, id: Optional[int] = None) -> "Exercise":
        """From an exercise_library entry or an Exercise row's values."""
        return cls(slug=spec["slug"], name=spec["name"], pattern=spec["movement_pattern"],
                   equipment=tuple(spec.get("equipment") or ()),
                   stresses=tuple(spec.get("stresses") or ()),
                   primary_muscles=tuple(spec.get("primary_muscles") or ()),
                   difficulty=spec["difficulty"], is_compound=spec["is_compound"], id=id)


@dataclass(frozen=True)
class FilledSlot:
    """A skeleton slot with its exercise. `exercise.pattern` differs from
    `slot.pattern` when the slot fell back to the closest pattern."""
    slot: Slot
    exercise: Exercise


@dataclass(frozen=True)
class FilledDay:
    position: int
    name: str
    slots: Tuple[FilledSlot, ...]


@dataclass(frozen=True)
class Plan:
    split: str
    days: Tuple[FilledDay, ...]
    reasons: Tuple[Reason, ...]
    rules_version: int
    seed: int
