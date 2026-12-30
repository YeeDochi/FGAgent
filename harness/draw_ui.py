"""Draws the ornaments of the pages (`android/app/src/main/assets/laplace/*.svg`), and the globe for the sheet of the app over the game.

    python -m harness.draw_ui

The look follows the menus of the game: the light one those of part 2 (ice, broken glass, a bleached Earth), the dark one
those of part 1 (cobalt with a lattice, a lit CHALDEAS). Files that differ end in -2 and -1. Both share the white plates with
notched corners and a thin edge of pale gold, the long hexagons for buttons, and the frames of the cards.
"""
from __future__ import annotations

import argparse
import math
import random
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

UI = Path(__file__).parents[1] / "android/app/src/main/assets/laplace"
RES = Path(__file__).parents[1] / "android/app/src/main/res"

# Rough outlines of the continents as (longitude, latitude), and the seas in them that a globe of this size still shows
LAND = [
    [(-17, 15), (-16, 21), (-13, 27), (-10, 31), (-6, 35.5), (0, 36), (10, 37), (11, 33.5), (15, 32), (20, 31), (25, 32), (32, 31),
     (34, 27), (37, 21), (39, 16), (43, 12), (51, 12), (48, 5), (42, -2), (39, -7), (40, -15), (35, -20), (35, -24), (32, -28),
     (27, -34), (19, -35), (17, -29), (14, -22), (12, -16), (13, -9), (9, -1), (9, 4), (4, 6), (-4, 5), (-8, 4.5), (-13, 8), (-17, 13)],
    [(-9, 37), (-9, 43), (-2, 43.5), (-1, 46), (-5, 48.5), (0, 49.5), (4, 52), (8, 54), (8, 57), (10, 57.5), (10.5, 54.5), (14, 54),
     (19, 54.5), (21, 57), (24, 59), (29, 60), (23, 60), (21.5, 61), (25, 65), (22, 66), (17.5, 62), (18.5, 60), (16, 56.5), (13, 55.5),
     (11, 59), (7, 58), (5, 61), (10, 64), (15, 68.5), (25, 71), (40, 67.5), (33, 66.5), (38, 64), (44, 66), (45, 68.5), (60, 69),
     (68, 69), (68, 73), (73, 72), (80, 73), (87, 75), (104, 77.5), (113, 74), (130, 71.5), (140, 73), (160, 70), (180, 69), (178, 64.5),
     (163, 60), (163, 56), (157, 51), (156, 57), (163, 62), (155, 59), (142, 59), (135, 54.5), (141, 53), (140, 48), (132, 43),
     (128, 40), (129, 36), (126.5, 34.5), (125, 39), (121, 40), (118, 39), (122, 37), (119, 35), (122, 31), (121, 28), (117, 23.5),
     (110, 21), (106, 20), (109, 13), (105, 9), (100, 13), (99, 10), (104, 2), (101, 3), (98, 9), (98, 16), (94, 17), (91, 22.5),
     (87, 21.5), (80, 15), (80, 11), (77.5, 8), (73, 17), (72, 21), (67, 25), (57, 26), (51, 29), (48, 30), (51, 25), (56, 25.5),
     (60, 22), (55, 17), (44, 12.5), (39, 21), (35, 28), (34.5, 31), (36, 36), (31, 36.5), (27, 37), (26, 40), (23, 40), (24, 38),
     (22, 36.5), (19.5, 41), (13.5, 45.5), (12.5, 44), (18, 40.5), (16, 38), (15.5, 40), (11, 42.5), (9, 44.3), (4, 43.3), (3, 41.7),
     (0, 40), (-1, 37.5), (-5, 36)],
    [(-5, 50), (1, 51), (1.5, 53), (-2, 56), (-2, 58), (-5, 58.5), (-5, 55), (-3, 53.5), (-5, 52)], [(-10, 52), (-6, 52), (-6, 55), (-10, 54)],
    [(-24, 65.5), (-20, 63.5), (-14, 65), (-16, 66.5)], [(130, 32), (131, 34), (136, 35.5), (140, 41), (142, 40), (141, 36), (136, 33.5), (131, 31)],
    [(140, 42), (142, 45.5), (145, 43.5), (143, 42)], [(44, -25), (47, -25), (50, -15), (49, -12), (44, -17)], [(80, 6), (82, 7), (81, 9.5)],
    [(-168, 66), (-156, 71), (-125, 70), (-95, 72), (-82, 69), (-94, 60), (-80, 55), (-78, 62), (-65, 59), (-56, 52), (-65, 48), (-61, 46),
     (-70, 43.5), (-75, 38), (-81, 31), (-80, 25.5), (-83, 30), (-94, 29.5), (-97, 22), (-91, 18.5), (-87, 21.5), (-88, 16), (-83, 15),
     (-82, 9), (-77, 8), (-85, 11), (-95, 16), (-105, 20), (-113, 31), (-109, 23.5), (-117, 33), (-124, 40), (-124, 48), (-135, 58),
     (-152, 60), (-165, 55), (-158, 58.5), (-165, 61)],
    [(-77, 8), (-72, 12), (-62, 10.5), (-50, 0), (-35, -6), (-39, -15), (-41, -22), (-48, -27), (-57, -37), (-65, -42), (-69, -52),
     (-74, -52), (-73, -38), (-70, -18), (-81, -5), (-79, 2)],
    [(-73, 78), (-55, 70), (-50, 62), (-43, 60), (-22, 70), (-18, 80), (-35, 83.5), (-60, 82)],
]
SEAS = [[(28, 42), (31, 46.5), (37, 47), (39, 44), (41.5, 42), (36, 42), (31, 41)],
        [(47, 45), (51, 47), (53, 45), (53, 41), (54, 37), (50, 37.5), (49, 41)]]

