"""Stage 2 automatic deck builder: finds the best 6-servant formation and Craft Essences for a quest.

Every candidate deck is played by the battle model in the simulator, so the ranking says how well *our* policy
clears the quest with it, not how good the deck is on paper. Party cost only counts with a CostLimit, and support servants
are not modelled.

    python deck_builder.py --dump-roster-template my_roster.json      # then list your own servants and CEs in it
    python deck_builder.py --roster my_roster.json --quest data/quest_shinjuku_moriarty.json
    python deck_builder.py --roster my_roster.json --quest camelot_gawain   # a boss of simulator/story_quests.py
    python deck_builder.py --roster-size 15 --budget 25               # a random box instead
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

import numpy as np

from advisor import PolicyRunner, _enemy, resolve_default_model
from env.fgo_sim_env import NUM_ENEMY_SLOTS, FGOSimEnv
from lookahead import plan_turn_with_lookahead
from servant_lookup import find_servant
from simulator import (
    CRAFT_ESSENCES, SERVANT_POOL, Effect, EffectType as E, Enemy, Servant, TargetType as T, equip_ce, load_preset, load_quest,
)
from simulator import formulas as F
from simulator.models import CARD_BUFF
from simulator.quests import load_quest_rules
from simulator.servant_pool import _PRESETS, STORY_FORMS, parse_servant

DATA_PATH = Path(__file__).with_name("data") / "atlas_servants_na.json"
V2_MODEL = "models/fgo_sim_ppo_v2_best.onnx"
MYSTIC_CODE = "combat_uniform"
DECK_SIZE = 6
FRONT_SIZE = 3
FINALISTS = 3
FINAL_SEED_OFFSET = 1_000_000  # finals use battles the search has never seen, or lucky decks would keep their luck

# Score of one battle. A win is worth 100 to 140, a loss at most 20.
WIN_POINTS = 100.0
SPEED_POINTS = 20.0  # x waves / turns
PERFECT_POINTS = 10.0  # N waves in N turns
SURVIVOR_POINTS = 10.0  # x share of the deck still alive
LOSS_POINTS = 20.0  # x share of the quest's enemy HP removed; gives the search a slope while nothing wins yet

FAST_TURNS = 3  # a clear within this many turns counts for three_turn_rate
FAST_LOOKAHEAD_CANDIDATES = 4  # turns the planner compares when it plays whole battles

# recommend_support
SUPPORT_SLOT = 2
MAX_SUPPORT_EVALS = 20
META_SUPPORTS = ("Altria Caster", "Koyanskaya of Light", "Oberon", "Scáthach-Skadi", "Scáthach-Skadi (Ruler)",
                 "Zhuge Liang (Lord El-Melloi II)", "Lady Avalon", "Merlin")
SUPPORT_GROWTH = {"np_level": "np_level", "skill_levels": "skill_levels", "append2": "append2_level",
                  "append5": "append5_level"}  # keys of a servant spec -> arguments of parse_servant
RANKUP_KEYS = {"strengthened_skills", "strengthened_np"}  # called the same in rosters, servant specs and parse_servant
SUPPORT_SPEC_KEYS = {"name", "ce", *SUPPORT_GROWTH, *RANKUP_KEYS}
FARMING_WAVE_HP, FARMING_ATK = (25_000, 45_000, 80_000), 6_000  # HP of a whole wave, split among three enemies


@dataclass(frozen=True)
class RosterEntry:
    servant: Servant  # growth included, no CE
    key: str  # anything servant_lookup.find_servant takes; the same key twice is a second copy of one servant
    # Which Rank Up Quests and Interludes `servant` was built with: one flag per skill, and one for the NP. None = all done.
    # They only say what is in `servant` already; load_roster and parse_servant are what applies them.
    strengthened_skills: tuple[bool, bool, bool] | None = None
    strengthened_np: bool | None = None


@dataclass
class DeckCandidate:
    party: list[Servant]  # front line (3), then reserve (3); without CEs
    ce_keys: list[str | None]
    keys: list[str] = field(default_factory=list)  # roster keys, needed to export the deck

    def equipped(self) -> list[Servant]:
        return [equip_ce(s, ce) if ce else s for s, ce in zip(self.party, self.ce_keys, strict=True)]


@dataclass(frozen=True)
class CostLimit:
    """The highest party cost of an account."""
    limit: int
    cost: Callable[[str, str | None], int]  # of a roster key with a craft essence
    support: bool = False  # a friend's servant, who costs nothing, will take the place of one in the front line
    without_last: bool = False  # or the place of the last one in the reserve

    def fits(self, keys: Sequence[str], ces: Sequence[str | None], friend_slot: int | None = None) -> bool:
        costs = [self.cost(key, ce) for key, ce in zip(keys, ces, strict=True)]
        if friend_slot is not None:
            costs.pop(friend_slot)
        elif self.support:  # any of them, so count on the cheapest
            costs.remove(min(costs[:FRONT_SIZE]))
        elif self.without_last:
            costs = costs[: DECK_SIZE - 1]
        return sum(costs) <= self.limit


@dataclass
class DeckEval:
    candidate: DeckCandidate
    win_rate: float  # 0..1
    avg_turns: float  # of the battles won; inf without a win
    avg_survivors: float  # of all battles
    score: float
    episodes: int
    avg_progress: float = 0.0  # share of the quest's enemy HP removed, 0..1
    three_turn_rate: float = 0.0  # battles won within FAST_TURNS turns, 0..1


def default_model() -> str:
    return V2_MODEL if Path(V2_MODEL).exists() else resolve_default_model(None)


# --- Roster -----------------------------------------------------------------------------------------------------

# Arguments of parse_servant
GROWTH_KEYS = {"np_level", "skill_levels", "level_scale", "fou_atk", "fou_hp", "append2_level", "append5_level", *RANKUP_KEYS}
ROSTER_TEMPLATE: dict[str, Any] = {
    "servants": [
        {"name": "arcueid", "np_level": 1, "skill_levels": [10, 10, 10], "level_scale": 1.0, "fou_atk": 1000, "fou_hp": 1000,
         "append2_level": 10, "append5_level": 1},
        {"name": "koyan", "np_level": 1, "skill_levels": [10, 8, 10], "level_scale": 0.9},
        {"name": "waver", "np_level": 1, "skill_levels": [10, 10, 10]},
        {"name": "castoria", "np_level": 1, "skill_levels": [10, 10, 10]},
        {"name": "arash", "np_level": 5, "skill_levels": [4, 4, 10]},
        {"name": "mash", "np_level": 1, "skill_levels": [6, 6, 6], "level_scale": 0.8},
        {"name": "316", "np_level": 1, "skill_levels": [10, 10, 10]},
    ],
    "ce_pool": ["kaleidoscope_mlb", "black_grail_mlb", "golden_sumo", "aerial_drive", "fragment_of_2030_mlb"],
}


@lru_cache(maxsize=1)
def _records() -> list[dict[str, Any]]:
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1024)
def _source(spec: str | int) -> tuple[Callable[..., Servant], int]:
    """(function building the servant from growth arguments, collection number) of what find_servant returns."""
    plain = find_servant(spec)
    for key, record in STORY_FORMS.items():
        if parse_servant(record) == plain:
            return partial(load_preset, key), record["collectionNo"]
    for key, preset in SERVANT_POOL.items():
        if preset == plain:
            return partial(load_preset, key), _PRESETS[key]["collectionNo"]
    for record in _records():
        # Names are not unique (two BBs are Moon Cancers), so the record has to give the very same servant
        if (record["name"], record["className"]) == (plain.name, plain.class_name) and parse_servant(record) == plain:
            return partial(parse_servant, record), record["collectionNo"]
    raise ValueError(f"no growth data for servant {spec!r}")


LOCKED = "_locked_skills"  # written by harness/account_scan.py: numbers (1 to 3) of the skills the servant does not have yet
NEVER_STARS = 10_000  # more critical stars than there can be


def _without_skills(servant: Servant, locked: Any) -> Servant:
    """The servant with these skills never usable. They keep their place, so that skill 3 stays skill 3."""
    if not isinstance(locked, list) or not all(type(n) is int for n in locked):
        raise ValueError(f"{LOCKED} must be a list of skill numbers")
    return replace(servant, skills=tuple(replace(sk, min_stars=NEVER_STARS) if n in locked else sk
                                         for n, sk in enumerate(servant.skills, start=1)))


def rated(servant: Servant) -> Servant:
    """The servant as scores and the party model should see it: what a locked skill would do does not count. In a battle it
    keeps its effects, because that is how the battle models learned to see locked skills."""
    if all(sk.min_stars < NEVER_STARS for sk in servant.skills):
        return servant
    return replace(servant, skills=tuple(replace(sk, effects=()) if sk.min_stars >= NEVER_STARS else sk for sk in servant.skills))


def _rankups(data: dict[str, Any], where: str) -> dict[str, Any]:
    """The RANKUP_KEYS of a servant as arguments of parse_servant and RosterEntry, without the ones left out or null."""
    given = {k: data[k] for k in sorted(RANKUP_KEYS) if data.get(k) is not None}
    if (skills := given.get("strengthened_skills")) is not None:
        if not isinstance(skills, (list, tuple)) or len(skills) != 3 or any(type(done) is not bool for done in skills):
            raise ValueError(f"{where}: strengthened_skills must be three times true or false, one per skill")
        given["strengthened_skills"] = tuple(skills)
    if type(given.get("strengthened_np", True)) is not bool:
        raise ValueError(f"{where}: strengthened_np must be true or false")
    return given


def load_roster(source: str | Path | dict[str, Any]) -> tuple[list[RosterEntry], list[str]]:
    """(servants, CE inventory) of a roster JSON file or its content; ROSTER_TEMPLATE shows the format.

    "name" is anything find_servant takes. Growth left out means NP1, skills 10/10/10, natural max level, no Fous, append
    skills locked (level 0). "strengthened_skills": [true, false, false] and "strengthened_np": false tell which Rank Up
    Quests and Interludes are not done yet; left out or null means done, and so does true where there is no such quest.
    List a servant or CE once per copy. Keys starting with "_" are comments, except LOCKED; other unknown keys are errors, so that a
    typo does not silently leave a servant at the defaults. Raises ValueError.
    """
    def checked(data: Any, known: set[str], where: str) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError(f"{where} must be a JSON object")
        data = {k: v for k, v in data.items() if not k.startswith("_")}
        if unknown := sorted(data.keys() - known):
            raise ValueError(f"{where}: unknown key(s) {', '.join(unknown)}; use {', '.join(sorted(known))}")
        return data

    data = source if isinstance(source, dict) else json.loads(Path(source).read_text(encoding="utf-8-sig"))
    data = checked(data, {"servants", "ce_pool", "version", "updated_at"}, "roster")  # the last two: harness/roster_scanner.py
    servants, ce_pool = data.get("servants"), data.get("ce_pool", [])
    if not isinstance(servants, list) or not servants:
        raise ValueError('roster: "servants" must be a list with at least one servant')
    if not isinstance(ce_pool, list) or not all(isinstance(ce, str) for ce in ce_pool):
        raise ValueError('roster: "ce_pool" must be a list of craft essence keys')
    if unknown_ces := sorted(set(ce_pool) - CRAFT_ESSENCES.keys()):
        raise ValueError(f"unknown craft essence(s): {', '.join(unknown_ces)}; choose from {', '.join(CRAFT_ESSENCES)}")

    roster, keys = [], {}
    for i, item in enumerate(servants, start=1):
        growth = checked(item, GROWTH_KEYS | {"name"}, f"servant {i}")
        name = growth.pop("name", None)
        where = f"servant {i} ({name})"
        if isinstance(name, bool) or not isinstance(name, (str, int)):
            raise ValueError(f'servant {i}: "name" must be a name, nickname or collection number')
        whole = [growth.get("np_level", 1), *(growth.get(k, 0) for k in ("fou_atk", "fou_hp", "append2_level", "append5_level"))]
        levels = growth.get("skill_levels", [])
        if not isinstance(levels, list) or any(type(n) is not int for n in (*whole, *levels)):
            raise ValueError(f"{where}: np_level, fou_atk, fou_hp, append levels and the three skill_levels must be whole numbers")
        if type(growth.get("level_scale", 1.0)) not in (int, float):
            raise ValueError(f"{where}: level_scale must be a number")
        rankups = _rankups(growth, where)
        growth = {k: v for k, v in growth.items() if k not in RANKUP_KEYS} | rankups
        try:
            build, number = _source(name)
            if not number:
                raise ValueError("this form cannot be owned")
            servant = build(**growth)
            if item.get(LOCKED):
                servant = _without_skills(servant, item[LOCKED])
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from exc
        # "waver" and "37" are copies of one servant, and a deck may only hold one of them
        roster.append(RosterEntry(servant, keys.setdefault(number, str(name).strip()), **rankups))
    return roster, list(ce_pool)


def _random_growth(n: int, seed: int) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """`n` different Atlas records, each with random arguments for parse_servant."""
    # Collection number 0 marks entries that players cannot own
    records = list({d["collectionNo"]: d for d in _records()
                    if d["collectionNo"] > 0 and d["className"] in F.CLASS_ATK_MOD and d["noblePhantasms"]}.values())
    if not 1 <= n <= len(records):
        raise ValueError(f"n must be 1 to {len(records)}, not {n}")
    rng = np.random.default_rng(seed)
    return [(records[i], dict(
        np_level=int(rng.integers(1, 6)), skill_levels=[int(lv) for lv in rng.integers(1, 11, size=3)],
        fou_atk=int(rng.integers(0, 101)) * 10, fou_hp=int(rng.integers(0, 101)) * 10,
        level_scale=float(rng.uniform(0.6, 1.0)),
    )) for i in rng.choice(len(records), size=n, replace=False)]


def sample_random_roster(n: int = 15, seed: int = 0) -> list[RosterEntry]:
    """`n` different servants with random growth, like the box of a half-raised account."""
    # Keys are collection numbers because names are not unique (three Medusas)
    return [RosterEntry(parse_servant(d, **growth), str(d["collectionNo"])) for d, growth in _random_growth(n, seed)]


def random_roster_json(n: int = 15, seed: int = 0) -> dict[str, Any]:
    """The servants of sample_random_roster and one of each CE, in the format of load_roster."""
    return {"servants": [{"name": str(d["collectionNo"]), **growth} for d, growth in _random_growth(n, seed)],
            "ce_pool": list(CRAFT_ESSENCES)}


# --- Evaluation -------------------------------------------------------------------------------------------------

def _total_hp(waves: Sequence[Sequence[Enemy]]) -> int:
    return sum(e.max_hp + sum(e.break_bars) for wave in waves for e in wave)


def _progress(env: FGOSimEnv, total_hp: int) -> float:
    eng = env.eng
    if eng.state == "win":
        return 1.0
    left = sum(e.hp + sum(e.break_bars[e.bars_broken:]) for e in eng.enemies) + _total_hp(eng.waves[eng.wave_idx + 1:])
    return min(max(1.0 - left / total_hp, 0.0), 1.0)


def battle_score(win: bool, turns: int, survivors: int, n_waves: int, progress: float) -> float:
    if not win:
        return LOSS_POINTS * progress
    return (WIN_POINTS + SPEED_POINTS * min(n_waves / turns, 1.0) + PERFECT_POINTS * (turns <= n_waves)
            + SURVIVOR_POINTS * survivors / DECK_SIZE)


def evaluate_deck(
    candidate: DeckCandidate, waves: list[list[Enemy]], runner: PolicyRunner, episodes: int = 3, seed: int = 0,
    use_lookahead: bool = False, field_traits: Collection[str] = (), disable_order_change: bool = False,
) -> DeckEval:
    """Play `episodes` battles with seeds seed, seed + 1, ... Decks compared with each other should share them.

    `field_traits` and `disable_order_change` come from quests.load_quest_rules.

    The policy picks every action by itself, or `use_lookahead` plans whole turns, which is stronger but slower.
    """
    if episodes < 1:
        raise ValueError("episodes must be at least 1")
    env = FGOSimEnv(custom_party=candidate.equipped(), custom_waves=waves, mystic_code_key=MYSTIC_CODE,
                    custom_field_traits=field_traits, disable_order_change=disable_order_change,
                    rich_obs=runner.rich_obs)
    total_hp = _total_hp(waves)
    scores, turns, survivors, progress = [], [], [], []
    for i in range(episodes):
        obs, info = env.reset(seed=seed + i)
        done = False
        while not done:
            if use_lookahead:
                turn = plan_turn_with_lookahead(env, runner, num_candidates=FAST_LOOKAHEAD_CANDIDATES, seed=seed + i)
            else:
                turn = [int(np.argmax(runner.action_probs(obs, info["action_mask"])))]
            for action in turn:
                if done or not info["action_mask"][action]:
                    break  # a skill effect went differently than planned: plan the rest of the turn again
                obs, _, terminated, truncated, info = env.step(action)
                done = terminated or truncated
        progress.append(_progress(env, total_hp))
        survivors.append(info["allies_alive"])
        if info["win"]:
            turns.append(info["turn"])
        scores.append(battle_score(info["win"], info["turn"], info["allies_alive"], len(waves), progress[-1]))
    return DeckEval(
        candidate, win_rate=len(turns) / episodes, avg_turns=float(np.mean(turns)) if turns else math.inf,
        avg_survivors=float(np.mean(survivors)), score=float(np.mean(scores)), episodes=episodes,
        avg_progress=float(np.mean(progress)), three_turn_rate=sum(t <= FAST_TURNS for t in turns) / episodes,
    )


# --- Stage 1: heuristics ----------------------------------------------------------------------------------------

_SUPPORT_REACH = {T.ONE_ALLY: 1.0, T.OTHER_ALLIES: 1.3, T.NOT_ONE_ALLY: 1.0, T.ALL_ALLIES: 1.5,
                  T.ONE_ENEMY: 0.8, T.ALL_ENEMIES: 1.0}
# Worth of an effect given to others: per point of its value ...
_SUPPORT_VALUE = {
    E.NP_CHARGE: 1 / 25, E.NP_REGEN: 1 / 25, E.ATK_UP: 3.0, E.BUSTER_UP: 2.5, E.ARTS_UP: 2.5, E.QUICK_UP: 2.5,
    E.NP_DMG_UP: 2.5, E.POWER_UP: 1.5, E.CRIT_DMG_UP: 1.0, E.NP_GAIN_UP: 1.5, E.DEF_UP: 1.5, E.COOLDOWN_DOWN: 0.7,
    E.HEAL: 1 / 8000, E.DEF_DOWN: 3.0, E.ATK_DOWN: 1.5, E.CHARGE_DOWN: 0.5,
}
# ... or a fixed amount for effects that are simply on
_SUPPORT_FLAT = {E.INVULN: 0.8, E.EVADE: 0.8, E.SPECIAL_INVULN: 0.8, E.GUTS: 0.5, E.STUN: 0.5, E.CHARM: 0.5}


def _support_worth(effects: Sequence[Effect]) -> float:
    return sum((_SUPPORT_VALUE.get(e.effect_type, 0) * e.value + _SUPPORT_FLAT.get(e.effect_type, 0))
               * _SUPPORT_REACH.get(e.target, 0) * min(e.probability, 1.0) for e in effects)


def _support_score(s: Servant) -> float:
    np_ = s.noble_phantasm
    return sum(_support_worth(sk.effects) for sk in rated(s).skills) + 0.5 * _support_worth(np_.pre_effects + np_.effects)


def _own_total(s: Servant, effect_type: E) -> float:
    """What the servant's skills can put on itself."""
    return sum(e.value * min(e.probability, 1.0) for sk in rated(s).skills for e in sk.effects
               if e.effect_type is effect_type and e.target in (T.SELF, T.ONE_ALLY, T.ALL_ALLIES))


