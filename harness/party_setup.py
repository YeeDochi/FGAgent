"""Puts chosen servants and craft essences into a party of the game, on the screen before a battle.

After the first change that screen shows Cancel and OK, and the party is only saved with OK. Until then everything can be
taken back, and it is if anything looks different from what was expected. Start Quest is at the same place as OK, but not
while Cancel is there, so nothing is ever tapped at that place without seeing Cancel first.

All positions are pixels of a 1920x1080 screen, measured on the Korean server.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from . import battle_ocr
from .account_scan import CE_MAX_LEVELS, SIMULATED_CES
from .account_walk import CLOSE, LOOK_S, LOOKS, MenuWalk, _sample, find
from .executor import ScreenLost
from .geometry import Geometry, Point
from .list_scroll import ListScroller
from .locations import PARTY_COUNT, Locations
from .party_reader import party_support_slot
from .roster_scanner import _collection_no
from .spirit_list import TILE_H, TILE_W, FaceMatcher, Layout, Tile, ce_matcher, default_matcher, read_page
from .vision import Frame, locations_for, party_dot, screen_name

if TYPE_CHECKING:
    from deck_builder import CostLimit

SLOTS, FRONT = 6, 3
# To choose for a slot of the party, with the largest icons
SERVANTS = Layout(6, 1.3418, 141 - 960, (270, 1080), 1520 - 960, slice(1852 - 960, 1872 - 960), (283, 1059),
                  covered=(114, 140), party=True)
CES = Layout(6, 1.3418, 145 - 960, (538, 1080), 1520 - 960, slice(1852 - 960, 1872 - 960), (548, 1057),
             covered=(100, 180), party=True)

CARD_X, SELECT_Y = (200, 500, 800, 1122, 1422, 1722), 457  # middle of the word SELECT in each slot
GEOMETRY = Geometry(1920, 1080)
PLACES = Locations(GEOMETRY, "Kr")
CANCEL, OK, CANCEL_OK = (206, 1048), (1750, 1048), (1256, 950)
CE_OK, GRID, GRID_SIZES = (1700, 454), (46, 1006), 3
TAKE_OUT = 0, 90  # the button on the card that is in the slot now, from the middle of the card
MIN_WORD = 0.8
# The total cost on the lists: rows and columns, size compared to the digits of the item list
COST_AT, COST_SCALE, MIN_DIGIT, MIN_DIGIT_LEAD = (slice(165, 225), slice(360, 640)), 0.65, 0.8, 0.08

SERVANT_COST = {0: 4, 1: 3, 2: 4, 3: 7, 4: 12, 5: 16}  # by rarity
CE_COST = {1: 1, 2: 3, 3: 5, 4: 9, 5: 12}
MASH = 1  # costs nothing


KOREAN_CLASSES = {"세이버": "saber", "아처": "archer", "랜서": "lancer", "라이더": "rider", "캐스터": "caster", "어새신": "assassin",
                  "버서커": "berserker", "실더": "shielder", "룰러": "ruler", "어벤저": "avenger", "얼터에고": "alterEgo",
                  "문캔서": "moonCancer", "포리너": "foreigner", "프리텐더": "pretender"}
NO_BRACKETS = str.maketrans("", "", "() ")


class PartyError(ScreenLost):
    """The party was not changed."""


@dataclass(frozen=True)
class Member:
    """An own servant. `level`: of the card, if there are several of this servant. `ce`: collection number, or None.
    `ce_mlb`: whether it is one with all limit breaks, or None if that makes no difference."""
    servant: int
    level: int | None = None
    ce: int | None = None
    ce_mlb: bool | None = None


def total_cost(members: Sequence[Member]) -> int:
    """Of own servants with their craft essences. A support costs nothing."""
    servants, ces = ({f.collection_no: f.rarity for f in matcher.faces} for matcher in (default_matcher(), ce_matcher()))
    if unknown := [m.servant for m in members if m.servant not in servants] + [m.ce for m in members if m.ce and m.ce not in ces]:
        raise ValueError(f"There are no pictures of {unknown}")
    return sum((0 if m.servant == MASH else SERVANT_COST[servants[m.servant]]) + (CE_COST[ces[m.ce]] if m.ce else 0)
               for m in members)


def cost_limit(limit: int) -> CostLimit:
    """For the search of a party: `limit` is what `PartyWalk.limit` read."""
    from deck_builder import CostLimit

    return CostLimit(limit, lambda key, ce: total_cost([member(key, ce=ce)]))


def member(name: str | int, level: int | None = None, ce: str | int | None = None) -> Member:
    """`name` is anything find_servant takes, and `ce` a key of simulator.CRAFT_ESSENCES or a collection number."""
    number, mlb = _ce(ce) if isinstance(ce, str) else (ce, None)
    return Member(servant_number(name), level, number, mlb)


def servant_number(name: str | int) -> int:
    """`name`: anything find_servant takes, or the name in the Korean game, also with the class: "길가메시 캐스터"."""
    if (number := _collection_no(name)) is not None:
        return number
    words = str(name).replace("(", " ").replace(")", " ").split()
    classes = {c for w in words if (c := KOREAN_CLASSES.get(w, w)) in KOREAN_CLASSES.values()}
    wanted = {"".join(words), "".join(w for w in words if KOREAN_CLASSES.get(w, w) not in classes)}
    found = {f.collection_no: f.class_name for f in default_matcher().faces
             if f.collection_no and f.name.translate(NO_BRACKETS) in wanted}
    if len(found) > 1 and classes:
        found = {n: c for n, c in found.items() if c in classes}
    if len(found) == 1:
        return next(iter(found))
    if found:
        raise ValueError(f"There are several servants called {name}. Add the class, or use the collection number: "
                         + ", ".join(f"{c} = {n}" for n, c in found.items()))
    raise ValueError(f"There is no servant called {name}")


def _ce(key: str) -> tuple[int, bool | None]:
    for number, (other, mlb) in SIMULATED_CES.items():
        if key in (other, mlb):
            return number, None if other == mlb else key == mlb
    raise ValueError(f"There is no craft essence called {key}")


def planned_members(best_party: Sequence[dict[str, Any]]) -> list[Member]:
    """The own servants of a party of `orchestrator.plan_quest_attempt`, in order. One of the front line has to be a friend,
    as in the game."""
    friends = [i for i, m in enumerate(best_party) if m.get("friend")]
    if len(friends) != 1 or friends[0] >= FRONT:
        raise ValueError("The party has no support in the front line. Plan it with the borrowed servant as the friend.")
    return [member(m["key"], m["level"], m["ce"]) for m in best_party if not m.get("friend")]


def empty_slots(image: np.ndarray) -> list[int]:
    """The slots that say SELECT."""
    return [slot for slot, x in enumerate(CARD_X) if _shows(image, "slot_select", (x, SELECT_Y))]


def _shows(image: np.ndarray, name: str, middle: tuple[int, int]) -> bool:
    """Whether a sample is here, up to 12 pixels away."""
    sample = _sample(name)
    h, w = sample.shape
    x, y = middle[0] - w // 2 - 12, middle[1] - h // 2 - 12
    area = cv2.cvtColor(image[max(y, 0) : y + h + 24, max(x, 0) : x + w + 24], cv2.COLOR_BGR2GRAY)
    if area.shape[0] < h or area.shape[1] < w:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))[1] >= MIN_WORD


def read_total_cost(image: np.ndarray) -> tuple[int, int] | None:
    """(used, limit) of "TOTAL COST: 44 / 58" above a list, or None if a digit is not certain."""
    gray = cv2.cvtColor(image[COST_AT], cv2.COLOR_BGR2GRAY)
    ink = (gray > 150).astype(np.uint8)
    count, _, boxes, _ = cv2.connectedComponentsWithStats(ink)
    boxes = sorted((tuple(int(v) for v in b[:4]) for b in boxes[1:count] if b[3] > 25))
    if not 3 <= len(boxes) <= 7:
        return None
    slash = max(range(len(boxes)), key=lambda i: boxes[i][3])  # it is taller than the digits
    small = cv2.resize(gray, None, fx=COST_SCALE, fy=COST_SCALE, interpolation=cv2.INTER_AREA).astype(np.float32)
    small = cv2.copyMakeBorder(small, 12, 12, 12, 12, cv2.BORDER_REPLICATE)
    texts = ["", ""]
    for i, (x, y, w, h) in enumerate(boxes):
        if i == slash:
            continue
        scores = battle_ocr.char_scores("0123456789", small, (x + w / 2) * COST_SCALE + 12, (y + h / 2) * COST_SCALE + 12,
                                        "item_digits")
        second, first = np.argsort(scores)[-2:]
        if scores[first] < MIN_DIGIT or scores[first] - scores[second] < MIN_DIGIT_LEAD:
            return None
        texts[i > slash] += str(first)
    return (int(texts[0]), int(texts[1])) if all(texts) else None


class PartyWalk(MenuWalk):
    """Starts and ends on the party screen before a battle."""

    def _party(self) -> tuple[np.ndarray, Frame, Locations]:
        """The screen with Start Quest, where nothing is changed yet."""
        for _ in range(LOOKS):
            if found := self._at_party():
                return found
            self._sleep(LOOK_S)
        raise ScreenLost("This is not the party screen before a battle. Nothing more is tapped.")

    def _at_party(self) -> tuple[np.ndarray, Frame, Locations] | None:
        image = self._shot()
        frame = Frame(image, "Kr")
        loc = locations_for(frame)
        return (image, frame, loc) if screen_name(frame, loc) == "party" and not find(image, "party_cancel") else None

    def _tap_at(self, point: Point) -> None:
        self._tap(GEOMETRY.to_screen(point))

    def _editing(self) -> np.ndarray:
        """The same screen with Cancel and OK."""
        self._wait_for("party_cancel")
        self._sleep(0.5)
        return self._shot()

    def limit(self) -> int:
        """The highest total cost of a party. Opens the list of an empty slot, or of the first one, and closes it."""
        image, frame, loc = self._party()
        support = party_support_slot(frame, loc)
        self._open(next(iter(empty_slots(image)), next(s for s in range(SLOTS) if s != support)), SERVANTS)
        _, limit = self._cost()
        self._tap(CLOSE)
        self._party()
        return limit

    def _cost(self) -> tuple[int, int]:
        for _ in range(4):
            if cost := read_total_cost(self._shot()):
                return cost
            self._sleep(LOOK_S)
        raise ScreenLost("The total cost of the party cannot be read")

    # -- one slot --------------------------------------------------------------------------------
    def _open(self, slot: int, layout: Layout) -> None:
        """The list for a slot, with six icons in a row."""
        title = "title_choose_servant" if layout is SERVANTS else "title_choose_ce"
        self._tap_at(PLACES.party_slot(slot) if layout is SERVANTS else PLACES.ce_slot(slot))
        self._wait_for(title)
        for _ in range(GRID_SIZES):
            if _shows(self._shot(), "grid_six", GRID):
                return
            self._tap(GRID)
        raise ScreenLost("The list does not show six icons in a row")

    def _check_cost(self, members: Sequence[Member], used: int, limit: int, wanted: int) -> None:
        """`used` is what the game shows, `wanted` what it should show. It also tells whether the craft essences are in."""
        if (cost := total_cost(members)) > limit:
            raise ScreenLost(f"The party costs {cost}, but the limit is {limit}.")
        if used != wanted:
            raise ScreenLost(f"The game shows a cost of {used} instead of {wanted}.")

    def _choose(self, number: int, layout: Layout, matcher: FaceMatcher | None = None, *, level: int | None = None,
                mlb: bool | None = None) -> None:
        """Tap a card of the open list. Cards that are in the party already are not taken again."""
        for page in ListScroller(self.device, layout, sleep=self._sleep).pages():
            for tile in read_page(page.image, matcher, layout=layout):
                if (tile.face and tile.face.collection_no == number and not tile.in_party and not tile.is_material
                        and level in (None, tile.level)
                        and mlb in (None, tile.max_level == CE_MAX_LEVELS[tile.face.rarity][-1])):
                    return self._tap(self._middle(tile, layout))
        what = f"servant No.{number}" if layout is SERVANTS else f"craft essence No.{number}"
        what += f" with level {level}" if level else "" if mlb is None else f" {'with' if mlb else 'without'} all limit breaks"
        raise ScreenLost(f"The {what} is not in the list. A filter may hide it, it may be in the party already, or the account "
                         "has changed since it was read.")

    def _empty(self, slot: int) -> None:
        """Take the servant out of a slot, with the craft essence."""
        self._open(slot, SERVANTS)
        for page in ListScroller(self.device, SERVANTS, sleep=self._sleep).pages():
            for tile in page.tiles:
                x, y = self._middle(tile, SERVANTS)
                if tile.in_party and _shows(page.image, "take_out", (x + TAKE_OUT[0], y + TAKE_OUT[1])):
                    self._tap((x, y))
                    if slot not in empty_slots(self._editing()):
                        raise ScreenLost(f"Slot {slot + 1} does not get empty")
                    return
        raise ScreenLost(f"The servant of slot {slot + 1} is not in the list. A filter may hide it.")

    @staticmethod
    def _middle(tile: Tile, layout: Layout) -> tuple[int, int]:
        return round((tile.x + TILE_W / 2) * layout.zoom), round((tile.y + TILE_H / 2) * layout.zoom)

    def _place(self, slot: int, member: Member) -> None:
        """`slot` is open already."""
        self._choose(member.servant, SERVANTS, level=member.level)
        if slot in empty_slots(self._editing()):
            raise ScreenLost(f"Slot {slot + 1} is still empty")
        if member.ce is not None:
            self._open(slot, CES)
            self._choose(member.ce, CES, ce_matcher(), mlb=member.ce_mlb)
            self._wait_for("title_choose_ce")
            self._tap(CE_OK)
            self._editing()

    def show(self, party: int) -> None:
        """Switch to a saved party."""
        for tries in range(3):
            _, frame, loc = self._party()
            if party_dot(frame, loc) == party:
                return
            if tries < 2:
                self._tap_at(loc.party_dot(party))
                self._sleep(1.5)
        raise PartyError(f"Party {party + 1} does not open. Nothing was changed.")

    # -- the whole party -------------------------------------------------------------------------
    def set_party(self, members: Sequence[Member], party: int, *, overwrite: bool = False) -> dict[str, Any]:
        """Put the members into the slots of a party that the support leaves free, in this order, and save it.

        `party` counts from 0. A party that already has servants is refused, unless `overwrite` is set: then they are taken
        out first.
        """
        if not 0 <= party < PARTY_COUNT:
            raise ValueError(f"There are only {PARTY_COUNT} parties")
        if not 1 <= len(members) <= SLOTS - 1:
            raise ValueError("A party has one to five servants besides the support")
        if len({m.servant for m in members}) < len(members):
            raise ValueError("The game does not allow the same servant twice in a party")
        self.show(party)
        image, frame, loc = self._party()
        if (support := party_support_slot(frame, loc)) is None:
            raise PartyError("The slot of the support is not clear. Nothing was changed.")
        free = [s for s in range(SLOTS) if s != support]
        slots, taken = free[: len(members)], sorted(set(free) - set(empty_slots(image)))
        if taken and not overwrite:
            raise PartyError(f"Party {party + 1} already has servants. Nothing was changed.")
        if len([s for s in slots if s < FRONT]) < FRONT - (support < FRONT):
            raise PartyError("The game needs three servants at the front. Nothing was changed.")
        try:
            for slot in taken:
                self._empty(slot)
            for n, (slot, member) in enumerate(zip(slots, members)):
                self.say(f"편성 {n + 1}/{len(members)}")
                self._open(slot, SERVANTS)
                used, limit = self._cost()
                self._check_cost(members, used, limit, total_cost(members[:n]))
                self._place(slot, member)
            self._open(slots[-1], SERVANTS)  # shows the cost of all of them
            used, limit = self._cost()
            self._check_cost(members, used, limit, total_cost(members))
            self._tap(CLOSE)
            self._editing()
        except (ScreenLost, ValueError) as error:
            self._take_back(party)
            raise PartyError(f"{error} The party was not changed.") from error
        self._save_party(party)
        return {"party": party, "support_slot": support, "cost": used, "limit": limit,
                "slots": {slot: member for slot, member in zip(slots, members)}}

    def _save_party(self, party: int) -> None:
        self._wait_for("party_cancel")  # otherwise this would be Start Quest
        self._tap(OK)
        for _ in range(LOOKS):
            if (at := self._at_party()) and party_dot(*at[1:]) == party:
                return
            self._sleep(LOOK_S)
        raise ScreenLost("The party was not saved: the game shows something else after OK. Nothing more is tapped.")

    def _take_back(self, party: int) -> None:
        """Cancel all changes, from any screen of the way."""
        for _ in range(6):
            image = self._shot()
            if find(image, "cancel_party"):
                self._tap(CANCEL_OK)
            elif find(image, "party_cancel"):
                self._tap(CANCEL)
            elif find(image, "title_choose_servant") or find(image, "title_choose_ce"):
                self._tap(CLOSE)
            elif (at := self._at_party()) and party_dot(*at[1:]) == party:
                return
            self._sleep(1.0)
        raise ScreenLost("The changes of the party were not taken back. Nothing more is tapped, and nothing is saved yet.")