Stops = list[tuple[float, str, float]]  # where from 0 to 1, colour, opacity


@dataclass(frozen=True)
class Gradient:
    """Along a line, or from (x1, y1) outwards up to `radius`. In the units of the picture."""
    stops: Stops
    x1: float
    y1: float
    x2: float = 0
    y2: float = 0
    radius: float = 0


@dataclass(frozen=True)
class Shape:
    d: str
    fill: str | Gradient | None = None
    stroke: str | Gradient | None = None
    width: float = 0
    opacity: float = 1
    round: bool = False


@dataclass
class Picture:
    width: float
    height: float
    shapes: list[Shape] = field(default_factory=list)

    def add(self, *shapes: Shape) -> Picture:
        self.shapes += shapes
        return self

    def svg(self, stretch: bool = False) -> str:
        defs: list[str] = []

        def paint(value: str | Gradient | None) -> str:
            if not isinstance(value, Gradient):
                return value or "none"
            g, name = value, f"g{len(defs)}"
            stops = "".join(f'<stop offset="{at:g}" stop-color="{c}"' + (f' stop-opacity="{o:g}"' if o < 1 else "") + "/>" for at, c, o in g.stops)
            kind, where = ("radialGradient", f'cx="{g.x1:g}" cy="{g.y1:g}" r="{g.radius:g}"') if g.radius else (
                "linearGradient", f'x1="{g.x1:g}" y1="{g.y1:g}" x2="{g.x2:g}" y2="{g.y2:g}"')
            defs.append(f'<{kind} id="{name}" gradientUnits="userSpaceOnUse" {where}>{stops}</{kind}>')
            return f"url(#{name})"

        body = ""
        for s in self.shapes:
            body += f'<path d="{s.d}" fill="{paint(s.fill)}"'
            if s.stroke:
                body += f' stroke="{paint(s.stroke)}" stroke-width="{s.width:g}"'
            body += (' stroke-linecap="round"' if s.round else "") + (f' opacity="{s.opacity:g}"' if s.opacity < 1 else "") + "/>\n"
        ratio = ' preserveAspectRatio="none"' if stretch else ""
        head = f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width:g}" height="{self.height:g}" viewBox="0 0 {self.width:g} {self.height:g}"{ratio}>\n'
        return head + (f"<defs>{''.join(defs)}</defs>\n" if defs else "") + body + "</svg>\n"

    def vector(self) -> str:
        """As a drawable of Android, whose attributes may not be longer than 32,767 bytes"""
        def colour(value: str, opacity: float = 1) -> str:
            return f"#{round(opacity * 255):02X}{value[1:]}"

        def paint(name: str, value: str | Gradient, opacity: float) -> tuple[str, str]:
            if isinstance(value, str):
                return f' android:{name}="{colour(value, opacity)}"', ""
            g = value
            where = (f'android:type="radial" android:centerX="{g.x1:g}" android:centerY="{g.y1:g}" android:gradientRadius="{g.radius:g}"' if g.radius
                     else f'android:type="linear" android:startX="{g.x1:g}" android:startY="{g.y1:g}" android:endX="{g.x2:g}" android:endY="{g.y2:g}"')
            items = "".join(f'<item android:offset="{at:g}" android:color="{colour(c, o * opacity)}" />' for at, c, o in g.stops)
            return "", f'<aapt:attr name="android:{name}"><gradient {where}>{items}</gradient></aapt:attr>'

        body = ""
        for s in self.shapes:
            fill, stroke = paint("fillColor", s.fill, s.opacity) if s.fill else ("", ""), paint("strokeColor", s.stroke, s.opacity) if s.stroke else ("", "")
            line = f' android:strokeWidth="{s.width:g}"' + (' android:strokeLineCap="round"' if s.round else "") if s.stroke else ""
            parts = s.d.split("M")[1:]
            size = max(1, 24_000 // max(map(len, parts))) if len(s.d) > 24_000 else len(parts)
            for i in range(0, len(parts), size):
                body += f'    <path android:pathData="{"".join("M" + p for p in parts[i:i + size])}"{fill[0]}{stroke[0]}{line}'
                body += f">{fill[1]}{stroke[1]}</path>\n" if fill[1] + stroke[1] else " />\n"
        return ('<?xml version="1.0" encoding="utf-8"?>\n<!-- Drawn by harness/draw_ui.py -->\n<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
                f'    xmlns:aapt="http://schemas.android.com/aapt"\n    android:width="{self.width:g}dp" android:height="{self.height:g}dp"\n'
                f'    android:viewportWidth="{self.width:g}" android:viewportHeight="{self.height:g}">\n{body}</vector>\n')


# -- colours -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Look:
    """What differs between the parts of the story"""
    name: str
    disc: str  # what the globe lies on
    marks: str  # fine lines on it
    sphere: tuple[str, str, str]
    halo: str
    rim: str
    land: tuple[str, str, str, str]  # from the shade to the light
    ring: str
    band: tuple[str, float]
    veil: tuple[str, str]
    veil_line: str


PART1 = Look("1", "#0A2A58", "#BFE4FF", ("#2E78BC", "#13457F", "#071A36"), "#58B4F5", "#D5EEFF", ("#2C68A6", "#4BA3E3", "#93DBFC", "#F0FBFF"),
             "#D6ECFC", ("#0F3564", .55), ("#12407C", "#0A2750"), "#8CC8F5")
PART2 = Look("2", "#F3F8FB", "#54809D", ("#FFFFFF", "#E3EEF5", "#A9C4D5"), "#8DB9D3", "#6F9DBA", ("#BFD3E0", "#94BAD1", "#5B9AC6", "#2A78B8"),
             "#4F7F9F", ("#FFFFFF", .6), ("#FFFFFF", "#E2ECF3"), "#9DB4C8")
INK, NAVY = "#0B2140", "#071B3A"
METALS = {
    "gold": [(0, "#FBF5DE", 1), (.35, "#D8C78F", 1), (.6, "#F6EDCB", 1), (1, "#A8945A", 1)],
    "silver": [(0, "#FFFFFF", 1), (.35, "#A9BBCA", 1), (.6, "#EAF1F6", 1), (1, "#73889B", 1)],
    "bronze": [(0, "#EBD8C8", 1), (.4, "#A98770", 1), (.6, "#DCC3B1", 1), (1, "#77594A", 1)],
}


def down(top: str, bottom: str, height: float) -> Gradient:
    return Gradient([(0, top, 1), (1, bottom, 1)], 0, 0, 0, height)


def metal(name: str, width: float, height: float) -> Gradient:
    return Gradient(METALS[name], 0, 0, width, height)


# -- paths -------------------------------------------------------------------------------------------
def at(cx: float, cy: float, r: float, degrees: float) -> tuple[float, float]:
    a = math.radians(degrees)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def line(points) -> str:
    return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points)


