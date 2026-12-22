"""
Phase 5D1 regression: saving a plan.

programs.build_program(user) runs the 5B skeleton and 5C filler over the
user's saved answers and visible exercises, then stores a Program with one
ProgramDay per day and one ProgramSlot per filled slot, plus the answers,
rules version, seed, and reasons it was built from. One plan is active at
a time; building again abandons the old one and keeps its rows. No UI yet.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from conftest import sign_up
from test_phase_3c import _body
from test_phase_5a import _complete

ANSWERS = {"goal": "strength", "experience": "intermediate", "days_per_week": 4,
           "minutes_per_session": 60, "equipment_choice": "full-gym",
           "limitations": []}


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


def _user(email="alice@example.com"):
    from models import User
    return User.query.filter_by(email=email).one()


def _set_profile(user, **changes):
    """Save answers straight to the profile, resolved like the questionnaire does."""
    from extensions import db
    from models import TrainingProfile
    from planner.vocab import equipment_for
    answers = {**ANSWERS, **changes}
    profile = user.training_profile or TrainingProfile(user_id=user.id)
    for key, value in answers.items():
        setattr(profile, key, value)
    profile.equipment = equipment_for(answers["equipment_choice"], answers.get("equipment", ()))
    db.session.add(profile)
    db.session.commit()
    return profile


def _custom(user, slug, pattern="squat", **fields):
    from extensions import db
    from models import Exercise
    row = Exercise(slug=f"u{user.id}-{slug}", name=slug.replace("-", " ").title(),
                   movement_pattern=pattern, primary_muscles=["quads"], secondary_muscles=[],
                   equipment=fields.pop("equipment", []), stresses=[], difficulty=1,
                   is_compound=True, is_custom=True, owner_user_id=user.id, **fields)
    db.session.add(row)
    db.session.commit()
    return row


def _finish(program, day_index, when):
    from extensions import db
    from models import Workout
    w = Workout(user_id=program.user_id, program_day_id=program.days[day_index].id,
                started_at=when, finished_at=when + timedelta(minutes=50))
    db.session.add(w)
    db.session.commit()
    return w


def _slugs(program):
    return {d.name: [s.exercise.slug for s in d.slots] for d in program.days}


# ---- schema ----------------------------------------------------------------

def test_tables_and_added_column(app):
    from app import ADDED_COLUMNS
    from extensions import db
    assert ("workouts", "program_day_id", "INTEGER") in ADDED_COLUMNS
    assert ADDED_COLUMNS[-1] == ("workouts", "program_day_id", "INTEGER")
    with app.app_context():
        tables = db.metadata.tables
        assert {"programs", "program_days", "program_slots"} <= set(tables)
        assert {"inputs_snapshot", "rules_version", "seed", "reasons", "start_date",
                "weeks", "status", "name"} <= set(tables["programs"].c.keys())
        assert {"position", "exercise_id", "movement_pattern", "role", "sets", "rep_min",
                "rep_max", "rest_seconds", "progression_model", "target_weight",
                "target_unit"} <= set(tables["program_slots"].c.keys())


def test_added_column_reaches_an_old_database(tmp_path, monkeypatch):
    """A deployed database from before 5D1 gets workouts.program_day_id on boot."""
    import sqlite3
    path = tmp_path / "old.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE workouts (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
                " started_at DATETIME NOT NULL, finished_at DATETIME, notes TEXT)")
    con.commit()
    con.close()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    from app import create_app
    create_app()
    con = sqlite3.connect(path)
    assert "program_day_id" in [r[1] for r in con.execute("PRAGMA table_info(workouts)")]
    con.close()


# ---- building ----------------------------------------------------------------

def test_build_saves_the_planners_plan_slot_for_slot(app, alice):
    from models import PROGRAM_ACTIVE
    from programs import build_program, plan_for
    with app.app_context():
        user = _user()
        _set_profile(user)
        plan = plan_for(user)
        program = build_program(user, today=date(2026, 12, 21))
        assert program.status == PROGRAM_ACTIVE and program.is_active
        assert program.name == plan.split == "Upper/Lower × 2"
        assert program.weeks == 8 and program.start_date == date(2026, 12, 21)
        assert program.rules_version == plan.rules_version and program.seed == str(plan.seed)
        assert [(d.position, d.name) for d in program.days] == \
            [(d.position, d.name) for d in plan.days]
        for saved, planned in zip(program.days, plan.days):
            assert len(saved.slots) == len(planned.slots)
            for row, fs in zip(saved.slots, planned.slots):
                assert row.exercise_id == fs.exercise.id
                assert row.exercise.slug == fs.exercise.slug
                assert (row.position, row.movement_pattern, row.role, row.sets, row.rep_min,
                        row.rep_max, row.rest_seconds, row.progression_model) == (
                    fs.slot.position, fs.slot.pattern, fs.slot.role, fs.slot.sets,
                    fs.slot.rep_min, fs.slot.rep_max, fs.slot.rest_seconds,
                    fs.slot.progression)
                assert row.target_weight is None and row.target_unit is None


def test_saved_plan_matches_the_5c_golden_plan(app, alice):
    """Same answers as 5C's golden plan, through the database this time."""
    from programs import build_program
    from test_phase_5c import GOLDEN
    with app.app_context():
        user = _user()
        _set_profile(user)
        assert _slugs(build_program(user)) == GOLDEN


