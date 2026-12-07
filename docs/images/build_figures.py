#!/usr/bin/env python3
"""Build the README's three diagrams into this folder.

    python3 docs/images/build_figures.py

  architecture.svg            what runs where, and which way each kind of message flows
  tap-sequence.svg            one tap on a phone, through the hub to the speaker and back
  discovery-and-recovery.svg  finding speakers on demand, and how the hub stays up

House style: white background, the Segoe UI stack, one `context-stroke` arrowhead, rounded boxes
with a colored accent bar. Connectors are orthogonal and routed so that none cross.

Every figure is checked before it is written, with text widths estimated generously
(0.6 x font size per character): everything at least PAD px inside the frame, no text on text,
text either well inside a box or clear of it, no text on a connector, boxes nested or 8 px
apart, no connector through a box that is not a container, and no flat crossing of two
connectors (a crossing needs a step-over: `hop_h`). A failed check stops the build.

Standard library only.
"""

import os
import sys
from itertools import combinations, pairwise

OUT = os.path.dirname(os.path.abspath(__file__))

INK = "#1a1a1a"
MUTE = "#5b6570"
FAINT = "#8a929b"
RULE = "#dfe3e7"
PANEL = "#f8f8f8"
RED = "#C74634"
REDSOFT = "#fdf6f5"
GREEN = "#16a34a"
BLUE = "#2563eb"
SLATE = "#334155"
FONT = "'Segoe UI',system-ui,-apple-system,sans-serif"

PAD = 16  # nothing may come nearer the frame than this
GAP = 8  # between boxes, and between a box and text outside it
TEXT_PAD = 6  # between text and the box it is in (on estimated widths, so really more)
ARROW_TIP = 1.05  # the arrowhead's tip passes the line's end by this x stroke width


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# -- the drawing helpers (strings only) ------------------------------------------------------


def head(w, h, title):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" font-family="{FONT}" role="img" aria-label="{esc(title)}">\n'
        f"  <title>{esc(title)}</title>\n"
        f"  <defs>\n"
        f'    <marker id="ar" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" '
        f'markerHeight="7" orient="auto-start-reverse">\n'
        f'      <path d="M0,0 L10,5 L0,10 Z" fill="context-stroke"/>\n'
        f"    </marker>\n  </defs>\n"
        f'  <rect width="100%" height="100%" fill="#ffffff"/>\n'
    )


def foot():
    return "</svg>\n"


def T(x, y, s, size=12, fill=INK, w=None, anchor="start", italic=False):
    a = f' text-anchor="{anchor}"' if anchor else ""
    wt = f' font-weight="{w}"' if w else ""
    it = ' font-style="italic"' if italic else ""
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}"{wt}{it}{a}>{esc(s)}</text>\n'


def box(x, y, w, h, stroke, fill="#ffffff", rx=6, sw=1.6, accent=None, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" ry="{rx}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"{d}/>\n'
    )
    if accent:
        # Inset by half the stroke, so the bar sits inside the border's rounded corners.
        out += (
            f'<rect x="{x + sw / 2}" y="{y + rx / 2}" width="4" height="{h - rx}" '
            f'fill="{accent}"/>\n'
        )
    return out


