"""Trismegistus' part: fight the next battle now, raise somebody first, or farm for it.

`trismegistus_v2.py` has the model and says what its 242 inputs mean. This fills them in from the roster file and a battle, with
Sheba (`models/deck_net.onnx`) for the chances to win, and says what the answer means. Nothing here touches the game. The app
does the same in `fgagent/growth`, and both have to decide the same: `port_growth` writes down what this one decides.

The model also knows quests that make a servant stronger, and summons. The first are never offered to it, because no scan tells
whether they were cleared. Nor are the second: how many Friend Points there are is not known, and what the player saves
is only used when nothing else helps. Asked like that it cleared 56% of 120 campaigns of `train_v2.py`, which are
five battles each, and 46% with all that it knows. The first version cleared 18%.

An ascension or a skill is only offered to servants for whom the last scan has found everything that it takes
(`materials.py`).
"""
from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .materials import (
    ASCENSIONS, DAILY_LEVELS, MAX_SKILL, QUARTZ_CARDS, STEP, Cost, Stock, ascension_cost, ascensions_done, farm_classes, open_skills, skill_cost,
)
from .party_plan import cost_limit
from .roster_scanner import _collection_no, load_roster

log = logging.getLogger("harness")

MODELS = Path(__file__).resolve().parent.parent / "models"
PARTY_NET, GROWTH_NET = MODELS / "deck_net.onnx", MODELS / "trismegistus_mlp_v2.onnx"

# From when on the model has learned that there is enough of something (`sample_synthetic_state` in trismegistus.py, whose rules the second version began with)
MIN_EMBERS, LEVEL_QP, ASCENSION_QP, SKILL_QP = 10, 100_000, 300_000, 500_000
AP_UNKNOWN = 70  # half of what the model takes for full. It only matters whether that is enough for a quest
MIN_GAIN = 0.01  # raising somebody is worth it if the battle is won at least this much more often

# How often one of eleven summons is this servant, if it is picked up; without the ones that are only by chance
PICKUP_CHANCE = {5: 0.008, 4: 0.015, 3: 0.04}

Party = tuple[list[Any], list[str | None]]  # servants as orchestrator.Owned, and what they wear


@dataclass(frozen=True)
class GrowthStep:
    """What to do next"""
    action: str  # FIGHT, LEVEL_UP, SKILL_UP, FARM_EMBER, FARM_QP or FARM_MAT
    action_id: int
    servant: str | None  # name in the roster
    level: int | None  # of that servant now
    ascend: bool  # LEVEL_UP, but the level is at its limit
    win: float  # what Sheba expects of the best party now, 0..1
    strength: float
    gain: float  # how much more often it wins with that servant raised as far as possible
    helps: bool  # False: raising that one hardly changes the battle, or there is enough of what would be farmed
    classes: tuple[str, ...] = ()  # training grounds worth a visit, the best first. Not all are open every day
    skill: int | None = None  # which one to raise, from 1


@dataclass(frozen=True)
class Outlook:
    """What Trismegistus gets to see of an account and a battle, and what its answer needs besides."""
    state: Any  # a `trismegistus_v2.GrowthStateV2`
    skills: tuple[int | None, ...] = ()  # of each candidate, the one that helps most of those that can be raised now
    classes: tuple[str, ...] = ()  # training grounds with something that is missing for the party


@lru_cache(maxsize=None)
def _session(path: Path) -> Any:
    from onnxruntime import InferenceSession, SessionOptions

    options = SessionOptions()
    options.intra_op_num_threads = 1
    return InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def decide(obs: np.ndarray, mask: np.ndarray) -> int:
    logits = _session(GROWTH_NET).run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None]})[0][0]
    return int(np.argmax(logits))


def _rate(encoder: Any, parties: Sequence[Party]) -> np.ndarray:
    """(chance to win, strength) of each party."""
    from sheba.deck_builder import rated

    features = encoder.encode([([rated(o.servant) for o in who], ces) for who, ces in parties])
    net = _session(PARTY_NET)
    return net.run(None, {net.get_inputs()[0].name: features})[0]


def _best(ratings: np.ndarray) -> int:
    """As in `DeckPlanner.kt`: easy battles are all won and hard ones all lost, so the strength comes first."""
    return max(range(len(ratings)), key=lambda i: (ratings[i][1], ratings[i][0]))


