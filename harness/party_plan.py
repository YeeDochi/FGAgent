"""Who fights in a party, and what that costs: numbers only, without the game.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from .account_scan import SIMULATED_CES
from .face_cache import Face
from .party_cards import PartyMember
from .roster_scanner import _collection_no
from .spirit_list import ce_matcher, default_matcher

if TYPE_CHECKING:
    from sheba.deck_builder import CostLimit

SLOTS, FRONT = 6, 3
SERVANT_COST = {0: 4, 1: 3, 2: 4, 3: 7, 4: 12, 5: 16}  # by rarity
CE_COST = {1: 1, 2: 3, 3: 5, 4: 9, 5: 12}
MASH = 1  # costs nothing
KOREAN_CLASSES = {"세이버": "saber", "아처": "archer", "랜서": "lancer", "라이더": "rider", "캐스터": "caster", "어새신": "assassin",
                  "버서커": "berserker", "실더": "shielder", "룰러": "ruler", "어벤저": "avenger", "얼터에고": "alterEgo",
                  "문캔서": "moonCancer", "포리너": "foreigner", "프리텐더": "pretender"}
NO_BRACKETS = str.maketrans("", "", "() ")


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


def filled(shown: Sequence[PartyMember], support: int | None, known: Sequence[Member]) -> list[PartyMember]:
    """The party on the screen, with those who were not recognised filled in if everybody else is still where they were put in
    last. Then nothing says that the party was changed, and putting it in again takes more than a minute."""
    shown = list(shown)
    own = [card for card in shown if card.slot != support]
    strangers, seen = sorted(card.slot for card in own if not card.face), staying(known, shown, support, known)
    # Without most of the others, this may be another party, or a screen that is still loading
    if support is None or not strangers or len(seen) <= len(strangers) or len(seen) + len(strangers) != len(own):
        return shown
    front, new = FRONT - (support < FRONT), {}
    for group, slots in ((known[:front], [s for s in strangers if s < FRONT]), (known[front:], [s for s in strangers if s >= FRONT])):
        missing = [m for m in group if m not in seen.values()]
        if len(missing) != len(slots):
            return shown
        new |= {slot: Face(m.servant, str(m.servant), "", 0, "") for slot, m in zip(slots, missing)}
    return [replace(card, face=new.get(card.slot, card.face)) for card in shown]


def difference(members: Sequence[Member], shown: Sequence[PartyMember], support: int | None, known: Sequence[Member]) -> str:
    """Why these own servants do not count as the ones in the party, for the log."""
    if support is None:
        return "the place of the support is not clear"

    def text(servant: int, ce: int | None) -> str:
        return f"No.{servant}" + (f" + CE {ce}" if ce else "")

    same = staying(members, shown, support, known)
    out = [f"place {card.slot + 1} has " + (text(card.face.collection_no, ce_number(card.ce)) if card.face else "somebody who is not recognised")
           for card in sorted(shown, key=lambda card: card.slot) if card.slot != support and card.slot not in same]
    if missing := [text(m.servant, m.ce) + " with all limit breaks" * bool(m.ce_mlb) for m in members if m not in same.values()]:
        out.append("missing: " + ", ".join(missing))
    return "; ".join(out)
