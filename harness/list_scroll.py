"""Scrolls through a list with eight icons in a row and says which row of the whole list every picture starts with.

The place in the list comes from the way that was swiped, from the scroll bar, and from comparing the rows that are on both
pages. None of these is enough: a swipe ends early at the bottom, a phone may show the bar elsewhere, and rows of embers
look the same.

The end is where the bar says so, or where the list comes back to when it was pushed up a little and swiped down again.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np

from .device import Device
from .executor import ScreenLost
from .spirit_list import HEIGHT, PITCH_X, PITCH_Y, SPIRIT_LIST, TILE_H, Layout, Tile, find_tiles, normalized, tile_view

log = logging.getLogger("harness")

SWIPE_MS = 1100
SLIDE = 18  # the list goes this much further than the finger
SPARE = 0.92  # of the longest swipe that shows every row in full at least once
FROM_BOTTOM = 80  # where a swipe starts, above the end of the list
SETTLE_LOOKS, SETTLE_S = 20, 0.25
STILL = 2  # pixels that the list may seem to move while it stands still
LATE_S = 1.5  # the game can hang for a moment, and only then the list moves
MAX_PAGES = 200
MAX_IGNORED = 5  # swipes in a row that the game may ignore before the end of the list
EMPTY_LOOKS, NUDGE = 3, 60
BAR_SLACK = 4
NEAR_END = 40  # the handle is this close to where it should end: worth a look whether this is the end
PUSH_UP = 150  # must be less than a swipe down, to come back to the end
HANDLE = 70  # height of the scroll bar's handle
MIN_BAR_WAY = 40  # that the handle has gone, to tell from it how far the list goes per pixel

# To compare two pages: every so many pixels, and how much a point may differ. The right number of rows gives 0.76 or more
# on real lists. Wrong ones stay below 0.75, except between rows of embers.
STEP, MAX_DIFFERENCE, MIN_MATCH, MATCH_LEAD = 12, 25, 0.7, 0.08


@dataclass(frozen=True)
class Page:
    first_row: int  # row of the list, from 0, that tiles with row 0 stand in
    image: np.ndarray  # height 1080, the whole screen
    tiles: list[Tile]


@dataclass(frozen=True)
class _Look:
    image: np.ndarray
    tiles: list[Tile]
    bar: tuple[int, int] | None
    points: np.ndarray  # the image to compare it with others

    @property
    def top(self) -> int:
        return self.tiles[0].y


def bar_handle(image: np.ndarray, layout: Layout = SPIRIT_LIST) -> tuple[int, int] | None:
    """Upper and lower end of the scroll bar's handle, which is the only bright thing in its groove."""
    middle = image.shape[1] // 2
    start, end = layout.view[0] - 6, layout.view[1] + 6
    strip = image[start:end, middle + layout.bar_x.start : middle + layout.bar_x.stop]
    bright = (strip.min(axis=2) > 170).mean(axis=1) > 0.6
    edges = np.flatnonzero(np.diff(np.concatenate([[0], bright.astype(int), [0]])))
    runs = [(b - a, a) for a, b in zip(edges[::2], edges[1::2])]
    length, top = max(runs, default=(0, 0))
    return (int(top) + start, int(top + length) + start) if length >= 15 else None


def at_end(image: np.ndarray, layout: Layout, down: bool) -> bool:
    """Whether the list cannot go further, by its scroll bar. A list without one is short."""
    handle, (first, last) = bar_handle(image, layout), layout.bar_y
    return handle is None or (handle[1] >= last - BAR_SLACK if down else handle[0] <= first + BAR_SLACK)