def _with(party: Party, who: Any, raised: Any) -> list[Party]:
    """Ways to use a raised servant: where it stands already, and in every place of the front line. Craft essences stay."""
    from sheba import deck_builder as db

    members, ces = party
    old = next((i for i, o in enumerate(members) if o is who), None)
    ways = []
    for slot in ([] if old is None else [old]) + [i for i in range(min(db.FRONT_SIZE, len(members))) if i != old]:
        new = list(members)
        if old is not None:
            new[old] = members[slot]  # they change places
        new[slot] = raised
        ways.append((new, ces))
    return ways


def _level_limit(owned: Any, natural: int) -> int:
    """Up to which level it can be raised without another ascension."""
    limit = owned.spec.get("_max_level")
    if limit is None:  # not read from the game
        limit = next(cap for n in range(ASCENSIONS, -1, -1) if (cap := natural - n * STEP) >= min(owned.level, natural))
    return limit


@dataclass(frozen=True)
class Standing:
    """An account before a battle, and what Sheba thinks of its best party."""
    data: dict[str, Any]  # the roster file
    account: list[Any]
    waves: Any
    limit: Any  # cost of the party, or None
    encoder: Any
    party: Party
    win: float
    strength: float

    def fits(self, way: Party) -> bool:
        return not self.limit or self.limit.fits([o.entry.key for o in way[0]], way[1])


def standing(roster: str | Path, quest_key: str) -> Standing:
    """Raises ValueError if the battle or the account cannot be used."""
    from sheba import deck_builder as db
    from sheba import deck_net
    from trismegistus import orchestrator as orc
    from simulator.quests import load_quest, load_quest_rules

    try:
        waves, field = load_quest(quest_key), load_quest_rules(quest_key).get("field_traits", ())
    except (KeyError, OSError) as exc:
        raise ValueError(f"The simulator does not know the battle {quest_key}: {exc}") from exc
    data = load_roster(roster)
    account, ce_pool = orc.load_account(roster)
    if not account:
        raise ValueError("The account has no servant that the simulator knows")
    limit = cost_limit(known, without_last=True) if (known := data.get("_party_limit")) else None
    entries = [o.entry for o in account]
    genomes = db._seed_genomes(entries, ce_pool, [db._dps_score(o.servant, waves) for o in account],
                               [db._support_score(o.servant) for o in account])
    if limit:
        genomes = list(dict.fromkeys(g for genome in genomes if (g := db._affordable(genome, entries, limit))))
    if not genomes:
        raise ValueError(f"No party of this account fits the cost of {limit.limit}")
    parties: list[Party] = [([account[i] for i in who], list(ces)) for who, ces in genomes]
    encoder = deck_net.DeckEncoder(waves, field)
    ratings = _rate(encoder, parties)
    best = _best(ratings)
    win, strength = map(float, ratings[best])
    return Standing(data, account, waves, limit, encoder, parties[best], win, strength)


def rate_pickups(roster: str | Path, quest_key: str, pickups: Collection[tuple[int, ...]]) -> dict[tuple[int, ...], float]:
    """How much more often the battle is won after one summon on each banner, given by the collection numbers of those it picks
    up. Whoever comes is taken as raised to its own highest level, with skills at 1, because embers are the next thing to do.

    Only banners with somebody who helps by MIN_GAIN are in it. Those whom the account has already, and those that the simulator does
    not know, count for nothing.
    """
    from trismegistus import orchestrator as orc

    now = standing(roster, quest_key)
    have = {_collection_no(e["name"]) for e in now.data["servants"]}
    gains: dict[int, tuple[float, int]] = {}
    for number in sorted({n for banner in pickups for n in banner} - have):
        try:
            [new], _ = orc.load_account({"servants": [{"name": number, "skill_levels": [1, 1, 1]}]})
        except ValueError:
            log.warning("The simulator does not know servant %d, who is picked up", number)
            continue
        if ways := [way for way in _with(now.party, None, new) if now.fits(way)]:
            ratings = _rate(now.encoder, ways)
            gains[number] = float(ratings[_best(ratings)][0]) - now.win, new.rarity
    rated = {}
    for banner in pickups:
        helps = [gains[n] for n in banner if n in gains and gains[n][0] >= MIN_GAIN]
        if helps:
            rated[banner] = QUARTZ_CARDS * sum(gain * PICKUP_CHANCE.get(rarity, 0.0) for gain, rarity in helps)
    return rated