def line(x1, y1, x2, y2, stroke, sw=1.6, dash=None, marker=False, opacity=None, start=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    m = ' marker-end="url(#ar)"' if marker else ""
    s = ' marker-start="url(#ar)"' if start else ""
    o = f' opacity="{opacity}"' if opacity is not None else ""
    return (
        f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{stroke}" '
        f'stroke-width="{sw}"{d}{m}{s}{o}/>\n'
    )


def hop_h(x1, y, x2, hops, stroke, sw=1.8, marker=True, r=6):
    """A horizontal connector x1->x2 at y that steps over each vertical line at x in `hops`."""
    pts = sorted(hops, key=lambda hx: hx if x2 >= x1 else -hx)
    d = f"M {x1},{y} "
    for hx in pts:
        if min(x1, x2) + r < hx < max(x1, x2) - r:
            if x2 >= x1:
                d += f"L {hx - r},{y} A {r},{r} 0 0 1 {hx + r},{y} "
            else:
                d += f"L {hx + r},{y} A {r},{r} 0 0 0 {hx - r},{y} "
    d += f"L {x2},{y}"
    m = ' marker-end="url(#ar)"' if marker else ""
    return f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{sw}"{m}/>\n'


def polyline(points, stroke, sw=1.6, dash=None, marker=True):
    d = " ".join(("M" if i == 0 else "L") + f" {x},{y}" for i, (x, y) in enumerate(points))
    da = f' stroke-dasharray="{dash}"' if dash else ""
    m = ' marker-end="url(#ar)"' if marker else ""
    return (
        f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{sw}" '
        f'stroke-linejoin="round"{da}{m}/>\n'
    )


# -- a figure: the helpers above, with the geometry kept for the checks ------------------------


def text_width(s, size, bold=False):
    return len(s) * size * 0.6 * (1.06 if bold else 1.0)


def _pull_back(p, q, by):
    """Point q moved `by` px back toward p (p -> q is horizontal or vertical)."""
    (x1, y1), (x2, y2) = p, q
    if x1 == x2:
        return (x2, y2 - by if y2 > y1 else y2 + by)
    return (x2 - by if x2 > x1 else x2 + by, y2)


class Fig:
    def __init__(self, name, w, h, title):
        self.name, self.w, self.h = name, w, h
        self.svg = [head(w, h, title)]
        self.texts = []  # (x0, y0, x1, y1, string)
        self.boxes = []  # (x0, y0, x1, y1, container, label)
        self.segs = []  # (x1, y1, x2, y2, hops, label)
        self.marks = []  # (x0, y0, x1, y1): every drawn extent, for the frame check

    # drawing

    def text(self, x, y, s, size=10, fill=INK, w=None, anchor="start", italic=False):
        self.svg.append(T(x, y, s, size, fill, w, anchor, italic))
        width = text_width(s, size, bool(w))
        x0 = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
        bbox = (x0, y - 0.78 * size, x0 + width, y + 0.24 * size)
        self.texts.append((*bbox, s))
        self.marks.append(bbox)

    def runs(self, x, y, parts, size=10, anchor="start"):
        """One line in several styles: parts of (string, fill, weight)."""
        spans = "".join(
            f'<tspan fill="{fill}"' + (f' font-weight="{w}"' if w else "") + f">{esc(s)}</tspan>"
            for s, fill, w in parts
        )
        self.svg.append(
            f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}">{spans}</text>\n'
        )
        width = sum(text_width(s, size, bool(w)) for s, _, w in parts)
        x0 = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
        bbox = (x0, y - 0.78 * size, x0 + width, y + 0.24 * size)
        self.texts.append((*bbox, "".join(s for s, _, _ in parts)))
        self.marks.append(bbox)

    def lines(self, x, y, rows, anchor="middle", leading=None):
        """Stacked text: rows of (string, size, fill, weight), the first baseline at y."""
        for s, size, fill, weight in rows:
            self.text(x, y, s, size, fill, weight, anchor)
            y += leading or size * 1.5

    def box(
        self,
        x,
        y,
        w,
        h,
        stroke,
        fill="#ffffff",
        rx=6,
        sw=1.6,
        accent=None,
        dash=None,
        container=False,
        label="",
    ):
        self.svg.append(box(x, y, w, h, stroke, fill, rx, sw, accent, dash))
        self.boxes.append((x, y, x + w, y + h, container, label or f"box@{x},{y}"))
        self.marks.append((x - sw / 2, y - sw / 2, x + w + sw / 2, y + h + sw / 2))

    def diamond(self, cx, cy, hw, hh, stroke, fill="#ffffff", sw=1.6, label=""):
        pts = f"{cx},{cy - hh} {cx + hw},{cy} {cx},{cy + hh} {cx - hw},{cy}"
        self.svg.append(
            f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
            f'stroke-linejoin="round"/>\n'
        )
        self.boxes.append((cx - hw, cy - hh, cx + hw, cy + hh, False, label or "diamond"))
        self.marks.append((cx - hw - sw, cy - hh - sw, cx + hw + sw, cy + hh + sw))

    def path(
        self, points, stroke, sw=1.6, dash=None, marker=True, start=False, label="", check=True
    ):
        """An orthogonal connector through `points`; with `marker` its head lands on the last
        point, with `start` a head on the first point too."""
        pts = [tuple(p) for p in points]
        drawn = list(pts)
        if marker:
            drawn[-1] = _pull_back(pts[-2], pts[-1], ARROW_TIP * sw)
        if start:
            drawn[0] = _pull_back(pts[1], pts[0], ARROW_TIP * sw)
        if len(drawn) == 2:
            (x1, y1), (x2, y2) = drawn
            self.svg.append(line(x1, y1, x2, y2, stroke, sw, dash, marker, start=start))
        else:
            self.svg.append(polyline(drawn, stroke, sw, dash, marker))
        for (x1, y1), (x2, y2) in pairwise(pts):
            if x1 != x2 and y1 != y2:
                raise ValueError(f"{self.name}: diagonal connector {label} {pts}")
            if check:
                self.segs.append((x1, y1, x2, y2, (), label))
        head_r = 3.5 * sw  # the arrowhead's half width
        for x, y in pts:
            self.marks.append((x - head_r, y - head_r, x + head_r, y + head_r))

    def arrow(self, x1, y1, x2, y2, stroke, sw=1.6, dash=None, start=False, label=""):
        self.path([(x1, y1), (x2, y2)], stroke, sw, dash, True, start, label)

    def hop_h(self, x1, y, x2, hops, stroke, sw=1.8, marker=True, r=6, label=""):
        end = _pull_back((x1, y), (x2, y), ARROW_TIP * sw)[0] if marker else x2
        self.svg.append(hop_h(x1, y, end, hops, stroke, sw, marker, r))
        self.segs.append((x1, y, x2, y, tuple(hops), label))
        self.marks.append((min(x1, x2), y - r - sw, max(x1, x2), y + 3.5 * sw))

    def guide(self, x1, y1, x2, y2, stroke=FAINT, sw=1.2, dash="3 4", label="guide"):
        """A line that is not a connector (a lifeline, a divider): checked, never an arrow."""
        self.svg.append(line(x1, y1, x2, y2, stroke, sw, dash))
        self.segs.append((x1, y1, x2, y2, (), label))
        self.marks.append((min(x1, x2) - sw, min(y1, y2) - sw, max(x1, x2) + sw, max(y1, y2) + sw))

    def raw(self, svg, extent):
        self.svg.append(svg)
        self.marks.append(extent)

    # checking

    def problems(self):
        out = []
        w, h = self.w, self.h
        for x0, y0, x1, y1 in self.marks:
            if x0 < PAD or y0 < PAD or x1 > w - PAD or y1 > h - PAD:
                out.append(f"outside the {PAD} px frame: ({x0:.0f},{y0:.0f})-({x1:.0f},{y1:.0f})")

        for a, b in combinations(self.texts, 2):
            if _overlap(a, b, 1):
                out.append(f"text on text: {a[4]!r} / {b[4]!r}")

        for t in self.texts:
            for b in self.boxes:
                if _overlap(t, b, 0):
                    if not _inside(t, b, TEXT_PAD, 4):
                        out.append(f"text not well inside {b[5]}: {t[4]!r}")
                elif _overlap(t, b, GAP - 2):
                    out.append(f"text too near {b[5]}: {t[4]!r}")
            for s in self.segs:
                if _seg_hits(s, t, 2):
                    out.append(f"text on a line ({s[5]}): {t[4]!r}")
                elif s[0] == s[2] and _seg_hits(
                    s, (t[0] - GAP + 0.5, t[1], t[2] + GAP - 0.5, t[3]), 0
                ):
                    out.append(f"text nearer than {GAP} px beside a line ({s[5]}): {t[4]!r}")

        for a, b in combinations(self.boxes, 2):
            if _inside(a, b, 0, 0) or _inside(b, a, 0, 0):
                inner, outer = (a, b) if _inside(a, b, 0, 0) else (b, a)
                if not _inside(inner, outer, GAP - 2, GAP - 2):
                    out.append(f"{inner[5]} too near the edge of {outer[5]}")
            elif _overlap(a, b, 0):
                out.append(f"boxes overlap: {a[5]} / {b[5]}")
            elif _overlap(a, b, GAP):
                out.append(f"boxes nearer than {GAP} px: {a[5]} / {b[5]}")

        for s in self.segs:
            for b in self.boxes:
                if not b[4] and _seg_hits(s, b, -1.5):
                    out.append(f"line through {b[5]}: {s[5]}")

        for a, b in combinations(self.segs, 2):
            point = _crossing(a, b)
            if point is not None:
                hopped = (a[1] == a[3] and point[0] in a[4]) or (b[1] == b[3] and point[0] in b[4])
                if not hopped:
                    out.append(f"flat crossing at {point}: {a[5]} / {b[5]}")
        return out

    def write(self):
        found = self.problems()
        if found:
            print(f"{self.name}: {len(found)} problem(s)", file=sys.stderr)
            for p in found:
                print("  " + p, file=sys.stderr)
            raise SystemExit(1)
        path = os.path.join(OUT, self.name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(self.svg) + foot())
        print(f"wrote {path} ({self.w}x{self.h}), checks passed")


