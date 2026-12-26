"""Sheba Token v3 (시바 3호기): 9-Token Attention Deck Evaluator with 3 Outputs.

Replaces hand-aggregated deck summaries with a lightweight 9-token Transformer Encoder:
  - 6 Servant+CE tokens (front 0..2, reserve 3..5; each 48 floats)
  - 3 Wave tokens (wave 0..2; each 32 floats)
  - Flat ONNX input : `tokens` float32[batch, 384]  (6*48 + 3*32)
  - ONNX output     : `preds`  float32[batch, 3]    ([win_rate, strength, norm_turns])
    where `expected_turns = norm_turns * MAX_TURNS` (30.0).

Directly models servant-to-servant buff/NP synergy, friend support slot impact, and wave-by-wave matchups
while remaining ~850 KB ONNX (<1 ms for 200 decks on CPU/mobile).
"""
from __future__ import annotations

import argparse
import math
import time
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as nnf

from sheba import deck_builder as db
from sheba import deck_net as dn
from server.advisor import PolicyRunner
from env.fgo_sim_env import ENEMY_CLASSES, MAX_TURNS, TRAINING_FIELD_TRAITS
from simulator import CRAFT_ESSENCES, CardType, Enemy, Servant
from simulator import formulas as F

SERVANT_SLOTS = 6
SERVANT_DIM = 48
WAVE_SLOTS = 3
WAVE_DIM = 32
INPUT_DIM = SERVANT_SLOTS * SERVANT_DIM + WAVE_SLOTS * WAVE_DIM  # 288 + 96 = 384
OUTPUT_DIM = 3  # win_rate, strength, norm_turns

DEFAULT_PT = Path("models/sheba_token_v3.pt")
DEFAULT_ONNX = Path("models/sheba_token_v3.onnx")

_COLORS = (CardType.BUSTER, CardType.ARTS, CardType.QUICK)
_CLASS_LIST = tuple(ENEMY_CLASSES)  # 7 standard classes
_FIELD_LIST = tuple(TRAINING_FIELD_TRAITS[:5])


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else float(x)


def _log_hp(hp: float) -> float:
    return _clip(math.log10(max(hp, 1.0)) / 7.0)


def _encode_wave(wave: Sequence[Enemy], field_traits: Collection[str]) -> np.ndarray:
    """32-dim feature vector for one enemy wave."""
    v = np.zeros(WAVE_DIM, dtype=np.float32)
    if not wave:
        return v
    v[0] = 1.0  # present
    v[1] = _clip(len(wave) / 3.0)
    hps = [e.max_hp + sum(e.break_bars) for e in wave]
    total_hp = sum(hps)
    max_bar = max(max([e.max_hp, *e.break_bars]) for e in wave)
    total_bars = sum(len(e.break_bars) for e in wave)
    v[2] = _log_hp(total_hp)
    v[3] = _log_hp(max_bar)
    v[4] = _clip(total_bars / 5.0)
    v[5] = _clip(max(e.atk for e in wave) / 20_000.0)
    v[6] = _clip(float(np.mean([e.atk for e in wave])) / 15_000.0)
    v[7] = 1.0 if any(e.np_aoe for e in wave) else 0.0
    v[8] = _clip(max((e.np_mult for e in wave), default=0.0) / 10.0)
    v[9] = _clip(min((e.charge_max for e in wave if e.charge_max > 0), default=5) / 5.0)
    v[10] = _clip(sum(e.max_actions for e in wave) / 6.0)
    v[11] = _clip(max((e.crit_rate for e in wave), default=0.0))
    v[12] = _clip(sum(len(e.skills) for e in wave) / 10.0)
    v[13] = 1.0 if any(e.class_name not in _CLASS_LIST for e in wave) else 0.0

    # HP-weighted class distribution over 7 standard classes [14..20]
    hp_sum = max(float(total_hp), 1.0)
    for e, hp in zip(wave, hps, strict=True):
        if e.class_name in _CLASS_LIST:
            v[14 + _CLASS_LIST.index(e.class_name)] += float(hp / hp_sum)

    # Field traits [21..25]
    fset = set(field_traits)
    for idx, fname in enumerate(_FIELD_LIST):
        if fname in fset:
            v[21 + idx] = 1.0

    # Extra boss threat indicators [26..31]
    incoming = F.ATTACK_RATE * (
        min(sum(e.max_actions for e in wave), 3) * float(np.mean([e.atk for e in wave]))
        + sum(e.atk * e.np_mult * (3 if e.np_aoe else 1) / (e.charge_max + 1) for e in wave if e.charge_max)
    )
    v[26] = _clip(incoming / 20_000.0)
    v[27] = 1.0 if total_bars > 0 else 0.0
    v[28] = _clip(sum(1 for e in wave if e.charge_max == 0) / 3.0)
    v[29] = _clip(len(wave) / 3.0 * (1.0 if total_hp > 100_000 else 0.5))
    v[30] = _clip(max(hps) / hp_sum)  # HP concentration on biggest enemy
    v[31] = 1.0 if any(e.class_name == "berserker" for e in wave) else 0.0
    return v