def outlook(roster: str | Path, quest_key: str, *, losses: int = 0, ap: int | None = None, apples: int = 0,
            materials: bool = True) -> Outlook:
    """The arguments are those of `next_step`."""
    from sheba import deck_builder as db
    from trismegistus import orchestrator as orc
    from trismegistus import trismegistus_v2 as tm
    from simulator import formulas as F

    now = standing(roster, quest_key)
    data, account, waves, party, win, strength, fits = now.data, now.account, now.waves, now.party, now.win, now.strength, now.fits
    qp = (data.get("_resources") or {}).get("qp") or 0
    embers = sum(((data.get("_materials") or {}).get("embers") or {}).values())
    stock = Stock(data)

    def payable(cost: Cost | None) -> bool:
        return materials and stock.has(cost)

    # The party comes first, as in the lessons of the model, then those who gain the most
    others = [u.before for u in orc._candidates(account, waves, len(account)) if not any(u.before is o for o in party[0])]
    chosen = [*party[0], *others][: tm.CANDIDATE_SLOTS]

    ways: list[Party] = []
    spans: list[tuple[range, ...]] = []  # of each servant with more levels, with better skills, and with each of `ready` better
    ascensions: list[Cost | None] = []  # what stands between them and more levels
    ready: list[list[int]] = []  # the skills that can be raised now
    for owned in chosen:
        natural, skills = orc.NATURAL_LEVEL[owned.rarity], owned.servant.skill_levels
        number, cap = db._source(owned.spec["name"])[1], _level_limit(owned, natural)
        ascensions.append(ascension_cost(number, ascensions_done(natural, cap)) if cap <= owned.level < natural else None)
        ready.append([n for n in open_skills(skills, owned.spec.get(db.LOCKED) or ())
                      if payable(skill_cost(number, skills[n - 1]))] if qp >= SKILL_QP else [])
        found = []
        for raised in (
            replace(orc._grown(owned, level_scale=orc.level_to_scale(natural, owned.rarity), **{db.LOCKED: []}), level=natural)
            if owned.level < natural else None,  # ascending unlocks the skills
            orc._grown(owned, skill_levels=[MAX_SKILL] * 3) if min(skills) < MAX_SKILL else None,
            *(orc._grown(owned, skill_levels=[MAX_SKILL if k == n else v for k, v in enumerate(skills, start=1)]) for n in ready[-1]),
        ):
            new = [way for way in _with(party, owned, raised) if fits(way)] if raised else []
            found.append(range(len(ways), len(ways) + len(new)))
            ways += new
        spans.append(tuple(found))
    raised_ratings = _rate(now.encoder, ways) if ways else np.zeros((0, 2))

    def top(span: range) -> np.ndarray:
        return raised_ratings[span.start + _best(raised_ratings[span.start : span.stop])]

    def gain(span: range) -> tuple[float, float]:
        """Of the chance to win and the strength. Nobody gets worse by it, and the model has never seen that."""
        if not span:
            return 0.0, 0.0
        now = top(span)
        return max(float(now[0]) - win, 0.0), max(float(now[1]) - strength, 0.0)

    boss = max((e for wave in waves for e in wave), key=lambda e: e.max_hp + sum(e.break_bars))
    candidates, best_skills = [], []
    for i, (owned, (by_level, by_skill, *by_each)) in enumerate(zip(chosen, spans)):
        natural = orc.NATURAL_LEVEL[owned.rarity]
        cap, skills = _level_limit(owned, natural), owned.servant.skill_levels
        # No party with that servant may fit the cost, and then it does not matter which
        rated = [top(span) if span else np.zeros(2) for span in by_each]
        best_skills.append(ready[i][_best(np.array(rated))] if rated else None)
        level_win, level_strength = gain(by_level)
        candidates.append(tm.CandidateStateV2(
            servant_id=str(owned.spec["name"]), in_current_party=i < len(party[0]), rarity=owned.rarity, level=owned.level,
            natural_max_level=natural, ascension=ascensions_done(natural, cap),
            avg_skill_level=sum(skills) / len(skills), np_level=owned.servant.np_level,
            class_advantage=F.class_advantage(owned.servant.class_name, boss.class_name),
            delta_win_level=level_win, delta_score_level=level_strength, delta_win_skill=gain(by_skill)[0],
            can_level_now=owned.level < min(cap, natural) and embers >= MIN_EMBERS and qp >= LEVEL_QP,
            can_ascend_now=qp >= ASCENSION_QP and payable(ascensions[i]),
            can_skill_now=bool(ready[i]),
            is_support_role=owned.servant.noble_phantasm.damage_mult == 0))
    first = candidates[:6]
    no_embers = embers < MIN_EMBERS and any(c.level < c.natural_max_level for c in candidates)
    # What the party still needs, for those whom it helps. In the lessons of the model QP and embers come before materials
    wanted = sorted([(-c.delta_win_level, ascensions[i]) for i, c in enumerate(candidates) if c.in_current_party]
                    + [(-c.delta_win_skill, skill_cost(db._source(o.spec["name"])[1], o.servant.skill_levels[n - 1]))
                       for c, o in zip(candidates, chosen) if c.in_current_party
                       for n in open_skills(o.servant.skill_levels, o.spec.get(db.LOCKED) or ())], key=lambda w: w[0])
    classes = farm_classes([cost for less, cost in wanted if -less >= MIN_GAIN], stock) if materials else ()
    state = tm.GrowthStateV2(
        current_win_rate=win, current_strength=strength, quest_total_hp=sum(e.max_hp + sum(e.break_bars) for w in waves for e in w),
        quest_waves=len(waves), quest_break_bars=sum(len(e.break_bars) for w in waves for e in w),
        quest_is_boss=bool(boss.break_bars) or "/" not in quest_key, qp=qp, embers=embers, ap=AP_UNKNOWN if ap is None else ap,
        usable_apples=apples, roster_size=len(account),
        avg_top6_lv_ratio=sum(min(c.level / c.natural_max_level, 1.0) for c in first) / len(first),
        has_ember_shortage=no_embers, has_qp_shortage=qp < ASCENSION_QP,
        has_mat_shortage=bool(classes) and not no_embers and qp >= ASCENSION_QP, consecutive_losses=losses,
        candidates=tuple(candidates))
    return Outlook(state, tuple(best_skills), classes)


