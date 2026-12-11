"""
Phase 4C regression: build and edit templates by hand.

A template can start empty and get exercises from the workout picker
(search, filters, and "create your own" included). Each row's sets, rep
range, and rest autosave like set rows: 204 on success, the row re-rendered
with a message when rejected. Rows move up and down and can be removed.
Editing a template never changes workouts already started from it.
"""
from __future__ import annotations

import re

import pytest

from conftest import sign_up
from test_phase_4a import _body, _exercise_id, _log_workout, _save


def _rows(app, template_id):
    from extensions import db
    from models import Template
    with app.app_context():
        return [(r.exercise.slug, r.position, r.sets, r.rep_min, r.rep_max, r.rest_seconds)
                for r in db.session.get(Template, template_id).exercises]


def _row_ids(app, template_id):
    from extensions import db
    from models import Template
    with app.app_context():
        return [r.id for r in db.session.get(Template, template_id).exercises]


def _new(c, name="Upper A"):
    resp = c.post("/templates/new", data={"name": name})
    return int(re.search(r"/templates/(\d+)/add$", resp.headers["Location"]).group(1))


def _add(app, c, template_id, slug):
    return c.post(f"/templates/{template_id}/exercises",
                  data={"exercise_id": _exercise_id(app, slug)})


def _update(c, template_id, row_id, sets="3", rep_min="8", rep_max="12", rest="", **kwargs):
    return c.post(f"/templates/{template_id}/rows/{row_id}", htmx=True, data={
        "sets": sets, "rep_min": rep_min, "rep_max": rep_max, "rest_seconds": rest, **kwargs})


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def built(app, alice):
    """A hand-built template: goblet squat, push-up, Romanian deadlift."""
    template_id = _new(alice)
    for slug in ("goblet-squat", "push-up", "dumbbell-romanian-deadlift"):
        _add(app, alice, template_id, slug)
    return template_id


# ---- creating ---------------------------------------------------------------

def test_templates_page_offers_new(alice):
    body = _body(alice.get("/templates"))
    assert 'id="new-template" href="/templates/new"' in body
    assert 'build one from scratch' in body


def test_new_template_goes_straight_to_the_picker(app, alice):
    template_id = _new(alice, "  Pull day  ")
    assert _rows(app, template_id) == []
    from extensions import db
    from models import Template
    with app.app_context():
        assert db.session.get(Template, template_id).name == "Pull day"
    body = _body(alice.get(f"/templates/{template_id}/add"))
    assert "Add to Pull day" in body
    assert f'action="/templates/{template_id}/exercises"' in body
    assert f'href="/templates/{template_id}"' in body, "Cancel goes back to the template"


def test_new_template_name_rules_match_saving(app, alice):
    _new(alice, "Push day")
    assert "Give it a name." in _body(alice.post("/templates/new", data={"name": ""}))
    assert "You already have a template called PUSH DAY." in _body(
        alice.post("/templates/new", data={"name": "PUSH DAY"}))


def test_empty_template_page_has_no_start_button(app, alice):
    body = _body(alice.get(f"/templates/{_new(alice)}"))
    assert "No exercises yet." in body
    assert 'id="start-template"' not in body and 'id="start-blocked"' not in body


def test_picker_search_and_filters_work_for_templates(app, alice):
    template_id = _new(alice)
    resp = alice.get(f"/templates/{template_id}/add?q=goblet", htmx=True)
    body = _body(resp)
    assert body.startswith('<div id="exercise-list">')
    assert "Goblet Squat" in body and "Push-Up" not in body
    assert f'action="/templates/{template_id}/exercises"' in body


def test_adding_appends_a_default_row(app, alice, built):
    assert _rows(app, built) == [
        ("goblet-squat", 0, 3, 8, 12, None),
        ("push-up", 1, 3, 8, 12, None),
        ("dumbbell-romanian-deadlift", 2, 3, 8, 12, None),
    ]


