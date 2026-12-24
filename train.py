from __future__ import annotations

import argparse
import csv
import os
import time
from collections import deque

import gymnasium as gym
import numpy as np
from sb3_contrib import MaskablePPO
from sb3_contrib.common.wrappers import ActionMasker
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, VecEnv
from tqdm import tqdm

from env.fgo_env import FGOCombatEnv
from env.fgo_sim_env import FGOSimEnv


def mask_fn(env: gym.Env) -> np.ndarray:
    return env.unwrapped.action_masks()


def make_env(
    seed: int,
    env_mode: str,
    pool_mode: str = "atlas_train",
    break_bar_prob: float = 0.0,
    include_break_obs: bool = False,
    ce_prob: float = 0.0,
    speed_clear_mode: bool = False,
    append_prob: float = 0.0,
    farming_prob: float = 0.0,
    meta_prob: float = 0.0,
    field_prob: float = 0.0,
    story_boss_prob: float = 0.0,
):
    def _init() -> gym.Env:
        env = (
            FGOSimEnv(
                enable_logging=False,
                pool_mode=pool_mode,
                break_bar_prob=break_bar_prob,
                include_break_obs=include_break_obs,
                ce_prob=ce_prob,
                speed_clear_mode=speed_clear_mode,
                append_prob=append_prob,
                farming_prob=farming_prob,
                meta_prob=meta_prob,
                field_prob=field_prob,
                story_boss_prob=story_boss_prob,
            )
            if env_mode == "sim"
            else FGOCombatEnv(enable_logging=False)
        )
        env = Monitor(env)
        env = ActionMasker(env, mask_fn)
        env.reset(seed=seed)
        return env

    return _init


def linear_schedule(initial_value: float, final_value: float = 5e-5):
    def _schedule(progress_remaining: float) -> float:
        return final_value + progress_remaining * (initial_value - final_value)

    return _schedule


def new_model(env: gym.Env | VecEnv, lr: float = 3e-4, ent_coef: float = 0.015, seed: int = 42,
              device: str = "auto") -> MaskablePPO:
    """Untrained model. The network layout has to stay as it is for export_onnx.py and bridge_server.py."""
    return MaskablePPO(
        policy="MlpPolicy",
        env=env,
        learning_rate=linear_schedule(lr, final_value=5e-5),
        n_steps=512,
        batch_size=256,
        n_epochs=10,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.2,
        ent_coef=ent_coef,
        policy_kwargs=dict(net_arch=dict(pi=[256, 256], vf=[256, 256])),
        seed=seed,
        device=device,
        verbose=0,
    )


def resume_model(checkpoint: str, env: VecEnv, lr: float = 3e-4, ent_coef: float = 0.015, seed: int = 42,
                 device: str = "auto") -> MaskablePPO:
    """Model from a .zip checkpoint, ready to train on `env` with a new learning rate schedule."""
    # The env goes through load() and not set_env(), which refuses any other number of envs than the checkpoint had
    return MaskablePPO.load(
        checkpoint,
        env=env,
        device=device,
        custom_objects={
            "learning_rate": linear_schedule(lr, final_value=5e-5),
            "lr_schedule": None,  # rebuilt from learning_rate
            "clip_range": 0.2,
            "ent_coef": ent_coef,
        },
        seed=seed,  # otherwise the checkpoint's, for the envs as well
    )


