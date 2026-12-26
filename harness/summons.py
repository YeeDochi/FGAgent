"""Summons: with Friend Points, and with Saint Quartz only for a caller that the player's settings allow it.

What a summon costs is looked at three times: on the banner before the first tap, in the dialog before OK (it says how much there
is and how much will be left), and on the counter afterwards. If one of them is not as expected, nothing more is tapped.

"Summon again" on the result is never used, because it does not repeat what was done: after the ten free ones of the day it
means a hundred, for 20,000 points.

With `dry_run=True` a function returns the steps it would take and never touches the device, which may then be None.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import NamedTuple, TypeVar

import cv2
import numpy as np

from .battle_ocr import char_scores, read_count
from .device import Device
from .executor import ScreenLost
from .geometry import Geometry, Region
from .locations import Locations
from .menus import MenuStep, check_count, go_to_menu, run_steps, tap
from .spirit_list import normalized
from .vision import Frame, fp_summon_screen, screen_name

log = logging.getLogger("harness")

T = TypeVar("T")

LOOKS = 4  # screenshots before giving up on a screen that does not appear
MENU_TAPS = 3  # a screen that is still coming in shows the button, but takes no taps
SKIP_DELAY_S = 0.3
MAX_BANNERS = 40
MIN_SKIPS, MAX_SKIPS = 10, 120  # the old screen stays visible for a moment after OK


class Currency(NamedTuple):
    """Places are from the middle of a screen 1080 high, of the last digit."""
    name: str
    counter: tuple[float, float]  # at the top of every summon screen
    price: tuple[float, float]  # under the button. Of Friend Points only the 0 of the free summon is found here
    cost: int


FRIEND_POINTS = Currency("Friend Points", (457, 67), (130, 868), 2000)  # for ten
QUARTZ = Currency("Saint Quartz", (-214, 67), (457, 914), 30)  # for eleven
QUARTZ_CARDS = 11
COUNTER_SCALE, PRICE_SCALE, DIALOG_SCALE = 1.33, 0.98, 0.78  # to the size of the digits in the list of items
QUARTZ_ICON = Region(-480, 40, 50, 55)  # bright only on banners that take quartz: 0.65 of it, otherwise 0.02
MIN_LIT = 0.4

# The dialog: its text is in the middle, so where a number ends depends on how long it is
DIALOG_TEXT = Region(-660, 200, 1320, 440)
MIN_INK, MIN_LINE = 150, 15
MAX_UNIT = 90  # what stands behind a number, like "pt"

# The page "Do I have the servants that are picked up?" writes their collection numbers on their cards
CARD_PITCH, MAX_CARDS = 256, 5
CARD_DIGIT, CARD_DIGIT_PITCH = (82.5, 358.5), 16.5  # the last digit, from the middle of the card
CARD_MARGIN = 6  # around the picture of a digit, for one that is a little off
CARD_PRESENT, CARD_LEAD, CARD_ABSENT = 0.60, 0.05, 0.50  # right ones reached 0.70 and led by 0.13; without a digit 0.42 at most
PAGE_CLOSE = (-150, 845, 60, 27), (90, 845, 60, 27)  # white parts of its button


# -- reading -----------------------------------------------------------------------------------------
def _area(image: np.ndarray) -> np.ndarray:
    """The game without the borders of the screen, 1080 high."""
    geo = Geometry(image.shape[1], image.shape[0])
    return normalized(image[geo.offset_y : geo.offset_y + geo.area_h, geo.offset_x : geo.offset_x + geo.area_w])


def _gray(image: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(_area(image), cv2.COLOR_BGR2GRAY)


def _number(gray: np.ndarray, at: tuple[float, float], scale: float) -> int | None:
    look = cv2.getRectSubPix(gray, (300, 60), (gray.shape[1] / 2 + at[0] - 100, at[1]))
    look = cv2.resize(look, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 0.9 else cv2.INTER_CUBIC)
    # Whole pixels: anything between them blurs the digits
    found = (read_count(look, round(249.5 * scale) + off, (look.shape[0] - 1) // 2) for off in (0, -1, 1))
    return next((n for n in found if n is not None), None)


def read_counter(image: np.ndarray, currency: Currency) -> int | None:
    """What the top of every summon screen says that the account has. None if it is not certain."""
    return _number(_gray(image), currency.counter, COUNTER_SCALE)


def read_price(image: np.ndarray, currency: Currency) -> int | None:
    return _number(_gray(image), currency.price, PRICE_SCALE)


def _part(image: np.ndarray, r: Region) -> np.ndarray:
    left = round(image.shape[1] / 2 + r.x)
    return image[r.y : r.y + r.h, max(left, 0) : left + r.w]


def quartz_screen(image: np.ndarray) -> str | None:
    """'banner' of eleven summons for 30 Saint Quartz with somebody picked up, 'result' for any other screen that shows
    that quartz is used, or None."""
    _, s, v = cv2.split(cv2.cvtColor(_part(_area(image), QUARTZ_ICON), cv2.COLOR_BGR2HSV))
    if ((v > 150) & (s > 60)).mean() < MIN_LIT:
        return None
    return "banner" if read_price(image, QUARTZ) == QUARTZ.cost else "result"


def says(image: np.ndarray, *numbers: int) -> bool:
    """Whether lines of the dialog end with these numbers, one after the other from the top."""
    text = _part(_gray(image), DIALOG_TEXT)
    ink = text > MIN_INK
    edges = np.flatnonzero(np.diff(np.concatenate(([0], ink.any(axis=1).astype(np.int8), [0]))))
    wanted = list(numbers)
    for top, bottom in zip(edges[::2], edges[1::2]):
        if not wanted or bottom - top < MIN_LINE:
            continue
        end = int(np.flatnonzero(ink[top:bottom].any(axis=0))[-1])
        line = cv2.copyMakeBorder(text, 40, 40, 0, 40, cv2.BORDER_REPLICATE)[top : bottom + 80]
        line = cv2.resize(line, None, fx=DIALOG_SCALE, fy=DIALOG_SCALE, interpolation=cv2.INTER_AREA)
        if any(read_count(line, round((end - back) * DIALOG_SCALE), line.shape[0] // 2 + up) == wanted[0]
               for back in range(0, MAX_UNIT, 3) for up in (-2, 0, 2)):
            wanted.pop(0)
    return not wanted


def _card_number(gray: np.ndarray, middle: float) -> int | None:
    """Of the card in this place. 0 if there is none, None if it is not certain."""
    text = ""
    for place in range(4):
        at = middle + CARD_DIGIT[0] - place * CARD_DIGIT_PITCH, CARD_DIGIT[1]
        look = cv2.getRectSubPix(gray, (17 + 2 * CARD_MARGIN, 25 + 2 * CARD_MARGIN), at).astype(np.float32)
        x, y = look.shape[1] // 2, look.shape[0] // 2
        scores = np.maximum(*(char_scores("0123456789", look, x + right, y, "card_digits") for right in (-2, 2)))
        second, first = np.argsort(scores)[-2:]
        if scores[first] < CARD_ABSENT:
            break
        if scores[first] < CARD_PRESENT or scores[first] - scores[second] < CARD_LEAD:
            return None
        text = str(first) + text
    return int(text or 0)


def read_pickup(image: np.ndarray) -> tuple[int, ...] | None:
    """Collection numbers on the page about the servants who are picked up. None if they are not certain."""
    gray = _gray(image)
    middle = gray.shape[1] / 2
    for count in range(MAX_CARDS, 0, -1):  # the row is in the middle
        found = [_card_number(gray, middle + (i - (count - 1) / 2) * CARD_PITCH) for i in range(count)]
        if found[0] != 0 and found[-1] != 0:
            return tuple(found) if all(found) else None
    return None


def _page_is_open(image: np.ndarray) -> bool:
    hsv = cv2.cvtColor(_area(image), cv2.COLOR_BGR2HSV)
    faces = [np.median(_part(hsv, Region(*r)).reshape(-1, 3), axis=0) for r in PAGE_CLOSE]
    return all(s < 20 and v > 190 for _, s, v in faces)


# -- moving and summoning ------------------------------------------------------------------------------
class _Summoner:
    def __init__(self, device: Device | None, loc: Locations, delay_s: float, sleep: Callable[[float], None] | None,
                 dry_run: bool = False) -> None:
        self.device, self.loc, self.delay_s, self.sleep, self.dry_run = device, loc, delay_s, sleep or time.sleep, dry_run
        self.done: list[MenuStep] = []

    def act(self, label: str, wait: float | None = None) -> None:
        self.done += run_steps(self.device, self.loc, [tap(self.loc, label)], dry_run=self.dry_run,
                               delay_s=self.delay_s if wait is None else wait, sleep=self.sleep)

    def look(self) -> np.ndarray:
        return self.device.screenshot()

    def expect(self, seen: Callable[[np.ndarray], T | None], problem: str) -> T:
        """What `seen` finds, or ScreenLost."""
        for look in range(LOOKS):
            if look:
                self.sleep(self.delay_s)
            if found := seen(self.look()):
                return found
        raise ScreenLost(f"{problem} Stopped after {len(self.done)} taps.")

    def fp(self, image: np.ndarray) -> str | None:
        return fp_summon_screen(Frame(image, self.loc.server), self.loc)

    def screen(self, currency: Currency) -> Callable[[np.ndarray], str | None]:
        return self.fp if currency is FRIEND_POINTS else quartz_screen

    def steady(self, read: Callable[[np.ndarray], T | None]) -> T | None:
        """What it reads twice in a row; the screen may still be fading in."""
        before = None
        for _ in range(LOOKS * 2):
            now = read(self.look())
            if now is not None and now == before:
                return now
            before = now
            self.sleep(SKIP_DELAY_S)
        return None

    def summon(self, button: str, currency: Currency, cost: int) -> None:
        """From the banner to the result."""
        if self.dry_run:
            for label in (button, "summon_confirm_ok", "summon_skip"):
                self.act(label)
            return
        screen = self.screen(currency)
        had = self.steady(lambda image: read_counter(image, currency))
        if had is None or had < cost:
            raise ScreenLost(f"{cost} {currency.name} are needed, and there are {'?' if had is None else had}.")
        self.act(button)
        self.expect(lambda image: self.fp(image) == "dialog", "The summon was not offered: a full inventory?")  # the same for all
        try:
            self.expect(lambda image: says(image, had, had - cost) if cost else not says(image, had),
                        f"The dialog does not say that this costs {cost} of the {had} {currency.name}. It was closed.")
        except ScreenLost:
            self.act("summon_cancel")
            raise
        self.act("summon_confirm_ok")
        for skips in range(MAX_SKIPS):
            if skips >= MIN_SKIPS and screen(self.look()) == "result":
                break
            self.act("summon_skip", min(self.delay_s, SKIP_DELAY_S))
        else:
            raise ScreenLost("The result of the summon did not appear.")
        left = self.steady(lambda image: read_counter(image, currency))
        if left != had - cost:
            raise ScreenLost(f"There were {had} {currency.name} and now {'?' if left is None else left}, not {had - cost}.")

    def has_menu(self, image: np.ndarray) -> bool:
        return screen_name(Frame(image, self.loc.server), self.loc) == "menu"

    def menu(self, section: str) -> None:
        """Open a section of the menu bar, but only tap where it should be if the bar is there."""
        if self.dry_run:
            self.done += go_to_menu(self.device, self.loc, section, dry_run=True)
            return
        for _ in range(MENU_TAPS):
            self.expect(self.has_menu, "The MENU button is not there.")
            self.act("menu_button")
            for _ in range(LOOKS):
                if not self.has_menu(self.look()):  # it turns into the one that closes the bar
                    self.done += run_steps(self.device, self.loc, [MenuStep("tap", self.loc.menu_icon(section), section)],
                                           dry_run=False, delay_s=self.delay_s, sleep=self.sleep)
                    return
                self.sleep(SKIP_DELAY_S)
        raise ScreenLost("The menu did not open.")

    def find_fp(self) -> None:
        """To the Friend Point banner. It is the last one, so the way there is backwards from the first."""
        banners = looks = 0
        while banners < MAX_BANNERS and looks < LOOKS * 2:
            image = self.look()
            if self.fp(image) == "banner":
                return
            if self.has_menu(image) and (self.fp(image) or quartz_screen(image)):  # the arrows are nowhere else
                self.act("summon_prev_banner")
                banners, looks = banners + 1, 0
            else:
                looks += 1
                self.sleep(self.delay_s)
        raise ScreenLost("The Friend Point banner was not found.")

    def pickup(self) -> tuple[int, ...]:
        """Who is picked up on this banner. Empty if nobody is, or if it cannot be read."""
        if self.steady(quartz_screen) != "banner":
            return ()
        self.act("summon_pickup_page")
        self.expect(_page_is_open, "The page about the servants who are picked up did not open.")
        found = self.steady(read_pickup)
        if found is None:
            log.warning("The numbers of the servants who are picked up cannot be read")
        self.act("summon_pickup_close")
        return found or ()

    def around(self) -> list[tuple[int, ...]]:
        """`pickup` of every banner from the first to the last, and back at that of the Friend Points."""
        self.find_fp()
        found = []
        for _ in range(MAX_BANNERS):
            self.act("summon_next_banner")
            if self.fp(self.look()) == "banner":
                return found
            found.append(self.pickup())
        raise ScreenLost("There is no end to the banners.")


Sleep = Callable[[float], None] | None


def open_fp_summon(device: Device | None, loc: Locations, *, dry_run: bool = False, delay_s: float = 1.5, sleep: Sleep = None) -> list[MenuStep]:
    """Go to the Friend Point banner. Start on a screen with the MENU button, with the bar closed.

    Only arrows are tapped, and ScreenLost is raised if none of the banners is it. A dry run lists one tap on the arrow.
    """
    way = _Summoner(device, loc, delay_s, sleep, dry_run)
    way.menu("summon")
    way.act("summon_prev_banner") if dry_run else way.find_fp()
    return way.done


def fp_tens(device: Device, loc: Locations, *, sleep: Sleep = None) -> int:
    """How many times ten can be summoned, with the free ones of the day. Start on the Friend Point banner. 0 if the points cannot be read."""
    way = _Summoner(device, loc, SKIP_DELAY_S, sleep)
    points = way.steady(lambda image: read_counter(image, FRIEND_POINTS))
    if points is None:
        log.warning("The number of Friend Points cannot be read")
        return 0
    return points // FRIEND_POINTS.cost + (read_price(way.look(), FRIEND_POINTS) == 0)


def leave_summon(device: Device, loc: Locations, *, delay_s: float = 1.5, sleep: Sleep = None) -> list[MenuStep]:
    """From a banner or the result of a summon to the Terminal."""
    way = _Summoner(device, loc, delay_s, sleep)
    for _ in range(LOOKS * 3):
        image = way.look()
        if way.has_menu(image):
            way.menu("terminal")
            return way.done
        if way.fp(image) == "result" or quartz_screen(image) == "result":
            way.act("back_button")
        else:
            way.sleep(delay_s)
    raise ScreenLost("The summon screen was not left.")


def roll_fp_summon(device: Device | None, loc: Locations, *, multis: int = 1, dry_run: bool = False, delay_s: float = 1.5,
                   sleep: Sleep = None) -> list[MenuStep]:
    """Summon `multis` times ten with Friend Points, 2,000 each time and nothing for the free ones of the day. Start on their banner.

    ScreenLost is raised instead of tapping OK if it costs anything else, or if the inventory is full. How often the animation
    has to be skipped depends on the game, so a dry run lists one tap for each summon.
    """
    check_count("multis", multis)
    way = _Summoner(device, loc, delay_s, sleep, dry_run)
    for n in range(multis):
        if n:
            way.act("back_button")
        cost = FRIEND_POINTS.cost
        if not dry_run:
            way.expect(lambda image: way.fp(image) == "banner", "This is not the Friend Point banner.")
            if read_price(way.look(), FRIEND_POINTS) == 0:
                cost = 0
        way.summon("summon_fp_10_roll", FRIEND_POINTS, cost)
    return way.done


def quartz(device: Device, loc: Locations, *, sleep: Sleep = None) -> int | None:
    """How much Saint Quartz there is. Start on any banner. None if it cannot be read."""
    return _Summoner(device, loc, SKIP_DELAY_S, sleep).steady(lambda image: read_counter(image, QUARTZ))


def read_pickups(device: Device, loc: Locations, *, delay_s: float = 1.5, sleep: Sleep = None) -> list[tuple[int, ...]]:
    """Who is picked up on each quartz banner, as collection numbers: () for a banner without. Start on the Friend Point
    banner. It ends there again, after five seconds for each banner, and summons nothing."""
    return _Summoner(device, loc, delay_s, sleep).around()


def roll_quartz_summon(device: Device, loc: Locations, pickup: tuple[int, ...], *, delay_s: float = 1.5, sleep: Sleep = None) -> int:
    """Summon eleven with 30 Saint Quartz on the banner that picks up just these servants, and return how much quartz is left.

    Start on the Friend Point banner, where `read_pickups` ends. The caller has to know that the player allows it.
    """
    if not pickup:
        raise ValueError("Which servants the banner picks up has to be said.")
    way = _Summoner(device, loc, delay_s, sleep)
    way.expect(lambda image: way.fp(image) == "banner", "This is not the Friend Point banner.")
    for _ in range(MAX_BANNERS):
        way.act("summon_next_banner")
        if way.fp(way.look()) == "banner":
            raise ScreenLost(f"No banner picks up {', '.join(map(str, pickup))} any more.")
        if way.pickup() == tuple(pickup):
            break
    way.expect(lambda image: quartz_screen(image) == "banner", "The banner did not come back.")
    way.summon("summon_quartz_11_roll", QUARTZ, QUARTZ.cost)
    return way.steady(lambda image: read_counter(image, QUARTZ))
