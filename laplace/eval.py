from __future__ import annotations

import argparse
import os
from dataclasses import dataclass, field

import numpy as np

from env.fgo_env import FGOCombatEnv
from env.fgo_sim_env import FGOSimEnv
from simulator.replay import write_html


@dataclass
class EvalStats:
    episodes: int = 0
    wins: int = 0
    clear_turns: list[int] = field(default_factory=list)
    rewards: list[float] = field(default_factory=list)
    survivors_on_win: list[int] = field(default_factory=list)
    order_changes: int = 0
    by_wave: dict[int, dict[str, list[int] | int]] = field(
        default_factory=lambda: {
            1: {"total": 0, "wins": 0, "turns": []},
            2: {"total": 0, "wins": 0, "turns": []},
            3: {"total": 0, "wins": 0, "turns": []},
        }
    )

    @property
    def win_rate(self) -> float:
        return (self.wins / self.episodes * 100.0) if self.episodes else 0.0

    @property
    def avg_clear_turn(self) -> float:
        return float(np.mean(self.clear_turns)) if self.clear_turns else 0.0

    @property
    def avg_reward(self) -> float:
        return float(np.mean(self.rewards)) if self.rewards else 0.0

    @property
    def avg_survivors(self) -> float:
        return float(np.mean(self.survivors_on_win)) if self.survivors_on_win else 0.0


def evaluate_policy(
    policy_fn,
    env_mode: str = "sim",
    pool_mode: str = "atlas_train",
    n_episodes: int = 100,
    seed_start: int = 1000,
) -> EvalStats:
    env = (
        FGOSimEnv(enable_logging=False, pool_mode=pool_mode)
        if env_mode == "sim"
        else FGOCombatEnv(enable_logging=False)
    )
    stats = EvalStats()

    for i in range(n_episodes):
        obs, info = env.reset(seed=seed_start + i)
        done = False
        ep_reward = 0.0

        while not done:
            mask = env.action_masks()
            action = policy_fn(obs, mask)
            if env_mode == "sim" and 36 <= action < 45:
                stats.order_changes += 1
            obs, reward, terminated, truncated, info = env.step(action)
            ep_reward += reward
            done = terminated or truncated

        tw = int(info["total_waves"])
        stats.episodes += 1
        stats.rewards.append(ep_reward)
        stats.by_wave[tw]["total"] += 1

        if info["win"]:
            stats.wins += 1
            stats.clear_turns.append(int(info["turn"]))
            stats.survivors_on_win.append(int(info["allies_alive"]))
            stats.by_wave[tw]["wins"] += 1
            stats.by_wave[tw]["turns"].append(int(info["turn"]))

    return stats


def print_comparison(rand_stats: EvalStats, ppo_stats: EvalStats | None, env_mode: str) -> None:
    title = "실제 FGO 시뮬레이터 (6인+오첸+예장)" if env_mode == "sim" else "경량 MVP 환경"
    print("\n" + "=" * 74)
    print(f" {title} 평가 결과 ({rand_stats.episodes}판 동일 시드 비교)")
    print("=" * 74)

    if ppo_stats is None:
        print(f"{'지표':<24} | {'랜덤 에이전트':>16}")
        print("-" * 46)
        print(f"{'전체 승률':<24} | {rand_stats.win_rate:>15.1f}%")
        print(f"{'평균 클리어 턴수':<24} | {rand_stats.avg_clear_turn:>15.2f}T")
        print(f"{'평균 리워드':<24} | {rand_stats.avg_reward:>16.2f}")
        print(f"{'승리 시 평균 생존 인원':<24} | {rand_stats.avg_survivors:>15.2f}명")
        return

    wr_diff = ppo_stats.win_rate - rand_stats.win_rate
    turn_diff = ppo_stats.avg_clear_turn - rand_stats.avg_clear_turn
    rew_diff = ppo_stats.avg_reward - rand_stats.avg_reward

    print(f"{'지표':<24} | {'랜덤 에이전트':>13} | {'학습된 PPO':>13} | {'변화':>12}")
    print("-" * 74)
    print(
        f"{'전체 승률':<24} | {rand_stats.win_rate:>12.1f}% | "
        f"{ppo_stats.win_rate:>12.1f}% | {wr_diff:>+11.1f}%"
    )
    print(
        f"{'평균 클리어 턴수':<24} | {rand_stats.avg_clear_turn:>12.2f}T | "
        f"{ppo_stats.avg_clear_turn:>12.2f}T | {turn_diff:>+11.2f}T"
    )
    print(
        f"{'평균 리워드':<24} | {rand_stats.avg_reward:>13.2f} | "
        f"{ppo_stats.avg_reward:>13.2f} | {rew_diff:>+12.2f}"
    )
    print(
        f"{'승리 시 평균 생존 인원':<24} | {rand_stats.avg_survivors:>12.2f}명 | "
        f"{ppo_stats.avg_survivors:>12.2f}명 |"
    )
    if env_mode == "sim":
        print(
            f"{'100판 오더체인지 횟수':<24} | {rand_stats.order_changes:>12d}회 | "
            f"{ppo_stats.order_changes:>12d}회 |"
        )

    print("\n[웨이브 수별 세부 결과]")
    print(f"{'웨이브':<10} | {'랜덤 승률 (평균 턴)':>22} | {'PPO 승률 (평균 턴)':>22}")
    print("-" * 62)
    for w in (1, 2, 3):
        rw = rand_stats.by_wave[w]
        pw = ppo_stats.by_wave[w]
        r_wr = rw["wins"] / max(1, rw["total"]) * 100.0
        p_wr = pw["wins"] / max(1, pw["total"]) * 100.0
        r_t = float(np.mean(rw["turns"])) if rw["turns"] else 0.0
        p_t = float(np.mean(pw["turns"])) if pw["turns"] else 0.0
        print(
            f"{w}웨이브     | {r_wr:>6.1f}% ({r_t:>5.2f}T)      | "
            f"{p_wr:>6.1f}% ({p_t:>5.2f}T)"
        )
    print("=" * 74)


