"""Finds a quest in the daily quests of the Chaldea Gate and opens its support screen. Korean server only.

The banner tells the kind by its colour, the class by its icon and the difficulty by the recommended level, so the titles,
which change with every campaign, do not matter. Opening a quest costs nothing; AP is spent when it starts.
"""
from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import cv2
import numpy as np

from .account_walk import TERMINAL, MenuWalk
from .executor import ScreenLost
from .vision import ASSETS, Frame, locations_for, screen_name

KINDS = {"embers": (0, 6), "training": (33, 45), "qp": (14, 30)}  # hue of the banner; training = gems and pieces
CLASSES = ("saber", "archer", "lancer", "rider", "caster", "assassin", "berserker")
LEVELS = (5, 10, 25, 40, 60, 80)

# On a screen of 1920x1080, from the upper left corner of a banner at x = 937
TITLE = slice(1480, 1680)  # part of the title line, whose background has the plain colour
HEAD = 92, 106  # height of the coloured part above the grey one
VIEW = 140, 850  # where a banner may start: the level must not be under the title bar or the MENU button
LEVEL_AT = slice(26, 74), slice(1714, 1776)  # only the digits
ICON_AT = slice(50, 190), slice(975, 1125)
MIN_LEVEL, MIN_LEVEL_LEAD = 0.88, 0.06  # right ones scored 0.95 or more, and 0.12 more than the next
MIN_ICON, MIN_ICON_LEAD = 0.80, 0.20  # 0.99 and 0.58

LIST_TOP, LIST_END = (1886, 150), (1886, 870)  # both ends of the scroll bar
SWIPE = 1400, 850, 1400, 330, 900  # two banners; more than two and a half are in view
SCROLL_S = 1.1
MAX_PAGES = 60


class Quest(NamedTuple):
    kind: str
    class_name: str | None  # of a training ground
    level: int | None  # recommended level; None if it is not certain
    y: int


@lru_cache(maxsize=None)
def _sample(name: str) -> np.ndarray:
    return cv2.imdecode(np.frombuffer((ASSETS / "daily" / f"{name}.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


def _best(look: np.ndarray, names: list[str], least: float, lead: float) -> str | None:
    """The sample that fits best. The list may stop between two pixels, so half a pixel is tried too."""
    half = cv2.warpAffine(look, np.float32([[1, 0, 0], [0, 1, 0.5]]), look.shape[::-1], borderMode=cv2.BORDER_REPLICATE)
    scores = [max(float(cv2.matchTemplate(i, _sample(n), cv2.TM_CCOEFF_NORMED).max()) for i in (look, half)) for n in names]
    second, first = np.argsort(scores)[-2:]
    return names[first] if scores[first] >= least and scores[first] - scores[second] >= lead else None


def read_quests(image: np.ndarray) -> list[Quest]:
    """The quests whose level is in view, from the top. `image` is 1920x1080."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    h, s, v = cv2.split(cv2.cvtColor(image[:, TITLE], cv2.COLOR_BGR2HSV))
    out = []
    for kind, (low, high) in KINDS.items():
        share = ((h >= low) & (h <= high) & (s > 150) & (v > 80)).mean(axis=1)
        plain = cv2.morphologyEx((share > 0.35).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((25, 1), np.uint8)).ravel()
        edges = np.flatnonzero(np.diff(np.concatenate([[0], plain, [0]])))
        for top, end in zip(edges[::2].tolist(), edges[1::2].tolist()):
            if not (HEAD[0] <= end - top <= HEAD[1] and VIEW[0] <= top <= VIEW[1]):
                continue
            level = _best(gray[top + LEVEL_AT[0].start : top + LEVEL_AT[0].stop, LEVEL_AT[1]],
                          [f"level_{n}" for n in LEVELS], MIN_LEVEL, MIN_LEVEL_LEAD)
            icon = kind == "training" and _best(gray[top + ICON_AT[0].start : top + ICON_AT[0].stop, ICON_AT[1]],
                                                [f"class_{c}" for c in CLASSES], MIN_ICON, MIN_ICON_LEAD)
            out.append(Quest(kind, icon.removeprefix("class_") if icon else None, level and int(level.removeprefix("level_")), top))
    return sorted(out, key=lambda q: q.y)


class DailyWalk(MenuWalk):
    def open(self, kind: str, class_name: str | None = None, level: int | None = None, or_easier: bool = False) -> Quest:
        """Go to this quest and tap it. `class_name`: of a training ground. `level`: left out = the hardest one.
        `or_easier`: if there is none of this level, take the hardest one below it.

        Ends on the support screen, or on the AP list if there is too little AP. Raises ValueError if there is no such
        quest today.
        """
        self._to_daily()
        quest = self._find(kind, class_name, level, or_easier)
        self.say(f"{quest.kind} {quest.class_name or ''} Lv.{quest.level}")
        self._tap((1400, quest.y + 50))
        for _ in range(20):
            frame = Frame(self.device.screenshot(), "Kr")
            if screen_name(frame, locations_for(frame)) in ("support", "stamina"):
                return quest
            self._sleep(0.5)
        raise ScreenLost("The quest was tapped, but the support screen did not open")

    def _to_daily(self) -> None:
        if self._where() == "title_daily":
            return
        self._to_menu("title_terminal", TERMINAL)
        for entry, menu, title in (("entry_gate", "title_terminal", "title_gate"), ("entry_daily", "title_gate", "title_daily")):
            self._tap(LIST_TOP)
            self._sleep(1.0)
            self._open_entry(entry, menu)
            self._wait_for(title)

    def _find(self, kind: str, class_name: str | None, level: int | None, or_easier: bool = False) -> Quest:
        """Scroll until the quest is in view. In each group they are listed from the easiest to the hardest. Those for QP are
        the last group, and on some days there are fifty others before them, so the search for them begins at the end."""
        self._wait_for("title_daily")
        up = kind == "qp"
        self._tap(LIST_END if up else LIST_TOP)
        self._sleep(1.0)
        before: list[Quest] | None = None
        levels: set[int] = set()  # that would do if this level is not there
        seen = False
        for _ in range(MAX_PAGES):
            quests = read_quests(self._shot())
            if quests != read_quests(self._shot()):  # still moving
                self._sleep(0.5)
                continue
            found = [q for q in quests if q.kind == kind and class_name in (None, q.class_name)]
            if any(q.level is None for q in found):
                raise ScreenLost("The level of a quest cannot be read")
            if exact := [q for q in found if q.level == level]:
                return exact[0]
            at_end = quests == before
            if found and level is None and (up or at_end or found[-1] != quests[-1]):  # nothing harder comes after it
                return found[-1]
            levels |= {q.level for q in found if level is None or q.level < level}
            seen = seen or bool(found)
            # A group stands together, so there are no more of it once something else follows
            if at_end or seen and quests and quests[0 if up else -1] not in found:
                break
            before = quests
            x, low, _, high, ms = SWIPE
            y1, y2 = (high, low) if up else (low, high)
            self.device.swipe(*(round(v * self._scale) for v in (x, y1, x, y2)), ms)
            self._sleep(SCROLL_S)
        if levels and (or_easier or level is None):  # it may have been scrolled out of view
            return self._find(kind, class_name, max(levels))
        raise ValueError(f"There is no such daily quest today: {kind} {class_name or ''} {f'Lv.{level}' if level else ''}".strip())