def _overlap(a, b, margin):
    """Whether rectangles a and b (x0, y0, x1, y1, ...) come within `margin` of each other."""
    return not (
        a[2] + margin <= b[0]
        or b[2] + margin <= a[0]
        or a[3] + margin <= b[1]
        or b[3] + margin <= a[1]
    )


def _inside(a, b, pad_x, pad_y):
    """Whether rectangle a lies inside b with at least the given padding."""
    return (
        a[0] >= b[0] + pad_x
        and a[2] <= b[2] - pad_x
        and a[1] >= b[1] + pad_y
        and a[3] <= b[3] - pad_y
    )


def _seg_hits(seg, rect, margin):
    """Whether an axis-aligned segment passes through `rect` grown by `margin` (shrunk if < 0)."""
    x1, y1, x2, y2 = seg[:4]
    rx0, ry0, rx1, ry1 = rect[0] - margin, rect[1] - margin, rect[2] + margin, rect[3] + margin
    sx0, sx1, sy0, sy1 = min(x1, x2), max(x1, x2), min(y1, y2), max(y1, y2)
    return (
        sx1 > rx0 and sx0 < rx1 and sy1 > ry0 and sy0 < ry1 if (sx0 != sx1 or sy0 != sy1) else False
    )


def _crossing(a, b, end_tolerance=1.0):
    """Where a horizontal and a vertical segment cross, away from both their ends; else None.
    Collinear segments that overlap count as crossing too."""
    ax1, ay1, ax2, ay2 = a[:4]
    bx1, by1, bx2, by2 = b[:4]
    a_h, b_h = ay1 == ay2, by1 == by2
    if a_h == b_h:  # parallel: only an overlap on the same line is a problem
        if a_h and ay1 == by1:
            lo, hi = max(min(ax1, ax2), min(bx1, bx2)), min(max(ax1, ax2), max(bx1, bx2))
            return (lo, ay1) if hi - lo > end_tolerance else None
        if not a_h and ax1 == bx1:
            lo, hi = max(min(ay1, ay2), min(by1, by2)), min(max(ay1, ay2), max(by1, by2))
            return (ax1, lo) if hi - lo > end_tolerance else None
        return None
    hseg, vseg = (a, b) if a_h else (b, a)
    hx0, hx1 = sorted((hseg[0], hseg[2]))
    vy0, vy1 = sorted((vseg[1], vseg[3]))
    x, y = vseg[0], hseg[1]
    if (
        hx0 + end_tolerance < x < hx1 - end_tolerance
        and vy0 + end_tolerance < y < vy1 - end_tolerance
    ):
        return (x, y)
    return None


