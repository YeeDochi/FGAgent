"""Train and benchmark Trismegistus v2 via Masked PPO on CampaignEnv.

Pipeline:
  1. Optional Behavior Cloning warmstart from `oracle_action_v2` rollouts on CampaignEnv.
  2. Masked PPO reinforcement learning on multi-stage `CampaignEnv(mode="fast")` (optimizes long-horizon
     story campaign clear rate, AP efficiency, Rank Up utility, and summon discipline).
  3. Optional fine-tuning on live Sheba surrogate `CampaignEnv(mode="sheba")`.
  4. ONNX export (`models/trismegistus_mlp_v2.onnx`) + PyTorch vs ORT parity check.
  5. Head-to-head offline benchmark on both `fast` and live `sheba` (`deck_net.onnx` + real story quests):
       v1 ONNX (`trismegistus_mlp_v1.onnx`) vs v2 heuristic (`oracle_action_v2`) vs v2 RL ONNX (`trismegistus_mlp_v2.onnx`).

Usage:
    python -m trismegistus.train_v2 --ppo-steps 250000 --bench-fast 200 --bench-sheba 40
"""
from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn.functional as nnf
from torch.distributions import Categorical

from trismegistus.campaign_env import CampaignEnv
from trismegistus.trismegistus import (
    DEFAULT_ONNX as DEFAULT_ONNX_V1,
    CandidateState,
    GrowthState,
    encode_growth_state,
)
from trismegistus.trismegistus_v2 import (
    DEFAULT_ONNX_V2,
    DEFAULT_PT_V2,
    NUM_ACTIONS_V2,
    OBS_DIM_V2,
    GrowthStateV2,
    TrismegistusV2Net,
    export_trismegistus_v2_onnx,
    oracle_action_v2,
)


def _v2_state_to_v1(st: GrowthStateV2) -> GrowthState:
    """Project GrowthStateV2 into v1 GrowthState (212d) so v1 ONNX can be benchmarked fairly."""
    cands_v1 = tuple(
        CandidateState(
            servant_id=c.servant_id,
            in_current_party=c.in_current_party,
            rarity=c.rarity,
            level=c.level,
            natural_max_level=c.natural_max_level,
            ascension=c.ascension,
            avg_skill_level=c.avg_skill_level,
            np_level=c.np_level,
            class_advantage=c.class_advantage,
            delta_win_level=c.delta_win_level,
            delta_score_level=c.delta_score_level,
            delta_win_skill=c.delta_win_skill,
            can_level_now=c.can_level_now,
            can_ascend_now=c.can_ascend_now,
            can_skill_now=c.can_skill_now,
            is_support_role=c.is_support_role,
        )
        for c in st.candidates
    )
    return GrowthState(
        current_win_rate=st.current_win_rate,
        current_strength=st.current_strength,
        quest_total_hp=st.quest_total_hp,
        quest_waves=st.quest_waves,
        quest_break_bars=st.quest_break_bars,
        quest_is_boss=st.quest_is_boss,
        qp=st.qp,
        embers=st.embers,
        ap=st.ap,
        usable_apples=st.usable_apples,
        roster_size=st.roster_size,
        avg_top6_lv_ratio=st.avg_top6_lv_ratio,
        has_ember_shortage=st.has_ember_shortage,
        has_qp_shortage=st.has_qp_shortage,
        has_mat_shortage=st.has_mat_shortage,
        consecutive_losses=st.consecutive_losses,
        candidates=cands_v1,
    )


