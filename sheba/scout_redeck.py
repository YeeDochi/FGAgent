"""Clears an unknown quest in two tries: scout it, build a deck against the enemies that were seen, and retry.

Only waves the scout team reached count as seen. If it falls early, the new deck is built for those waves alone.

    python -m sheba.scout_redeck --trace traces_live/<battle_id>.jsonl --roster my_roster.json   # after a recorded battle
    python -m sheba.scout_redeck --quest data/quest_shinjuku_moriarty.json --roster-size 18 --budget 25   # all simulated
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from sheba import deck_builder as db
from server.advisor import DEFAULT_MODEL, PolicyRunner
from server.bridge_server import DEFAULT_ENEMY_HP
from env.fgo_sim_env import NUM_ENEMY_SLOTS, FGOSimEnv
from trismegistus.orchestrator import load_account
from laplace.quest_eval import print_quest_summary
from simulator import CRAFT_ESSENCES, Enemy, Servant, load_quest
from simulator.formulas import CLASS_ATK_MOD
from simulator.quests import load_quest_rules
from server.web_advisor import read_trace

DEFAULT_ENEMY_ATK = 10_000  # not on the screen, so traces rarely have it; the advisor assumes the same
RETRY_SEED_OFFSET = 2_000_000  # the retry is a battle that neither the search nor its finals have played


# --- Traces -----------------------------------------------------------------------------------------------------

def _same_enemy(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two sightings can be one enemy. A name or class that was not read fits any other."""
    if a.get("name") and b.get("name") and a["name"] != b["name"]:
        return False
    classes = {e.get("class_name") for e in (a, b)} & CLASS_ATK_MOD.keys()
    return len(classes) < 2


def _add_sightings(known: list[list[dict[str, Any]]], enemies: list[dict[str, Any]]) -> None:
    """Add the enemies of one request to those known of the wave, each with all its sightings.

    The client may leave out dead enemies, which shifts the others, and an enemy can be replaced by another one.
    """
    free = list(range(len(known)))
    for i, enemy in enumerate(enemies):
        place = enemy.get("slot", i)
        fits = [k for k in free if all(_same_enemy(seen, enemy) for seen in known[k])]
        if fits:
            k = place if place in fits else fits[0]
            free.remove(k)
            known[k].append(enemy)
        else:
            known.append([enemy])


def _merge_sightings(sightings: list[dict[str, Any]], place: int) -> Enemy:
    """The enemy as it was at the start of the battle."""
    # A broken bar disappears from the list and max_hp becomes that of the next one, so the most bars are the start
    bars = max((s.get("break_bars") or [] for s in sightings), key=len)
    unbroken = [s for s in sightings if len(s.get("break_bars") or []) == len(bars)]
    # The harness raises max_hp to the HP it reads, so with a wrong config it falls again as the enemy takes damage
    hp = max(int(s.get(key) or 0) for s in unbroken for key in ("max_hp", "hp"))
    return Enemy(
        name=next((s["name"] for s in sightings if s.get("name")), f"Enemy{place}"),
        class_name=next((s["class_name"] for s in sightings if s.get("class_name") in CLASS_ATK_MOD), "shielder"),
        max_hp=hp or DEFAULT_ENEMY_HP,
        atk=max(int(s.get("atk") or 0) for s in sightings) or DEFAULT_ENEMY_ATK,
        charge_max=max((int(s["charge_max"]) for s in sightings if s.get("charge_max") is not None), default=3),
        np_aoe=any(s.get("np_aoe") for s in sightings),
        break_bars=tuple(int(b) for b in bars),
    )


def extract_waves_from_trace(jsonl_path: str | Path) -> list[list[Enemy]]:
    """The enemy waves seen in a battle recorded by `bridge_server.py --record-dir`, at full health.

    Upcoming waves that a request only announces ("remaining_waves") are not included. Of several battles in one file
    (clients without a battle_id share "default.jsonl") the last one is read. Lines cut short are skipped. Raises
    ValueError if no enemy was seen.
    """
    waves: dict[int, list[list[dict[str, Any]]]] = {}
    wave = turn = 1
    for _, entry in read_trace(jsonl_path)[0]:
        request = entry["request"]
        previous = wave, turn
        wave, turn = int(request.get("wave") or 1), int(request.get("turn") or turn)
        if wave < previous[0] or turn < previous[1]:  # neither ever goes back within a battle
            waves = {}
        _add_sightings(waves.setdefault(wave, []), request.get("enemies") or [])

    found = []
    for _, known in sorted(waves.items()):
        enemies = [_merge_sightings(sightings, i) for i, sightings in enumerate(known)]
        # Replacements become a wave of their own, as in load_quest: the simulator fields three enemies at a time
        found += [enemies[i:i + NUM_ENEMY_SLOTS] for i in range(0, len(enemies), NUM_ENEMY_SLOTS)]
    if not found:
        raise ValueError(f"no enemies in {jsonl_path}")
    return found