def _dps_score(s: Servant, waves: Sequence[Sequence[Enemy]]) -> float:
    """Average share of a wave removed by one NP and a few cards, plus a little for staying alive."""
    np_, score = s.noble_phantasm, 0.0
    card_mod = _own_total(s, CARD_BUFF[np_.card_type])
    atk_mod, np_mod = _own_total(s, E.ATK_UP), _own_total(s, E.NP_DMG_UP)
    ready = 0.5 + 0.5 * min(_own_total(s, E.NP_CHARGE) / 100, 1.0)
    for wave in waves:
        wave_hp = _total_hp([wave])
        np_hits, card_hits, threat = [], [], 0.0
        for e in wave:
            match = dict(atk_class=s.class_name, def_class=e.class_name, atk_attr=s.attribute, def_attr=e.attribute)
            damage = F.np_damage(
                s.atk, np_.card_type, np_.damage_mult, card_mod=card_mod, atk_mod=atk_mod, np_dmg_mod=np_mod,
                special_mult=np_.special_mult if e.matches(np_.special_traits) else 1.0, **match)
            np_hits.append(min(damage, e.max_hp))  # damage does not carry over to the next enemy or break bar
            card_hits.append(sum(F.card_damage(s.atk, c, 2, atk_mod=atk_mod / 2, **match) for c in s.deck))
            threat += F.class_advantage(e.class_name, s.class_name) / len(wave)
        np_total = sum(np_hits) if np_.is_aoe else max(np_hits)
        score += ready * np_total / wave_hp + min(max(card_hits) / wave_hp, 1.0) + 0.15 * s.max_hp / 12000 / threat
    return score / len(waves)