# -- Figure 1: architecture ------------------------------------------------------------------


def fig_architecture():
    f = Fig("architecture.svg", 812, 664, "sonos-hub architecture")
    f.text(24, 34, "ARCHITECTURE", 13, RED, 700)
    f.text(
        24,
        54,
        "One container on your LAN, between browsers and speakers. "
        "It goes online only for Spotify, song tempos and cover art.",
        10.5,
        MUTE,
    )

    # Browsers
    f.box(236, 76, 528, 52, SLATE, accent=SLATE, label="browsers")
    f.text(252, 98, "Browsers", 12, INK, 700)
    f.text(252, 114, "on the LAN, any number", 10, MUTE)
    for x, name in ((452, "Phone"), (552, "PC"), (652, "TV")):
        f.box(x, 88, 84, 28, SLATE, PANEL, rx=5, sw=1.2, label=name)
        f.text(x + 42, 106, name, 11, SLATE, 600, "middle")

    # What the hub asks online: Spotify's Web API (only when a Client ID is set), song tempos from
    # Deezer (unless Settings turns it off), and the display's art (Spotify's images, station logos)
    f.box(24, 76, 172, 74, SLATE, accent=SLATE, label="online")
    f.text(40, 96, "Online services", 12, INK, 700)
    f.lines(
        40,
        112,
        [
            ("Spotify · optional", 10, MUTE, None),
            ("Deezer · song tempos", 10, MUTE, None),
            ("cover art, station logos", 10, MUTE, None),
        ],
        "start",
        leading=14,
    )

    # The container
    f.box(24, 160, 764, 376, RED, rx=10, sw=1.8, container=True, label="container")
    f.text(40, 186, "sonos-hub", 13, RED, 700)
    f.text(40, 204, "one Docker container", 10, MUTE)
    f.text(40, 218, "host network", 10, MUTE)

    f.box(236, 180, 528, 32, SLATE, PANEL, accent=RED, label="guard")
    f.runs(
        500,
        200,
        [
            ("Host / Origin guard:", INK, 700),
            (" unknown Host → 400 · cross-site Origin → 403", SLATE, None),
        ],
        10.5,
        "middle",
    )

    f.box(236, 240, 228, 68, SLATE, accent=BLUE, label="REST")
    f.lines(
        350,
        262,
        [
            ("REST  /api/*", 12, INK, 700),
            ("commands · favorites · stations", 10, MUTE, None),
            ("queue · alarms · Spotify · Discover", 10, MUTE, None),
        ],
        leading=16,
    )
    f.box(536, 240, 228, 68, SLATE, accent=GREEN, label="WS")
    f.lines(
        650,
        262,
        [
            ("WebSocket  /ws", 12, INK, 700),
            ("full state on connect & change", 10, MUTE, None),
            ("a ping after 20 s of quiet", 10, MUTE, None),
        ],
        leading=16,
    )

    f.box(236, 340, 228, 88, SLATE, accent=SLATE, container=True, label="seam")
    f.text(350, 358, "SonosGateway  (the seam)", 11, INK, 700, "middle")
    f.box(244, 368, 102, 44, SLATE, rx=5, sw=1.2, label="SocoGateway")
    f.lines(295, 386, [("SocoGateway", 10, INK, 700), ("real speakers", 9, MUTE, None)], leading=14)
    f.box(354, 368, 102, 44, SLATE, rx=5, sw=1.2, label="FakeGateway")
    f.lines(405, 386, [("FakeGateway", 10, INK, 700), ("tests & demos", 9, MUTE, None)], leading=14)

    f.box(536, 340, 228, 88, SLATE, accent=GREEN, label="StateHub")
    f.lines(
        650,
        361,
        [
            ("StateHub", 12, INK, 700),
            ("coalesces bursts into one refresh", 10, MUTE, None),
            ("reconciles every 60 s", 10, MUTE, None),
            ("pushes changes to every screen", 10, MUTE, None),
        ],
        leading=15.5,
    )

    f.box(245, 460, 100, 52, SLATE, accent=BLUE, label="SoCo")
    f.lines(295, 482, [("SoCo", 12, INK, 700), ("SOAP client", 9.5, MUTE, None)], leading=16)
    f.box(570, 460, 160, 52, SLATE, accent=RED, label="listener")
    f.lines(
        650,
        482,
        [("UPnP event listener", 11, INK, 700), ("port 1401 (SoCo's)", 9.5, MUTE, None)],
        leading=16,
    )

    f.box(48, 240, 148, 188, SLATE, accent=SLATE, label="SQLite")
    f.lines(124, 270, [("SQLite", 12, INK, 700), ("/data/hub.db", 9.5, MUTE, None)], leading=16)
    f.lines(
        124,
        318,
        [("speakers, by UUID", 10, INK, None), ("saved by Discover", 9, MUTE, None)],
        leading=14,
    )
    f.lines(
        124,
        356,
        [("radio stations", 10, INK, None), ("added in Settings", 9, MUTE, None)],
        leading=14,
    )
    f.lines(
        124,
        394,
        [("Spotify sign-in", 10, INK, None), ("owner-only file", 9, MUTE, None)],
        leading=14,
    )

    # Connectors: blue commands and reads, green state pushed out, red events, dashed storage.
    f.arrow(350, 128, 350, 180, BLUE, label="browser→guard")
    f.text(358, 150, "HTTP :8080", 9.5, BLUE)
    f.arrow(350, 212, 350, 240, BLUE, label="guard→REST")
    f.arrow(650, 240, 650, 212, GREEN, label="WS→guard")
    f.arrow(650, 180, 650, 128, GREEN, label="guard→browser")
    f.text(658, 150, "live state", 9.5, GREEN)

    f.path([(236, 256), (216, 256), (216, 102), (196, 102)], BLUE, label="REST→online")
    f.text(206, 226, "HTTPS", 9.5, BLUE, None, "end")
    f.arrow(350, 308, 350, 340, BLUE, label="REST→seam")
    f.text(358, 328, "commands", 9, BLUE)
    f.path([(464, 274), (500, 274), (500, 356), (536, 356)], BLUE, label="refresh")
    f.text(508, 326, "refresh", 9, BLUE)
    f.arrow(536, 392, 464, 392, BLUE, label="snapshot")
    f.text(500, 382, "snapshot()", 9, BLUE, None, "middle")
    f.arrow(650, 340, 650, 308, GREEN, label="StateHub→WS")
    f.text(658, 328, "every change", 9, GREEN)

    f.arrow(295, 412, 295, 460, BLUE, label="SocoGateway→SoCo")
    f.arrow(295, 512, 295, 576, BLUE, label="SoCo→speakers")
    f.text(303, 558, "SOAP calls → :1400", 9.5, BLUE)
    f.arrow(650, 576, 650, 512, RED, label="speakers→listener")
    f.text(658, 558, "UPnP events → :1401", 9.5, RED)
    f.arrow(650, 460, 650, 428, RED, label="listener→StateHub")
    f.text(658, 448, "notify()", 9, RED)

    f.arrow(196, 274, 236, 274, SLATE, sw=1.4, dash="4 3", start=True, label="SQLite↔REST")
    f.arrow(196, 392, 236, 392, SLATE, sw=1.4, dash="4 3", label="SQLite→seam")

    # Speakers
    f.box(236, 576, 528, 64, SLATE, accent=SLATE, label="speakers")
    f.text(252, 602, "Sonos S1 speakers", 12, INK, 700)
    f.text(252, 618, "their own local API · no cloud, no keys", 10, MUTE)
    for x, wd, name in ((508, 64, "Play:3"), (580, 64, "Play:5"), (660, 88, "Connect:Amp")):
        f.box(x, 594, wd, 28, SLATE, PANEL, rx=5, sw=1.2, label=name)
        f.text(x + wd / 2, 612, name, 10, SLATE, 600, "middle")

    # Legend
    for i, (name, color, dash) in enumerate(
        (
            ("commands and reads", BLUE, None),
            ("state pushed to screens", GREEN, None),
            ("speaker events", RED, None),
            ("storage", SLATE, "4 3"),
        )
    ):
        y = 584 + i * 16
        f.raw(line(24, y - 4, 46, y - 4, color, 1.8, dash), (24, y - 5, 46, y - 3))
        f.text(54, y, name, 10, MUTE)
    return f


