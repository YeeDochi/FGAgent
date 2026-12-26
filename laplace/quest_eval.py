"""Evaluate Random vs MaskablePPO on a real FGO story quest.

    python -m laplace.quest_eval --quest data/quest_shinjuku_moriarty.json   # an Atlas Academy quest phase JSON
    python -m laplace.quest_eval --quest lb6_cernunnos                       # a boss of simulator/story_quests.py
    python -m laplace.quest_eval --quest all_story                           # all of those bosses, one table
"""
from __future__ import annotations

import argparse
import os
from collections.abc import Callable, Collection
from pathlib import Path

import numpy as np

from env.fgo_sim_env import FGOSimEnv, get_servant_pool
from simulator import SERVANT_POOL, Servant, load_preset
from simulator.quests import STORY_QUESTS, load_quest, load_quest_rules
from simulator.replay import write_html

ALL_STORY = "all_story"
Policy = Callable[[np.ndarray, np.ndarray], int]


def resolve_quests(quest: str) -> list[str]:
    """What --quest stands for: story quest keys or the path of a quest JSON, all of which load_quest takes."""
    if quest == ALL_STORY:
        return list(STORY_QUESTS)
    if quest not in STORY_QUESTS and not Path(quest).is_file():
        raise FileNotFoundError(f"Quest file not found: {quest}. Story quests: {', '.join(STORY_QUESTS)}, or {ALL_STORY}")
    return [quest]


def parse_party(party_arg: str, np_level: int = 1) -> tuple[list[Servant] | None, str]:
    """Parse --party: either a pool mode or comma-separated preset servant keys."""
    if party_arg in ("atlas_train", "atlas_unseen", "atlas_all", "preset"):
        return None, party_arg
    keys = [k.strip() for k in party_arg.split(",") if k.strip()]
    if not 3 <= len(keys) <= 6:
        raise ValueError(f"Custom party must have 3 to 6 servants, got {len(keys)}")
    unknown = [k for k in keys if k not in SERVANT_POOL]
    if unknown:
        raise ValueError(f"Unknown preset servant(s): {unknown}. Available: {sorted(SERVANT_POOL)}")
    return [load_preset(k, np_level=np_level) for k in keys], "preset"


def print_quest_summary(quest_path: str | Path, waves) -> None:
    print(f"\n[Quest] {quest_path} ({len(waves)} wave(s))")
    for w_i, wave in enumerate(waves, start=1):
        parts = []
        for e in wave:
            bars = f" + Break {list(e.break_bars)}" if e.break_bars else ""
            parts.append(f"{e.name}({e.class_name}, HP {e.max_hp:,}{bars}, Charge {e.charge_max})")
        print(f"  Wave {w_i}: " + " | ".join(parts))


def run_eval(
    policy_fn,
    waves,
    custom_party: list[Servant] | None,
    pool_mode: str,
    episodes: int,
    seed_start: int,
    mystic_code: str,
    field_traits: Collection[str] = (),
    disable_order_change: bool = False,
) -> dict:
    env = FGOSimEnv(
        enable_logging=False,
        custom_party=custom_party,
        custom_waves=waves,
        pool_mode=pool_mode,
        mystic_code_key=mystic_code,
        custom_field_traits=field_traits,
        disable_order_change=disable_order_change,
    )
    wins, turns, rewards, survivors, best_win_seed, best_win_turn = 0, [], [], [], None, 10**9
    for i in range(episodes):
        seed = seed_start + i
        obs, info = env.reset(seed=seed)
        done, ep_rew = False, 0.0
        while not done:
            mask = env.action_masks()
            action = policy_fn(obs, mask)
            obs, reward, terminated, truncated, info = env.step(action)
            ep_rew += reward
            done = terminated or truncated
        rewards.append(ep_rew)
        if info["win"]:
            wins += 1
            t = int(info["turn"])
            turns.append(t)
            survivors.append(int(info["allies_alive"]))
            if t < best_win_turn:
                best_win_turn = t
                best_win_seed = seed
    return {
        "episodes": episodes,
        "wins": wins,
        "win_rate": wins / max(1, episodes) * 100.0,
        "avg_turn": float(np.mean(turns)) if turns else 0.0,
        "min_turn": min(turns) if turns else 0,
        "avg_reward": float(np.mean(rewards)) if rewards else 0.0,
        "avg_survivors": float(np.mean(survivors)) if survivors else 0.0,
        "best_win_seed": best_win_seed,
    }


