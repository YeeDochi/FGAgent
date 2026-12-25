"""Finds the next quest of the main story on the Terminal, the map of a chapter and the quest list of a place.

The game itself marks it everywhere with the same golden NEXT, which stands above the banner, the place or the quest.
"""
from __future__ import annotations

import cv2
import numpy as np

from .geometry import SCRIPT_TO_IMAGE, Point, Region
from .vision import Frame, load_template

BELOW = 187  # script units from the middle of the mark to where to tap
# On 675 screens the mark scored 0.94 or more, and anything else at most 0.47. It swings up and down, and at the upper end it
# gets a bit dark for a moment: 0.79, and 0.77 times as bright. Behind the quest list the map with its own mark is still
# visible, but much darker: 0.4 times as bright.
MIN_SCORE, MIN_BRIGHT = 0.65, 0.60
MARKS = 4  # how many places to look at for one that is bright
# The button at the top left closes the quest list, and leaves a map for the Terminal. There, it opens the news instead.
TOP_LEFT, MIN_LABEL = Region(0, 30, 480, 110), 0.85
CLOSE_LIST, TO_TERMINAL = "close_list", "to_terminal"


def next_quest(frame: Frame) -> Point | None:
    """Where to tap for the next quest, or None if there is no mark in view."""
    sample = load_template("marks/next", "Kr")
    used, (height, width) = sample > 0, sample.shape
    scores = cv2.matchTemplate(frame.gray, sample, cv2.TM_CCOEFF_NORMED, mask=used.astype(np.uint8))
    scores[~np.isfinite(scores)] = 0  # an area of one colour
    for _ in range(MARKS):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < MIN_SCORE:
            return None
        if frame.gray[y : y + height, x : x + width][used].mean() >= MIN_BRIGHT * sample[used].mean():
            return Point((x + width / 2) / SCRIPT_TO_IMAGE, (y + height / 2) / SCRIPT_TO_IMAGE + BELOW)
        scores[max(y - height, 0) : y + height, max(x - width, 0) : x + width] = 0
    return None


def way_back(frame: Frame) -> str | None:
    """What the button at the top left does: CLOSE_LIST, TO_TERMINAL, or None if it is neither."""
    area = frame.crop(TOP_LEFT)
    scores = {name: float(cv2.matchTemplate(area, load_template(f"marks/{name}", "Kr"), cv2.TM_CCOEFF_NORMED).max())
              for name in (CLOSE_LIST, TO_TERMINAL)}
    name = max(scores, key=scores.get)
    return name if scores[name] >= MIN_LABEL else None
