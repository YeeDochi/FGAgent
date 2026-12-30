"""Sheba's part before a story battle: which friend to borrow, and which own servants go with them.

`quest_row` says which battle comes. The party model (`models/deck_net.onnx`) then rates the good parties that
`deck_builder` makes of the account, each with every friend who was seen in the support list. No battle is simulated, so this
takes a moment. The FGAgent app does the same in `ai/sheba/StoryPlanner.kt`, and both have to choose the same.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .party_cards import PartyMember
from .party_plan import Member, ce_number, cost_limit, member, staying
from .roster_scanner import PARTY_OUTDATED, load_roster, remember
from .spirit_list import default_matcher
from .story_battles import StoryBattle
from .support_pick import CLASS_TABS

NET = Path(__file__).resolve().parent.parent / "models" / "deck_net.onnx"
FRIEND_PLACE = 2  # in the front line. The model rates every place in it the same
# How much less likely to win the party of the last battle may be if it stays. In 139 simulated battles in a row, always
# taking the best one changed the party before 40% of the battles in part 1 and 64% in part 2. This makes it 4% and 21%, and as
# many battles are won (78% and 29%): the model does not see such small differences well.
KEEP_WITHIN = 0.1
# The chance to win alone is no reason to keep a party: in easy battles all of them have 100%, and somebody who was raised would
# never get in. So it may not be much weaker either, which also counts turns and survivors. After three servants of a beginner
# were raised to level 80, one of them was in 8% of the battles that followed in chapter 3 without this, and in all with 0.05.
# There the party changed before 8% of the battles, and in part 2 before 25%, but with 0.03 before 17% and 53%.
KEEP_WITHIN_STRENGTH = 0.05

# Looking for a friend, tried with 70 story battles and the real support list of a beginner, in which all ten tabs have at least
# 15 rows. The first 2 looks at 3 tabs missed the best friend of the whole list by 8.8 points on average, "all" and the two
# tabs of `Wishes.tabs` with 5 looks each by 1.1 points, and it takes 6.7 looks instead of 5.9, because it stops at the first
# friend who is NEAR_WISH.
WISH_LEVEL = 90  # that most friends have
WISHES = 20  # how many of the five stars are rated with every party, after all of them with one: finds the same best one
WISHES_FOR_TABS = 15
NEAR_WISH = 0.01


@dataclass(frozen=True)
class Friend:
    """A servant in the support list."""
    servant: int  # collection number
    level: int

    @property
    def skills(self) -> list[int]:
        """A guess, since only the level is read: skills are usually raised along with it."""
        return [min(max((self.level + 5) // 10, 1), 10)] * 3


@dataclass(frozen=True)
class Wishes:
    """Whom to look for in the support list, which only shows two of its many friends at a time."""
    servants: tuple[int, ...]  # the best ones for the battle, the best first
    strength: float  # with the best one

    def tabs(self, good: Sequence[str]) -> list[str]:
        """The two class tabs to look at besides "all": the one where most of these are, and another one that the game marks as
        good against the enemies."""
        there = Counter(_tab(n) for n in self.servants[:WISHES_FOR_TABS])
        order = sorted((*CLASS_TABS, "extra"), key=lambda tab: -there[tab])
        first = order[0]
        return [first, next((tab for tab in order[1:] if tab in good), order[1])]

    def text(self, name: Callable[[int], str]) -> str:
        """For the player. `name` of a servant by its collection number."""
        return f"찾는 프렌드: {', '.join(map(name, self.servants[:3]))} 등 {100 * self.strength:.1f}점에 가까운 서번트"

    def is_near(self, plan: StoryParty) -> bool:
        """Whether looking for a better friend than the one of this plan is not worth the time."""
        return plan.strength >= self.strength - NEAR_WISH


def _tab(servant: int) -> str:
    name = next((f.class_name for f in default_matcher().faces if f.collection_no == servant), "")
    return name if name in CLASS_TABS else "extra"


def servant_name(number: int) -> str:
    """As in the Korean game."""
    return next((f.name for f in default_matcher().faces if f.collection_no == number), f"No.{number}")


def last_party(roster: str | Path) -> tuple[Member, ...]:
    """The own servants who were put into the party of the game last, two for the front line first. Empty if there was nobody."""
    return tuple(Member(servant, None, ce, mlb) for servant, ce, mlb in load_roster(roster).get("_story_party", ()))


def remember_party(roster: str | Path, members: Sequence[Member]) -> None:
    remember(roster, "_story_party", [[m.servant, m.ce, m.ce_mlb] for m in members])
    if is_outdated(roster):
        remember(roster, PARTY_OUTDATED, False)


def is_outdated(roster: str | Path) -> bool:
    """Whether somebody has become stronger or is new since that party was put in, so that it has to be chosen again."""
    return bool(load_roster(roster).get(PARTY_OUTDATED))


def changed_party(roster: str | Path, shown: Sequence[PartyMember], support: int | None) -> tuple[Member, ...] | None:
    """The own servants on the party screen, if that is another party than the one that was put in last: the player has changed
    it. Empty if not all of them are known, and None if it seems to be the same."""
    known, own = last_party(roster), sorted((m for m in shown if m.slot != support), key=lambda m: m.slot)
    if support is None:
        return None
    here = [(m.face.collection_no, ce_number(m.ce)) if m.face else None for m in own]
    if None in here:
        return () if {who for who in here if who} - {(m.servant, m.ce) for m in known} else None
    if len(staying(known, own, support, known)) == len(own) == len(known):
        return None
    full = {(m.servant, m.ce): m.ce_mlb for m in known}
    have = [member(1, ce=key) for key in load_roster(roster).get("ces", ())]
    return tuple(Member(servant, None, ce, full.get((servant, ce), max((m.ce_mlb for m in have if m.ce == ce), default=None)) if ce else None)
                 for servant, ce in here)


@dataclass(frozen=True)
class StoryParty:
    battle: str
    friend: Friend
    members: tuple[Member, ...]  # the own servants, two for the front line first
    win: float  # what the model expects, 0..1
    strength: float
    friends: tuple[tuple[Friend, float], ...] = ()  # the strength with each, the best first
    before: tuple[float, float] | None = None  # the chance to win and the strength of the party in the game, if there is one
    after: tuple[float, float] | None = None  # and of the best one, which may be another
    kept: bool = False  # whether it is still that party

    def reasons(self, name: Callable[[int], str]) -> tuple[str, str]:
        """Why this friend, and why this party, for the player. `name` of a servant by its collection number."""
        others = ", ".join(f"{name(f.servant)} {100 * strength:.1f}점" for f, strength in self.friends[1:3])
        friend = (f"프렌드: {name(self.friend.servant)} Lv.{self.friend.level}. 예상 승률 {100 * self.win:.0f}%, "
                  f"점수 {100 * self.strength:.1f}점(승률, 턴 수, 생존)")
        if others:
            friend += f"으로 {len(self.friends)}명 중 가장 높음. 다음 후보: {others}"
        if self.before is None:
            return friend, "파티: 이 전투에 맞춰 새로 짬"
        now, new = (f"{100 * win:.0f}%에 {100 * strength:.1f}점" for win, strength in (self.before, self.after))
        return friend, f"파티: {'그대로 둠' if self.kept else '바꿈'}. 지금 파티는 {now}, 새로 짜면 {new}"

    def is_in(self, party: Sequence[PartyMember], support: int | None, known: Sequence[Member] = ()) -> bool:
        """Whether these own servants are in this party already, with the same craft essences, and nobody else. See `staying`."""
        own = [m for m in party if m.slot != support]
        return support is not None and len(staying(self.members, own, support, known)) == len(own) == len(self.members)


@lru_cache(maxsize=1)
def _net():
    from onnxruntime import InferenceSession, SessionOptions

    options = SessionOptions()
    options.intra_op_num_threads = 1
    return InferenceSession(str(NET), options, providers=["CPUExecutionProvider"])


def rate(features: np.ndarray) -> np.ndarray:
    """(chance to win, strength) of each party."""
    return _net().run(None, {_net().get_inputs()[0].name: features})[0]


@lru_cache(maxsize=None)
def _is_known(servant: int) -> bool:
    """New ones are missing in the simulator at first."""
    from sheba.deck_builder import _source

    try:
        return bool(_source(str(servant)))
    except ValueError:
        return False


def hardest(battles: Sequence[StoryBattle]) -> StoryBattle:
    """The one to be ready for if it is not certain which battle comes."""
    def hp(battle: StoryBattle) -> int:
        return sum(e.max_hp + sum(e.break_bars) for wave in battle.waves for e in (*wave.front.values(), *wave.reserve))

    return max(battles, key=hp)


def _same(members: Sequence[Member], account: Sequence, ce_pool: Sequence[str]) -> tuple[tuple[int, ...], tuple[str | None, ...]] | None:
    """These servants with their craft essences, as `friend_genomes` writes a party. None if the account does not have them all."""
    places, left, who, wears = {member(o.entry.key).servant: i for i, o in enumerate(account)}, list(ce_pool), [], []
    for m in members:
        ce = next((key for key in left if (it := member(1, ce=key)).ce == m.ce and it.ce_mlb == m.ce_mlb), None) if m.ce else None
        if m.servant not in places or m.ce and ce is None:
            return None
        if ce:
            left.remove(ce)
        who.append(places[m.servant])
        wears.append(ce)
    return tuple(who), tuple(wears)


def wishes(roster: str | Path, battle: str, limit: int | None = None, current: Sequence[Member] = ()) -> Wishes:
    """Whom the model would borrow for this battle if everybody was in the support list. Takes and raises the same as `plan`."""
    numbers = sorted({f.collection_no for f in default_matcher().faces if f.rarity == 5})
    first = plan(roster, battle, [Friend(n, WISH_LEVEL) for n in numbers], limit, current, parties=1)
    best = plan(roster, battle, [f for f, _ in first.friends[:WISHES]], limit, current)
    return Wishes(tuple(f.servant for f, _ in best.friends), best.strength)


def plan(roster: str | Path, battle: str, friends: Sequence[Friend], limit: int | None = None,
         current: Sequence[Member] = (), parties: int | None = None) -> StoryParty:
    """The best friend for this story battle, and the best own servants with that one.

    `limit`: how much the own ones may cost. Default: what the roster file remembers of the game. `current`: the own servants
    who are in the game now. They stay if they are about as good, because it takes the game more than a minute to change them.
    `parties`: only try the first ones, which is quicker. Raises ValueError if there is no such party, or if the simulator does
    not know the battle.
    """
    from sheba import deck_builder as db
    from sheba import deck_net
    from trismegistus import orchestrator as orc
    from simulator import story_db

    if not (friends := [f for f in friends if _is_known(f.servant)]):
        raise ValueError("There is nobody to borrow whom the simulator knows")
    account, ce_pool = orc.load_account(roster)
    limit = limit or load_roster(roster).get("_party_limit")
    try:
        waves, field = story_db.load_battle_waves(*map(int, battle.split("/")))
    except (KeyError, OSError) as exc:
        raise ValueError(f"The simulator does not know the battle {battle}: {exc}") from exc

    guests = orc.load_account({"servants": [
        {"name": str(f.servant), "level": f.level, "np_level": 1, "skill_levels": f.skills} for f in friends]})[0]
    entries = [o.entry for o in account]
    genomes = db.friend_genomes(entries, ce_pool, [db._dps_score(o.servant, waves) for o in account],
                                [db._support_score(o.servant) for o in account], cost_limit(limit) if limit else None)
    genomes = [g for g in genomes if len(g[0]) >= FRIEND_PLACE]
    same = _same(current, account, ce_pool) if len(current) >= FRIEND_PLACE else None
    if same and limit and not cost_limit(limit).fits([account[i].entry.key for i in same[0]], same[1]):
        same = None
    if same:
        genomes = [same, *(g for g in genomes if g != same)]
    genomes = genomes[:parties]
    if not genomes:
        raise ValueError("The account has too few servants for a party" + (f" that costs at most {limit}" if limit else ""))
    options = [(friend, genome) for friend in range(len(friends)) for genome in genomes]

    def with_friend(own: Sequence, friend: object) -> list:
        return [*own[:FRIEND_PLACE], friend, *own[FRIEND_PLACE:]]

    features = deck_net.DeckEncoder(waves, field).encode([
        (with_friend([db.rated(account[i].servant) for i in who], guests[friend].servant), with_friend(ces, None)) for friend, (who, ces) in options])
    ratings = rate(features)
    def best_of(places: Iterable[int]) -> int:
        return max(places, key=lambda i: (ratings[i][1], ratings[i][0]))

    best, before, after, kept = best_of(range(len(options))), None, None, False
    if same:
        old = best_of(range(0, len(options), len(genomes)))  # with each friend, it is the first one
        before, after = (tuple(map(float, ratings[i])) for i in (old, best))
        if kept := before[0] >= after[0] - KEEP_WITHIN and before[1] >= after[1] - KEEP_WITHIN_STRENGTH:
            best = old
    friend, (who, ces) = options[best]
    members = tuple(member(account[i].entry.key, account[i].level, ce) for i, ce in zip(who, ces))
    # Of each friend with this party, or the best one for that friend
    each = [f * len(genomes) if kept else best_of(range(f * len(genomes), (f + 1) * len(genomes))) for f in range(len(friends))]
    order = sorted(each, key=lambda i: (ratings[i][1], ratings[i][0]), reverse=True)
    return StoryParty(battle, friends[friend], members, float(ratings[best][0]), float(ratings[best][1]),
                      tuple((friends[options[i][0]], float(ratings[i][1])) for i in order), before, after, kept)