def _ce_fit(s: Servant, ce_key: str, dps: bool, burst: bool) -> float:
    """How well a CE suits a role. `burst` prefers raw NP damage to a filled gauge."""
    ce = CRAFT_ESSENCES[ce_key]
    totals = Counter()
    for e in ce.effects:
        totals[e.effect_type] += e.value
    if not dps:
        return (ce.starting_np / 200 + ce.hp / 3000 + totals[E.NP_REGEN] / 10 + totals[E.STAR_REGEN] / 20
                - totals[E.HP_DRAIN] / 500)
    missing = max(100 - _own_total(s, E.NP_CHARGE), 0)
    gauge = min(ce.starting_np, missing) + 0.3 * min(max(ce.starting_np - missing, 0), 100)
    strength = totals[E.NP_DMG_UP] + totals[E.ATK_UP] + totals[E.BUSTER_UP]
    return gauge / 100 * (0.3 if burst else 3.0) + 1.5 * strength + ce.atk / 4000 + totals[E.NP_REGEN] / 50


# A deck while searching: roster indices and CE keys, both in formation order
Genome = tuple[tuple[int, ...], tuple[str | None, ...]]


def _assign_ces(members: Sequence[int], dps: Sequence[int], roster: Sequence[RosterEntry], ce_pool: Sequence[str],
                burst: bool = False) -> tuple[str | None, ...]:
    """Best fitting CE for each servant; damage dealers choose first, in the order of `dps`."""
    left, given = list(ce_pool), {}
    for i in (*(i for i in dps if i in members), *(i for i in members if i not in dps)):
        if left:
            given[i] = max(left, key=lambda ce: _ce_fit(roster[i].servant, ce, i in dps, burst))
            left.remove(given[i])
    return tuple(given.get(i) for i in members)


