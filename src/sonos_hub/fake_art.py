"""Placeholder cover art for SONOS_HUB_FAKE=1: original pictures drawn here, served as PNGs.

FAKE mode's favorites and Spotify plays point at these, so the README's screenshots and the
end-to-end tests show cover art, on the display too, with no network and nobody's artwork. Each
is drawn from shapes and gradients, once, the first time it is asked for: a sun rising over the
sea, a valve radio, and a vinyl record. Only build_app's FAKE mode serves them (add_route).
"""

import math
import struct
import zlib
from collections.abc import Callable
from functools import cache

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

SIZE = 300  # px a side: over twice the display's 64 dots, as real art is, so it is scaled in steps
COVERS = ("sunrise", "radio", "record")
_PATH = "/api/fake-art/{name}.png"

type Rgb = tuple[float, float, float]


def url(name: str) -> str:
    """Where the hub serves cover `name`: a path on the hub itself."""
    return _PATH.format(name=name)


def add_route(app: FastAPI) -> None:
    """Serve the covers at url(name). FAKE mode's only: the real hub has none."""

    @app.get(_PATH, response_model=None)
    def fake_art(name: str) -> Response:
        if name not in COVERS:
            raise HTTPException(status_code=404)
        return Response(png(name), media_type="image/png")


@cache
def png(name: str) -> bytes:
    """Cover `name` (one of COVERS) as an 8-bit RGB PNG, SIZE × SIZE."""
    paint = _PAINTERS[name]
    rows = []
    for y in range(SIZE):
        v = (y + 0.5) / SIZE
        row = bytearray(1 + 3 * SIZE)  # filter byte 0: none
        for x in range(SIZE):
            r, g, b = paint((x + 0.5) / SIZE, v)
            row[1 + 3 * x : 4 + 3 * x] = bytes(_byte(c) for c in (r, g, b))
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), 9)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", idat) + _chunk(b"IEND")


def _chunk(kind: bytes, data: bytes = b"") -> bytes:
    crc = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)


def _byte(c: float) -> int:
    return max(0, min(255, round(c)))


# -- drawing: u and v run 0-1 across and down ------------------------------------------------


def _mix(a: Rgb, b: Rgb, t: float) -> Rgb:
    """a, moved a share t (clamped to 0-1) of the way to b."""
    t = max(0.0, min(1.0, t))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def _inside(distance: float) -> float:
    """How much of a pixel a shape covers, from how far its centre is past the shape's edge
    (negative inside): a pixel-wide soft edge, so the curves are smooth."""
    return max(0.0, min(1.0, 0.5 - distance * SIZE))


def _box(
    u: float, v: float, left: float, top: float, right: float, bottom: float, r: float
) -> float:
    """How far (u, v) is outside a box with corners rounded by r (negative inside)."""
    dx = max(left + r - u, u - (right - r), 0.0)
    dy = max(top + r - v, v - (bottom - r), 0.0)
    if dx or dy:
        return math.hypot(dx, dy) - r
    return max(left - u, u - right, top - v, v - bottom)


def _sunrise(u: float, v: float) -> Rgb:
    """A striped sun half risen over a dark sea, its light streaking the water."""
    horizon, radius = 0.62, 0.24
    d = math.hypot(u - 0.5, v - horizon)
    if v < horizon:
        sky = _mix((30, 18, 72), (226, 92, 58), (v / horizon) ** 1.6)
        sky = _mix(sky, (240, 140, 90), 0.3 * (1 - (d - radius) / 0.2))  # the glow
        # Bands cut across the sun's lower half, wider toward the horizon.
        k = (v - (horizon - 0.5 * radius)) / (0.5 * radius)
        cut = k > 0 and (v * 22) % 1 < 0.2 + 0.4 * k
        sun = (255, 238, 176) if not cut else sky
        return _mix(sky, sun, _inside(d - radius))
    depth = (v - horizon) / (1 - horizon)
    sea = _mix((36, 44, 96), (10, 14, 38), depth)
    reach = radius * (1.05 - 0.55 * depth) + 0.02 * math.sin(v * 90)
    streak = abs(u - 0.5) < reach and math.sin(v * 130 + 1.3) > 0.1
    return _mix(sea, (255, 170, 90), 0.85 * (1 - depth) + 0.1) if streak else sea


