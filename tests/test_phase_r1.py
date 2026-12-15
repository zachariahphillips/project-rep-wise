"""
Phase R1 regression: the "Iron & Electric" design foundation.

Semantic color tokens as CSS variables (light, dark, and a forced mode for
the styleguide), self-hosted OFL fonts, the component layer, macros that
use it, the dev-only /styleguide, and the raw-palette lint whose allowlist
shrinks to nothing as R2 and R3 migrate screens.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SOURCE_CSS = ROOT / "assets" / "css" / "app.css"
BUILT_CSS = ROOT / "static" / "css" / "app.css"
TAILWIND_CONFIG = ROOT / "tailwind.config.js"
TEMPLATES = ROOT / "templates"
FONTS = ROOT / "static" / "fonts"


# ---- tokens -----------------------------------------------------------------

def _token_block(selector_pattern: str) -> dict:
    match = re.search(selector_pattern + r"\s*\{(.*?)\}", SOURCE_CSS.read_text(), re.S)
    assert match, f"no token block for {selector_pattern}"
    return {name: tuple(int(v) for v in value.split())
            for name, value in re.findall(r"--([\w-]+):\s*([\d ]+);", match.group(1))}


LIGHT = _token_block(r':root,\s*\[data-theme="light"\]')
DARK = _token_block(r':root:not\(\[data-theme="light"\]\)')
FORCED_DARK = _token_block(r'\n  \[data-theme="dark"\]')

# The same in both modes on purpose: dark text on bright fills, and the lime.
MODE_INDEPENDENT = {"volt-ink", "pr", "pr-ink", "success-ink"}

BOTH_MODES = [("light", LIGHT), ("dark", {**LIGHT, **DARK})]


def test_light_defines_every_token_tailwind_uses():
    config = TAILWIND_CONFIG.read_text()
    used = set(re.findall(r'token\("([\w-]+)"\)', config)) | set(re.findall(r"var\(--([\w-]+)\)", config))
    used.discard("${name}")
    assert used == set(LIGHT)


def test_forced_dark_matches_the_phones_dark_mode():
    assert FORCED_DARK == DARK


def test_dark_overrides_everything_but_the_mode_independent_tokens():
    assert set(LIGHT) - set(DARK) == MODE_INDEPENDENT
    assert set(DARK) <= set(LIGHT)


def test_planned_brand_values():
    assert LIGHT["canvas"] == (246, 243, 238)
    assert DARK["canvas"] == (18, 16, 25)
    assert LIGHT["volt"] == (255, 77, 31)
    assert DARK["volt"] == (255, 106, 61)
    assert LIGHT["charge"] == (109, 59, 255)
    assert DARK["charge"] == (155, 123, 255)
    assert LIGHT["pr"] == (198, 244, 50)


def _luminance(rgb) -> float:
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


TEXT_PAIRS = [
    ("ink", "canvas"), ("ink", "surface"), ("ink", "sunk"),
    ("ink-muted", "canvas"), ("ink-muted", "surface"), ("ink-muted", "sunk"),
    ("volt-ink", "volt"), ("charge-ink", "charge"), ("pr-ink", "pr"),
    ("success-ink", "success"), ("danger-ink", "danger"),
    # Links and error messages are colored text on the page and on cards.
    ("charge", "canvas"), ("charge", "surface"),
    ("danger", "canvas"), ("danger", "surface"),
]


@pytest.mark.parametrize("mode, tokens", BOTH_MODES, ids=[m for m, _ in BOTH_MODES])
@pytest.mark.parametrize("fg, bg", TEXT_PAIRS, ids=[f"{f}-on-{b}" for f, b in TEXT_PAIRS])
def test_text_pairs_meet_wcag_aa(mode, tokens, fg, bg):
    ratio = _contrast(tokens[fg], tokens[bg])
    assert ratio >= 4.5, f"{fg} on {bg} in {mode} is {ratio:.2f}:1"


def test_contrast_math_matches_known_values():
    assert _contrast((0, 0, 0), (255, 255, 255)) == pytest.approx(21)
    assert _contrast((255, 255, 255), (255, 255, 255)) == pytest.approx(1)
    assert _contrast((118, 118, 118), (255, 255, 255)) == pytest.approx(4.54, abs=0.01)


# ---- fonts ------------------------------------------------------------------

FONT_FILES = ["archivo-latin-var.woff2", "inter-latin-var.woff2"]


@pytest.mark.parametrize("name", FONT_FILES)
def test_fonts_are_self_hosted_woff2(name, client):
    data = (FONTS / name).read_bytes()
    assert data[:4] == b"wOF2"
    assert len(data) < 120_000, "latin subset only"
    assert client.get(f"/static/fonts/{name}").status_code == 200


@pytest.mark.parametrize("name", ["OFL-Archivo.txt", "OFL-Inter.txt"])
def test_font_licenses_ship_with_the_fonts(name):
    assert "SIL Open Font License" in (FONTS / name).read_text()


def test_font_faces_swap_and_resolve_from_the_built_css():
    css = BUILT_CSS.read_text()
    faces = re.findall(r"@font-face\{(.*?)\}", css)
    assert len(faces) == 2
    for face in faces:
        assert "font-display:swap" in face
        url = re.search(r'url\("?([^")]+)"?\)', face).group(1)
        assert (BUILT_CSS.parent / url).resolve().is_file(), url
    assert {re.search(r"font-family:\"?(\w+)", f).group(1) for f in faces} == {"Archivo", "Inter"}


def test_no_font_cdn_anywhere():
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text()
        for host in ("fonts.googleapis", "fonts.gstatic", "typekit", "fonts.bunny"):
            assert host not in text, f"{path.name} loads fonts from {host}"


# ---- component layer ----------------------------------------------------------

def _declared_components() -> set:
    source = SOURCE_CSS.read_text()
    layer = re.search(r"@layer components \{(.*)\n\}\n\n@layer utilities", source, re.S).group(1)
    return set(re.findall(r"^\s*\.([\w-]+)[\s,:{]", layer, re.M))


PLANNED_COMPONENTS = {
    "btn", "btn-lg", "btn-primary", "btn-secondary", "btn-ghost", "btn-danger",
    "card", "card-volt", "card-charge", "eyebrow", "chip",
    "label", "field", "field-error", "field-message",
    "badge", "badge-pr", "badge-charge", "badge-muted",
    "stat", "stat-value", "stat-label",
    "pattern-tag", "pattern-dot", "pattern-push", "pattern-pull", "pattern-legs",
    "pattern-core", "pattern-arms", "pattern-conditioning", "knurl",
}


def test_component_layer_has_the_planned_components():
    assert _declared_components() == PLANNED_COMPONENTS


def test_built_css_contains_every_component():
    css = BUILT_CSS.read_text()
    for name in PLANNED_COMPONENTS:
        # Its own rule, not just a leftover `.x:active`: Tailwind drops a
        # component whose full class name never appears in the content files.
        assert re.search(rf"(?<![\w-])\.{name}(?=[,{{])", css), (
            f".{name} missing; spell its class out in a template, then npm run build:css")


def test_every_component_is_on_the_styleguide(client):
    html = client.get("/styleguide").get_data(as_text=True)
    used = {cls for attr in re.findall(r'class="([^"]*)"', html) for cls in attr.split()}
    assert _declared_components() - used == set()


def test_buttons_flatten_on_press_and_respect_reduced_motion():
    source = SOURCE_CSS.read_text()
    assert re.search(r"\.btn-primary:active,[^{]*\{\s*@apply[^;]*shadow-none", source)
    assert re.search(r"prefers-reduced-motion: reduce\)\s*\{\s*\.btn\s*\{\s*transition: none",
                     source)


def test_focus_ring_uses_charge():
    assert re.search(r":focus-visible\s*\{\s*outline: 3px solid rgb\(var\(--charge\)\)",
                     SOURCE_CSS.read_text())


# ---- pattern colors ---------------------------------------------------------

def test_pattern_colors_cover_every_movement_pattern():
    import exercise_vocab
    from app import PATTERN_COLORS
    assert PATTERN_COLORS == {
        "squat": "pattern-legs", "hinge": "pattern-legs", "single-leg": "pattern-legs",
        "calves": "pattern-legs",
        "horizontal-push": "pattern-push", "vertical-push": "pattern-push",
        "horizontal-pull": "pattern-pull", "vertical-pull": "pattern-pull",
        "arms": "pattern-arms", "core": "pattern-core", "conditioning": "pattern-conditioning",
    }
    assert set(PATTERN_COLORS) == set(exercise_vocab.MOVEMENT_PATTERNS)


# ---- macros -----------------------------------------------------------------

def _macro(app, name, *args):
    with app.test_request_context():
        module = app.jinja_env.get_template("_macros.html").make_module(
            app.jinja_env.globals)
        return " ".join(str(getattr(module, name)(*args)).split())


@pytest.mark.parametrize("variant", ["primary", "secondary", "ghost", "danger"])
def test_button_macro(app, variant):
    html = _macro(app, "button", "Go", variant)
    assert html == f'<button type="submit" class="btn btn-{variant} ">Go</button>'


def test_primary_button_macro(app):
    assert 'class="btn btn-primary btn-lg mt-2 w-full"' in _macro(app, "primary_button", "Save")


@pytest.mark.parametrize("pattern, cls", [("squat", "pattern-legs"), ("vertical-pull", "pattern-pull"),
                                          ("conditioning", "pattern-conditioning")])
def test_pattern_tag_macro(app, pattern, cls):
    assert _macro(app, "pattern_tag", pattern, "X") == f'<span class="pattern-tag {cls}">X</span>'


@pytest.mark.parametrize("name, badge, text", [("pr_badge", "pr", "PR"),
                                               ("custom_badge", "custom", "Custom"),
                                               ("archived_badge", "archived", "Archived")])
def test_badge_macros(app, name, badge, text):
    html = _macro(app, name)
    assert f'data-badge="{badge}"' in html
    assert f">{text}</span>" in html


def test_stat_and_plate_macros(app):
    assert _macro(app, "stat", 11, "sets") == (
        '<p class="stat"><span class="stat-value">11</span><span class="stat-label">sets</span></p>')
    plate = _macro(app, "plate", "h-7 w-7")
    assert plate.startswith('<svg aria-hidden="true"') and 'class="h-7 w-7"' in plate


def test_text_field_uses_field_components(client):
    html = client.get("/signup").get_data(as_text=True)
    assert re.search(r'<input [^>]*class="field" id="email"', html)
    assert 'class="label"' in html
    resp = client.post("/signup", data={"name": "", "email": "nope", "password": "x",
                                        "unit_pref": "lb", "submit": "Create account"})
    html = resp.get_data(as_text=True)
    assert re.search(r'<input [^>]*class="field field-error" id="email"', html)
    assert '<p class="field-message">' in html


# ---- styleguide -------------------------------------------------------------

def test_styleguide_shows_both_modes(client):
    resp = client.get("/styleguide")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert '<section id="styleguide-light" data-theme="light"' in html
    assert '<section id="styleguide-dark" data-theme="dark"' in html


def test_styleguide_lists_every_movement_pattern(client):
    import exercise_vocab
    html = client.get("/styleguide").get_data(as_text=True)
    for pattern in exercise_vocab.MOVEMENT_PATTERNS:
        assert html.count(f'<span class="text-sm text-ink-muted">{pattern}</span>') == 2


@pytest.mark.parametrize("screen, heading", [("today", "Hey Zach"), ("workout", "Workout"),
                                             ("palette", "Palette")])
def test_tile_screens(client, screen, heading):
    html = client.get(f"/styleguide/tile?screen={screen}").get_data(as_text=True)
    assert re.search(rf"<h1[^>]*>{heading}</h1>", html)


def test_tile_defaults_to_today_and_the_phones_mode(client):
    html = client.get("/styleguide/tile?screen=bogus").get_data(as_text=True)
    assert "Hey Zach" in html
    assert "data-theme" not in html.split("<head>")[0]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_tile_forces_a_mode(client, theme):
    html = client.get(f"/styleguide/tile?theme={theme}").get_data(as_text=True)
    assert f'<html lang="en" data-theme="{theme}">' in html


def test_tile_ignores_unknown_themes(client):
    html = client.get('/styleguide/tile?theme="><script>x</script>').get_data(as_text=True)
    assert '<html lang="en">' in html
    assert "<script>x" not in html


@pytest.mark.parametrize("path", ["/styleguide", "/styleguide/tile"])
def test_styleguide_is_404_in_production(client, monkeypatch, path):
    monkeypatch.setenv("FLASK_ENV", "production")
    assert client.get(path).status_code == 404


def test_app_never_links_to_the_styleguide():
    for path in TEMPLATES.glob("*.html"):
        assert "styleguide" not in path.read_text(), path.name


def test_tokens_only_templates_have_no_dark_variants():
    for path in [TEMPLATES / "_macros.html", *(TEMPLATES / "styleguide").glob("*.html")]:
        assert "dark:" not in path.read_text(), path.name


# ---- raw-palette lint -------------------------------------------------------

PALETTE = ("slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal"
           "|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black")
RAW_COLOR = re.compile(
    r"(?<![\w-])(?:[\w\[\]:&=.()-]+:)?"
    r"(?:bg|text|border|ring|ring-offset|divide|outline|decoration|placeholder|fill|stroke"
    r"|from|via|to|shadow|accent|caret)(?:-[xytrbl])?-"
    rf"(?:(?:{PALETTE})(?:-\d{{2,3}})?|\[#[0-9a-fA-F]+\])(?:/\d+)?(?![\w-])")

# Raw Tailwind palette classes still in each template. R2 and R3 migrate
# screens onto tokens and lower these; the dict must be empty after R3. A
# template not listed here may not use any.
RAW_COLOR_ALLOWLIST = {
    "_exercise_filters.html": 26,
    "_exercise_list.html": 36,
    "_set_row.html": 28,
    "_template_row.html": 23,
    "_template_rows.html": 6,
    "_workout_exercise.html": 28,
    "_workout_exercises.html": 6,
    "base.html": 53,
    "exercise_detail.html": 75,
    "exercise_form.html": 43,
    "exercises.html": 6,
    "exercises_archived.html": 19,
    "history.html": 26,
    "history_detail.html": 22,
    "index.html": 15,
    "login.html": 11,
    "plan_goals.html": 32,
    "plan_setup.html": 52,
    "signup.html": 19,
    "template_detail.html": 40,
    "template_new.html": 6,
    "template_save.html": 8,
    "templates.html": 26,
    "today.html": 63,
    "workout.html": 20,
    "workout_add.html": 4,
}

TEMPLATE_NAMES = sorted(str(p.relative_to(TEMPLATES)) for p in TEMPLATES.rglob("*.html"))


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_raw_palette_classes_only_shrink(name):
    found = RAW_COLOR.findall((TEMPLATES / name).read_text())
    allowed = RAW_COLOR_ALLOWLIST.get(name, 0)
    assert len(found) <= allowed, (
        f"{name} uses raw palette classes ({len(found)} > {allowed}); use tokens: {found[:5]}")
    assert len(found) == allowed, (
        f"{name} is down to {len(found)} raw palette classes; lower RAW_COLOR_ALLOWLIST"
        + (" (remove it)" if not found else ""))


def test_allowlist_has_no_missing_templates():
    assert set(RAW_COLOR_ALLOWLIST) <= set(TEMPLATE_NAMES)


@pytest.mark.parametrize("cls", [
    "bg-stone-50", "dark:bg-stone-950", "text-white", "bg-white/95", "border-t-stone-200",
    "dark:hover:bg-stone-800", "has-[:checked]:bg-emerald-50", "focus:ring-indigo-300",
    "placeholder:text-stone-400", "divide-stone-100", "ring-offset-stone-950", "bg-[#4f46e5]",
    "text-indigo-900/80", "shadow-black",
])
def test_lint_catches_raw_palette(cls):
    assert RAW_COLOR.findall(f'class="x {cls} y"') == [cls]


@pytest.mark.parametrize("cls", [
    "bg-canvas", "text-ink", "text-ink-muted", "bg-volt", "text-volt-ink", "border-edge",
    "bg-pr", "text-pr-ink", "bg-success/15", "shadow-sticker", "shadow-sm", "text-sm",
    "border-2", "ring-2", "ring-offset-2", "bg-pattern-push", "pattern-legs", "outline-none",
    "text-center", "divide-y-2", "divide-line", "border-dashed", "text-xl",
])
def test_lint_allows_tokens_and_non_colors(cls):
    assert RAW_COLOR.findall(f'class="x {cls} y"') == []
