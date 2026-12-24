"""Goes through the menus that show what the account has, and reads them.

Every tap is checked: the screen before it must be the expected one, told by its title, and the one after it too.
Otherwise ScreenLost is raised and nothing more is tapped. The way never comes near the buttons that enhance, sell or
burn something: it only opens lists, sorts them, scrolls and closes them.
"""
from __future__ import annotations

import itertools
import logging
import time
from collections.abc import Callable, Iterator, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .account_scan import Cards, ScanError, collect, merge_ces, merge_into_roster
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
WIDTH = 1920
MIN_LOOK = 0.85  # what is there scores 0.95 or more, other titles up to 0.42
LOOKS, LOOK_S = 16, 0.5
AFTER_TAP_S = 0.6

# Sample -> where its upper left corner is. None: anywhere in the list of the menu
PLACES: dict[str, tuple[int, int] | None] = {
    "title_card": (1500, 5), "title_formation": (1300, 5), "title_enhance": (1300, 5), "title_skill": (1300, 5),
    "title_append": (1300, 5), "sort_level": (1590, 168), "sort_np": (1590, 168), "sort_dialog": (700, 65),
    "title_my_room": (1610, 8), "title_terminal": (1650, 8), "title_items": (1270, 5),
    "title_party": (1490, 12),
    "notice_close": (860, 805), "menu_close": (1690, 680), "entry_skill": None, "entry_append": None, "entry_items": None,
    "title_gate": (1405, 5), "title_daily": (1490, 5), "entry_gate": None, "entry_daily": None}
MENUS = ("title_formation", "title_enhance", "title_my_room", "title_terminal")  # screens with the MENU button
MENU_ENTRIES = slice(150, 890), slice(1060, 1720)  # not under the MENU button

CLOSE, MENU, NOTICE_CLOSE = (137, 63), (1845, 975), (960, 843)
MAX_NOTICES = 15  # a day can start with several login bonuses
TERMINAL, FORMATION, ENHANCE, MY_ROOM = (204, 890), (454, 890), (708, 890), (1713, 895)
SPIRIT_ORIGINS = (1430, 705)
SERVANT_TAB, CE_TAB, CHOOSE_SERVANT = (148, 193), (430, 193), (295, 600)
GRID, GRID_SIZES = (48, 1008), 4  # the button at the bottom left, and how many sizes it goes through
QP_AT, QP_SCALE = (1296, 1038), 1.23  # last digit of "보유QP" before a servant is chosen, and how much smaller it is
SORT, SORT_OK = (1687, 194), (1280, 952)
SORT_BY = {"sort_level": (480, 286), "sort_np": (1116, 286)}


