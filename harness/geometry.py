"""Screen geometry ported from FGA (`FgoGameAreaManager`, `ScriptAreaTransforms`).

Three coordinate spaces:
  - screen: raw device pixels
  - script: the game area normalised to 1440 px height (all locations are written in this space)
  - image:  script / 2, the 720p space the templates were captured in
"""
from __future__ import annotations

from typing import NamedTuple

SCRIPT_W, SCRIPT_H = 2560, 1440
SCRIPT_TO_IMAGE = 0.5


class Point(NamedTuple):
    x: float
    y: float


class Region(NamedTuple):
    x: float
    y: float
    w: float
    h: float

    @property
    def center(self) -> Point:
        return Point(self.x + self.w / 2, self.y + self.h / 2)

    def shift(self, dx: float, dy: float = 0) -> "Region":
        return Region(self.x + dx, self.y + dy, self.w, self.h)


class Geometry:
    """Maps between script and screen coordinates for one screen size."""

    def __init__(self, width: int, height: int) -> None:
        if width <= height:
            raise ValueError(f"Expected a landscape screen, got {width}x{height}. Open FGO first.")
        self.screen_w, self.screen_h = width, height
        rate = min(width / SCRIPT_W, height / SCRIPT_H)
        self.is_wide = width / height > 18 / 9
        if width / height > 21 / 9:  # blue borders on the sides
            area_w, area_h = round(3360 * rate), round(SCRIPT_H * rate)
        elif self.is_wide:
            area_w, area_h = width, height
        else:
            area_w, area_h = round(SCRIPT_W * rate), round(SCRIPT_H * rate)
        self.offset_x = round((width - area_w) / 2)
        self.offset_y = round((height - area_h) / 2)
        self.area_w, self.area_h = area_w, area_h
        self.scale = area_h / SCRIPT_H  # script -> screen
        self.right = area_w / self.scale
        self.center_x = self.right / 2
        self.bottom = float(SCRIPT_H)

    def to_screen(self, p: Point) -> tuple[int, int]:
        x = round(p.x * self.scale) + self.offset_x
        y = round(p.y * self.scale) + self.offset_y
        return min(max(x, 0), self.screen_w - 1), min(max(y, 0), self.screen_h - 1)


NORM = 1000


def norm_to_screen(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """Map 0..1000 coordinates of the whole screen (as vision models report them) to device pixels."""
    if not (0 <= x <= NORM and 0 <= y <= NORM):
        raise ValueError(f"Normalised coordinates must be between 0 and {NORM}, got ({x:g}, {y:g})")
    return min(round(x * width / NORM), width - 1), min(round(y * height / NORM), height - 1)
