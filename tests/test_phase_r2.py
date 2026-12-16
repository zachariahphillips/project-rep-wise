"""
Phase R2 regression: the app shell and the workout loop on "Iron & Electric".

base.html (header, flashes, bottom nav), Today, the workout screen, its
exercise cards and set rows, and the exercise picker moved onto tokens and
components. Behavior is unchanged: same routes, ids, fields, and htmx
attributes. The set check-off pops on tick but not on load.
"""
from __future__ import annotations

import re

import pytest
from flask import flash, render_template_string

from conftest import ROOT
from test_phase_1c1 import _add, _start
from test_phase_4a import _body, _log_workout, _save
from test_phase_4b import _template_id

TEMPLATES = ROOT / "templates"
SOURCE_CSS = ROOT / "assets" / "css" / "app.css"

R2_TEMPLATES = ["base.html", "today.html", "workout.html", "workout_add.html",
                "_workout_exercises.html", "_workout_exercise.html", "_set_row.html",
                "_exercise_filters.html", "_exercise_list.html"]


@pytest.fixture
def alice(client):
    from conftest import sign_up
    sign_up(client, "alice@example.com", "Alice")
    return client


@pytest.mark.parametrize("name", R2_TEMPLATES)
def test_migrated_templates_use_tokens_only(name):
    """No raw palette classes (the R1 lint) and no dark: variants: tokens
    switch modes on their own."""
    from test_phase_r1 import RAW_COLOR, RAW_COLOR_ALLOWLIST
    text = (TEMPLATES / name).read_text()
    assert name not in RAW_COLOR_ALLOWLIST
    assert RAW_COLOR.findall(text) == []
    assert "dark:" not in text


# ---- shell ------------------------------------------------------------------

def test_shell_uses_canvas_and_self_hosted_fonts(client):
    html = client.get("/login").get_data(as_text=True)
    assert '<body class="min-h-screen bg-canvas font-text text-ink antialiased">' in html
    for font in ("archivo-latin-var.woff2", "inter-latin-var.woff2"):
        assert re.search(rf'<link rel="preload" href="/static/fonts/{font}" as="font" '
                         r'type="font/woff2" crossorigin />', html)


def test_header_logo_is_the_plate_wordmark(client):
    body = _body(client.get("/login"))
    logo = re.search(r'<a href="/" aria-label="RepWise home"[^>]*>(.*?)</a>', body).group(1).strip()
    assert logo.startswith('<svg aria-hidden="true"') and "text-volt" in logo
    assert logo.endswith("RepWise")


def test_sign_out_is_a_ghost_button(alice):
    body = _body(alice.get("/today"))
    assert '<button type="submit" class="btn btn-ghost">Sign out</button>' in body


@pytest.mark.parametrize("path, active", [("/today", "Today"), ("/history", "History"),
                                          ("/exercises", "Exercises")])
def test_active_tab_is_lit_in_volt(alice, path, active):
    body = _body(alice.get(path))
    tabs = re.findall(r'<a href="[^"]+"\s*(aria-current="page")?\s*class="[^"]*">\s*'
                      r'<svg [^>]*class="([^"]*)">.*?</svg>\s*(\w+)\s*</a>', body)
    assert [label for _, _, label in tabs] == ["Today", "History", "Exercises"]
    for current, svg_class, label in tabs:
        lit = "bg-volt" in svg_class.split()
        assert lit == (label == active) == bool(current), label


FLASH_TONES = {"success": "bg-success/15", "error": "bg-danger/10", "pr": "bg-pr",
               "info": "bg-surface"}


@pytest.mark.parametrize("category", list(FLASH_TONES))
def test_flash_tones(app, category):
    with app.test_request_context("/"):
        flash("Hello there.", category)
        html = " ".join(render_template_string('{% extends "base.html" %}').split())
    role = "alert" if category == "error" else "status"
    flash_div = re.search(rf'<div role="{role}" data-flash="{category}" class="([^"]*)">(.*?)</div>',
                          html)
    assert FLASH_TONES[category] in flash_div.group(1).split()
    content = flash_div.group(2).strip()
    assert content.endswith("<span>Hello there.</span>")
    assert content.startswith("<svg") == (category == "pr")


# ---- Today ------------------------------------------------------------------

def test_idle_today(alice):
    body = _body(alice.get("/today"))
    assert '<button type="submit" class="btn btn-primary btn-lg w-full">Start empty workout</button>' in body
    assert re.search(r'<a id="templates-link" href="/templates" class="btn btn-secondary', body)
    assert re.search(r'<section id="plan-card" class="card-charge', body)


def test_resume_card(app, alice):
    workout_id = _start(alice)
    _add(app, workout_id, "barbell-back-squat", [(135, 5, True)])
    body = _body(alice.get("/today"))
    card = re.search(r'<div id="resume-workout" class="card-volt.*?Resume workout', body).group(0)
    assert 'class="knurl' in card
    assert 'stat-value">1</span><span class="stat-label">exercise<' in card
    assert 'stat-value">1</span><span class="stat-label">set<' in card
    assert "Started just now" in card


