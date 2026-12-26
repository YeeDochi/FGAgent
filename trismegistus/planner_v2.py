"""Research Experiment B: Model-Based 2-Step Lookahead Planner on top of Trismegistus v2.

Tests the hypothesis: Since Trismegistus has only 42 discrete actions and Sheba inference takes <0.5ms,
using `trismegistus_mlp_v2.onnx` as a Policy Prior to propose the Top-K actions and evaluating 2-step
lookahead sequences (e.g., FARM_MAT -> LEVEL_UP -> FIGHT) in a forked CampaignEnv can dramatically boost
campaign clear rate, fight win rate, and eliminate wasted upgrades!
"""
from __future__ import annotations

import argparse
import copy
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from trismegistus.campaign_env import CampaignEnv
from trismegistus.trismegistus_v2 import DEFAULT_ONNX_V2, ACTION_FIGHT, GrowthStateV2


def _fork_env(env: CampaignEnv, seed_offset: int) -> CampaignEnv:
    """Fast shallow+state fork of CampaignEnv (shares live Sheba backend & caches!)."""
    cloned = object.__new__(CampaignEnv)
    cloned.mode = env.mode
    cloned.n_stages = env.n_stages
    cloned.max_steps = env.max_steps
    cloned._sheba = env._sheba
    cloned.observation_space = env.observation_space
    cloned.action_space = env.action_space
    cloned._rng = np.random.default_rng(int(env._rng.integers(0, 2**31)) + seed_offset)

    cloned._roster = [copy.copy(s) for s in env._roster]
    cloned._stages = env._stages
    cloned._stage_idx = env._stage_idx
    cloned._step_count = env._step_count
    cloned._qp = env._qp
    cloned._embers = env._embers
    cloned._mats = env._mats
    cloned._ap = env._ap
    cloned._apples = env._apples
    cloned._sq = env._sq
    cloned._tickets = env._tickets
    cloned._fp = env._fp
    cloned._pickup_known = env._pickup_known
    cloned._pickup_owned = env._pickup_owned
    cloned._pickup_power = env._pickup_power
    cloned._pickup_no = env._pickup_no
    cloned._allow_fp = env._allow_fp
    cloned._allow_sq = env._allow_sq
    cloned._losses = env._losses
    cloned._last_state = env._last_state
    cloned._last_obs = env._last_obs.copy()
    cloned._last_mask = env._last_mask.copy()
    cloned._stats = dict(env._stats)
    return cloned


def _state_heuristic(st: GrowthStateV2) -> float:
    """Terminal value estimate after 2-step rollout."""
    return 2.5 * st.current_win_rate + 0.6 * st.current_strength + 0.3 * st.avg_top6_lv_ratio