def test_adding_redirects_to_the_new_row(app, alice):
    template_id = _new(alice)
    resp = _add(app, alice, template_id, "goblet-squat")
    assert resp.headers["Location"].endswith(
        f"/templates/{template_id}#template-row-{_row_ids(app, template_id)[0]}")


def test_archived_and_unknown_exercises_cant_be_added(app, alice):
    template_id = _new(alice)
    assert alice.post(f"/templates/{template_id}/exercises", data={}).status_code == 400
    assert alice.post(f"/templates/{template_id}/exercises",
                      data={"exercise_id": "99999"}).status_code == 404
    alice.post("/exercises/new", data={
        "name": "Landmine Press", "movement_pattern": "vertical-push",
        "primary_muscles": ["chest"], "is_compound": "yes", "difficulty": "2",
        "progression": "small"})
    from models import Exercise
    with app.app_context():
        slug = Exercise.query.filter_by(name="Landmine Press").one().slug
    _log_workout(app, alice, [(slug, [(45, 10)])])
    alice.post(f"/exercises/{slug}/delete")  # archived: it has logged sets
    assert _add(app, alice, template_id, slug).status_code == 404
    assert _rows(app, template_id) == []


def test_create_your_own_from_the_picker_adds_it(app, alice):
    template_id = _new(alice, "Custom day")
    body = _body(alice.get(f"/templates/{template_id}/add?q=Zercher"))
    create = re.search(r'id="create-exercise-empty" href="([^"]+)"', body).group(1)
    assert f"template_id={template_id}" in create
    form = _body(alice.get(create.replace("&amp;", "&")))
    assert "It'll be added to Custom day." in form
    resp = alice.post(f"/exercises/new?template_id={template_id}", data={
        "name": "Zercher Squat", "movement_pattern": "squat", "primary_muscles": ["quads"],
        "equipment": ["barbell"], "is_compound": "yes", "difficulty": "3",
        "progression": "small"}, follow_redirects=True)
    assert "Created Zercher Squat and added it to Custom day." in _body(resp)
    rows = _rows(app, template_id)
    assert len(rows) == 1 and rows[0][0].endswith("-zercher-squat")
    assert rows[0][2:] == (3, 8, 12, None)


def test_someone_elses_template_is_ignored_by_create_your_own(app, alice):
    template_id = _new(alice)
    alice.post("/logout")
    sign_up(alice, "mallory@example.com", "Mallory")
    resp = alice.post(f"/exercises/new?template_id={template_id}", data={
        "name": "Sneaky", "movement_pattern": "squat", "primary_muscles": ["quads"],
        "is_compound": "yes", "difficulty": "1", "progression": "reps"},
        follow_redirects=True)
    assert "Created Sneaky." in _body(resp)
    assert _rows(app, template_id) == []


# ---- editing rows -----------------------------------------------------------

def test_row_edit_saves_with_no_swap(app, alice, built):
    row_id = _row_ids(app, built)[0]
    resp = _update(alice, built, row_id, sets="4", rep_min="5", rep_max="5", rest="120")
    assert resp.status_code == 204 and resp.get_data() == b""
    assert _rows(app, built)[0] == ("goblet-squat", 0, 4, 5, 5, 120)


def test_rest_is_optional(app, alice, built):
    row_id = _row_ids(app, built)[0]
    _update(alice, built, row_id, rest="90")
    _update(alice, built, row_id, rest="")
    assert _rows(app, built)[0][5] is None