def test_inputs_and_reasons_round_trip(app, alice):
    from extensions import db
    from models import Program
    from programs import build_program, plan_for
    with app.app_context():
        user = _user()
        _set_profile(user, equipment_choice="bodyweight", limitations=["lower-back"],
                     goal="general", experience="beginner")
        expected = [{"code": r.code, "facts": dict(r.facts)} for r in plan_for(user).reasons]
        program_id = build_program(user).id
        db.session.expunge_all()
        program = db.session.get(Program, program_id)
        assert program.inputs_snapshot == {
            "goal": "general", "experience": "beginner", "days_per_week": 4,
            "minutes_per_session": 60, "equipment_choice": "bodyweight", "equipment": [],
            "limitations": ["lower-back"]}
        assert program.reasons == expected
        codes = [r["code"] for r in program.reasons]
        assert {"split", "volume", "exercise-filter", "fallback", "dropped"} <= set(codes)


def test_dropped_slots_get_no_row(app, alice):
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user, equipment_choice="bodyweight", limitations=["lower-back"],
                     goal="general", experience="beginner")
        program = build_program(user)
        upper_a = program.days[0]
        assert upper_a.name == "Upper A"
        assert [s.position for s in upper_a.slots] == [0, 1, 2, 4]
        dropped = [r["facts"] for r in program.reasons if r["code"] == "dropped"]
        assert {"day": "Upper A", "position": 3, "pattern": "vertical-pull",
                "tried": ["vertical-pull", "horizontal-pull"]} in dropped


def test_fallback_slot_keeps_its_own_pattern(app, alice):
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user, equipment_choice="bodyweight", limitations=["lower-back"],
                     goal="general", experience="beginner")
        upper_b = build_program(user).days[2]
        row = next(s for s in upper_b.slots if s.position == 1)
        assert row.movement_pattern == "vertical-pull"
        assert row.exercise.movement_pattern == "horizontal-pull"


def test_rebuilding_the_same_answers_gives_the_same_exercises(app, alice):
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user, goal="muscle", days_per_week=6, minutes_per_session=90)
        first = _slugs(build_program(user))
        assert _slugs(build_program(user)) == first


def test_needs_answers(app, alice):
    from programs import build_program
    with app.app_context():
        with pytest.raises(ValueError):
            build_program(_user())


def test_answers_from_the_questionnaire_work(app, alice):
    """5A's own forms, not a hand-made profile."""
    from programs import build_program
    _complete(alice)  # muscle, beginner, 4 days, 60 min, dumbbells, lower back + knees
    with app.app_context():
        program = build_program(_user())
        assert program.inputs_snapshot["equipment"] == ["dumbbells"]
        assert program.inputs_snapshot["limitations"] == ["knees", "lower-back"]
        for day in program.days:
            for row in day.slots:
                assert set(row.exercise.equipment) <= {"dumbbells"}
                assert not {"lower-back", "knees"} & set(row.exercise.stresses)


# ---- which exercises count ---------------------------------------------------

def test_custom_exercises_compete_but_archived_and_others_dont(app, two_clients):
    from extensions import db
    from programs import build_program, candidate_exercises
    a, b = two_clients
    sign_up(a, "alice@example.com", "Alice")
    sign_up(b, "bob@example.com", "Bob")
    with app.app_context():
        alice_user, bob_user = _user(), _user("bob@example.com")
        mine = _custom(alice_user, "sandbag-squat")
        archived = _custom(alice_user, "old-squat", archived_at=datetime.utcnow())
        bobs = _custom(bob_user, "bob-squat")
        slugs = {e.slug for e in candidate_exercises(alice_user)}
        assert mine.slug in slugs and archived.slug not in slugs and bobs.slug not in slugs
        assert next(e for e in candidate_exercises(alice_user) if e.slug == mine.slug).id == mine.id

        # Bodyweight squats: only the library's and Alice's sandbag squat fit.
        _set_profile(alice_user, equipment_choice="bodyweight", days_per_week=2,
                     experience="beginner")
        used = {s.exercise.slug for d in build_program(alice_user).days for s in d.slots}
        assert archived.slug not in used and bobs.slug not in used