def record_battle(
    policy_fn,
    waves,
    custom_party: list[Servant] | None,
    pool_mode: str,
    seed: int,
    mystic_code: str,
    replay_out: str,
    field_traits: Collection[str] = (),
    disable_order_change: bool = False,
) -> tuple[bool, int, str]:
    env = FGOSimEnv(
        enable_logging=True,
        record_replay=True,
        custom_party=custom_party,
        custom_waves=waves,
        pool_mode=pool_mode,
        mystic_code_key=mystic_code,
        custom_field_traits=field_traits,
        disable_order_change=disable_order_change,
    )
    obs, info = env.reset(seed=seed)
    done = False
    while not done:
        mask = env.action_masks()
        action = policy_fn(obs, mask)
        obs, _, terminated, truncated, info = env.step(action)
        done = terminated or truncated
    if hasattr(env.eng, "frames"):
        write_html(env.eng.frames, replay_out)
    return bool(info["win"]), int(info["turn"]), env.render()


def load_policy(model_path: str) -> Policy:
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"Model not found: {model_path}")

    from sb3_contrib import MaskablePPO

    import laplace.token_policy  # noqa: F401  (checkpoints name its class)

    model = MaskablePPO.load(
        model_path,
        custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
    )

    def ppo_policy(obs: np.ndarray, mask: np.ndarray) -> int:
        action, _ = model.predict(obs, action_masks=mask, deterministic=True)
        return int(action)

    return ppo_policy


def compare_policies(
    quest: str, ppo_policy: Policy, custom_party: list[Servant] | None, pool_mode: str, args: argparse.Namespace,
) -> tuple[dict, dict]:
    """(random agent, PPO) on the same seeds of one quest."""
    rng = np.random.default_rng(args.seed_start)  # its own, so a quest gives the same numbers alone and in all_story

    def random_policy(_obs: np.ndarray, mask: np.ndarray) -> int:
        return int(rng.choice(np.flatnonzero(mask)))

    waves, rules = load_quest(quest), load_quest_rules(quest)
    rand_res, ppo_res = (
        run_eval(policy, waves, custom_party, pool_mode, args.episodes, args.seed_start, args.mystic_code, **rules)
        for policy in (random_policy, ppo_policy)
    )
    return rand_res, ppo_res