def save_training_artifacts(
    history: list[tuple[int, float, float, float]], log_dir: str
) -> tuple[str, str | None]:
    os.makedirs(log_dir, exist_ok=True)
    csv_path = os.path.join(log_dir, "training_history.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["step", "win_rate_pct", "avg_clear_turn", "avg_reward"])
        writer.writerows(history)

    plot_path: str | None = None
    if not history:
        return csv_path, plot_path

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        steps = [row[0] for row in history]
        win_rates = [row[1] for row in history]
        clear_turns = [row[2] for row in history]
        rewards = [row[3] for row in history]

        fig, axes = plt.subplots(1, 3, figsize=(15, 4.2))

        axes[0].plot(steps, win_rates, color="#2563eb", linewidth=2)
        axes[0].set_title("Win Rate (Rolling 100)")
        axes[0].set_xlabel("Timesteps")
        axes[0].set_ylabel("Win Rate (%)")
        axes[0].set_ylim(0, 105)
        axes[0].grid(True, alpha=0.3)

        axes[1].plot(steps, clear_turns, color="#16a34a", linewidth=2)
        axes[1].set_title("Avg Clear Turns (Wins)")
        axes[1].set_xlabel("Timesteps")
        axes[1].set_ylabel("Turns")
        axes[1].grid(True, alpha=0.3)

        axes[2].plot(steps, rewards, color="#ea580c", linewidth=2)
        axes[2].set_title("Avg Episode Reward")
        axes[2].set_xlabel("Timesteps")
        axes[2].set_ylabel("Reward")
        axes[2].grid(True, alpha=0.3)

        fig.suptitle("FGAgent MaskablePPO Training Progress", fontsize=13, fontweight="bold")
        fig.tight_layout()

        plot_path = os.path.join(log_dir, "training_curve.png")
        fig.savefig(plot_path, dpi=150)
        plt.close(fig)
    except Exception as exc:
        print(f"[Warning] Failed to save training curve plot: {exc}")

    return csv_path, plot_path


class FGOTrainingCallback(BaseCallback):
    """Live tqdm progress bar + rolling stats + best model checkpoint + curve export."""

    def __init__(
        self,
        total_timesteps: int,
        save_path: str,
        log_dir: str = "logs",
        window_size: int = 100,
        verbose: int = 1,
    ) -> None:
        super().__init__(verbose)
        self.total_timesteps = total_timesteps
        self.save_path = save_path
        self.log_dir = log_dir
        self.window_size = window_size

        self.ep_wins: deque[int] = deque(maxlen=window_size)
        self.ep_clear_turns: deque[int] = deque(maxlen=window_size)
        self.ep_rewards: deque[float] = deque(maxlen=window_size)
        self.history: list[tuple[int, float, float, float]] = []
        self.best_score: float = -1e9
        self.start_time: float = 0.0
        self.pbar: tqdm | None = None
        self.last_pbar_step: int = 0

    def _on_training_start(self) -> None:
        self.start_time = time.time()
        self.last_pbar_step = 0
        self.pbar = tqdm(
            total=self.total_timesteps,
            desc="Training",
            unit="step",
            dynamic_ncols=True,
        )

    def _on_step(self) -> bool:
        dones = self.locals.get("dones", [])
        infos = self.locals.get("infos", [])
        for done, info in zip(dones, infos):
            if done:
                win = 1 if info.get("win", False) else 0
                self.ep_wins.append(win)
                if win:
                    self.ep_clear_turns.append(int(info.get("turn", 0)))
                ep_info = info.get("episode")
                if ep_info is not None:
                    self.ep_rewards.append(float(ep_info["r"]))

        if self.pbar is not None:
            delta = self.num_timesteps - self.last_pbar_step
            if delta > 0:
                self.pbar.update(delta)
                self.last_pbar_step = self.num_timesteps
        return True

    def _on_rollout_end(self) -> None:
        if len(self.ep_wins) == 0:
            return

        win_rate = float(np.mean(self.ep_wins)) * 100.0
        avg_turn = float(np.mean(self.ep_clear_turns)) if self.ep_clear_turns else 0.0
        avg_rew = float(np.mean(self.ep_rewards)) if self.ep_rewards else 0.0

        self.history.append((self.num_timesteps, win_rate, avg_turn, avg_rew))

        if len(self.ep_wins) >= min(50, self.window_size) and avg_rew > self.best_score:
            self.best_score = avg_rew
            os.makedirs(os.path.dirname(self.save_path), exist_ok=True)
            tmp_path = f"{self.save_path}_tmp"
            self.model.save(tmp_path)
            for _ in range(5):
                try:
                    os.replace(f"{tmp_path}.zip", f"{self.save_path}.zip")
                    break
                except OSError:
                    time.sleep(0.1)

        if self.pbar is not None:
            self.pbar.set_postfix(
                win=f"{win_rate:.1f}%",
                turn=f"{avg_turn:.2f}T",
                rew=f"{avg_rew:.2f}",
                best=f"{self.best_score:.2f}" if self.best_score > -1e8 else "-",
            )

    def _on_training_end(self) -> None:
        if self.pbar is not None:
            self.pbar.close()
        csv_path, plot_path = save_training_artifacts(self.history, self.log_dir)
        elapsed = time.time() - self.start_time
        print(f"\nTraining finished in {elapsed:.1f}s")
        print(f"  Metrics CSV : {csv_path}")
        if plot_path:
            print(f"  Curve Plot  : {plot_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train MaskablePPO on FGO environment")
    parser.add_argument("--env", choices=("sim", "mvp"), default="sim", help="sim=real simulator, mvp=lightweight")
    parser.add_argument(
        "--pool",
        choices=("atlas_train", "atlas_all", "atlas_na_train", "atlas_na_all", "preset"),
        default="atlas_train",
        help="Servant pool for sim mode (atlas_na_train=360 NA servants, atlas_train=45 servants)",
    )
    parser.add_argument("--resume", type=str, default=None,
                        help="Continue from this MaskablePPO .zip (e.g. from bc_pretrain.py) instead of a new model")
    parser.add_argument("--timesteps", type=int, default=400_000, help="Total training timesteps")
    parser.add_argument("--n-envs", type=int, default=8, help="Number of parallel environments")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--lr", type=float, default=3e-4, help="Initial learning rate")
    parser.add_argument("--ent-coef", type=float, default=0.015, help="Entropy coefficient")
    parser.add_argument("--save-dir", type=str, default="models", help="Directory to save models")
    parser.add_argument("--save-prefix", type=str, default=None, help="Custom model filename prefix")
    parser.add_argument("--log-dir", type=str, default="logs", help="Directory for CSV/plot logs")
    parser.add_argument("--break-bar-prob", type=float, default=0.0, help="Probability of break bar on final boss")
    parser.add_argument("--include-break-obs", action="store_true", help="Include break-bar count in observation (341d)")
    parser.add_argument("--ce-prob", type=float, default=0.0, help="Probability of equipping a random Craft Essence")
    parser.add_argument("--append-prob", type=float, default=0.0,
                        help="Probability per servant of Append 2 (Lv.10), and separately of Append 5 (Lv.1-10)")
    parser.add_argument("--farming-prob", type=float, default=0.0,
                        help="Probability of generating 3T-clearable farming HP quests")
    parser.add_argument("--meta-prob", type=float, default=0.0,
                        help="Probability of a farming party: 1-DPS Buster/Arts/Quick system, 2-DPS multi-core or 3-DPS relay")
    parser.add_argument("--field-prob", type=float, default=0.0,
                        help="Probability of a battlefield with 1-2 field traits (sunlight, shore, city, forest, burning)")
    parser.add_argument("--story-boss-prob", type=float, default=0.0,
                        help="Probability of a main story boss quest, with its real battlefield and Order Change ban")
    parser.add_argument("--speed-clear", action="store_true", help="Enable minimum-turn (N-wave N-turn) speed-clear rewards")
    parser.add_argument("--device", type=str, default="auto", help="Torch device (auto/cuda/cpu)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.makedirs(args.save_dir, exist_ok=True)
    prefix = args.save_prefix or ("fgo_sim_ppo" if args.env == "sim" else "fgo_ppo")
    best_model_path = os.path.join(args.save_dir, f"{prefix}_best")
    final_model_path = os.path.join(args.save_dir, f"{prefix}_final")

    if args.resume:
        if not args.resume.endswith(".zip"):
            args.resume += ".zip"  # may be left out, as in SB3
        if not os.path.isfile(args.resume):
            raise SystemExit(f"--resume: no such checkpoint: {args.resume}")
        if os.path.abspath(args.resume) in (os.path.abspath(f"{p}.zip") for p in (best_model_path, final_model_path)):
            print(f"[Warning] This run will overwrite {args.resume}, the checkpoint it resumes. "
                  "Use another --save-prefix to keep it.")

    print(
        f"{'Resuming' if args.resume else 'Starting'} MaskablePPO training | env={args.env} | pool={args.pool} | "
        f"timesteps={args.timesteps:,} | n_envs={args.n_envs} | break_prob={args.break_bar_prob} | ce_prob={args.ce_prob} | "
        f"append_prob={args.append_prob} | farming_prob={args.farming_prob} | meta_prob={args.meta_prob} | "
        f"field_prob={args.field_prob} | story_boss_prob={args.story_boss_prob} | speed_clear={args.speed_clear} | device={args.device} | seed={args.seed}"
        + (f" | resume={args.resume}" if args.resume else "")
    )

    vec_env = DummyVecEnv(
        [
            make_env(
                args.seed + i,
                args.env,
                args.pool,
                args.break_bar_prob,
                args.include_break_obs,
                args.ce_prob,
                args.speed_clear,
                args.append_prob,
                args.farming_prob,
                args.meta_prob,
                args.field_prob,
                args.story_boss_prob,
            )
            for i in range(args.n_envs)
        ]
    )

    if args.resume:
        model = resume_model(args.resume, vec_env, args.lr, args.ent_coef, args.seed, args.device)
        print(f"  Resumed {args.resume} ({model.num_timesteps:,} steps so far) | new stage of {args.timesteps:,} steps, "
              f"lr {args.lr:g} -> 5e-05, ent_coef={args.ent_coef}")
    else:
        model = new_model(vec_env, args.lr, args.ent_coef, args.seed, args.device)

    callback = FGOTrainingCallback(
        total_timesteps=args.timesteps,
        save_path=best_model_path,
        log_dir=args.log_dir,
        window_size=100,
    )

    model.learn(total_timesteps=args.timesteps, callback=callback, reset_num_timesteps=True)
    model.save(final_model_path)
    vec_env.close()

    print(f"  Best model  : {best_model_path}.zip")
    print(f"  Final model : {final_model_path}.zip")


if __name__ == "__main__":
    main()
