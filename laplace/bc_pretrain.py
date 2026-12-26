"""Behavioral cloning warm start: teach a fresh policy the turns the lookahead planner plays, before PPO refines it.

The planner (`lookahead.plan_turn_with_lookahead`) plays the farming parties of `--meta-prob` through farming quests.
Battles it wins fast enough become a dataset of (observation, action mask, action, return), and a new MaskablePPO policy
is trained to imitate them. The checkpoint works like any other: `train.py --resume`, `export_onnx.py`, `advisor.py`.

    python -m laplace.bc_pretrain --episodes 2000 --save-dataset data/bc_demos.npz --save models/fgo_sim_bc_init
    python -m laplace.bc_pretrain --load-dataset data/bc_demos.npz --epochs 50 --device cuda
    python -m laplace.train --resume models/fgo_sim_bc_init.zip --pool atlas_na_train --meta-prob 1.0 --farming-prob 1.0 \
        --append-prob 0.8 --ce-prob 0.9 --field-prob 0.3 --speed-clear --save-prefix fgo_sim_ppo_bc

The critic learns the discounted return of every step along the way, so that PPO does not start with a random one. It has
only seen the planner's own wins, which makes it an optimist about a policy that plays worse.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import numpy as np
import torch
import torch.nn.functional as F
from sb3_contrib import MaskablePPO
from tqdm import tqdm

from server.advisor import PolicyRunner, resolve_default_model
from env.fgo_sim_env import NUM_ACTIONS, OBS_DIM, FGOSimEnv
from laplace.lookahead import MAX_HORIZON, plan_turn_with_lookahead
from laplace.train import new_model

# What the demonstrations are played on
DEMO_ENV = dict(
    pool_mode="atlas_na_train", meta_prob=1.0, farming_prob=1.0, append_prob=0.8, ce_prob=0.9, field_prob=0.3,
    speed_clear_mode=True,
)
GAMMA = 0.99  # the same as in train.new_model, or the critic would learn something PPO does not want from it


# --- Demonstrations ---------------------------------------------------------------------------------------------

class Demos(NamedTuple):
    """One row per action, in the order they were played."""
    obs: np.ndarray  # float32 [N, OBS_DIM]
    masks: np.ndarray  # bool [N, NUM_ACTIONS]
    actions: np.ndarray  # int64 [N]
    episodes: np.ndarray  # int64 [N], which battle the row is from
    returns: np.ndarray | None = None  # float32 [N], discounted rewards from this action on; None in old datasets


def discounted_returns(rewards: list[float], gamma: float = GAMMA) -> np.ndarray:
    """Return-to-go of every step of one battle that was played to the end."""
    returns = np.zeros(len(rewards), dtype=np.float32)
    total = 0.0
    for t in range(len(rewards) - 1, -1, -1):
        total = rewards[t] + gamma * total
        returns[t] = total
    return returns


def _play_episode(env: FGOSimEnv, runner: PolicyRunner, seed: int, extra_turns: int | None, num_candidates: int,
                  horizon_turns: int) -> tuple[str, list[tuple[np.ndarray, np.ndarray, int, float]]]:
    """Let the planner play one battle. Returns "win", "loss" or "slow", and every (obs, mask, action, reward) of it.

    "slow" battles went past the turn limit and are not played to the end; without a limit there are none.
    """
    obs, info = env.reset(seed=seed)
    limit = None if extra_turns is None else info["total_waves"] + extra_turns
    steps = []
    done = False
    while not done:
        if limit is not None and env.eng.turn > limit:
            return "slow", steps
        for action in plan_turn_with_lookahead(
                env, runner, num_candidates=num_candidates, horizon_turns=horizon_turns, seed=seed):
            mask = info["action_mask"]
            if done or not mask[action]:
                break  # a skill effect went differently than planned: plan the rest of the turn again
            before = obs
            obs, reward, terminated, truncated, info = env.step(action)
            steps.append((before, mask, action, reward))
            done = terminated or truncated
    return ("win" if info["win"] else "loss"), steps


def collect_demos(runner: PolicyRunner, episodes: int, *, max_extra_turns: int = 1, keep_all_wins: bool = False,
                  num_candidates: int = 16, horizon_turns: int = 2, seed: int = 0) -> tuple[Demos, Counter[str]]:
    """Play battles with seeds seed, seed + 1, ... and keep the wins of at most `total_waves + max_extra_turns` turns.

    `keep_all_wins` keeps the slower wins too. Also returns how many battles were a "win" (kept), "loss" or "slow".
    """
    env = FGOSimEnv(enable_logging=False, **DEMO_ENV)
    kept: list[tuple[np.ndarray, np.ndarray, int, float]] = []
    returns: list[np.ndarray] = []
    origin: list[int] = []
    results: Counter[str] = Counter()
    with tqdm(range(episodes), desc="Lookahead demos", unit="ep", dynamic_ncols=True) as bar:
        for i in bar:
            result, steps = _play_episode(env, runner, seed + i, None if keep_all_wins else max_extra_turns,
                                          num_candidates, horizon_turns)
            results[result] += 1
            if result == "win":
                kept.extend(steps)
                origin.extend([i] * len(steps))
                returns.append(discounted_returns([reward for *_, reward in steps]))
            bar.set_postfix(kept=results["win"], transitions=len(kept))
    obs, masks, actions, _ = zip(*kept) if kept else ((), (), (), ())
    demos = Demos(
        np.array(obs, dtype=np.float32).reshape(-1, OBS_DIM), np.array(masks, dtype=bool).reshape(-1, NUM_ACTIONS),
        np.array(actions, dtype=np.int64), np.array(origin, dtype=np.int64),
        np.concatenate(returns) if returns else np.zeros(0, dtype=np.float32),
    )
    return demos, results


def save_demos(path: str | Path, demos: Demos) -> Path:
    path = _with_suffix(path, ".npz")
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **{name: rows for name, rows in demos._asdict().items() if rows is not None})
    return path


def load_demos(path: str | Path) -> Demos:
    with np.load(path) as data:
        missing = set(Demos._fields) - set(data.files) - {"returns"}
        if missing:
            raise ValueError(f"{path} is not a demonstration dataset: no {', '.join(sorted(missing))}")
        demos = Demos(**{name: data[name] for name in Demos._fields if name in data.files})
    n = len(demos.actions)
    if (demos.obs.shape, demos.masks.shape, demos.episodes.shape) != ((n, OBS_DIM), (n, NUM_ACTIONS), (n,)):
        raise ValueError(f"{path} does not fit the environment: obs {demos.obs.shape}, masks {demos.masks.shape}, "
                         f"expected {OBS_DIM} and {NUM_ACTIONS} columns for {n} actions")
    if not demos.masks[np.arange(n), demos.actions].all():
        raise ValueError(f"{path} has actions that their own mask forbids")
    if demos.returns is not None and (demos.returns.shape != (n,) or not np.isfinite(demos.returns).all()):
        raise ValueError(f"{path} does not have one finite return for each of its {n} actions")
    return demos


# --- Training ---------------------------------------------------------------------------------------------------

class EpochStats(NamedTuple):
    """Measured after the epoch; epoch 0 is the untrained policy. Validation is NaN without validation data.

    `loss` is the cross-entropy of the policy alone. `value_mse` is in squared reward units, and NaN without returns.
    """
    epoch: int
    train_loss: float
    train_acc: float
    train_value_mse: float
    val_loss: float
    val_acc: float
    val_value_mse: float


def _split(demos: Demos, val_fraction: float, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Row indices for training and validation. Battles stay whole: neighbouring rows are almost the same."""
    battles = rng.permutation(np.unique(demos.episodes))
    n_val = 0 if val_fraction <= 0 else min(max(round(len(battles) * val_fraction), 1), len(battles) - 1)
    is_val = np.isin(demos.episodes, battles[:n_val])
    return np.flatnonzero(~is_val), np.flatnonzero(is_val)


