"""Reads who is in the support list, to pick the strongest one for a story battle.

Nothing has to be known about the battle: the game itself marks the classes that are good (orange arrow up) or bad (blue
arrow down) against its enemies, on the class tabs and on each portrait.

The weights come from 788 simulated battles of the first four chapters with a beginner's party, in which every one of six
random supports (3 to 5 stars, Lv. 25 to 100) was tried: a random one won 81%, the one of the highest level 89%, the one
with the highest `strength` 92%, and in 96% at least one of the six did. In 326 others a guest of Lv. 18, whom the game
puts first in the list, won 62%.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from . import spirit_list as sl
from .face_cache import Face
from .geometry import Point, Region
from .locations import STORY_TABS, Locations
from .support_ces import ROW_GAP, support_rows
from .vision import Frame, has_recommended_support_tab, load_template

log = logging.getLogger("harness")

PORTRAIT_DY = -33  # upper edge of the portrait, script units from the height of the button
GUEST_DY, MIN_GUEST = -247, 0.80  # the same from the mark of a guest, which scored 0.96, and other rows 0.26
SEARCH = range(-3, 4)  # the list stops scrolling anywhere
# The right servant scored 0.79 to 0.95 here, others at most 0.73, and at least 0.21 less than the right one
MIN_FACE, MIN_FACE_LEAD = 0.75, 0.12

# Pixels at height 1080. An arrow has 77 to 138 orange or 119 to 254 blue ones; the small ones of a berserker, who has
# both, 43 to 93 orange. Without an arrow there are none, but the light around the chosen tab has up to 62 blue ones.
MIN_UP, MIN_DOWN = 35, 100
UP_HUE, DOWN_HUE, MIN_SATURATION, MIN_VALUE = (5, 20), (92, 105), 170, 180
CLASS_TABS = [t for t in STORY_TABS if t not in ("recommended", "all", "extra", "mix")]  # an arrow says something here

GOOD, BAD = 1.3, 0.7  # what an arrow is worth, compared to levels
PER_STAR = 0.15  # a star more, at the same level
UNKNOWN = 0.5  # the battle cannot be planned with somebody who is not known, so anybody else about as strong is better
ENOUGH = 115.0  # looking further is not worth the time: four stars Lv. 80 of a good class, or five stars Lv. 90 of any


@dataclass(frozen=True)
class Support:
    point: Point  # where to tap it
    level: int
    up: bool  # good class against these enemies
    down: bool
    face: Face | None = None  # None: not certain who it is, or the simulator does not have this servant
    guest: bool = False

    @property
    def strength(self) -> float:
        """Roughly ATK, times how well the class suits the battle."""
        factor = 1.0 if self.up == self.down else GOOD if self.up else BAD
        if self.face is None:
            factor *= UNKNOWN
        return self.level * (1 + PER_STAR * ((self.face.rarity if self.face else 4) - 3)) * factor

    def __str__(self) -> str:
        arrow = "" if self.up == self.down else ", good class" if self.up else ", bad class"
        return f"{self.face.name if self.face else 'an unknown servant'} Lv.{self.level}{arrow}{', guest' if self.guest else ''}"


def _arrows(frame: Frame, area: Region) -> tuple[bool, bool]:
    """Whether there is an arrow up and an arrow down."""
    part = frame.crop_bgr(area)
    if part.size == 0:
        return False, False
    hue, saturation, value = cv2.split(cv2.cvtColor(part, cv2.COLOR_BGR2HSV))
    bright = (saturation > MIN_SATURATION) & (value > MIN_VALUE)
    scale = (area.w * 0.75) * (area.h * 0.75) / hue.size  # to pixels at height 1080
    up, down = (float((bright & (hue >= lo) & (hue <= hi)).sum()) * scale for lo, hi in (UP_HUE, DOWN_HUE))
    return up >= MIN_UP, down >= MIN_DOWN


def good_tabs(frame: Frame, loc: Locations) -> list[str]:
    """The class tabs that the game marks as good against the enemies of this quest, and not as bad too."""
    recommended, out = has_recommended_support_tab(frame, loc), []
    for tab in CLASS_TABS:
        p = loc.support_class(tab, recommended)
        if _arrows(frame, Region(p.x - 59, p.y - 72, 56, 59)) == (True, False):
            out.append(tab)
    return out


def _guest_rows(frame: Frame, loc: Locations) -> list[float]:
    """Height of the portrait of every guest in view."""
    area = loc.support_guest
    scores = cv2.matchTemplate(frame.crop(area), load_template("guest", frame.server), cv2.TM_CCOEFF_NORMED).max(axis=1)
    out = []
    while scores.max() >= MIN_GUEST:
        y = int(scores.argmax())
        out.append(area.y + 2.0 * y + GUEST_DY)
        scores[max(0, y - ROW_GAP) : y + ROW_GAP] = -1
    return out


def _level(gray: np.ndarray, tile: sl.Tile, guest: bool) -> int | None:
    """Of "90/90", or of "18" as guests have it."""
    if (level := sl.read_level(gray, tile)) is not None:
        return level[0]
    if not guest:  # the end of a level that was not readable would look like one of a guest
        return None
    for dy in (0, -1, 1):
        text = sl._read_text(gray, sl.replace(tile, y=tile.y + dy), sl.LEVEL_PLACE, "0123456789/", 3) or ""
        if text.isdigit() and text[0] != "0" and int(text) <= 120:
            return int(text)
    return None


def _matcher() -> sl.FaceMatcher | None:
    try:
        return sl.default_matcher()
    except (OSError, ValueError) as exc:
        log.warning("The supports cannot be recognised, only their levels: %s", exc)
        return None


@lru_cache(maxsize=None)
def _has_data(number: int) -> bool:
    from sheba.servant_lookup import find_servant

    try:
        return find_servant(str(number)) is not None
    except ValueError:
        return False


def read_supports(frame: Frame, loc: Locations) -> list[Support]:
    """The supports in view whose level is readable, from the top."""
    rows = [(y + PORTRAIT_DY, False) for y in support_rows(frame, loc)] + [(y, True) for y in _guest_rows(frame, loc)]
    if not rows:
        return []
    layout, matcher = sl.SKILL_LIST, _matcher()  # that list shows the portraits at the same size
    image = sl.tile_view(frame.bgr, layout)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    to_view = image.shape[0] / frame.bgr.shape[0]
    out = []
    for top, guest in sorted(rows):
        x, y = (round(v * to_view) for v in loc.geo.to_screen(Point(loc._support_x, top)))
        face, tile = None, sl.Tile(0, 0, x, y, "")
        if matcher:
            looks = [(matcher.match(image, t), t) for dy in SEARCH if (t := sl.replace(tile, y=y + dy)).y >= 0]
            (found, score, second, _), tile = max(looks, key=lambda look: look[0][1])
            if score >= MIN_FACE and score - second >= MIN_FACE_LEAD and _has_data(found.collection_no):
                face = found
        levels = (_level(gray, sl.replace(tile, y=tile.y + dy), guest) for dy in SEARCH)
        level = next((n for n in levels if n is not None), None)
        if level is None:
            continue
        up, down = _arrows(frame, Region(loc._support_x, top - 29, 45, 48))
        out.append(Support(Point(loc.support_list.center.x, top + 160), level, up, down, face, guest))
    return out