def bc_warmstart(
    model: TrismegistusV2Net,
    n_steps: int = 16_000,
    epochs: int = 10,
    batch_size: int = 256,
    lr: float = 1.5e-3,
    seed: int = 42,
) -> float:
    """Warmstart policy weights via behavior cloning on oracle_action_v2 CampaignEnv rollouts."""
    env = CampaignEnv(mode="fast", seed=seed)
    obs_buf = np.zeros((n_steps, OBS_DIM_V2), dtype=np.float32)
    mask_buf = np.zeros((n_steps, NUM_ACTIONS_V2), dtype=np.float32)
    act_buf = np.zeros(n_steps, dtype=np.int64)

    obs, info = env.reset(seed=seed)
    mask = info["action_mask"]
    for i in range(n_steps):
        act = oracle_action_v2(env.current_growth_state, mask)
        obs_buf[i] = obs
        mask_buf[i] = mask
        act_buf[i] = act
        obs, _, term, trunc, info = env.step(act)
        if term or trunc:
            obs, info = env.reset()
        mask = info["action_mask"]

    x = torch.from_numpy(obs_buf)
    m = torch.from_numpy(mask_buf)
    y = torch.from_numpy(act_buf)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)

    for _ in range(epochs):
        model.train()
        perm = torch.randperm(n_steps)
        for s in range(0, n_steps, batch_size):
            idx = perm[s : s + batch_size]
            logits, _ = model.forward_actor_critic(x[idx], m[idx])
            loss = nnf.cross_entropy(logits, y[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()

    model.eval()
    with torch.inference_mode():
        logits, _ = model.forward_actor_critic(x[:2000], m[:2000])
        acc = float((logits.argmax(dim=1) == y[:2000]).float().mean().item())
    return acc


def train_masked_ppo(
    model: TrismegistusV2Net,
    total_steps: int = 200_000,
    n_envs: int = 16,
    rollout_len: int = 128,
    ppo_epochs: int = 4,
    minibatch_size: int = 256,
    lr: float = 3e-4,
    gamma: float = 0.99,
    gae_lambda: float = 0.95,
    clip_eps: float = 0.2,
    ent_coef: float = 0.015,
    vf_coef: float = 0.5,
    mode: str = "fast",
    seed: int = 42,
) -> dict[str, Any]:
    """Train TrismegistusV2Net with Masked PPO on CampaignEnv."""
    envs = [CampaignEnv(mode=mode, seed=seed + i * 101) for i in range(n_envs)]
    obs_list = []
    mask_list = []
    for i, e in enumerate(envs):
        o, inf = e.reset(seed=seed + i * 101)
        obs_list.append(o)
        mask_list.append(inf["action_mask"])

    cur_obs = np.stack(obs_list, axis=0)
    cur_mask = np.stack(mask_list, axis=0)

    opt = torch.optim.Adam(model.parameters(), lr=lr, eps=1e-5)
    batch_steps = n_envs * rollout_len
    n_updates = max(1, total_steps // batch_steps)

    ep_returns: list[float] = []
    ep_clears: list[float] = []
    running_ret = np.zeros(n_envs, dtype=np.float32)

    for upd in range(n_updates):
        # Linear LR decay
        frac = 1.0 - upd / max(1, n_updates)
        for pg in opt.param_groups:
            pg["lr"] = max(3e-5, lr * frac)

        b_obs = np.zeros((rollout_len, n_envs, OBS_DIM_V2), dtype=np.float32)
        b_mask = np.zeros((rollout_len, n_envs, NUM_ACTIONS_V2), dtype=np.float32)
        b_act = np.zeros((rollout_len, n_envs), dtype=np.int64)
        b_logp = np.zeros((rollout_len, n_envs), dtype=np.float32)
        b_rew = np.zeros((rollout_len, n_envs), dtype=np.float32)
        b_done = np.zeros((rollout_len, n_envs), dtype=np.float32)
        b_val = np.zeros((rollout_len, n_envs), dtype=np.float32)

        model.eval()
        for t in range(rollout_len):
            b_obs[t] = cur_obs
            b_mask[t] = cur_mask
            with torch.inference_mode():
                o_t = torch.from_numpy(cur_obs)
                m_t = torch.from_numpy(cur_mask)
                logits, val = model.forward_actor_critic(o_t, m_t)
                dist = Categorical(logits=logits)
                act = dist.sample()
                logp = dist.log_prob(act)

            act_np = act.numpy()
            b_act[t] = act_np
            b_logp[t] = logp.numpy()
            b_val[t] = val.numpy()

            next_obs = np.zeros_like(cur_obs)
            next_mask = np.zeros_like(cur_mask)
            for i, e in enumerate(envs):
                o2, r, term, trunc, inf = e.step(int(act_np[i]))
                done = term or trunc
                b_rew[t, i] = r
                b_done[t, i] = 1.0 if done else 0.0
                running_ret[i] += r
                if done:
                    ep_returns.append(float(running_ret[i]))
                    ep_clears.append(1.0 if inf.get("campaign_cleared") else 0.0)
                    running_ret[i] = 0.0
                    o2, inf = e.reset()
                next_obs[i] = o2
                next_mask[i] = inf["action_mask"]

            cur_obs = next_obs
            cur_mask = next_mask

        with torch.inference_mode():
            _, next_val = model.forward_actor_critic(torch.from_numpy(cur_obs), torch.from_numpy(cur_mask))
            next_val_np = next_val.numpy()

        # GAE
        adv = np.zeros_like(b_rew)
        last_gae = np.zeros(n_envs, dtype=np.float32)
        for t in reversed(range(rollout_len)):
            next_nonterm = 1.0 - b_done[t]
            nv = next_val_np if t == rollout_len - 1 else b_val[t + 1]
            delta = b_rew[t] + gamma * nv * next_nonterm - b_val[t]
            last_gae = delta + gamma * gae_lambda * next_nonterm * last_gae
            adv[t] = last_gae
        ret = adv + b_val

        # Flatten batch
        f_obs = torch.from_numpy(b_obs.reshape(-1, OBS_DIM_V2))
        f_mask = torch.from_numpy(b_mask.reshape(-1, NUM_ACTIONS_V2))
        f_act = torch.from_numpy(b_act.reshape(-1))
        f_logp = torch.from_numpy(b_logp.reshape(-1))
        f_adv = torch.from_numpy(adv.reshape(-1))
        f_ret = torch.from_numpy(ret.reshape(-1))
        f_adv = (f_adv - f_adv.mean()) / (f_adv.std() + 1e-8)

        model.train()
        n_total = f_obs.shape[0]
        for _ in range(ppo_epochs):
            perm = torch.randperm(n_total)
            for s in range(0, n_total, minibatch_size):
                idx = perm[s : s + minibatch_size]
                logits, vals = model.forward_actor_critic(f_obs[idx], f_mask[idx])
                dist = Categorical(logits=logits)
                new_logp = dist.log_prob(f_act[idx])
                entropy = dist.entropy().mean()

                ratio = (new_logp - f_logp[idx]).exp()
                surr1 = ratio * f_adv[idx]
                surr2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * f_adv[idx]
                pi_loss = -torch.min(surr1, surr2).mean()
                v_loss = 0.5 * (vals - f_ret[idx]).pow(2).mean()
                loss = pi_loss + vf_coef * v_loss - ent_coef * entropy

                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                opt.step()

        if (upd + 1) % max(1, n_updates // 5) == 0 or upd == n_updates - 1:
            recent_r = float(np.mean(ep_returns[-100:])) if ep_returns else 0.0
            recent_c = float(np.mean(ep_clears[-100:])) if ep_clears else 0.0
            print(
                f"  [PPO {mode}] step={(upd + 1) * batch_steps:,}/{total_steps:,} | "
                f"clear_rate={recent_c:.1%} | mean_return={recent_r:+.2f}"
            )

    return {
        "steps": n_updates * batch_steps,
        "final_clear_rate": float(np.mean(ep_clears[-100:])) if ep_clears else 0.0,
        "final_mean_return": float(np.mean(ep_returns[-100:])) if ep_returns else 0.0,
    }


def evaluate_policy(
    policy_fn: Callable[[GrowthStateV2, np.ndarray, np.ndarray], int],
    *,
    mode: str = "fast",
    n_episodes: int = 100,
    seed: int = 10_000,
) -> dict[str, Any]:
    """Evaluate a policy over `n_episodes` paired CampaignEnv episodes."""
    env = CampaignEnv(mode=mode, seed=seed)
    clears = 0
    total_stages = 0
    total_return = 0.0
    total_steps = 0
    agg: dict[str, int] = {
        "fights": 0, "wins": 0, "losses": 0,
        "level_ups": 0, "skill_ups": 0, "rank_ups": 0,
        "farm_ember": 0, "farm_qp": 0, "farm_mat": 0,
        "summon_fp": 0, "summon_sq": 0,
        "wasted_upgrades": 0, "ap_spent": 0,
    }

    for ep in range(n_episodes):
        obs, info = env.reset(seed=seed + ep)
        mask = info["action_mask"]
        ep_r = 0.0
        steps = 0
        while True:
            act = int(policy_fn(env.current_growth_state, obs, mask))
            obs, r, term, trunc, info = env.step(act)
            mask = info["action_mask"]
            ep_r += r
            steps += 1
            if term or trunc:
                if info.get("campaign_cleared"):
                    clears += 1
                st = info["campaign_stats"]
                total_stages += st["stages_cleared"]
                for k in agg:
                    agg[k] += int(st.get(k, 0))
                break
        total_return += ep_r
        total_steps += steps

    fight_wr = agg["wins"] / max(1, agg["fights"])
    return {
        "episodes": n_episodes,
        "clear_rate": clears / max(1, n_episodes),
        "avg_stages": total_stages / max(1, n_episodes),
        "mean_return": total_return / max(1, n_episodes),
        "avg_steps": total_steps / max(1, n_episodes),
        "fight_win_rate": fight_wr,
        "avg_ap": agg["ap_spent"] / max(1, n_episodes),
        "wasted_per_ep": agg["wasted_upgrades"] / max(1, n_episodes),
        "actions": agg,
    }


def make_onnx_v1_policy(onnx_path: Path = DEFAULT_ONNX_V1) -> Callable[[GrowthStateV2, np.ndarray, np.ndarray], int]:
    import onnxruntime as ort
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    def _policy(st: GrowthStateV2, _obs: np.ndarray, mask_v2: np.ndarray) -> int:
        st_v1 = _v2_state_to_v1(st)
        o1, m1 = encode_growth_state(st_v1)
        # Ensure selected action is also legal in v2 mask
        m1 = m1 * mask_v2[:28]
        if m1.sum() <= 0:
            return int(np.argmax(mask_v2))
        logits = sess.run(["masked_logits"], {"obs": o1[None], "action_mask": m1[None]})[0][0]
        return int(np.argmax(logits))

    return _policy


def make_onnx_v2_policy(onnx_path: Path = DEFAULT_ONNX_V2) -> Callable[[GrowthStateV2, np.ndarray, np.ndarray], int]:
    import onnxruntime as ort
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    def _policy(_st: GrowthStateV2, obs: np.ndarray, mask: np.ndarray) -> int:
        logits = sess.run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None]})[0][0]
        return int(np.argmax(logits))

    return _policy


def _fmt_bench(name: str, r: dict[str, Any]) -> str:
    a = r["actions"]
    return (
        f"  {name:<12} | clear={r['clear_rate']:5.1%} | stages={r['avg_stages']:.2f}/5 | "
        f"ret={r['mean_return']:+6.2f} | fightWR={r['fight_win_rate']:5.1%} | "
        f"AP={r['avg_ap']:5.0f} | waste={r['wasted_per_ep']:.2f} | "
        f"RU={a['rank_ups']} MAT={a['farm_mat']} FP={a['summon_fp']} SQ={a['summon_sq']}"
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Train and benchmark Trismegistus v2 (CampaignEnv RL)")
    parser.add_argument("--bc-steps", type=int, default=16_000)
    parser.add_argument("--ppo-steps", type=int, default=220_000)
    parser.add_argument("--sheba-ft-steps", type=int, default=0, help="Optional live-Sheba PPO fine-tune steps")
    parser.add_argument("--bench-fast", type=int, default=200)
    parser.add_argument("--bench-sheba", type=int, default=40)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--save-pt", type=Path, default=DEFAULT_PT_V2)
    parser.add_argument("--save-onnx", type=Path, default=DEFAULT_ONNX_V2)
    args = parser.parse_args(argv)

    t0 = time.time()
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    model = TrismegistusV2Net(hidden=96)
    params = sum(p.numel() for p in model.parameters())
    print(f"[Trismegistus v2] model params={params:,} (obs={OBS_DIM_V2}d -> actions={NUM_ACTIONS_V2})")

    if args.bc_steps > 0:
        bc_acc = bc_warmstart(model, n_steps=args.bc_steps, seed=args.seed)
        print(f"  [BC Warmstart] steps={args.bc_steps:,} | train_acc={bc_acc:.1%} ({time.time() - t0:.1f}s)")

    if args.ppo_steps > 0:
        train_masked_ppo(model, total_steps=args.ppo_steps, mode="fast", seed=args.seed)

    if args.sheba_ft_steps > 0:
        train_masked_ppo(
            model,
            total_steps=args.sheba_ft_steps,
            n_envs=4,
            rollout_len=64,
            lr=1e-4,
            ent_coef=0.008,
            mode="sheba",
            seed=args.seed + 777,
        )

    args.save_pt.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "obs_dim": OBS_DIM_V2,
            "num_actions": NUM_ACTIONS_V2,
            "hidden": model.hidden,
        },
        args.save_pt,
    )
    onnx_bytes = export_trismegistus_v2_onnx(model, args.save_onnx)
    print(f"  [Export] {args.save_onnx} ({onnx_bytes:,} bytes) | total_train={time.time() - t0:.1f}s")

    # PyTorch vs ORT parity check
    import onnxruntime as ort
    sess = ort.InferenceSession(str(args.save_onnx), providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(123)
    test_obs = rng.uniform(0, 1, size=(16, OBS_DIM_V2)).astype(np.float32)
    test_mask = (rng.uniform(0, 1, size=(16, NUM_ACTIONS_V2)) > 0.3).astype(np.float32)
    test_mask[:, 0] = 1.0
    model.eval()
    with torch.inference_mode():
        pt_out = model(torch.from_numpy(test_obs), torch.from_numpy(test_mask)).numpy()
    ort_out = sess.run(["masked_logits"], {"obs": test_obs, "action_mask": test_mask})[0]
    max_diff = float(np.max(np.abs(pt_out - ort_out)))
    print(f"  [ONNX Parity] PyTorch vs ORT max_diff={max_diff:.2e}")

    pol_v1 = make_onnx_v1_policy()
    pol_oracle = lambda st, _o, m: oracle_action_v2(st, m)
    pol_v2 = make_onnx_v2_policy(args.save_onnx)

    if args.bench_fast > 0:
        print(f"\n=== Offline Campaign Benchmark (fast surrogate, {args.bench_fast} campaigns × 5 stages) ===")
        for label, pol in (("v1_onnx", pol_v1), ("oracle_v2", pol_oracle), ("v2_rl_onnx", pol_v2)):
            res = evaluate_policy(pol, mode="fast", n_episodes=args.bench_fast, seed=20_000)
            print(_fmt_bench(label, res))

    if args.bench_sheba > 0:
        print(f"\n=== Live Sheba Campaign Benchmark (deck_net.onnx + real story quests, {args.bench_sheba} campaigns × 5 stages) ===")
        for label, pol in (("v1_onnx", pol_v1), ("oracle_v2", pol_oracle), ("v2_rl_onnx", pol_v2)):
            res = evaluate_policy(pol, mode="sheba", n_episodes=args.bench_sheba, seed=30_000)
            print(_fmt_bench(label, res))


if __name__ == "__main__":
    main()
