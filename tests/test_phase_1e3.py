"""
Phase 1E3 regression: deleting or archiving custom exercises.

A custom exercise with no logged sets is deleted outright. One with logged
sets is archived instead (`archived_at`), because deleting it would rip sets
out of past workouts: it disappears from lists, the picker, and (later)
plans, but History keeps showing it and it can be restored. `archived_at` is
the first column added after a table shipped, so the startup ALTER TABLE
must upgrade an existing database in place and be safe to run every boot.
"""
from __future__ import annotations

import html
import sqlite3

import pytest

from conftest import sign_up

VALID = {
    "name": "Ring Dip",
    "movement_pattern": "vertical-push",
    "primary_muscles": ["chest"],
    "is_compound": "yes",
    "difficulty": "2",
    "progression": "reps",
}
SLUG = "u1-ring-dip"
DETAIL = f"/exercises/{SLUG}"
ROW = f'id="exercise-row-{SLUG}"'


def _body(resp) -> str:
    return " ".join(html.unescape(resp.get_data(as_text=True)).split())


def _create(c, **overrides):
    data = {**VALID, **overrides}
    return c.post("/exercises/new", data={k: v for k, v in data.items() if v is not None})


def _exercise(app, slug=SLUG):
    from models import Exercise
    with app.app_context():
        e = Exercise.query.filter_by(slug=slug).first()
        return None if e is None else (e.id, e.name, e.archived_at)


def _add_and_log(app, c, reps="8", weight="", finish=True, slug=SLUG):
    from extensions import db
    from models import Exercise, Workout
    with app.app_context():
        exercise_id = Exercise.query.filter_by(slug=slug).first().id
    url = c.post("/workouts/start").headers["Location"]
    c.post(url + "/exercises", data={"exercise_id": str(exercise_id)})
    with app.app_context():
        set_id = db.session.get(Workout, int(url.rsplit("/", 1)[1])).exercises[-1].sets[0].id
    c.post(f"{url}/sets/{set_id}", data={"weight": weight, "reps": reps})
    if finish:
        c.post(url + "/finish")
    return url


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    assert _create(client).status_code == 302
    return client


@pytest.fixture
def archived(app, alice):
    url = _add_and_log(app, alice)
    alice.post(DETAIL + "/delete")
    return url


class TestMigration:
    def test_adds_archived_at_to_an_existing_database(self, tmp_path, monkeypatch):
        """A database from before 1E3 gains the column on boot, keeping its rows."""
        if sqlite3.sqlite_version_info < (3, 35):
            pytest.skip("needs SQLite 3.35+ for DROP COLUMN to build the old schema")
        db_file = tmp_path / "old.sqlite3"
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
        monkeypatch.setenv("FLASK_SECRET_KEY", "test")
        from app import create_app
        create_app()
        con = sqlite3.connect(db_file)
        con.execute("ALTER TABLE exercises DROP COLUMN archived_at")
        count = con.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
        con.commit()
        con.close()

        create_app()
        create_app()  # idempotent: a second boot must not try to re-add it
        con = sqlite3.connect(db_file)
        columns = {row[1] for row in con.execute("PRAGMA table_info(exercises)")}
        assert "archived_at" in columns
        assert con.execute("SELECT COUNT(*) FROM exercises").fetchone()[0] == count
        con.close()

    def test_added_columns_exist_on_models(self):
        """Every ALTER entry must match a real model column, or a typo would
        add a column nothing reads."""
        from app import ADDED_COLUMNS
        from extensions import db
        tables = db.metadata.tables
        for table, column, _ in ADDED_COLUMNS:
            assert column in tables[table].c


class TestDelete:
    def test_unused_exercise_is_deleted(self, app, alice):
        resp = alice.post(DETAIL + "/delete")
        assert resp.headers["Location"] == "/exercises"
        assert _exercise(app) is None
        assert "Deleted Ring Dip." in _body(alice.get("/exercises"))

    def test_detail_offers_delete_with_confirm(self, alice):
        body = _body(alice.get(DETAIL))
        assert "Delete exercise" in body and "Archive exercise" not in body
        assert "Delete Ring Dip? This can\\u0027t be undone." in body  # tojson-escaped

    def test_blank_set_in_open_workout_doesnt_prevent_delete(self, app, alice):
        """Finish would drop an unlogged row anyway, so it goes with the exercise."""
        url = _add_and_log(app, alice, reps="", finish=False)
        alice.post(DETAIL + "/delete")
        assert _exercise(app) is None
        assert alice.get(url).status_code == 200
        assert "Ring Dip" not in _body(alice.get(url))

    def test_library_exercise_cannot_be_deleted(self, app, alice):
        assert alice.post("/exercises/push-up/delete").status_code == 404
        assert _exercise(app, "push-up") is not None

    def test_other_users_exercise_is_404(self, app, two_clients):
        a, b = two_clients
        sign_up(a, "a@example.com", "A")
        _create(a)
        sign_up(b, "b@example.com", "B")
        assert b.post(DETAIL + "/delete").status_code == 404
        assert b.post(DETAIL + "/restore").status_code == 404
        assert _exercise(app) is not None

    def test_no_delete_button_on_library_exercise(self, alice):
        assert 'id="delete-exercise"' not in alice.get("/exercises/push-up").get_data(as_text=True)

    def test_csrf_required(self, app, alice):
        alice.post(DETAIL + "/delete", data={"csrf_token": "bogus"})
        assert _exercise(app) is not None

    def test_get_does_not_delete(self, app, alice):
        assert alice.get(DETAIL + "/delete").status_code == 405
        assert _exercise(app) is not None

    def test_confirm_text_escapes_hostile_name(self, alice):
        """The name lands inside inline JS in an HTML attribute."""
        _create(alice, name='Bad"); alert(1); ("<b>')
        body = alice.get("/exercises/u1-bad-alert-1-b").get_data(as_text=True)
        onsubmit = body.split('id="delete-exercise"')[1].split(">")[0]
        assert "<b>" not in onsubmit and '");' not in onsubmit
        assert "\\u003cb\\u003e" in onsubmit