def test_template_rows_show_their_pattern_colors(app, alice):
    workout = _log_workout(app, alice, [("goblet-squat", [(50, 10)]), ("push-up", [(None, 15)]),
                                        ("goblet-squat", [(55, 8)])], days_ago=3)
    _save(alice, workout, "Full body A")
    body = _body(alice.get("/today"))
    row = re.search(rf'action="/templates/{_template_id(app)}/start".*?</form>', body).group(0)
    assert re.findall(r'class="pattern-dot ([\w-]+)"', row) == ["pattern-legs", "pattern-push"]


# ---- workout screen ---------------------------------------------------------

def test_workout_screen_buttons(alice):
    workout_id = _start(alice)
    body = _body(alice.get(f"/workouts/{workout_id}"))
    assert re.search(rf'<a href="/workouts/{workout_id}/add" class="btn btn-secondary', body)
    assert '<button type="submit" class="btn btn-primary btn-lg w-full">Finish workout</button>' in body
    assert '<button type="submit" class="btn btn-ghost w-full text-danger">Discard workout</button>' in body
    assert re.search(r'<h1 class="font-display[^"]*">Workout</h1>', body)


@pytest.mark.parametrize("slug, color, label", [
    ("barbell-back-squat", "pattern-legs", "Legs"), ("push-up", "pattern-push", "Push"),
])
def test_exercise_card_has_its_pattern_tag(app, alice, slug, color, label):
    workout_id = _start(alice)
    _add(app, workout_id, slug, [(None, 5, False)])
    body = _body(alice.get(f"/workouts/{workout_id}"))
    card = re.search(r'<article id="workout-exercise-\d+" class="card p-4">.*?</h2>', body).group(0)
    assert f'<span class="pattern-tag {color}">{label}</span>' in card


def test_set_row_keeps_its_behavior_and_uses_components(app, alice):
    workout_id = _start(alice)
    _add(app, workout_id, "barbell-back-squat", [(135, 5, True)])
    body = _body(alice.get(f"/workouts/{workout_id}"))
    row = re.search(r'<form id="set-(\d+)" data-set-row.*?</form>', body)
    set_id, html = row.group(1), row.group(0)
    for attr in (f'hx-post="/workouts/{workout_id}/sets/{set_id}"', 'hx-trigger="change, submit"',
                 'hx-target="this"', 'hx-swap="outerHTML"', 'hx-sync="#workout-exercises:queue all"',
                 'novalidate'):
        assert attr in html
    for field in ("weight", "reps"):
        assert re.search(rf'<input id="set-{set_id}-{field}" name="{field}"[^>]*class="set-input" />', html)
    assert re.search(rf'<label class="set-check"> <input id="set-{set_id}-done" type="checkbox" '
                     r'name="completed" value="y" class="sr-only" checked />', html)
    assert "has-[:checked]:bg-success/15" in html


def test_rejected_set_shows_a_danger_message(app, alice):
    workout_id = _start(alice)
    _add(app, workout_id, "barbell-back-squat", [(135, 5, False)])
    body = _body(alice.get(f"/workouts/{workout_id}"))
    set_id = re.search(r'<form id="set-(\d+)"', body).group(1)
    resp = alice.post(f"/workouts/{workout_id}/sets/{set_id}", data={"weight": "abc", "reps": "5"},
                      htmx=True)
    assert re.search(r'<p role="alert" class="col-span-5 px-1 text-sm font-medium text-danger">',
                     _body(resp))


def test_check_off_pops_on_tick_not_on_load():
    """A transition runs when :checked changes; an animation would also run
    for sets that render already done."""
    css = SOURCE_CSS.read_text()
    check = re.search(r"\.set-check \{(.*?)\n  \}", css, re.S).group(1)
    assert "animation" not in check
    assert re.search(r"\.set-check svg \{\s*transform: scale\(0\.7\);\s*transition: transform \d+ms", css)
    assert re.search(r"\.set-check:has\(:checked\) svg \{\s*transform: scale\(1\);", css)
    reduced = re.search(r"prefers-reduced-motion: reduce\)\s*\{(.*?)\}", css, re.S).group(1)
    assert ".set-check svg" in reduced


def test_nothing_animates_on_load_in_the_workout_loop():
    for name in R2_TEMPLATES:
        text = (TEMPLATES / name).read_text()
        assert "animate-" not in text.replace("motion-safe:animate-pulse", ""), name


# ---- picker -----------------------------------------------------------------

def test_picker_uses_components(alice):
    workout_id = _start(alice)
    body = _body(alice.get(f"/workouts/{workout_id}/add"))
    assert re.search(r'<input id="exercise-search"[^>]*class="field" />', body)
    assert re.search(r'<h2 id="pattern-squat" class="eyebrow[^"]*"> <span class="pattern-dot pattern-legs"',
                     body)
    assert re.search(r'<h2 id="pattern-horizontal-push" class="eyebrow[^"]*"> '
                     r'<span class="pattern-dot pattern-push"', body)
    row = re.search(r'<li id="exercise-row-goblet-squat">.*?</li>', body).group(0)
    assert 'aria-label="Add Goblet Squat"' in row and "bg-charge" in row


def test_pattern_color_filter_matches_the_map(app):
    from app import PATTERN_COLORS
    f = app.jinja_env.filters["pattern_color"]
    assert all(f(p) == c for p, c in PATTERN_COLORS.items())