@pytest.mark.parametrize("fields, message", [
    ({"sets": "0"}, "Sets must be 1 to 10."),
    ({"sets": "11"}, "Sets must be 1 to 10."),
    ({"sets": ""}, "Sets must be 1 to 10."),
    ({"sets": "2.5"}, "Sets must be 1 to 10."),
    ({"rep_min": "0"}, "Reps must be 1 to 999."),
    ({"rep_max": "1000"}, "Reps must be 1 to 999."),
    ({"rep_max": ""}, "Reps must be 1 to 999."),
    ({"rep_min": "12", "rep_max": "8"}, "The low end of the rep range can't be above the high end."),
    ({"rest": "601"}, "Rest must be 0 to 600 seconds."),
    ({"rest": "-5"}, "Rest must be 0 to 600 seconds."),
])
def test_bad_row_values_are_rejected_in_place(app, alice, built, fields, message):
    row_id = _row_ids(app, built)[0]
    resp = _update(alice, built, row_id, **fields)
    body = _body(resp)
    assert resp.status_code == 200
    assert body.startswith(f'<article id="template-row-{row_id}"')
    assert f'<p role="alert" class="col-span-4 text-sm text-red-700 dark:text-red-400">{message}</p>' in body
    typed = {"sets": "3", "rep_min": "8", "rep_max": "12", "rest": "", **fields}
    assert f'name="sets" type="text" inputmode="numeric" autocomplete="off" value="{typed["sets"]}"' in body
    assert _rows(app, built)[0] == ("goblet-squat", 0, 3, 8, 12, None), "nothing saved"


def test_a_fixed_row_clears_its_error(app, alice, built):
    row_id = _row_ids(app, built)[0]
    _update(alice, built, row_id, sets="0")
    resp = _update(alice, built, row_id, sets="2", had_error="1")
    assert resp.status_code == 200 and 'role="alert"' not in _body(resp)
    assert _rows(app, built)[0][2] == 2


def test_no_js_edit_redirects_with_a_flash(app, alice, built):
    row_id = _row_ids(app, built)[0]
    resp = alice.post(f"/templates/{built}/rows/{row_id}",
                      data={"sets": "0", "rep_min": "8", "rep_max": "12"}, follow_redirects=True)
    assert "Sets must be 1 to 10." in _body(resp)
    resp = alice.post(f"/templates/{built}/rows/{row_id}",
                      data={"sets": "5", "rep_min": "8", "rep_max": "12"})
    assert resp.status_code == 302 and _rows(app, built)[0][2] == 5


def test_row_forms_skip_browser_validation(alice, built):
    """htmx silently drops requests from forms that fail browser validation."""
    body = _body(alice.get(f"/templates/{built}"))
    forms = re.findall(r'<form id="template-row-form-\d+"[^>]*>', body)
    assert len(forms) == 3 and all("novalidate" in f for f in forms)


# ---- reordering and removing ------------------------------------------------

def _move(c, template_id, row_id, direction, htmx=True):
    return c.post(f"/templates/{template_id}/rows/{row_id}/move", htmx=htmx,
                  data={"direction": direction})


def test_move_up_and_down(app, alice, built):
    squat, push, rdl = _row_ids(app, built)
    resp = _move(alice, built, rdl, "up")
    assert _body(resp).startswith('<div id="template-rows"')
    assert [r[0] for r in _rows(app, built)] == ["goblet-squat", "dumbbell-romanian-deadlift", "push-up"]
    _move(alice, built, squat, "down")
    assert [(r[0], r[1]) for r in _rows(app, built)] == [
        ("dumbbell-romanian-deadlift", 0), ("goblet-squat", 1), ("push-up", 2)]


def test_moving_past_either_end_does_nothing(app, alice, built):
    squat, push, rdl = _row_ids(app, built)
    _move(alice, built, squat, "up")
    _move(alice, built, rdl, "down")
    assert [r[0] for r in _rows(app, built)] == ["goblet-squat", "push-up", "dumbbell-romanian-deadlift"]