def _seed_members(roster: Sequence[RosterEntry], dps_scores: Sequence[float], support_scores: Sequence[float],
                  ) -> list[tuple[list[int], list[int]]]:
    """(party in formation order, its damage dealers) of a few plans that usually work. Everybody only once."""
    def ranked(scores: Sequence[float]) -> list[int]:
        order, keys = [], set()
        for i in sorted(range(len(roster)), key=lambda i: -scores[i]):
            if roster[i].key not in keys:  # of two copies only the better one is used
                keys.add(roster[i].key)
                order.append(i)
        return order

    dps, support = ranked(dps_scores), ranked(support_scores)
    aoe = [i for i in dps if roster[i].servant.noble_phantasm.is_aoe]
    single = [i for i in dps if not roster[i].servant.noble_phantasm.is_aoe]
    # Wanted servants, most important first, and how many of the front line are damage dealers
    plans = [(dps[:1], support), (dps[:2], support), (dps[:3], support), (dps[1:2], support),
             ([*aoe[:1], *single[:1]], support), (dps[:3], dps)]
    parties = []
    for carries, helpers in plans:
        members, keys = [], set()

        def add(candidates: Sequence[int], limit: int) -> None:
            for i in candidates:
                if len(members) >= limit:
                    return
                if roster[i].key not in keys:
                    keys.add(roster[i].key)
                    members.append(i)

        add(carries, FRONT_SIZE)
        add(helpers, FRONT_SIZE)
        add(dps, DECK_SIZE - 1)  # the reserve replaces fallen damage dealers ...
        add(helpers, DECK_SIZE)  # ... and holds one more helper for Order Change
        parties.append((members, [*carries, *(i for i in members[FRONT_SIZE:DECK_SIZE - 1] if i not in carries)]))
    return parties


