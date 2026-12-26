"""Goes through the menus that show what the account has, and reads them.

Every tap is checked: the screen before it must be the expected one, told by its title, and the one after it too.
Otherwise ScreenLost is raised and nothing more is tapped. The way never comes near the buttons that enhance, sell or
burn something: it only opens lists, sorts them, scrolls and closes them.
"""
from __future__ import annotations

import itertools
import logging
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .account_scan import (
    NEWEST, Cards, ScanError, agreed, collect, collect_top, count_materials, describe, is_other_account, is_scanned, is_unclear,
    merge_ces, merge_changes, merge_into_roster, newer_than, numbers_of,
)
from .battle_ocr import read_count
from .device import Device
from .executor import ScreenLost
from .item_list import merge_resources, scan_items
from .list_scroll import ListScroller, Page
from .roster_scanner import load_roster, save_roster
from .spirit_list import (
    APPEND_LIST, HEIGHT, SKILL_LIST, SPIRIT_LIST, FaceMatcher, Layout, Tile, ce_matcher, find_tiles, normalized, read_page,
    tile_view,
)
from .vision import ASSETS

log = logging.getLogger("harness")

PARTS = ("servants", "ces", "resources")  # methods of AccountWalk
UPDATE = "changes"  # one more: only the servants that are new or have grown. In two minutes instead of nine
EMBERS = "embers"  # and the cards that raise servants, without the servants
WIDTH = 1920
MIN_LOOK = 0.85  # what is there scores 0.95 or more, other titles up to 0.42
LOOKS, LOOK_S = 16, 0.5
FEW_LOOKS = 3  # for a title that may just be coming in
MORE_LOOKS, MORE_LOOK_S = 3, 0.4  # at cards that could not be read
AFTER_TAP_S = 0.6

# Sample -> where its upper left corner is. None: anywhere in the list of the menu
PLACES: dict[str, tuple[int, int] | None] = {
    "title_card": (1500, 5), "title_formation": (1300, 5), "title_enhance": (1300, 5), "title_skill": (1300, 5),
    "title_append": (1300, 5), "title_level": (1430, 5), "title_ascension": (1530, 5), "sort_level": (1590, 168), "sort_np": (1590, 168), "sort_dialog": (700, 65),
    "title_my_room": (1610, 8), "title_terminal": (1650, 8), "title_items": (1270, 5),
    "title_party": (1490, 12),
    "order_down": (1828, 142), "order_down_card": (1828, 142), "order_newest": (1828, 142),  # the mark over the arrow
    "help_close": (1845, 27), "news_close": (1696, 42), "notice_close": (860, 805), "menu_close": (1690, 680),
    "entry_skill": None, "entry_append": None, "entry_items": None, "entry_level": None, "entry_ascension": None,
    "title_gate": (1405, 5), "title_daily": (1490, 5), "entry_gate": None, "entry_daily": None,
    "title_choose_servant": (1460, 5), "title_choose_ce": (1370, 5), "party_cancel": (150, 1022), "cancel_party": (790, 60),
    "to_terminal": (37, 28), "close_list": (37, 28)}
# The first and last column of every letter in the samples of the titles. The menus look different in the first part of the
# story: another background, and the letters stand closer. So each letter is looked for on its own.
LETTERS: dict[str, tuple[tuple[int, int], ...]] = {
    "title_card": ((56, 115), (141, 201), (229, 291), (308, 383)),
    "title_formation": ((438, 504), (515, 579)),
    "title_enhance": ((438, 513), (525, 602)),
    "title_skill": ((224, 298), (313, 376), (427, 501), (509, 587)),
    "title_append": ((14, 75), (89, 159), (166, 240), (269, 343), (353, 416), (452, 527), (528, 602)),
    "title_level": ((23, 86), (106, 166), (183, 256), (291, 365), (370, 448)),
    "title_ascension": ((25, 83), (113, 173), (203, 267), (295, 355)),
    "title_my_room": ((9, 86), (109, 170), (191, 274)),
    "title_terminal": ((7, 67), (99, 160), (191, 252)),
    "title_items": ((8, 83), (92, 154), (198, 273), (281, 341), (361, 423), (464, 539), (544, 619)),
    "title_party": ((8, 84), (102, 162), (232, 297), (319, 383)),
    "title_gate": ((10, 84), (89, 152), (166, 240), (271, 334), (350, 410), (424, 497)),
    "title_daily": ((4, 78), (89, 151), (192, 254), (265, 338), (344, 412)),
    "title_choose_servant": ((18, 80), (99, 158), (182, 246), (277, 340), (358, 419)),
    "title_choose_ce": ((14, 77), (94, 154), (176, 240), (255, 325), (361, 424), (442, 503))}