# -- Figure 2: a tap, end to end -------------------------------------------------------------


def fig_tap_sequence():
    f = Fig("tap-sequence.svg", 960, 840, "A tap, end to end")
    f.text(24, 34, "A TAP, END TO END", 13, RED, 700)
    f.text(24, 52, "Pausing a group from your phone. Time runs downward.", 10.5, MUTE)

    lanes = [
        ("Browsers", "phone · PC · TV"),
        ("API", "FastAPI on :8080"),
        ("StateHub", "+ WebSocket /ws"),
        ("Event listener", "port 1401"),
        ("Gateway", "SocoGateway + SoCo"),
        ("Speaker", "S1, port 1400"),
    ]
    X = [90 + 140 * i for i in range(len(lanes))]
    top, bottom = 136, 756

    # A bracket over the lanes that run inside the hub.
    bx0, bx1 = X[1] - 62, X[4] + 62
    f.guide(bx0, 86, bx0, 80, RED, 1.4, None, label="bracket")
    f.guide(bx0, 80, bx1, 80, RED, 1.4, None, label="bracket")
    f.guide(bx1, 80, bx1, 86, RED, 1.4, None, label="bracket")
    f.text(440, 73, "inside sonos-hub (one container)", 10, RED, 700, "middle")
    for x, (name, sub) in zip(X, lanes):
        f.box(x - 62, 92, 124, 44, SLATE, accent=RED if x in X[1:5] else SLATE, label=name)
        f.lines(x, 110, [(name, 11, INK, 700), (sub, 9.5, MUTE, None)], leading=15)

    messages = []  # (y, from lane, to lane, color, dash, label, label x, width)

    def msg(y, a, b, label, color=BLUE, dash=None, lx=None, sw=1.6):
        """A message from lane a to lane b; a dashed one is a reply, in slate."""
        color = SLATE if dash else color
        messages.append((y, X[a], X[b]))
        f.arrow(X[a], y, X[b], y, color, sw=sw, dash=dash, label=label)
        if lx is None:
            lx = (X[a] + X[b]) / 2
        f.text(lx, y - 7, label, 9.5, color, None, "middle")

    notes = []  # (x0, y0, x1, y1)

    def note(cx, y, w, rows, accent):
        h = 14 * len(rows) + 14
        f.box(cx - w / 2, y, w, h, SLATE, PANEL, rx=5, sw=1.2, accent=accent, label=rows[0][0])
        f.lines(cx + 2, y + 17, rows, leading=14)
        notes.append((cx - w / 2, y, cx + w / 2, y + h))

    note(
        X[0],
        152,
        136,
        [
            ("You tap Pause", 10, INK, 700),
            ("the button flips", 9.5, MUTE, None),
            ("at once (optimistic)", 9.5, MUTE, None),
        ],
        BLUE,
    )
    msg(232, 0, 1, "POST …/pause")
    msg(264, 1, 4, "pause(coord)", lx=(X[1] + X[2]) / 2)
    msg(296, 4, 5, "SOAP Pause")
    msg(322, 5, 4, "OK", dash="4 3")
    msg(354, 1, 2, "refresh()")
    msg(386, 2, 4, "snapshot()", lx=(X[2] + X[3]) / 2)
    msg(412, 4, 5, "SOAP reads")
    msg(438, 5, 4, "each room's state", dash="4 3")
    msg(464, 4, 2, "the new state", dash="4 3", lx=(X[2] + X[3]) / 2)
    msg(496, 2, 0, "state over /ws", GREEN, lx=(X[1] + X[2]) / 2, sw=2)
    msg(528, 1, 0, "204 No Content", dash="4 3")
    msg(568, 5, 3, "UPnP event", RED, lx=(X[4] + X[5]) / 2, sw=1.8)
    msg(600, 3, 2, "notify()", RED)
    note(
        X[2],
        618,
        150,
        [("0.2 s debounce, then", 9.5, INK, None), ("refresh() + snapshot()", 9.5, INK, None)],
        GREEN,
    )
    msg(688, 2, 0, "state, if changed", GREEN, lx=(X[1] + X[2]) / 2, sw=2)
    note(
        X[0],
        704,
        136,
        [("Every open screen", 10, INK, 700), ("shows Paused", 9.5, MUTE, None)],
        GREEN,
    )

    # Lifelines, broken wherever a message or a note passes over them.
    for x in X:
        gaps = [(y - 7, y + 6) for y, a, b in messages if min(a, b) + 1 < x < max(a, b) - 1]
        gaps += [(y0 - 4, y1 + 4) for x0, y0, x1, y1 in notes if x0 < x < x1]
        y = top
        for g0, g1 in sorted(gaps):
            if g0 > y:
                f.guide(x, y, x, g0, label=f"lifeline {x}")
            y = max(y, g1)
        if y < bottom:
            f.guide(x, y, x, bottom, label=f"lifeline {x}")

    # The latency bracket, beside the speaker's lane.
    f.raw(
        polyline([(876, 568), (884, 568), (884, 688), (876, 688)], SLATE, 1.4, marker=False),
        (875, 567, 885, 689),
    )
    f.text(892, 628, "≈ 0.4 s", 11, RED, 700)
    f.text(892, 642, "measured", 9, MUTE)

    for i, s in enumerate(
        (
            (
                "Optimistic UI: the tapped button shows its new state at once; once the request settles, "
                "the hub's state wins."
            ),
            (
                "The API refreshes right after every command, so the screens don't wait for the speaker's "
                "event."
            ),
            (
                "The event path also brings changes made anywhere else (the Sonos app, the speaker's own "
                "buttons): about 0.4 s from speaker to every screen."
            ),
        )
    ):
        f.text(24, 784 + 15 * i, s, 10, MUTE)
    return f