@lru_cache(maxsize=None)
def _sample(name: str) -> np.ndarray:
    return cv2.imdecode(np.frombuffer((ASSETS / "account" / f"{name}.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


def find(image: np.ndarray, name: str) -> tuple[int, int] | None:
    """The middle of a title, button or menu entry on a screen of 1920x1080, or None if it is not there."""
    gray, sample = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), _sample(name)
    h, w = sample.shape
    if (place := PLACES[name]) is not None:
        x0, y0 = place[0] - 3, place[1] - 3
        area = gray[y0 : y0 + h + 6, x0 : x0 + w + 6]
    else:
        x0, y0 = MENU_ENTRIES[1].start, MENU_ENTRIES[0].start
        area = gray[MENU_ENTRIES]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))
    return (x0 + x + w // 2, y0 + y + h // 2) if score >= MIN_LOOK else None


class MenuWalk:
    """Steps between the screens in PLACES."""

    def __init__(self, device: Device, *, say: Callable[[str], None] = log.info,
                 sleep: Callable[[float], None] = time.sleep, save_frames: str | Path | None = None) -> None:
        self.device, self.say, self._sleep = device, say, sleep
        self._save_to = Path(save_frames) if save_frames else None  # keeps every page that was read
        self._scale = 1.0  # size of the device's screen compared to 1920x1080

    # -- steps ----------------------------------------------------------------------------------
    def _shot(self) -> np.ndarray:
        shot = self.device.screenshot()
        self._scale, image = shot.shape[0] / HEIGHT, normalized(shot)
        if abs(image.shape[1] - WIDTH) > 2:
            raise ScreenLost("The account can only be read on a 16:9 screen, e.g. 1920x1080")
        return image

    def _where(self) -> str | None:
        image = self._shot()
        return next((n for n in PLACES if n.startswith("title_") and find(image, n)), None)

    def _wait_for(self, *names: str) -> str:
        for _ in range(LOOKS):
            image = self._shot()
            if name := next((n for n in names if find(image, n)), None):
                return name
            self._sleep(LOOK_S)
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
        for _ in range(4):
            here = self._wait_for(*(n for n in PLACES if n.startswith("title_")))
            if here == title:
                return
            if here in MENUS:
                self._tap(MENU)
                self._wait_for("menu_close")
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


class AccountWalk(MenuWalk):
    # -- the lists ------------------------------------------------------------------------------
    def _sort(self, order: str) -> None:
        self._wait_for("title_card")
        if find(self._shot(), order):
            return
        self._tap(SORT)
        self._wait_for("sort_dialog")
        self._tap(SORT_BY[order])
        self._tap(SORT_OK)
        self._wait_for(order)

    def _open_tab(self, tab: tuple[int, int]) -> None:
        """A tab of the Spirit Origin List, with eight icons in a row. Each tab remembers its own size."""
        self._wait_for("title_card")
        self._tap(tab)
        for tries in range(GRID_SIZES):
            for _ in range(LOOKS):
                image = self._shot()
                if find(image, "title_card") and _is_open(image, tab):
                    break
                self._sleep(LOOK_S)
            else:
                raise ScreenLost("The tab did not open. Nothing more is tapped.")
            if find_tiles(tile_view(image, SPIRIT_LIST), SPIRIT_LIST):
                return
            if tries < GRID_SIZES - 1:
                self._tap(GRID)
        raise ScreenLost("The list does not show eight icons in a row")

    def _to_spirit_origins(self) -> None:
        if self._where() != "title_card":
            self._to_menu("title_formation", FORMATION)
            self._tap(SPIRIT_ORIGINS)
        self._wait_for("title_card")

    def _save(self, name: str, page: Page) -> None:
        if self._save_to:
            path = self._save_to / f"{name}_{page.first_row:03}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".png", page.image)[1].tobytes())

    def _scan(self, name: str, layout: Layout = SPIRIT_LIST, servants_only: bool = False,
              matcher: FaceMatcher | None = None) -> Cards:
        pages: list[tuple[int, list[Tile]]] = []
        # Read while the list stands still. In parallel, reading slows the emulator down so much that swipes go wrong.
        for page in ListScroller(self.device, layout, sleep=self._sleep).pages():
            self._save(name, page)
            pages.append((page.first_row, read_page(page.image, matcher, layout=layout)))
            if servants_only and _only_materials(pages[-1][1]):
                break
        return collect(pages, servants_only=servants_only, layout=layout)

    # -- all of it ------------------------------------------------------------------------------
    def servants(self) -> dict[str, Cards]:
        """The arguments of `merge_into_roster`. Start in the Formation or Enhance menu or a list that they open."""
        out: dict[str, Cards] = {}
        self._to_spirit_origins()
        self._open_tab(SERVANT_TAB)
        self._sort("sort_level")
        self.say("1/4 levels and materials")
        out["by_level"] = self._scan("by_level")
        self._sort("sort_np")
        self.say("2/4 NP levels")
        out["by_np"] = self._scan("by_np", servants_only=True)
        self._sort("sort_level")
        for n, (key, entry, title, layout) in enumerate((
                ("by_skill", "entry_skill", "title_skill", SKILL_LIST),
                ("by_append", "entry_append", "title_append", APPEND_LIST)), start=3):
            self._to_menu("title_enhance", ENHANCE)
            self._open_entry(entry)
            self._wait_for(title)
            self._tap(CHOOSE_SERVANT)
            self.say(f"{n}/4 {'skill' if n == 3 else 'append skill'} levels")
            out[key] = self._scan(key, layout)
        self._to_menu("title_enhance", ENHANCE)
        return out

    def ces(self) -> Cards:
        """All craft essences, for `merge_ces`. In whatever order the list is."""
        matcher = ce_matcher()
        self._to_spirit_origins()
        self._open_tab(CE_TAB)
        self.say("craft essences")
        return self._scan("ces", matcher=matcher)

    def resources(self) -> dict[str, Any]:
        """QP and the items of My Room, for `merge_resources`."""
        self._to_menu("title_enhance", ENHANCE)
        self._open_entry("entry_skill")
        self._wait_for("title_skill")
        self.say("QP")
        qp = self._read_qp()
        self._to_menu("title_my_room", MY_ROOM)
        self._open_entry("entry_items", "title_my_room")
        self._wait_for("title_items")
        self.say("items")
        numbers = itertools.count()
        items = scan_items(self.device, self._sleep, lambda image: self._save("items", Page(next(numbers), image, [])))
        self._to_menu("title_my_room", MY_ROOM)
        return {"qp": qp, "items": items}

    def _read_qp(self) -> int:
        """Two equal looks, because the screen may still be fading in."""
        before = None
        for _ in range(LOOKS):
            gray = cv2.cvtColor(self._shot(), cv2.COLOR_BGR2GRAY)
            look = cv2.getRectSubPix(gray, (560, 60), QP_AT)
            look = cv2.resize(look, None, fx=QP_SCALE, fy=QP_SCALE, interpolation=cv2.INTER_CUBIC)
            qp = read_count(look, look.shape[1] / 2, look.shape[0] / 2)
            if qp is not None and qp == before:
                return qp
            before = qp
            self._sleep(LOOK_S)
        raise ScanError("QP cannot be read")


def scan_into_roster(path: Path, device: Device, parts: Sequence[str] = PARTS, **options: Any
                     ) -> Iterator[tuple[str, dict[str, Any], dict[str, Any]]]:
    """Read these parts of the account, and save each one as soon as it is complete: (part, roster before, and after).

    Raises ScanError or ScreenLost. The part that was being read is then not saved. `options` are those of AccountWalk.
    """
    if unknown := set(parts) - set(PARTS):
        raise ValueError(f"Unknown part of the account: {', '.join(sorted(unknown))}")
    load_roster(path)  # a damaged file should not be noticed after ten minutes
    walk = AccountWalk(device, **options)
    for part in parts:
        read = getattr(walk, part)()
        old, roster = load_roster(path), load_roster(path)
        roster = (merge_into_roster(roster, **read) if part == "servants" else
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