def circle(cx: float, cy: float, r: float) -> str:
    return f"M{cx - r:.1f} {cy:.1f}A{r:g} {r:g} 0 0 1 {cx + r:.1f} {cy:.1f}A{r:g} {r:g} 0 0 1 {cx - r:.1f} {cy:.1f}Z"


def arc(cx: float, cy: float, r: float, start: float, end: float) -> str:
    (x0, y0), (x1, y1) = at(cx, cy, r, start), at(cx, cy, r, end)
    return f"M{x0:.1f} {y0:.1f}A{r:g} {r:g} 0 {int(abs(end - start) > 180)} {int(end > start)} {x1:.1f} {y1:.1f}"


def diamond(x: float, y: float, s: float) -> str:
    return f"M{x:g} {y - s:g}L{x + s:g} {y:g}L{x:g} {y + s:g}L{x - s:g} {y:g}Z"


def notched(width: float, height: float, r: float, inset: float = 0) -> str:
    """A rectangle with a quarter of a circle cut out of each corner"""
    a, c, d = inset, width - inset, height - inset
    return (f"M{a + r:g} {a:g}H{c - r:g}A{r:g} {r:g} 0 0 0 {c:g} {a + r:g}V{d - r:g}A{r:g} {r:g} 0 0 0 {c - r:g} {d:g}"
            f"H{a + r:g}A{r:g} {r:g} 0 0 0 {a:g} {d - r:g}V{a + r:g}A{r:g} {r:g} 0 0 0 {a + r:g} {a:g}Z")


