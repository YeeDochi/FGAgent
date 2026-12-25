"""Trismegistus v1 (트리스메기스투스 1호기): Servant Growth & Resource Orchestration Policy.

Given the current account state (QP, embers, AP/apples, top-12 candidate servants with Sheba/DeckNet What-If
deltas) and target quest summary, outputs a masked discrete decision over 28 actions:
  - 0      : FIGHT (challenge the target quest now)
  - 1..12  : LEVEL_UP(slot 0..11) (feed embers or ascend candidate servant)
  - 13..24 : SKILL_UP(slot 0..11) (upgrade key skill of candidate servant)
  - 25     : FARM_EMBER (Caldea Gate Ember Gathering)
  - 26     : FARM_QP (Caldea Gate Treasure Vault)
  - 27     : FARM_MAT (Training Grounds / material free quest)

Frozen v1 ONNX contract:
  - Input  `obs`          : float32[batch, 212] (20 global + 12 * 16 candidate servant features)
  - Input  `action_mask`  : float32[batch, 28]  (1.0 = legal, 0.0 = illegal)
  - Output `masked_logits`: float32[batch, 28]  (illegal actions masked to -1e9)
"""
from __future__ import annotations

import argparse
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as nnf

GLOBAL_DIM = 20
CANDIDATE_SLOTS = 12
CANDIDATE_DIM = 16
OBS_DIM = GLOBAL_DIM + CANDIDATE_SLOTS * CANDIDATE_DIM  # 212
NUM_ACTIONS = 28

ACTION_FIGHT = 0
ACTION_LEVEL_BASE = 1    # 1..12
ACTION_SKILL_BASE = 13   # 13..24
ACTION_FARM_EMBER = 25
ACTION_FARM_QP = 26
ACTION_FARM_MAT = 27

DEFAULT_PT = Path("models/trismegistus_mlp_v1.pt")
DEFAULT_ONNX = Path("models/trismegistus_mlp_v1.onnx")


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else float(x)


@dataclass(frozen=True)
class CandidateState:
    """One growth candidate servant (up to 12 slots)."""

    servant_id: str
    in_current_party: bool
    rarity: int
    level: int
    natural_max_level: int
    ascension: int
    avg_skill_level: float
    np_level: int
    class_advantage: float
    delta_win_level: float
    delta_score_level: float
    delta_win_skill: float
    can_level_now: bool
    can_ascend_now: bool
    can_skill_now: bool
    is_support_role: bool = False


@dataclass(frozen=True)
class GrowthState:
    """Complete input state for Trismegistus v1 (212-dim observation + 28-dim action mask)."""

    current_win_rate: float
    current_strength: float
    quest_total_hp: int
    quest_waves: int
    quest_break_bars: int
    quest_is_boss: bool
    qp: int
    embers: int
    ap: int
    usable_apples: int
    roster_size: int
    avg_top6_lv_ratio: float
    has_ember_shortage: bool
    has_qp_shortage: bool
    has_mat_shortage: bool
    consecutive_losses: int
    candidates: tuple[CandidateState, ...] = ()


