"""Trismegistus v3 Progressive Curriculum Trainer (Teacher -> BC -> Masked PPO -> comparison -> ONNX).

Runs directly on Rust Chaldeas (`ChaldeasCurriculumEnv`) with ZERO dependency on legacy Sheba scorer.
Works identically on local PC (RTX 5060, <=4 CPU threads) and Google Colab (Linux GPU/CPU).

Usage:
    # Quick local sanity check (about a minute)
    python -m trismegistus.train_v3_curriculum --quick-test

    # Full progressive curriculum (Stage 0 -> 1 -> 2), then the comparison with simple rules
    python -m trismegistus.train_v3_curriculum --save-dir models/experiments/trismegistus_v3

    # Only the comparison, on battles that were never trained on
    python -m trismegistus.train_v3_curriculum --compare models/experiments/trismegistus_v3/trismegistus_v3.pt

A net is only worth anything if it beats the rules of `RULES` there: the older one lost to them unnoticed.

Everything in the observation is known to the app, but the contract does not hand over `upcoming` (the battles of the story
after this one) and `defeats` (of this battle, also before the last raise) yet.
"""
from __future__ import annotations

import argparse
import copy
import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as nnf

from laplace import accounts
from laplace.stages import Pool, Stage
from trismegistus.chaldeas_curriculum import MAX_DEFEATS, MAX_LOSSES, MAX_SKILL, UPCOMING, ChaldeasCurriculumEnv

NUM_SLOTS = 12
SOON = 5  # the first of the upcoming battles, shown apart from all of them
GLOBAL_DIM = 26
SLOT_DIM = 26
OBS_DIM = GLOBAL_DIM + NUM_SLOTS * SLOT_DIM
# Actions: 0=Fight, then for each slot RaiseLevel, Ascend, 3 x RaiseSkill, Collect, and at the end Farm(ember), Farm(qp)
LEVEL, ASCEND, SKILL = 1, 1 + NUM_SLOTS, 1 + 2 * NUM_SLOTS
COLLECT = SKILL + 3 * NUM_SLOTS
EMBER = COLLECT + NUM_SLOTS
QP = EMBER + 1
N_ACTIONS = QP + 1


def _about(stages: list[Stage]) -> list[float]:
    """What a few battles are like: level, HP, share with a boss"""
    if not stages:
        return [0.0] * 3
    return [
        float(np.mean([s.level for s in stages])) / 100.0,
        float(np.mean([math.log10(max(sum(map(sum, s.hp)), 1)) for s in stages])) / 7.0,
        float(np.mean([s.boss for s in stages])),
    ]


