"""
Phase 5D1: build a plan from a user's questionnaire answers and save it.

The planner package does the thinking and stays pure; this module is the
seam: it turns rows into planner records, runs build_skeleton and
fill_slots, and turns the result back into Program rows.
"""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from extensions import db
from models import (PROGRAM_ABANDONED, PROGRAM_ACTIVE, Exercise, Program, ProgramDay,
                    ProgramSlot, TrainingProfile, User)
from planner.fill import fill_slots, plan_seed
from planner.skeleton import build_skeleton
from planner.types import Exercise as PlannerExercise
from planner.types import Plan, Profile

PLAN_WEEKS = 8

ANSWER_KEYS = ("goal", "experience", "days_per_week", "minutes_per_session",
               "equipment_choice", "equipment", "limitations")


def answers_of(profile: TrainingProfile) -> dict:
    """The questionnaire answers as plain values: what a plan was built from."""
    return {key: getattr(profile, key) for key in ANSWER_KEYS}


def candidate_exercises(user: User) -> List[PlannerExercise]:
    """The library plus the user's custom exercises, archived ones left out."""
    rows = (Exercise.query
            .filter(db.or_(Exercise.owner_user_id.is_(None), Exercise.owner_user_id == user.id))
            .filter(Exercise.archived_at.is_(None))
            .all())
    return [PlannerExercise.from_spec({
        "slug": e.slug, "name": e.name, "movement_pattern": e.movement_pattern,
        "equipment": e.equipment, "stresses": e.stresses,
        "primary_muscles": e.primary_muscles, "difficulty": e.difficulty,
        "is_compound": e.is_compound}, id=e.id) for e in rows]


def plan_for(user: User) -> Plan:
    """The planner's output for the user's saved answers, nothing saved."""
    if user.training_profile is None:
        raise ValueError(f"{user!r} has no training profile")
    profile = Profile.from_answers(answers_of(user.training_profile))
    return fill_slots(build_skeleton(profile), profile, candidate_exercises(user),
                      plan_seed(user.id, profile))


def _comparable(answers: dict) -> dict:
    return {key: sorted(value) if isinstance(value, list) else value
            for key, value in answers.items() if key in ANSWER_KEYS}


def answers_changed(program: Program, profile: TrainingProfile) -> bool:
    """True if the saved answers differ from the ones the plan was built from.
    List order doesn't count: the questionnaire may save the same set in a
    different order."""
    return _comparable(program.inputs_snapshot) != _comparable(answers_of(profile))


def active_program(user: User) -> Optional[Program]:
    return user.programs.filter_by(status=PROGRAM_ACTIVE).first()


def build_program(user: User, today: Optional[date] = None) -> Program:
    """Build and commit a new active plan, abandoning the current one in the
    same transaction. Abandoned plans keep their days and slots, so past
    workouts still point at real plan days."""
    plan = plan_for(user)
    current = active_program(user)
    if current is not None:
        current.status = PROGRAM_ABANDONED
        db.session.flush()  # free the one-active-plan index before the insert

    program = Program(
        user_id=user.id, name=plan.split, status=PROGRAM_ACTIVE,
        inputs_snapshot=answers_of(user.training_profile),
        rules_version=plan.rules_version, seed=str(plan.seed),
        reasons=[{"code": r.code, "facts": dict(r.facts)} for r in plan.reasons],
        start_date=today or date.today(), weeks=PLAN_WEEKS,
    )
    for day in plan.days:
        program.days.append(ProgramDay(position=day.position, name=day.name, slots=[
            ProgramSlot(position=fs.slot.position, exercise_id=fs.exercise.id,
                        movement_pattern=fs.slot.pattern, role=fs.slot.role,
                        sets=fs.slot.sets, rep_min=fs.slot.rep_min, rep_max=fs.slot.rep_max,
                        rest_seconds=fs.slot.rest_seconds,
                        progression_model=fs.slot.progression)
            for fs in day.slots]))
    db.session.add(program)
    db.session.commit()
    return program