def encode_growth_state(state: GrowthState) -> tuple[np.ndarray, np.ndarray]:
    """Encode GrowthState into (obs[212] float32, mask[28] float32)."""
    obs = np.zeros(OBS_DIM, dtype=np.float32)
    mask = np.zeros(NUM_ACTIONS, dtype=np.float32)
    cands = state.candidates[:CANDIDATE_SLOTS]

    max_dlv = max((c.delta_win_level for c in cands), default=0.0)
    max_dsk = max((c.delta_win_skill for c in cands), default=0.0)
    can_lv_any = any((c.can_level_now or c.can_ascend_now) and c.level < c.natural_max_level for c in cands)
    can_sk_any = any(c.can_skill_now and c.avg_skill_level < 10.0 for c in cands)

    # Global [0..19]
    obs[0] = _clip(state.current_win_rate)
    obs[1] = _clip(state.current_strength)
    obs[2] = _clip(math.log10(max(state.quest_total_hp, 1)) / 7.0)
    obs[3] = _clip(state.quest_waves / 3.0)
    obs[4] = _clip(state.quest_break_bars / 5.0)
    obs[5] = 1.0 if state.quest_is_boss else 0.0
    obs[6] = _clip(math.log10(max(state.qp, 1)) / 9.0)
    obs[7] = _clip(state.embers / 200.0)
    obs[8] = _clip(state.ap / 140.0)
    obs[9] = _clip(state.usable_apples / 20.0)
    obs[10] = _clip(state.roster_size / 30.0)
    obs[11] = _clip(state.avg_top6_lv_ratio)
    obs[12] = _clip(max_dlv)
    obs[13] = _clip(max_dsk)
    obs[14] = 1.0 if can_lv_any else 0.0
    obs[15] = 1.0 if can_sk_any else 0.0
    obs[16] = 1.0 if state.has_ember_shortage else 0.0
    obs[17] = 1.0 if state.has_qp_shortage else 0.0
    obs[18] = 1.0 if state.has_mat_shortage else 0.0
    obs[19] = _clip(state.consecutive_losses / 3.0)

    # Candidates [20..211]
    for i, c in enumerate(cands):
        base = GLOBAL_DIM + i * CANDIDATE_DIM
        obs[base + 0] = 1.0
        obs[base + 1] = 1.0 if c.in_current_party else 0.0
        obs[base + 2] = _clip(c.rarity / 5.0)
        obs[base + 3] = _clip(c.level / max(1, c.natural_max_level))
        obs[base + 4] = _clip(c.level / 90.0)
        obs[base + 5] = _clip(c.ascension / 4.0)
        obs[base + 6] = _clip(c.avg_skill_level / 10.0)
        obs[base + 7] = _clip(c.np_level / 5.0)
        obs[base + 8] = _clip(c.class_advantage / 2.0)
        obs[base + 9] = _clip(c.delta_win_level * 2.0, -1.0, 1.0) * 0.5 + 0.5
        obs[base + 10] = _clip(c.delta_score_level * 2.0, -1.0, 1.0) * 0.5 + 0.5
        obs[base + 11] = _clip(c.delta_win_skill * 2.0, -1.0, 1.0) * 0.5 + 0.5
        obs[base + 12] = 1.0 if c.can_level_now else 0.0
        obs[base + 13] = 1.0 if c.can_ascend_now else 0.0
        obs[base + 14] = 1.0 if c.can_skill_now else 0.0
        obs[base + 15] = 1.0 if c.is_support_role else 0.0

        if (c.can_level_now or c.can_ascend_now) and c.level < c.natural_max_level:
            mask[ACTION_LEVEL_BASE + i] = 1.0
        if c.can_skill_now and c.avg_skill_level < 10.0:
            mask[ACTION_SKILL_BASE + i] = 1.0

    can_farm = state.ap >= 10 or state.usable_apples > 0
    if can_farm:
        mask[ACTION_FARM_EMBER] = 1.0
        mask[ACTION_FARM_QP] = 1.0
        mask[ACTION_FARM_MAT] = 1.0

    # FIGHT is always legal unless stuck in 3+ consecutive losses with another legal option
    if state.consecutive_losses < 3 or mask[1:].sum() == 0:
        mask[ACTION_FIGHT] = 1.0

    return obs, mask


def decode_action(action: int, candidates: Sequence[CandidateState] = ()) -> dict[str, Any]:
    """Decode action ID 0..27 into a structured tool command for the harness."""
    if action == ACTION_FIGHT:
        return {"action": "FIGHT", "action_id": action}
    if ACTION_LEVEL_BASE <= action < ACTION_SKILL_BASE:
        slot = action - ACTION_LEVEL_BASE
        sid = candidates[slot].servant_id if slot < len(candidates) else None
        return {"action": "LEVEL_UP", "slot": slot, "servant_id": sid, "action_id": action}
    if ACTION_SKILL_BASE <= action < ACTION_FARM_EMBER:
        slot = action - ACTION_SKILL_BASE
        sid = candidates[slot].servant_id if slot < len(candidates) else None
        return {"action": "SKILL_UP", "slot": slot, "servant_id": sid, "action_id": action}
    if action == ACTION_FARM_EMBER:
        return {"action": "FARM_EMBER", "action_id": action}
    if action == ACTION_FARM_QP:
        return {"action": "FARM_QP", "action_id": action}
    if action == ACTION_FARM_MAT:
        return {"action": "FARM_MAT", "action_id": action}
    raise ValueError(f"Unknown Trismegistus action ID: {action}")


