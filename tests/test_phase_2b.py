"""
Phase 2B regression: RepWise installs as a home-screen app.

Covers the web manifest, the iOS and favicon tags on every page, and the
icons themselves: real PNGs at the sizes they claim, opaque where iOS and
maskable crops need it, the mark inside the maskable safe zone, and the
committed files matching what scripts/make_icons.py generates.
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from conftest import sign_up

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "static" / "icons"


def _load_make_icons():
    spec = importlib.util.spec_from_file_location("repwise_make_icons",
                                                  ROOT / "scripts" / "make_icons.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


make_icons = _load_make_icons()


def decode_png(data: bytes):
    """(width, height, color_type, rgba_rows) for the unfiltered 8-bit RGBA
    PNGs make_icons writes."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, header = 8, b"", None
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    width, height, depth, color_type = header[:4]
    raw = zlib.decompress(idat)
    stride = width * 4 + 1
    rows = []
    for y in range(height):
        row = raw[y * stride:(y + 1) * stride]
        assert row[0] == 0, "unexpected PNG filter"
        rows.append(row[1:])
    return width, height, color_type, rows


def alpha_values(rows):
    return {a for row in rows for a in row[3::4]}


@pytest.fixture(scope="module")
def generated():
    return make_icons.build()


# ---- manifest --------------------------------------------------------------

def _manifest(client):
    resp = client.get("/site.webmanifest")
    assert resp.status_code == 200
    return resp, json.loads(resp.get_data(as_text=True))


def test_manifest_is_served_as_a_manifest(client):
    """Chrome wants application/manifest+json; a static file would be served
    as application/octet-stream."""
    resp, _ = _manifest(client)
    assert resp.mimetype == "application/manifest+json"


def test_manifest_fields(client):
    from app import MANIFEST_BACKGROUND_COLOR, THEME_COLOR
    _, m = _manifest(client)
    assert m["name"] == m["short_name"] == "RepWise"
    assert m["display"] == "standalone"
    assert m["start_url"] == "/today" and m["id"] == "/today"
    assert m["scope"] == "/"
    assert m["theme_color"] == THEME_COLOR
    assert m["background_color"] == MANIFEST_BACKGROUND_COLOR


def test_manifest_is_public(client):
    """The browser fetches the manifest without the user's session in some
    flows, and the login page must be installable too."""
    resp = client.get("/site.webmanifest")
    assert resp.status_code == 200


def test_start_url_works_signed_out_and_in(client):
    """Opening the installed app signed out goes to login, then back to Today."""
    resp = client.get("/today")
    assert resp.status_code == 302
    location = resp.headers["Location"]
    assert urlsplit(location).path == "/login" and "next=%2Ftoday" in location
    sign_up(client, "pwa@example.com", "Pwa")
    assert client.get("/today").status_code == 200