# Right letters score 0.75 or more, the lowest in front of a bright background. A wrong title always has one below 0.5
MIN_LETTER, MIN_LETTERS = 0.6, 0.75  # each letter, and all of a title on average
LETTER_SLACK = 20  # how far a letter may stand from its place next to the letter after it
MIN_SHARE_BRIGHT = 0.6  # of the brightness of a sample. What lies under a dialog has 0.3
MIN_BRIGHT = 200  # titles are white; under a dialog, and while a party is changed, they are dimmed to 77
WORD_BEFORE = 110, 15  # where the end of another word would be, left of the first letter
WORD_ROWS = slice(8, 38)  # only letters as tall as those of a title reach there, not the explanations beside it
MIN_WORD = 0.8  # for `shows`
MENUS = ("title_formation", "title_enhance", "title_my_room", "title_terminal")  # screens with the MENU button
WAYS_BACK = "to_terminal", "close_list"  # the button at the top left of a map of the story, and of the quests of a place
MENU_ENTRIES = slice(150, 890), slice(1060, 1720)  # not under the MENU button

CLOSE, MENU, NOTICE_CLOSE = (137, 63), (1845, 975), (960, 843)
MAX_NOTICES = 15  # a day can start with several login bonuses
MAX_HELPS = 5  # windows with an X at the top right: explanations of a screen that is opened the first time, and the news
MAX_PAGES = 15  # of them, one right after the other
TERMINAL, FORMATION, ENHANCE, MY_ROOM = (204, 890), (454, 890), (708, 890), (1713, 895)
SPIRIT_ORIGINS = (1430, 705)
SERVANT_TAB, CE_TAB, CHOOSE_SERVANT = (148, 193), (430, 193), (295, 600)
GRID, GRID_SIZES = (48, 1008), 4  # the button at the bottom left, and how many sizes it goes through
NO_SERVANT = 296, 610  # the plus where the servant to raise will be
SIZE_LOOKS = 3  # at a list with cards of another size, which may still be coming in
# A window at an unknown place: every window has its X somewhere else, and the news draw it in any size. The usual sizes first
CROSS_SCALES = 1.0, 0.9, 1.12, 1.25, 0.8, 1.4, 0.7, 1.57
CROSS_AREA = slice(0, 560), slice(860, None)
NEXT_SCALES = 1.0, 0.92, 0.82, 0.75, 1.1  # the explanations are as wide as the screen allows
NEXT_AREA = slice(600, 1080), slice(1260, None)
BUTTON_AREA = slice(480, 1020), slice(400, 1520)  # not the button that leaves a menu, which says 닫기 at the top
MIN_SHARE_CONTRAST = 0.6  # of a sample. An X has 0.94 or more, what looks a little like one up to 0.2
STUCK_AFTER = 6  # every so many looks for something that should be there, two look for a window over it
QP_AT, QP_SCALE = (1296, 1038), 1.23  # last digit of "보유QP" before a servant is chosen, and how much smaller it is
SORT, SORT_OK = (1687, 194), (1280, 952)
SORT_BY = {"sort_level": (480, 286), "sort_np": (1116, 286)}
# The dialog of the sort button. Smart sorting (only in the Enhance menu) and select sorting put some cards first
SORT_KEYS = [(x, y) for y in (286, 428, 574) for x in (480, 798, 1116, 1434)]
BY_LEVEL, BY_NP, BY_DATE = (480, 286), (1116, 286), (1116, 574)
SMART_SORTING, SELECT_SORTING, SELECT_SORTING_ALONE = (866, 706), (1530, 706), (1200, 706)
ENHANCE_SWITCHES, SPIRIT_SWITCHES = (SMART_SORTING, SELECT_SORTING), (SELECT_SORTING_ALONE,)
DIRECTION = (1869, 200)


@lru_cache(maxsize=None)
def _sample(name: str) -> np.ndarray:
    return cv2.imdecode(np.frombuffer((ASSETS / "account" / f"{name}.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


def find(image: np.ndarray, name: str) -> tuple[int, int] | None:
    """The middle of a title, button or menu entry on a screen of 1920x1080, or None if it is not there."""
    gray, sample = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), _sample(name)
    if name in LETTERS:
        # The thin word in front of "편성" on the party screen is not always seen as one
        if name == "title_formation" and _find_title(gray, _sample("title_party"), "title_party"):
            return None
        return _find_title(gray, sample, name)
    h, w = sample.shape
    if (place := PLACES[name]) is not None:
        x0, y0 = place[0] - 3, place[1] - 3
        area = gray[y0 : y0 + h + 6, x0 : x0 + w + 6]
    else:
        x0, y0 = MENU_ENTRIES[1].start, MENU_ENTRIES[0].start
        area = gray[MENU_ENTRIES]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))
    if score < MIN_LOOK or area[y : y + h, x : x + w].mean() < MIN_SHARE_BRIGHT * sample.mean():
        return None
    return x0 + x + w // 2, y0 + y + h // 2