def oracle_action(state: GrowthState, mask: np.ndarray) -> int:
    """Reference teacher policy for generating v1 supervised training trajectories."""
    cands = state.candidates[:CANDIDATE_SLOTS]

    # 1. If win rate is high enough (or no losses and >= 75% win rate), FIGHT!
    fight_threshold = 0.80 if state.quest_is_boss else 0.72
    if mask[ACTION_FIGHT] > 0.5 and state.current_win_rate >= fight_threshold and state.consecutive_losses == 0:
        return ACTION_FIGHT

    # 2. Score immediate legal upgrades (LEVEL_UP / SKILL_UP) by expected Δwin + Δscore
    best_upgrade = -1
    best_gain = 0.025  # minimum meaningful gain
    for i, c in enumerate(cands):
        lv_act = ACTION_LEVEL_BASE + i
        if mask[lv_act] > 0.5:
            gain = c.delta_win_level + 0.35 * c.delta_score_level + (0.04 if c.in_current_party else 0.0)
            if gain > best_gain:
                best_gain = gain
                best_upgrade = lv_act
        sk_act = ACTION_SKILL_BASE + i
        if mask[sk_act] > 0.5:
            gain = c.delta_win_skill + (0.03 if c.in_current_party else 0.0)
            if gain > best_gain:
                best_gain = gain
                best_upgrade = sk_act
    if best_upgrade >= 0:
        return best_upgrade

    # 3. Need resources to upgrade? Farm what is actually blocking!
    if state.has_qp_shortage and mask[ACTION_FARM_QP] > 0.5:
        return ACTION_FARM_QP
    if state.has_ember_shortage and mask[ACTION_FARM_EMBER] > 0.5:
        return ACTION_FARM_EMBER
    if state.has_mat_shortage and mask[ACTION_FARM_MAT] > 0.5:
        return ACTION_FARM_MAT

    # 4. If stuck on a hard fight with low win rate and we can still farm embers, farm embers
    if state.current_win_rate < 0.65 and state.avg_top6_lv_ratio < 0.92 and mask[ACTION_FARM_EMBER] > 0.5:
        return ACTION_FARM_EMBER

    # 5. Otherwise fight if legal, else first legal action
    if mask[ACTION_FIGHT] > 0.5:
        return ACTION_FIGHT
    return int(np.argmax(mask))