def print_story_table(results: dict[str, tuple[dict, dict]], episodes: int) -> None:
    """One line per boss, and the average win rates."""
    def turns(value: float, spec: str, res: dict) -> str:
        return f"{value:{spec}}T" if res["wins"] else "-"

    print("\n" + "=" * 86)
    print(f" 메인 스토리 보스 벤치마크 (보스당 {episodes}판, 동일 시드)")
    print("=" * 86)
    print(f"{'quest':<22} | {'random win':>10} | {'PPO win':>8} | {'random avg':>10} | {'PPO avg':>8} | {'PPO min':>7} | {'PPO rew':>7}")
    print("-" * 86)
    for key, (rand, ppo) in results.items():
        print(
            f"{key:<22} | {rand['win_rate']:>9.1f}% | {ppo['win_rate']:>7.1f}% | {turns(rand['avg_turn'], '.2f', rand):>10} | "
            f"{turns(ppo['avg_turn'], '.2f', ppo):>8} | {turns(ppo['min_turn'], 'd', ppo):>7} | {ppo['avg_reward']:>7.2f}"
        )
    print("-" * 86)
    rand_avg, ppo_avg = (np.mean([res[i]["win_rate"] for res in results.values()]) for i in (0, 1))
    print(f"{'average':<22} | {rand_avg:>9.1f}% | {ppo_avg:>7.1f}% |")
    print("=" * 86)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Challenge a real Atlas Academy FGO quest with MaskablePPO")
    parser.add_argument(
        "--quest",
        type=str,
        default="data/quest_shinjuku_moriarty.json",
        help=f"Atlas Academy quest phase JSON, story quest key ({', '.join(STORY_QUESTS)}) or {ALL_STORY}",
    )
    parser.add_argument(
        "--party",
        type=str,
        default="cu_chulainn,zhuge_liang,altria_caster,artoria,heracles,mash",
        help="Comma-separated preset keys OR pool mode (atlas_train/atlas_unseen/atlas_all/preset)",
    )
    parser.add_argument("--np-level", type=int, default=1, help="NP level for custom preset party (1~5)")
    parser.add_argument("--mystic-code", type=str, default="combat_uniform", choices=("combat_uniform", "chaldea"))
    parser.add_argument("--model", type=str, default="models/fgo_sim_ppo_v9_best.zip", help="Trained MaskablePPO model")
    parser.add_argument("--episodes", type=int, default=30, help="Number of evaluation seeds")
    parser.add_argument("--seed-start", type=int, default=2000, help="Starting seed")
    parser.add_argument("--replay-out", type=str, default="quest_replay.html", help=f"HTML replay output path; unused with {ALL_STORY}")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    quests = resolve_quests(args.quest)
    custom_party, pool_mode = parse_party(args.party, np_level=args.np_level)
    for quest in quests:
        print_quest_summary(quest, load_quest(quest))
    if custom_party is not None:
        print("  Party  : " + ", ".join(f"{s.name}({s.class_name}, NP{s.np_level})" for s in custom_party))
    else:
        print(f"  Party  : random 6 from pool `{pool_mode}` ({len(get_servant_pool(pool_mode))} servants)")

    ppo_policy = load_policy(args.model)
    results = {quest: compare_policies(quest, ppo_policy, custom_party, pool_mode, args) for quest in quests}
    if args.quest == ALL_STORY:
        print_story_table(results, args.episodes)
        return
    [quest] = quests
    rand_res, ppo_res = results[quest]

    print("\n" + "=" * 72)
    print(f" 스토리 퀘스트 도전 결과 ({args.episodes}판 동일 시드 비교)")
    print("=" * 72)
    print(f"{'지표':<24} | {'랜덤 에이전트':>13} | {'학습된 PPO':>13} | {'변화':>12}")
    print("-" * 72)
    print(
        f"{'승률':<24} | {rand_res['win_rate']:>12.1f}% | "
        f"{ppo_res['win_rate']:>12.1f}% | {ppo_res['win_rate'] - rand_res['win_rate']:>+11.1f}%"
    )
    print(
        f"{'평균 클리어 턴수':<24} | {rand_res['avg_turn']:>12.2f}T | "
        f"{ppo_res['avg_turn']:>12.2f}T | {ppo_res['avg_turn'] - rand_res['avg_turn']:>+11.2f}T"
    )
    print(f"{'최단 클리어 턴수':<24} | {rand_res['min_turn']:>12d}T | {ppo_res['min_turn']:>12d}T |")
    print(
        f"{'평균 리워드':<24} | {rand_res['avg_reward']:>13.2f} | "
        f"{ppo_res['avg_reward']:>13.2f} | {ppo_res['avg_reward'] - rand_res['avg_reward']:>+12.2f}"
    )
    print(
        f"{'승리 시 평균 생존 인원':<24} | {rand_res['avg_survivors']:>12.2f}명 | "
        f"{ppo_res['avg_survivors']:>12.2f}명 |"
    )
    print("=" * 72)

    replay_seed = ppo_res["best_win_seed"] if ppo_res["best_win_seed"] is not None else args.seed_start
    win, turns, _ = record_battle(
        ppo_policy, load_quest(quest), custom_party, pool_mode, replay_seed, args.mystic_code, args.replay_out,
        **load_quest_rules(quest),
    )
    print(
        f"\n[Replay] 시드 {replay_seed} ({'승리' if win else '패배'}, {turns}T) 리플레이 저장 완료: {args.replay_out}"
    )


if __name__ == "__main__":
    main()