def test_a_custom_exercise_in_a_plan_is_archived_not_deleted(app, alice):
    from models import Exercise
    from programs import build_program
    with app.app_context():
        user = _user()
        squat = _custom(user, "sandbag-squat")
        # Bad knees rule out the library's bodyweight squat, so the custom
        # one (no stresses) is the only squat left.
        _set_profile(user, equipment_choice="bodyweight", experience="beginner",
                     days_per_week=3, limitations=["knees"])
        program = build_program(user)
        assert squat.id in {s.exercise_id for d in program.days for s in d.slots}
        slug = squat.slug
    resp = alice.get(f"/exercises/{slug}")
    assert "It's in a plan you built, so it'll be archived instead of deleted" in _body(resp)
    resp = alice.post(f"/exercises/{slug}/delete", follow_redirects=True)
    assert "your past workouts, templates, and plans keep it." in _body(resp)
    with app.app_context():
        assert Exercise.query.filter_by(slug=slug).one().is_archived


# ---- one active plan -----------------------------------------------------------

def test_rebuilding_abandons_the_old_plan_and_keeps_its_rows(app, alice):
    from extensions import db
    from models import PROGRAM_ABANDONED, Program, ProgramSlot
    from programs import active_program, build_program
    with app.app_context():
        user = _user()
        _set_profile(user)
        old = build_program(user)
        old_slot_ids = [s.id for d in old.days for s in d.slots]
        done = _finish(old, 0, datetime(2026, 12, 21, 17))
        _set_profile(user, days_per_week=3)
        new = build_program(user)
        assert active_program(user) == new and new.name == "Upper/Lower/Full"
        assert db.session.get(Program, old.id).status == PROGRAM_ABANDONED
        assert [s.id for s in ProgramSlot.query.filter(ProgramSlot.id.in_(old_slot_ids))] == \
            old_slot_ids
        assert done.program_day.program == old
        assert user.programs.count() == 2


def test_database_refuses_two_active_plans(app, alice):
    from extensions import db
    from models import Program
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user)
        first = build_program(user)
        db.session.add(Program(user_id=user.id, name="Dupe", inputs_snapshot={},
                               rules_version=1, seed="1", reasons=[],
                               start_date=date.today()))
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
        assert Program.query.filter_by(user_id=user.id).all() == [first]


def test_plans_are_per_user(app, two_clients):
    from programs import active_program, build_program
    a, b = two_clients
    sign_up(a, "alice@example.com", "Alice")
    sign_up(b, "bob@example.com", "Bob")
    with app.app_context():
        alice_user, bob_user = _user(), _user("bob@example.com")
        _set_profile(alice_user)
        _set_profile(bob_user)
        mine = build_program(alice_user)
        theirs = build_program(bob_user)
        assert active_program(alice_user) == mine and active_program(bob_user) == theirs
        assert mine.seed != theirs.seed


# ---- next day and week number --------------------------------------------------

def test_next_day_follows_the_rotation(app, alice):
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user)
        program = build_program(user)
        names = [d.name for d in program.days]
        assert program.next_day().name == names[0]
        start = datetime(2026, 12, 21, 17)
        _finish(program, 0, start)
        assert program.next_day().name == names[1]
        _finish(program, 1, start + timedelta(days=1))
        _finish(program, 2, start + timedelta(days=4))  # a missed day just waits
        assert program.next_day().name == names[3]
        _finish(program, 3, start + timedelta(days=5))
        assert program.next_day().name == names[0], "wraps around"


def test_next_day_ignores_open_and_other_plans_workouts(app, alice):
    from extensions import db
    from models import Workout
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user)
        old = build_program(user)
        _finish(old, 2, datetime(2026, 12, 20, 17))
        new = build_program(user)
        db.session.add(Workout(user_id=user.id, program_day_id=new.days[0].id,
                               started_at=datetime(2026, 12, 21, 17)))
        db.session.add(Workout(user_id=user.id, started_at=datetime(2026, 12, 21, 9),
                               finished_at=datetime(2026, 12, 21, 10)))
        db.session.commit()
        assert new.next_day() == new.days[0]
        assert new.week_number() == 1


def test_week_number(app, alice):
    from programs import build_program
    with app.app_context():
        user = _user()
        _set_profile(user)  # 4 days a week
        program = build_program(user)
        start = datetime(2026, 12, 21, 17)
        assert program.week_number() == 1
        for i in range(3):
            _finish(program, i % 4, start + timedelta(days=i))
        assert program.week_number() == 1
        _finish(program, 3, start + timedelta(days=3))
        assert program.week_number() == 2, "four finished sessions is a week"
        for i in range(4, 40):
            _finish(program, i % 4, start + timedelta(days=i))
        assert program.week_number() == 8, "never past the plan's length"
