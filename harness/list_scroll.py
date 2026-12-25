"""Scrolls through a list with eight icons in a row and says which row of the whole list every picture starts with.

Rows of embers look the same, so rows cannot be told apart by what they show. The place in the list comes from the way
that was swiped, and the scroll bar confirms it.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np

from .device import Device
from .executor import ScreenLost
from .spirit_list import HEIGHT, PITCH_Y, SPIRIT_LIST, TILE_H, Layout, Tile, find_tiles, normalized, tile_view

log = logging.getLogger("harness")

SWIPE_MS = 1100
SLIDE = 18  # the list goes this much further than the finger
SPARE = 0.92  # of the longest swipe that shows every row in full at least once
FROM_BOTTOM = 80  # where a swipe starts, above the end of the list
SETTLE_LOOKS, SETTLE_S = 12, 0.25
MAX_PAGES = 200
MAX_IGNORED = 5  # swipes in a row that the game may ignore before the end of the list
EMPTY_LOOKS, NUDGE = 3, 60
BAR_SLACK = 4
HANDLE = 70  # height of the scroll bar's handle


@dataclass(frozen=True)
class Page:
    first_row: int  # row of the list, from 0, that tiles with row 0 stand in
    image: np.ndarray  # height 1080, the whole screen
    tiles: list[Tile]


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


def bar_top(image: np.ndarray, layout: Layout = SPIRIT_LIST) -> int | None:
    return handle[0] if (handle := bar_handle(image, layout)) else None


def at_end(image: np.ndarray, layout: Layout, down: bool) -> bool:
    """Whether the list cannot go further, by its scroll bar. A list without one is short."""
    handle, (first, last) = bar_handle(image, layout), layout.bar_y
    return handle is None or (handle[1] >= last - BAR_SLACK if down else handle[0] <= first + BAR_SLACK)


class ListScroller:
    def __init__(self, device: Device, layout: Layout = SPIRIT_LIST, sleep: Callable[[float], None] = time.sleep) -> None:
        self.device, self.layout, self._sleep = device, layout, sleep
        self._row = PITCH_Y * layout.zoom  # height of a row on the screen
        self._by = round((layout.view[1] - layout.view[0] - TILE_H * layout.zoom) * SPARE - SLIDE)
        self._by = min(self._by, round(2 * self._row * SPARE))
        self._size = (HEIGHT, 1920)

    def look(self) -> tuple[np.ndarray, list[Tile]]:
        """The list once it stands still. Raises ScreenLost if it is not there, so that nothing else is ever swiped."""
        before, empty = None, 0
        for _ in range(SETTLE_LOOKS):
            shot = self.device.screenshot()
            self._size, image = shot.shape[:2], normalized(shot)
            tiles = find_tiles(tile_view(image, self.layout), self.layout)
            state = (tiles[0].y, self._bar(image)) if tiles else None
            if state is not None and state == before:
                return image, tiles
            before = state
            empty = 0 if tiles else empty + 1
            if self.layout.party and empty == EMPTY_LOOKS:  # these lists are so low that no row may be in view in full
                self._swipe(down=True, by=NUDGE)
                empty = 0
            self._sleep(SETTLE_S)
        raise ScreenLost(f"This is not a list with {self.layout.columns} icons in a row, or it does not stand still.")

    def _bar(self, image: np.ndarray) -> int | None:
        return bar_top(image, self.layout)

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

    def to_top(self) -> tuple[np.ndarray, list[Tile]]:
        image, tiles = self.look()
        if (bar := self._bar(image)) is not None and bar > self.layout.view[0] + 2 * HANDLE:
            self._drag_bar_up(bar)
            image, tiles = self.look()
        if self.layout.party and at_end(image, self.layout, down=False):
            return image, tiles  # only to choose from: it does not matter if a few pixels are missing
        start, end = self.layout.view
        ignored, by = 0, min(620, end - start - FROM_BOTTOM - 20)  # above the list a swipe does nothing
        for _ in range(MAX_PAGES):
            here = self._bar(image), tiles[0].y
            self._swipe(down=False, by=by)
            image, tiles = self.look()
            if (self._bar(image), tiles[0].y) != here:
                ignored = 0
            elif at_end(image, self.layout, down=False):
                return image, tiles
            elif (ignored := ignored + 1) > MAX_IGNORED:
                break
        raise ScreenLost("The top of the list was not reached")

    def pages(self) -> Iterator[Page]:
        """The whole list from the top."""
        image, tiles = self.to_top()
        top, bar0 = tiles[0].y, self._bar(image)
        offset, offsets, ignored = 0.0, [(0.0, bar0)], 0
        yield Page(0, image, tiles)
        for _ in range(MAX_PAGES):
            self._swipe(down=True, by=self._by)
            new_image, new_tiles = self.look()
            bar = self._bar(new_image)
            if bar == offsets[-1][1] and new_tiles[0].y == tiles[0].y:
                if at_end(new_image, self.layout, down=True):
                    return
                if (ignored := ignored + 1) > MAX_IGNORED:
                    raise ScreenLost("The list does not move any more, but this is not its end")
                continue
            ignored = 0
            offset = self._place(offset, offsets, bar, (top - new_tiles[0].y) % PITCH_Y)
            image, tiles = new_image, new_tiles
            offsets.append((offset, bar))
            row = (offset - (top - tiles[0].y)) / PITCH_Y
            if abs(row - round(row)) > 0.15:
                raise ScreenLost(f"The place in the list is not clear (row {row:.2f})")
            yield Page(round(row), image, tiles)
        raise ScreenLost("The list has no end")

    def _place(self, offset: float, offsets: list[tuple[float, int | None]], bar: int | None, phase: float) -> float:
        """How far the list is scrolled, at the size of `tile_view`. `phase` is exact, but only within one row."""
        guess = offset + (self._by + SLIDE) / self.layout.zoom
        far, far_bar = offsets[-1]
        bar0 = offsets[0][1]
        if bar is not None and bar0 is not None and far_bar is not None and far_bar - bar0 >= 40:
            by_bar = far + (bar - far_bar) * far / (far_bar - bar0)
            if abs(by_bar - guess) > PITCH_Y / 4:
                guess = by_bar  # the last swipe ends early at the bottom
        return round((guess - phase) / PITCH_Y) * PITCH_Y + phase
