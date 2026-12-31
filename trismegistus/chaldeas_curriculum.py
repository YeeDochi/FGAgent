"""Trismegistus v3 Curriculum Environment backed directly by Rust Chaldeas (`chaldeas` + `laplace.battles`).

Removes dependency on the legacy Sheba scorer (`deck_net.onnx`) by evaluating `Fight` actions
with real Rust Chaldeas battle rollouts using pluggable `party_fn` and `battle_fn`.

The battles of an episode follow each other as in the main story, and `upcoming` shows those that come after the present one:
whom to raise depends on them, not only on the battle at hand.

Supports progressive curriculum stages (see `docs/TRISMEGISTUS_V3_CURRICULUM.md`):
  - Stage 0 (`instant_raise`):  Abundant embers/QP/mats, 1 battle; {Fight, RaiseLevel, Ascend, RaiseSkill}
  - Stage 1 (`resource_bottleneck`): short of embers, QP or materials; adds {Farm, Collect}
  - Stage 2 (`campaign_ahead`): 3-8 consecutive story battles + `ahead` proactive prep mode

What is allowed when follows docs/HARNESS_MODEL_CONTRACT.md: before a defeat only what is in stock may be used, unless it is
`ahead`. After one, the daily quests may be farmed too, and with `ahead` also the free quests of the finished chapters.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from laplace import accounts
from laplace.stages import RANGE, Pool, Stage

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets"
COSTS_PATH = ASSETS / "account" / "costs.json"
FREE_QUESTS_PATH = ASSETS / "quests" / "free_quests.json"
DAILY_PATH = ASSETS / "quests" / "missions.json"
STORY_PATH = ASSETS / "decks" / "story.json"

# -- the same limits as in the app
EMBERS_AT_ONCE = 20  # RaiseWalk.kt: one feeding takes up to 20 cards
MIN_EMBERS, MIN_QP = 10, 100_000  # GrowthPlanner.kt: with less the servant is not fed
MAX_SKILL = 9  # SafetyRules.kt: the last level costs Crystallized Lore, which is never used
MAX_COLLECT = 10  # NextStep.Collect.MAX_TIMES
MAX_DEFEATS = 5  # PrefsCore.kt, storyMaxDefeats: then the run ends
MAX_LOSSES = 3  # GrowthState.kt: after so many without a raise, something else has to come first
STEPS_AFTER_WIN, STEPS_AFTER_DEFEAT = 3, 12  # Comeback.kt
MIN_DROP = 0.05  # GrowthDecider.kt: what drops less often is not farmed for
UPCOMING = 30  # battles shown ahead. 30 did better than 10, and 60 no better than 30, in the comparison of 2026-12-31

EMBER_EXP = 27_000  # of a 4-star ember. The bonus of the same class is left out


@dataclass(frozen=True)
class Yields:
    """NOT MEASURED. No data file has what the ember and QP quests give, nor what feeding costs. The app has to count its own
    runs one day; until then these decide how early the net goes farming."""
    ember_ap: int = 40
    embers: int = 24
    qp_ap: int = 40
    qp: int = 2_500_000
    qp_per_ember: int = 20_000


@dataclass(frozen=True)
class Source:
    """A quest that gives materials"""
    id: str
    ap: int
    level: int
    drops: dict[str, float]  # how many of each on average
    war: int | None  # None = a daily quest


Cost = tuple[int, dict[str, int]]  # QP, how many of each material


@lru_cache(maxsize=1)
def _load_costs() -> dict[int, tuple[list[Cost], list[Cost]]]:
    """Collection number -> (its four ascensions, its skill levels from 1). The names of the materials are those of the drops.

    The material without a name is one that the app cannot recognise, so nobody ever has it."""
    raw = json.loads(COSTS_PATH.read_text(encoding="utf-8"))
    names = raw["items"]

    def cost(row: list[int]) -> Cost:
        return row[0], {names[i]: n for i, n in zip(row[1::2], row[2::2], strict=True)}

    return {int(k): ([cost(r) for r in ascensions], [cost(r) for r in skills])
            for k, (ascensions, skills) in raw["servants"].items()}


@lru_cache(maxsize=1)
def _load_sources() -> tuple[Source, ...]:
    out = []
    for war in json.loads(FREE_QUESTS_PATH.read_text(encoding="utf-8")):
        for place in war["places"]:
            for q in place["quests"]:
                out.append(Source(str(q["id"]), q["ap"], q["level"], q.get("drops", {}), war["war"]))
    for q in json.loads(DAILY_PATH.read_text(encoding="utf-8"))["daily"]:
        if q["kind"] == "Training":
            out.append(Source(f"{q['className']} {q['level']}", q["ap"], q["level"], q["drops"], None))
    usable = ({k: r for k, r in s.drops.items() if r >= MIN_DROP} for s in out)
    return tuple(Source(s.id, s.ap, s.level, drops, s.war) for s, drops in zip(out, usable, strict=True) if drops)


@lru_cache(maxsize=1)
def _load_story() -> tuple[dict[tuple[int, int], int], tuple[int, ...]]:
    """(battle -> its chapter, in the order of the story; the chapters in that order)"""
    wars = json.loads(STORY_PATH.read_text(encoding="utf-8"))["wars"]
    order = {}
    for war in wars:
        for b in war["battles"]:
            quest, phase = b["key"].split("/")
            order[int(quest), int(phase)] = war["id"]
    return order, tuple(w["id"] for w in wars)


@lru_cache(maxsize=1)
def _story_ap() -> dict[tuple[int, int], int]:
    import chaldeas as ce
    return {k: int(q.get("consume") or 0) for k, q in ce.story_quests().items()}


@lru_cache(maxsize=1)
def _exp_table() -> dict[int, list[int]]:
    """Growth curve -> the experience that each level needs in total, from level 1"""
    raw = json.loads((accounts.DATA / "constData.json").read_text(encoding="utf-8"))["svtExp"]
    return {int(k): v["exp"] for k, v in raw.items()}


@lru_cache(maxsize=None)
def _against(class_id: int, np_id: int | None, np_level: int, enemies: tuple[tuple[int, int, int], ...]) -> float:
    """The part of `accounts.strength` that depends on the enemies. Kept, as the same battles are looked at in every step."""
    d = accounts._data()
    relation, hits = d["relation"].get(class_id, {}), d["np_flags"].get(np_id, ())
    total = sum(hp for _, hp, _ in enemies) or 1
    worth = lambda n: (0.5 * min(n, 3) if "attackEnemyAll" in hits else 0.8 if "attackEnemyOne" in hits else 0) * (1 + np_level / 10)  # noqa: E731
    return sum(relation.get(c, 1.0) * hp * (1 + worth(n)) for c, hp, n in enemies) / total or 1.0


@lru_cache(maxsize=1)
def _chain_table() -> np.ndarray:
    """Precomputed (336, 3) table mapping Chaldeas card-chain action 0..335 -> (c0, c1, c2) in 0..7."""
    import chaldeas as ce
    tbl = np.zeros((336, 3), dtype=np.int32)
    for a in range(8):
        for b in range(8):
            if b == a:
                continue
            for c in range(8):
                if c == a or c == b:
                    continue
                tbl[ce.cards(a, b, c)] = (a, b, c)
    return tbl


def fast_rule_battle_action(obs: np.ndarray, mask: np.ndarray, rng: np.random.Generator) -> int:
    """Fast FGO heuristic rule for Chaldeas 457-action space:
    1) Use ready servant skills (targeting highest-ATK alive ally, choice 0).
    2) Use ready Master skills (excluding Order Change / Command Spells 444..449).
    3) Score all legal 3-card chains (0..335): prioritize NPs (+100), Brave/Buster chains, high-ATK & crit cards.
    """
    import chaldeas as ce

    v = ce.view(obs)
    allies = v["allies"]
    alive = allies["hp"] > 0
    atks = np.where(alive, allies["atk"], -1)
    best_ally = int(np.argmax(atks))

    # 1. Servant skills: 336..416 = 336 + slot*27 + skill*9 + target*3 + choice
    svt_skills = np.flatnonzero(mask[336:417] > 0.5) + 336
    if len(svt_skills) > 0:
        # Prefer choice == 0 and target == best_ally (for targeted buffs)
        rem = svt_skills - 336
        choices = rem % 3
        targets = (rem // 3) % 3
        preferred = svt_skills[(choices == 0) & (targets == best_ally)]
        if len(preferred) > 0:
            return int(preferred[0])
        c0 = svt_skills[choices == 0]
        return int(c0[0]) if len(c0) > 0 else int(svt_skills[0])

    # 2. Master skills: 417..443 = 417 + skill*9 + target*3 + choice (skip Order Change skill 2 if multiple choices)
    mc_skills = np.flatnonzero(mask[417:444] > 0.5) + 417
    if len(mc_skills) > 0:
        rem = mc_skills - 417
        sk_idx = rem // 9
        targets = (rem // 3) % 3
        choices = rem % 3
        # Avoid Order Change (typically skill 2 with choice > 0 or multiple targets/choices)
        non_oc = mc_skills[(sk_idx < 2) & (choices == 0)]
        if len(non_oc) > 0:
            pref = non_oc[(non_oc - 417) // 3 % 3 == best_ally]
            return int(pref[0]) if len(pref) > 0 else int(non_oc[0])

    # 3. Card chains: 0..335 (vectorized scoring over legal chains)
    legal_chains = np.flatnonzero(mask[:336] > 0.5)
    if len(legal_chains) > 0:
        tbl = _chain_table()[legal_chains]  # (K, 3)
        hand = v["hand"]
        # Per-slot (0..7) card values: 0..4 face cards, 5..7 NPs of allies 0..2
        card_val = np.zeros(8, dtype=np.float32)
        card_owner = np.full(8, -1, dtype=np.int32)
        card_type = np.zeros(8, dtype=np.int32)
        for i in range(5):
            svt = int(hand["servant"][i])
            if 0 <= svt < 3:
                ct = int(hand["type"][i])  # 1=Arts, 2=Buster, 3=Quick
                crit = float(hand["crit"][i])
                atk_w = float(allies["atk"][svt]) / 5000.0
                base = 3.0 if ct == 2 else (2.5 if ct == 1 and allies["np"][svt] < 10000 else 1.8)
                card_val[i] = base + atk_w + 0.03 * crit
                card_owner[i] = svt
                card_type[i] = ct
        for s in range(3):
            card_val[5 + s] = 100.0 + float(allies["atk"][s]) / 2000.0 + (15.0 if allies["np_all"][s] else 0.0)
            card_owner[5 + s] = s
            card_type[5 + s] = int(allies["np_card"][s])

        c0, c1, c2 = tbl[:, 0], tbl[:, 1], tbl[:, 2]
        sc = card_val[c0] + card_val[c1] + card_val[c2]
        # Buster first-card bonus + Buster chain + Brave chain
        sc += np.where(card_type[c0] == 2, 2.0, 0.0)
        sc += np.where((card_type[c0] == 2) & (card_type[c1] == 2) & (card_type[c2] == 2), 4.0, 0.0)
        sc += np.where((card_owner[c0] >= 0) & (card_owner[c0] == card_owner[c1]) & (card_owner[c1] == card_owner[c2]), 4.0, 0.0)
        return int(legal_chains[int(np.argmax(sc))])

    # Fallback: avoid Command Spells (444..449) and target switches (450..455) if possible
    legal = np.flatnonzero(mask > 0.5)
    safe = legal[(legal < 444) | (legal == 456)]
    pool = safe if len(safe) > 0 else legal
    return int(pool[0]) if len(pool) > 0 else 0


def run_chaldeas_battle(
    stage: Stage,
    account: accounts.Account,
    friends: list[accounts.Servant],
    *,
    n_runs: int = 1,
    seed: int = 0,
    party_fn: Callable[..., accounts.Team] | None = None,
    battle_fn: Callable[[np.ndarray, np.ndarray, np.random.Generator], int] | None = None,
) -> dict[str, float]:
    """Run `n_runs` real Rust Chaldeas battles in parallel via `ce.Batch` and return outcome summary."""
    import chaldeas as ce
    from sheba.deck_builder import battle_score

    chooser = party_fn or accounts.best_party
    actor = battle_fn or fast_rule_battle_action
    rng = np.random.default_rng(seed)

    places = stage.own + (1 if stage.friend else 0)
    team, mystic_code = chooser(account, friends if stage.friend else [], stage.enemies, places)
    total_hp = max(1, sum(sum(w) for w in stage.hp))

    base = ce.Battle(stage.key, team, mystic_code, seed=int(rng.integers(1, 2**31 - 1)))
    batch = ce.Batch(base, n_runs, seed=int(rng.integers(1, 2**31 - 1)), threads=min(4, n_runs))
    finished = np.zeros(n_runs, dtype=bool)
    final_res = np.zeros(n_runs, dtype=np.int32)
    final_turns = np.full(n_runs, 30, dtype=np.int32)
    final_surv = np.zeros(n_runs, dtype=np.int32)
    final_prog = np.zeros(n_runs, dtype=np.float32)

    obs, mask = batch.obs, batch.mask
    for _ in range(30 * 16):
        if bool(np.all(finished)):
            break
        acts = np.full(n_runs, -1, dtype=np.int32)
        for i in range(n_runs):
            if finished[i]:
                continue
            a = actor(obs[i], mask[i], rng)
            if mask[i, a] < 0.5:
                legal = np.flatnonzero(mask[i] > 0.5)
                a = int(legal[0]) if len(legal) else -1
            acts[i] = a
        obs, mask, res = batch.step(acts)
        v = ce.view(obs)
        for i in range(n_runs):
            if finished[i]:
                continue
            turn_i = int(v["turn"][i])
            if res[i] in (1, 2) or turn_i > 30:
                finished[i] = True
                final_res[i] = int(res[i]) if res[i] in (1, 2) else 2
                final_turns[i] = min(turn_i, 30)
                final_surv[i] = int(np.sum(v["allies"]["hp"][i] > 0))
                rem_hp = int(np.sum(np.maximum(v["enemies"]["hp"][i], 0)))
                final_prog[i] = 1.0 if final_res[i] == 1 else float(np.clip(1.0 - rem_hp / total_hp, 0.0, 0.99))

    wins = (final_res == 1).astype(np.float32)
    scores = [
        battle_score(bool(wins[i]), int(final_turns[i]), len(stage.hp), int(final_surv[i]), float(final_prog[i])) / 140.0
        for i in range(n_runs)
    ]
    return {
        "win_rate": float(np.mean(wins)),
        "avg_turn": float(np.mean(final_turns)),
        "avg_score": float(np.mean(scores)),
        "avg_progress": float(np.mean(final_prog)),
    }


@dataclass
class Inventory:
    ap_spent: int = 0
    qp: int = 50_000_000
    embers: int = 200  # of 4 stars
    materials: dict[str, int] = field(default_factory=dict)  # by the name that costs and drops use


class ChaldeasCurriculumEnv:
    """Progressive Stage 0 / 1 / 2 environment for Trismegistus v3 on Rust Chaldeas.

    held_out: accounts with all servants, and only battles that are never trained on, for tests."""

    def __init__(
        self,
        pool: Pool,
        *,
        curriculum_stage: int = 0,
        n_battle_runs: int = 1,
        seed: int = 42,
        held_out: bool = False,
        yields: Yields | None = None,
        party_fn: Callable[..., accounts.Team] | None = None,
        battle_fn: Callable[[np.ndarray, np.ndarray, np.random.Generator], int] | None = None,
    ) -> None:
        self.pool = pool
        self.curriculum_stage = curriculum_stage
        self.n_battle_runs = n_battle_runs
        self.held_out = held_out
        self.yields = yields or Yields()
        self.rng = np.random.default_rng(seed)
        self.party_fn = party_fn
        self.battle_fn = battle_fn
        self.svt_meta = accounts._data()["servants"]
        order, self.wars = _load_story()
        self.war_of = order
        known = {s.key: s for s in pool.stages if s.kind == "story" and s.held_out == held_out}
        self.story = [known[key] for key in order if key in known]  # in the order of the game

        self.account: accounts.Account | None = None
        self.inv: Inventory = Inventory()
        self.exp: list[int] = []  # what each servant has got since the last whole level
        self.stages: list[Stage] = []
        self.start: int = 0
        self.stage_idx: int = 0
        self.friends: list[accounts.Servant] = []
        self.losses: int = 0  # of this battle since somebody was raised, as in the contract
        self.defeats: int = 0  # of this battle
        self.lost: int = 0  # in the whole episode
        self.since_fight: int = 0
        self.ahead_mode: bool = False
        self.steps: int = 0

    # -- what servants need -------------------------------------------------------------------------
    def _svt_info(self, svt: accounts.Servant) -> dict[str, Any]:
        return self.svt_meta[svt["svtId"]]

    def _asc_cap(self, svt: accounts.Servant) -> int:
        caps = self._svt_info(svt)["ascensionAdd"]["lvMax"]["ascension"]
        return int(caps[str(svt["limitCount"])])

    def _costs(self, svt: accounts.Servant) -> tuple[list[Cost], list[Cost]]:
        return _load_costs().get(int(self._svt_info(svt)["collectionNo"]), ([], []))

    def next_ascension(self, svt: accounts.Servant) -> Cost | None:
        """None also for those who ascend with the story, like Mash, or before the level cap."""
        costs = self._costs(svt)[0]
        limit = svt["limitCount"]
        return costs[limit] if svt["lv"] >= self._asc_cap(svt) and limit < 4 and limit < len(costs) else None

    def next_skill(self, svt: accounts.Servant, skill: int) -> Cost | None:
        costs, level = self._costs(svt)[1], int(svt["skillLvs"][skill])
        return costs[level - 1] if svt["skillIds"][skill] is not None and level < MAX_SKILL and level <= len(costs) else None

    def missing(self, cost: Cost) -> dict[str, int]:
        return {k: n - self.inv.materials.get(k, 0) for k, n in cost[1].items() if self.inv.materials.get(k, 0) < n}

    def can_pay(self, cost: Cost | None) -> bool:
        return cost is not None and self.inv.qp >= cost[0] and not self.missing(cost)

    def exp_to_cap(self, idx: int) -> int:
        svt = self.account.servants[idx]
        table = _exp_table()[self._svt_info(svt)["growthCurve"]]
        return max(table[self._asc_cap(svt) - 1] - table[svt["lv"] - 1] - self.exp[idx], 0)

    def embers_to_cap(self, idx: int) -> int:
        return math.ceil(self.exp_to_cap(idx) / EMBER_EXP)

    def can_feed(self, idx: int) -> bool:
        need = self.embers_to_cap(idx)
        return need > 0 and self.inv.embers >= min(need, MIN_EMBERS) and self.inv.qp >= MIN_QP

    # -- where the materials come from --------------------------------------------------------------
    def goal(self, idx: int) -> Cost | None:
        """What the servant is farmed for: the ascension that is due, else the cheapest skill level that lacks materials."""
        svt = self.account.servants[idx]
        ascension = self.next_ascension(svt)
        if ascension is not None and self.missing(ascension):
            return ascension
        skills = [c for k in range(3) if (c := self.next_skill(svt, k)) is not None and self.missing(c)]
        return min(skills, key=lambda c: c[0], default=None)

    def sources(self) -> list[Source]:
        """The quests that may be farmed now. The weekdays of the daily ones are not known here."""
        if not self.may_farm:
            return []
        level = accounts.main_level(self.account)
        done = set(self.wars[:self.wars.index(self.war_of[self.current_stage.key])])
        return [s for s in _load_sources() if (s.level <= level if s.war is None else self.ahead_mode and s.war in done)]

    def best_source(self, idx: int, sources: list[Source] | None = None) -> tuple[Source, int] | None:
        """The quest for the goal of this servant and how often: the largest share of what is missing for its AP."""
        goal = self.goal(idx)
        if goal is None:
            return None
        lack = self.missing(goal)
        options = [s for s in (self.sources() if sources is None else sources) if any(k in s.drops for k in lack)]
        if not options:
            return None
        best = max(options, key=lambda s: sum(min(s.drops.get(k, 0) / n, 1) for k, n in lack.items()) / max(s.ap, 1))
        # Until the first of them is there. Then it is decided again
        times = min(math.ceil(n / best.drops[k]) for k, n in lack.items() if k in best.drops)
        return best, min(max(times, 1), MAX_COLLECT)

    # -- an episode ---------------------------------------------------------------------------------
    @property
    def current_stage(self) -> Stage:
        return self.stages[min(self.stage_idx, len(self.stages) - 1)]

    @property
    def upcoming(self) -> list[Stage]:
        """The battles of the story after the present one, also those after the end of the episode."""
        at = self.start + min(self.stage_idx, len(self.stages) - 1) + 1
        return self.story[at:at + UPCOMING]

    @property
    def may_farm(self) -> bool:
        return self.curriculum_stage >= 1 and (self.ahead_mode or self.defeats > 0)

    @property
    def must_fight(self) -> bool:
        """The harness asks only so often in a row."""
        return self.since_fight >= (STEPS_AFTER_DEFEAT if self.ahead_mode or self.defeats else STEPS_AFTER_WIN)

    def reset(self, *, seed: int | None = None) -> dict[str, Any]:
        if seed is not None:
            self.rng = np.random.default_rng(seed)

        user_lv = int(self.rng.integers(15, 95))
        base_acc = accounts.sample_account(self.rng, user_level=user_lv, pool=accounts.servant_pool(None if self.held_out else False))
        # Make servants slightly under-leveled so raising actually matters!
        under_svts = []
        for s in base_acc.servants:
            lv = max(1, int(s["lv"] * self.rng.uniform(0.45, 0.75)))
            caps = self._svt_info(s)["ascensionAdd"]["lvMax"]["ascension"]
            limit = next(i for i in range(5) if lv <= caps[str(i)])
            sks = [max(1, min(lv // 10 + 1, int(x))) for x in s["skillLvs"]]
            under_svts.append(accounts.make_servant(
                s["svtId"], lv, limit, sks, s["tdLv"], quests=(0, 0, 0, 0),  # they want the last ascension
                fou=s["atkFou"], appends=s["appendLvs"], codes=s["commandCodeIds"],
            ))
        self.account = accounts.Account(
            base_acc.user_level, base_acc.cost_limit, under_svts, base_acc.ces, base_acc.mystic_codes,
        )
        self.exp = [0] * len(under_svts)

        n_stages = 1 if self.curriculum_stage < 2 else int(self.rng.integers(3, 9))
        level = accounts.main_level(self.account)
        starts = np.arange(len(self.story) - n_stages + 1)
        levels = np.array([self.story[i].level for i in starts])
        fits = starts[(levels >= level / RANGE[1]) & (levels <= level / RANGE[0])]
        if not len(fits):
            fits = starts[levels == levels[np.argmin(np.abs(levels - level))]]
        self.start = int(self.rng.choice(fits))
        self.stages = self.story[self.start:self.start + n_stages]
        self.stage_idx = 0
        self.friends = [accounts.sample_friend(self.rng) for _ in range(3)]
        self.losses = self.defeats = self.lost = self.since_fight = self.steps = 0
        self.ahead_mode = bool(self.curriculum_stage >= 1 and self.rng.random() < 0.5)

        # Configure inventory by curriculum stage. Nobody ever has the material that the app cannot recognise
        names = sorted({k for a, s in _load_costs().values() for _, items in a + s[:MAX_SKILL - 1] for k in items} - {""})
        if self.curriculum_stage == 0:
            self.inv = Inventory(qp=1_000_000_000, embers=3000, materials=dict.fromkeys(names, 300))
        elif self.curriculum_stage == 1:
            short = str(self.rng.choice(["embers", "qp", "materials"]))
            self.inv = Inventory(
                qp=300_000 if short == "qp" else 20_000_000,
                embers=4 if short == "embers" else 120,
                materials={k: int(self.rng.integers(0, 4) if short == "materials" else self.rng.integers(5, 30)) for k in names},
            )
        else:
            self.inv = Inventory(
                qp=int(self.rng.integers(1_000_000, 15_000_000)),
                embers=int(self.rng.integers(10, 80)),
                materials={k: int(self.rng.integers(0, 20)) for k in names},
            )

        return self.describe_state()

    def legal_actions(self) -> list[tuple[str, Any]]:
        """`Collect` stands for the best quest for that servant, see `best_source`."""
        assert self.account is not None
        others: list[tuple[str, Any]] = []
        if not self.must_fight:
            sources = self.sources()
            for idx, s in enumerate(self.account.servants):
                if self.can_feed(idx):
                    others.append(("RaiseLevel", idx))
                if self.can_pay(self.next_ascension(s)):
                    others.append(("Ascend", idx))
                others += [("RaiseSkill", (idx, k)) for k in range(3) if self.can_pay(self.next_skill(s, k))]
                if sources and self.best_source(idx, sources):
                    others.append(("Collect", idx))
            if self.may_farm:
                others += [("Farm", "ember"), ("Farm", "qp")]
        return others if self.losses >= MAX_LOSSES and others else [("Fight", None), *others]

    def _pay(self, cost: Cost) -> None:
        if not self.can_pay(cost):
            raise ValueError(f"cannot pay {cost}")
        self.inv.qp -= cost[0]
        for k, n in cost[1].items():
            self.inv.materials[k] -= n

    def _raise(self, action: tuple[str, Any], info: dict[str, Any]) -> None:
        """A servant stays the same but for what is raised: the quests that upgrade skills are not done by that."""
        kind, arg = action
        idx = int(arg[0]) if kind == "RaiseSkill" else int(arg)
        s = copy.copy(self.account.servants[idx])
        if kind == "RaiseLevel":
            if not self.can_feed(idx):
                raise ValueError(f"cannot feed servant {idx}")
            y = self.yields
            n = min(EMBERS_AT_ONCE, self.embers_to_cap(idx), self.inv.embers, max(self.inv.qp // y.qp_per_ember, 1))
            self.inv.embers -= n
            self.inv.qp = max(self.inv.qp - n * y.qp_per_ember, 0)
            table, cap = _exp_table()[self._svt_info(s)["growthCurve"]], self._asc_cap(s)
            total = table[s["lv"] - 1] + self.exp[idx] + n * EMBER_EXP
            s["lv"] = next((lv for lv in range(cap, s["lv"], -1) if table[lv - 1] <= total), s["lv"])
            self.exp[idx] = 0 if s["lv"] == cap else total - table[s["lv"] - 1]
            info["new_lv"] = s["lv"]
        elif kind == "Ascend":
            self._pay(self.next_ascension(s) or (math.inf, {}))
            s["limitCount"] += 1
            fresh = accounts.make_servant(s["svtId"], s["lv"], s["limitCount"], s["skillLvs"], s["tdLv"], quests=(0, 0, 0, 0))
            s["skillIds"] = [old if old is not None else new for old, new in zip(s["skillIds"], fresh["skillIds"], strict=True)]
            info["new_limit"] = s["limitCount"]
        else:
            self._pay(self.next_skill(s, int(arg[1])) or (math.inf, {}))
            s["skillLvs"] = [lv + (k == int(arg[1])) for k, lv in enumerate(s["skillLvs"])]
            info["new_skill_lvs"] = s["skillLvs"]
        self.account.servants[idx] = s
        self.losses = 0

    def step(self, action: tuple[str, Any]) -> tuple[dict[str, Any], float, bool, dict[str, Any]]:
        assert self.account is not None
        kind, arg = action
        self.steps += 1
        reward = 0.0
        done = False
        info: dict[str, Any] = {"action": action}
        before = self.inv.ap_spent

        if kind == "Fight":
            self.since_fight = 0
            ap = _story_ap().get(self.current_stage.key, 0)
            res = run_chaldeas_battle(
                self.current_stage,
                self.account,
                self.friends,
                n_runs=self.n_battle_runs,
                seed=int(self.rng.integers(1, 2**31 - 1)),
                party_fn=self.party_fn,
                battle_fn=self.battle_fn,
            )
            self.inv.ap_spent += ap
            info["battle"] = res
            if res["win_rate"] >= 0.5:
                reward += 4.0 + 0.5 * res["avg_score"] - 0.001 * ap
                self.losses = self.defeats = 0
                self.stage_idx += 1
                if self.stage_idx >= len(self.stages):
                    reward += 8.0 if len(self.stages) > 1 else 0.0
                    done = True
                    info["campaign_cleared"] = True
            else:
                self.losses += 1
                self.defeats += 1
                self.lost += 1
                reward -= 1.5
                done = self.defeats >= MAX_DEFEATS
                if done:
                    reward -= 3.0
        else:
            self.since_fight += 1
            if kind in ("RaiseLevel", "Ascend", "RaiseSkill"):
                self._raise(action, info)
            elif kind == "Farm":
                y = self.yields
                if arg == "ember":
                    self.inv.ap_spent += y.ember_ap
                    self.inv.embers += y.embers
                else:
                    self.inv.ap_spent += y.qp_ap
                    self.inv.qp += y.qp
            elif kind == "Collect":
                found = self.best_source(int(arg))
                if found is None:
                    raise ValueError(f"nothing to collect for servant {arg}")
                source, times = found
                self.inv.ap_spent += source.ap * times
                gained = {}
                for key, rate in source.drops.items():  # all that drops is kept, not only what it was farmed for
                    n = int(rate) * times + int(self.rng.binomial(times, rate % 1))
                    self.inv.materials[key] = self.inv.materials.get(key, 0) + n
                    gained[key] = n
                info["collected"] = (source.id, times, gained)
            else:
                raise ValueError(kind)
            reward -= 0.001 * (self.inv.ap_spent - before)

        return self.describe_state(), float(reward), done, info

    # -- how strong they are ------------------------------------------------------------------------
    def strengths(self, svt: accounts.Servant, stages: list[Stage], raised: bool = False) -> np.ndarray:
        """`accounts.strength` against each of these battles. raised: with the highest level there is without a grail."""
        info = self._svt_info(svt)
        level = info["lvMax"] if raised else svt["lv"]
        attack = info["atkBase"] + (info["atkMax"] - info["atkBase"]) * level / info["lvMax"] + svt["atkFou"]
        own = attack * (1 + sum(svt["skillLvs"]) / 60)
        return np.array([own * _against(info["classId"], svt["tdId"], svt["tdLv"], s.enemies) for s in stages], np.float32)

    def describe_state(self) -> dict[str, Any]:
        assert self.account is not None
        return {
            "curriculum_stage": self.curriculum_stage,
            "stage_progress": f"{self.stage_idx}/{len(self.stages)}",
            "battle": self.current_stage.key,
            "ahead_mode": self.ahead_mode,
            "losses": self.losses,
            "defeats": self.defeats,
            "ap_spent": self.inv.ap_spent,
            "embers": self.inv.embers,
            "qp": self.inv.qp,
            "main_lv": round(accounts.main_level(self.account), 1),
        }


def run_smoke_test() -> None:
    """Verify Stage 0, 1, 2 on real Rust Chaldeas battles and measure throughput on this PC."""
    pool = Pool.load()
    t0 = time.perf_counter()
    total_battles = 0
    for st in (0, 1, 2):
        env = ChaldeasCurriculumEnv(pool, curriculum_stage=st, n_battle_runs=3, seed=100 + st)
        s0 = env.reset()
        # 1) Fight before raising
        _, r1, done, info1 = env.step(("Fight", None))
        total_battles += 3
        b1 = info1["battle"]
        print(
            f"[Stage {st}] init={s0} | Fight#1 win={b1['win_rate']*100:4.0f}% "
            f"(T={b1['avg_turn']:.1f}, sc={b1['avg_score']:.2f}, rew={r1:+.2f})"
        )
        # 2) If not done, perform 1-2 raising/farming steps then Fight again
        if not done:
            acts = [a for a in env.legal_actions() if a[0] in ("Farm", "RaiseLevel", "Ascend", "RaiseSkill")]
            if acts:
                s1, r2, _, info2 = env.step(acts[0])
                print(f"          -> action={acts[0]} | rew={r2:+.2f} | state={s1}")
            _, r3, _, info3 = env.step(("Fight", None))
            total_battles += 3
            b3 = info3["battle"]
            print(
                f"          -> Fight#2 win={b3['win_rate']*100:4.0f}% "
                f"(T={b3['avg_turn']:.1f}, sc={b3['avg_score']:.2f}, rew={r3:+.2f})"
            )
    dt = time.perf_counter() - t0
    print(f"\n[OK] ChaldeasCurriculumEnv smoke test passed: {total_battles} real Rust battles in {dt:.2f}s ({total_battles/max(dt,1e-6):.1f} battles/s)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Trismegistus v3 Chaldeas Curriculum Prototype")
    parser.add_argument("--smoke", action="store_true", help="Run Stage 0/1/2 smoke test on real Rust Chaldeas")
    args = parser.parse_args()
    if args.smoke:
        run_smoke_test()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