def _encode_servant(
    s: Servant,
    ce_key: str,
    slot_idx: int,
    waves: Sequence[Sequence[Enemy]],
    field_traits: Collection[str],
    is_friend: bool = False,
) -> np.ndarray:
    """48-dim feature vector for one party slot (servant + CE + matchup vs 3 waves)."""
    v = np.zeros(SERVANT_DIM, dtype=np.float32)
    v[0] = 1.0  # present
    v[1] = 1.0 if slot_idx < 3 else 0.0  # front line
    v[2] = 1.0 if is_friend else 0.0
    v[3] = _clip(s.atk / 18_000.0)
    v[4] = _clip(s.max_hp / 20_000.0)
    v[5] = _clip(s.np_level / 5.0)
    v[6] = _clip(float(np.mean(s.skill_levels)) / 10.0) if s.skill_levels else 0.0

    # Starting NP (CE + Append 2)
    ce = CRAFT_ESSENCES.get(ce_key) if ce_key else None
    start_np = (ce.starting_np if ce else 0.0) + (s.np if s.np > 0 else 0.0)
    v[7] = _clip(start_np / 100.0)
    v[8] = _clip((s.atk + (ce.atk if ce else 0)) / 20_000.0)
    v[9] = _clip((s.max_hp + (ce.hp if ce else 0)) / 22_000.0)

    # Noble Phantasm summary [10..15]
    np_ = s.noble_phantasm
    v[10] = 1.0 if np_.damage_mult > 0 and np_.is_aoe else 0.0
    v[11] = 1.0 if np_.damage_mult > 0 and not np_.is_aoe else 0.0
    v[12] = 1.0 if np_.damage_mult == 0 else 0.0
    v[13] = _clip(np_.damage_mult / 12.0)
    if np_.card_type in _COLORS:
        v[14] = _COLORS.index(np_.card_type) / 2.0
    v[15] = 1.0 if np_.ignore_def else 0.0

    # Deck color composition [16..18]
    for ci, c in enumerate(_COLORS):
        v[16 + ci] = sum(1 for dc in s.deck if dc is c) / 5.0

    # Offensive & defensive class advantage vs each of the 3 waves [19..24]
    for wi in range(WAVE_SLOTS):
        if wi < len(waves) and waves[wi]:
            w = waves[wi]
            hps = [e.max_hp + sum(e.break_bars) for e in w]
            hsum = max(float(sum(hps)), 1.0)
            off = sum(F.class_advantage(s.class_name, e.class_name) * hp / hsum for e, hp in zip(w, hps, strict=True))
            dfn = sum(F.class_advantage(e.class_name, s.class_name) * hp / hsum for e, hp in zip(w, hps, strict=True))
            v[19 + wi] = _clip(off / 2.0)
            v[22 + wi] = _clip(dfn / 2.0)

    # Effect profile across skills + NP + passives + CE [25..44] (20 DeckNet effect kinds!)
    fset = frozenset(field_traits)
    eff_totals = np.zeros(len(dn._KINDS), dtype=np.float32)
    all_effects = [*(e for sk in s.skills for e in sk.effects), *np_.pre_effects, *np_.effects, *s.passives]
    if ce is not None:
        all_effects.extend(ce.effects)
    for ef in all_effects:
        if ef.needs_field and not any(t in fset for t in ef.needs_field):
            continue
        info = dn._EFFECT_KIND.get(ef.effect_type)
        if info is None:
            continue
        kname, factor = info
        kidx = dn._K[kname]
        val = 1.0 if kname in dn._ON_OFF else abs(ef.value) * factor
        eff_totals[kidx] = min(eff_totals[kidx] + float(val), 2.0)
    v[25:45] = np.clip(eff_totals / 2.0, 0.0, 1.0)

    # Role hints [45..47]: team-buff count, NP charge amount, survivability
    team_buffs = sum(1 for sk in s.skills for ef in sk.effects if ef.target in dn._GIVEN)
    v[45] = _clip(team_buffs / 8.0)
    v[46] = _clip(eff_totals[dn._K["charge"]] / 1.5)
    v[47] = _clip((eff_totals[dn._K["evade"]] + eff_totals[dn._K["invuln"]] + eff_totals[dn._K["guts"]]) / 3.0)
    return v


