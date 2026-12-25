"""Pre-fight readiness check: fight the quest now, or raise which servant first?

The best deck of the account plays the quest in the simulator. If it wins often enough the answer is FIGHT. Otherwise
one servant at a time is raised on paper, the same battles are played again, and the upgrades that help are ranked.

    python orchestrator.py --sample-roster                                    # demo on a new account
    python orchestrator.py --roster my_roster.json --quest camelot_gawain --win-threshold 0.8

Like deck_builder.py, this says how well *our* policy does. Party cost only counts if a limit is given.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import deck_builder as db
from advisor import PolicyRunner
from simulator import CRAFT_ESSENCES, Enemy, Servant
from simulator import formulas as F
from simulator.quests import STORY_QUESTS, load_quest, load_quest_rules

V7_MODEL = "models/fgo_sim_ppo_v7_best.onnx"
READINESS_SEED_OFFSET = 3_000_000  # battles that neither the deck search nor its finals have played
SEARCH_EPISODES = 3  # battles per deck while choosing one
SEARCH_BUDGET = 20
MAX_CANDIDATES = 8  # servants that get a what-if simulation

TARGET_LEVEL, TARGET_SKILL, TARGET_APPEND2 = 80, 10, 10
MAX_LEVEL = 120
MIN_PROGRESS_GAIN = 0.01  # an upgrade that wins no more battles has to remove this much more enemy HP; less is luck
CLASS_BONUS = 0.5  # what class advantage against the boss adds to a servant's place in the queue

# By rarity. Stats grow about linearly from a share of the maximum at Lv.1, and exactly linearly beyond the natural
# maximum level; checked against the growth curves of Atlas Academy, which are off by up to 0.1 in between.
NATURAL_LEVEL = {0: 65, 1: 60, 2: 65, 3: 70, 4: 80, 5: 90}
LEVEL_1_SHARE = {0: 0.19, 1: 0.19, 2: 0.183, 3: 0.183, 4: 0.163, 5: 0.15}
MAX_SCALE = 1.25  # the most parse_servant takes
GRAIL_CAPS = (70, 75, 80)  # level caps up to TARGET_LEVEL that a Holy Grail unlocks one by one

# Names used by the bridge and the harness -> those of deck_builder.load_roster
ROSTER_ALIASES = {"ces": "ce_pool"}
SERVANT_ALIASES = {"append2": "append2_level", "append5": "append5_level"}

SAMPLE_ROSTER: dict[str, Any] = {
    "servants": [
        {"name": "Euryale", "level": 40, "np_level": 2, "skill_levels": [4, 2, 2]},
        {"name": "mash", "level": 50, "skill_levels": [4, 4, 4]},
        {"name": "Hans Christian Andersen", "level": 45, "np_level": 2, "skill_levels": [4, 3, 3]},
        {"name": "arash", "level": 60, "np_level": 5, "skill_levels": [4, 1, 6]},
        {"name": "cu_chulainn", "level": 50, "np_level": 3, "skill_levels": [3, 5, 2]},
        {"name": "ushiwakamaru", "level": 45, "np_level": 2, "skill_levels": [3, 3, 3]},
        {"name": "Medea", "level": 40, "np_level": 2, "skill_levels": [4, 1, 1]},
        {"name": "heracles", "level": 50, "skill_levels": [2, 2, 1]},
    ],
    "ces": ["golden_sumo", "imaginary_element", "volumen_hydrargyrum"],
}


# --- Account ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Owned:
    """A servant of the account with the growth it was built from."""
    entry: db.RosterEntry
    spec: dict[str, Any]  # for load_roster
    level: int  # estimated if the roster only has "level_scale"
    rarity: int

    @property
    def servant(self) -> Servant:
        return self.entry.servant


@lru_cache(maxsize=1)
def _rarities() -> dict[int, int]:
    return {r["collectionNo"]: r["rarity"] for r in db._records()}


def level_to_scale(level: int, rarity: int) -> float:
    """`level_scale` of parse_servant for a character level."""
    first = LEVEL_1_SHARE[rarity]
    return min(first + (1 - first) * (level - 1) / (NATURAL_LEVEL[rarity] - 1), MAX_SCALE)


def scale_to_level(scale: float, rarity: int) -> int:
    first = LEVEL_1_SHARE[rarity]
    level = 1 + (scale - first) / (1 - first) * (NATURAL_LEVEL[rarity] - 1)
    return min(max(round(level), 1), MAX_LEVEL)


def _renamed(data: dict[str, Any], aliases: dict[str, str], where: str) -> dict[str, Any]:
    if both := [k for k, v in aliases.items() if k in data and v in data]:
        raise ValueError(f'{where}: give either "{both[0]}" or "{aliases[both[0]]}"')
    return {aliases.get(k, k): v for k, v in data.items()}


def load_account(source: str | Path | dict[str, Any]) -> tuple[list[Owned], list[str]]:
    """(servants, CE inventory) of a roster in the format of deck_builder.load_roster, which checks it.

    A servant can also have "level" (1 to 120) instead of "level_scale", "append2" and "append5", and the inventory can be
    called "ces". Raises ValueError.
    """
    data = source if isinstance(source, dict) else json.loads(Path(source).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("roster must be a JSON object")
    data = _renamed(data, ROSTER_ALIASES, "roster")
    levels: list[int | None] = []
    if isinstance(data.get("servants"), list):
        specs = []
        for i, item in enumerate(data["servants"], start=1):
            level = None
            if isinstance(item, dict):
                item = _renamed(item, SERVANT_ALIASES, f"servant {i}")
                if "level" in item:
                    level = item.pop("level")
                    if type(level) is not int or not 1 <= level <= MAX_LEVEL:
                        raise ValueError(f"servant {i}: level must be a whole number from 1 to {MAX_LEVEL}")
                    if "level_scale" in item:
                        raise ValueError(f'servant {i}: give either "level" or "level_scale"')
            levels.append(level)
            specs.append(item)
        data["servants"] = specs
    entries, ce_pool = db.load_roster(data)

    account = []
    for entry, spec, level in zip(entries, data["servants"], levels, strict=True):
        rarity = _rarities()[db._source(spec["name"])[1]]
        if level is None:
            account.append(Owned(entry, spec, scale_to_level(spec.get("level_scale", 1.0), rarity), rarity))
        else:
            account.append(_grown(Owned(entry, spec, level, rarity), level_scale=level_to_scale(level, rarity)))
    return account, ce_pool


def _grown(owned: Owned, **growth: Any) -> Owned:
    """The same servant with other growth arguments."""
    spec = owned.spec | growth
    [entry], _ = db.load_roster({"servants": [spec]})
    return replace(owned, spec=spec, entry=replace(owned.entry, servant=entry.servant))


# --- Upgrades ---------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Upgrade:
    before: Owned
    after: Owned
    action: str  # "level_and_skills" or "append2"
    counters_boss: bool

    @property
    def grails(self) -> int:
        """Holy Grails needed to reach the new level."""
        level, natural = self.before.level, NATURAL_LEVEL[self.before.rarity]
        caps = [natural, *(c for c in GRAIL_CAPS if c > natural)]
        now = next((c for c in caps if c >= level), level)
        return sum(now < c <= self.after.level for c in caps)


def _upgrade(owned: Owned, boss: Enemy) -> Upgrade | None:
    """What to raise next on a servant; None if there is nothing left."""
    counters = F.class_advantage(owned.servant.class_name, boss.class_name) > 1
    if owned.level < TARGET_LEVEL or min(owned.servant.skill_levels) < TARGET_SKILL:
        growth: dict[str, Any] = {"skill_levels": [TARGET_SKILL] * 3, db.LOCKED: []}  # ascending unlocks the skills
        level = max(owned.level, TARGET_LEVEL)
        if level > owned.level:
            growth["level_scale"] = max(level_to_scale(level, owned.rarity), owned.spec.get("level_scale", 1.0))
        return Upgrade(owned, replace(_grown(owned, **growth), level=level), "level_and_skills", counters)
    if owned.servant.append2_level < TARGET_APPEND2:
        return Upgrade(owned, _grown(owned, append2_level=TARGET_APPEND2), "append2", counters)
    return None


def _candidates(account: Sequence[Owned], waves: list[list[Enemy]], limit: int) -> list[Upgrade]:
    """The most promising upgrades: a large gain as damage dealer or as support, and class advantage against the boss."""
    boss = max((e for wave in waves for e in wave), key=lambda e: e.max_hp + sum(e.break_bars))
    best: dict[str, Owned] = {}  # of several copies only the one worth raising
    for owned in account:
        known = best.get(owned.entry.key)
        if known is None or (owned.servant.np_level, owned.level) > (known.servant.np_level, known.level):
            best[owned.entry.key] = owned
    upgrades = [u for owned in best.values() if (u := _upgrade(owned, boss))]
    if not upgrades:
        return []

    def gains(score: Any) -> list[float]:
        after = [score(u.after.servant) for u in upgrades]
        top = max(max(after), 1e-9)
        return [(a - score(u.before.servant)) / top for a, u in zip(after, upgrades, strict=True)]

    dps, support = gains(lambda s: db._dps_score(s, waves)), gains(db._support_score)
    worth = [d + s + CLASS_BONUS * u.counters_boss for d, s, u in zip(dps, support, upgrades, strict=True)]
    return [upgrades[i] for i in sorted(range(len(upgrades)), key=lambda i: -worth[i])[:limit]]


# --- Decks ------------------------------------------------------------------------------------------------------

def _with_member(deck: db.DeckCandidate, slot: int, servant: Servant, key: str, ce: str | None) -> db.DeckCandidate:
    party, ces, keys = list(deck.party), list(deck.ce_keys), list(deck.keys)
    party[slot], ces[slot], keys[slot] = servant, ce, key
    return db.DeckCandidate(party, ces, keys)


def _with_upgrade(deck: db.DeckCandidate, owned: Owned, friend_slot: int | None) -> list[db.DeckCandidate]:
    """Ways to use a raised servant: where it already stands, and in every front slot in turn. CEs stay in their slots."""
    key, options = owned.entry.key, []
    old = next((i for i, k in enumerate(deck.keys) if k == key and i != friend_slot), None)
    if old is not None:
        deck = _with_member(deck, old, owned.servant, key, deck.ce_keys[old])
        options.append(deck)
    for slot in range(db.FRONT_SIZE):
        if slot in (old, friend_slot):
            continue
        moved = deck
        if old is not None:  # it changes places with the servant of that slot
            moved = _with_member(deck, old, deck.party[slot], deck.keys[slot], deck.ce_keys[old])
        options.append(_with_member(moved, slot, owned.servant, key, deck.ce_keys[slot]))
    return options


def _party_view(deck: db.DeckCandidate, account: Sequence[Owned], friend_slot: int | None) -> list[dict[str, Any]]:
    view = []
    for i, (s, ce, key) in enumerate(zip(deck.party, deck.ce_keys, deck.keys, strict=True)):
        owned = None if i == friend_slot else next(o for o in account if o.entry.key == key and o.servant == s)
        view.append({"name": s.name, "key": key, "class_name": s.class_name, "level": owned and owned.level,
                     "np_level": s.np_level, "skill_levels": list(s.skill_levels), "append2": s.append2_level,
                     "append5": s.append5_level, "ce": ce, "position": "front" if i < db.FRONT_SIZE else "reserve",
                     "friend": i == friend_slot})
    return view


# --- Decision ---------------------------------------------------------------------------------------------------

def default_model() -> str:
    return V7_MODEL if Path(V7_MODEL).exists() else db.default_model()


def _reason(up: Upgrade, before: db.DeckEval, after: db.DeckEval, in_party: bool, support: bool) -> str:
    parts = []
    if up.counters_boss:
        parts.append("보스 상대 클래스 유리")
    if support:
        parts.append("보유 서번트 중 상위 서포터")
    parts.append("현재 최적 파티의 일원" if in_party else "육성하면 전열에 새로 투입")
    parts.append(f"승률 {before.win_rate:.0%} → {after.win_rate:.0%}, 적 HP 제거 {before.avg_progress:.0%} → {after.avg_progress:.0%}")
    if up.grails:
        parts.append(f"Lv.{up.after.level}까지 성배 {up.grails}개 필요")
    return "; ".join(parts)


def plan_quest_attempt(
    roster_path_or_dict: str | Path | dict[str, Any], quest_key: str, model_path: str | None = None,
    win_threshold: float = 0.8, n_eval: int = 5, use_lookahead: bool = False, seed: int = 0, *,
    friends: Sequence[Any] = (), budget: int = SEARCH_BUDGET, max_candidates: int = MAX_CANDIDATES,
    cost_limit: db.CostLimit | None = None, must_borrow: bool = False,
) -> dict[str, Any]:
    """Whether to fight a quest now, and if not, which servants to raise first. The result can be written as JSON.

    `quest_key` is a key of STORY_QUESTS, "<quest id>/<phase>" of a battle in simulator.story_db or the path of an Atlas
    quest JSON; load_account describes the roster. `friends`
    are support servants to choose from, in the format of deck_builder.recommend_support; one of them may take a front
    slot. `budget` decks are tried, and `max_candidates` servants raised on paper. No party costs more than `cost_limit`,
    for which a friend is free. With `must_borrow` one of the friends always comes, as in most quests of the game.

    Win rates come from `n_eval` battles that were not used to choose the deck, the same ones before and after an
    upgrade. `use_lookahead` plays them with the turn planner, which is stronger and about ten times slower; decks are
    always chosen with the policy alone.

    {"decision": "FIGHT", "quest", "win_rate", "avg_turns", "avg_progress", "best_party", "upgrade_plan": []} or
    {"decision": "FARM_AND_LEVEL", "quest", "current_win_rate", "current_progress", "best_party", "upgrade_plan": [...]}.
    Progress is the share of the enemy HP removed, break bars included. The plan has the upgrades that help, best first by
    win rate, then by progress; each is measured alone. It is empty if no single upgrade helps.

    Raises ValueError for bad input.
    """
    if not 0 < win_threshold <= 1:
        raise ValueError("win_threshold must be above 0 and at most 1")
    if n_eval < 1 or budget < 1 or max_candidates < 1:
        raise ValueError("n_eval, budget and max_candidates must be at least 1")
    try:
        waves, rules = load_quest(quest_key), load_quest_rules(quest_key)
    except (OSError, KeyError) as e:
        raise ValueError(f"unknown quest {quest_key!r} ({e}). Use a file, <quest id>/<phase> of a saved story battle or one of "
                         f"{', '.join(STORY_QUESTS)}") from e
    account, ce_pool = load_account(roster_path_or_dict)
    supports = [db._support_member(spec, f"friends[{i}]") for i, spec in enumerate(friends)]
    runner = PolicyRunner(model_path or default_model())

    def pick(decks: list[db.DeckCandidate]) -> int:
        """Index of the best deck, by battles that are not used for the reported numbers."""
        if len(decks) == 1:
            return 0
        scores = [db.evaluate_deck(d, waves, runner, SEARCH_EPISODES, seed, **rules).score for d in decks]
        return scores.index(max(scores))

    def measure(deck: db.DeckCandidate) -> db.DeckEval:
        return db.evaluate_deck(deck, waves, runner, n_eval, seed + READINESS_SEED_OFFSET, use_lookahead, **rules)

    if must_borrow and not supports:
        raise ValueError("must_borrow needs friends to choose from")
    if cost_limit:
        cost_limit = replace(cost_limit, support=bool(supports))

    def fits(deck: db.DeckCandidate, friend_slot: int | None) -> bool:
        return not cost_limit or replace(cost_limit, support=False).fits(deck.keys, deck.ce_keys, friend_slot)

    deck = db.search_best_deck([o.entry for o in account], ce_pool, waves, runner, budget=budget,
                               eval_episodes=SEARCH_EPISODES, seed=seed, cost_limit=cost_limit, **rules)[0].candidate
    # A friend may be a servant the party has already
    options = [*([] if must_borrow else [(deck, None)]), *((_with_member(deck, slot, s, s.name, ce), slot) for s, ce in supports
                               for slot in range(db.FRONT_SIZE))]
    options = [o for o in options if fits(*o)]
    deck, friend_slot = options[pick([d for d, _ in options])]

    now = measure(deck)
    party = _party_view(deck, account, friend_slot)
    if now.win_rate >= win_threshold:
        return {"decision": "FIGHT", "quest": quest_key, "win_rate": now.win_rate, "avg_turns": round(now.avg_turns, 2),
                "avg_progress": round(now.avg_progress, 4), "best_party": party, "upgrade_plan": []}

    top_supports = sorted({o.entry.key: db._support_score(o.servant) for o in account}.items(), key=lambda kv: -kv[1])
    top_support_keys = {key for key, _ in top_supports[:2]}
    in_party = {m["key"] for m in party if not m["friend"]}
    plan = []
    for up in _candidates(account, waves, max_candidates):
        options = [d for d in _with_upgrade(deck, up.after, friend_slot) if fits(d, friend_slot)]
        if not options:
            continue
        after = measure(options[pick(options)])
        gain = after.win_rate - now.win_rate, after.avg_progress - now.avg_progress
        if gain[0] < 0 or gain[0] == 0 and gain[1] < MIN_PROGRESS_GAIN:
            continue
        key, servant = up.before.entry.key, up.before.servant
        plan.append({
            "servant": servant.name, "key": key, "class_name": servant.class_name, "action": up.action,
            "from_level": up.before.level, "to_level": up.after.level,
            "from_skill_levels": list(servant.skill_levels), "to_skill_levels": list(up.after.servant.skill_levels),
            "from_append2": servant.append2_level, "to_append2": up.after.servant.append2_level,
            "grails": up.grails, "class_advantage": up.counters_boss,
            "projected_win_rate": after.win_rate, "delta_win_rate": round(gain[0], 4),
            "projected_progress": round(after.avg_progress, 4), "delta_progress": round(gain[1], 4),
            "reason": _reason(up, now, after, key in in_party, key in top_support_keys),
        })
    plan.sort(key=lambda p: (-p["delta_win_rate"], -p["delta_progress"]))
    return {"decision": "FARM_AND_LEVEL", "quest": quest_key, "current_win_rate": now.win_rate,
            "current_progress": round(now.avg_progress, 4), "best_party": party, "upgrade_plan": plan}


# --- CLI --------------------------------------------------------------------------------------------------------

def _levels(skills: Sequence[int]) -> str:
    return "/".join(map(str, skills))


def print_report(result: dict[str, Any], win_threshold: float) -> None:
    fight = result["decision"] == "FIGHT"
    print(f"\n[판정] {result['decision']} - {'지금 도전하세요' if fight else '먼저 육성이 필요합니다'}")
    if fight:
        print(f"  예상 승률 {result['win_rate']:.0%} (기준 {win_threshold:.0%}) | 평균 {result['avg_turns']:.1f}턴 클리어")
    else:
        print(f"  예상 승률 {result['current_win_rate']:.0%} (기준 {win_threshold:.0%}) | 적 HP {result['current_progress']:.0%} 제거")
    print("\n[현재 최적 파티]")
    for i, m in enumerate(result["best_party"]):
        level = "프렌드" if m["friend"] else f"Lv.{m['level']}"
        print(f"  {'전열' if m['position'] == 'front' else '후열'} {i % db.FRONT_SIZE + 1}. {m['name']} ({m['class_name']}) {level} "
              f"NP{m['np_level']} 스킬 {_levels(m['skill_levels'])} | 예장: {CRAFT_ESSENCES[m['ce']].name if m['ce'] else '없음'}")
    if fight:
        return
    print("\n[육성 추천] 한 명만 육성했을 때의 예상, 효과가 큰 순서")
    if not result["upgrade_plan"]:
        print("  한 명만 육성해서는 나아지지 않습니다. 새 서번트, 예장 또는 프렌드 서포트(--friends)가 필요합니다.")
    for rank, p in enumerate(result["upgrade_plan"], start=1):
        if p["action"] == "append2":
            what = f"어펜드 2 Lv.{p['from_append2']} → {p['to_append2']}"
        else:
            what = f"Lv.{p['from_level']} → {p['to_level']}, 스킬 {_levels(p['from_skill_levels'])} → {_levels(p['to_skill_levels'])}"
        print(f"  {rank}. {p['servant']} ({p['class_name']}) {what}")
        print(f"     승률 {p['delta_win_rate'] * 100:+.0f}%p, 적 HP 제거 {p['delta_progress'] * 100:+.0f}%p | {p['reason']}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGO pre-fight readiness check and what-if growth planner")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--roster", metavar="JSON", help="Your own servants and CEs, see deck_builder.py --dump-roster-template; "
                                                         '"level" can replace "level_scale"')
    source.add_argument("--sample-roster", action="store_true", help="Demo on a new account with servants of Lv.40 to 60")
    parser.add_argument("--quest", default="camelot_gawain", help="Story quest key, <quest id>/<phase> of a saved story battle or Atlas Academy quest phase JSON")
    parser.add_argument("--win-threshold", type=float, default=0.8, help="Win rate from which to fight, 0 to 1")
    parser.add_argument("--n-eval", type=int, default=5, help="Battles behind every reported win rate")
    parser.add_argument("--budget", type=int, default=SEARCH_BUDGET, help="Number of decks to try")
    parser.add_argument("--max-candidates", type=int, default=MAX_CANDIDATES, help="Servants to raise on paper")
    parser.add_argument("--friends", default="", help="Comma-separated friend supports to choose from, e.g. koyan,waver")
    parser.add_argument("--lookahead", action="store_true", help="Play the reported battles with the turn planner (slow)")
    parser.add_argument("--model", default=None, help=f"Battle model (default: {V7_MODEL} if present)")
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names such as "Mélusine" on a Korean console
    print(f"[퀘스트] {args.quest} | 로스터 {'샘플 (초보 계정)' if args.sample_roster else args.roster}", flush=True)
    start = time.perf_counter()
    try:
        result = plan_quest_attempt(
            SAMPLE_ROSTER if args.sample_roster else args.roster, args.quest, args.model, args.win_threshold, args.n_eval,
            args.lookahead, args.seed, friends=[f.strip() for f in args.friends.split(",") if f.strip()],
            budget=args.budget, max_candidates=args.max_candidates)
    except (OSError, ValueError) as exc:
        sys.exit(f"[오류] {exc}")
    print_report(result, args.win_threshold)
    print(f"\n[완료] {time.perf_counter() - start:.1f}초")


if __name__ == "__main__":
    main()