def sample_synthetic_state(rng: np.random.Generator) -> GrowthState:
    """Generate a realistic account + quest + What-If scenario (fresh, mid, and late accounts)."""
    stage = str(rng.choice(["fresh", "mid", "late"], p=[0.45, 0.35, 0.20]))
    is_boss = bool(rng.random() < (0.35 if stage == "fresh" else 0.55))
    win_rate = float(np.clip(rng.beta(2.0, 2.5) if is_boss else rng.beta(3.0, 2.0), 0.0, 1.0))
    strength = float(np.clip(win_rate * 0.75 + rng.uniform(0.0, 0.25), 0.0, 1.0))

    qp = int(10 ** rng.uniform(4.0, 8.5))
    embers = int(rng.integers(0, 180)) if rng.random() < 0.65 else int(rng.integers(0, 15))
    ap = int(rng.integers(0, 140))
    apples = int(rng.integers(0, 25))
    n_cands = int(rng.integers(3, 13)) if stage == "fresh" else int(rng.integers(6, 13))

    cands: list[CandidateState] = []
    for i in range(n_cands):
        rarity = int(rng.choice([1, 2, 3, 4, 5], p=[0.1, 0.15, 0.35, 0.25, 0.15]))
        nat_max = {1: 60, 2: 65, 3: 70, 4: 80, 5: 90}[rarity]
        lv_ratio = float(rng.uniform(0.15, 0.65) if stage == "fresh" else rng.uniform(0.45, 1.0) if stage == "mid" else rng.uniform(0.75, 1.0))
        lv = max(1, min(nat_max, int(round(nat_max * lv_ratio))))
        asc = min(4, int(lv_ratio * 4.5))
        avg_sk = float(rng.uniform(1.0, 5.0) if stage == "fresh" else rng.uniform(3.0, 10.0))
        adv = float(rng.choice([0.5, 1.0, 1.5, 2.0], p=[0.1, 0.45, 0.2, 0.25]))

        headroom = max(0.0, 1.0 - win_rate)
        dlv = float(headroom * (1.0 - lv / nat_max) * (0.5 + 0.5 * (adv / 2.0)) * rng.uniform(0.1, 0.85))
        dscore = float(np.clip(dlv * rng.uniform(0.6, 1.2), 0.0, 1.0))
        dsk = float(headroom * (1.0 - avg_sk / 10.0) * rng.uniform(0.05, 0.55))

        at_cap = lv < nat_max and rng.random() < 0.25
        can_lv = (lv < nat_max) and (not at_cap) and (embers >= 10) and (qp >= 100_000)
        can_asc = (lv < nat_max) and at_cap and (qp >= 300_000) and (rng.random() < 0.55)
        can_sk = (avg_sk < 10.0) and (qp >= 500_000) and (rng.random() < 0.5)

        cands.append(
            CandidateState(
                servant_id=f"svt_{i}",
                in_current_party=i < 6,
                rarity=rarity,
                level=lv,
                natural_max_level=nat_max,
                ascension=asc,
                avg_skill_level=avg_sk,
                np_level=int(rng.integers(1, 6)),
                class_advantage=adv,
                delta_win_level=dlv,
                delta_score_level=dscore,
                delta_win_skill=dsk,
                can_level_now=can_lv,
                can_ascend_now=can_asc,
                can_skill_now=can_sk,
                is_support_role=bool(rng.random() < 0.3),
            )
        )

    top6_ratio = float(np.mean([c.level / c.natural_max_level for c in cands[:6]]))
    has_qp_short = qp < 300_000
    has_ember_short = embers < 10 and any(c.level < c.natural_max_level for c in cands)
    has_mat_short = (not has_qp_short) and (not has_ember_short) and any(
        (not c.can_ascend_now and c.level < c.natural_max_level) or (not c.can_skill_now and c.avg_skill_level < 10)
        for c in cands[:6]
    ) and rng.random() < 0.45

    return GrowthState(
        current_win_rate=win_rate,
        current_strength=strength,
        quest_total_hp=int(10 ** (rng.uniform(4.2, 5.5) if stage == "fresh" else rng.uniform(5.0, 6.4))),
        quest_waves=int(rng.integers(1, 4)),
        quest_break_bars=int(rng.integers(1, 4)) if is_boss and stage != "fresh" else 0,
        quest_is_boss=is_boss,
        qp=qp,
        embers=embers,
        ap=ap,
        usable_apples=apples,
        roster_size=max(n_cands, int(rng.integers(n_cands, n_cands + 25))),
        avg_top6_lv_ratio=top6_ratio,
        has_ember_shortage=has_ember_short,
        has_qp_shortage=has_qp_short,
        has_mat_shortage=has_mat_short,
        consecutive_losses=int(rng.choice([0, 1, 2, 3], p=[0.65, 0.15, 0.1, 0.1])),
        candidates=tuple(cands),
    )


class TrismegistusNet(nn.Module):
    """Slot-shared masked policy network (exact 212-dim obs + 28-dim mask -> 28 masked logits).

    Uses shared per-candidate scoring heads over the 12 servant slots + max-pooled global head for
    FIGHT / FARM_EMBER / FARM_QP / FARM_MAT so slot selection generalizes cleanly (~22K params, ~95 KB ONNX).
    """

    def __init__(self, obs_dim: int = OBS_DIM, num_actions: int = NUM_ACTIONS, hidden: int = 64) -> None:
        super().__init__()
        self.global_enc = nn.Sequential(nn.Linear(GLOBAL_DIM, hidden), nn.GELU(), nn.Linear(hidden, hidden), nn.GELU())
        self.slot_enc = nn.Sequential(
            nn.Linear(CANDIDATE_DIM + hidden, hidden),
            nn.GELU(),
            nn.Linear(hidden, hidden),
            nn.GELU(),
        )
        self.level_head = nn.Linear(hidden, 1)
        self.skill_head = nn.Linear(hidden, 1)
        self.global_head = nn.Sequential(nn.Linear(hidden * 2, hidden), nn.GELU(), nn.Linear(hidden, 4))

    def forward(self, obs: torch.Tensor, action_mask: torch.Tensor) -> torch.Tensor:
        b = obs.shape[0]
        g = self.global_enc(obs[:, :GLOBAL_DIM])  # [B, H]
        slots = obs[:, GLOBAL_DIM:].reshape(b, CANDIDATE_SLOTS, CANDIDATE_DIM)  # [B, 12, 16]
        g_exp = g.unsqueeze(1).expand(b, CANDIDATE_SLOTS, g.shape[-1])
        h_slots = self.slot_enc(torch.cat((slots, g_exp), dim=-1))  # [B, 12, H]

        lv_logits = self.level_head(h_slots).squeeze(-1)  # [B, 12]
        sk_logits = self.skill_head(h_slots).squeeze(-1)  # [B, 12]
        pooled = h_slots.max(dim=1).values  # [B, H]
        g_logits = self.global_head(torch.cat((g, pooled), dim=-1))  # [B, 4] -> FIGHT, EMBER, QP, MAT

        logits = torch.cat((g_logits[:, 0:1], lv_logits, sk_logits, g_logits[:, 1:4]), dim=1)  # [B, 28]
        neg_inf = torch.tensor(-1e9, dtype=logits.dtype, device=logits.device)
        return torch.where(action_mask > 0.5, logits, neg_inf)