class ShebaTokenEncoder:
    """Encodes a list of candidate decks for one quest into float32[N, 384] token tensors."""

    def __init__(self, waves: Sequence[Sequence[Enemy]], field_traits: Collection[str] = ()) -> None:
        self.waves = list(waves)[:WAVE_SLOTS]
        self.field_traits = tuple(field_traits)
        self.wave_vec = np.concatenate(
            [_encode_wave(self.waves[i] if i < len(self.waves) else (), self.field_traits) for i in range(WAVE_SLOTS)]
        )

    def encode_one(
        self,
        party: Sequence[Servant],
        ce_keys: Sequence[str],
        friend_slot: int | None = None,
    ) -> np.ndarray:
        s_vecs = []
        for i in range(SERVANT_SLOTS):
            if i < len(party):
                ce = ce_keys[i] if i < len(ce_keys) else ""
                s_vecs.append(_encode_servant(db.rated(party[i]), ce, i, self.waves, self.field_traits, is_friend=(i == friend_slot)))
            else:
                s_vecs.append(np.zeros(SERVANT_DIM, dtype=np.float32))
        return np.concatenate([*s_vecs, self.wave_vec]).astype(np.float32)

    def encode_batch(self, proposals: Sequence[dn.Proposal]) -> np.ndarray:
        return np.stack([self.encode_one(p.deck.party, p.deck.ce_keys, p.friend_slot) for p in proposals], axis=0)