def test_end_buttons_are_disabled(alice, built):
    body = _body(alice.get(f"/templates/{built}"))
    assert re.search(r'aria-label="Move Goblet Squat up" class="[^"]*" disabled', body)
    assert re.search(r'aria-label="Move Dumbbell Romanian Deadlift down" class="[^"]*" disabled', body)
    assert not re.search(r'aria-label="Move Goblet Squat down" class="[^"]*" disabled', body)
    assert not re.search(r'aria-label="Move Push-Up (up|down)" class="[^"]*" disabled', body)


def test_remove_renumbers(app, alice, built):
    squat, push, rdl = _row_ids(app, built)
    resp = alice.post(f"/templates/{built}/rows/{push}/delete", htmx=True)
    assert f'id="template-row-{push}"' not in _body(resp)
    assert [(r[0], r[1]) for r in _rows(app, built)] == [
        ("goblet-squat", 0), ("dumbbell-romanian-deadlift", 1)]


def test_removing_the_last_row_shows_the_empty_state(app, alice):
    template_id = _new(alice)
    _add(app, alice, template_id, "push-up")
    resp = alice.post(f"/templates/{template_id}/rows/{_row_ids(app, template_id)[0]}/delete",
                      htmx=True)
    assert "No exercises yet." in _body(resp)


def test_no_js_move_and_remove_redirect(app, alice, built):
    squat, push, rdl = _row_ids(app, built)
    assert _move(alice, built, push, "up", htmx=False).headers["Location"].endswith(f"/templates/{built}")
    assert alice.post(f"/templates/{built}/rows/{push}/delete").status_code == 302


def test_rows_of_other_templates_and_users_are_404(app, alice, built):
    other = _new(alice, "Other")
    _add(app, alice, other, "push-up")
    other_row = _row_ids(app, other)[0]
    assert _update(alice, built, other_row).status_code == 404
    assert _move(alice, built, other_row, "up").status_code == 404
    assert alice.post(f"/templates/{built}/rows/{other_row}/delete").status_code == 404
    row_id = _row_ids(app, built)[0]
    alice.post("/logout")
    sign_up(alice, "mallory@example.com", "Mallory")
    assert alice.get(f"/templates/{built}/add").status_code == 404
    assert _add(app, alice, built, "push-up").status_code == 404
    assert _update(alice, built, row_id).status_code == 404
    assert _move(alice, built, row_id, "down").status_code == 404
    assert alice.post(f"/templates/{built}/rows/{row_id}/delete").status_code == 404
    assert len(_rows(app, built)) == 3


# ---- edits and workouts -----------------------------------------------------

def test_edits_apply_to_the_next_workout_only(app, alice, built):
    first_row = _row_ids(app, built)[0]
    _update(alice, built, first_row, sets="2", rep_min="6", rep_max="8")
    alice.post(f"/templates/{built}/start")
    from models import Workout
    with app.app_context():
        started = Workout.query.filter(Workout.finished_at.is_(None)).one()
        assert [(we.exercise.slug, we.target, len(we.sets)) for we in started.exercises][0] == \
            ("goblet-squat", "2 × 6–8", 2)
        workout_id = started.id
    _update(alice, built, first_row, sets="5", rep_min="1", rep_max="3")
    alice.post(f"/templates/{built}/rows/{_row_ids(app, built)[1]}/delete")
    from extensions import db
    with app.app_context():
        w = db.session.get(Workout, workout_id)
        assert [(we.exercise.slug, we.target) for we in w.exercises] == [
            ("goblet-squat", "2 × 6–8"), ("push-up", "3 × 8–12"),
            ("dumbbell-romanian-deadlift", "3 × 8–12")]


def test_saved_from_history_templates_are_editable_too(app, alice):
    workout = _log_workout(app, alice, [("push-up", [(None, 60), (None, 45)])])
    _save(alice, workout, "Lots of push-ups")
    from models import Template
    with app.app_context():
        template_id = Template.query.one().id
    row_id = _row_ids(app, template_id)[0]
    assert _update(alice, template_id, row_id, sets="2", rep_min="45", rep_max="60").status_code == 204