def _masked_logits(model: MaskablePPO, obs: torch.Tensor, masks: torch.Tensor) -> torch.Tensor:
    policy = model.policy
    features = policy.extract_features(obs, policy.pi_features_extractor)
    return policy.action_net(policy.mlp_extractor.forward_actor(features)).masked_fill(~masks, -1e9)


def train_bc(model: MaskablePPO, demos: Demos, *, epochs: int = 30, batch_size: int = 256, lr: float = 1e-3,
             val_fraction: float = 0.1, seed: int = 0, vf_coef: float = 0.01) -> tuple[list[EpochStats], EpochStats]:
    """Train `model` in place: the actor with masked cross-entropy, the critic with `vf_coef` x the squared error.

    The critic predicts plain returns, as PPO expects, but its loss is divided by their variance. That keeps `vf_coef`
    independent of the size of the rewards. It is left alone if the dataset has no returns or `vf_coef` is 0.

    Returns the stats of every epoch and those of the one whose weights the model ends up with: the lowest validation
    loss, or the last epoch if there is no validation data.
    """
    if not len(demos.actions):
        raise ValueError("no demonstrations to train on")
    rng = np.random.default_rng(seed)
    policy, device = model.policy, model.device
    obs = torch.as_tensor(demos.obs, device=device)
    masks = torch.as_tensor(demos.masks, device=device)
    actions = torch.as_tensor(demos.actions, device=device)
    returns = None if demos.returns is None else torch.as_tensor(demos.returns, dtype=torch.float32, device=device)
    train_rows, val_rows = _split(demos, val_fraction, rng)
    parameters = [*policy.mlp_extractor.policy_net.parameters(), *policy.action_net.parameters()]
    train_critic = returns is not None and vf_coef > 0
    if train_critic:
        parameters += [*policy.mlp_extractor.value_net.parameters(), *policy.value_net.parameters()]
        variance = max(float(demos.returns[train_rows].var()), 1e-6)
    # Not the policy's own optimizer, so that PPO starts with a clean one
    optimizer = torch.optim.Adam(parameters, lr=lr)

    @torch.no_grad()
    def evaluate(rows: np.ndarray) -> tuple[float, float, float]:
        if not len(rows):
            return float("nan"), float("nan"), float("nan")
        loss = hits = 0.0
        squared_error = float("nan") if returns is None else 0.0
        for start in range(0, len(rows), 8192):
            batch = torch.as_tensor(rows[start:start + 8192], device=device)
            logits = _masked_logits(model, obs[batch], masks[batch])
            loss += F.cross_entropy(logits, actions[batch], reduction="sum").item()
            hits += (logits.argmax(dim=1) == actions[batch]).sum().item()
            if returns is not None:
                squared_error += F.mse_loss(policy.predict_values(obs[batch]).flatten(), returns[batch],
                                            reduction="sum").item()
        return loss / len(rows), hits / len(rows), squared_error / len(rows)

    history: list[EpochStats] = []
    best: EpochStats | None = None
    best_weights: dict[str, torch.Tensor] = {}
    for epoch in range(epochs + 1):
        if epoch == 1 and train_critic:
            # Start from the average return: Adam's small steps would need many epochs to get there from 0
            with torch.no_grad():
                rows = torch.as_tensor(train_rows, device=device)
                policy.value_net.bias += (returns[rows] - policy.predict_values(obs[rows]).flatten()).mean()
        if epoch:
            policy.set_training_mode(True)
            order = rng.permutation(train_rows)
            for start in range(0, len(order), batch_size):
                batch = torch.as_tensor(order[start:start + batch_size], device=device)
                loss = F.cross_entropy(_masked_logits(model, obs[batch], masks[batch]), actions[batch])
                if train_critic:
                    values = policy.predict_values(obs[batch]).flatten()
                    loss = loss + vf_coef * F.mse_loss(values, returns[batch]) / variance
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
        policy.set_training_mode(False)
        stats = EpochStats(epoch, *evaluate(train_rows), *evaluate(val_rows))
        history.append(stats)
        if best is None or not len(val_rows) or stats.val_loss < best.val_loss:
            best = stats
            best_weights = {name: value.clone() for name, value in policy.state_dict().items()}
        print(f"  epoch {epoch:>3}/{epochs} | {_describe(stats)}")
    policy.load_state_dict(best_weights)
    return history, best