def shows(image: np.ndarray, name: str, middle: tuple[int, int]) -> bool:
    """Whether a sample is here, up to 12 pixels away."""
    sample = _sample(name)
    h, w = sample.shape
    x, y = middle[0] - w // 2 - 12, middle[1] - h // 2 - 12
    area = cv2.cvtColor(image[max(y, 0) : y + h + 24, max(x, 0) : x + w + 24], cv2.COLOR_BGR2GRAY)
    if area.shape[0] < h or area.shape[1] < w:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))[1] >= MIN_WORD


@lru_cache(maxsize=None)
def _crosses() -> list[np.ndarray]:
    return [cv2.resize(_sample(name), None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            for scale in CROSS_SCALES for name in ("help_close", "news_close")]


@lru_cache(maxsize=None)
def _next_buttons() -> tuple[np.ndarray, ...]:
    return tuple(cv2.resize(_sample("help_next"), None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC) for s in NEXT_SCALES)


def find_close(image: np.ndarray, with_button: bool = False) -> tuple[int, int] | None:
    """What closes a window that nobody expected: an X at any place and of any size. An explanation of several pages only has
    it on the last one, and 다음 on the others. `with_button`: also a button that says 닫기. This takes much longer than
    `find`."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    for sample in _crosses():
        if at := _find_surely(gray, sample, CROSS_AREA):
            return at
    for sample in _next_buttons():
        if at := _find_surely(gray, sample, NEXT_AREA):
            return at
    return _find_surely(gray, _sample("notice_close"), BUTTON_AREA) if with_button else None


def _find_surely(gray: np.ndarray, sample: np.ndarray, part: tuple[slice, slice]) -> tuple[int, int] | None:
    """The middle of it. What only has a similar shape is much paler."""
    area, (h, w) = gray[part], sample.shape
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))
    if score < MIN_LOOK or area[y : y + h, x : x + w].std() < MIN_SHARE_CONTRAST * sample.std():
        return None
    return part[1].start + x + w // 2, part[0].start + y + h // 2


def _find_title(gray: np.ndarray, sample: np.ndarray, name: str) -> tuple[int, int] | None:
    """Letter by letter from the right end, where all titles stop at about the same place."""
    (x0, y0), rows, shift = PLACES[name], slice(4, min(len(sample), 88) - 4), 0
    scores = []
    for first, last in reversed(LETTERS[name]):
        letter = sample[rows, max(first - 3, 0) : last + 3]
        x = max(x0 + max(first - 3, 0) + shift - LETTER_SLACK, 0)
        area = gray[y0 + rows.start - 3 : y0 + rows.stop + 3, x : x + letter.shape[1] + 2 * LETTER_SLACK]
        if area.shape[1] < letter.shape[1]:
            return None
        _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(area, letter, cv2.TM_CCOEFF_NORMED))
        h, w = letter.shape
        if score < MIN_LETTER or np.quantile(area[at[1] : at[1] + h, at[0] : at[0] + w], 0.95) < MIN_BRIGHT:
            return None
        scores.append(score)
        shift += at[0] - LETTER_SLACK
    left = x0 + LETTERS[name][0][0] + shift
    before = gray[y0 + WORD_ROWS.start : y0 + WORD_ROWS.stop, max(left - WORD_BEFORE[0], 0) : max(left - WORD_BEFORE[1], 0)]
    if np.mean(scores) < MIN_LETTERS or _has_text(before):  # e.g. the title of another screen that ends with the same word
        return None
    return (left + x0 + LETTERS[name][-1][1]) // 2, y0 + len(sample) // 2


def _has_text(gray: np.ndarray) -> bool:
    """White strokes with a dark outline. Bright parts of the background fade out slowly."""
    dark = cv2.erode(gray, np.ones((9, 9), np.uint8))
    return bool(((gray >= 228) & (dark <= gray.astype(int) - 45)).sum() > 80)


class OtherAccount(ScanError):
    """The two would be mixed up."""


class MenuWalk:
    """Steps between the screens in PLACES."""

    closes_dialogs = False  # with a button that says 닫기, wherever it comes up. Not where it could end what was begun

    def __init__(self, device: Device, *, say: Callable[[str], None] = log.info,
                 sleep: Callable[[float], None] = time.sleep, save_frames: str | Path | None = None) -> None:
        self.device, self.say, self._sleep = device, say, sleep
        self._save_to = Path(save_frames) if save_frames else None  # keeps every page that was read
        self._scale = 1.0  # size of the device's screen compared to 1920x1080
        self._helps = 0  # how many windows were closed that nobody expected
        self._closed = 0  # of them in a row
        self._strange, self._last_title = 0, None  # looks in a row that showed nothing known
        self._stuck = False  # whether what is expected has not come up for some time

    # -- steps ----------------------------------------------------------------------------------
    def _shot(self) -> np.ndarray:
        """The screen, after closing what may cover it: a new account sees an explanation on most screens, and the news
        open by themselves once a day."""
        while True:
            shot = self.device.screenshot()
            self._scale, image = shot.shape[0] / HEIGHT, normalized(shot)
            if abs(image.shape[1] - WIDTH) > 2:
                raise ScreenLost("The account can only be read on a 16:9 screen, e.g. 1920x1080")
            if not self._uncover(image):
                return image

    def _uncover(self, image: np.ndarray, expected: bool = True) -> bool:
        """Closes a window that covers the screen. `expected`: False if what should be there is not, whatever the title says.
        Returns whether it did, so that the image is out of date."""
        close = find(image, "help_close") or find(image, "news_close") or self._unexpected(image, expected)
        if not close:
            if not self._strange:  # only then it is really gone
                self._closed = 0
            return False
        self._closed += 1
        if self._closed > MAX_PAGES:
            raise ScreenLost("The window that covers the screen does not close. Nothing more is tapped.")
        self._tap(close)
        self._helps += 1
        self._strange = 0  # it still fades out
        return True

    def _unexpected(self, image: np.ndarray, expected: bool) -> tuple[int, int] | None:
        """What closes a window at a place where none was seen before. That takes long, so only if nothing else explains the
        screen."""
        self._strange = 0 if expected and not self._stuck and self._is_known(image) else self._strange + 1
        return find_close(image, self.closes_dialogs) if self._strange >= 2 else None  # one menu fades into the next

    def _is_known(self, image: np.ndarray) -> bool:
        """Whether this is one of the screens on the way, so that nothing covers it."""
        titles = [n for n in PLACES if n.startswith("title_")]
        name = next((n for n in (self._last_title, *titles, "sort_dialog", "menu_close", *WAYS_BACK) if n and find(image, n)), None)
        if name in titles:
            self._last_title = name
        return name is not None

    def _follow(self, act: Callable[[], None], *names: str) -> str:
        """Do something that opens one of these, and once more if a window came up that took the tap. `act` has to check that
        the right screen is there."""
        for _ in range(MAX_HELPS):
            before = self._helps
            act()
            if name := self._appears(*names):
                return name
            if self._helps == before:
                break
        raise ScreenLost(f"Expected {' or '.join(names)}, but the screen shows something else. Nothing more is tapped.")

    def _where(self) -> str | None:
        image = self._shot()
        return next((n for n in PLACES if n.startswith("title_") and find(image, n)), None)

    def _appears(self, *names: str, looks: int = LOOKS) -> str | None:
        try:
            for look in range(looks):
                self._stuck = look % STUCK_AFTER >= STUCK_AFTER - 2
                image = self._shot()
                if name := next((n for n in names if find(image, n)), None):
                    return name
                self._sleep(LOOK_S)
        finally:
            self._stuck = False
        return None

    def _wait_for(self, *names: str) -> str:
        if name := self._appears(*names):
            return name
        raise ScreenLost(f"Expected {' or '.join(names)}, but the screen shows something else. Nothing more is tapped.")

    def _tap(self, point: tuple[int, int]) -> None:
        self.device.tap(round(point[0] * self._scale), round(point[1] * self._scale))
        self._sleep(AFTER_TAP_S)

    def _swipe_menu(self, by: int) -> None:
        x, y1, y2 = (round(v * self._scale) for v in (1500, 575 + by // 2, 575 - by // 2))
        self.device.swipe(x, y1, x, y2, 700)
        self._sleep(1.0)

    # -- ways -----------------------------------------------------------------------------------
    def _to_menu(self, title: str, icon: tuple[int, int]) -> None:
        """Open one of MENUS from any screen that is known here."""
        self._close_notices()
        titles = [n for n in PLACES if n.startswith("title_")]
        for _ in range(8):
            # The maps of the story and the quests on them have titles of their own, and lead to the Terminal
            here = self._appears(*titles, looks=FEW_LOOKS) or self._wait_for(*titles, *WAYS_BACK)
            if here == title:
                return
            if here in MENUS:
                if here == "title_terminal":
                    self._close_notices()
                self._tap(MENU)
                if self._appears("menu_close"):  # it does not if the screen was still coming in
                    self._tap(icon)
            else:
                self._tap(CLOSE)  # from a list to its screen, and from there to the menu
        raise ScreenLost(f"{title} was not reached")

    def _close_notices(self) -> None:
        """Those of login bonuses, which cover the Terminal from 4 in the morning."""
        for _ in range(MAX_NOTICES):
            image = self._shot()
            if not (find(image, "title_terminal") and find(image, "notice_close")):
                return
            self._tap(NOTICE_CLOSE)
            self._sleep(1.0)
        raise ScreenLost("The notices on the Terminal do not end")

    def _open_entry(self, name: str, menu: str = "title_enhance") -> None:
        for by in (0, -600, -600, 450, 450, 450, 450):
            if by:
                self._swipe_menu(by)
            self._wait_for(menu)
            if point := find(self._shot(), name):
                return self._tap(point)
        raise ScreenLost(f"The menu has no {name}")

    def _enter(self, entry: str, opens: str, menu: str = "title_enhance") -> None:
        """From a menu that is open to a screen behind it."""
        self._follow(lambda: self._open_entry(entry, menu), opens)


class PageReader:
    """Reads one page of a list after the other. What is not certain is looked at again right away, because light that moves
    over a card is gone a moment later. Otherwise a single card could spoil minutes of work.

    `dated` is for a list that shows dates instead of levels. `servants_only`: the materials behind the servants do not matter.
    Not every order of the list shows their level."""

    def __init__(self, device: Device, layout: Layout, matcher: FaceMatcher | None = None, *, dated: bool = False,
                 servants_only: bool = False, sleep: Callable[[float], None] = time.sleep,
                 uncover: Callable[[np.ndarray], bool] = lambda image: False):
        self.device, self.layout, self.matcher, self._sleep, self._uncover = device, layout, matcher, sleep, uncover
        self.dated, self.servants_only = dated, servants_only
        self.pages: list[tuple[int, list[Tile]]] = []  # (first row, tiles)
        self._seen: dict[int, list[Tile]] = {}  # place in the list -> all readings of the card there

    @property
    def unclear(self) -> list[int]:
        """The places of the cards that no look so far could read"""
        return [place for place, tiles in sorted(self._seen.items())
                if not (self.servants_only and any(t.material or t.is_material for t in tiles))
                and ((card := agreed(tiles)) is None or is_unclear(card, self.layout, self.dated))]

    def _read(self, image: np.ndarray) -> list[Tile]:
        return read_page(image, self.matcher, layout=self.layout)

    def _place(self, first_row: int, t: Tile) -> int:
        return (first_row + t.row) * self.layout.columns + t.column

    def _add(self, first_row: int, tiles: list[Tile]) -> None:
        self.pages.append((first_row, tiles))
        for t in tiles:
            self._seen.setdefault(self._place(first_row, t), []).append(t)

    def add(self, page: Page) -> None:
        tiles = self._read(page.image)
        self._add(page.first_row, tiles)
        places = {self._place(page.first_row, t) for t in tiles}
        for _ in range(MORE_LOOKS):
            if not places.intersection(self.unclear):
                return
            self._sleep(MORE_LOOK_S)
            image = normalized(self.device.screenshot())
            if self._uncover(image):
                continue
            again = self._read(image)
            same = [(t.row, t.column) for t in tiles] == [(t.row, t.column) for t in again]
            if not same or any(abs(a.y - b.y) > 2 for a, b in zip(tiles, again)):
                return  # the list has moved
            self._add(page.first_row, again)

    def check_above(self, row: int) -> None:
        """Stops right away, rather than at the end of the list, if a card above this row is not certain: nobody will see it
        again. Raises ScanError."""
        if lost := [p for p in self.unclear if p // self.layout.columns < row]:
            raise ScanError(f"A card is not certain: {describe(lost[0], self._seen[lost[0]][-1], self.layout.columns)}")


class AccountWalk(MenuWalk):
    saved: dict[str, Any] = {"servants": []}  # the roster that will be updated
    closes_dialogs = True

    def _check_account(self, cards: Cards) -> None:
        if is_other_account(self.saved, cards):
            raise OtherAccount("The game shows another account than the one in the roster file")

    # -- the lists ------------------------------------------------------------------------------
    def _sort(self, order: str) -> None:
        self._wait_for("title_card")
        if find(self._shot(), order):
            return
        self._follow(lambda: self._tap(SORT), "sort_dialog")
        self._follow(lambda: (self._tap(SORT_BY[order]), self._tap(SORT_OK)), order)

    def _open_tab(self, tab: tuple[int, int]) -> None:
        """A tab of the Spirit Origin List, with eight icons in a row. Each tab remembers its own size."""
        self._wait_for("title_card")
        self._tap(tab)
        for tries in range(GRID_SIZES):
            helps = self._helps
            for _ in range(2 * LOOKS):
                image = self._shot()
                if find(image, "title_card") and _is_open(image, tab):
                    break
                if helps != self._helps and find(image, "title_card"):  # perhaps the tap went to the window
                    helps = self._helps
                    self._tap(tab)
                self._sleep(LOOK_S)
            else:
                raise ScreenLost("The tab did not open. Nothing more is tapped.")
            if find_tiles(tile_view(image, SPIRIT_LIST), SPIRIT_LIST):
                return
            if tries < GRID_SIZES - 1:
                self._tap(GRID)
        raise ScreenLost("The list does not show eight icons in a row")

    def _sorting(self, switches: tuple[tuple[int, int], ...], wanted: tuple | None = None
                 ) -> tuple[tuple[int, int], frozenset[tuple[int, int]]]:
        """What is chosen in the sort dialog: the key, and the switches that are on. Two equal looks, as it fades in, or
        one that shows what is `wanted`."""
        before = None
        for _ in range(LOOKS):
            if not find(shot := self._shot(), "sort_dialog"):
                self._sleep(LOOK_S)
                continue
            image = shot.astype(int)
            keys = [k for k in SORT_KEYS if image[k[1] - 15 : k[1] + 15, k[0] - 100 : k[0] - 70].min(axis=2).mean() > 170]
            on = frozenset(s for s in switches if np.ptp(
                image[s[1] - 30 : s[1] + 30, s[0] - 42 : s[0] + 42].reshape(-1, 3).mean(axis=0)) > 90)
            now = (keys[0], on) if len(keys) == 1 else None
            if now and now in (before, wanted):
                return now
            before = now
            self._sleep(0.2)
        raise ScreenLost("The sort settings cannot be read. Nothing more is tapped.")

    def _set_sorting(self, title: str, key: tuple[int, int], on: Iterable[tuple[int, int]] = (),
                     switches: tuple[tuple[int, int], ...] = ENHANCE_SWITCHES) -> tuple[tuple[int, int], frozenset]:
        """Returns what was chosen before, to set it again afterwards."""
        def ask() -> None:
            self._wait_for(title)
            self._tap(SORT)

        self._follow(ask, "sort_dialog")
        before, wanted = self._sorting(switches), (key, frozenset(on))
        now, helps = before, None
        while now != wanted and helps != self._helps:  # a window that came up took the taps
            helps = self._helps
            for switch in now[1] ^ wanted[1]:
                self._tap(switch)
            if now[0] != key:
                self._tap(key)
            now = self._sorting(switches, wanted)
        if now != wanted:
            raise ScreenLost("The list cannot be sorted. Nothing more is tapped.")
        self._follow(lambda: self._tap(SORT_OK), title)
        self._sleep(1.0)  # the list behind it is put in order
        return before

    def _direct(self, order: str) -> bool:
        """Let the list begin with the highest level or the newest card. Returns whether it began with the others."""
        if self._appears(order, looks=4):
            return False
        self._follow(lambda: self._tap(DIRECTION), order)
        return True

    def _to_spirit_origins(self) -> None:
        def ask() -> None:
            self._wait_for("title_formation")
            self._tap(SPIRIT_ORIGINS)

        if self._where() != "title_card":
            self._to_menu("title_formation", FORMATION)
            self._follow(ask, "title_card")

    def _open_servants(self, title: str, layout: Layout) -> None:
        """The list to choose a servant from, on one of the screens of the Enhance menu, with icons as large as `layout` has
        them. Each of these lists remembers its own size."""
        self._wait_for(title)
        self._tap(CHOOSE_SERVANT)
        others = 0
        for _ in range(GRID_SIZES * LOOKS):
            helps, image = self._helps, self._shot()
            if helps != self._helps:  # it came up after the title, and perhaps the tap went to it
                self._sleep(1.0)
                image = self._shot()
            if find_tiles(tile_view(image, layout), layout):
                return
            is_other = helps == self._helps and find(image, title) and not shows(image, "no_servant", NO_SERVANT)  # a list
            others = others + 1 if is_other else 0
            if helps != self._helps:
                self._tap(CHOOSE_SERVANT)
            elif others == SIZE_LOOKS:
                self._tap(GRID)
                others = 0
            self._sleep(LOOK_S)
        raise ScreenLost("The list of servants did not open. Nothing more is tapped.")

    def _save(self, name: str, page: Page) -> None:
        if self._save_to:
            path = self._save_to / f"{name}_{page.first_row:03}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".png", page.image)[1].tobytes())

    def _scan(self, name: str, layout: Layout = SPIRIT_LIST, servants_only: bool = False,
              matcher: FaceMatcher | None = None) -> Cards:
        reader = PageReader(self.device, layout, matcher, servants_only=servants_only, sleep=self._sleep, uncover=self._uncover)
        # Read while the list stands still. In parallel, reading slows the emulator down so much that swipes go wrong.
        for page in ListScroller(self.device, layout, sleep=self._sleep, uncover=self._uncover).pages():
            self._save(name, page)
            reader.add(page)
            if servants_only and _only_materials(reader.pages[-1][1]):
                break
            if not servants_only:
                reader.check_above(page.first_row)
        return collect(reader.pages, servants_only=servants_only, layout=layout)

    def _scan_top(self, name: str, title: str, key: tuple[int, int], layout: Layout = SPIRIT_LIST,
                  switches: tuple[tuple[int, int], ...] = ENHANCE_SWITCHES) -> tuple[Cards, tuple]:
        """The cards of the open list that are above level 1 (or NP level 1), and how the list was sorted before."""
        before = self._set_sorting(title, key, switches=switches)
        turned = self._direct("order_down_card" if title == "title_card" else "order_down")
        reader = PageReader(self.device, layout, servants_only=True, sleep=self._sleep, uncover=self._uncover)
        for page in ListScroller(self.device, layout, sleep=self._sleep, uncover=self._uncover).pages():
            self._save(name, page)
            reader.add(page)
            if any(t.material or t.level == 1 for t in reader.pages[-1][1]):
                break
        if turned:
            self._tap(DIRECTION)
        return collect_top(reader.pages, layout), before

    def _scan_newest(self, known: list[int], cards: int | None = None) -> tuple[Cards, tuple]:
        """The servants of the open list, from the newest to those that were already there the last time. All of them if
        nothing is known from then. `cards`: this many are enough. And how the list was sorted before."""
        before = self._set_sorting("title_skill", BY_DATE)
        turned = self._direct("order_newest")
        reader = PageReader(self.device, SKILL_LIST, dated=True, sleep=self._sleep, uncover=self._uncover)
        newest: Cards = {}
        for page in ListScroller(self.device, SKILL_LIST, sleep=self._sleep, uncover=self._uncover).pages():
            self._save("newest", page)
            reader.add(page)
            newest = collect(reader.pages, layout=SKILL_LIST, dated=True)
            if newer_than(numbers_of(newest), known) or cards and len(newest) >= cards:
                break
        if turned:
            self._tap(DIRECTION)
        return newest, before

    # -- all of it ------------------------------------------------------------------------------
    def changes(self) -> dict[str, Cards]:
        """The arguments of `merge_changes`: the servants that came since the last time, and all that are above level 1.
        The lists begin with them, so most of each list is not looked at."""
        out: dict[str, Cards] = {}
        self._to_menu("title_enhance", ENHANCE)
        self._enter("entry_skill", "title_skill")
        self._open_servants("title_skill", SKILL_LIST)
        self.say("1/4 레벨과 스킬")
        out["by_skill"], before = self._scan_top("top_skill", "title_skill", BY_LEVEL, SKILL_LIST)
        try:
            self._check_account(out["by_skill"])
        except OtherAccount:
            self._set_sorting("title_skill", *before)
            raise
        self.say("2/4 새로 생긴 서번트")
        out["newest"], _ = self._scan_newest(self.saved.get("_newest", []))
        self._set_sorting("title_skill", *before)
        self._to_menu("title_enhance", ENHANCE)
        self._enter("entry_append", "title_append")
        self._open_servants("title_append", APPEND_LIST)
        self.say("3/4 어펜드 스킬")
        out["by_append"], before = self._scan_top("top_append", "title_append", BY_LEVEL, APPEND_LIST)
        self._set_sorting("title_append", *before)
        self._to_spirit_origins()
        self._open_tab(SERVANT_TAB)
        self.say("4/4 보구 단계")
        out["by_np"], before = self._scan_top("top_np", "title_card", BY_NP, SPIRIT_LIST, SPIRIT_SWITCHES)
        self._set_sorting("title_card", *before, switches=SPIRIT_SWITCHES)
        return out

    def servants(self) -> dict[str, Cards]:
        """The arguments of `merge_into_roster`. Start in the Formation or Enhance menu or a list that they open."""
        out: dict[str, Cards] = {}
        self._to_spirit_origins()
        self._open_tab(SERVANT_TAB)
        self._sort("sort_level")
        self.say("1/4 레벨과 강화 재료")
        out["by_level"] = self._scan("by_level")
        self._check_account(out["by_level"])
        self._sort("sort_np")
        self.say("2/4 보구 단계")
        out["by_np"] = self._scan("by_np", servants_only=True)
        self._sort("sort_level")
        for n, (key, entry, title, layout) in enumerate((
                ("by_skill", "entry_skill", "title_skill", SKILL_LIST),
                ("by_append", "entry_append", "title_append", APPEND_LIST)), start=3):
            self._to_menu("title_enhance", ENHANCE)
            self._enter(entry, title)
            self._open_servants(title, layout)
            self.say(f"{n}/4 {'스킬' if n == 3 else '어펜드 스킬'}")
            if n == 3:
                out["newest"], before = self._scan_newest([], NEWEST)
                self._set_sorting(title, *before)
            out[key] = self._scan(key, layout)
        self._to_menu("title_enhance", ENHANCE)
        return out

    def embers(self) -> Cards:
        """Only the list by level, for `count_materials`. The quests for embers and most summons change nothing else."""
        self._to_spirit_origins()
        self._open_tab(SERVANT_TAB)
        self._sort("sort_level")
        self.say("강화 재료")
        cards = self._scan("by_level")
        self._check_account(cards)
        return cards

    def ces(self) -> Cards:
        """All craft essences, for `merge_ces`. In whatever order the list is."""
        matcher = ce_matcher()
        self._to_spirit_origins()
        self._open_tab(CE_TAB)
        self.say("개념예장")
        return self._scan("ces", matcher=matcher)

    def resources(self) -> dict[str, Any]:
        """QP and the items of My Room, for `merge_resources`."""
        self._to_menu("title_enhance", ENHANCE)
        self._enter("entry_skill", "title_skill")
        self.say("QP")
        qp = self._read_qp()
        self._to_menu("title_my_room", MY_ROOM)
        self._enter("entry_items", "title_items", "title_my_room")
        self.say("소지 아이템")
        numbers = itertools.count()
        items = scan_items(self.device, self._sleep, lambda image: self._save("items", Page(next(numbers), image, [])),
                           uncover=self._uncover)
        self._to_menu("title_my_room", MY_ROOM)
        return {"qp": qp, "items": items}

    def _read_qp(self) -> int:
        if (qp := self._read_number(QP_AT)) is None:
            raise ScanError("QP cannot be read")
        return qp

    def _read_number(self, at: tuple[int, int], expected: int | None = None) -> int | None:
        """One of the enhancement screens. Two equal looks, because the screen may still be fading in. With `expected`, it
        waits for that one, and says at the end what is there instead."""
        before = None
        for _ in range(LOOKS):
            gray = cv2.cvtColor(self._shot(), cv2.COLOR_BGR2GRAY)
            look = cv2.getRectSubPix(gray, (560, 60), at)
            look = cv2.resize(look, None, fx=QP_SCALE, fy=QP_SCALE, interpolation=cv2.INTER_CUBIC)
            qp = read_count(look, look.shape[1] / 2, look.shape[0] / 2)
            if qp is not None and qp == before and expected in (None, qp):
                return qp
            before = qp
            self._sleep(LOOK_S)
        return before if expected is not None else None


def scan_into_roster(path: Path, device: Device, parts: Sequence[str] = PARTS, **options: Any
                     ) -> Iterator[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Read these parts of the account, and save each one as soon as it is complete: (part, roster before, and after).

    Raises ScanError or ScreenLost. The part that was being read is then not saved. `options` are those of AccountWalk.
    """
    if unknown := set(parts) - {*PARTS, UPDATE, EMBERS}:
        raise ValueError(f"Unknown part of the account: {', '.join(sorted(unknown))}")
    saved = load_roster(path)  # a damaged file should not be noticed after ten minutes
    if UPDATE in parts and not is_scanned(saved):
        raise ScanError("Read all servants once before reading only what changed")
    walk = AccountWalk(device, **options)
    for part in parts:
        walk.saved = load_roster(path)
        read = getattr(walk, part)()
        old, roster = load_roster(path), load_roster(path)
        roster = (merge_into_roster(roster, **read) if part == "servants" else
                  merge_changes(roster, **read) if part == UPDATE else
                  roster | {"_materials": count_materials(read)} if part == EMBERS else
                  merge_ces(roster, read) if part == "ces" else merge_resources(roster, **read))
        save_roster(path, roster)
        yield part, old, roster


def _is_open(image: np.ndarray, tab: tuple[int, int]) -> bool:
    """The open tab is red and yellow, the others are blue."""
    x, y = tab
    blue, _, red = image[y - 35 : y + 35, x - 115 : x - 85].reshape(-1, 3).mean(axis=0)
    return red > blue


def _only_materials(tiles: list[Tile]) -> bool:
    return all(t.material or t.face is None for t in tiles)
