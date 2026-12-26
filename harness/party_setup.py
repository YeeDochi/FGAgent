"""Puts chosen servants and craft essences into a party of the game, on the screen before a battle or on that of the menu.

After the first change that screen shows Cancel and OK, and the party is only saved with OK. Until then everything can be
taken back, and it is if anything looks different from what was expected. Before a battle, Start Quest is at the same place
as OK, but not while Cancel is there, so nothing is ever tapped at that place without seeing Cancel first.

All positions are pixels of a 1920x1080 screen, measured on the Korean server.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, TypeVar

import cv2
import numpy as np

from . import battle_ocr
from .account_scan import CE_MAX_LEVELS, SIMULATED_CES
from .account_walk import CLOSE, FORMATION, LOOK_S, LOOKS, MenuWalk, _sample, find
from .executor import ScreenLost
from .geometry import Geometry, Point
from .list_scroll import ListScroller
from .locations import PARTY_COUNT, Locations
from .party_cards import PartyMember, read_members
from .party_reader import party_support_slot
from .roster_scanner import _collection_no
from .spirit_list import TILE_H, TILE_W, FaceMatcher, Layout, Tile, ce_matcher, default_matcher, read_page
from .vision import Frame, locations_for, party_dot, screen_name

if TYPE_CHECKING:
    from sheba.deck_builder import CostLimit

T = TypeVar("T")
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
PARTY_ENTRY, MENU_OK = (1430, 260), (1750, 1004)  # of the Formation menu, and OK on its party screen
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


def cost_limit(limit: int, *, without_last: bool = False) -> CostLimit:
    """For the search of a party: `limit` is what `PartyWalk.limit` read. `without_last`: as `own_members` leaves it out."""
    from sheba.deck_builder import CostLimit

    return CostLimit(limit, _cost, without_last=without_last)


@lru_cache(maxsize=None)
def _cost(key: str, ce: str | None) -> int:
    return total_cost([member(key, ce=ce)])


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


def ce_number(key: str | None) -> int | None:
    return _ce(key)[0] if key else None


def planned_members(best_party: Sequence[dict[str, Any]]) -> list[Member]:
    """The own servants of a party of `orchestrator.plan_quest_attempt`, in order. One of the front line has to be a friend,
    as in the game."""
    friends = [i for i, m in enumerate(best_party) if m.get("friend")]
    if len(friends) != 1 or friends[0] >= FRONT:
        raise ValueError("The party has no support in the front line. Plan it with the borrowed servant as the friend.")
    return [member(m["key"], m["level"], m["ce"]) for m in best_party if not m.get("friend")]


def own_members(best_party: Sequence[dict[str, Any]]) -> list[Member]:
    """The own servants of any recommended party, as far as the game has room for them. If nobody in it is a friend, the last
    one of the reserve gives way: a support always comes along."""
    own = [m for m in best_party if not m.get("friend")]
    return [member(m["key"], m["level"], m["ce"]) for m in own[: SLOTS - 1]]


def staying(members: Sequence[Member], shown: Sequence[PartyMember], support: int | None,
            known: Sequence[Member] = ()) -> dict[int, Member]:
    """Which members are in the party already, by slot. Any place in the front line is as good as another, and so is any in the
    reserve. The screen does not tell levels: of several cards of a servant, the one that is there stays.

    `known` is the party that was put in last: the screen does not tell limit breaks for certain."""
    limit_breaks = {(m.servant, m.ce): m.ce_mlb for m in known}
    front = FRONT - (support is not None and support < FRONT)
    out = {}
    for card in shown:
        if card.slot == support or not card.face:
            continue
        who = (card.face.collection_no, ce_number(card.ce))
        for m in members[:front] if card.slot < FRONT else members[front:]:
            if (m.servant, m.ce) == who and (m.ce_mlb is None or limit_breaks.get(who) in (None, m.ce_mlb)):
                out[card.slot] = m
    return out


def _slots(image: np.ndarray, word: str) -> list[int]:
    return [slot for slot, x in enumerate(CARD_X) if _shows(image, word, (x, SELECT_Y))]


def empty_slots(image: np.ndarray) -> list[int]:
    """The slots that say SELECT."""
    return _slots(image, "slot_select")


def _shows(image: np.ndarray, name: str, middle: tuple[int, int]) -> bool:
    """Whether a sample is here, up to 12 pixels away."""
    sample = _sample(name)
    h, w = sample.shape
    x, y = middle[0] - w // 2 - 12, middle[1] - h // 2 - 12
    area = cv2.cvtColor(image[max(y, 0) : y + h + 24, max(x, 0) : x + w + 24], cv2.COLOR_BGR2GRAY)
    if area.shape[0] < h or area.shape[1] < w:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED))[1] >= MIN_WORD


def _find_take_out(image: np.ndarray) -> tuple[int, int] | None:
    """The button on the card that is in the slot now, anywhere in the list of servants."""
    sample, rows = _sample("take_out"), slice(*SERVANTS.view)
    h, w = sample.shape
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cv2.cvtColor(image[rows], cv2.COLOR_BGR2GRAY), sample, cv2.TM_CCOEFF_NORMED))
    return (x + w // 2, rows.start + y + h // 2) if score >= MIN_WORD else None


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
    """Starts on the party screen before a battle, or on any screen of the menus that is known. It ends on a party screen."""
    seen_limit: int | None = None  # the highest total cost, once a list has shown it
    _in_menu = False  # whether the party screen is the one of the menu

    def _to_party(self) -> None:
        """Stay on a party screen, or open the one of the menu."""
        for _ in range(2):  # it may just come in
            if self._at_party():
                return
            self._sleep(LOOK_S)
        self._to_menu("title_formation", FORMATION)
        self._tap(PARTY_ENTRY)
        self._party()

    def _party(self) -> tuple[np.ndarray, Frame, Locations]:
        """The screen where nothing is changed yet, before a battle with Start Quest."""
        for _ in range(LOOKS):
            if found := self._at_party():
                return found
            self._sleep(LOOK_S)
        raise ScreenLost("This is not a party screen, or it has changes that are not saved. Nothing more is tapped.")

    def _at_party(self) -> tuple[np.ndarray, Frame, Locations] | None:
        image = self._shot()
        frame = Frame(image, "Kr")
        loc = locations_for(frame)
        in_menu = find(image, "title_party") is not None
        if not (in_menu or screen_name(frame, loc) == "party") or find(image, "party_cancel"):
            return None
        self._in_menu = in_menu
        return image, frame, loc

    def _support_slot(self) -> int | None:
        """Before a battle the support is there already. In the menu its slot says SUPPORT."""
        image, frame, loc = self._party()
        if not self._in_menu:
            return party_support_slot(frame, loc)
        slots = _slots(image, "slot_support")
        return slots[0] if len(slots) == 1 else None

    def _tap_at(self, point: Point) -> None:
        self._tap(GEOMETRY.to_screen(point))

    def _after_change(self) -> tuple[np.ndarray, bool]:
        """The same screen, and whether it has Cancel and OK. It has not if the party is as it was before."""
        same = 0
        for _ in range(LOOKS):
            if find(self._shot(), "party_cancel"):
                self._sleep(0.5)
                return self._shot(), True
            # At first it may still be the one from before the change
            same = same + 1 if (at := self._at_party()) else 0
            if at and same == 4:
                return at[0], False
            self._sleep(LOOK_S)
        raise ScreenLost("The party screen did not come back. Nothing more is tapped.")

    def limit(self) -> int:
        """The highest total cost of a party."""
        self._to_party()
        return self._look_at_cost()[1]

    def _look_at_cost(self) -> tuple[int, int]:
        """What the party costs, and the most that is allowed. Opens the list of an empty slot, or of the first one, and closes
        it."""
        support, (image, _, _) = self._support_slot(), self._party()
        self._open(next(iter(empty_slots(image)), next(s for s in range(SLOTS) if s != support)), SERVANTS)
        cost = self._cost()
        self._tap(CLOSE)
        self._party()
        return cost

    def _cost(self) -> tuple[int, int]:
        for _ in range(4):
            if cost := read_total_cost(self._shot()):
                self.seen_limit = cost[1]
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
        if not (at := self._take_out()):  # the list is where it was the last time
            at = next((at for _ in ListScroller(self.device, SERVANTS, sleep=self._sleep).pages() if (at := self._take_out())), None)
        if not at:
            raise ScreenLost(f"The servant of slot {slot + 1} is not in the list. A filter may hide it.")
        self._tap((at[0] - TAKE_OUT[0], at[1] - TAKE_OUT[1]))
        if slot not in empty_slots(self._after_change()[0]):
            raise ScreenLost(f"Slot {slot + 1} does not get empty")

    def _take_out(self) -> tuple[int, int] | None:
        """Where the button stands still, or None if it is not on this page."""
        before = None
        for _ in range(3):
            now = _find_take_out(self._shot())
            if now and before and max(abs(now[0] - before[0]), abs(now[1] - before[1])) <= 2:
                return now
            before = now
            self._sleep(LOOK_S)
        return None

    @staticmethod
    def _middle(tile: Tile, layout: Layout) -> tuple[int, int]:
        return round((tile.x + TILE_W / 2) * layout.zoom), round((tile.y + TILE_H / 2) * layout.zoom)

    def _place(self, slot: int, member: Member) -> None:
        """`slot` is open already."""
        self._choose(member.servant, SERVANTS, level=member.level)
        if slot in empty_slots(self._after_change()[0]):
            raise ScreenLost(f"Slot {slot + 1} is still empty")
        if member.ce is not None:
            self._open(slot, CES)
            self._choose(member.ce, CES, ce_matcher(), mlb=member.ce_mlb)
            self._wait_for("title_choose_ce")
            self._tap(CE_OK)
            self._after_change()

    def show(self, party: int) -> None:
        """Switch to a saved party."""
        self._to_party()
        for tries in range(3):
            _, frame, loc = self._party()
            if party_dot(frame, loc) == party:
                return
            if tries < 2:
                self._tap_at(loc.party_dot(party))
                self._sleep(1.5)
        raise PartyError(f"Party {party + 1} does not open. Nothing was changed.")

    # -- the whole party -------------------------------------------------------------------------
    def set_party(self, members: Sequence[Member], party: int, *, overwrite: bool = False,
                  known: Sequence[Member] = ()) -> dict[str, Any]:
        """Put the members into the slots of a party that the support leaves free, in this order, and save it.

        `party` counts from 0. A party that already has servants is refused, unless `overwrite` is set: then those who are not
        wanted are taken out first, and the others stay where they are. `known`: see `staying`.
        """
        if not 0 <= party < PARTY_COUNT:
            raise ValueError(f"There are only {PARTY_COUNT} parties")
        if not 1 <= len(members) <= SLOTS - 1:
            raise ValueError("A party has one to five servants besides the support")
        if len({m.servant for m in members}) < len(members):
            raise ValueError("The game does not allow the same servant twice in a party")
        self.show(party)
        support, (image, _, _) = self._support_slot(), self._party()
        if support is None:
            raise PartyError("The slot of the support is not clear. Nothing was changed.")
        free = [s for s in range(SLOTS) if s != support]
        taken = sorted(set(free) - set(empty_slots(image)))
        if taken and not overwrite:
            raise PartyError(f"Party {party + 1} already has servants. Nothing was changed.")
        if len(members) < FRONT - (support < FRONT):
            raise PartyError("The game needs three servants at the front. Nothing was changed.")
        stay = self._or_take_back(party, lambda: self._staying(members, support, known)) if taken else {}
        if self.seen_limit and total_cost(members) > self.seen_limit:
            raise PartyError(f"The party costs {total_cost(members)}, but the limit is {self.seen_limit}. Nothing was changed.")
        if stay:
            self.say(f"그대로 둘 서번트 {len(stay)}명, 바꿀 서번트 {len(members) - len(stay)}명")
        try:
            done, is_changed = self._or_take_back(party, lambda: self._replace(members, support, taken, stay))
        except PartyError as error:
            if not stay:
                raise
            self.say(f"파티를 처음부터 다시 넣음: {error}")
            done, is_changed = self._or_take_back(party, lambda: self._replace(members, support, taken, {}))
        if is_changed:  # otherwise the same party was there before
            self._save_party(party)
        return {"party": party, "support_slot": support, **done}

    def _or_take_back(self, party: int, step: Callable[[], T]) -> T:
        try:
            return step()
        except (ScreenLost, ValueError) as error:
            self._take_back(party)
            raise PartyError(f"{error} The party was not changed.") from error

    def _staying(self, members: Sequence[Member], support: int, known: Sequence[Member]) -> dict[int, Member]:
        """Nobody if the game shows another cost than that of the servants and craft essences that were recognised."""
        _, frame, loc = self._party()
        shown = [card for card in read_members(frame, loc) if card.slot != support]
        if not (stay := staying(members, shown, support, known)) or not all(card.face for card in shown):
            return {}
        now = total_cost([Member(card.face.collection_no, ce=ce_number(card.ce)) for card in shown])
        return stay if self._look_at_cost()[0] == now else {}

    def _replace(self, members: Sequence[Member], support: int, taken: Sequence[int],
                 stay: dict[int, Member]) -> tuple[dict[str, Any], bool]:
        """Take out who does not stay and put in who is missing. Also returns whether there is anything to save."""
        front = FRONT - (support < FRONT)
        free = [s for s in range(SLOTS) if s != support and s not in stay]
        new = {}
        for group, slots in ((members[:front], [s for s in free if s < FRONT]), (members[front:], [s for s in free if s >= FRONT])):
            new |= zip(slots, [m for m in group if m not in stay.values()])
        inside = list(stay.values())
        for slot in taken:
            if slot not in stay:
                self._empty(slot)
        for n, (slot, member) in enumerate(new.items()):
            self.say(f"편성 {n + 1}/{len(new)}")
            self._open(slot, SERVANTS)
            used, limit = self._cost()
            self._check_cost(members, used, limit, total_cost(inside))
            self._place(slot, member)
            inside.append(member)
        slots = {member: slot for slot, member in (stay | new).items()}
        self._open(slots[members[-1]], SERVANTS)  # shows the cost of all of them
        used, limit = self._cost()
        self._check_cost(members, used, limit, total_cost(members))
        self._tap(CLOSE)
        return {"cost": used, "limit": limit, "slots": {slots[m]: m for m in members}}, self._after_change()[1]

    def _save_party(self, party: int) -> None:
        self._wait_for("party_cancel")  # otherwise this would be Start Quest
        self._tap(MENU_OK if self._in_menu else OK)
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