def _describe(s: EpochStats) -> str:
    def part(name: str, loss: float, acc: float, value_mse: float) -> str:
        return f"{name} loss {loss:.4f} acc {acc:6.2%}" + ("" if np.isnan(value_mse) else f" value mse {value_mse:.2f}")

    text = part("train", s.train_loss, s.train_acc, s.train_value_mse)
    return text if np.isnan(s.val_loss) else f"{text} | {part('val', s.val_loss, s.val_acc, s.val_value_mse)}"


# --- Command line -----------------------------------------------------------------------------------------------

def _with_suffix(path: str | Path, suffix: str) -> Path:
    """`path` ending with `suffix`; unlike Path.with_suffix, "bc_v1.5" keeps its ".5"."""
    return Path(path) if str(path).endswith(suffix) else Path(f"{path}{suffix}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Behavioral cloning of the lookahead planner into a new MaskablePPO")
    demos = parser.add_argument_group("demonstrations")
    demos.add_argument("--episodes", type=int, default=2000, help="Battles the lookahead planner plays")
    demos.add_argument("--max-extra-turns", type=int, default=1,
                       help="Keep wins of at most this many turns more than the quest has waves")
    demos.add_argument("--keep-all-wins", action="store_true", help="Keep every win, however slow")
    demos.add_argument("--model", type=str, default=None,
                       help="Policy that guides the planner, .onnx or .zip (default: fgo_sim_ppo_v9_best.onnx, "
                            "or else the latest one in models/)")
    demos.add_argument("--candidates", type=int, default=16, help="Turns the planner compares per decision")
    demos.add_argument("--horizon", type=int, default=2, choices=range(1, MAX_HORIZON + 1),
                       help="Turns each candidate is played out")
    demos.add_argument("--save-dataset", type=str, default=None, help="Write the demonstrations to this .npz")
    demos.add_argument("--load-dataset", type=str, default=None, help="Use this .npz instead of playing battles")
    training = parser.add_argument_group("training")
    training.add_argument("--epochs", type=int, default=30)
    training.add_argument("--batch-size", type=int, default=256)
    training.add_argument("--lr", type=float, default=1e-3, help="Learning rate of the cloning, not of PPO later")
    training.add_argument("--vf-coef", type=float, default=0.01,
                          help="Weight of the critic's loss next to the policy's; 0 leaves the critic untrained")
    training.add_argument("--val-fraction", type=float, default=0.1, help="Share of the battles held out for validation")
    training.add_argument("--device", type=str, default="auto", help="Torch device (auto/cuda/cpu)")
    parser.add_argument("--save", type=str, default="models/fgo_sim_bc_init", help="Checkpoint to write (.zip)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if args.load_dataset is None and args.episodes < 1:
        parser.error("--episodes must be at least 1")
    if args.max_extra_turns < 0:
        parser.error("--max-extra-turns must not be negative")
    if args.candidates < 1:
        parser.error("--candidates must be at least 1")
    if args.epochs < 1 or args.batch_size < 1:
        parser.error("--epochs and --batch-size must be at least 1")
    if not 0 <= args.vf_coef < float("inf"):
        parser.error("--vf-coef must not be negative")
    if not 0 <= args.val_fraction < 1:
        parser.error("--val-fraction must be at least 0 and less than 1")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.device.startswith("cuda") and not torch.cuda.is_available():
        # SB3 would quietly use the CPU
        raise SystemExit(f"--device {args.device}: this PyTorch ({torch.__version__}) cannot use CUDA. "
                         "Install a CUDA build of torch, or use --device cpu.")

    if args.load_dataset:
        demos = load_demos(args.load_dataset)
        source = f"loaded from {args.load_dataset}"
    else:
        model_path = resolve_default_model(args.model)
        rule = "all wins" if args.keep_all_wins else f"wins within waves + {args.max_extra_turns} turns"
        print(f"Collecting demonstrations | guide={model_path} | episodes={args.episodes:,} | keep={rule} | "
              f"candidates={args.candidates} | horizon={args.horizon} | seed={args.seed}")
        demos, results = collect_demos(
            PolicyRunner(model_path), args.episodes, max_extra_turns=args.max_extra_turns,
            keep_all_wins=args.keep_all_wins, num_candidates=args.candidates, horizon_turns=args.horizon, seed=args.seed)
        source = (f"{args.episodes:,} attempted, {results['win']:,} kept ({results['win'] / args.episodes:.1%}; {rule}), "
                  f"{results['slow']:,} too slow, {results['loss']:,} lost")
    if not len(demos.actions):
        raise SystemExit(f"No demonstrations to train on ({source}). "
                         "Try more --episodes, a higher --max-extra-turns or --keep-all-wins.")
    if args.save_dataset:
        print(f"Dataset saved: {save_demos(args.save_dataset, demos)}")

    model = new_model(FGOSimEnv(enable_logging=False, **DEMO_ENV), seed=args.seed, device=args.device)
    print(f"Training | transitions={len(demos.actions):,} | epochs={args.epochs} | batch_size={args.batch_size} | "
          f"lr={args.lr} | vf_coef={args.vf_coef} | device={model.device}")
    if demos.returns is None:
        print("  This dataset has no returns (made by an older version), so the critic stays untrained.")
    history, best = train_bc(model, demos, epochs=args.epochs, batch_size=args.batch_size, lr=args.lr,
                       val_fraction=args.val_fraction, seed=args.seed, vf_coef=args.vf_coef)
    save_path = _with_suffix(args.save, ".zip")
    save_path.parent.mkdir(parents=True, exist_ok=True)
    model.save(save_path)

    print("\n[Behavioral Cloning Complete]")
    print(f"  Episodes    : {source}")
    print(f"  Transitions : {len(demos.actions):,} from {len(np.unique(demos.episodes)):,} battles")
    print(f"  Kept epoch  : {best.epoch}")
    held_out = not np.isnan(best.val_loss)
    print(f"  Policy      : {'validation' if held_out else 'training'} accuracy "
          f"{best.val_acc if held_out else best.train_acc:.2%}")
    if demos.returns is not None:
        def value_mse(s: EpochStats) -> float:
            return s.val_value_mse if held_out else s.train_value_mse
        print(f"  Value       : {'validation' if held_out else 'training'} MSE {value_mse(best):.2f}, "
              f"untrained {value_mse(history[0]):.2f} (variance of the returns {demos.returns.var():.2f})")
    print(f"  Checkpoint  : {save_path}")
    print(f"  Next        : python -m laplace.train --resume {save_path} ...")


if __name__ == "__main__":
    main()
