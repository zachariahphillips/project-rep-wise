"""
Phase 2B: generate RepWise's app icons. Pure Python, no image libraries.
Phase R3: the mark is the header's weight plate, in ink on volt.

One set of shapes is drawn into every PNG the manifest and iOS need, plus
an SVG favicon, so the icons can't drift apart. Change the shapes or colors
here and rerun; never hand-edit the outputs.

    python scripts/make_icons.py

Shapes live in a 0..1 unit square. The plate is concentric discs painted in
order (ink, volt, ink, ...), which leaves rings. Rasterizing is exact per
sub-row: each of SUPERSAMPLE rows per pixel gets its covered x-spans
analytically, so edges are anti-aliased without sampling every point.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple, Union

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "static" / "icons"

VOLT = (0xFF, 0x4D, 0x1F)   # --volt (light), the app's theme color
INK = (0x16, 0x13, 0x1F)    # --ink / --volt-ink
BACKGROUND, MARK = VOLT, INK
SUPERSAMPLE = 4


class RoundRect(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float
    r: float

    def span_at(self, y: float) -> Optional[Tuple[float, float]]:
        if not self.y0 <= y <= self.y1:
            return None
        d = max(self.y0 + self.r - y, y - (self.y1 - self.r), 0.0)
        inset = self.r - math.sqrt(max(self.r * self.r - d * d, 0.0)) if d else 0.0
        return self.x0 + inset, self.x1 - inset


class Disc(NamedTuple):
    """A disc centered in the unit square."""
    r: float

    def span_at(self, y: float) -> Optional[Tuple[float, float]]:
        d = abs(y - 0.5)
        if d > self.r:
            return None
        half = math.sqrt(self.r * self.r - d * d)
        return 0.5 - half, 0.5 + half

    def scaled(self, k: float) -> "Disc":
        return Disc(self.r * k)


Shape = Union[RoundRect, Disc]

# The plate macro in templates/_macros.html, simplified to stay legible at
# 32px: a heavy rim, one thin ring, and a hub with the bar hole. Painted in
# order.
PLATE: List[Tuple[Disc, Tuple[int, int, int]]] = [
    (Disc(0.360), MARK),
    (Disc(0.280), BACKGROUND),   # rim
    (Disc(0.225), MARK),
    (Disc(0.195), BACKGROUND),   # thin ring
    (Disc(0.115), MARK),         # hub
    (Disc(0.050), BACKGROUND),   # bar hole
]
HUB_RADIUS = (0.050 + 0.115) / 2   # midway through the hub's ink

FULL_BLEED = RoundRect(0.0, 0.0, 1.0, 1.0, 0.0)
ROUNDED = RoundRect(0.0, 0.0, 1.0, 1.0, 0.22)
# Maskable icons get cropped to as little as a centered circle of radius
# 0.4, so the mark shrinks to stay inside it.
MASKABLE_MARK_SCALE = 0.8


class Icon(NamedTuple):
    filename: str
    size: int
    background: RoundRect
    mark_scale: float = 1.0


ICONS = (
    # Android / desktop "any" icons: shown as-is, so rounded corners.
    Icon("icon-192.png", 192, ROUNDED),
    Icon("icon-512.png", 512, ROUNDED),
    Icon("icon-maskable-512.png", 512, FULL_BLEED, MASKABLE_MARK_SCALE),
    # iOS rounds the corners itself and fills transparency with black.
    Icon("apple-touch-icon.png", 180, FULL_BLEED),
    Icon("icon-32.png", 32, ROUNDED),
)


def _coverage(shapes: List[Shape], size: int) -> List[List[float]]:
    """Fraction of each pixel covered by the union of shapes."""
    grid = [[0.0] * size for _ in range(size)]
    weight = 1.0 / SUPERSAMPLE
    for py in range(size):
        row = grid[py]
        for sub in range(SUPERSAMPLE):
            y = (py + (sub + 0.5) / SUPERSAMPLE) / size
            spans = sorted(s for s in (shape.span_at(y) for shape in shapes) if s)
            merged: List[List[float]] = []
            for a, b in spans:
                if merged and a <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], b)
                else:
                    merged.append([a, b])
            for a, b in merged:
                a, b = max(a * size, 0.0), min(b * size, float(size))
                for px in range(int(a), min(int(math.ceil(b)), size)):
                    covered = min(b, px + 1) - max(a, px)
                    if covered > 0:
                        row[px] += covered * weight
    return grid


def render(icon: Icon) -> bytes:
    """Raw RGBA rows (each prefixed with PNG filter byte 0)."""
    bg = _coverage([icon.background], icon.size)
    layers = [(_coverage([disc.scaled(icon.mark_scale)], icon.size), color)
              for disc, color in PLATE]
    out = bytearray()
    for y in range(icon.size):
        out.append(0)
        for x in range(icon.size):
            # The plate sits inside the background, so it only blends color.
            rgb = [float(c) for c in BACKGROUND]
            for coverage, color in layers:
                m = min(coverage[y][x], 1.0)
                if m:
                    rgb = [c * (1 - m) + c_layer * m for c, c_layer in zip(rgb, color)]
            out.extend(round(c) for c in rgb)
            out.append(round(min(bg[y][x], 1.0) * 255))
    return bytes(out)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def encode_png(size: int, raw: bytes) -> bytes:
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b""))


def _svg_rect(s: RoundRect, fill: str) -> str:
    n = lambda v: f"{v * 100:g}"  # noqa: E731
    return (f'<rect x="{n(s.x0)}" y="{n(s.y0)}" width="{n(s.x1 - s.x0)}" '
            f'height="{n(s.y1 - s.y0)}" rx="{n(s.r)}" fill="{fill}"/>')


def favicon_svg() -> str:
    hexcolor = lambda c: "#%02x%02x%02x" % c  # noqa: E731
    parts = [_svg_rect(ROUNDED, hexcolor(BACKGROUND))]
    parts += [f'<circle cx="50" cy="50" r="{disc.r * 100:g}" fill="{hexcolor(color)}"/>'
              for disc, color in PLATE]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            + "".join(parts) + "</svg>\n")


def build() -> Dict[str, bytes]:
    files = {icon.filename: encode_png(icon.size, render(icon)) for icon in ICONS}
    files["favicon.svg"] = favicon_svg().encode()
    return files


def main() -> int:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in build().items():
        (ICON_DIR / name).write_bytes(data)
        print(f"wrote static/icons/{name} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
