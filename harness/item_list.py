"""Reads how many of each item the account has, from the list in My Room (소지 아이템 목록) of the Korean server.

`assets/items` has a picture of every material, from FGA, and of a few other items, with the names of the Korean server.
An item without a picture is still counted, but has no name.
"""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

import cv2
import numpy as np

from .account_scan import ScanError
from .battle_ocr import read_count
from .device import Device
from .list_scroll import at_end, bar_handle
from .spirit_list import Layout, normalized
from .vision import ASSETS

# On a screen of 1920x1080
COLUMNS = 278, 943  # left edges of the two cards in a row
VIEW = 150, 1075
LABEL_AT, MIN_LABEL = (208, 84), 0.90  # "소지" on a card
PICTURE = slice(0, 170), slice(0, 172)
CARD_H = 188
COUNT_AT = 551, 137  # middle of the last digit on a card

SCALES = 1.84, 1.88  # of the pictures in `assets/items`
MIN_ITEM, MIN_ITEM_LEAD = 0.90, 0.02  # right ones scored 0.94 or more; gems of another class 0.03 less, others up to 0.8
SAME_PICTURE = 0.985  # the same one scored 0.987 or more, gems of another class up to 0.97
APPLE_ITEMS = {"gold": "golden_apple", "silver": "silver_apple", "cobalt": "cobalt_apple", "bronze": "bronze_apple"}

SWIPE, SWIPE_MS = 400, 1000  # less than two rows, because only three are always complete
CARD_MIDDLE = 320  # half the width of a card
SETTLE_LOOKS, SETTLE_S = 12, 0.3
LIST = Layout(2, 1.0, COLUMNS[0] - 960, VIEW, 1700 - 960, slice(1868 - 960, 1888 - 960), (176, 1025))  # its scroll bar
MAX_IGNORED = 5  # swipes in a row that the game may ignore
# Sometimes it stops taking swipes on this list for good, but the scroll bar still works. It is used after this many.
BAR_AFTER = 2
BAR_MOVE = 370  # how far that moves the list, in pixels
MAX_PAGES = 100
LATE_S = 1.5  # the game can hang for a moment, and only then the list moves
STILL = 2  # pixels that the list may seem to move while it stands still
PUSH_UP = 250  # must be less than a swipe down, to come back to the end
CHECK_AFTER = 3  # swipes that did nothing before it is checked whether this is the end
MAX_SKIPS = 4  # how often it goes back because it came too far


@dataclass(frozen=True)
class Item:
    key: str  # file in `assets/items`, or "" for an item without a picture there
    name: str
    count: int
    picture: np.ndarray = field(repr=False, compare=False)