def _seed_genomes(roster: Sequence[RosterEntry], ce_pool: Sequence[str], dps_scores: Sequence[float],
                  support_scores: Sequence[float]) -> list[Genome]:
    return _equipped_genomes(_seed_members(roster, dps_scores, support_scores), roster, ce_pool)


def _equipped_genomes(parties: Sequence[tuple[list[int], list[int]]], roster: Sequence[RosterEntry], ce_pool: Sequence[str]) -> list[Genome]:
    genomes = [(tuple(members), _assign_ces(members, fighters, roster, ce_pool, burst))
               for members, fighters in parties for burst in (False, True)]
    # All plans with NP-charging CEs come before their burst versions, so that a small budget sees every plan
    return list(dict.fromkeys(genomes[0::2] + genomes[1::2]))


def friend_genomes(roster: Sequence[RosterEntry], ce_pool: Sequence[str], dps_scores: Sequence[float], support_scores: Sequence[float],
                   limit: CostLimit | None = None) -> list[Genome]:
    """Good parties for a battle with a friend's servant in the front line. They have only the own ones here: two for the front
    line, then the reserve."""
    # Everybody of the front line gives way to the friend once, and goes to the end if a small account leaves room there
    parties = [([m for i, m in enumerate(members) if i != slot] + [members[slot]] * (len(members) < DECK_SIZE), fighters)
               for members, fighters in _seed_members(roster, dps_scores, support_scores) for slot in range(min(FRONT_SIZE, len(members)))]
    genomes = _equipped_genomes(parties, roster, ce_pool)
    if limit:
        genomes = list(dict.fromkeys(g for genome in genomes if (g := _affordable(genome, roster, limit, FRONT_SIZE - 1))))
    return genomes


def _affordable(genome: Genome, roster: Sequence[RosterEntry], limit: CostLimit, front_size: int = FRONT_SIZE) -> Genome | None:
    """The deck with as few changes as it takes to fit the cost: from the last slot on, first cheap servants and no craft
    essences in the reserve, then the same in the front line. None if even that costs too much."""
    members, ces = list(genome[0]), list(genome[1])

    def fits() -> bool:
        return limit.fits([roster[i].key for i in members], ces)

    def cheapest(slot: int) -> int:
        used = {roster[m].key for i, m in enumerate(members) if i != slot}
        return min((i for i, r in enumerate(roster) if r.key not in used), key=lambda i: limit.cost(roster[i].key, None))

    everywhere = range(len(members))
    reserve, front = everywhere[:front_size - 1:-1], everywhere[:front_size][::-1]
    for slots in (reserve, front):
        for slot in slots:
            if fits():
                return tuple(members), tuple(ces)
            ces[slot] = None
        for slot in slots:
            if fits():
                return tuple(members), tuple(ces)
            members[slot] = cheapest(slot)
    return (tuple(members), tuple(ces)) if fits() else None


# --- Stage 2: local mutation ------------------------------------------------------------------------------------

def _mutate(genome: Genome, roster: Sequence[RosterEntry], ce_pool: Sequence[str], weights: np.ndarray,
            rng: np.random.Generator) -> Genome:
    members, ces = list(genome[0]), list(genome[1])
    roll = rng.random()
    if roll < 0.25:  # front line <-> reserve; the CE stays with its servant
        a, b = int(rng.integers(FRONT_SIZE)), int(rng.integers(FRONT_SIZE, DECK_SIZE))
        members[a], members[b] = members[b], members[a]
        ces[a], ces[b] = ces[b], ces[a]
    elif roll < 0.65:  # another servant takes over a slot and its CE
        slot = int(rng.integers(DECK_SIZE))
        used = {roster[m].key for i, m in enumerate(members) if i != slot}
        bench = [i for i, r in enumerate(roster) if i != members[slot] and r.key not in used]
        if bench:
            p = weights[bench]
            members[slot] = int(rng.choice(bench, p=p / p.sum()))
    else:  # an unused CE, or one from another slot
        slot = int(rng.integers(DECK_SIZE))
        spare = list((Counter(ce_pool) - Counter(c for c in ces if c)).elements())
        if spare and rng.random() < 0.6:
            ces[slot] = spare[int(rng.integers(len(spare)))]
        else:
            other = int(rng.integers(DECK_SIZE))
            ces[slot], ces[other] = ces[other], ces[slot]
    return tuple(members), tuple(ces)


def _to_candidate(genome: Genome, roster: Sequence[RosterEntry]) -> DeckCandidate:
    return DeckCandidate([roster[i].servant for i in genome[0]], list(genome[1]), [roster[i].key for i in genome[0]])


def _check_inputs(roster: Sequence[RosterEntry], ce_pool: Sequence[str]) -> None:
    if len({r.key for r in roster}) < DECK_SIZE:
        raise ValueError(f"the roster needs at least {DECK_SIZE} different servants")
    if unknown := sorted(set(ce_pool) - CRAFT_ESSENCES.keys()):
        raise ValueError(f"unknown craft essence(s): {', '.join(unknown)}")