# --- Scout, re-deck, retry --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class BattleResult:
    party: list[Servant]  # with CEs
    win: bool
    turns: int
    waves_seen: int
    survivors: int
    progress: float  # share of the quest's enemy HP removed, 0..1


def play_quest(
    party: Sequence[Servant], waves: list[list[Enemy]], runner: PolicyRunner, seed: int = 0,
    field_traits: Collection[str] = (), disable_order_change: bool = False,
) -> BattleResult:
    """One battle played by the battle model."""
    env = FGOSimEnv(custom_party=list(party), custom_waves=waves, mystic_code_key=db.MYSTIC_CODE,
                    custom_field_traits=field_traits, disable_order_change=disable_order_change,
                    rich_obs=runner.rich_obs)
    obs, info = env.reset(seed=seed)
    done = False
    while not done:
        obs, _, terminated, truncated, info = env.step(int(np.argmax(runner.action_probs(obs, info["action_mask"]))))
        done = terminated or truncated
    return BattleResult(list(party), info["win"], info["turn"], env.eng.wave_idx + 1, info["allies_alive"],
                        db._progress(env, db._total_hp(waves)))


def balanced_scout_deck(roster: Sequence[db.RosterEntry], ce_pool: Sequence[str]) -> db.DeckCandidate:
    """A team for a quest nobody knows: three damage dealers of different classes, if there are, and three supports."""
    db._check_inputs(roster, ce_pool)
    # Shielders are neutral to every class, so this measures all-round strength against mobs and a boss
    typical = [[Enemy(name="?", class_name="shielder", max_hp=hp, atk=DEFAULT_ENEMY_ATK)] * n for hp, n in ((40_000, 3), (200_000, 1))]
    dps_scores = [db._dps_score(r.servant, typical) for r in roster]
    support_scores = [db._support_score(r.servant) for r in roster]
    keys: set[str] = set()
    classes: set[str] = set()

    def pick(scores: Sequence[float], new_class: bool = False) -> int:
        free = [i for i, r in enumerate(roster) if r.key not in keys]
        fresh = [i for i in free if roster[i].servant.class_name not in classes] if new_class else []
        best = max(fresh or free, key=lambda i: scores[i])
        keys.add(roster[best].key)
        classes.add(roster[best].servant.class_name)
        return best

    dps = [pick(dps_scores, new_class=True) for _ in range(3)]
    supports = [pick(support_scores) for _ in range(3)]
    members = (*dps[:2], supports[0], dps[2], *supports[1:])
    return db._to_candidate((members, db._assign_ces(members, dps, roster, ce_pool)), roster)


def run_scout_and_redeck(
    true_waves: list[list[Enemy]], roster: Sequence[db.RosterEntry], ce_pool: Sequence[str], runner: PolicyRunner, *,
    scout_party: Sequence[Servant] | None = None, deck_budget: int = 30, seed: int = 0, **rules: Any,
) -> dict[str, Any]:
    """Play `true_waves` with a scout team; if it loses, build a deck against the waves it saw and try once more.

    `scout_party` comes with its CEs equipped; the default is balanced_scout_deck. A wave counts as seen, with all
    break bars, as soon as the scouts enter it. `rules` of the quest, from quests.load_quest_rules, hold for every battle,
    also while searching. The report has

    - status: "won_on_scout", "won_on_retry" or "lost_on_retry"
    - scout_result, retry_result: BattleResult; retry_result is None if there was no retry
    - observed_waves, observed_waves_count: what the scouts saw
    - recommended_deck: DeckEval of the new deck, with its results against the observed waves; None without a retry
    """
    db._check_inputs(roster, ce_pool)  # not only after the scout run
    if scout_party is None:
        scout_party = balanced_scout_deck(roster, ce_pool).equipped()
    scout = play_quest(scout_party, true_waves, runner, seed, **rules)
    observed = true_waves[:scout.waves_seen]
    report: dict[str, Any] = {
        "status": "won_on_scout", "scout_result": scout, "observed_waves": observed, "observed_waves_count": len(observed),
        "recommended_deck": None, "retry_result": None,
    }
    if scout.win:
        return report
    best = db.search_best_deck(roster, ce_pool, observed, runner, budget=deck_budget, seed=seed, **rules)[0]
    retry = play_quest(best.candidate.equipped(), true_waves, runner, seed + RETRY_SEED_OFFSET, **rules)
    return report | {"status": "won_on_retry" if retry.win else "lost_on_retry", "recommended_deck": best,
                     "retry_result": retry}