def train_trismegistus_v1(
    n_samples: int = 24_000,
    epochs: int = 25,
    batch_size: int = 256,
    lr: float = 2e-3,
    seed: int = 42,
    save_pt: Path = DEFAULT_PT,
    save_onnx: Path = DEFAULT_ONNX,
) -> dict[str, Any]:
    """Train Trismegistus v1 via behavior cloning on oracle growth trajectories and export ONNX."""
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)

    obs_arr = np.zeros((n_samples, OBS_DIM), dtype=np.float32)
    mask_arr = np.zeros((n_samples, NUM_ACTIONS), dtype=np.float32)
    y_arr = np.zeros(n_samples, dtype=np.int64)

    for i in range(n_samples):
        st = sample_synthetic_state(rng)
        obs, mask = encode_growth_state(st)
        obs_arr[i] = obs
        mask_arr[i] = mask
        y_arr[i] = oracle_action(st, mask)

    split = int(n_samples * 0.85)
    x_tr, m_tr, y_tr = torch.from_numpy(obs_arr[:split]), torch.from_numpy(mask_arr[:split]), torch.from_numpy(y_arr[:split])
    x_va, m_va, y_va = torch.from_numpy(obs_arr[split:]), torch.from_numpy(mask_arr[split:]), torch.from_numpy(y_arr[split:])

    model = TrismegistusNet()
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)

    for _ in range(epochs):
        model.train()
        perm = torch.randperm(split)
        for start in range(0, split, batch_size):
            idx = perm[start:start + batch_size]
            logits = model(x_tr[idx], m_tr[idx])
            loss = nnf.cross_entropy(logits, y_tr[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()

    model.eval()
    with torch.inference_mode():
        va_logits = model(x_va, m_va)
        va_pred = va_logits.argmax(dim=1)
        va_acc = float((va_pred == y_va).float().mean().item())
        legal_rate = float((m_va[torch.arange(len(va_pred)), va_pred] > 0.5).float().mean().item())

    save_pt.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "obs_dim": OBS_DIM, "num_actions": NUM_ACTIONS, "val_acc": va_acc}, save_pt)

    save_onnx.parent.mkdir(parents=True, exist_ok=True)
    dummy_obs = torch.zeros(1, OBS_DIM, dtype=torch.float32)
    dummy_mask = torch.ones(1, NUM_ACTIONS, dtype=torch.float32)
    torch.onnx.export(
        model,
        (dummy_obs, dummy_mask),
        str(save_onnx),
        input_names=["obs", "action_mask"],
        output_names=["masked_logits"],
        dynamic_axes={"obs": {0: "batch"}, "action_mask": {0: "batch"}, "masked_logits": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )

    params = sum(p.numel() for p in model.parameters())
    return {
        "parameters": params,
        "val_acc": va_acc,
        "legal_rate": legal_rate,
        "onnx_bytes": save_onnx.stat().st_size,
        "save_pt": str(save_pt),
        "save_onnx": str(save_onnx),
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Train and export Trismegistus v1 ONNX")
    parser.add_argument("--samples", type=int, default=24_000)
    parser.add_argument("--epochs", type=int, default=25)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--save-pt", type=Path, default=DEFAULT_PT)
    parser.add_argument("--save-onnx", type=Path, default=DEFAULT_ONNX)
    args = parser.parse_args(argv)
    rep = train_trismegistus_v1(args.samples, args.epochs, seed=args.seed, save_pt=args.save_pt, save_onnx=args.save_onnx)
    print(
        f"[Trismegistus v1] params={rep['parameters']:,} | val_acc={rep['val_acc']:.1%} | "
        f"legal={rep['legal_rate']:.1%} | onnx={rep['onnx_bytes']:,} bytes -> {rep['save_onnx']}"
    )


if __name__ == "__main__":
    main()
