"""Trismegistus v2 (트리스메기스투스 2호기): Campaign-RL Servant Growth & Resource Orchestration Policy.

Upgrades over v1 (212d -> 28a rule-imitation MLP):
  1. Observation (242d):
     - Global [0..19]: Identical to v1 (win_rate, strength, quest info, QP/embers/AP/apples, shortages, losses).
     - Global [20..25] (+6, Req 33/37): Summon & pickup context
         20: clip(log10(max(saint_quartz, 1)) / 3.0)   (0 if saint_quartz == 0)
         21: clip(summon_tickets / 30.0)
         22: clip(log10(max(friend_points, 1)) / 6.0)  (0 if friend_points == 0)
         23: pickup_known (0.0 or 1.0)
         24: pickup_delta_win (clip(dwin * 2, -1, 1) * 0.5 + 0.5; 0.5 when unknown)
         25: pickup_already_owned (0.0 or 1.0)
     - Candidate 12 slots [26..241] (12 * 18 = 216):
         +0..+15: Identical to v1
         +16    : has_open_rankup (0.0 or 1.0, Req 32)
         +17    : delta_win_rankup (clip(dwin * 2, -1, 1) * 0.5 + 0.5, Req 32)

  2. Action Space (42 discrete actions, masked):
     - 0      : FIGHT
     - 1..12  : LEVEL_UP(slot 0..11)  (Ember level-up or Ascension)
     - 13..24 : SKILL_UP(slot 0..11)
     - 25     : FARM_EMBER
     - 26     : FARM_QP
     - 27     : FARM_MAT
     - 28..39 : RANK_UP(slot 0..11)   (Strengthening / Interlude quest, Req 32)
     - 40     : SUMMON_FP             (Friend Point 10-roll, gated by harness policy, Req 33/37)
     - 41     : SUMMON_SQ             (Saint Quartz 11-roll, gated by harness policy, Req 33/37)

  3. 3-Loss FIGHT Mask Exception (Req 30/32):
     - When consecutive_losses >= 3, FIGHT is masked out ONLY if there is another *meaningful* legal action
       (an upgrade/rankup with expected Δwin >= 0.01, or a farming/summon action when resources/roster can improve).
       Otherwise FIGHT remains legal so the model is never forced into wasteful zero-gain upgrades.

  4. Frozen v2 ONNX contract:
     - Input  `obs`          : float32[batch, 242]
     - Input  `action_mask`  : float32[batch, 42]  (1.0 = legal, 0.0 = illegal)
     - Output `masked_logits`: float32[batch, 42]  (illegal actions masked to -1e9)
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn

GLOBAL_DIM_V2 = 26
CANDIDATE_SLOTS = 12
CANDIDATE_DIM_V2 = 18
OBS_DIM_V2 = GLOBAL_DIM_V2 + CANDIDATE_SLOTS * CANDIDATE_DIM_V2  # 242
NUM_ACTIONS_V2 = 42

ACTION_FIGHT = 0
ACTION_LEVEL_BASE = 1     # 1..12
ACTION_SKILL_BASE = 13    # 13..24
ACTION_FARM_EMBER = 25
ACTION_FARM_QP = 26
ACTION_FARM_MAT = 27
ACTION_RANKUP_BASE = 28   # 28..39
ACTION_SUMMON_FP = 40
ACTION_SUMMON_SQ = 41

RANKUP_AP_COST = 80
FP_SUMMON_COST = 2_000
SQ_SUMMON_COST = 30
MEANINGFUL_GAIN_THRESHOLD = 0.01

DEFAULT_PT_V2 = Path("models/trismegistus_mlp_v2.pt")
DEFAULT_ONNX_V2 = Path("models/trismegistus_mlp_v2.onnx")


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else float(x)


def _encode_delta(delta: float) -> float:
    return _clip(delta * 2.0, -1.0, 1.0) * 0.5 + 0.5


@dataclass(frozen=True)
class CandidateStateV2:
    """One growth candidate servant for Trismegistus v2 (up to 12 slots)."""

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
    # v2 additions (Req 32: Strengthening / Interlude)
    has_open_rankup: bool = False
    delta_win_rankup: float = 0.0


@dataclass(frozen=True)
class GrowthStateV2:
    """Complete input state for Trismegistus v2 (242-dim observation + 42-dim action mask)."""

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
    candidates: tuple[CandidateStateV2, ...] = ()
    # v2 additions (Req 33/37: Summons & Pickup What-If)
    saint_quartz: int = 0
    summon_tickets: int = 0
    friend_points: int = 0
    pickup_known: bool = False
    pickup_delta_win: float = 0.0
    pickup_already_owned: bool = False
    # Policy gates supplied by the harness (safety: default False for SQ)
    allow_fp_summon: bool = False
    allow_sq_summon: bool = False


def encode_growth_state_v2(state: GrowthStateV2) -> tuple[np.ndarray, np.ndarray]:
    """Encode GrowthStateV2 into (obs[242] float32, mask[42] float32)."""
    obs = np.zeros(OBS_DIM_V2, dtype=np.float32)
    mask = np.zeros(NUM_ACTIONS_V2, dtype=np.float32)
    cands = state.candidates[:CANDIDATE_SLOTS]

    max_dlv = max((c.delta_win_level for c in cands), default=0.0)
    max_dsk = max((c.delta_win_skill for c in cands), default=0.0)
    can_lv_any = any((c.can_level_now or c.can_ascend_now) and c.level < c.natural_max_level for c in cands)
    can_sk_any = any(c.can_skill_now and c.avg_skill_level < 10.0 for c in cands)

    # Global [0..19] — identical to v1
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

    # Global [20..25] — v2 Summons & Pickup context
    obs[20] = _clip(math.log10(state.saint_quartz) / 3.0) if state.saint_quartz > 0 else 0.0
    obs[21] = _clip(state.summon_tickets / 30.0)
    obs[22] = _clip(math.log10(state.friend_points) / 6.0) if state.friend_points > 0 else 0.0
    obs[23] = 1.0 if state.pickup_known else 0.0
    obs[24] = _encode_delta(state.pickup_delta_win) if state.pickup_known else 0.5
    obs[25] = 1.0 if (state.pickup_known and state.pickup_already_owned) else 0.0

    can_farm = state.ap >= 10 or state.usable_apples > 0
    can_rankup_ap = state.ap >= RANKUP_AP_COST or state.usable_apples > 0

    has_meaningful_alt = False

    # Candidates [26..241] (12 * 18)
    for i, c in enumerate(cands):
        base = GLOBAL_DIM_V2 + i * CANDIDATE_DIM_V2
        obs[base + 0] = 1.0
        obs[base + 1] = 1.0 if c.in_current_party else 0.0
        obs[base + 2] = _clip(c.rarity / 5.0)
        obs[base + 3] = _clip(c.level / max(1, c.natural_max_level))
        obs[base + 4] = _clip(c.level / 90.0)
        obs[base + 5] = _clip(c.ascension / 4.0)
        obs[base + 6] = _clip(c.avg_skill_level / 10.0)
        obs[base + 7] = _clip(c.np_level / 5.0)
        obs[base + 8] = _clip(c.class_advantage / 2.0)
        obs[base + 9] = _encode_delta(c.delta_win_level)
        obs[base + 10] = _encode_delta(c.delta_score_level)
        obs[base + 11] = _encode_delta(c.delta_win_skill)
        obs[base + 12] = 1.0 if c.can_level_now else 0.0
        obs[base + 13] = 1.0 if c.can_ascend_now else 0.0
        obs[base + 14] = 1.0 if c.can_skill_now else 0.0
        obs[base + 15] = 1.0 if c.is_support_role else 0.0
        obs[base + 16] = 1.0 if c.has_open_rankup else 0.0
        obs[base + 17] = _encode_delta(c.delta_win_rankup) if c.has_open_rankup else 0.5

        if (c.can_level_now or c.can_ascend_now) and c.level < c.natural_max_level:
            mask[ACTION_LEVEL_BASE + i] = 1.0
            if c.delta_win_level >= MEANINGFUL_GAIN_THRESHOLD:
                has_meaningful_alt = True
        if c.can_skill_now and c.avg_skill_level < 10.0:
            mask[ACTION_SKILL_BASE + i] = 1.0
            if c.delta_win_skill >= MEANINGFUL_GAIN_THRESHOLD:
                has_meaningful_alt = True
        if c.has_open_rankup and can_rankup_ap:
            mask[ACTION_RANKUP_BASE + i] = 1.0
            if c.delta_win_rankup >= MEANINGFUL_GAIN_THRESHOLD:
                has_meaningful_alt = True

    if can_farm:
        mask[ACTION_FARM_EMBER] = 1.0
        mask[ACTION_FARM_QP] = 1.0
        mask[ACTION_FARM_MAT] = 1.0
        if state.has_ember_shortage or state.has_qp_shortage or state.has_mat_shortage or state.avg_top6_lv_ratio < 0.95:
            has_meaningful_alt = True

    if state.allow_fp_summon and state.friend_points >= FP_SUMMON_COST:
        mask[ACTION_SUMMON_FP] = 1.0
        has_meaningful_alt = True

    if state.allow_sq_summon and state.saint_quartz >= SQ_SUMMON_COST:
        mask[ACTION_SUMMON_SQ] = 1.0
        if not state.pickup_known or state.pickup_delta_win >= MEANINGFUL_GAIN_THRESHOLD:
            has_meaningful_alt = True

    # Req 30/32: 3-loss FIGHT mask exception.
    # Only block FIGHT on 3+ losses when a meaningful alternative exists AND win_rate is not already high.
    if state.consecutive_losses < 3 or (not has_meaningful_alt) or state.current_win_rate >= 0.85:
        mask[ACTION_FIGHT] = 1.0

    return obs, mask


def decode_action_v2(action: int, candidates: Sequence[CandidateStateV2] = ()) -> dict[str, Any]:
    """Decode action ID 0..41 into a structured tool command for the harness."""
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
    if ACTION_RANKUP_BASE <= action < ACTION_SUMMON_FP:
        slot = action - ACTION_RANKUP_BASE
        sid = candidates[slot].servant_id if slot < len(candidates) else None
        return {"action": "RANK_UP", "slot": slot, "servant_id": sid, "action_id": action}
    if action == ACTION_SUMMON_FP:
        return {"action": "SUMMON_FP", "action_id": action}
    if action == ACTION_SUMMON_SQ:
        return {"action": "SUMMON_SQ", "action_id": action}
    raise ValueError(f"Unknown Trismegistus v2 action ID: {action}")


def oracle_action_v2(state: GrowthStateV2, mask: np.ndarray) -> int:
    """Reference heuristic policy for v2 (used as baseline and optional BC warmstart)."""
    cands = state.candidates[:CANDIDATE_SLOTS]

    # 1. Fight if win rate is already solid
    fight_threshold = 0.80 if state.quest_is_boss else 0.72
    if mask[ACTION_FIGHT] > 0.5 and state.current_win_rate >= fight_threshold and state.consecutive_losses == 0:
        return ACTION_FIGHT

    # 2. Evaluate immediate upgrades (LEVEL_UP, SKILL_UP, RANK_UP) by AP-adjusted utility
    best_upgrade = -1
    best_utility = 0.025
    for i, c in enumerate(cands):
        party_bonus = 0.035 if c.in_current_party else 0.0
        lv_act = ACTION_LEVEL_BASE + i
        if mask[lv_act] > 0.5 and c.delta_win_level >= MEANINGFUL_GAIN_THRESHOLD:
            util = c.delta_win_level + 0.30 * c.delta_score_level + party_bonus
            if util > best_utility:
                best_utility = util
                best_upgrade = lv_act

        sk_act = ACTION_SKILL_BASE + i
        if mask[sk_act] > 0.5 and c.delta_win_skill >= MEANINGFUL_GAIN_THRESHOLD:
            util = c.delta_win_skill + party_bonus * 0.8
            if util > best_utility:
                best_utility = util
                best_upgrade = sk_act

        ru_act = ACTION_RANKUP_BASE + i
        if mask[ru_act] > 0.5 and c.delta_win_rankup >= 0.06:
            # Rank Up costs ~80 AP (3-5 fights), so discount by AP cost (~0.05)
            util = c.delta_win_rankup - 0.045 + party_bonus * 0.7
            if util > best_utility:
                best_utility = util
                best_upgrade = ru_act

    if best_upgrade >= 0:
        return best_upgrade

    # 3. Farm what is actually blocking upgrades
    if state.has_qp_shortage and mask[ACTION_FARM_QP] > 0.5:
        return ACTION_FARM_QP
    if state.has_ember_shortage and mask[ACTION_FARM_EMBER] > 0.5:
        return ACTION_FARM_EMBER
    if state.has_mat_shortage and mask[ACTION_FARM_MAT] > 0.5:
        return ACTION_FARM_MAT

    # 4. Still stuck with low win rate? Consider farming embers or summoning
    if state.current_win_rate < 0.65 and state.avg_top6_lv_ratio < 0.92 and mask[ACTION_FARM_EMBER] > 0.5:
        return ACTION_FARM_EMBER

    if state.current_win_rate < 0.60:
        if mask[ACTION_SUMMON_FP] > 0.5 and (state.roster_size < 18 or state.consecutive_losses >= 1):
            return ACTION_SUMMON_FP
        if mask[ACTION_SUMMON_SQ] > 0.5:
            if state.pickup_known and (not state.pickup_already_owned) and state.pickup_delta_win >= 0.12:
                return ACTION_SUMMON_SQ
            if (not state.pickup_known) and state.consecutive_losses >= 2 and state.current_win_rate < 0.35:
                return ACTION_SUMMON_SQ

    # 5. Otherwise fight if legal, else first legal action
    if mask[ACTION_FIGHT] > 0.5:
        return ACTION_FIGHT
    return int(np.argmax(mask))


class TrismegistusV2Net(nn.Module):
    """Slot-shared masked Actor-Critic network (242d obs + 42d mask -> 42 masked logits + value).

    Exporting to ONNX wraps `forward(obs, action_mask)` which returns ONLY `masked_logits[B, 42]`,
    keeping the exact same ONNX interface convention as v1 (~62K params, ~250 KB ONNX).
    """

    def __init__(self, hidden: int = 96) -> None:
        super().__init__()
        self.hidden = hidden
        self.global_enc = nn.Sequential(
            nn.Linear(GLOBAL_DIM_V2, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
            nn.Linear(hidden, hidden),
            nn.GELU(),
        )
        self.slot_enc = nn.Sequential(
            nn.Linear(CANDIDATE_DIM_V2 + hidden, hidden),
            nn.LayerNorm(hidden),
            nn.GELU(),
            nn.Linear(hidden, hidden),
            nn.GELU(),
        )
        self.level_head = nn.Linear(hidden, 1)
        self.skill_head = nn.Linear(hidden, 1)
        self.rankup_head = nn.Linear(hidden, 1)
        # 6 global actions: FIGHT (0), FARM_EMBER (25), FARM_QP (26), FARM_MAT (27), SUMMON_FP (40), SUMMON_SQ (41)
        self.global_head = nn.Sequential(
            nn.Linear(hidden * 2, hidden),
            nn.GELU(),
            nn.Linear(hidden, 6),
        )
        self.value_head = nn.Sequential(
            nn.Linear(hidden * 2, hidden),
            nn.GELU(),
            nn.Linear(hidden, 1),
        )

    def _encode(self, obs: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        b = obs.shape[0]
        g = self.global_enc(obs[:, :GLOBAL_DIM_V2])  # [B, H]
        slots = obs[:, GLOBAL_DIM_V2:].reshape(b, CANDIDATE_SLOTS, CANDIDATE_DIM_V2)  # [B, 12, 18]
        g_exp = g.unsqueeze(1).expand(b, CANDIDATE_SLOTS, g.shape[-1])
        h_slots = self.slot_enc(torch.cat((slots, g_exp), dim=-1))  # [B, 12, H]
        # Mask empty slots before max-pooling so padded zeros do not pollute pooled features
        present = slots[:, :, 0:1] > 0.5  # [B, 12, 1]
        h_masked = torch.where(present, h_slots, torch.full_like(h_slots, -1e4))
        pooled = h_masked.max(dim=1).values
        any_present = present.any(dim=1)
        pooled = torch.where(any_present, pooled, torch.zeros_like(pooled))
        return g, h_slots, pooled

    def forward_actor_critic(self, obs: torch.Tensor, action_mask: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        g, h_slots, pooled = self._encode(obs)
        lv_logits = self.level_head(h_slots).squeeze(-1)   # [B, 12] -> 1..12
        sk_logits = self.skill_head(h_slots).squeeze(-1)   # [B, 12] -> 13..24
        ru_logits = self.rankup_head(h_slots).squeeze(-1)  # [B, 12] -> 28..39

        gp = torch.cat((g, pooled), dim=-1)  # [B, 2H]
        g_logits = self.global_head(gp)      # [B, 6] -> FIGHT, EMBER, QP, MAT, FP, SQ
        value = self.value_head(gp).squeeze(-1)  # [B]

        logits = torch.cat(
            (
                g_logits[:, 0:1],  # 0: FIGHT
                lv_logits,         # 1..12: LEVEL_UP
                sk_logits,         # 13..24: SKILL_UP
                g_logits[:, 1:4],  # 25..27: FARM_EMBER, FARM_QP, FARM_MAT
                ru_logits,         # 28..39: RANK_UP
                g_logits[:, 4:6],  # 40..41: SUMMON_FP, SUMMON_SQ
            ),
            dim=1,
        )  # [B, 42]
        neg_inf = torch.tensor(-1e9, dtype=logits.dtype, device=logits.device)
        masked_logits = torch.where(action_mask > 0.5, logits, neg_inf)
        return masked_logits, value

    def forward(self, obs: torch.Tensor, action_mask: torch.Tensor) -> torch.Tensor:
        """ONNX inference entrypoint: returns masked_logits [B, 42]."""
        masked_logits, _ = self.forward_actor_critic(obs, action_mask)
        return masked_logits


def export_trismegistus_v2_onnx(model: TrismegistusV2Net, save_onnx: Path = DEFAULT_ONNX_V2) -> int:
    """Export TrismegistusV2Net actor to ONNX (obs[B,242], action_mask[B,42] -> masked_logits[B,42])."""
    model.eval()
    save_onnx.parent.mkdir(parents=True, exist_ok=True)
    dummy_obs = torch.zeros(1, OBS_DIM_V2, dtype=torch.float32)
    dummy_mask = torch.ones(1, NUM_ACTIONS_V2, dtype=torch.float32)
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
    return save_onnx.stat().st_size