class ListScroller:
    """`uncover` gets every look, and whether the list is there. It returns True if it has closed a window over it."""

    def __init__(self, device: Device, layout: Layout = SPIRIT_LIST, sleep: Callable[[float], None] = time.sleep,
                 uncover: Callable[[np.ndarray, bool], bool] = lambda image, is_list: False) -> None:
        self.device, self.layout, self._sleep, self._uncover = device, layout, sleep, uncover
        self._row = PITCH_Y * layout.zoom  # height of a row on the screen
        self._by = round((layout.view[1] - layout.view[0] - TILE_H * layout.zoom) * SPARE - SLIDE)
        self._by = min(self._by, round(2 * self._row * SPARE))
        self._size = (HEIGHT, 1920)

    def look(self) -> _Look:
        """The list once it stands still. Raises ScreenLost if it is not there, so that nothing else is ever swiped."""
        before, empty = None, 0
        for _ in range(SETTLE_LOOKS):
            shot = self.device.screenshot()
            self._size, image = shot.shape[:2], normalized(shot)
            tiles = find_tiles(tile_view(image, self.layout), self.layout)
            if self._uncover(image, bool(tiles)):
                before = None
                continue
            now = None
            if tiles:
                points = cv2.blur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (7, 7)).astype(np.int16)
                now = _Look(image, tiles, bar_handle(image, self.layout), points)
                if before and self._same(now, before):
                    return now
            before = now
            empty = 0 if tiles else empty + 1
            if self.layout.party and empty == EMPTY_LOOKS:  # these lists are so low that no row may be in view in full
                self._swipe(down=True, by=NUDGE)
                empty = 0
            self._sleep(SETTLE_S)
        raise ScreenLost(f"This is not a list with {self.layout.columns} icons in a row, or it does not stand still.")

    def _same(self, a: _Look, b: _Look) -> bool:
        """Whether nothing has moved."""
        if abs(a.top - b.top) > STILL or (a.bar is None) != (b.bar is None):
            return False
        # Without a bar it could have gone on by whole rows
        return abs(a.bar[0] - b.bar[0]) <= STILL if a.bar else self._match(a, b, 0) >= MIN_MATCH

    def _match(self, before: _Look, after: _Look, move: float) -> float:
        """The share of the screen that looks as if the list went on by `move`, at the size of `tile_view`. 0 if the pages
        have too little in common."""
        shift = round(move * self.layout.zoom)
        start, end = self.layout.view
        rows = np.arange(start + 8 + max(-shift, 0), end - 8 - max(shift, 0), STEP)
        if len(rows) * STEP < 0.8 * TILE_H * self.layout.zoom:
            return 0.0
        left = round(before.points.shape[1] / 2 + self.layout.left)
        columns = np.arange(left, round(left + PITCH_X * self.layout.zoom * self.layout.columns - 20), STEP)
        difference = np.abs(before.points[np.ix_(rows + shift, columns)] - after.points[np.ix_(rows, columns)])
        return float((difference < MAX_DIFFERENCE).mean())

    def _moves(self, before: _Look, after: _Look, down: bool) -> list[float]:
        """How far the list may have gone, by what both pages show. Several if rows look the same."""
        moves = [before.top - after.top + PITCH_Y * k for k in range(-4, 5)]
        found = {m: self._match(before, after, m) for m in moves if (m if down else -m) > -0.1 * PITCH_Y}
        best = max(found.values())
        return [m for m, share in found.items() if share >= max(MIN_MATCH, best - MATCH_LEAD)]

    def _look_after(self, before: _Look) -> _Look:
        """The list once it has moved, or stands still for longer than the game ever hangs."""
        now = self.look()
        if self._same(now, before) and not at_end(before.image, self.layout, down=True):
            self._sleep(LATE_S)
            now = self.look()
        return now

    def _swipe(self, down: bool, by: int) -> None:
        h, w = self._size
        scale = h / HEIGHT
        x = round(w / 2 + self.layout.swipe_x * scale)
        y1 = self.layout.view[1] - FROM_BOTTOM
        y2 = y1 - by
        if not down:
            y1, y2 = y2, y1
        self.device.swipe(x, round(y1 * scale), x, round(y2 * scale), SWIPE_MS)

    def _drag_bar_up(self, bar: int) -> None:
        """To the top at once, more or less: a long list takes a minute to swipe."""
        h, w = self._size
        scale = h / HEIGHT
        x = round(w / 2 + (self.layout.bar_x.start + self.layout.bar_x.stop) / 2 * scale)
        self.device.swipe(x, round((bar + HANDLE / 2) * scale), x, round((self.layout.view[0] + 10) * scale), SWIPE_MS)

    def to_top(self) -> _Look:
        look = self.look()
        if look.bar and look.bar[0] > self.layout.view[0] + 2 * HANDLE:
            self._drag_bar_up(look.bar[0])
            look = self.look()
        if self.layout.party and at_end(look.image, self.layout, down=False):
            return look  # only to choose from: it does not matter if a few pixels are missing
        start, end = self.layout.view
        ignored, by = 0, min(620, end - start - FROM_BOTTOM - 20)  # above the list a swipe does nothing
        for _ in range(MAX_PAGES):
            before = look
            self._swipe(down=False, by=by)
            look = self.look()
            if not self._same(look, before):
                ignored = 0
            elif at_end(look.image, self.layout, down=False):
                return look
            elif (ignored := ignored + 1) > MAX_IGNORED:
                break
        raise ScreenLost("The top of the list was not reached")

    def pages(self) -> Iterator[Page]:
        """The whole list from the top."""
        last = self.to_top()
        top = last.top
        places: list[tuple[float, int | None]] = [(0.0, last.bar and last.bar[0])]
        ignored, down, unsure = 0, True, False
        bottom = None  # where the list did not go on, while it is pushed up to see whether it takes swipes at all
        yield Page(0, last.image, last.tiles)
        for _ in range(MAX_PAGES):
            by = self._by if down else PUSH_UP
            self._swipe(down, by)
            look = self._look_after(last)
            if self._same(look, last):
                ignored += 1
                if down and self._is_end(look, ignored, len(places) > 1):
                    break
                if ignored > MAX_IGNORED:
                    raise ScreenLost("The list does not move any more, but this is not its end")
                near = look.bar is None or look.bar[1] >= self.layout.bar_y[1] - NEAR_END
                down = not (down and len(places) > 1 and ignored >= (1 if near else 2))
                continue
            ignored = 0
            place, is_clear = self._place(places, look, (top - look.top) % PITCH_Y, (by + SLIDE) / self.layout.zoom * (1 if down else -1),
                                          self._moves(last, look, down))
            # With a bar, only the first moves can be unclear, and they do not matter unless the list ends there
            unsure = not is_clear or (unsure and look.bar is None)
            if not down:
                bottom = places[-1][0]
            elif bottom is not None:
                if abs(place - bottom) < 0.1 * PITCH_Y:
                    break
                bottom = None
            last = look
            places.append((place, look.bar and look.bar[0]))
            if down:
                yield Page(round((place - (top - look.top)) / PITCH_Y), look.image, look.tiles)
            down = True
        else:
            raise ScreenLost("The list has no end")
        if unsure:
            raise ScreenLost("It is not clear which rows the end of the list shows")

    def _is_end(self, look: _Look, ignored: int, has_moved: bool) -> bool:
        """Whether the list ends where it has just taken no swipe."""
        if look.bar:
            return at_end(look.image, self.layout, down=True)
        # No bar: a short list, or this phone shows it elsewhere. A row that is not full is always the last one.
        return not has_moved and (ignored >= 3 or len(look.tiles) % self.layout.columns != 0)

    def _place(self, places: list[tuple[float, int | None]], look: _Look, phase: float, by: float,
               moves: list[float]) -> tuple[float, bool]:
        """How far the list is scrolled, at the size of `tile_view`, and whether that is certain.

        `phase` is exact, but only within one row. `by` is what the swipe should have done, and `moves` what the pages allow.
        """
        (far, far_bar), first_bar = places[-1], places[0][1]
        guess, has_bar = far + by, False
        if look.bar and None not in (first_bar, far_bar) and far_bar - first_bar >= MIN_BAR_WAY:
            has_bar = True
            by_bar = far + (look.bar[0] - far_bar) * far / (far_bar - first_bar)
            if abs(by_bar - guess) > PITCH_Y / 4:
                guess = by_bar  # a swipe ends early at the bottom
        if moves:
            guess = far + min(moves, key=lambda move: abs(far + move - guess))
        return round((guess - phase) / PITCH_Y) * PITCH_Y + phase, has_bar or len(moves) == 1