class TestArchive:
    def test_logged_sets_archive_instead(self, app, alice, archived):
        exercise_id, _, archived_at = _exercise(app)
        assert archived_at is not None
        assert "Archived Ring Dip." in _body(alice.get("/exercises"))

    def test_detail_explains_archive_before_you_tap(self, app, alice):
        _add_and_log(app, alice)
        body = _body(alice.get(DETAIL))
        assert "Archive exercise" in body and "Delete exercise" not in body
        assert "You've logged 1 set of this, so it'll be archived instead of deleted" in body

    def test_set_in_open_workout_counts(self, app, alice):
        """A logged set in an unfinished workout is still real data."""
        _add_and_log(app, alice, finish=False)
        alice.post(DETAIL + "/delete")
        assert _exercise(app)[2] is not None

    def test_unlogged_sets_dont_count(self, app, alice):
        """Weighted exercise, reps but no weight: Finish would drop it."""
        _create(alice, name="Landmine Press", progression="small")
        _add_and_log(app, alice, slug="u1-landmine-press", finish=False)
        alice.post("/exercises/u1-landmine-press/delete")
        assert _exercise(app, "u1-landmine-press") is None

    def test_history_keeps_it(self, app, alice, archived):
        workout_id = archived.rsplit("/", 1)[1]
        assert "Ring Dip" in _body(alice.get(f"/history/{workout_id}"))
        assert "Ring Dip" in _body(alice.get("/history"))

    def test_hidden_from_list_search_and_filters(self, alice, archived):
        for path in ("/exercises", "/exercises?q=ring", "/exercises?muscle=chest"):
            assert ROW not in alice.get(path).get_data(as_text=True)

    def test_hidden_from_picker_and_cannot_be_added(self, app, alice, archived):
        url = alice.post("/workouts/start").headers["Location"]
        assert ROW not in alice.get(url + "/add?q=ring").get_data(as_text=True)
        from models import Exercise
        with app.app_context():
            exercise_id = Exercise.query.filter_by(slug=SLUG).first().id
        assert alice.post(url + "/exercises", data={"exercise_id": str(exercise_id)}).status_code == 404

    def test_open_workout_keeps_it(self, app, alice):
        """Archiving mid-workout doesn't yank it from the screen or block Finish."""
        url = _add_and_log(app, alice, finish=False)
        alice.post(DETAIL + "/delete")
        assert "Ring Dip" in _body(alice.get(url))
        alice.post(url + "/finish")
        from extensions import db
        from models import Workout
        with app.app_context():
            assert db.session.get(Workout, int(url.rsplit("/", 1)[1])).set_count == 1

    def test_detail_page_shows_notice_and_restore(self, alice, archived):
        body = _body(alice.get(DETAIL))
        assert 'id="archived-notice"' in alice.get(DETAIL).get_data(as_text=True)
        assert "Archived.</span> It's hidden from your lists" in body and "Restore" in body
        assert 'id="delete-exercise"' not in alice.get(DETAIL).get_data(as_text=True)

    def test_archived_cannot_be_deleted_again(self, app, alice, archived):
        """There is no path from archived to gone; that would lose history."""
        assert alice.post(DETAIL + "/delete").status_code == 404
        assert _exercise(app) is not None

    def test_name_stays_taken_while_archived(self, app, alice, archived):
        resp = _create(alice, name="ring DIP")
        assert "You have an archived exercise called Ring Dip. Restore it instead." in _body(resp)

    def test_other_user_cannot_see_it(self, app, alice, archived, two_clients):
        _, b = two_clients
        sign_up(b, "b@example.com", "B")
        assert b.get(DETAIL).status_code == 404
        assert ROW not in b.get("/exercises/archived").get_data(as_text=True)


class TestArchivedList:
    def test_link_only_when_something_is_archived(self, alice):
        assert 'id="archived-link"' not in alice.get("/exercises").get_data(as_text=True)

    def test_link_and_list(self, alice, archived):
        assert "Archived exercises (1)" in _body(alice.get("/exercises"))
        body = alice.get("/exercises/archived").get_data(as_text=True)
        assert f'id="archived-row-{SLUG}"' in body and f'href="{DETAIL}"' in body

    def test_empty_state(self, alice):
        assert "Nothing archived." in _body(alice.get("/exercises/archived"))

    def test_htmx_list_has_no_archived_link(self, alice, archived):
        """The link lives outside the swap target, so search swaps don't touch it."""
        assert 'id="archived-link"' not in alice.get("/exercises?q=x", htmx=True).get_data(as_text=True)


class TestRestore:
    def test_restore_brings_it_back(self, app, alice, archived):
        resp = alice.post(DETAIL + "/restore")
        assert resp.headers["Location"] == DETAIL
        assert _exercise(app)[2] is None
        assert "Restored Ring Dip." in _body(alice.get(DETAIL))
        assert ROW in alice.get("/exercises?q=ring").get_data(as_text=True)
        assert 'id="archived-link"' not in alice.get("/exercises").get_data(as_text=True)

    def test_restored_exercise_archives_again_on_delete(self, app, alice, archived):
        alice.post(DETAIL + "/restore")
        alice.post(DETAIL + "/delete")
        assert _exercise(app)[2] is not None
