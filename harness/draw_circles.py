"""Draws the summoning circles at the top of the settings (`circle-*.webp` of the app), which mesh like the wheels of a clock.

    python -m harness.draw_circles

They are pictures and not SVG because of their light: every line glows, and fades out around its circle. Each circle is a file
of its own, as the page turns them. Files that differ between the looks end in -2 (light) and -1 (dark), as in `draw_ui.py`.
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

UI = Path(__file__).parents[1] / "android/app/src/main/assets/laplace"
SHARP = 3  # pixels of the file for one of the page, enough for a phone
FINE = 3  # pixels that are drawn for one of the file
AROUND = 12  # room for the light around a circle
PITCH = 2 * math.pi  # from tooth to tooth, so a circle has as many teeth as its radius is long

# The older runes, in a box of 2 wide and 4 high whose middle is 0, 0. Each stroke is a line through its points
RUNES = {
    "f": [[(-.6, 2), (-.6, -2)], [(-.6, .2), (.8, -.9)], [(-.6, -.9), (.8, -2)]], "u": [[(-.8, 2), (-.8, -2), (.8, -.8), (.8, 2)]],
    "th": [[(-.6, 2), (-.6, -2)], [(-.6, -1), (.7, 0), (-.6, 1)]], "a": [[(-.6, 2), (-.6, -2), (.8, -1.1)], [(-.6, -.9), (.8, 0)]],
    "r": [[(-.7, 2), (-.7, -2), (.6, -1.1), (-.6, -.1), (.8, 2)]], "k": [[(.7, -1.3), (-.6, 0), (.7, 1.3)]], "g": [[(-.9, -1.8), (.9, 1.8)], [(.9, -1.8), (-.9, 1.8)]],
    "w": [[(-.6, 2), (-.6, -2), (.7, -1.1), (-.6, -.1)]], "h": [[(-.8, 2), (-.8, -2)], [(.8, 2), (.8, -2)], [(-.8, -.6), (.8, .6)]],
    "n": [[(0, 2), (0, -2)], [(-.8, -.6), (.8, .5)]], "i": [[(0, 2), (0, -2)]], "j": [[(.1, -1.6), (-.8, -.7), (.1, .2)], [(-.1, -.2), (.8, .7), (-.1, 1.6)]],
    "p": [[(-.7, -2), (-.7, 2)], [(.7, -2), (-.1, -1.2), (.7, -.4)], [(.7, .4), (-.1, 1.2), (.7, 2)]], "z": [[(0, 2), (0, -2)], [(-.9, -1.8), (0, -.6), (.9, -1.8)]],
    "s": [[(.6, -2), (-.6, -.7), (.6, .6), (-.6, 2)]], "t": [[(0, 2), (0, -2)], [(-.9, -.9), (0, -2), (.9, -.9)]],
    "b": [[(-.6, -2), (-.6, 2), (.7, 1), (-.6, 0), (.7, -1), (-.6, -2)]], "e": [[(-.9, 2), (-.9, -2), (0, -1), (.9, -2), (.9, 2)]],
    "m": [[(-.9, 2), (-.9, -2), (.9, -.4)], [(.9, 2), (.9, -2), (-.9, -.4)]], "l": [[(-.5, 2), (-.5, -2), (.7, -1)]],
    "d": [[(-.9, 1.6), (-.9, -1.6), (.9, 1.6), (.9, -1.6), (-.9, 1.6)]], "o": [[(-.8, 2), (.8, .1), (0, -1.6), (-.8, .1), (.8, 2)]],
}


def runes(words: str) -> list[str]:
    """What a text is in runes. A space is a gap."""
    out, i, same = [], 0, {"c": "k", "v": "u", "y": "j", "q": "k"}
    while i < len(words):
        pair = words[i:i + 2]
        out.append(pair if pair in RUNES else same.get(words[i], words[i]))
        i += 2 if pair in RUNES else 1
    return out


@dataclass(frozen=True)
class Light:
    line: tuple[int, int, int]
    glow: tuple[int, int, int]
    near: float  # how strong the light right at a line is, and the one further away
    far: float
    least: float  # what is left of a line where it is faintest


LIGHTS = {"1": Light((238, 251, 255), (74, 178, 255), .75, .55, .34), "2": Light((22, 92, 176), (92, 178, 236), .42, .3, .42)}


class Circle:
    """Its middle is 0, 0. Lengths are those of the page, and an angle of 0 points to the right."""

    def __init__(self, radius: float) -> None:
        self.radius, self.scale = radius, SHARP * FINE
        self.size = 2 * round((radius + AROUND) * SHARP) * FINE
        self.ink = np.zeros((self.size, self.size), np.float32)

    def _put(self, draw, strength: float) -> None:
        layer = np.zeros_like(self.ink)
        draw(layer)
        np.maximum(self.ink, layer * strength, out=self.ink)

    def _at(self, x: float, y: float) -> tuple[int, int]:
        return round((x * self.scale + self.size / 2) * 16), round((y * self.scale + self.size / 2) * 16)

    def _thick(self, width: float) -> int:
        return max(1, round(width * self.scale))

    def ring(self, r: float, width: float = .7, strength: float = 1, x: float = 0, y: float = 0, start: float = 0, end: float = 360) -> None:
        points = [self._at(*polar(r, a, x, y)) for a in np.linspace(start, end, max(24, round(r * 8)))]
        self._put(lambda to: cv2.polylines(to, [np.int32(points)], end - start >= 360, 1, self._thick(width), cv2.LINE_AA, 4), strength)

    def lines(self, paths, width: float = .7, strength: float = 1) -> None:
        self._put(lambda to: cv2.polylines(to, [np.int32([self._at(*p) for p in path]) for path in paths], False, 1, self._thick(width), cv2.LINE_AA, 4), strength)

    def fill(self, points, strength: float = 1) -> None:
        self._put(lambda to: cv2.fillPoly(to, [np.int32([self._at(*p) for p in points])], 1, cv2.LINE_AA, 4), strength)

    def star(self, corners: int, step: int, r: float, width: float = .7, strength: float = 1, turn: float = -90) -> None:
        at = [polar(r, turn + 360 * i / corners) for i in range(corners)]
        self.lines([(at[i], at[(i + step) % corners]) for i in range(corners)], width, strength)

    def text(self, words: str, r: float, height: float, width: float = .75, strength: float = 1) -> None:
        """Runes all around, with their feet to the middle"""
        letters, paths = runes(words), []
        for i, letter in enumerate(letters):
            a = math.radians(-90 + 360 * i / len(letters))
            for stroke in RUNES.get(letter, []):
                paths.append([(math.cos(a) * (r - v * height / 4) - math.sin(a) * u * height / 4, math.sin(a) * (r - v * height / 4) + math.cos(a) * u * height / 4)
                              for u, v in stroke])
        self.lines(paths, width, strength)

    def teeth(self, length: float = 2.6) -> None:
        """Those of circles next to each other fit into each other"""
        for i in range(round(self.radius)):
            a, half = 360 * i / round(self.radius), 360 / round(self.radius) * .2
            self.fill([polar(self.radius - .2, a - half * 1.4), polar(self.radius + length / 2, a - half), polar(self.radius + length / 2, a + half),
                       polar(self.radius - .2, a + half * 1.4)], .85)

    def picture(self, light: Light, faint_at: float) -> np.ndarray:
        """@param faint_at the angle where the lines are faintest"""
        ink = cv2.resize(self.ink, None, fx=1 / FINE, fy=1 / FINE, interpolation=cv2.INTER_AREA)
        middle = (len(ink) - 1) / 2
        y, x = np.mgrid[:len(ink), :len(ink)] - middle
        ink = ink * (light.least + (1 - light.least) * (.5 - .5 * np.cos(np.arctan2(y, x) - math.radians(faint_at))) ** .8)
        near, far = (cv2.GaussianBlur(ink, None, s * SHARP) for s in (1.1, 4))
        shine = np.clip(near * 1.6 * light.near + far * 2.4 * light.far, 0, 1) * (1 - ink)
        alpha = ink + shine
        colour = (ink[..., None] * light.line + shine[..., None] * light.glow) / np.maximum(alpha, 1e-6)[..., None]
        return np.dstack([colour[..., ::-1], alpha * 255]).round().clip(0, 255).astype(np.uint8)


def polar(r: float, degrees: float, x: float = 0, y: float = 0) -> tuple[float, float]:
    a = math.radians(degrees)
    return x + r * math.cos(a), y + r * math.sin(a)


def great() -> Circle:
    c = Circle(74)
    c.teeth()
    c.ring(73.4, .8)
    c.ring(70.8, .5, .7)
    c.text("laplace sheba trismegistus chaldeas ", 64.6, 7.4)
    c.ring(58.4, 1.1)
    c.ring(56.4, .45, .7)
    for i in range(8):
        a = -90 + 45 * i
        c.ring(4.6, .7, 1, *polar(51, a))
        c.ring(2.4, .5, .7, *polar(51, a))
        c.ring(56.4 - 3, 1.5, .55, start=a + 9, end=a + 36)
    c.star(8, 3, 46.4, .6, .85)
    c.star(8, 2, 46.4, .45, .45)
    return c


def heart() -> Circle:
    """Within the great one, and turns against it"""
    c = Circle(33)
    c.ring(32.4, .9)
    c.ring(30.8, .4, .7)
    c.text("anima animus sphaera ", 26.6, 5, .65)
    c.ring(22.6, .8)
    for r, turn in ((22.6, -90), (22.6, 90)):
        c.star(3, 1, r, .7, 1, turn)
    for i in range(6):
        c.ring(2.2, .6, 1, *polar(11.3 * 2 / math.sqrt(3), 30 + 60 * i))
    c.ring(9.2, .7)
    c.ring(7.6, .4, .7)
    for i in range(4):
        c.fill([polar(7.2, 90 * i), polar(1.7, 90 * i + 45), (0, 0), polar(1.7, 90 * i - 45)])
    return c


def left() -> Circle:
    c = Circle(40)
    c.teeth()
    c.ring(39.4, .8)
    c.ring(37.4, .4, .7)
    c.text("saber archer lancer ", 32.4, 6)
    c.ring(27.4, 1)
    c.star(7, 3, 27.4, .55, .9)
    c.star(7, 2, 27.4, .4, .5)
    c.ring(12.2, .8)
    c.ring(10.6, .4, .7)
    c.star(4, 1, 10.6, .6)
    c.star(4, 1, 10.6, .6, turn=-45)
    c.ring(3, .7)
    return c


def right() -> Circle:
    c = Circle(28)
    c.teeth()
    c.ring(27.4, .8)
    c.text("rider caster ", 22.4, 5, .65)
    c.ring(18.4, .9)
    c.star(5, 2, 18.4, .6)
    c.ring(7, .7)
    c.ring(5.4, .4, .7)
    return c


CIRCLES = {"great": (great, 200), "heart": (heart, 20), "left": (left, 320), "right": (right, 60)}


def main(argv: list[str] | None = None) -> None:
    argparse.ArgumentParser(prog="python -m harness.draw_circles", description=__doc__.splitlines()[0]).parse_args(argv)
    for name, (draw, faint_at) in CIRCLES.items():
        circle = draw()
        for look, light in LIGHTS.items():
            file = UI / f"circle-{name}-{look}.webp"
            ok, data = cv2.imencode(".webp", circle.picture(light, faint_at), [cv2.IMWRITE_WEBP_QUALITY, 82])
            assert ok
            file.write_bytes(data.tobytes())
            print(f"{file.name}: {len(data) // 1024} KB, {2 * (circle.radius + AROUND)} wide on the page")


if __name__ == "__main__":
    main()
