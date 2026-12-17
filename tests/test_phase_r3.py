"""
Phase R3 regression: every remaining screen on "Iron & Electric".

History, exercises (list, detail, form, archived), templates (list, detail,
editor, new, save), plan setup and goals, landing, login, and signup moved
onto tokens and components, so the raw-palette allowlist is empty. Movement
patterns show their color on exercise and template rows, templates, and
history. The theme color, manifest, and icons switched from indigo to volt.
Behavior is unchanged: same routes, ids, fields, and htmx attributes.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest
from flask import render_template_string

from conftest import ROOT, sign_up
from test_phase_1e3 import DETAIL, _add_and_log, _create
from test_phase_4a import _body, _log_workout, _save
from test_phase_4b import _template_id
from test_phase_4c import _add, _new, _update
from test_phase_5a import _complete
from test_phase_r1 import DARK, LIGHT, RAW_COLOR, RAW_COLOR_ALLOWLIST, _contrast

TEMPLATES = ROOT / "templates"
ALL_TEMPLATES = sorted(str(p.relative_to(TEMPLATES)) for p in TEMPLATES.rglob("*.html"))


@pytest.fixture
def alice(client):
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.fixture
def workout(app, alice):
    return _log_workout(app, alice, [("goblet-squat", [(50, 10), (50, 9)]),
                                     ("push-up", [(None, 15)]),
                                     ("dumbbell-romanian-deadlift", [(40, 10)])])


@pytest.fixture
def built(app, alice):
    template_id = _new(alice, "Full body A")
    for slug in ("goblet-squat", "push-up", "dumbbell-romanian-deadlift"):
        _add(app, alice, template_id, slug)
    return template_id


def _dots(fragment: str) -> list:
    return re.findall(r'<span class="pattern-dot (pattern-\w+)"', fragment)


# ---- the whole app is on tokens ---------------------------------------------

def test_allowlist_is_empty():
    assert RAW_COLOR_ALLOWLIST == {}


@pytest.mark.parametrize("name", ALL_TEMPLATES)
def test_no_template_uses_raw_palette_or_dark_variants(name):
    text = (TEMPLATES / name).read_text()
    assert RAW_COLOR.findall(text) == [], name
    assert "dark:" not in text, name


def test_no_indigo_left_anywhere():
    for path in [ROOT / "app.py", ROOT / "scripts" / "make_icons.py",
                 ROOT / "assets" / "css" / "app.css", *TEMPLATES.rglob("*.html")]:
        text = path.read_text().lower()
        assert "indigo" not in text and "#4f46e5" not in text, path.name


# ---- headings ---------------------------------------------------------------

DISPLAY_HEADING = re.compile(r'<(h1|legend)[^>]*? class="[^"]*font-display text-display-(?:sm|lg) font-black uppercase')


@pytest.mark.parametrize("path", ["/", "/login", "/signup"])
def test_signed_out_pages_use_display_headings(client, path):
    assert DISPLAY_HEADING.search(client.get(path).get_data(as_text=True)), path


@pytest.mark.parametrize("path", [
    "/history", "/exercises", "/exercises/new", "/exercises/archived", "/exercises/goblet-squat",
    "/templates", "/templates/new", "/plan/setup/goal",
])
def test_signed_in_pages_use_display_headings(alice, path):
    resp = alice.get(path)
    assert resp.status_code == 200, path
    assert DISPLAY_HEADING.search(resp.get_data(as_text=True)), path


def test_landing_page_buttons(client):
    body = _body(client.get("/"))
    assert '<a href="/signup" class="btn btn-primary btn-lg w-full">Get started</a>' in body
    assert '<a href="/login" class="btn btn-secondary btn-lg w-full">Sign in</a>' in body
    assert "bg-volt" in body and "shadow-sticker" in body


# ---- forms ------------------------------------------------------------------

def test_signup_units_are_options(client):
    body = client.get("/signup").get_data(as_text=True)
    labels = re.findall(r'<label for="unit_pref-\d" class="([^"]*)"', body)
    assert len(labels) == 2 and all(c.split()[0] == "option" for c in labels)


def test_login_checkbox_and_link_use_tokens(client):
    body = client.get("/login").get_data(as_text=True)
    assert re.search(r'<input [^>]*class="h-5 w-5 cursor-pointer accent-charge" id="remember"', body)
    assert 'href="/signup" class="font-semibold text-charge' in body


def test_exercise_form_uses_chips_options_and_fields(alice):
    body = alice.get("/exercises/new").get_data(as_text=True)
    assert re.search(r'<select class="field h-12 py-0" id="movement_pattern"', body)
    options = re.findall(r'<label for="(?:progression|is_compound|difficulty)-\d" class="([^"]*)"', body)
    assert options and all(c.startswith("option ") for c in options)


def test_exercise_form_errors_use_field_tokens(alice):
    body = _create(alice, name="", movement_pattern="").get_data(as_text=True)
    assert re.search(r'<select class="field h-12 py-0 field-error" id="movement_pattern"', body)
    assert '<p class="field-message">' in body


def test_plan_setup_cards_grid_and_chips(alice):
    alice.get("/plan/setup")
    cards = alice.get("/plan/setup/goal").get_data(as_text=True)
    assert re.search(r'class="option items-start gap-3 rounded-2xl p-4"', cards)
    assert 'accent-volt' in cards
    progress = re.findall(r'<span class="h-2 flex-1 rounded-full (bg-volt|bg-line)"></span>', cards)
    assert progress[0] == "bg-volt" and set(progress[1:]) == {"bg-line"}
    _complete(alice)
    grid = alice.get("/plan/setup/days?edit=1").get_data(as_text=True)
    assert re.search(r'class="option h-20 flex-col items-center justify-center rounded-2xl"', grid)
    chips = alice.get("/plan/setup/limitations?edit=1").get_data(as_text=True)
    assert re.findall(r'<label class="(\w+)">\s*<input type="checkbox"', chips) and \
        set(re.findall(r'<label class="(\w+)">\s*<input type="checkbox"', chips)) == {"chip"}


def test_plan_setup_error_uses_danger(alice):
    alice.get("/plan/setup")
    body = alice.post("/plan/setup/goal", data={}).get_data(as_text=True)
    assert re.search(r'<p role="alert" class="mt-3 text-sm font-medium text-danger">', body)


def test_goals_page(app, alice):
    _complete(alice)
    body = _body(alice.get("/plan/goals"))
    assert '<dl id="goal-answers" class="card' in body
    assert 'class="btn btn-ghost shrink-0 px-3 text-charge">Edit</a>' in body
    assert '<div id="health-disclaimer" role="note" class="mt-6 rounded-2xl border-2 border-edge bg-sunk' in body
    assert 'id="setup-again" href="/plan/setup" class="btn btn-secondary' in body


# ---- pattern colors ---------------------------------------------------------

def test_exercise_page_has_pattern_tag_and_muscle_tags(alice):
    body = _body(alice.get("/exercises/barbell-back-squat"))
    assert '<span class="pattern-tag pattern-legs">Legs</span>' in body
    assert re.search(r'<li class="tag tag-charge">Quads</li>', body)
    assert re.search(r'<li class="tag tag-danger">\w', body), "stresses use the danger tag"
    assert '<dl class="card' in body


def test_archived_rows_show_their_pattern_dot(app, alice):
    assert _create(alice).status_code == 302
    _add_and_log(app, alice)
    alice.post(DETAIL + "/delete")
    body = alice.get("/exercises/archived").get_data(as_text=True)
    row = re.search(r'<li id="archived-row-[\w-]+">.*?</li>', body, re.S).group(0)
    assert len(_dots(row)) == 1


def test_templates_list_shows_pattern_dots(alice, built):
    body = alice.get("/templates").get_data(as_text=True)
    row = re.search(rf'<li id="template-{built}">.*?</li>', body, re.S).group(0)
    assert _dots(row) == ["pattern-legs", "pattern-push"]
    assert 'class="card block p-4' in row


def test_template_rows_have_pattern_tags_and_set_inputs(alice, built):
    body = alice.get(f"/templates/{built}").get_data(as_text=True)
    tags = re.findall(r'<span class="pattern-tag (pattern-\w+)">', body)
    assert tags == ["pattern-legs", "pattern-push", "pattern-legs"]
    assert re.findall(r'<article id="template-row-\d+" class="card p-4">', body).__len__() == 3
    inputs = re.findall(r'<input id="template-row-\d+-\w+"[^>]*class="([^"]*)"', body, re.S)
    assert len(inputs) == 12 and set(inputs) == {"set-input"}


def test_template_row_htmx_is_unchanged(app, alice, built):
    from extensions import db
    from models import Template
    with app.app_context():
        row_id = db.session.get(Template, built).exercises[0].id
    body = alice.get(f"/templates/{built}").get_data(as_text=True)
    base = f"/templates/{built}/rows/{row_id}"
    assert (f'<form id="template-row-form-{row_id}" method="post" action="{base}" novalidate\n'
            f'        hx-post="{base}" hx-trigger="change, submit"\n'
            f'        hx-target="#template-row-{row_id}" hx-swap="outerHTML"\n'
            '        hx-sync="#template-rows:queue all"') in body
    assert body.count('hx-target="#template-rows" hx-swap="outerHTML"') == 3 * 3


def test_template_row_error_uses_danger(app, alice, built):
    from extensions import db
    from models import Template
    with app.app_context():
        row_id = db.session.get(Template, built).exercises[0].id
    body = _update(alice, built, row_id, sets="0").get_data(as_text=True)
    assert '<p role="alert" class="col-span-4 px-1 text-sm font-medium text-danger">' in body


def test_history_rows_show_pattern_dots(alice, workout):
    body = alice.get("/history").get_data(as_text=True)
    row = re.search(rf'<li id="history-workout-{workout}">.*?</li>', body, re.S).group(0)
    assert _dots(row) == ["pattern-legs", "pattern-push"]
    assert 'font-display text-lg font-black uppercase' in row


def test_save_preview_dots_every_row(alice, workout):
    body = alice.get(f"/history/{workout}/save-template").get_data(as_text=True)
    preview = re.search(r'<div id="template-preview">.*?</ol>', body, re.S).group(0)
    assert _dots(preview) == ["pattern-legs", "pattern-push", "pattern-legs"]


def test_pattern_dots_macro_dedupes_and_caps_at_four(app):
    patterns = ["squat", "hinge", "horizontal-push", "vertical-pull", "core", "arms", "conditioning"]
    rows = [SimpleNamespace(exercise=SimpleNamespace(movement_pattern=p)) for p in patterns]
    with app.test_request_context():
        html = render_template_string(
            '{% from "_macros.html" import pattern_dots %}{{ pattern_dots(rows) }}', rows=rows)
    assert _dots(html) == ["pattern-legs", "pattern-push", "pattern-pull", "pattern-core"]
    assert 'aria-hidden="true"' in html


# ---- buttons and notes ------------------------------------------------------

def test_destructive_actions_are_ghost_danger(app, alice, workout, built):
    assert '<button type="submit" class="btn btn-ghost w-full text-danger">Delete workout</button>' \
        in _body(alice.get(f"/history/{workout}"))
    assert '<button type="submit" class="btn btn-ghost w-full text-danger">Delete template</button>' \
        in _body(alice.get(f"/templates/{built}"))
    assert _create(alice).status_code == 302
    assert '<button type="submit" class="btn btn-ghost w-full text-danger">Delete exercise</button>' \
        in _body(alice.get(DETAIL))


def test_template_page_buttons(alice, built):
    body = _body(alice.get(f"/templates/{built}"))
    assert '<button type="submit" class="btn btn-primary btn-lg w-full">Start workout</button>' in body
    assert f'id="add-to-template" href="/templates/{built}/add" class="btn btn-secondary' in body
    assert '<button type="submit" class="btn btn-secondary w-full">Rename</button>' in body


def test_start_blocked_note_is_a_charge_tint(app, alice, built):
    alice.post("/workouts/start")
    body = _body(alice.get(f"/templates/{built}"))
    assert '<p id="start-blocked" class="mt-6 rounded-2xl border-2 border-charge bg-charge/10' in body
    assert "decoration-charge" in body


def test_restore_is_a_primary_button(app, alice):
    assert _create(alice).status_code == 302
    _add_and_log(app, alice)
    alice.post(DETAIL + "/delete")
    assert '<button type="submit" class="btn btn-primary">Restore</button>' in _body(alice.get(DETAIL))


# ---- contrast on tints ------------------------------------------------------

def _blend(fg, bg, alpha):
    return tuple(round(f * alpha + b * (1 - alpha)) for f, b in zip(fg, bg))


# (text, tint color, tint alpha, what's under the tint)
TINT_PAIRS = [
    ("ink", "volt", 0.15, "surface"),          # a selected .option
    ("ink-muted", "volt", 0.15, "surface"),    # its hint text
    ("ink", "charge", 0.10, "canvas"),         # the start-blocked note
    ("ink", "success", 0.15, "surface"),       # a done set row
    ("ink", "danger", 0.10, "canvas"),         # an error flash
]


@pytest.mark.parametrize("mode, tokens", [("light", LIGHT), ("dark", {**LIGHT, **DARK})],
                         ids=["light", "dark"])
@pytest.mark.parametrize("fg, tint, alpha, under", TINT_PAIRS,
                         ids=[f"{f}-on-{t}{int(a * 100)}" for f, t, a, _ in TINT_PAIRS])
def test_text_on_tints_meets_wcag_aa(mode, tokens, fg, tint, alpha, under):
    bg = _blend(tokens[tint], tokens[under], alpha)
    ratio = _contrast(tokens[fg], bg)
    assert ratio >= 4.5, f"{fg} on {tint}/{alpha} in {mode} is {ratio:.2f}:1"


def test_charge_links_avoid_the_charge_tint():
    """Charge text on the charge tint is 4.4:1 in light mode, under AA."""
    note = re.search(r'<p id="start-blocked".*?</p>', (TEMPLATES / "template_detail.html").read_text(),
                     re.S).group(0)
    assert "text-charge" not in note