def scale(cx: float, cy: float, r: float, count: int, start: float, end: float, length: float) -> str:
    """The marks of a graduated circle, from `r` inwards. Every fifth one is longer."""
    out = ""
    for i in range(count + 1):
        a = start + (end - start) * i / count
        out += line([at(cx, cy, r, a), at(cx, cy, r - length * (1 if i % 5 else 1.8), a)])
    return out


# -- the globe ---------------------------------------------------------------------------------------
def _inside(outline, x: float, y: float) -> bool:
    found = False
    for (x1, y1), (x2, y2) in zip(outline, outline[-1:] + outline[:-1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            found = not found
    return found


def _seen(lon: float, lat: float, lon0: float, lat0: float) -> tuple[float, float, float]:
    """Where a place is on a globe with the radius 1. Those with a negative last number are behind it."""
    a, b, t = math.radians(lon - lon0), math.radians(lat), math.radians(lat0)
    return (math.cos(b) * math.sin(a), -(math.cos(t) * math.sin(b) - math.sin(t) * math.cos(b) * math.cos(a)),
            math.sin(t) * math.sin(b) + math.cos(t) * math.cos(b) * math.cos(a))


def globe(look: Look, cx: float, cy: float, r: float, lon0: float = 22, lat0: float = 24, step: float = 2.7, dim: float = 1,
          sphere: bool = True) -> list[Shape]:
    """A sphere, lit from the top left, with the land as dots"""
    out = []
    if sphere:
        light, middle, shade = look.sphere
        out += [Shape(circle(cx, cy, r * 1.32), Gradient([(0, look.halo, .42), (.74, look.halo, .42), (.86, look.halo, .14), (1, look.halo, 0)], cx, cy, radius=r * 1.32)),
                Shape(circle(cx, cy, r), Gradient([(0, light, 1), (.42, middle, 1), (1, shade, 1)], cx - .28 * r, cy - .4 * r, radius=1.56 * r))]
    net = ""
    lines = [[(lon, lat) for lat in range(-90, 91, 6)] for lon in range(-180, 180, 30)]
    lines += [[(lon, lat) for lon in range(int(lon0) - 180, int(lon0) + 181, 6)] for lat in range(-60, 61, 30)]
    for places in lines:
        points = [(cx + x * r, cy + y * r) for x, y, z in (_seen(*p, lon0, lat0) for p in places) if z >= 0]
        net += line(points) if len(points) > 2 else ""
    out.append(Shape(net, stroke=look.marks, width=.7, opacity=round(.22 * dim, 2)))
    dots, noise, lat = ["", "", "", ""], random.Random(7), -78.0
    while lat < 84:
        count = max(1, round(360 * math.cos(math.radians(lat)) / step))
        for i in range(count):
            lon = -180 + 360 * (i + (.5 if round(lat / step) % 2 else 0)) / count
            x, y, z = _seen(lon, lat, lon0, lat0)
            if z < .07 or not any(_inside(p, lon, lat) for p in LAND) or any(_inside(p, lon, lat) for p in SEAS):
                continue
            lit = .62 * z + .38 * max(0, -.55 * x - .55 * y + .62 * z) + noise.uniform(-.13, .13)
            dots[(lit >= .36) + (lit >= .6) + (lit >= .86)] += f"M{cx + x * r:.1f} {cy + y * r:.1f}h.1"
        lat += step
    out += [Shape(d, stroke=c, width=round(r * .039, 2), opacity=dim, round=True) for d, c in zip(dots, look.land) if d]
    if sphere:
        out.append(Shape(circle(cx, cy, r - .6), stroke=Gradient([(0, look.rim, 1), (.5, look.rim, .5), (1, look.rim, .1)], cx - r, cy - r, cx + r, cy + r), width=1.3))
    return out


def ring(look: Look, cx: float, cy: float, inner: float, outer: float, tilt: float, turn: float, front: bool, marks: int = 72) -> list[Shape]:
    """The half of a graduated band around the globe that is in front of it, or the one behind"""
    i, t = math.radians(tilt), math.radians(turn)

    def point(r: float, a: float) -> tuple[float, float]:
        x, y = r * math.cos(a), r * math.sin(a) * math.cos(i)
        return cx + x * math.cos(t) - y * math.sin(t), cy + x * math.sin(t) + y * math.cos(t)

    start, see = 0 if front else math.pi, 1 if front else .45
    angles = [start + math.pi * n / 40 for n in range(41)]
    out, into = [point(outer, a) for a in angles], [point(inner, a) for a in angles]
    ticks = ""
    for n in range(marks // 2 + 1):
        a = start + math.pi * n / (marks // 2)
        ticks += line([point(outer, a), point(outer - (outer - inner) * (.45 if n % 6 else .85), a)])
    colour, opacity = look.band
    return [Shape(line(out + into[::-1]) + "Z", fill=colour, opacity=opacity * see), Shape(ticks, stroke=look.ring, width=.8, opacity=.7 * see),
            Shape(line(out), stroke=look.ring, width=1.5, opacity=see), Shape(line(into), stroke=look.ring, width=.9, opacity=.8 * see)]


def globe_with_rings(look: Look, cx: float, cy: float, r: float) -> dict[str, list[Shape]]:
    """What lies furthest back comes first."""
    def wide(front: bool) -> list[Shape]:
        return ring(look, cx, cy, r * 1.28, r * 1.4, 74, -20, front)

    def narrow(front: bool) -> list[Shape]:
        return ring(look, cx, cy, r * 1.15, r * 1.22, 66, 58, front, 60)

    return {"wide_ring_back": wide(False), "narrow_ring_back": narrow(False), "globe": globe(look, cx, cy, r),
            "narrow_ring_front": narrow(True), "wide_ring_front": wide(True)}


# -- the pictures ------------------------------------------------------------------------------------
def seat(look: Look, cx: float, cy: float, r: float, plate_top: float, plate_right: float) -> list[Shape]:
    """The rim that a round instrument leaves in the plate below it. `plate_right` is where the plate ends."""
    left, low = cx - math.sqrt(r * r - (plate_top - cy) ** 2), cy + math.sqrt(r * r - (plate_right - cx) ** 2)
    edge = f"M{left:.1f} {plate_top:g}A{r:g} {r:g} 0 0 0 {plate_right:g} {low:.1f}"
    gold = Gradient(METALS["gold"], left, plate_top, plate_right, low)
    return [Shape(f"{edge}V{plate_top - 2:g}H{left:.1f}Z", fill=look.disc),
            Shape(f"M{left - 4:.1f} {plate_top + 4.5:g}A{r + 4.5:g} {r + 4.5:g} 0 0 0 {plate_right:g} {low + 5.5:.1f}", stroke="#9DB4C8", width=.9, opacity=.8),
            Shape(edge, stroke=gold, width=2), *stud(left, plate_top, 5.5), *stud(cx, cy + r, 5.5)]


def stud(x: float, y: float, s: float) -> list[Shape]:
    return [Shape(diamond(round(x, 1), round(y, 1), s), Gradient(METALS["gold"], x - s, y - s, x + s, y + s), "#8C7A47", .8)]


def lens(look: Look) -> Picture:
    """What the globe at the top of the account lies on. Its centre is 112 from the right end, and the plate begins 106 below it."""
    cx, cy = 160, 160
    return Picture(320, 324).add(*seat(look, cx, cy, 156, cy + 106, cx + 102), Shape(circle(cx, cy, 150), look.disc, metal("gold", 320, 320), 1.6))


def lens_parts(look: Look) -> dict[str, Picture]:
    """The globe itself, in pieces that the page can turn around the centre. What lies furthest back comes first."""
    marks = [Shape(scale(160, 160, 146, 180, 0, 360, 4), stroke=look.marks, width=.8, opacity=.6)]
    return {name.replace("_ring", "").replace("_", "-"): Picture(320, 320).add(*shapes)
            for name, shapes in ({"marks": marks} | globe_with_rings(look, 160, 160, 100)).items()}


def rim(look: Look) -> Picture:
    """Around the summoning circles at the top of the settings, which come from `draw_circles.py`. Its centre is 74 from the right
    end, and the plate begins 76 below it."""
    cx, cy = 110, 110
    return Picture(220, 222).add(*seat(look, cx, cy, 102, cy + 76, cx + 64), Shape(circle(cx, cy, 96), look.disc, metal("gold", 220, 220), 1.8))


def gauge(look: Look) -> Picture:
    """Behind the expected share of wins. The page draws the 100 marks between the radius 72 and 80."""
    cx, cy = 115, 86
    out = Picture(230, 172)
    for a, b in ((-46, 46), (134, 226)):
        out.add(Shape(arc(cx, cy, 97, a, b), stroke=metal("gold", 230, 172), width=1.3), Shape(scale(cx, cy, 107, 30, a, b, 5), stroke=look.marks, width=.9, opacity=.6))
    out.add(*stud(cx - 97, cy, 5), *stud(cx + 97, cy, 5), Shape(circle(cx, cy, 82), look.disc, metal("gold", 230, 172), 1.6))
    return out.add(*globe(look, cx, cy, 62, -20, 26, 3.6, .32, False), Shape(circle(cx, cy, 66), stroke=look.marks, width=.7, opacity=.5))


def moved(d: str, dx: float, dy: float) -> str:
    """Only for paths whose numbers are all pairs of places"""
    x = iter((dx, dy) * d.count(" "))
    return re.sub(r"-?[\d.]+", lambda n: f"{float(n[0]) + next(x):g}", d)


def lattice(corners: bool = True) -> Picture:
    """The ground of part 1, as a tile. Next to others, each star is needed only once."""
    c, out = 88, "M0 0L88 88M88 0L0 88"
    stars = "".join(f"M{x} {y - 5}Q{x} {y} {x + 5} {y}Q{x} {y} {x} {y + 5}Q{x} {y} {x - 5} {y}Q{x} {y} {x} {y - 5}Z" for x, y in (((0, 0), (c, 0), (0, c), (c, c), (44, 44)) if corners else ((0, 0), (44, 44))))
    return Picture(c, c).add(Shape(out, stroke="#A9DAFF", width=.8, opacity=.16), Shape(stars, fill="#D2ECFF", opacity=.24))


def shards(width: float = 480, height: float = 960, columns: int = 4, rows: int = 8) -> Picture:
    """The ground of part 2: panes of ice, some in the light and some in the shade"""
    noise = random.Random(12)
    grid = [[(x * width / columns + (noise.uniform(-52, 52) if 0 < x < columns else 0), y * height / rows + (noise.uniform(-52, 52) if 0 < y < rows else 0))
             for x in range(columns + 1)] for y in range(rows + 1)]
    out = Picture(width, height)
    for y in range(rows):
        for x in range(columns):
            a, b, c, d = grid[y][x], grid[y][x + 1], grid[y + 1][x + 1], grid[y + 1][x]
            for pane in ((a, b, c), (a, c, d)) if noise.random() < .5 else ((a, b, d), (b, c, d)):
                light = noise.random()
                out.add(Shape(line(pane) + "Z", "#FFFFFF" if light > .45 else "#5C87A3", "#FFFFFF", .7, round(.05 + .3 * abs(light - .45), 3)))
    return out


def sheet_ground(look: Look) -> Picture:
    """What the globe of the sheet stands in front of, as the ground of the pages"""
    out = Picture(480, 540)
    if look is PART2:
        ice = Gradient([(0, "#EAF2F7", 1), (.45, "#C9DCE8", 1), (1, "#9FBDCE", 1)], 0, 0, 0, 540)
        return out.add(Shape("M0 0H480V540H0Z", ice), *shards(480, 540, 4, 4).shapes)
    out.add(Shape("M0 0H480V540H0Z", Gradient([(0, "#2F80CF", 1), (.38, "#1C5DA8", 1), (1, "#0E3A74", 1)], 0, 0, 0, 540)))
    for x in range(0, 480, 88):
        for y in range(0, 540, 88):
            out.add(*(replace(s, d=moved(s.d, x, y)) for s in lattice(corners=False).shapes))
    return out


def framed(top: str, bottom: str, inner: str) -> Picture:
    """A plate for `border-image: … 24 fill`"""
    s = 96
    return Picture(s, s).add(Shape(notched(s, s, 10, 1), down(top, bottom, s), metal("gold", s, s), 2), Shape(notched(s, s, 10, 5.5), stroke=inner, width=.9, opacity=.8))


def hexagon(stops: Stops, inner: str) -> Picture:
    """A button for `border-image: … 0 28 fill`"""
    w, h = 160, 52

    def path(o: float) -> str:
        p = 18.7 + o * .5
        return f"M{p:.1f} {o:g}H{w - p:.1f}L{w - o * 1.25:.1f} {h / 2:g}L{w - p:.1f} {h - o:g}H{p:.1f}L{o * 1.25:.1f} {h / 2:g}Z"
    return Picture(w, h).add(Shape(path(1), Gradient(stops, 0, 0, 0, h), metal("gold", w, h), 2), Shape(path(5), stroke=inner, width=.9, opacity=.75))


def ribbon() -> Picture:
    """For `border-image: … 0 14 0 4 fill`"""
    return Picture(120, 30).add(Shape("M0 1H119L109 15L119 29H0Z", down("#2E7FE0", "#0F50AE", 30), metal("gold", 120, 30), 1.6),
                                Shape("M0 4.5H110M0 25.5H110", stroke="#BFE0FF", width=.8, opacity=.6))


def tab(on: bool) -> Picture:
    """For `border-image: … 12 12 2 fill`"""
    return Picture(110, 40).add(Shape("M1 41V10L10 1H100L109 10V41Z", down("#2E7FE0", "#0F50AE", 40) if on else "#DCE7F0", metal("gold", 110, 40) if on else "#A9BCCB",
                                      1.8 if on else 1))


CARD = 78, 110


def card(name: str) -> Picture:
    """What lies behind the portrait of a card"""
    w, h = CARD
    return Picture(w, h).add(Shape(notched(w, h, 7), metal(name, w, h)), Shape(notched(w, h, 7, 2.4), NAVY))


def trim(name: str) -> Picture:
    """What lies on the portrait: the plate for the level, and the lines of the frame"""
    w, h = CARD
    y, m = h - 25, metal(name, w, h)
    foot = f"M3.5 {y}H{w - 3.5}V{h - 10}A7 7 0 0 0 {w - 10} {h - 3.5}H10A7 7 0 0 0 3.5 {h - 10}Z"
    return Picture(w, h).add(Shape(foot, Gradient([(0, "#15559F", 1), (1, "#0A2750", 1)], 0, y, 0, h)), Shape(f"M3 {y}H{w / 2 - 12}l5 -4h14l5 4H{w - 3}", stroke=m, width=1.6),
                             Shape(notched(w, h, 7, 5), stroke=m, width=.7, opacity=.75))


def star() -> Picture:
    return Picture(24, 24).add(Shape("M12 1l3.2 7.4 8 .7-6 5.3 1.8 7.9-7-4.2-7 4.2 1.8-7.9-6-5.3 8-.7z", "#FFF3B8", "#8C7430", 1.2))


def track(on: bool) -> Picture:
    return Picture(64, 32).add(Shape("M10 16L16 9H48L54 16L48 23H16Z", down("#2E7FE0", "#0F50AE", 32) if on else "#D9E4EC", metal("gold", 64, 32) if on else "#8CA1B3", 1.5))


def pages() -> dict[str, str]:
    """All pictures of the pages by name"""
    steel = [(0, "#FFFFFF", 1), (.5, "#E9F1F7", 1), (.52, "#D3E0EA", 1), (1, "#F1F6FA", 1)]
    out = {"ground-1": lattice().svg(), "ground-2": shards().svg(), "plate": framed("#FFFFFF", "#E9F0F6", "#9DB4C8").svg(),
           "hex-blue": hexagon([(0, "#2E7FE0", 1), (1, "#0F50AE", 1)], "#BFE0FF").svg(True), "hex-steel": hexagon(steel, "#8AA3B8").svg(True),
           "ribbon": ribbon().svg(True), "tab-on": tab(True).svg(), "tab-off": tab(False).svg(), "star": star().svg(),
           "track-on": track(True).svg(), "track-off": track(False).svg()}
    for look in (PART1, PART2):
        out |= {f"lens-{look.name}": lens(look).svg(), f"rim-{look.name}": rim(look).svg(), f"gauge-{look.name}": gauge(look).svg(),
                f"veil-{look.name}": framed(*look.veil, look.veil_line).svg()}
        out |= {f"lens-{part}-{look.name}": picture.svg() for part, picture in lens_parts(look).items()}
    for name in METALS:
        out |= {f"card-{name}": card(name).svg(), f"card-trim-{name}": trim(name).svg()}
    return out


def drawables() -> dict[str, str]:
    """The globe of the sheet over the game with its rings, which turn there, and its ground. At night, Android takes those of
    part 1."""
    out = {}
    for folder, look in ("drawable", PART2), ("drawable-night", PART1):
        out |= {f"{folder}/laplace_{name}.xml": Picture(430, 430).add(*shapes).vector()
                for name, shapes in globe_with_rings(look, 215, 215, 152).items()}
        out[f"{folder}/laplace_ground.xml"] = sheet_ground(look).vector()
    return out


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(prog="python -m harness.draw_ui", description=__doc__.splitlines()[0]).parse_args(argv)
    files = {UI / f"{name}.svg": text for name, text in pages().items()} | {RES / name: text for name, text in drawables().items()}
    changed = []
    for file, text in files.items():
        if not file.is_file() or file.read_text(encoding="utf-8") != text:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8", newline="\n")
            changed.append(file.name)
    print("Drawn: " + ", ".join(changed) if changed else "Nothing has changed")


if __name__ == "__main__":
    main()
