"""Evaluate Random vs MaskablePPO on a real Atlas Academy FGO story quest JSON."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import numpy as np

from env.fgo_sim_env import FGOSimEnv, get_servant_pool
from simulator import SERVANT_POOL, Servant, load_preset
from simulator.quests import load_quest
from simulator.replay import write_html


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


def print_quest_summary(quest_path: Path, waves) -> None:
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
) -> dict:
    env = FGOSimEnv(
        enable_logging=False,
        custom_party=custom_party,
        custom_waves=waves,
        pool_mode=pool_mode,
        mystic_code_key=mystic_code,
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
) -> tuple[bool, int, str]:
    env = FGOSimEnv(
        enable_logging=True,
        record_replay=True,
        custom_party=custom_party,
        custom_waves=waves,
        pool_mode=pool_mode,
        mystic_code_key=mystic_code,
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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Challenge a real Atlas Academy FGO quest with MaskablePPO")
    parser.add_argument(
        "--quest",
        type=str,
        default="data/quest_shinjuku_moriarty.json",
        help="Path to Atlas Academy quest phase JSON",
    )
    parser.add_argument(
        "--party",
        type=str,
        default="cu_chulainn,zhuge_liang,altria_caster,artoria,heracles,mash",
        help="Comma-separated preset keys OR pool mode (atlas_train/atlas_unseen/atlas_all/preset)",
    )
    parser.add_argument("--np-level", type=int, default=1, help="NP level for custom preset party (1~5)")
    parser.add_argument("--mystic-code", type=str, default="combat_uniform", choices=("combat_uniform", "chaldea"))
    parser.add_argument("--model", type=str, default="models/fgo_sim_ppo_best.zip", help="Trained MaskablePPO model")
    parser.add_argument("--episodes", type=int, default=30, help="Number of evaluation seeds")
    parser.add_argument("--seed-start", type=int, default=2000, help="Starting seed")
    parser.add_argument("--replay-out", type=str, default="quest_replay.html", help="HTML replay output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    quest_path = Path(args.quest)
    if not quest_path.exists():
        raise FileNotFoundError(f"Quest file not found: {quest_path}")

    waves = load_quest(quest_path)
    custom_party, pool_mode = parse_party(args.party, np_level=args.np_level)
    print_quest_summary(quest_path, waves)
    if custom_party is not None:
        print("  Party  : " + ", ".join(f"{s.name}({s.class_name}, NP{s.np_level})" for s in custom_party))
    else:
        print(f"  Party  : random 6 from pool `{pool_mode}` ({len(get_servant_pool(pool_mode))} servants)")

    rng = np.random.default_rng(args.seed_start)

    def random_policy(_obs: np.ndarray, mask: np.ndarray) -> int:
        return int(rng.choice(np.flatnonzero(mask)))

    rand_res = run_eval(
        random_policy, waves, custom_party, pool_mode, args.episodes, args.seed_start, args.mystic_code
    )

    if not os.path.exists(args.model):
        raise FileNotFoundError(f"Model not found: {args.model}")

    from sb3_contrib import MaskablePPO

    model = MaskablePPO.load(
        args.model,
        custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
    )

    def ppo_policy(obs: np.ndarray, mask: np.ndarray) -> int:
        action, _ = model.predict(obs, action_masks=mask, deterministic=True)
        return int(action)

    ppo_res = run_eval(
        ppo_policy, waves, custom_party, pool_mode, args.episodes, args.seed_start, args.mystic_code
    )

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
        ppo_policy, waves, custom_party, pool_mode, replay_seed, args.mystic_code, args.replay_out
    )
    print(
        f"\n[Replay] 시드 {replay_seed} ({'승리' if win else '패배'}, {turns}T) 리플레이 저장 완료: {args.replay_out}"
    )


if __name__ == "__main__":
    main()