def _radio(u: float, v: float) -> Rgb:
    """A valve radio: a red cabinet with a round speaker grille, a lit dial and two knobs, a
    handle and an aerial, on pale green."""
    colour: Rgb = _mix((178, 222, 208), (140, 196, 182), v)
    # The aerial, then the handle, behind the cabinet.
    ax, ay = 0.88 - u, v - 0.06
    along = (ax * 0.18 + ay * 0.26) / (0.18**2 + 0.26**2)
    if 0 <= along <= 1:
        colour = _mix(colour, (52, 40, 38), _inside(abs(ax * 0.26 - ay * 0.18) / 0.316 - 0.008))
    ring = abs(math.hypot(u - 0.5, v - 0.34) - 0.2)
    if v < 0.34:
        colour = _mix(colour, (52, 40, 38), _inside(ring - 0.022))
    for foot in (0.2, 0.74):
        colour = _mix(colour, (52, 40, 38), _inside(_box(u, v, foot, 0.84, foot + 0.06, 0.88, 0)))
    cabinet = _box(u, v, 0.08, 0.32, 0.92, 0.86, 0.06)
    if cabinet > 1 / SIZE:
        return colour
    body = _mix((206, 58, 44), (150, 36, 30), (v - 0.32) / 0.54)
    # The speaker: dark, with lighter slats.
    grille = math.hypot(u - 0.32, v - 0.59) - 0.19
    slat = (v * 36) % 1 < 0.45
    body = _mix(body, (96, 34, 30) if slat else (34, 24, 24), _inside(grille))
    body = _mix(body, (236, 206, 150), _inside(abs(grille) - 0.012))  # its rim
    # The dial: cream, ticks along it, a needle.
    dial = _box(u, v, 0.58, 0.42, 0.86, 0.58, 0.02)
    face = (250, 232, 178)
    if (u * 40) % 1 < 0.22 and 0.44 < v < 0.48:
        face = (120, 90, 60)
    if abs(u - 0.68) < 0.008:
        face = (200, 40, 30)
    body = _mix(body, face, _inside(dial))
    for kx in (0.64, 0.8):
        knob = math.hypot(u - kx, v - 0.72) - 0.055
        body = _mix(body, (244, 226, 180), _inside(knob))
        body = _mix(body, (60, 44, 40), _inside(math.hypot(u - kx, v - 0.695) - 0.014))
    return _mix(colour, body, _inside(cabinet))


def _record(u: float, v: float) -> Rgb:
    """A vinyl record on mustard yellow: black grooves catching the light, a red label and the
    spindle hole."""
    background: Rgb = _mix((246, 204, 84), (220, 160, 52), (u + v) / 2)
    d = math.hypot(u - 0.5, v - 0.5)
    angle = math.atan2(v - 0.5, u - 0.5)
    groove = 0.5 + 0.5 * math.cos(d * 2 * math.pi / 0.014)
    disc: Rgb = _mix((14, 14, 18), (44, 44, 52), groove)
    sheen = max(0.0, math.cos(2 * (angle + math.pi / 4))) ** 6  # two wedges of light
    disc = _mix(disc, (150, 150, 166), 0.7 * sheen * (d > 0.19))
    label = _mix((226, 72, 52), (196, 50, 40), v)
    if abs(d - 0.1) < 0.006:
        label = (250, 228, 200)
    disc = _mix(disc, label, _inside(d - 0.16))
    disc = _mix(disc, background, _inside(d - 0.022))  # the hole
    return _mix(background, disc, _inside(d - 0.44))


_PAINTERS: dict[str, Callable[[float, float], Rgb]] = {
    "sunrise": _sunrise,
    "radio": _radio,
    "record": _record,
}