# --- CLI --------------------------------------------------------------------------------------------------------

def _print_battle(title: str, result: BattleResult, n_waves: int) -> None:
    print(f"\n[{title}] {'승리' if result.win else '패배'} | {result.turns}턴 | 도달 웨이브 {result.waves_seen}/{n_waves} | "
          f"적 HP {result.progress * 100:.0f}% 제거 | 생존 {result.survivors}명")
    for s in result.party:
        print(f"  {s.name} ({s.class_name}) NP{s.np_level} | 예장: {s.ce.name if s.ce else '없음'}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scout an unknown FGO quest, build a counter deck and retry")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--trace", metavar="JSONL", help="Battle recorded by bridge_server.py --record-dir: build a deck against it")
    source.add_argument("--quest", metavar="JSON", help="Atlas Academy quest phase or story quest key: simulate scouting, re-decking and the retry")
    parser.add_argument("--roster", default=None, metavar="JSON",
                        help="Your own servants and CEs: a roster.json of the harness, or see deck_builder.py --dump-roster-template "
                             "(default: a random box)")
    parser.add_argument("--roster-size", type=int, default=18, help="Servants in the random box; unused with --roster")
    parser.add_argument("--budget", type=int, default=30, help="Number of decks to try")
    parser.add_argument("--model", default=None, help=f"Battle model (default: {DEFAULT_MODEL})")
    parser.add_argument("--seed", type=int, default=0, help="Seed of the random box, the battles and the search")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # names such as "Mélusine" on a Korean console
    path = Path(args.trace or args.quest)
    try:
        waves = extract_waves_from_trace(path) if args.trace else load_quest(path)
        rules = {} if args.trace else load_quest_rules(path)  # a trace does not tell what the battlefield is
    except (OSError, ValueError) as exc:
        sys.exit(f"[오류] 적 정보를 읽을 수 없습니다: {path}: {exc}")
    if args.roster:
        try:
            account, ce_pool = load_account(args.roster)
            roster = [owned.entry for owned in account]
        except (OSError, ValueError) as exc:
            sys.exit(f"[오류] 로스터를 읽을 수 없습니다: {args.roster}: {exc}")
    else:
        roster, ce_pool = db.sample_random_roster(args.roster_size, args.seed), list(CRAFT_ESSENCES)
    model = args.model or db.default_model()
    runner = PolicyRunner(model)

    print_quest_summary(path, waves)
    print(f"[탐색] {'보유 서번트' if args.roster else '무작위 박스'} {len(roster)}기, 예장 {len(ce_pool)}장, "
          f"후보 {args.budget}덱, 모델 {model}")

    if args.trace:
        total = int(read_trace(path)[0][-1][1]["request"].get("total_waves") or 0)
        if len(waves) < total:
            print(f"[주의] 전체 {total}웨이브 중 {len(waves)}웨이브만 관측되어, 관측된 웨이브만 기준으로 편성합니다.")
        for rank, result in enumerate(db.search_best_deck(roster, ce_pool, waves, runner, budget=args.budget, seed=args.seed), 1):
            db._print_result(rank, result)
        return

    report = run_scout_and_redeck(waves, roster, ce_pool, runner, deck_budget=args.budget, seed=args.seed, **rules)
    _print_battle("정찰", report["scout_result"], len(waves))
    if report["retry_result"]:
        print(f"\n[재편성] 관측한 {report['observed_waves_count']}웨이브 기준 추천 덱")
        db._print_result(1, report["recommended_deck"])
        _print_battle("재도전", report["retry_result"], len(waves))
    print(f"\n[결과] {report['status']}")


if __name__ == "__main__":
    main()
