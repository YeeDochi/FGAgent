from __future__ import annotations

import argparse
import csv
import os
import time
from collections import deque
from functools import partial
from typing import Any

import gymnasium as gym
import numpy as np
import torch
from sb3_contrib import MaskablePPO
from sb3_contrib.common.wrappers import ActionMasker
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import VecEnv
from tqdm import tqdm

from env.fgo_env import FGOCombatEnv
from env.fgo_sim_env import FGOSimEnv
from laplace.grouped_vec_env import GroupedVecEnv
from laplace.token_policy import TokenPolicy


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
    newbie_prob: float = 0.0,
    rich_obs: bool = False,
    draft: bool = False,
    box_seed: int = 0,
):
    def _init() -> gym.Env:
        if draft:
            from sheba.draft_env import DraftEnv

            SimEnv = partial(DraftEnv, box_seed=box_seed)
        else:
            SimEnv = FGOSimEnv
        env = (
            SimEnv(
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
                newbie_prob=newbie_prob,
                rich_obs=rich_obs,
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
              device: str = "auto", arch: str = "mlp", n_steps: int = 512, batch_size: int = 256) -> MaskablePPO:
    """Untrained model. The layout of the MLP has to stay as it is for export_onnx.py and bridge_server.py."""
    return MaskablePPO(
        policy=TokenPolicy if arch == "token" else "MlpPolicy",
        env=env,
        learning_rate=linear_schedule(lr, final_value=5e-5),
        n_steps=n_steps,
        batch_size=batch_size,
        n_epochs=10,
        gamma=0.99,
        gae_lambda=0.95,
        clip_range=0.2,
        ent_coef=ent_coef,
        policy_kwargs={} if arch == "token" else dict(net_arch=dict(pi=[256, 256], vf=[256, 256])),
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


def compute_rl_rating(avg_reward: float, avg_turn: float, win_rate_pct: float) -> float:
    """ELO-style skill rating anchored at ~1000 for a random agent (~12 reward, ~12T, ~65% win)."""
    speed_term = max(0.0, (12.0 - avg_turn) * 18.0) if avg_turn > 0 else 0.0
    win_term = (win_rate_pct - 65.0) * 3.0
    return round(1000.0 + (avg_reward - 12.0) * 22.0 + speed_term + win_term, 1)


def save_training_artifacts(
    history: list[tuple[Any, ...]], log_dir: str
) -> tuple[str, str | None]:
    os.makedirs(log_dir, exist_ok=True)
    csv_path = os.path.join(log_dir, "training_history.csv")
    fieldnames = [
        "step",
        "win_rate_pct",
        "avg_clear_turn",
        "avg_reward",
        "rl_rating",
        "policy_loss",
        "value_loss",
        "entropy",
        "approx_kl",
        "explained_variance",
    ]
    tmp_csv = csv_path + ".tmp"
    with open(tmp_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(fieldnames)
        writer.writerows(history)
    try:
        os.replace(tmp_csv, csv_path)
    except OSError:
        pass

    plot_path: str | None = None
    if not history:
        return csv_path, plot_path

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        steps = [row[0] for row in history]
        clear_turns = [row[2] for row in history]
        rewards = [row[3] for row in history]
        ratings = [row[4] if len(row) > 4 else compute_rl_rating(row[3], row[2], row[1]) for row in history]
        p_losses = [row[5] if len(row) > 5 else None for row in history]
        v_losses = [row[6] if len(row) > 6 else None for row in history]
        entropies = [row[7] if len(row) > 7 else None for row in history]
        kls = [row[8] if len(row) > 8 else None for row in history]
        exp_vars = [row[9] if len(row) > 9 else None for row in history]

        plt.style.use("dark_background")
        fig, axes = plt.subplots(2, 3, figsize=(15, 7.6), facecolor="#0b0f17")
        for ax in axes.flat:
            ax.set_facecolor("#111827")
            ax.grid(True, alpha=0.2, color="#64748b")

        def _plot_opt(ax, ys, color, label=None):
            pts = []
            for x, y in zip(steps, ys):
                if y is None or y == "":
                    continue
                fy = float(y)
                if not np.isnan(fy):
                    pts.append((x, fy))
            if pts:
                ax.plot([p[0] for p in pts], [p[1] for p in pts], color=color, linewidth=2, label=label)

        # 1. RL Skill Rating (ELO-style)
        axes[0, 0].plot(steps, ratings, color="#38bdf8", linewidth=2.2)
        axes[0, 0].set_title("RL Skill Rating (ELO-style, Random≈1000)")
        axes[0, 0].set_ylabel("Rating")

        # 2. Value Loss (Critic)
        _plot_opt(axes[0, 1], v_losses, "#f97316")
        axes[0, 1].set_title("Value Loss (Critic Convergence ↓)")
        axes[0, 1].set_ylabel("MSE Loss")

        # 3. Policy Loss & Approx KL
        _plot_opt(axes[0, 2], p_losses, "#a855f7", label="Policy Loss")
        axes[0, 2].set_title("Policy Gradient Loss & KL")
        axes[0, 2].set_ylabel("Policy Loss")
        if any(k is not None for k in kls):
            ax_kl = axes[0, 2].twinx()
            _plot_opt(ax_kl, kls, "#facc15", label="Approx KL")
            ax_kl.set_ylabel("KL", color="#facc15")

        # 4. Explained Variance
        _plot_opt(axes[1, 0], exp_vars, "#22c55e")
        axes[1, 0].axhline(0.0, color="#ef4444", linestyle="--", alpha=0.5)
        axes[1, 0].set_title("Explained Variance (Critic Accuracy → 1.0)")
        axes[1, 0].set_xlabel("Timesteps")
        axes[1, 0].set_ylim(-0.2, 1.05)

        # 5. Policy Entropy
        _plot_opt(axes[1, 1], entropies, "#ec4899")
        axes[1, 1].set_title("Policy Entropy (Exploration → Convergence)")
        axes[1, 1].set_xlabel("Timesteps")

        # 6. Avg Reward & Clear Turns
        axes[1, 2].plot(steps, rewards, color="#14b8a6", linewidth=2, label="Reward")
        axes[1, 2].set_title("Avg Reward & Clear Turns")
        axes[1, 2].set_xlabel("Timesteps")
        axes[1, 2].set_ylabel("Reward", color="#14b8a6")
        ax_t = axes[1, 2].twinx()
        ax_t.plot(steps, clear_turns, color="#fbbf24", linewidth=1.8, linestyle="--", label="Turns")
        ax_t.set_ylabel("Turns ↓", color="#fbbf24")

        fig.suptitle("FGAgent MaskablePPO — RL Diagnostics (ELO · Loss · Entropy · Explained Var)", fontsize=13, fontweight="bold")
        fig.tight_layout()

        plot_path = os.path.join(log_dir, "training_curve.png")
        tmp_png = plot_path + ".tmp.png"
        fig.savefig(tmp_png, dpi=140, facecolor=fig.get_facecolor())
        plt.close(fig)
        try:
            os.replace(tmp_png, plot_path)
        except OSError:
            pass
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
        self.history: list[tuple[Any, ...]] = []
        self.rollout_count: int = 0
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
        rating = compute_rl_rating(avg_rew, avg_turn, win_rate)

        logs = getattr(getattr(self.model, "logger", None), "name_to_value", {}) or {}
        p_loss = logs.get("train/policy_gradient_loss")
        v_loss = logs.get("train/value_loss")
        ent_loss = logs.get("train/entropy_loss")
        entropy = -float(ent_loss) if ent_loss is not None else None
        approx_kl = logs.get("train/approx_kl")
        exp_var = logs.get("train/explained_variance")

        self.history.append(
            (
                self.num_timesteps,
                round(win_rate, 2),
                round(avg_turn, 3),
                round(avg_rew, 4),
                rating,
                round(float(p_loss), 5) if p_loss is not None else "",
                round(float(v_loss), 4) if v_loss is not None else "",
                round(entropy, 4) if entropy is not None else "",
                round(float(approx_kl), 5) if approx_kl is not None else "",
                round(float(exp_var), 4) if exp_var is not None else "",
            )
        )
        self.rollout_count += 1
        if self.rollout_count % 4 == 0:
            save_training_artifacts(self.history, self.log_dir)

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
                elo=f"{rating:.0f}",
                vloss=f"{v_loss:.1f}" if v_loss is not None else "-",
                evar=f"{exp_var:.2f}" if exp_var is not None else "-",
                turn=f"{avg_turn:.2f}T",
                rew=f"{avg_rew:.2f}",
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
    parser.add_argument("--rich-obs", action="store_true",
                        help="Append expected damage, break bars, reserve skills, ... to the observation (env/rich_obs.py)")
    parser.add_argument("--draft", action="store_true",
                        help="Form every party for its quest from a random part of the pool and offered supports (draft_env.py)")
    parser.add_argument("--arch", choices=("mlp", "token"), default="mlp",
                        help="Network of a new model: mlp, or attention over servants, enemies and cards (token_policy.py)")
    parser.add_argument("--n-processes", type=int, default=6,
                        help="Processes that share the environments; about 400 MB each, more than the CPU has cores is a waste")
    parser.add_argument("--n-steps", type=int, default=512, help="Steps per env between updates of a new model")
    parser.add_argument("--batch-size", type=int, default=256, help="Minibatch of a new model; --arch token wants 1024 or more")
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
    parser.add_argument("--newbie-prob", type=float, default=0.0,
                        help="Probability of a new account's party: 1-3 low rarity servants at Lv.1-60, low skills, no CEs or "
                             "appends, in early story quests")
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
        f"field_prob={args.field_prob} | story_boss_prob={args.story_boss_prob} | newbie_prob={args.newbie_prob} | speed_clear={args.speed_clear} | device={args.device} | seed={args.seed}"
        + (f" | resume={args.resume}" if args.resume else "")
    )

    torch.set_num_threads(1)  # the envs need the cores, and the MLP is no faster with more
    n_processes = min(args.n_envs, args.n_processes)
    vec_env = GroupedVecEnv(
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
                args.newbie_prob,
                args.rich_obs,
                args.draft,
                i * n_processes // args.n_envs,
            )
            for i in range(args.n_envs)
        ],
        n_processes,
    )

    if args.resume:
        model = resume_model(args.resume, vec_env, args.lr, args.ent_coef, args.seed, args.device)
        print(f"  Resumed {args.resume} ({model.num_timesteps:,} steps so far) | new stage of {args.timesteps:,} steps, "
              f"lr {args.lr:g} -> 5e-05, ent_coef={args.ent_coef}")
    else:
        model = new_model(vec_env, args.lr, args.ent_coef, args.seed, args.device, args.arch,
                          args.n_steps, args.batch_size)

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
