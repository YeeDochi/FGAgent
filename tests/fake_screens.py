"""Screens of the game, drawn from the samples of the harness at the places where the real game shows them."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from harness.face_cache import DEFAULT_DIR as FACES
from harness.geometry import Geometry, Point, Region
from harness.locations import Locations
from harness.vision import ASSETS, Frame, load_template

# The pictures belong to the game, so they are not in the repository
needs_faces = pytest.mark.skipif(not (FACES / "kr" / "basic_servant.json").is_file(),
                                 reason="needs the pictures of python -m harness.face_cache")

SKILL_FRAME = cv2.imread(str(ASSETS / "skills" / "frame.png"), cv2.IMREAD_GRAYSCALE)
SKILL_FRAME[6:-6, 6:-6] = 200


def bgr(hsv):
    return cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()


class Canvas:
    """A blurred background in gray, 720 pixels high, on which samples are put. `image` is the screenshot of it."""

    def __init__(self, size=(1920, 1080), server="Kr") -> None:
        self.size, self.server = size, server
        self.geo = Geometry(*size)
        self.loc = Locations(self.geo, server)
        noise = np.random.default_rng(7).integers(60, 110, (720, round(self.geo.right / 2)), np.uint8)
        self.gray = cv2.GaussianBlur(noise, (0, 0), 3)

    def paste(self, picture: np.ndarray, x: float, y: float) -> None:
        """`x`, `y`: top left corner in script coordinates"""
        x, y = round(x / 2), round(y / 2)
        h, w = picture.shape
        self.gray[y : y + h, x : x + w] = picture[: self.gray.shape[0] - y, : self.gray.shape[1] - x]

    def center(self, name: str, at: Region | Point) -> Canvas:
        """Puts a sample into the middle of `at`"""
        picture, p = load_template(name, self.server), at.center if isinstance(at, Region) else at
        self.paste(picture, p.x - picture.shape[1], p.y - picture.shape[0])
        return self

    @property
    def image(self) -> np.ndarray:
        g, full = self.geo, np.zeros((self.size[1], self.size[0]), np.uint8)
        area = cv2.resize(self.gray, (g.area_w, g.area_h), interpolation=cv2.INTER_CUBIC)
        full[g.offset_y : g.offset_y + g.area_h, g.offset_x : g.offset_x + g.area_w] = area
        return cv2.cvtColor(full, cv2.COLOR_GRAY2BGR)

    @property
    def frame(self) -> Frame:
        return Frame(self.image, self.server)


def battle_screen(size=(1920, 1080)) -> Canvas:
    canvas = Canvas(size)
    canvas.center("battle", canvas.loc.screen_check)
    for servant in range(3):
        for skill in range(3):
            r = canvas.loc.skill_frame(servant, skill)
            canvas.paste(SKILL_FRAME, r.x + 6, r.y + 6)
    return canvas


def card_screen(size=(1920, 1080)) -> Canvas:
    canvas = Canvas(size)
    for i, kind in enumerate(("buster", "quick", "buster", "art", "art")):
        canvas.center(kind, canvas.loc.card_type(i))
    return canvas


def party_screen(size=(1920, 1080), shown=8) -> np.ndarray:
    """Only with the row of fifteen dots, of which `shown` is lit"""
    canvas = Canvas(size)
    image, geo = canvas.image, canvas.geo
    cv2.circle(image, geo.to_screen(Point(geo.center_x + 50 * (shown - 7), 100)), round(11 * geo.scale), bgr((24, 250, 220)), -1)
    return image


PURPLE, CRIMSON, AMBER, FULL_RED, EMPTY = (218, 21, 176), (40, 0, 214), (30, 200, 255), (90, 75, 255), (95, 97, 100)


def draw_enemy(img, slot, breaks=0, charge=0, pips=3, targeted=False):
    """Draw one enemy the way the game does (positions in 720p pixels, colours in BGR)."""
    h, w = img.shape[:2]
    geo = Geometry(w, h)
    left = 250 * slot + (78 if geo.is_wide else 0)

    def poly(points, color):
        pts = [geo.to_screen(Point((left + x) * 2, y * 2)) for x, y in points]
        cv2.fillPoly(img, [np.array(pts, np.int32)], color, cv2.LINE_AA)

    def diamond(x, y, r, color):
        poly([(x - r, y), (x, y - r), (x + r, y), (x, y + r)], color)

    if targeted:
        diamond(44, 43, 44, (255, 180, 40))
    diamond(44, 43, 36, (60, 90, 120))
    poly([(80, 34), (232, 34), (232, 54), (80, 54)], (25, 35, 45))
    poly([(85, 38), (225, 38), (225, 51), (85, 51)], PURPLE if breaks else CRIMSON)
    for i in range(breaks):
        diamond(85.5 + 16 * i, 62, 9, (30, 30, 45))
        diamond(85.5 + 16 * i, 62, 6, PURPLE)
    for i in range(pips):
        color = FULL_RED if charge == pips else AMBER if i < charge else EMPTY
        for grow, c in ((3, (0, 0, 0)), (0, color)):
            x, y0, y1 = 166.5 + 16.6 * i, 72 - grow, 84 + grow
            a, b = x - grow, x + 10 + grow
            poly([(a, y0), (b, y0), (b + 5, 78), (b, y1), (a, y1), (a + 4, 78)], c)