class VectorizedCurriculumEnv:
    """Fixed-shape (observation, action mask) wrapper around `ChaldeasCurriculumEnv`."""

    def __init__(self, pool: Pool, curriculum_stage: int = 0, seed: int = 42, **options: Any) -> None:
        self.env = ChaldeasCurriculumEnv(pool, curriculum_stage=curriculum_stage, seed=seed, **options)
        self.slots: list[int] = []  # slot 0..11 -> index in env.account.servants
        self.obs = np.zeros(OBS_DIM, np.float32)
        self.mask = np.zeros(N_ACTIONS, np.float32)

    def _action_to_env(self, act: int) -> tuple[str, Any]:
        if act == 0:
            return ("Fight", None)
        if act == EMBER:
            return ("Farm", "ember")
        if act == QP:
            return ("Farm", "qp")
        if act >= COLLECT:
            return ("Collect", self.slots[act - COLLECT])
        if act >= SKILL:
            return ("RaiseSkill", (self.slots[(act - SKILL) // 3], (act - SKILL) % 3))
        return ("Ascend", self.slots[act - ASCEND]) if act >= ASCEND else ("RaiseLevel", self.slots[act - LEVEL])

    def _encode(self) -> tuple[np.ndarray, np.ndarray]:
        env = self.env
        acc = env.account
        assert acc is not None
        st, coming = env.current_stage, env.upcoming
        stages = [st, *coming]

        # Against each battle, compared with the strongest one there, so that a battle with much HP does not count for more
        now = np.array([env.strengths(s, stages) for s in acc.servants])
        best = np.maximum(now.max(0), 1.0)
        now = now / best
        raised = np.array([env.strengths(s, stages, raised=True) for s in acc.servants]) / best
        later = slice(1, None) if coming else slice(0, 1)
        # Those who fight, and then those who could be worth the most in the battles to come
        front = [int(i) for i in np.argsort(-now[:, 0], kind="stable")[:accounts.PARTY]]
        others = [int(i) for i in np.argsort(-raised[:, later].mean(1), kind="stable") if i not in front]
        self.slots = (front + others)[:NUM_SLOTS]

        obs = np.zeros(OBS_DIM, dtype=np.float32)
        mask = np.zeros(N_ACTIONS, dtype=np.float32)
        sources = env.sources()
        may_raise = not env.must_fight
        for slot, idx in enumerate(self.slots):
            s = acc.servants[idx]
            meta, cap = env._svt_info(s), env._asc_cap(s)
            ascension = env.next_ascension(s)
            can_lv, can_asc = env.can_feed(idx), env.can_pay(ascension)
            can_sk = [env.can_pay(env.next_skill(s, k)) for k in range(3)]
            source = env.best_source(idx, sources) if sources else None
            goal = env.goal(idx)
            lack = sum(env.missing(goal).values()) / max(sum(goal[1].values()), 1) if goal else 0.0
            if may_raise:
                mask[LEVEL + slot], mask[ASCEND + slot] = can_lv, can_asc
                mask[SKILL + 3 * slot:SKILL + 3 * slot + 3] = can_sk
                mask[COLLECT + slot] = source is not None
            base = GLOBAL_DIM + slot * SLOT_DIM
            obs[base:base + SLOT_DIM] = [
                1.0,
                meta["rarity"] / 5.0,
                s["lv"] / 90.0,
                s["lv"] / max(cap, 1),
                s["limitCount"] / 4.0,
                s["tdLv"] / 5.0,
                *(n / 10.0 for n in s["skillLvs"]),
                can_lv,
                can_asc,
                *can_sk,
                min(math.log10(1 + env.embers_to_cap(idx)) / 3.0, 1.0),
                ascension is not None,
                lack,
                goal is not None and env.inv.qp < goal[0],
                source is not None,
                min(source[0].ap * source[1] / 200.0, 1.0) if source else 0.0,
                idx in front,
                min(now[idx, 0], 2.0) / 2.0,
                min(raised[idx, 0], 5.0) / 5.0,
                min(now[idx, later].mean(), 2.0) / 2.0,
                min(raised[idx, later].mean(), 5.0) / 5.0,
                min(raised[idx, later].max(), 5.0) / 5.0,
            ]

        if may_raise and env.may_farm:
            mask[EMBER] = mask[QP] = 1.0
        if env.losses < MAX_LOSSES or not mask.any():
            mask[0] = 1.0

        total_hp = max(1, sum(map(sum, st.hp)))
        obs[:GLOBAL_DIM] = [
            env.may_farm,
            env.ahead_mode,
            env.losses / MAX_LOSSES,
            env.defeats / MAX_DEFEATS,
            min(math.log10(max(env.inv.qp, 1)) / 9.0, 1.0),
            min(math.log10(1 + env.inv.embers) / 4.0, 1.0),
            acc.cost_limit / 120.0,
            min(accounts.main_level(acc) / 90.0, 1.0),
            min(st.level / 100.0, 1.0),
            st.friend,
            st.boss,
            min(len(st.hp) / 3.0, 1.0),
            min(math.log10(total_hp) / 7.0, 1.0),
            st.places / accounts.PARTY,
            # Strength against HP says more about a battle than either
            math.log10(max(float(np.sort(now[:, 0] * best[0])[-5:].sum()), 1.0)) / 6.0,
            math.log10(max(float(best[later].mean()), 1.0)) / 6.0,
            *_about(coming[:1]),
            *_about(coming[:SOON]),
            *_about(coming),
            len(coming) / UPCOMING,
        ]
        self.obs, self.mask = obs, mask
        return obs, mask

    def reset(self, *, seed: int | None = None) -> tuple[np.ndarray, np.ndarray]:
        self.env.reset(seed=seed)
        return self._encode()

    def step(self, act: int) -> tuple[np.ndarray, np.ndarray, float, bool, dict[str, Any]]:
        _, rew, done, info = self.env.step(self._action_to_env(act))
        obs, mask = self._encode()
        return obs, mask, rew, done, info


class TrismegistusV3Net(nn.Module):
    """Compact Actor-Critic MLP for Trismegistus v3 (`OBS_DIM -> N_ACTIONS logits, 1 value`)."""

    def __init__(self, obs_dim: int = OBS_DIM, n_actions: int = N_ACTIONS, hid: int = 192) -> None:
        super().__init__()
        self.in_proj = nn.Sequential(nn.Linear(obs_dim, hid), nn.LayerNorm(hid), nn.SiLU())
        self.block1 = nn.Sequential(nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Linear(hid, hid))
        self.block2 = nn.Sequential(nn.Linear(hid, hid), nn.LayerNorm(hid), nn.SiLU(), nn.Linear(hid, hid))
        self.policy_head = nn.Linear(hid, n_actions)
        self.value_head = nn.Linear(hid, 1)

    def forward(self, obs: torch.Tensor, action_mask: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.in_proj(obs)
        h = h + self.block1(h)
        h = h + self.block2(h)
        logits = self.policy_head(h)
        neg_inf = torch.tensor(-1e9, dtype=logits.dtype, device=logits.device)
        masked_logits = torch.where(action_mask > 0.5, logits, neg_inf)
        val = self.value_head(h).squeeze(-1)
        return masked_logits, val


class OnnxPolicyWrapper(nn.Module):
    """Actor-only ONNX wrapper: `(obs[B, OBS_DIM], action_mask[B, N_ACTIONS]) -> masked_logits[B, N_ACTIONS]`."""

    def __init__(self, net: TrismegistusV3Net) -> None:
        super().__init__()
        self.net = net

    def forward(self, obs: torch.Tensor, action_mask: torch.Tensor) -> torch.Tensor:
        masked_logits, _ = self.net(obs, action_mask)
        return masked_logits


# -- rules, to learn from and to be compared with ---------------------------------------------------------
Rule = Callable[[VectorizedCurriculumEnv, np.random.Generator], int]
RAISES = 4  # of the rules before the battle is tried again


def _towards(venv: VectorizedCurriculumEnv, slots: list[int]) -> int | None:
    """The next step to finish the first of these servants for whom anything can be done: levels, ascension, then skills.
    What is missing for that is farmed, if that is allowed."""
    env, mask = venv.env, venv.mask
    for slot in slots:
        idx = venv.slots[slot]
        svt = env.account.servants[idx]
        ascension = env.next_ascension(svt)
        if mask[ASCEND + slot]:
            return ASCEND + slot
        if ascension is not None:
            if mask[COLLECT + slot]:
                return COLLECT + slot
            if mask[QP] and not env.missing(ascension) and env.inv.qp < ascension[0]:
                return QP
            # What this one needs cannot be had, so somebody else
        elif env.exp_to_cap(idx):
            if mask[LEVEL + slot]:
                return LEVEL + slot
            if mask[EMBER]:
                return QP if env.inv.qp < env.yields.qp_per_ember * 10 else EMBER
        payable = [k for k in range(3) if mask[SKILL + 3 * slot + k]]
        if payable:
            return SKILL + 3 * slot + min(payable, key=lambda k: svt["skillLvs"][k])
    return None


def _prepared(order: Callable[[VectorizedCurriculumEnv], list[int]]) -> Rule:
    """Fights, and raises after a defeat or `ahead` a few times before the next try. The order says who comes first."""
    def rule(venv: VectorizedCurriculumEnv, rng: np.random.Generator) -> int:
        env, mask = venv.env, venv.mask
        wants = (env.defeats > 0 or env.ahead_mode) and env.since_fight < RAISES
        if mask[0] and not wants:
            return 0
        act = _towards(venv, order(venv))
        if act is None:
            act = 0 if mask[0] else int(rng.choice(np.flatnonzero(mask)))
        return act
    return rule


def _by(column: int) -> Callable[[VectorizedCurriculumEnv], list[int]]:
    def order(venv: VectorizedCurriculumEnv) -> list[int]:
        rows = venv.obs[GLOBAL_DIM:].reshape(NUM_SLOTS, SLOT_DIM)[:len(venv.slots)]
        return [int(i) for i in np.argsort(-rows[:, column], kind="stable")]
    return order


def never_raise(venv: VectorizedCurriculumEnv, rng: np.random.Generator) -> int:
    return 0  # also where the mask wants something else, as that is the point of it


RULES: dict[str, Rule] = {
    "never raise": never_raise,
    "random": lambda venv, rng: int(rng.choice(np.flatnonzero(venv.mask))),
    "highest rarity": _prepared(_by(1)),
    "best now": _prepared(_by(22)),
    "best ahead": _prepared(_by(24)),
}
TEACHER = "best ahead"


def collect_teacher_demos(pool: Pool, n_episodes: int = 60, seed: int = 2026) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Steps of the rule that raises who is worth the most in the battles to come, and then tries again."""
    obs_list, mask_list, act_list, cleared = [], [], [], 0
    rng = np.random.default_rng(seed)
    t0 = time.perf_counter()
    envs = [VectorizedCurriculumEnv(pool, curriculum_stage=st, seed=seed) for st in (0, 1, 2)]
    for ep in range(n_episodes):
        venv = envs[ep % 3]
        obs, mask = venv.reset(seed=seed + ep)
        done = False
        while not done:
            act = RULES[TEACHER](venv, rng)
            obs_list.append(obs)
            mask_list.append(mask)
            act_list.append(act)
            obs, mask, _, done, info = venv.step(act)
        cleared += bool(info.get("campaign_cleared"))

    print(f"[Teacher] {len(act_list)} steps, {n_episodes} episodes, {cleared / n_episodes * 100:.0f}% cleared, {time.perf_counter()-t0:.1f}s", flush=True)
    return np.asarray(obs_list, np.float32), np.asarray(mask_list, np.float32), np.asarray(act_list, np.int64)


def bc_warmstart(
    net: TrismegistusV3Net,
    X: np.ndarray,
    M: np.ndarray,
    Y: np.ndarray,
    *,
    epochs: int = 12,
    lr: float = 1e-3,
    batch_size: int = 128,
    device: str = "cpu",
) -> None:
    net.to(device).train()
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    xt, mt, yt = torch.from_numpy(X).to(device), torch.from_numpy(M).to(device), torch.from_numpy(Y).to(device)
    n = len(Y)
    for ep in range(1, epochs + 1):
        perm = torch.randperm(n, device=device)
        tot_loss = 0.0
        nb = 0
        for s in range(0, n, batch_size):
            idx = perm[s : s + batch_size]
            logits, _ = net(xt[idx], mt[idx])
            loss = nnf.cross_entropy(logits, yt[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot_loss += float(loss.item())
            nb += 1
        if ep == 1 or ep == epochs or ep % 4 == 0:
            net.eval()
            with torch.inference_mode():
                acc = float((net(xt, mt)[0].argmax(dim=-1) == yt).float().mean().item())
            print(f"  [BC] epoch {ep:2d}/{epochs} | loss={tot_loss/max(nb,1):.4f} | acc={acc*100:.1f}%", flush=True)
            net.train()


def _result(venv: VectorizedCurriculumEnv) -> tuple[float, float, float, float]:
    """The share of the battles won, all of them won, defeats, AP"""
    env = venv.env
    return env.stage_idx / len(env.stages), float(env.stage_idx == len(env.stages)), env.lost, env.inv.ap_spent


def rollouts(net: TrismegistusV3Net, envs: list[VectorizedCurriculumEnv], seeds: list[int], device: str, *,
             greedy: bool = False) -> list[dict[str, Any]]:
    """One episode in each environment, side by side, so that the net is asked for all of them at once."""
    eps: list[dict[str, Any]] = [{k: [] for k in ("obs", "mask", "act", "lp", "val", "rew")} | {"cleared": False} for _ in envs]
    for venv, seed in zip(envs, seeds, strict=True):
        venv.reset(seed=seed)
    active = list(range(len(envs)))
    while active:
        obs, mask = (np.stack([getattr(envs[i], name) for i in active]) for name in ("obs", "mask"))
        with torch.inference_mode():
            logits, val = net(torch.from_numpy(obs).to(device), torch.from_numpy(mask).to(device))
            dist = torch.distributions.Categorical(logits=logits)
            act_t = logits.argmax(-1) if greedy else dist.sample()
            acts, lps, vals = act_t.cpu().numpy(), dist.log_prob(act_t).cpu().numpy(), val.cpu().numpy()
        going = []
        for row, i in enumerate(active):
            _, _, rew, done, info = envs[i].step(int(acts[row]))
            for k, x in zip(("obs", "mask", "act", "lp", "val", "rew"), (obs[row], mask[row], acts[row], lps[row], vals[row], rew), strict=True):
                eps[i][k].append(x)
            eps[i]["cleared"] |= bool(info.get("campaign_cleared"))
            if not done:
                going.append(i)
        active = going
    for ep, venv in zip(eps, envs, strict=True):
        ep["result"] = _result(venv)
    return eps


def ppo_train_curriculum(
    net: TrismegistusV3Net,
    pool: Pool,
    *,
    stages: list[int],
    iters_per_stage: int = 60,
    eps_per_iter: int = 64,
    lr: float = 1e-4,
    kl_coef: float = 0.05,
    gamma: float = 0.99,  # a dozen steps can lie between a raise and the battle that it wins
    lam: float = 0.95,
    clip_eps: float = 0.2,
    ent_coef: float = 0.008,
    device: str = "cpu",
    seed: int = 2026,
) -> None:
    net.to(device)
    ref_net = copy.deepcopy(net).to(device).eval()
    for p in ref_net.parameters():
        p.requires_grad_(False)
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    t0 = time.perf_counter()

    for st in stages:
        envs = [VectorizedCurriculumEnv(pool, curriculum_stage=st, seed=seed) for _ in range(eps_per_iter)]
        print(f"\n=== [PPO] Stage {st} ({iters_per_stage} iters x {eps_per_iter} eps) ===", flush=True)
        for it in range(1, iters_per_stage + 1):
            net.eval()
            first = seed + (st + 1) * 10_000_000 + it * eps_per_iter  # no episode comes twice
            eps = rollouts(net, envs, [first + n for n in range(eps_per_iter)], device)
            b_ret, b_adv = [], []
            for ep in eps:
                rew, val = np.asarray(ep["rew"], np.float32), np.asarray([*ep["val"], 0.0], np.float32)
                advs, gae = np.zeros_like(rew), 0.0
                for t in reversed(range(len(rew))):
                    gae = rew[t] + gamma * val[t + 1] - val[t] + gamma * lam * gae
                    advs[t] = gae
                b_adv.append(advs)
                b_ret.append(advs + val[:-1])

            both = lambda k: np.asarray([x for ep in eps for x in ep[k]])  # noqa: E731
            X, M, A, OLD_LP, RET, ADV = (torch.from_numpy(x).to(device) for x in (
                both("obs"), both("mask"), both("act").astype(np.int64), both("lp").astype(np.float32), np.concatenate(b_ret), np.concatenate(b_adv)))
            ADV = (ADV - ADV.mean()) / (ADV.std() + 1e-6)

            net.train()
            n = len(A)
            for _ in range(3):
                perm = torch.randperm(n, device=device)
                for s in range(0, n, 256):
                    idx = perm[s : s + 256]
                    logits, val = net(X[idx], M[idx])
                    dist = torch.distributions.Categorical(logits=logits)
                    ratio = torch.exp(torch.clamp(dist.log_prob(A[idx]) - OLD_LP[idx], -5.0, 5.0))
                    s1 = ratio * ADV[idx]
                    s2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * ADV[idx]
                    loss = -torch.min(s1, s2).mean() + 0.5 * nnf.mse_loss(val, RET[idx]) - ent_coef * dist.entropy().mean()
                    if kl_coef > 0.0:
                        with torch.inference_mode():
                            ref_logits, _ = ref_net(X[idx], M[idx])
                        p_ref = nnf.softmax(ref_logits, dim=-1)
                        kl = (p_ref * (nnf.log_softmax(ref_logits, dim=-1) - nnf.log_softmax(logits, dim=-1))).sum(dim=-1).mean()
                        loss = loss + kl_coef * kl
                    opt.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5)
                    opt.step()

            print(
                f"  [S{st} Iter {it:3d}/{iters_per_stage}] clear={np.mean([ep['cleared'] for ep in eps])*100:5.1f}% | "
                f"ret={np.mean([sum(ep['rew']) for ep in eps]):+6.2f} | AP={np.mean([ep['result'][3] for ep in eps]):5.1f} | "
                f"steps={n:4d} ({time.perf_counter()-t0:.0f}s)",
                flush=True,
            )


def compare(net: TrismegistusV3Net, pool: Pool, *, episodes: int = 300, stage: int = 2, seed: int = 77_000_000, device: str = "cpu") -> dict[str, np.ndarray]:
    """The net and the rules with the same accounts, on battles of the story that were never trained on.

    Five tries for each battle hide much of what raising is worth, so look at the defeats too.

    @return name -> (episodes, 4), see `_result`"""
    net.to(device).eval()
    seeds = [seed + n for n in range(episodes)]
    out = {}
    envs = [VectorizedCurriculumEnv(pool, curriculum_stage=stage, held_out=True) for _ in seeds]
    out["net"] = np.array([ep["result"] for ep in rollouts(net, envs, seeds, device, greedy=True)], float)
    venv = envs[0]
    for name, rule in RULES.items():
        rows = []
        for s in seeds:
            rng, done = np.random.default_rng(s), False
            venv.reset(seed=s)
            while not done:
                *_, done, _ = venv.step(rule(venv, rng))
            rows.append(_result(venv))
        out[name] = np.array(rows, float)

    half = lambda x: 1.96 * x.std(ddof=1) / len(x) ** 0.5  # noqa: E731
    print(f"\n=== Stage {stage}, {episodes} new accounts, battles that were never trained on (95% intervals) ===")
    print(f"{'':16}{'battles won':>16}{'all won':>10}{'defeats':>9}{'AP':>8}{'net is better by':>24}")
    for name, rows in out.items():
        d = (out["net"] - rows)[:, 0] * 100
        better = "" if name == "net" else f"{d.mean():+.1f} [{d.mean() - half(d):+.1f}, {d.mean() + half(d):+.1f}]"
        print(f"{name:16}{rows[:, 0].mean()*100:9.1f} ±{half(rows[:, 0])*100:4.1f}%{rows[:, 1].mean()*100:9.1f}%{rows[:, 2].mean():9.2f}{rows[:, 3].mean():8.0f}{better:>24}", flush=True)
    return out


def export_trismegistus_v3_onnx(net: TrismegistusV3Net, out_onnx: Path) -> None:
    import onnx
    import onnxruntime as ort

    wrapper = OnnxPolicyWrapper(copy.deepcopy(net).cpu().eval()).eval()
    dummy_obs = torch.zeros(1, OBS_DIM, dtype=torch.float32)
    dummy_mask = torch.ones(1, N_ACTIONS, dtype=torch.float32)
    out_onnx.parent.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(
        wrapper,
        (dummy_obs, dummy_mask),
        str(out_onnx),
        input_names=["obs", "action_mask"],
        output_names=["masked_logits"],
        dynamic_axes={"obs": {0: "batch"}, "action_mask": {0: "batch"}, "masked_logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )
    onnx.checker.check_model(onnx.load(str(out_onnx)))
    sess = ort.InferenceSession(str(out_onnx), providers=["CPUExecutionProvider"])
    y = sess.run(["masked_logits"], {"obs": dummy_obs.numpy(), "action_mask": dummy_mask.numpy()})[0]
    assert y.shape == (1, N_ACTIONS)
    print(f"[Exported & Verified ONNX] {out_onnx} ({out_onnx.stat().st_size:,} bytes, shape={y.shape})", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Trismegistus v3 Progressive Curriculum Trainer")
    parser.add_argument("--quick-test", action="store_true", help="Fast end-to-end sanity test (about a minute)")
    parser.add_argument("--compare", type=Path, help="only compare this .pt with the rules")
    parser.add_argument("--teacher-eps", type=int, default=1500)
    parser.add_argument("--bc-epochs", type=int, default=12)
    parser.add_argument("--stages", type=str, default="0,1,2")
    parser.add_argument("--iters-per-stage", type=int, default=60)
    parser.add_argument("--eps-per-iter", type=int, default=64)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--kl-coef", type=float, default=0.05)
    parser.add_argument("--compare-eps", type=int, default=300)
    parser.add_argument("--save-dir", type=Path, default=Path("models/experiments/trismegistus_v3"))
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    if args.quick_test:
        args.teacher_eps, args.bc_epochs, args.iters_per_stage, args.eps_per_iter, args.compare_eps = 60, 4, 2, 8, 20

    torch.manual_seed(args.seed)
    torch.set_num_threads(min(4, max(1, args.cpu_threads)))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[Trismegistus v3] device={device} | threads={torch.get_num_threads()} | obs={OBS_DIM} | actions={N_ACTIONS}", flush=True)

    pool = Pool.load()
    net = TrismegistusV3Net()
    if args.compare:
        saved = torch.load(args.compare, map_location="cpu", weights_only=True)
        if (saved["obs_dim"], saved["n_actions"]) != (OBS_DIM, N_ACTIONS):
            raise SystemExit(f"{args.compare} was trained with other inputs or actions")
        net.load_state_dict(saved["state_dict"])
        compare(net, pool, episodes=args.compare_eps, device=device)
        return

    X, M, Y = collect_teacher_demos(pool, n_episodes=args.teacher_eps, seed=args.seed)
    bc_warmstart(net, X, M, Y, epochs=args.bc_epochs, device=device)
    ppo_train_curriculum(net, pool, stages=[int(s) for s in args.stages.split(",") if s.strip()], iters_per_stage=args.iters_per_stage,
                         eps_per_iter=args.eps_per_iter, lr=args.lr, kl_coef=args.kl_coef, device=device, seed=args.seed)

    # Saved first: the comparison takes a while
    args.save_dir.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": net.state_dict(), "obs_dim": OBS_DIM, "n_actions": N_ACTIONS}, args.save_dir / "trismegistus_v3.pt")
    export_trismegistus_v3_onnx(net, args.save_dir / "trismegistus_v3.onnx")
    compare(net, pool, episodes=args.compare_eps, device=device)


if __name__ == "__main__":
    main()
