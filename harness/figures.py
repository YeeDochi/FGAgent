"""Recognises a servant by the picture on a card of the party screen, or by the one that stands behind the skills in a battle.

Both show the art of the portraits in `face_cache`, but larger, and every servant's at a slightly different size and place.
So a portrait is looked for in a window that is a little larger than itself: first roughly among all of them, then closely
among those that came out best.

All sizes are pixels of the game area at a height of 720, which is `Frame.colour`.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from . import spirit_list as sl
from .face_cache import Face

ROWS, COLUMNS = sl.FACE_PART  # the part of a portrait that is compared, in its own pixels
WIDTH, HEIGHT = sl.COMPARE
CELL = (COLUMNS.stop - COLUMNS.start) / WIDTH  # pixels of the portrait in one of the compared picture, the same both ways
SPARSE = 7  # the rough look only takes every seventh cell
ROUGH_STEP = 2  # cells between two places of the rough look
CANDIDATES = 12  # servants that get a closer look
CLOSER = (-0.05, 0.0, 0.05)  # scales to try around the one of the rough look


@dataclass(frozen=True)
class Window:
    """Where the upper left corner of the portrait can be, from the corner of the card, and how large it can be."""
    left: tuple[float, float]
    top: tuple[float, float]
    scales: tuple[float, ...]  # to try roughly
    min_score: float
    min_lead: float  # over the best other servant
    columns: tuple[int, int] = (0, WIDTH)  # of the compared picture that count


# On 19 cards of 12 servants the portrait was at (-17 to 11, 20 to 45) with a scale of 1.40 to 1.65. The right servant scored
# 0.83 or more, others at most 0.78, and at least 0.10 less than the right one.
CARD = Window((-26, 22), (12, 54), (1.35, 1.45, 1.55, 1.65), 0.80, 0.06)
# From where the first skill is tapped. The battlefield is behind the figure, so the sides do not count. On 170 battles, a
# wrong servant never led by more than 0.06. Some figures have another pose than all portraits, and nobody is sure then.
BATTLE = Window((0, 48), (-189, -153), (1.05, 1.15, 1.25), 0.65, 0.08, (5, 35))


@dataclass(frozen=True)
class Match:
    face: Face
    score: float
    lead: float

    def sure(self, window: Window) -> bool:
        return self.score >= window.min_score and self.lead >= window.min_lead


@lru_cache(maxsize=None)
def _cells(columns: tuple[int, int], every: int = 1) -> np.ndarray:
    """Indices of the pixels that count, of a compared picture that is one long row."""
    cells = [r * WIDTH + c for r in range(HEIGHT) for c in range(*columns)][::every]
    return np.array([cell * 3 + channel for cell in cells for channel in range(3)])


def _normal(rows: np.ndarray) -> np.ndarray:
    """So that the product of two rows is their correlation."""
    rows = rows.astype(np.float32)
    rows = rows - rows.mean(axis=1, keepdims=True)
    return rows / (np.linalg.norm(rows, axis=1, keepdims=True) + 1e-6)


@lru_cache(maxsize=4)
def _rough(matcher: sl.FaceMatcher, columns: tuple[int, int]) -> np.ndarray:
    return _normal(matcher.pixels()[:, _cells(columns, SPARSE)])


class _View:
    """The window at the size where a portrait of this scale is as large as the compared pictures."""

    def __init__(self, picture: np.ndarray, x: float, y: float, window: Window, scale: float) -> None:
        cell = CELL * scale
        self.cell, self.window = cell, window
        self.columns, self.rows = (int((hi - lo) / cell) + 1 for lo, hi in (window.left, window.top))  # places to try
        left, top = x + window.left[0] + COLUMNS.start * scale, y + window.top[0] + ROWS.start * scale
        size = self.columns - 1 + WIDTH, self.rows - 1 + HEIGHT
        xs = np.clip(np.arange(round(left), round(left + size[0] * cell)), 0, picture.shape[1] - 1)
        ys = np.clip(np.arange(round(top), round(top + size[1] * cell)), 0, picture.shape[0] - 1)
        self.image = cv2.resize(picture[np.ix_(ys, xs)], size, interpolation=cv2.INTER_AREA)

    def looks(self, places: Iterable[tuple[int, int]]) -> np.ndarray:
        """What a portrait at each of these places (column, row) would cover, one in a row."""
        return np.stack([self.image[r : r + HEIGHT, c : c + WIDTH].reshape(-1) for c, r in places])

    def nearest(self, left: float, top: float) -> list[tuple[int, int]]:
        """The places around this corner of the portrait, which counts from the window's."""
        c, r = (round(v / self.cell) for v in (left, top))
        return [(i, k) for k in range(r - 1, r + 2) for i in range(c - 1, c + 2)
                if 0 <= i < self.columns and 0 <= k < self.rows]


def find(matcher: sl.FaceMatcher, picture: np.ndarray, x: float, y: float, window: Window) -> Match:
    """Who is on the card at (x, y). There is always somebody who looks the most like it, so ask the match if it is `sure`."""
    portraits = matcher.pixels()
    some, cells = _cells(window.columns, SPARSE), _cells(window.columns)
    views: dict[float, _View] = {}

    def view(scale: float) -> _View:
        scale = round(scale, 2)
        if scale not in views:
            views[scale] = _View(picture, x, y, window, scale)
        return views[scale]

    best: dict[int, tuple[float, int, float, float, float]] = {}  # by servant: score, portrait, scale, left, top
    rough = _rough(matcher, window.columns)
    for scale in window.scales:
        v = view(scale)
        places = [(c, r) for r in range(0, v.rows, ROUGH_STEP) for c in range(0, v.columns, ROUGH_STEP)]
        scores = rough @ _normal(v.looks(places)[:, some]).T
        at = scores.argmax(axis=1)
        for i in np.argsort(-scores[np.arange(len(at)), at])[: CANDIDATES * 4]:
            number, score = int(matcher.numbers[i]), float(scores[i, at[i]])
            if number not in best or score > best[number][0]:
                c, r = places[at[i]]
                best[number] = score, int(i), scale, c * v.cell, r * v.cell

    close = []
    for _, i, scale, left, top in sorted(best.values(), reverse=True)[:CANDIDATES]:
        portrait = _normal(portraits[i : i + 1, cells])[0]
        score = -1.0
        for step in CLOSER:
            v = view(scale + step)
            if places := v.nearest(left, top):
                score = max(score, float((_normal(v.looks(places)[:, cells]) @ portrait).max()))
        close.append((score, i))
    close.sort(reverse=True)
    return Match(matcher.faces[close[0][1]], close[0][0], close[0][0] - close[1][0])