class _AttentionBlock(nn.Module):
    def __init__(self, dim: int, heads: int, dropout: float = 0.1) -> None:
        super().__init__()
        self.heads = heads
        self.norm1 = nn.LayerNorm(dim)
        self.norm2 = nn.LayerNorm(dim)
        self.qkv = nn.Linear(dim, 3 * dim)
        self.proj = nn.Linear(dim, dim)
        self.mlp = nn.Sequential(nn.Linear(dim, 2 * dim), nn.GELU(), nn.Dropout(dropout), nn.Linear(2 * dim, dim))
        self.drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, t, d = x.shape
        qkv = self.qkv(self.norm1(x)).reshape(b, t, 3, self.heads, d // self.heads).permute(2, 0, 3, 1, 4)
        q, k, v = qkv.unbind(0)
        attn = nnf.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(b, t, d)
        x = x + self.drop(self.proj(attn))
        return x + self.drop(self.mlp(self.norm2(x)))


class ShebaTokenNet(nn.Module):
    """9-Token Transformer Encoder -> [win_rate, strength, norm_turns] in [0, 1]."""

    def __init__(self, dim: int = 96, layers: int = 2, heads: int = 4, dropout: float = 0.15) -> None:
        super().__init__()
        self.servant_emb = nn.Linear(SERVANT_DIM, dim)
        self.wave_emb = nn.Linear(WAVE_DIM, dim)
        self.slot_pos = nn.Parameter(torch.randn(1, SERVANT_SLOTS + WAVE_SLOTS, dim) * 0.02)
        self.blocks = nn.Sequential(*(_AttentionBlock(dim, heads, dropout) for _ in range(layers)), nn.LayerNorm(dim))
        self.head = nn.Sequential(nn.Linear(dim * 2, dim), nn.GELU(), nn.Dropout(dropout), nn.Linear(dim, OUTPUT_DIM))

    def logits(self, tokens: torch.Tensor) -> torch.Tensor:
        b = tokens.shape[0]
        s_flat = tokens[:, : SERVANT_SLOTS * SERVANT_DIM].reshape(b, SERVANT_SLOTS, SERVANT_DIM)
        w_flat = tokens[:, SERVANT_SLOTS * SERVANT_DIM :].reshape(b, WAVE_SLOTS, WAVE_DIM)
        x = torch.cat((self.servant_emb(s_flat), self.wave_emb(w_flat)), dim=1) + self.slot_pos
        x = self.blocks(x)
        # Pool servant tokens + wave tokens separately so both party synergy and quest difficulty feed the head
        s_pool = x[:, :SERVANT_SLOTS].mean(dim=1)
        w_pool = x[:, SERVANT_SLOTS:].mean(dim=1)
        return self.head(torch.cat((s_pool, w_pool), dim=-1))

    def forward(self, tokens: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(self.logits(tokens))


def collect_sheba_dataset(
    n_samples: int = 3600,
    pool_mode: str = "atlas_na_train",
    policy_path: str | Path = "models/fgo_sim_token_v1_best.onnx",
    seed: int = 42,
    *,
    n_eval: int = 2,
    decks_per_quest: int = 6,
    early_prob: float = 0.35,
    friend_pair_prob: float = 0.40,
    out_path: Path | None = None,
    verbose: bool = True,
) -> Path:
    """Collect 384-dim token features + (win_rate, strength, norm_turns) using token_v1.

    With probability `friend_pair_prob`, generates a friend-comparison group: the SAME user 5-servant party
    paired with `decks_per_quest` different Lv.90-120 friend carries/supports so pairwise ranking directly
    sharpens Part 2 friend discrimination (Req 31/32).
    """
    runner = PolicyRunner(str(policy_path))
    rng = np.random.default_rng(seed)
    friends = [db._support_member(spec, "friend") for spec in dn.FRIEND_SUPPORTS]

    feats, wins, strengths, turns, groups = [], [], [], [], []
    group = 0
    t0 = time.perf_counter()
    while len(wins) < n_samples:
        is_friend_pair = bool(friend_pair_prob > 0.0 and rng.random() < friend_pair_prob)
        early = bool((not is_friend_pair) and early_prob > 0.0 and rng.random() < early_prob)
        _, waves, rules = dn.sample_quest(rng, early=early)
        box_size = int(rng.integers(6, 15)) if early else int(rng.integers(10, 22))
        box = dn.sample_box(box_size, pool_mode, rng, early=early or (is_friend_pair and rng.random() < 0.5))
        ce_pool = [str(c) for c in rng.choice(list(CRAFT_ESSENCES), size=int(rng.integers(2, 8) if early else rng.integers(6, 19)))]

        if is_friend_pair:
            # Fix the user's 5-servant core and swap diverse Lv.90-120 friend carries/supports
            base_pool = dn.propose_decks(box, ce_pool, waves, 8, rng, [])
            if not base_pool:
                continue
            base = base_pool[0]
            user_party = list(base.deck.party[:5])
            user_ces = list(base.deck.ce_keys[:5])
            # Candidate friends: meta supports + random high-level carries from pool
            carry_box = dn.sample_box(8, pool_mode, rng, early=False)
            cand_friends = [(s, str(rng.choice(list(CRAFT_ESSENCES)))) for s, _ in friends] + [
                (getattr(s, "servant", s), str(rng.choice(["kaleidoscope_mlb", "black_grail_mlb", "golden_sumo", "aerial_drive", ""])))
                for s in carry_box
            ]
            size = min(decks_per_quest, n_samples - len(wins), len(cand_friends))
            picked_idx = rng.choice(len(cand_friends), size=size, replace=False)
            chosen = []
            for fi in picked_idx:
                f_svt, f_ce = cand_friends[int(fi)]
                # Place friend in slot 0 (front carry/support) to maximize impact
                party = (f_svt, *user_party)
                ces = (f_ce, *user_ces)
                new_deck = type(base.deck)(party=party, ce_keys=ces)
                chosen.append(dn.Proposal(new_deck, friend_slot=0))
        else:
            guests = [(s, str(rng.choice(list(CRAFT_ESSENCES)))) for s, _ in friends] if rng.random() < 0.5 else []
            pool = dn.propose_decks(box, ce_pool, waves, 5 * decks_per_quest, rng, guests)
            size = min(decks_per_quest, n_samples - len(wins), len(pool))
            chosen = [pool[i] for i in rng.choice(len(pool), size=size, replace=False)]

        enc = ShebaTokenEncoder(waves, rules.get("field_traits", ())).encode_batch(chosen)
        bseed = int(rng.integers(2**31))
        for i, p in enumerate(chosen):
            ev = db.evaluate_deck(p.deck, waves, runner, n_eval, bseed, **rules)
            feats.append(enc[i])
            wins.append(float(ev.win_rate))
            strengths.append(float(ev.score / dn.MAX_SCORE))
            turns.append(float(np.clip(ev.avg_turns / MAX_TURNS, 0.0, 1.0)) if ev.win_rate > 0 else 1.0)
            groups.append(group)
        group += 1
        if verbose and (group % 25 == 0 or len(wins) >= n_samples):
            print(f"[Sheba v4 데이터] {len(wins)}/{n_samples}덱, 퀘스트 {group}개, {time.perf_counter() - t0:.0f}초", flush=True)

    out = out_path or Path(f"data/sheba_token_{n_samples}_s{seed}.npz")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out,
        tokens=np.array(feats, dtype=np.float32),
        win_rate=np.array(wins, dtype=np.float32),
        strength=np.array(strengths, dtype=np.float32),
        norm_turns=np.array(turns, dtype=np.float32),
        group=np.array(groups, dtype=np.int32),
    )
    return out


def train_sheba_token(
    dataset_path: str | Path,
    save_pt: Path = DEFAULT_PT,
    save_onnx: Path = DEFAULT_ONNX,
    *,
    extra_dataset: str | Path | None = None,
    epochs: int = 30,
    lr: float = 1e-3,
    rank_weight: float = 1.2,
    calibrate: float = 0.15,
    seed: int = 42,
    verbose: bool = True,
) -> dict[str, Any]:
    """Train ShebaTokenNet with MSE (win, strength, turns) + pairwise ranking + win-rate calibration."""
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)

    with np.load(dataset_path) as data:
        X = data["tokens"].astype(np.float32)
        y = np.stack([data["win_rate"], data["strength"], data["norm_turns"]], axis=1).astype(np.float32)
        groups = data["group"].astype(np.int32)

    if extra_dataset is not None:
        with np.load(extra_dataset) as ed:
            X2 = ed["tokens"].astype(np.float32)
            y2 = np.stack([ed["win_rate"], ed["strength"], ed["norm_turns"]], axis=1).astype(np.float32)
            g2 = ed["group"].astype(np.int32) + (int(groups.max()) + 1 if len(groups) else 0)
        X = np.concatenate([X, X2], axis=0)
        y = np.concatenate([y, y2], axis=0)
        groups = np.concatenate([groups, g2], axis=0)

    uniq = np.unique(groups)
    rng.shuffle(uniq)
    n_val = max(1, int(len(uniq) * 0.2))
    val_g = set(uniq[:n_val].tolist())
    tr_mask = np.array([g not in val_g for g in groups])
    va_mask = ~tr_mask

    x_tr, y_tr, g_tr = torch.from_numpy(X[tr_mask]), torch.from_numpy(y[tr_mask]), groups[tr_mask]
    x_va, y_va, g_va = torch.from_numpy(X[va_mask]), torch.from_numpy(y[va_mask]), groups[va_mask]

    tr_groups = [np.flatnonzero(g_tr == g) for g in np.unique(g_tr)]
    va_groups = [np.flatnonzero(g_va == g) for g in np.unique(g_va)]

    model = ShebaTokenNet()
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)

    best_val = float("inf")
    best_state: dict[str, torch.Tensor] | None = None

    def _loss(preds: torch.Tensor, target: torch.Tensor, g_indices: list[np.ndarray]) -> torch.Tensor:
        mse = nnf.mse_loss(preds[:, 0], target[:, 0]) + nnf.mse_loss(preds[:, 1], target[:, 1]) + 0.5 * nnf.mse_loss(preds[:, 2], target[:, 2])
        cal = (preds[:, 0].mean() - target[:, 0].mean()).pow(2) if calibrate > 0 else torch.tensor(0.0)
        rank_losses = []
        for idx in g_indices:
            if len(idx) < 2:
                continue
            ps = preds[idx, 1]
            ts = target[idx, 1]
            diff_t = ts[:, None] - ts[None, :]
            diff_p = ps[:, None] - ps[None, :]
            valid = diff_t > 0.02
            if valid.any():
                rank_losses.append(nnf.softplus(-diff_p[valid] * 6.0).mean())
        rk = torch.stack(rank_losses).mean() if rank_losses else torch.tensor(0.0)
        return mse + rank_weight * rk + calibrate * cal

    for ep in range(1, epochs + 1):
        model.train()
        order = rng.permutation(len(tr_groups))
        for start in range(0, len(order), 16):
            batch_gs = [tr_groups[i] for i in order[start : start + 16]]
            flat = np.concatenate(batch_gs)
            local_gs = []
            off = 0
            for bg in batch_gs:
                local_gs.append(np.arange(off, off + len(bg)))
                off += len(bg)
            preds = model(x_tr[flat])
            loss = _loss(preds, y_tr[flat], local_gs)
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()

        model.eval()
        with torch.inference_mode():
            vp = model(x_va)
            vloss = float(_loss(vp, y_va, va_groups).item())
            if vloss < best_val:
                best_val = vloss
                best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        if verbose and (ep == 1 or ep % 5 == 0 or ep == epochs):
            print(f"  epoch {ep:2d}/{epochs} | val_loss {vloss:.4f} (best {best_val:.4f})", flush=True)

    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    with torch.inference_mode():
        vp = model(x_va).numpy()
        yv = y_va.numpy()
        win_mse = float(np.mean((vp[:, 0] - yv[:, 0]) ** 2))
        score_mse = float(np.mean((vp[:, 1] - yv[:, 1]) ** 2))
        won = yv[:, 0] > 0
        turn_mae = float(np.mean(np.abs(vp[won, 2] - yv[won, 2]) * MAX_TURNS)) if won.any() else 0.0
        pairs = ok = 0
        for idx in va_groups:
            for a in idx:
                for b in idx:
                    if yv[a, 1] > yv[b, 1] + 1e-6:
                        pairs += 1
                        if vp[a, 1] > vp[b, 1]:
                            ok += 1
        pairwise = ok / max(pairs, 1)

    save_pt.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "input_dim": INPUT_DIM, "output_dim": OUTPUT_DIM}, save_pt)

    save_onnx.parent.mkdir(parents=True, exist_ok=True)
    dummy = torch.zeros(1, INPUT_DIM, dtype=torch.float32)
    torch.onnx.export(
        model,
        dummy,
        str(save_onnx),
        input_names=["tokens"],
        output_names=["preds"],
        dynamic_axes={"tokens": {0: "batch"}, "preds": {0: "batch"}},
        opset_version=17,
        dynamo=False,
    )

    params = sum(p.numel() for p in model.parameters())
    rep = {
        "parameters": params,
        "win_mse": win_mse,
        "score_mse": score_mse,
        "turn_mae": turn_mae,
        "pairwise": pairwise,
        "onnx_bytes": save_onnx.stat().st_size,
    }
    if verbose:
        print(
            f"[Sheba Token v3] params={params:,} | win_mse={win_mse:.4f} | score_mse={score_mse:.4f} | "
            f"turn_mae={turn_mae:.2f}T | pairwise={pairwise:.1%} | onnx={rep['onnx_bytes']:,} bytes"
        )
    return rep


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Train Sheba Token v3/v4 (9-token Attention + friend-pair ranking)")
    parser.add_argument("--samples", type=int, default=3600)
    parser.add_argument("--dataset", type=Path, default=None)
    parser.add_argument("--extra-dataset", type=Path, default=None)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--early-prob", type=float, default=0.35)
    parser.add_argument("--friend-pair-prob", type=float, default=0.40)
    parser.add_argument("--calibrate", type=float, default=0.15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--save-pt", type=Path, default=DEFAULT_PT)
    parser.add_argument("--save-onnx", type=Path, default=DEFAULT_ONNX)
    args = parser.parse_args(argv)

    ds = args.dataset or collect_sheba_dataset(
        args.samples, early_prob=args.early_prob, friend_pair_prob=args.friend_pair_prob, seed=args.seed
    )
    train_sheba_token(
        ds,
        args.save_pt,
        args.save_onnx,
        extra_dataset=args.extra_dataset,
        epochs=args.epochs,
        calibrate=args.calibrate,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