class TrismegistusPlanner:
    """2-step policy-guided lookahead planner over CampaignEnv."""

    def __init__(self, onnx_path: Path = DEFAULT_ONNX_V2, top_k: int = 4, horizon: int = 2, gamma: float = 0.97) -> None:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        self.sess = ort.InferenceSession(str(onnx_path), opts, providers=["CPUExecutionProvider"])
        self.top_k = top_k
        self.horizon = horizon
        self.gamma = gamma

    def _logits(self, obs: np.ndarray, mask: np.ndarray) -> np.ndarray:
        return self.sess.run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None]})[0][0]

    def choose(self, env: CampaignEnv, obs: np.ndarray, mask: np.ndarray) -> int:
        logits = self._logits(obs, mask)
        legal = np.flatnonzero(mask > 0.5)
        if len(legal) <= 1:
            return int(legal[0])

        # Fast-path: if win rate is already very high and FIGHT is legal, don't waste compute
        if env.current_growth_state.current_win_rate >= 0.85 and mask[ACTION_FIGHT] > 0.5:
            return ACTION_FIGHT

        # Top-K candidates by policy prior + always include FIGHT if legal
        ranked = legal[np.argsort(logits[legal])[::-1]]
        cands = list(ranked[: self.top_k])
        if mask[ACTION_FIGHT] > 0.5 and ACTION_FIGHT not in cands:
            cands.append(ACTION_FIGHT)

        best_act = int(cands[0])
        best_val = -1e9
        for ci, act in enumerate(cands):
            # Average 2 rollouts for FIGHT (stochastic), 1 deterministic rollout for growth/farm
            n_roll = 2 if act == ACTION_FIGHT else 1
            vals = []
            for r_i in range(n_roll):
                sim = _fork_env(env, ci * 17 + r_i)
                o2, r1, term, trunc, info = sim.step(int(act))
                total = r1
                if not (term or trunc):
                    m2 = info["action_mask"]
                    # Greedy policy continuation for remaining horizon-1 steps
                    g_pow = self.gamma
                    for _ in range(self.horizon - 1):
                        a_next = int(np.argmax(self._logits(o2, m2)))
                        o2, r_next, term, trunc, info = sim.step(a_next)
                        total += g_pow * r_next
                        g_pow *= self.gamma
                        if term or trunc:
                            break
                        m2 = info["action_mask"]
                    if not term:
                        total += g_pow * _state_heuristic(sim.current_growth_state)
                vals.append(total)
            v = float(np.mean(vals))
            if v > best_val:
                best_val = v
                best_act = int(act)
        return best_act


def bench_planner(mode: str = "sheba", n_episodes: int = 30, seed: int = 30_000) -> None:
    planner = TrismegistusPlanner(top_k=4, horizon=2)

    def _eval(use_planner: bool) -> dict[str, Any]:
        env = CampaignEnv(mode=mode, seed=seed)
        clears = stages = 0
        ret_sum = 0.0
        agg = {"fights": 0, "wins": 0, "ap_spent": 0, "wasted_upgrades": 0, "rank_ups": 0, "farm_mat": 0, "summon_fp": 0, "summon_sq": 0}
        for ep in range(n_episodes):
            obs, info = env.reset(seed=seed + ep)
            mask = info["action_mask"]
            ep_r = 0.0
            while True:
                if use_planner:
                    act = planner.choose(env, obs, mask)
                else:
                    act = int(np.argmax(planner._logits(obs, mask)))
                obs, r, term, trunc, info = env.step(act)
                mask = info["action_mask"]
                ep_r += r
                if term or trunc:
                    if info.get("campaign_cleared"):
                        clears += 1
                    st = info["campaign_stats"]
                    stages += st["stages_cleared"]
                    for k in agg:
                        agg[k] += int(st.get(k, 0))
                    break
            ret_sum += ep_r
        return {
            "clear": clears / n_episodes,
            "stages": stages / n_episodes,
            "ret": ret_sum / n_episodes,
            "fwr": agg["wins"] / max(1, agg["fights"]),
            "ap": agg["ap_spent"] / n_episodes,
            "waste": agg["wasted_upgrades"] / n_episodes,
            "agg": agg,
        }

    t0 = time.perf_counter()
    print(f"=== Trismegistus v2 Policy vs 2-Step Lookahead Planner ({mode}, {n_episodes} campaigns × 5 stages) ===")
    for label, flag in (("v2_rl_pure", False), ("v2_rl+plan2", True)):
        r = _eval(flag)
        a = r["agg"]
        print(
            f"  {label:<12} | clear={r['clear']:5.1%} | stages={r['stages']:.2f}/5 | ret={r['ret']:+6.2f} | "
            f"fightWR={r['fwr']:5.1%} | AP={r['ap']:5.0f} | waste={r['waste']:.2f} | "
            f"RU={a['rank_ups']} MAT={a['farm_mat']} FP={a['summon_fp']} SQ={a['summon_sq']}"
        )
    print(f"  Elapsed: {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("fast", "sheba"), default="sheba")
    parser.add_argument("--episodes", type=int, default=30)
    args = parser.parse_args()
    bench_planner(mode=args.mode, n_episodes=args.episodes)