@lru_cache(maxsize=1)
def item_names() -> dict[str, str]:
    return json.loads((ASSETS / "items" / "names.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _pictures() -> list[tuple[str, list[np.ndarray]]]:
    out = []
    for key in item_names():
        image = cv2.imdecode(np.frombuffer((ASSETS / "items" / f"{key}.png").read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        out.append((key, [cv2.resize(image, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC) for s in SCALES]))
    return out


def which_item(picture: np.ndarray) -> str:
    """Its key, or "" if it is none of the known ones."""
    scores = [max(float(cv2.matchTemplate(picture, p, cv2.TM_CCOEFF_NORMED).max()) for p in sizes) for _, sizes in _pictures()]
    second, first = np.argsort(scores)[-2:]
    sure = scores[first] >= MIN_ITEM and scores[first] - scores[second] >= MIN_ITEM_LEAD
    return _pictures()[first][0] if sure else ""


@lru_cache(maxsize=1)
def _label() -> np.ndarray:
    return cv2.imdecode(np.frombuffer((ASSETS / "account" / "item_label.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


def _cards(gray: np.ndarray) -> list[tuple[int, int]]:
    """Upper left corners of the cards that are completely in view, in the order of the list."""
    out, (dx, dy) = [], LABEL_AT
    for x in COLUMNS:
        scores = cv2.matchTemplate(gray[:, x + dx - 8 : x + dx + _label().shape[1] + 8], _label(), cv2.TM_CCOEFF_NORMED).max(axis=1)
        for y in np.flatnonzero(scores >= MIN_LABEL):
            if scores[y] == scores[max(0, y - 60) : y + 60].max() and VIEW[0] <= y - dy and y - dy + CARD_H <= VIEW[1]:
                out.append((round(int(y - dy) / 10), x, int(y - dy)))  # both cards of a row may differ by a pixel
    rows = sorted({row for row, _, _ in out})
    row_of = {row: next(r for r in rows if row - r <= 1) for row in rows}
    return [(x, y) for _, x, y in sorted((row_of[row], x, y) for row, x, y in out)]


def read_items(image: np.ndarray, known: list[Item] | None = None) -> list[Item]:
    """The items on the screen. Raises ScanError if a number cannot be read. `known`: they need no look at all pictures."""
    gray, out = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), []
    for x, y in _cards(gray):
        picture = image[y : y + PICTURE[0].stop, x : x + PICTURE[1].stop]
        count = read_count(gray, x + COUNT_AT[0], y + COUNT_AT[1])
        same = next((i for i in known or () if same_picture(i.picture, picture)), None)
        key = same.key if same else which_item(picture)
        if count is None:
            raise ScanError(f"The number of {item_names().get(key, 'an unknown item')} cannot be read")
        out.append(Item(key, item_names().get(key, ""), count, picture.copy()))
    return out


def same_picture(a: np.ndarray, b: np.ndarray) -> bool:
    """The list can stop between two pixels, so half a pixel up and down is tried too."""
    h, w = b.shape[:2]
    for dy in (0, -0.5, 0.5):
        look = b if not dy else cv2.warpAffine(b, np.float32([[1, 0, 0], [0, 1, dy]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
        for base in (a,) if not dy else (a, cv2.blur(a, (1, 2))):
            if float(cv2.matchTemplate(base, look[4:-4, 4:-4], cv2.TM_CCOEFF_NORMED).max()) >= SAME_PICTURE:
                return True
    return False


def same_item(a: Item, b: Item) -> bool:
    return a.key == b.key if a.key and b.key else same_picture(a.picture, b.picture)


def _near(a: tuple, b: tuple) -> bool:
    """Whether two places of the list are the same: (scroll bar, cards, picture)."""
    (bar_a, cards_a, look_a), (bar_b, cards_b, look_b) = a, b
    if (bar_a is None) != (bar_b is None) or len(cards_a) != len(cards_b):
        return False
    pairs = [*(zip(bar_a[:1], bar_b[:1]) if bar_a else ()), *((p, q) for a, b in zip(cards_a, cards_b) for p, q in zip(a, b))]
    # Without a bar it could have gone on by whole rows
    return all(abs(p - q) <= STILL for p, q in pairs) and (bar_a is not None or float((np.abs(look_a - look_b) < 25).mean()) > 0.9)


def join(items: list[Item], page: list[Item]) -> list[Item] | None:
    """The list so far, and a page that overlaps with its end. None if something may lie between them."""
    if not items:
        return page
    starts = [n for n, i in enumerate(items) if page and same_item(i, page[0])]
    if not starts:
        return None
    for start in starts:  # one item can be there twice, with different dates until it expires
        if all(same_item(a, b) and a.count == b.count for a, b in zip(items[start:], page)):
            return items + page[len(items) - start :]
    a, b = next((a, b) for a, b in zip(items[starts[-1] :], page) if not same_item(a, b) or a.count != b.count)
    raise ScanError(f"{a.name or 'An item'} was read in two ways: {a.count} and {b.count} of {b.name or 'another'}")


def scan_items(device: Device, sleep: Callable[[float], None] = time.sleep,
               seen: Callable[[np.ndarray], None] = lambda image: None,
               uncover: Callable[[np.ndarray, bool], bool] = lambda image, is_list: False) -> list[Item]:
    """All items. `seen` gets every page, and `uncover` every look, like that of `ListScroller`."""
    scale = device.screenshot().shape[0] / 1080

    def settled() -> np.ndarray:
        before = None
        for _ in range(SETTLE_LOOKS):
            image = normalized(device.screenshot())
            places = _cards(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
            if uncover(image, bool(places)):
                before = None
                continue
            if places and places == before:
                return image
            before = places
            sleep(SETTLE_S)
        raise ScanError("The list of items is not there, or it does not stand still")

    def swipe(down: bool, by: int = SWIPE) -> None:
        """From the middle of a card, because the game takes no swipe that begins between two rows, and seldom one beside
        them."""
        x, y = _cards(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))[-1 if down else 0]
        x, y1 = x + CARD_MIDDLE, y + CARD_H // 2
        y2 = min(max(y1 - by if down else y1 + by, VIEW[0] + 10), VIEW[1] - 10)
        device.swipe(*(round(v * scale) for v in (x, y1, x, y2)), SWIPE_MS)

    def drag_bar(down: bool, to_top: bool = False, times: int = 1) -> None:
        top, bottom = bar_handle(image, LIST)
        x, y = 960 + (LIST.bar_x.start + LIST.bar_x.stop) // 2, (top + bottom) // 2
        by = max(round(BAR_MOVE * (bottom - top) / (VIEW[1] - VIEW[0])), 10)
        by = LIST.bar_y[0] - top - 10 if to_top else times * (by if down else -by)
        device.swipe(*(round(v * scale) for v in (x, y, x, y + by)), SWIPE_MS)

    def place(image: np.ndarray) -> tuple:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        look = cv2.blur(gray, (7, 7))[VIEW[0] + 8 : VIEW[1] - 8 : 12, COLUMNS[0] : COLUMNS[1] + 600 : 12].astype(np.int16)
        return bar_handle(image, LIST), _cards(gray), look

    def moved() -> tuple[np.ndarray, bool]:
        """The list once it has moved, or stands still for longer than the game ever hangs, and which of these it is."""
        before = place(image)
        if _near(place(now := settled()), before):
            sleep(LATE_S)
            now = settled()
        return now, not _near(place(now), before)

    def is_end() -> bool:
        """Push the list up a little and swipe it down again. If it comes back to the same place, that is its end, wherever
        this phone shows the scroll bar."""
        nonlocal image
        bottom = place(image)
        swipe(down=False, by=PUSH_UP)
        image, takes_swipes = moved()
        if not takes_swipes:
            if bottom[0] is None:
                return False
            drag_bar(down=False)
            image, has_moved = moved()
            if not has_moved:
                return False
        for _ in range(2):
            if takes_swipes or bar_handle(image, LIST) is None:
                swipe(down=True)
            else:
                drag_bar(down=True, times=2)
            image, has_moved = moved()
            if has_moved:
                return _near(place(image), bottom)
        return False

    image, ignored = settled(), 0
    for _ in range(MAX_PAGES):
        if at_end(image, LIST, down=False):
            break
        if ignored >= BAR_AFTER:
            drag_bar(down=False, to_top=True)
        else:
            swipe(down=False)
        image, has_moved = moved()
        ignored = 0 if has_moved else ignored + 1
    else:
        raise ScanError("The top of the list of items was not reached")
    items, ignored, skips, too_far, ever_moved = read_items(image), 0, 0, False, False
    seen(image)
    for _ in range(MAX_PAGES):
        has_bar = bar_handle(image, LIST) is not None
        # Without a bar it is short, or this phone shows it elsewhere
        if not too_far and (at_end(image, LIST, down=True) if has_bar else not ever_moved and ignored == 3):
            return items
        (drag_bar if ignored >= BAR_AFTER and has_bar else swipe)(down=not too_far)
        image, has_moved = moved()
        if not has_moved:  # the game ignores one now and then
            ignored += 1
            if ignored > MAX_IGNORED:
                raise ScanError("The list of items does not move any more, but this is not its end")
            if ignored < CHECK_AFTER or too_far or not (has_bar or ever_moved):
                continue
            before = place(image)
            if is_end():
                return items
            if not _near(place(image), before):
                ignored, items = 0, join(items, read_items(image, items[-12:])) or items
            continue
        ignored, ever_moved = 0, True
        longer = join(items, read_items(image, items[-12:]))
        too_far = longer is None
        if too_far:
            skips += 1
            if skips > MAX_SKIPS:
                raise ScanError("Some items were skipped while scrolling")
            continue
        seen(image)
        items = longer
    raise ScanError("The list of items has no end")


def merge_resources(roster: dict[str, Any], qp: int, items: list[Item]) -> dict[str, Any]:
    """Put QP and the items into the roster, in place of those of the last scan. Returns it.

    "_items" has all of them in the order of the game. "_resources" has QP, and how many apples of each kind there are;
    a kind is left out if it could be one of the items without a name.
    """
    count: dict[str, int] = {}
    for item in items:
        count[item.key] = count.get(item.key, 0) + item.count
    unknown = any(not i.key for i in items)
    apples = {kind: count.get(key, None if unknown else 0) for kind, key in APPLE_ITEMS.items()}
    roster["_items"] = [{"key": i.key, "name": i.name, "count": i.count} for i in items]
    roster["_resources"] = {"qp": qp, "apples": {k: n for k, n in apples.items() if n is not None}}
    return roster