def next_step(roster: str | Path, quest_key: str, **known: Any) -> GrowthStep:
    """What to do for this battle. Raises ValueError if the battle or the account cannot be used.

    `losses`: how often it was lost since somebody was raised. `ap`: None = not known. `apples`: how many may be eaten.
    `materials`: whether ascensions and skills may be paid for. Without that, and without farming for them, it looks for another way.
    """
    from trismegistus import trismegistus_v2 as tm

    seen = outlook(roster, quest_key, **known)
    return as_step(seen, decide(*tm.encode_growth_state_v2(seen.state)))


def farm_level(state: Any) -> int:
    """The hardest daily quest for the party of this battle: at most as high as its servants are on average."""
    levels = [c.level for c in state.candidates if c.in_current_party] or [0]
    return max((n for n in DAILY_LEVELS if n <= sum(levels) / len(levels)), default=DAILY_LEVELS[0])


def as_step(seen: Outlook, action: int) -> GrowthStep:
    from trismegistus import trismegistus_v2 as tm

    state = seen.state
    told = tm.decode_action_v2(action, state.candidates)
    name = told["action"]
    who = state.candidates[told["slot"]] if "slot" in told else None
    ascend = name == "LEVEL_UP" and not who.can_level_now
    skill = seen.skills[told["slot"]] if name == "SKILL_UP" else None
    gain = 0.0 if not who else who.delta_win_skill if name == "SKILL_UP" else who.delta_win_level
    # The model farms embers for a hard battle even if there are plenty, because nobody it could raise has levels left
    short = {"FARM_EMBER": state.has_ember_shortage, "FARM_QP": state.has_qp_shortage, "FARM_MAT": state.has_mat_shortage and bool(seen.classes)}
    return GrowthStep(
        action=name, action_id=action, servant=who and who.servant_id, level=who and who.level, ascend=ascend, win=state.current_win_rate,
        strength=state.current_strength, gain=gain,
        helps=gain >= MIN_GAIN if who else short.get(name, True),
        classes=seen.classes if name == "FARM_MAT" else (), skill=skill)