def run_demo_battle(
    policy_fn,
    label: str,
    env_mode: str,
    pool_mode: str,
    demo_waves: int | None,
    seed: int,
    replay_out: str | None,
) -> None:
    if env_mode == "sim":
        env = FGOSimEnv(
            enable_logging=True,
            record_replay=bool(replay_out),
            fixed_total_waves=demo_waves,
            pool_mode=pool_mode,
        )
    else:
        env = FGOCombatEnv(enable_logging=True, fixed_total_waves=demo_waves)

    obs, info = env.reset(seed=seed)
    done = False
    ep_reward = 0.0

    while not done:
        mask = env.action_masks()
        action = policy_fn(obs, mask)
        obs, reward, terminated, truncated, info = env.step(action)
        ep_reward += reward
        done = terminated or truncated

    print(f"\n{'#' * 74}")
    print(f" [{label}] 1판 전투 로그 (seed={seed}, 결과={'승리' if info['win'] else '패배'}, 턴={info['turn']}T, 리워드={ep_reward:.2f})")
    print(f"{'#' * 74}")
    print(env.render())

    if env_mode == "sim" and replay_out and hasattr(env.eng, "frames"):
        write_html(env.eng.frames, replay_out)
        print(f"\n[Replay] 인터랙티브 웹 리플레이 저장 완료: {replay_out}")
        print(f"         PowerShell에서 `start {replay_out}` 로 열어보세요!")


def resolve_model_path(explicit_path: str | None, env_mode: str) -> str | None:
    if explicit_path:
        return explicit_path
    # A model just trained without --save-prefix comes before the one in the repository
    prefix, shipped = (("fgo_sim_ppo", "models/fgo_sim_ppo_v9_best.zip") if env_mode == "sim"
                       else ("fgo_ppo", "models/archive/fgo_ppo_best.zip"))
    for candidate in (f"models/{prefix}_best.zip", f"models/{prefix}_final.zip", shipped):
        if os.path.exists(candidate):
            return candidate
    return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate Random vs MaskablePPO on FGO environment")
    parser.add_argument("--env", choices=("sim", "mvp"), default="sim", help="sim=real simulator, mvp=lightweight")
    parser.add_argument(
        "--pool",
        choices=("atlas_train", "atlas_unseen", "atlas_all", "atlas_na_train", "atlas_na_unseen", "atlas_na_all", "preset"),
        default="atlas_unseen",
        help="Servant pool to evaluate on (atlas_na_unseen = 63 held-out NA servants!)",
    )
    parser.add_argument("--model", type=str, default=None, help="Path to trained MaskablePPO .zip model")
    parser.add_argument("--episodes", type=int, default=100, help="Number of evaluation episodes")
    parser.add_argument("--seed-start", type=int, default=1000, help="Starting seed for evaluation")
    parser.add_argument("--demo-waves", type=int, default=3, help="Wave count for 1-game battle log (1~3)")
    parser.add_argument("--demo-seed", type=int, default=2026, help="Seed for 1-game battle log")
    parser.add_argument("--replay-out", type=str, default="ppo_replay.html", help="HTML replay output path (sim mode)")
    parser.add_argument("--random-only", action="store_true", help="Only evaluate random agent (skip PPO)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rng = np.random.default_rng(args.seed_start)

    def random_policy(_obs: np.ndarray, mask: np.ndarray) -> int:
        return int(rng.choice(np.flatnonzero(mask)))

    rand_stats = evaluate_policy(
        random_policy, env_mode=args.env, pool_mode=args.pool, n_episodes=args.episodes, seed_start=args.seed_start
    )

    if args.random_only:
        print_comparison(rand_stats, None, args.env)
        run_demo_battle(
            random_policy, "랜덤 에이전트", args.env, args.pool, args.demo_waves, args.demo_seed, args.replay_out
        )
        return

    model_path = resolve_model_path(args.model, args.env)
    if model_path is None or not os.path.exists(model_path):
        raise FileNotFoundError(
            f"학습된 모델 파일을 찾을 수 없습니다. 먼저 `python -m laplace.train --env {args.env}`를 실행하거나 "
            "`--model <경로>`를 지정해 주세요."
        )

    from sb3_contrib import MaskablePPO

    import laplace.token_policy  # noqa: F401  (checkpoints name its class)

    print(f"Loading MaskablePPO model from: {model_path} (pool={args.pool})")
    model = MaskablePPO.load(
        model_path,
        custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
    )

    def ppo_policy(obs: np.ndarray, mask: np.ndarray) -> int:
        action, _ = model.predict(obs, action_masks=mask, deterministic=True)
        return int(action)

    ppo_stats = evaluate_policy(
        ppo_policy, env_mode=args.env, pool_mode=args.pool, n_episodes=args.episodes, seed_start=args.seed_start
    )
    print_comparison(rand_stats, ppo_stats, args.env)
    run_demo_battle(
        ppo_policy,
        f"학습된 MaskablePPO 에이전트 ({args.pool})",
        args.env,
        args.pool,
        args.demo_waves,
        args.demo_seed,
        args.replay_out,
    )


if __name__ == "__main__":
    main()
