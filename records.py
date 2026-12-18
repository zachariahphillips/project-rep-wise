"""
Personal records (Phase 3C). Pure Python: no Flask or database imports.

Replays finished sessions in order, keeping running bests per exercise, and
reports which sessions beat them:

- **Heaviest**: more weight than any earlier set.
- **Est. 1RM**: a better Epley estimate, weight × (1 + reps / 30), from sets
  of at most MAX_E1RM_REPS reps (the formula drifts on high-rep sets).
- **Reps**: more reps than ever done at that weight *or heavier*, so 9 at
  50 lb doesn't count after 10 at 55 lb. A new heaviest set has nothing at
  or above it, so it's never also a rep PR.

Rep-progressed moves (push-ups, planks) only get rep PRs, with bodyweight
counted as zero added load. The first session of an exercise has nothing to
beat, so it sets no PRs. Ties aren't PRs. Weights are compared in pounds,
so switching units can't fake a PR; PRs are shown in the set's own unit.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Hashable, Iterable, List, Optional, Sequence, Tuple

LB_PER_KG = 2.2046226218
MAX_E1RM_REPS = 12
EPSILON = 1e-6

WEIGHT, E1RM, REPS = "weight", "e1rm", "reps"


@dataclass(frozen=True)
class LoggedSet:
    weight: Optional[float]
    unit: str
    reps: int


@dataclass(frozen=True)
class Session:
    """One exercise within one finished workout, all its sets together."""
    workout: Hashable
    exercise: Hashable
    rep_progressed: bool
    sets: Sequence[LoggedSet]


@dataclass(frozen=True)
class PR:
    kind: str
    value: float          # the weight, the estimate, or the rep count
    unit: str
    weight: Optional[float] = None   # REPS: the load it was done at
    rep_progressed: bool = False

    @property
    def label(self) -> str:
        if self.kind == WEIGHT:
            return f"Heaviest {_num(self.value)} {self.unit}"
        if self.kind == E1RM:
            return f"Est. 1RM {_num(self.value)} {self.unit}"
        if self.weight is None:
            load = "BW"
        else:
            load = f"{'+' if self.rep_progressed else ''}{_num(self.weight)} {self.unit}"
        return f"{int(self.value)} reps at {load}"


def _num(value: float) -> str:
    return f"{value:g}"


def to_lb(weight: float, unit: str) -> float:
    return weight * LB_PER_KG if unit == "kg" else weight


def volume(sets: Iterable[LoggedSet], unit: str) -> int:
    """Total load moved, weight × reps summed, in `unit`, to the nearest
    whole unit. Sets without a weight (bodyweight) add nothing; for
    rep-progressed exercises the weight is the added load."""
    total = 0.0
    for s in sets:
        if not s.weight or not s.reps:
            continue
        if s.unit == unit:
            total += s.weight * s.reps
        else:
            total += (s.weight * LB_PER_KG if unit == "lb" else s.weight / LB_PER_KG) * s.reps
    return int(math.floor(total + 0.5))


def epley(weight: float, reps: int) -> float:
    return weight if reps == 1 else weight * (1 + reps / 30)


def _round_estimate(value: float, unit: str) -> float:
    """Whole pounds, half kilos, halves rounded up (round() rounds them to
    even, so 61.25 kg would show as 61)."""
    step = 0.5 if unit == "kg" else 1.0
    return math.floor(value / step + 0.5) * step


@dataclass
class _Bests:
    history: List[Tuple[float, int]] = field(default_factory=list)  # (load_lb, reps)
    heaviest_lb: Optional[float] = None
    e1rm_lb: Optional[float] = None


def _load_lb(s: LoggedSet) -> float:
    return 0.0 if s.weight is None else to_lb(s.weight, s.unit)


def _session_prs(session: Session, bests: _Bests) -> List[PR]:
    prs: List[PR] = []
    sets = [s for s in session.sets if s.reps and s.reps > 0]
    if not sets or not bests.history:
        return prs

    if not session.rep_progressed:
        top = max(sets, key=_load_lb)
        if bests.heaviest_lb is not None and _load_lb(top) > bests.heaviest_lb + EPSILON:
            prs.append(PR(WEIGHT, top.weight, top.unit))
        estimable = [s for s in sets if s.reps <= MAX_E1RM_REPS]
        if estimable and bests.e1rm_lb is not None:
            best = max(estimable, key=lambda s: epley(_load_lb(s), s.reps))
            if epley(_load_lb(best), best.reps) > bests.e1rm_lb + EPSILON:
                prs.append(PR(E1RM, _round_estimate(epley(best.weight, best.reps), best.unit),
                              best.unit))

    rep_prs = []
    for s in sets:
        load = _load_lb(s)
        at_or_above = [r for l, r in bests.history if l >= load - EPSILON]
        if at_or_above and s.reps > max(at_or_above):
            rep_prs.append(s)
    if rep_prs:
        s = max(rep_prs, key=lambda s: (_load_lb(s), s.reps))
        prs.append(PR(REPS, s.reps, s.unit, weight=s.weight,
                      rep_progressed=session.rep_progressed))
    return prs


def _absorb(session: Session, bests: _Bests) -> None:
    for s in session.sets:
        if not s.reps or s.reps <= 0:
            continue
        load = _load_lb(s)
        bests.history.append((load, s.reps))
        if not session.rep_progressed:
            bests.heaviest_lb = load if bests.heaviest_lb is None else max(bests.heaviest_lb, load)
            if s.reps <= MAX_E1RM_REPS:
                e1 = epley(load, s.reps)
                bests.e1rm_lb = e1 if bests.e1rm_lb is None else max(bests.e1rm_lb, e1)


def find_prs(sessions: Iterable[Session]) -> Dict[Hashable, Dict[Hashable, List[PR]]]:
    """{workout: {exercise: [PR, ...]}} for sessions given oldest first.
    Sessions that set no PRs are left out."""
    bests: Dict[Hashable, _Bests] = {}
    found: Dict[Hashable, Dict[Hashable, List[PR]]] = {}
    for session in sessions:
        state = bests.setdefault(session.exercise, _Bests())
        prs = _session_prs(session, state)
        if prs:
            found.setdefault(session.workout, {})[session.exercise] = prs
        _absorb(session, state)
    return found