def random_deck(roster: Sequence[RosterEntry], ce_pool: Sequence[str], rng: np.random.Generator) -> DeckCandidate:
    """Six random servants with random CEs from the inventory: the baseline a search has to beat."""
    _check_inputs(roster, ce_pool)
    members, keys = [], set()
    for i in rng.permutation(len(roster)):
        if roster[i].key not in keys and len(members) < DECK_SIZE:
            keys.add(roster[i].key)
            members.append(int(i))
    ces = [ce_pool[i] for i in rng.permutation(len(ce_pool))[:DECK_SIZE]]
    return _to_candidate((tuple(members), (*ces, *[None] * (DECK_SIZE - len(ces)))), roster)


def search_best_deck(
    roster: Sequence[RosterEntry], ce_pool: Sequence[str], waves: list[list[Enemy]], runner: PolicyRunner,
    budget: int = 40, eval_episodes: int = 3, seed: int = 0, final_episodes: int = 6,
    cost_limit: CostLimit | None = None, **rules: Any,
) -> list[DeckEval]:
    """The best decks found (at most three), best first.

    `ce_pool` is the inventory: every entry is one copy. `budget` counts the decks tried, each over `eval_episodes`
    battles that are the same for all of them. The three best then play `final_episodes` new battles, and the
    returned numbers come from those alone. `rules` of the quest, from quests.load_quest_rules, go to evaluate_deck.
    With a `cost_limit`, only decks that fit it are tried.
    """
    _check_inputs(roster, ce_pool)
    if budget < 1:
        raise ValueError("budget must be at least 1")
    rng = np.random.default_rng(seed)
    dps_scores = np.array([_dps_score(r.servant, waves) for r in roster])
    support_scores = np.array([_support_score(r.servant) for r in roster])
    # Substitutes: good ones more often, but everybody has a chance
    weights = 0.2 + dps_scores / max(dps_scores.max(), 1e-9) + support_scores / max(support_scores.max(), 1e-9)

    found: dict[Genome, DeckEval] = {}

    def try_deck(genome: Genome) -> None:
        found[genome] = evaluate_deck(_to_candidate(genome, roster), waves, runner, eval_episodes, seed, **rules)

    def ranking() -> list[Genome]:
        return sorted(found, key=lambda g: -found[g].score)

    seeds = _seed_genomes(roster, ce_pool, dps_scores, support_scores)
    if cost_limit:
        seeds = list(dict.fromkeys(g for genome in seeds if (g := _affordable(genome, roster, cost_limit))))
        if not seeds:
            raise ValueError(f"no deck of this roster fits the cost of {cost_limit.limit}")
    for genome in seeds[:max(budget // 2, 1)]:
        try_deck(genome)

    while len(found) < budget:
        ranked = ranking()
        for _ in range(1000 if cost_limit else 100):  # most changes may cost too much
            child = ranked[min(int(rng.geometric(0.35)) - 1, len(ranked) - 1)]
            for _ in range(1 + (rng.random() < 0.35)):
                child = _mutate(child, roster, ce_pool, weights, rng)
            if child not in found and (not cost_limit or cost_limit.fits([roster[i].key for i in child[0]], child[1])):
                try_deck(child)
                break
        else:
            break  # a tiny roster has nothing new to offer

    finals = [evaluate_deck(found[g].candidate, waves, runner, final_episodes, seed + FINAL_SEED_OFFSET, **rules)
              for g in ranking()[:FINALISTS]]
    return sorted(finals, key=lambda e: -e.score)


# --- Friend support ---------------------------------------------------------------------------------------------

def _support_member(spec: Any, where: str) -> tuple[Servant, str | None]:
    """(servant without CE, CE key) of a name, nickname, collection number or {"name": ..., "ce": ..., ...}."""
    # null is what a client sends for something it does not know
    data = {k: v for k, v in spec.items() if v is not None} if isinstance(spec, dict) else {"name": spec}
    if unknown := sorted(map(str, data.keys() - SUPPORT_SPEC_KEYS)):
        raise ValueError(f"{where}: unknown key(s) {', '.join(unknown)}; use {', '.join(sorted(SUPPORT_SPEC_KEYS))}")
    name, ce, levels = data.get("name"), data.get("ce") or None, data.get("skill_levels", [])
    if isinstance(name, bool) or not isinstance(name, (str, int)):
        raise ValueError(f"{where}: needs a name, nickname or collection number")
    where = f"{where} ({name})"
    whole = [data.get(k, 1) for k in ("np_level", "append2", "append5")]
    if not isinstance(levels, list) or any(type(n) is not int for n in (*whole, *levels)):
        raise ValueError(f"{where}: np_level, append2, append5 and the three skill_levels must be whole numbers")
    if ce and (not isinstance(ce, str) or ce not in CRAFT_ESSENCES):
        raise ValueError(f"{where}: unknown craft essence {ce!r}; choose from {', '.join(CRAFT_ESSENCES)}")
    growth = {arg: data[key] for key, arg in SUPPORT_GROWTH.items() if key in data} | _rankups(data, where)
    try:
        return _source(name)[0](**growth), ce
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc


def _support_waves(specs: Any, warnings: list[str]) -> list[list[Enemy]]:
    """Enemies of `quest_waves`: Enemy objects or dicts in the format of the bridge's "remaining_waves"."""
    if not specs:
        return [[Enemy(name=f"Enemy{i}", class_name="shielder", max_hp=hp // NUM_ENEMY_SLOTS, atk=FARMING_ATK)
                 for i in range(NUM_ENEMY_SLOTS)] for hp in FARMING_WAVE_HP]
    if not isinstance(specs, (list, tuple)):
        raise ValueError("quest_waves must be a list of waves")
    waves = []
    for w, wave in enumerate(specs):
        if not isinstance(wave, (list, tuple)) or not 1 <= len(wave) <= NUM_ENEMY_SLOTS:
            raise ValueError(f"quest_waves[{w}] must be a list of 1 to {NUM_ENEMY_SLOTS} enemies")
        waves.append([])
        for i, spec in enumerate(wave):
            where = f"quest_waves[{w}][{i}]"
            if not isinstance(spec, Enemy):
                if not isinstance(spec, dict):
                    raise ValueError(f"{where} must be an object")
                spec = {"name": f"Enemy{i}"} | {k: v for k, v in spec.items() if v is not None}
                if str(spec.get("class_name")) not in F.CLASS_ATK_MOD:
                    warnings.append(f"{where}.class_name {spec.get('class_name')!r} unsupported; fallback to 'shielder'")
                    spec["class_name"] = "shielder"
                try:
                    spec = _enemy(spec)
                except KeyError:
                    raise ValueError(f"{where} needs max_hp") from None
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError(f"{where}: {exc}") from exc
            if spec.max_hp <= 0:
                raise ValueError(f"{where}.max_hp must be above 0")
            waves[-1].append(spec)
    return waves


def _support_reason(servant: Servant, result: DeckEval) -> str:
    n = result.episodes
    text = f"won {round(result.win_rate * n)}/{n}, {round(result.three_turn_rate * n)}/{n} within {FAST_TURNS} turns"
    text += (f", {result.avg_turns:.1f} turns on average" if result.win_rate
             else f", {result.avg_progress:.0%} of the enemy HP removed")
    worth = Counter()
    for effect in (e for skill in rated(servant).skills for e in skill.effects):
        if effect.target in (T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES, T.NOT_ONE_ALLY):
            worth[effect.effect_type] += _support_worth([effect])
    gives = [kind.value for kind, value in worth.most_common(3) if value > 0]
    return f"{text}; gives {', '.join(gives)}" if gives else text


@lru_cache(maxsize=1)
def _support_runner(model: str) -> PolicyRunner:
    return PolicyRunner(model)


def recommend_support(
    my_servants: Sequence[Any], candidates: Sequence[Any] | None = None, quest_waves: Sequence[Any] | None = None,
    policy_runner: PolicyRunner | None = None, n_eval: int = 2, use_lookahead: bool = False, seed: int = 0,
    support_slot: int = SUPPORT_SLOT, warnings: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Friend supports for a party, best first, by (win rate, 3-turn clear rate, fewest turns, enemy HP removed).

    A servant is anything find_servant takes, or a dict with "name" and optionally "ce", "np_level", "skill_levels",
    "append2" and "append5". `my_servants` is the party in formation order without the support, who joins at
    `support_slot` (0 to 2, so always in the front line) and moves the others back; a full party of six gives up the
    servant in that slot. `quest_waves` has the format of the bridge's "remaining_waves"; without it a 3-wave farming
    quest is played.

    Every candidate plays the same `n_eval` battles. The policy alone seldom finds 3-turn loops, so `use_lookahead`
    tells supports apart much better, at about ten times the time. "score" is the average battle_score, for information:
    it also counts survivors and does not decide the rank. "avg_turns" is None without a win.

    Candidates that cannot be used are left out and named in `warnings`. Raises ValueError for other bad input and if
    no candidate is left.
    """
    warnings = [] if warnings is None else warnings
    if not isinstance(my_servants, (list, tuple)) or not 1 <= len(my_servants) <= DECK_SIZE:
        raise ValueError(f"my_servants must be a list of 1 to {DECK_SIZE} servants")
    if candidates is not None and not isinstance(candidates, (list, tuple)):
        raise ValueError("candidates must be a list of servants")
    if type(n_eval) is not int or not 1 <= n_eval <= MAX_SUPPORT_EVALS:
        raise ValueError(f"n_eval must be a whole number from 1 to {MAX_SUPPORT_EVALS}")
    if type(support_slot) is not int or not 0 <= support_slot < FRONT_SIZE:
        raise ValueError(f"support_slot must be 0 to {FRONT_SIZE - 1}")
    waves = _support_waves(quest_waves, warnings)
    party = [_support_member(spec, f"my_servants[{i}]") for i, spec in enumerate(my_servants)]
    if len(party) == DECK_SIZE:
        del party[support_slot]

    supports: list[tuple[Any, tuple[Servant, str | None]]] = []
    skipped = []
    for i, spec in enumerate(candidates or META_SUPPORTS):
        try:
            member = _support_member(spec, f"candidates[{i}]")
        except ValueError as exc:
            skipped.append(f"{exc}; skipped")
            continue
        if all(member != known for _, known in supports):  # "koyan" and "Koyanskaya of Light" are one candidate
            supports.append((spec, member))
    warnings += skipped
    if not supports:
        raise ValueError(f"no usable support candidate: {'; '.join(skipped)}")

    runner = policy_runner or _support_runner(resolve_default_model(None))
    results = []
    for spec, member in supports:
        servants, ces = zip(*party[:support_slot], member, *party[support_slot:])
        deck = DeckCandidate(list(servants), list(ces))
        results.append((spec, member[0], evaluate_deck(deck, waves, runner, n_eval, seed, use_lookahead)))
    results.sort(key=lambda r: (-r[2].win_rate, -r[2].three_turn_rate, r[2].avg_turns, -r[2].avg_progress))
    return [{
        "rank": rank,
        "name": servant.name,
        "class_name": servant.class_name,
        "candidate": spec,  # as it was asked for, so that the caller can find it again
        "win_rate": ev.win_rate,
        "three_turn_rate": ev.three_turn_rate,
        "avg_turns": round(ev.avg_turns, 2) if ev.win_rate else None,
        "avg_damage_ratio": round(ev.avg_progress, 4),
        "score": round(ev.score, 2),
        "reason": _support_reason(servant, ev),
    } for rank, (spec, servant, ev) in enumerate(results, start=1)]


# --- Export and CLI ---------------------------------------------------------------------------------------------

def to_harness_config(result: DeckEval, waves: Sequence[Sequence[Enemy]], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """The deck as harness_config.json content. `base` is an existing config whose other settings are kept.

    The harness has no CE setting, so CEs go into a "_" key, which it ignores: equip them in the game by hand.
    """
    deck = result.candidate
    if len(deck.keys) != len(deck.party):
        raise ValueError("this deck has no roster keys to export")
    config = {k: v for k, v in (base or {}).items() if k not in ("choice_skills", "quest")}  # not this one's enemies
    if choices := {k: v for k, v in (base or {}).get("choice_skills", {}).items() if k in deck.keys}:
        config["choice_skills"] = choices  # the harness rejects entries for servants outside the party
    return config | {
        "party": list(deck.keys),
        "np_levels": [s.np_level for s in deck.party],
        "skill_levels": [list(s.skill_levels) for s in deck.party],
        "mystic_code": MYSTIC_CODE,
        "waves": [[{"name": e.name, "class_name": e.class_name, "max_hp": e.max_hp, "charge_max": e.charge_max,
                    "break_bars": list(e.break_bars), "np_aoe": e.np_aoe} for e in wave] for wave in waves],
        "_deck_builder": {
            "party": [{"name": s.name, "class_name": s.class_name, "craft_essence": ce}
                      for s, ce in zip(deck.party, deck.ce_keys, strict=True)],
            "win_rate": result.win_rate,
            "avg_turns": result.avg_turns if result.win_rate else None,
            "episodes": result.episodes,
        },
    }


def _print_result(rank: int, result: DeckEval) -> None:
    turns = f"평균 {result.avg_turns:.1f}턴 클리어" if result.win_rate else "클리어 없음"
    print(f"\n#{rank} 예상 승률 {result.win_rate * 100:.0f}% ({result.episodes}판) | {turns} | "
          f"생존 {result.avg_survivors:.1f}명 | 적 HP {result.avg_progress * 100:.0f}% 제거 | 점수 {result.score:.1f}")
    deck = result.candidate
    for i, (s, ce, key) in enumerate(zip(deck.party, deck.ce_keys, deck.keys, strict=True)):
        print(f"  {'전열' if i < FRONT_SIZE else '후열'} {i % FRONT_SIZE + 1}. {s.name} ({s.class_name}, {f'No.{key}' if key.isdigit() else key}) "
              f"NP{s.np_level} 스킬 {'/'.join(map(str, s.skill_levels))} ATK {s.atk:,} HP {s.max_hp:,} "
              f"| 예장: {CRAFT_ESSENCES[ce].name if ce else '없음'}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGO automatic deck builder")
    parser.add_argument("--quest", default="data/quest_shinjuku_moriarty.json", help="Atlas Academy quest phase JSON, or a story quest key such as camelot_gawain")
    parser.add_argument("--roster", default=None, metavar="JSON", help="Your own servants and CEs (default: a random box)")
    parser.add_argument("--dump-roster-template", default=None, metavar="JSON",
                        help="Write an example file for --roster and exit")
    parser.add_argument("--roster-size", type=int, default=15, help="Servants in the random box; unused with --roster")
    parser.add_argument("--ces", default=None,
                        help="Comma-separated CE inventory, repeat a key for more copies "
                             "(default: ce_pool of --roster, or one of each)")
    parser.add_argument("--budget", type=int, default=40, help="Number of decks to try")
    parser.add_argument("--eval-episodes", type=int, default=3, help="Battles per deck while searching")
    parser.add_argument("--final-episodes", type=int, default=6, help="Battles per finalist")
    parser.add_argument("--model", default=None, help=f"Battle model (default: {V2_MODEL} if present)")
    parser.add_argument("--seed", type=int, default=0, help="Seed of the random box and the search")
    parser.add_argument("--out", default=None,
                        help="Write the best deck as harness config; other settings of an existing file are kept")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names such as "Mélusine" on a Korean console
    if args.dump_roster_template:
        try:
            with open(args.dump_roster_template, "x", encoding="utf-8") as f:  # never over somebody's real roster
                servants = ",\n".join("    " + json.dumps(s, ensure_ascii=False) for s in ROSTER_TEMPLATE["servants"])
                f.write(f'{{\n  "servants": [\n{servants}\n  ],\n  "ce_pool": {json.dumps(ROSTER_TEMPLATE["ce_pool"])}\n}}\n')
        except OSError as exc:
            sys.exit(f"[오류] 템플릿을 저장할 수 없습니다: {exc}")
        print(f"[저장] {args.dump_roster_template} (보유 서번트와 예장으로 고친 뒤 --roster 로 지정하세요)")
        return
    out = Path(args.out) if args.out else None
    base = json.loads(out.read_text(encoding="utf-8-sig")) if out and out.exists() else None  # fail before the search
    waves, rules = load_quest(args.quest), load_quest_rules(args.quest)
    if args.roster:
        try:
            from orchestrator import load_account  # imports this module; also knows "level", "append2" and "ces"

            account, ce_pool = load_account(args.roster)
            roster = [owned.entry for owned in account]
        except (OSError, ValueError) as exc:
            sys.exit(f"[오류] 로스터를 읽을 수 없습니다: {args.roster}: {exc}")
    else:
        roster, ce_pool = sample_random_roster(args.roster_size, args.seed), list(CRAFT_ESSENCES)
    if args.ces is not None:
        ce_pool = [c.strip() for c in args.ces.split(",") if c.strip()]
    model = args.model or default_model()
    runner = PolicyRunner(model)

    print(f"[퀘스트] {args.quest} ({len(waves)} 웨이브, 총 적 HP {_total_hp(waves):,})")
    print(f"[탐색] 보유 서번트 {len(roster)}기, 예장 {len(ce_pool)}장, 후보 {args.budget}덱, 모델 {model}")
    start = time.perf_counter()
    results = search_best_deck(roster, ce_pool, waves, runner, budget=args.budget, eval_episodes=args.eval_episodes,
                               seed=args.seed, final_episodes=args.final_episodes, **rules)
    print(f"[완료] {time.perf_counter() - start:.1f}초")
    for rank, result in enumerate(results, start=1):
        _print_result(rank, result)
    if out:
        out.write_text(json.dumps(to_harness_config(results[0], waves, base), ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"\n[저장] {out} (예장은 게임에서 직접 장착해야 합니다)")


if __name__ == "__main__":
    main()