def test_manifest_has_any_and_maskable_icons(client):
    _, m = _manifest(client)
    have = {(i["sizes"], i["purpose"]) for i in m["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= have


def test_every_manifest_icon_loads_at_its_stated_size(client):
    _, m = _manifest(client)
    for icon in m["icons"]:
        resp = client.get(icon["src"])
        assert resp.status_code == 200, icon["src"]
        assert resp.mimetype == icon["type"] == "image/png"
        width, height, color_type, _ = decode_png(resp.get_data())
        assert f"{width}x{height}" == icon["sizes"], icon["src"]
        assert color_type == 6


# ---- head tags -------------------------------------------------------------

HEAD_LINKS = (
    ('rel="manifest"', "/site.webmanifest"),
    ('rel="apple-touch-icon"', "/static/icons/apple-touch-icon.png"),
    ('rel="icon"', "/static/icons/favicon.svg"),
    ('rel="icon"', "/static/icons/icon-32.png"),
)


def _head(html: str) -> str:
    return html.split("</head>", 1)[0]


@pytest.mark.parametrize("path,signed_in", [
    ("/", False), ("/login", False), ("/signup", False),
    ("/today", True), ("/exercises", True), ("/history", True),
])
def test_every_page_links_manifest_and_icons(client, path, signed_in):
    """Install metadata is in base.html, so it's on public and signed-in
    pages alike, and every linked file actually loads."""
    if signed_in:
        sign_up(client, "head@example.com", "Head")
    head = _head(client.get(path).get_data(as_text=True))
    for rel, href in HEAD_LINKS:
        assert re.search(rf'<link {rel} href="{re.escape(href)}"', head), (path, href)
    for href in re.findall(r'<link rel="(?:manifest|icon|apple-touch-icon)" href="([^"]+)"', head):
        assert client.get(href).status_code == 200, href


def test_ios_and_android_meta_tags(client):
    from app import THEME_COLOR
    head = _head(client.get("/login").get_data(as_text=True))
    assert '<meta name="apple-mobile-web-app-capable" content="yes" />' in head
    assert '<meta name="mobile-web-app-capable" content="yes" />' in head
    assert '<meta name="apple-mobile-web-app-title" content="RepWise" />' in head
    assert (f'<meta name="theme-color" content="{THEME_COLOR}" '
            'media="(prefers-color-scheme: light)" />') in head


def test_status_bar_style_matches_the_header(client):
    """"default" keeps content below the iOS status bar. black-translucent
    would slide the header under it, since the header has no top safe-area
    padding."""
    head = _head(client.get("/login").get_data(as_text=True))
    assert '<meta name="apple-mobile-web-app-status-bar-style" content="default" />' in head
    assert "safe-area-inset-top" not in client.get("/login").get_data(as_text=True)


def test_favicon_ico_redirects_to_a_real_icon(client):
    """Browsers request /favicon.ico on their own; it shouldn't 404."""
    resp = client.get("/favicon.ico")
    assert resp.status_code == 301
    target = urlsplit(resp.headers["Location"]).path
    assert target == "/static/icons/icon-32.png"
    assert client.get(target).status_code == 200


# ---- the icons ------------------------------------------------------------

@pytest.mark.parametrize("icon", make_icons.ICONS, ids=lambda i: i.filename)
def test_committed_icons_match_the_generator(icon, generated):
    """Icons come from make_icons.py, never hand edits. Pixels are compared
    rather than bytes, since zlib versions can compress differently."""
    committed = decode_png((ICON_DIR / icon.filename).read_bytes())
    fresh = decode_png(generated[icon.filename])
    assert committed[:3] == fresh[:3] == (icon.size, icon.size, 6)
    assert committed[3] == fresh[3], f"rerun scripts/make_icons.py ({icon.filename})"


def test_committed_favicon_svg_matches_the_generator(generated):
    assert (ICON_DIR / "favicon.svg").read_bytes() == generated["favicon.svg"]


def test_favicon_svg_is_valid_svg():
    root = ET.fromstring((ICON_DIR / "favicon.svg").read_text())
    assert root.tag.endswith("svg") and root.get("viewBox") == "0 0 100 100"


@pytest.mark.parametrize("filename", ["apple-touch-icon.png", "icon-maskable-512.png"])
def test_full_bleed_icons_are_opaque(filename):
    """iOS fills transparent pixels with black, and maskable icons are
    cropped by the OS, so neither may have any transparency."""
    _, _, _, rows = decode_png((ICON_DIR / filename).read_bytes())
    assert alpha_values(rows) == {255}


@pytest.mark.parametrize("filename", ["icon-192.png", "icon-512.png", "icon-32.png"])
def test_any_icons_have_rounded_corners(filename):
    width, _, _, rows = decode_png((ICON_DIR / filename).read_bytes())
    corner_alpha = rows[0][3]
    center = (width // 2) * 4
    assert corner_alpha == 0
    assert rows[width // 2][center + 3] == 255


def test_maskable_mark_stays_in_the_safe_zone():
    """Android may crop a maskable icon to a centered circle of radius 40%.
    Every pixel of the mark must fall inside it."""
    width, _, _, rows = decode_png((ICON_DIR / "icon-maskable-512.png").read_bytes())
    center, limit = width / 2, 0.4 * width
    background_r = make_icons.BACKGROUND[0]
    mark_pixels = 0
    for y, row in enumerate(rows):
        for x in range(width):
            if abs(row[x * 4] - background_r) > 8:
                mark_pixels += 1
                assert math.hypot(x + 0.5 - center, y + 0.5 - center) <= limit, (x, y)
    assert mark_pixels > 1000, "no mark drawn"


def test_mark_is_ink_on_the_theme_color(generated):
    """The plate's hub is pure ink; a background corner of the full-bleed
    icon is the theme color the manifest declares."""
    from app import THEME_COLOR
    width, _, _, rows = decode_png(generated["apple-touch-icon.png"])
    mid = width // 2
    hub_x = round(width * (0.5 + make_icons.HUB_RADIUS))
    assert tuple(rows[mid][hub_x * 4:hub_x * 4 + 3]) == make_icons.MARK == make_icons.INK
    assert "#%02x%02x%02x" % tuple(rows[2][8:11]) == THEME_COLOR
    assert make_icons.BACKGROUND == make_icons.VOLT


def test_theme_colors_are_the_design_tokens():
    """The hex constants copy tokens from assets/css/app.css, so the browser
    bar and splash track the palette."""
    from app import MANIFEST_BACKGROUND_COLOR, THEME_COLOR, THEME_COLOR_DARK
    from test_phase_r1 import LIGHT as light, DARK as dark
    hexed = lambda rgb: "#%02x%02x%02x" % rgb  # noqa: E731
    assert THEME_COLOR == hexed(light["volt"])
    assert THEME_COLOR_DARK == hexed(dark["surface"])
    assert MANIFEST_BACKGROUND_COLOR == hexed(light["canvas"])
    assert make_icons.INK == light["ink"] == light["volt-ink"]


def test_dark_theme_color_meta(client):
    from app import THEME_COLOR_DARK
    head = _head(client.get("/login").get_data(as_text=True))
    assert (f'<meta name="theme-color" content="{THEME_COLOR_DARK}" '
            'media="(prefers-color-scheme: dark)" />') in head