# -- Figure 3: discovery and recovery --------------------------------------------------------


def fig_discovery():
    f = Fig("discovery-and-recovery.svg", 960, 604, "Finding speakers, and staying up")
    f.text(24, 34, "FINDING SPEAKERS, AND STAYING UP", 13, RED, 700)
    f.text(24, 52, "Discovery runs only when you ask; everything else heals itself.", 10.5, MUTE)
    f.guide(480, 72, 480, 580, RULE, 1.4, "3 5", label="divider")

    # Left: Discover, on demand
    f.text(24, 84, "DISCOVER, ON DEMAND", 11, SLATE, 700)

    def step(x, y, w, h, title, sub, accent, size=11):
        f.box(x, y, w, h, SLATE, accent=accent, label=title)
        f.lines(
            x + w / 2 + 2, y + 20, [(title, size, INK, 700), (sub, 9.5, MUTE, None)], leading=16
        )

    step(24, 100, 272, 48, "You tap Discover speakers", "Settings → POST /api/discover", BLUE)
    f.arrow(160, 148, 160, 176, BLUE, label="L1→L2")
    step(24, 176, 272, 48, "SSDP multicast", "SoCo asks the LAN and waits 2 s", BLUE)
    f.arrow(160, 224, 160, 248, BLUE, label="L2→D")
    f.diamond(160, 284, 84, 36, SLATE, label="any?")
    f.text(160, 288, "anyone answer?", 10, INK, 700, "middle")
    f.arrow(160, 320, 160, 360, GREEN, label="yes")
    f.text(168, 344, "yes", 9.5, GREEN)
    f.arrow(244, 284, 320, 284, RED, label="no")
    f.text(282, 276, "no", 9.5, RED, None, "middle")
    f.box(320, 252, 136, 64, SLATE, accent=RED, label="scan")
    f.lines(
        390,
        272,
        [
            ("Scan the subnet", 10.5, INK, 700),
            ("TCP :1400, every host", 9, MUTE, None),
            ("64 at a time", 9, MUTE, None),
        ],
        leading=14,
    )
    f.arrow(388, 316, 388, 360, BLUE, label="scan→L4")
    step(
        24,
        360,
        432,
        48,
        "Read each speaker's device_description.xml",
        "on port 1400: UUID · room name · model",
        SLATE,
        10.5,
    )
    f.arrow(240, 408, 240, 432, BLUE, label="L4→L5")
    step(
        24,
        432,
        432,
        48,
        "Save to SQLite, keyed by UUID",
        "a speaker found at a new IP updates its row",
        SLATE,
    )
    f.arrow(240, 480, 240, 504, BLUE, label="L5→L6")
    step(
        24,
        504,
        432,
        48,
        "Load the gateway, then refresh",
        "events resubscribed · every screen shows the rooms",
        GREEN,
    )

    # Right: staying up
    f.text(504, 84, "AFTER A RESTART", 11, SLATE, 700)

    def small(x, y, w, h, title, sub, accent):
        f.box(x, y, w, h, SLATE, accent=accent, label=title)
        f.lines(x + w / 2 + 2, y + 20, [(title, 10.5, INK, 700), (sub, 9, MUTE, None)], leading=15)

    small(504, 100, 128, 48, "Hub starts", "restart, redeploy", SLATE)
    f.arrow(632, 124, 656, 124, BLUE, label="A1→A2")
    small(656, 100, 128, 48, "Cached speakers", "SQLite, no scan", SLATE)
    f.arrow(784, 124, 808, 124, BLUE, label="A2→A3")
    small(808, 100, 128, 48, "Read the house", "then subscribe", GREEN)

    f.text(504, 180, "A SPEAKER DROPS OFF", 11, SLATE, 700)

    def card(x, y, title, sub, accent):
        f.box(x, y, 200, 52, SLATE, accent=accent, label=title)
        f.lines(x + 102, y + 21, [(title, 10.5, INK, 700), (sub, 9.5, MUTE, None)], leading=16)

    card(504, 196, "Doesn't answer in 3 s", "shown offline, marked down", RED)
    card(736, 196, "Readings skip it", "no 3 s wait on each refresh", SLATE)
    card(736, 288, "Reconcile, every 60 s", "asks again after a 30 s back-off", BLUE)
    card(504, 288, "It answers", "back online, resubscribed", GREEN)
    f.arrow(704, 222, 736, 222, RED, label="B1→B2")
    f.arrow(800, 248, 800, 288, BLUE, label="B2→B3")
    f.arrow(900, 288, 900, 248, RED, dash="4 3", label="B3→B2")
    f.text(892, 272, "still down", 9, RED, None, "end")
    f.arrow(736, 314, 704, 314, GREEN, label="B3→B4")
    f.text(
        504, 364, "UPnP subscriptions last 10 min and renew themselves; one that lapses", 9.5, MUTE
    )
    f.text(
        504,
        378,
        "(say, a rebooted speaker) is remade at the next refresh: self-healing.",
        9.5,
        MUTE,
    )

    f.text(504, 410, "A BROWSER'S CONNECTION", 11, SLATE, 700)
    card(504, 424, "Nothing for 45 s?", "reconnect at once", GREEN)
    card(736, 424, "Socket closed", "or a connect failed", RED)
    f.arrow(796, 476, 796, 500, BLUE, label="C2→C3")
    f.box(504, 500, 432, 44, SLATE, accent=BLUE, container=True, label="reconnect")
    f.text(522, 526, "Reconnect after", 10.5, INK, 700)
    chips = [
        (636, 40, "1 s"),
        (692, 40, "2 s"),
        (748, 40, "5 s"),
        (804, 44, "10 s"),
        (864, 58, "10 s …"),
    ]
    for i, (x, wd, s) in enumerate(chips):
        f.box(x, 509, wd, 26, SLATE, PANEL, rx=5, sw=1.2, label=s)
        f.text(x + wd / 2, 526, s, 10, SLATE, 600, "middle")
        if i:
            px, pw, _ = chips[i - 1]
            f.arrow(px + pw, 522, x, 522, SLATE, sw=1.2, label=f"chip{i}")
    f.text(
        504,
        568,
        "The hub pings after 20 s of quiet, so 45 s of silence means a dead link.",
        9.5,
        MUTE,
    )
    f.text(504, 582, "A page shown again (a phone waking up) also reconnects at once.", 9.5, MUTE)
    return f


def main():
    failed = False
    for build in (fig_architecture, fig_tap_sequence, fig_discovery):
        try:
            build().write()
        except SystemExit:
            failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
