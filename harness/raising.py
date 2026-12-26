"""Adds a level to a skill, or ascends a servant, with the materials of the account.

The game says how much QP it wants before it takes anything. Only if that is what the cost table says for this servant and this
level, and if it is this skill that shines, the right thing is on the screen, and Enhance is tapped. Afterwards QP has to have gone down by
exactly that much. Then the roster file is brought up to date without another scan.

It never takes Crystallized Lore, and it cannot: nothing asks for a skill of level 9, and `raise_skill` refuses one.
Embers are for levels, which is in `menus.py`. All positions are pixels of a 1920x1080 screen; those of the buttons are from FGA.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .account_scan import ScanError
from .account_walk import LOOK_S, LOOKS, QP_AT, find
from .device import Device
from .executor import ScreenLost
from .geometry import Region
from .materials import LORE, STEP, Cost, Stock, ascension_cost, ascensions_done, locked_after, skill_cost
from .policy import NEVER, Forbidden
from .roster_scanner import _collection_no, canonical_name, load_roster, save_roster
from .screens import SCREENS, ScreenWalk
from .vision import Frame

log = logging.getLogger("harness")

SKILLS = (706, 389), (1138, 389), (1570, 389)
GLOW, MIN_GLOW = 92, 80  # from the middle of an icon to its edge, and the saturation there: 130 if it is chosen, others up to 22
NEEDED_QP_AT = QP_AT[0], 972  # above "보유QP"
ENHANCE_BUTTON, OK, CANCEL, CLOSE_NEWS, NEXT = (1709, 1007), (1264, 881), (665, 881), (959, 843), (960, 1050)
OK_AREA, CLOSE_AREA = Region(1601, 1125, 170, 100), Region(1167, 1086, 224, 76)  # of these buttons, in script coordinates
OK_BUTTONS = "ok", "ok-kr"
MAX_CHOICES = 3
RESULT_LOOKS = 80  # at the animation and what follows it, which waits for taps
START_LOOKS, STEADY_LOOKS = 14, 3  # as in `menus.leave_enhancement`


class RaiseWalk(ScreenWalk):
    def raise_skill(self, servant: str | int, level: int | None, skill: int, cost: Cost) -> bool:
        """Whether it was done. False: the game did not offer it at this price, and nothing was taken."""
        if LORE in dict(cost.items):
            raise Forbidden(NEVER["crystallized_lore"])
        self.open("servant_skill", servant, level)
        for _ in range(MAX_CHOICES):
            if self._chosen_skill() == skill:
                return self._pay("servant_skill", cost)
            self._tap(SKILLS[skill - 1])
        raise ScreenLost(f"Skill {skill} was not chosen. Nothing more is tapped.")

    def _chosen_skill(self) -> int | None:
        """Its icon has a blue edge. The game chooses the first one by itself."""
        saturation = cv2.cvtColor(self._shot(), cv2.COLOR_BGR2HSV)[:, :, 1]
        edges = [np.concatenate([saturation[y - 60 : y + 60, x + side] for side in (-GLOW, GLOW)]).mean() for x, y in SKILLS]
        lit = [n for n, edge in enumerate(edges, start=1) if edge >= MIN_GLOW]
        return lit[0] if len(lit) == 1 else None

    def ascend(self, servant: str | int, level: int | None, cost: Cost) -> bool:
        self.open("servant_ascension", servant, level)
        return self._pay("servant_ascension", cost)

    def _pay(self, screen: str, cost: Cost) -> bool:
        if (wanted := self._read_number(NEEDED_QP_AT, cost.qp)) != cost.qp:
            log.warning("The game asks for %s QP and not for %d, so nothing is raised", wanted, cost.qp)
            return False
        before = self._read_qp()
        self._tap(ENHANCE_BUTTON)
        if not self._asks():
            log.warning("The game does not offer it: something is missing")
            return False
        self._tap(OK)
        self._leave(SCREENS[screen].title)
        if self._dialog(OK_BUTTONS, OK_AREA):  # the title stays in view above it
            self._tap(CANCEL)
            return False
        taken = before - self._read_qp()
        if taken != cost.qp:
            log.warning("QP went down by %d instead of %d", taken, cost.qp)
        return taken == cost.qp

    def _asks(self) -> bool:
        """Whether the dialog with the OK button came up."""
        for _ in range(LOOKS):
            if self._dialog(OK_BUTTONS, OK_AREA):
                return True
            self._sleep(LOOK_S)
        return False

    def _dialog(self, buttons: tuple[str, ...], area: Region) -> bool:
        return Frame(self._shot(), "Kr").has(buttons, area)

    def _leave(self, title: str) -> None:
        """Through the animation, the result and news such as a new story, back to the servant."""
        gone = back = 0
        for _ in range(RESULT_LOOKS):
            if find(self._shot(), title):
                back += 1
                if back >= (STEADY_LOOKS if gone >= STEADY_LOOKS else START_LOOKS):
                    return
                self._sleep(LOOK_S)
            else:
                gone, back = gone + 1, 0
                self._tap(CLOSE_NEWS if self._dialog(("close",), CLOSE_AREA) else NEXT)
        raise ScreenLost("The result of the enhancement did not end.")


def _entry(roster: dict[str, Any], servant: str | int, level: int | None) -> dict[str, Any]:
    """The card that the list shows for this. The best one if there are several."""
    cards = [e for e in roster["servants"] if canonical_name(e["name"]) == canonical_name(servant)]
    cards = [e for e in cards if level in (None, e.get("level", 1))]
    if not cards:
        raise ValueError(f"The roster has no {servant}{f' with level {level}' if level else ''}")
    return max(cards, key=lambda e: (e.get("level", 1), sum(e.get("skill_levels") or ())))


def _affordable(roster: dict[str, Any], cost: Cost | None, what: str) -> Cost:
    if cost is None:
        raise ValueError(f"{what}: that is not possible, or nobody knows what it takes")
    if LORE in dict(cost.items):
        raise ValueError(NEVER["crystallized_lore"])
    if not (stock := Stock(roster)).has(cost):
        missing = ", ".join(f"{n} {key or 'of something without a picture'}" for key, n in stock.lacks(cost).items())
        raise ValueError(f"{what} takes more than the account has: {missing or f'{cost.qp} QP'}")
    return cost


def skill_price(roster: dict[str, Any], servant: str | int, level: int | None, skill: int) -> Cost:
    """What the next level takes. Raises ValueError if it cannot be raised with what the account has."""
    card = _entry(roster, servant, level)
    if skill in (card.get("_locked_skills") or ()):
        raise ValueError(f"Skill {skill} of {servant} is not unlocked yet")
    now = (card.get("skill_levels") or [1] * 3)[skill - 1]
    return _affordable(roster, skill_cost(_collection_no(card["name"]), now), f"Skill {skill} of {servant}")


def ascension_price(roster: dict[str, Any], servant: str | int, level: int | None) -> Cost:
    natural, card = _natural(servant), _entry(roster, servant, level)
    cap = card.get("_max_level", natural)
    if card.get("level", 1) < cap:
        raise ValueError(f"{servant} has to be at level {cap} first")
    return _affordable(roster, ascension_cost(_collection_no(card["name"]), ascensions_done(natural, cap)), f"The ascension of {servant}")


def _natural(servant: str | int) -> int:
    """The highest level without Holy Grails."""
    from trismegistus import orchestrator as orc

    return orc.NATURAL_LEVEL[orc._rarities()[_collection_no(servant)]]


def raise_skill(path: str | Path, device: Device, servant: str | int, level: int | None, skill: int, **options: Any) -> bool:
    """One level, on the screen and in the roster file. `options` are those of the walk."""
    roster = load_roster(path)
    cost, card = skill_price(roster, servant, level, skill), _entry(roster, servant, level)
    if not _done(lambda: RaiseWalk(device, **options).raise_skill(servant, level, skill, cost)):
        return False
    skills = list(card.get("skill_levels") or [1] * 3)
    skills[skill - 1] += 1
    card["skill_levels"] = skills
    _pay_for(path, roster, cost)
    log.info("Raised skill %d of %s to %d", skill, servant, skills[skill - 1])
    return True


def ascend(path: str | Path, device: Device, servant: str | int, level: int | None, **options: Any) -> bool:
    """One ascension, on the screen and in the roster file."""
    roster = load_roster(path)
    cost, card = ascension_price(roster, servant, level), _entry(roster, servant, level)
    if not _done(lambda: RaiseWalk(device, **options).ascend(servant, level, cost)):
        return False
    cap = card["_max_level"] = card.get("_max_level", _natural(servant)) + STEP
    if locked := card.get("_locked_skills"):
        card["_locked_skills"] = locked_after(ascensions_done(_natural(servant), cap), locked)
    _pay_for(path, roster, cost)
    log.info("Ascended %s: up to level %d now", servant, cap)
    return True


def _done(walk: Any) -> bool:
    try:
        return walk()
    except ScanError as exc:
        raise ScreenLost(f"QP could not be read: {exc}") from exc


def _pay_for(path: str | Path, roster: dict[str, Any], cost: Cost) -> None:
    left = Stock(roster).without(cost)
    roster["_items"] = [item | {"count": left.items[item["key"]]} for item in roster["_items"] if left.items[item["key"]] > 0]
    roster["_resources"] = roster["_resources"] | {"qp": left.qp}
    save_roster(path, roster)
