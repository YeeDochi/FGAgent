"""Research Experiment A: Compare 445d Sheba architectures & cross-architecture ensembles.

Tests whether we can beat `sheba_mlp_v3` (79.2% Part 2 friend pairwise) on the EXACT SAME
445d DeckEncoder input (100% compatible with Android DeckEncoder.kt!) using:
  1. `ResNet-SwiGLU`: Residual gated blocks + LayerNorm + Pairwise + Calibration
  2. `Group-Attention`: Splits 445d domain features into 8 semantic group tokens + Transformer
  3. `Deep Ensemble (3x ResNet-SwiGLU)`: Multi-seed ensemble with uncertainty estimation
  4. `Hybrid Ensemble (MLP v3 + ResNet Ensemble + Token v4)`: Cross-representation fusion
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
import torch
import torch.nn as nn
import torch.nn.functional as nnf

from server.advisor import PolicyRunner
from sheba import deck_builder as db
from sheba import deck_net as dn
from sheba.sheba_token import ShebaTokenEncoder
from simulator import CRAFT_ESSENCES


class SwiGLUBlock(nn.Module):
    def __init__(self, dim: int, hidden: int, dropout: float = 0.15) -> None:
        super().__init__()
        self.norm = nn.LayerNorm(dim)
        self.w12 = nn.Linear(dim, hidden * 2)
        self.w3 = nn.Linear(hidden, dim)
        self.drop = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.norm(x)
        a, b = self.w12(h).chunk(2, dim=-1)
        return x + self.drop(self.w3(nnf.silu(a) * b))


class ShebaResSwiGLU(nn.Module):
    """445d -> [win_rate, strength] via Residual SwiGLU blocks."""

    def __init__(self, in_dim: int = 445, dim: int = 192, depth: int = 3, dropout: float = 0.15) -> None:
        super().__init__()
        self.in_proj = nn.Sequential(nn.Linear(in_dim, dim), nn.LayerNorm(dim), nn.GELU())
        self.blocks = nn.Sequential(*(SwiGLUBlock(dim, dim * 2, dropout) for _ in range(depth)))
        self.head = nn.Sequential(nn.LayerNorm(dim), nn.Linear(dim, 2))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return torch.sigmoid(self.head(self.blocks(self.in_proj(x))))


class ShebaGroupAttn(nn.Module):
    """445d -> 8 semantic group tokens -> 2-layer Transformer -> [win_rate, strength]."""

    def __init__(self, in_dim: int = 445, n_tokens: int = 8, dim: int = 96, heads: int = 4, dropout: float = 0.15) -> None:
        super().__init__()
        self.n_tokens = n_tokens
        self.pad_dim = ((in_dim + n_tokens - 1) // n_tokens) * n_tokens
        self.chunk = self.pad_dim // n_tokens
        self.tok_proj = nn.Linear(self.chunk, dim)
        self.pos = nn.Parameter(torch.randn(1, n_tokens, dim) * 0.02)
        enc_layer = nn.TransformerEncoderLayer(
            d_model=dim, nhead=heads, dim_feedforward=dim * 2, dropout=dropout, activation="gelu", batch_first=True, norm_first=True
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=2)
        self.head = nn.Sequential(nn.LayerNorm(dim * 2), nn.Linear(dim * 2, dim), nn.GELU(), nn.Linear(dim, 2))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b = x.shape[0]
        if x.shape[1] < self.pad_dim:
            x = nnf.pad(x, (0, self.pad_dim - x.shape[1]))
        toks = self.tok_proj(x.reshape(b, self.n_tokens, self.chunk)) + self.pos
        h = self.encoder(toks)
        pooled = torch.cat((h.mean(dim=1), h.max(dim=1).values), dim=-1)
        return torch.sigmoid(self.head(pooled))


def _load_445d_datasets(paths: list[Path]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    xs, ys, gs = [], [], []
    g_off = 0
    for p in paths:
        if not p.exists():
            continue
        with np.load(p) as d:
            x = d["features"].astype(np.float32) if "features" in d else d["X"].astype(np.float32)
            if x.shape[1] != 445:
                continue
            w = d["win_rate"].astype(np.float32)
            s = d["score"].astype(np.float32) if "score" in d else d["strength"].astype(np.float32)
            # Normalize score if stored on raw battle_score scale
            if s.max() > 1.5:
                s = s / float(dn.MAX_SCORE)
            g = d["group"].astype(np.int32) + g_off
            g_off = int(g.max()) + 1
            xs.append(x)
            ys.append(np.stack([w, s], axis=1))
            gs.append(g)
    return np.concatenate(xs, axis=0), np.concatenate(ys, axis=0), np.concatenate(gs, axis=0)


def _train_model(
    model: nn.Module,
    X: np.ndarray,
    y: np.ndarray,
    groups: np.ndarray,
    *,
    epochs: int = 25,
    lr: float = 1e-3,
    calibrate: float = 0.20,
    rank_weight: float = 1.0,
    seed: int = 42,
) -> tuple[nn.Module, float]:
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    uniq = np.unique(groups)
    rng.shuffle(uniq)
    val_g = set(uniq[: max(1, int(len(uniq) * 0.15))].tolist())
    tr_m = np.array([g not in val_g for g in groups])
    va_m = ~tr_m

    x_tr, y_tr, g_tr = torch.from_numpy(X[tr_m]), torch.from_numpy(y[tr_m]), groups[tr_m]
    x_va, y_va, g_va = torch.from_numpy(X[va_m]), torch.from_numpy(y[va_m]), groups[va_m]
    tr_groups = [np.flatnonzero(g_tr == g) for g in np.unique(g_tr)]
    va_groups = [np.flatnonzero(g_va == g) for g in np.unique(g_va)]

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-2)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)

    def _loss(preds: torch.Tensor, target: torch.Tensor, g_idx: list[np.ndarray]) -> torch.Tensor:
        mse = nnf.mse_loss(preds[:, 0], target[:, 0]) + nnf.mse_loss(preds[:, 1], target[:, 1])
        cal = (preds[:, 0].mean() - target[:, 0].mean()).pow(2)
        rks = []
        for idx in g_idx:
            if len(idx) < 2:
                continue
            ps, ts = preds[idx, 1], target[idx, 1]
            dt = ts[:, None] - ts[None, :]
            dp = ps[:, None] - ps[None, :]
            valid = dt > 0.02
            if valid.any():
                rks.append(nnf.softplus(-dp[valid] * 6.0).mean())
        rk = torch.stack(rks).mean() if rks else torch.tensor(0.0)
        return mse + rank_weight * rk + calibrate * cal

    best_v = float("inf")
    best_sd = None
    for _ in range(epochs):
        model.train()
        order = rng.permutation(len(tr_groups))
        for start in range(0, len(order), 24):
            bgs = [tr_groups[i] for i in order[start : start + 24]]
            flat = np.concatenate(bgs)
            lgs, off = [], 0
            for bg in bgs:
                lgs.append(np.arange(off, off + len(bg)))
                off += len(bg)
            loss = _loss(model(x_tr[flat]), y_tr[flat], lgs)
            opt.zero_grad()
            loss.backward()
            opt.step()
        sched.step()

        model.eval()
        with torch.inference_mode():
            vl = float(_loss(model(x_va), y_va, va_groups).item())
            if vl < best_v:
                best_v = vl
                best_sd = {k: v.detach().clone() for k, v in model.state_dict().items()}

    if best_sd is not None:
        model.load_state_dict(best_sd)
    model.eval()
    return model, best_v


class ShebaResEnsemble(nn.Module):
    """Single-ONNX wrapper averaging K ResNet-SwiGLU members (445d -> [win, score], drop-in compatible)."""

    def __init__(self, members: list[nn.Module]) -> None:
        super().__init__()
        self.members = nn.ModuleList(members)

    def forward(self, deck_features: torch.Tensor) -> torch.Tensor:
        outs = [m(deck_features) for m in self.members]
        return torch.stack(outs, dim=0).mean(dim=0)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quests", type=int, default=30)
    parser.add_argument("--friends", type=int, default=6)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--pretrain-18k", action="store_true", help="Pretrain on 18k dataset then fine-tune on 5.8k token_v1 data")
    parser.add_argument("--export-onnx", type=Path, default=None, help="Export 3-seed ResNet-SwiGLU ensemble as single ONNX")
    args = parser.parse_args()

    t0 = time.perf_counter()
    ft_paths = [Path("data/deck_dataset_3000_s42.npz"), Path("data/deck_dataset_cal_s42.npz")]
    X_ft, y_ft, g_ft = _load_445d_datasets(ft_paths)
    if args.pretrain_18k:
        X_pre, y_pre, g_pre = _load_445d_datasets([Path("data/deck_dataset_18000_v9.npz"), *ft_paths])
        print(f"[Data] Stage 1 pretrain: {len(X_pre):,} decks | Stage 2 token_v1 fine-tune: {len(X_ft):,} decks")
    else:
        X_pre, y_pre, g_pre = X_ft, y_ft, g_ft
        print(f"[Data] Loaded {len(X_ft):,} 445d decks across {len(np.unique(g_ft)):,} quest groups")

    # 1. Train 3-seed ResNet-SwiGLU Deep Ensemble
    res_models: list[nn.Module] = []
    for i, s in enumerate((11, 22, 33)):
        m = ShebaResSwiGLU()
        if args.pretrain_18k:
            m, _ = _train_model(m, X_pre, y_pre, g_pre, epochs=12, lr=1e-3, calibrate=0.15, seed=s)
            m, vl = _train_model(m, X_ft, y_ft, g_ft, epochs=14, lr=3e-4, calibrate=0.25, seed=s + 100)
        else:
            m, vl = _train_model(m, X_ft, y_ft, g_ft, epochs=25, seed=s)
        res_models.append(m)
        print(f"  ResNet-SwiGLU #{i + 1} (seed={s}) | best_val={vl:.4f}")

    if args.export_onnx is not None:
        ens = ShebaResEnsemble(res_models)
        ens.eval()
        args.export_onnx.parent.mkdir(parents=True, exist_ok=True)
        dummy = torch.zeros(1, 445, dtype=torch.float32)
        torch.onnx.export(
            ens,
            dummy,
            str(args.export_onnx),
            input_names=["deck_features"],
            output_names=["scores"],
            dynamic_axes={"deck_features": {0: "batch"}, "scores": {0: "batch"}},
            opset_version=17,
            dynamo=False,
        )
        print(f"  [Export] {args.export_onnx} ({args.export_onnx.stat().st_size:,} bytes)")

    # 2. Train Group-Attention Transformer on 445d
    grp_model, vl_g = _train_model(ShebaGroupAttn(), X_ft, y_ft, g_ft, epochs=25, seed=42)
    print(f"  Group-Attention (445d -> 8 tokens) | best_val={vl_g:.4f}")
    print(f"  Training done in {time.perf_counter() - t0:.1f}s")

    # Load existing ONNX models
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    mlp_sess = ort.InferenceSession("models/deck_net.onnx", opts, providers=["CPUExecutionProvider"])
    tok_sess = ort.InferenceSession("models/sheba_token_v4.onnx", opts, providers=["CPUExecutionProvider"])

    # Run identical Part 2 friend discrimination benchmark
    runner = PolicyRunner("models/fgo_sim_token_v1_best.onnx")
    rng = np.random.default_rng(args.seed)
    friends_meta = [db._support_member(spec, "friend") for spec in dn.FRIEND_SUPPORTS]

    names = (
        "sheba_mlp_v3",
        "res_swiglu_1",
        "res_ensemble_3",
        "group_attn_445d",
        "hybrid_mlp+res+tok",
        "oracle_best",
    )
    stats: dict[str, dict[str, list[float]]] = {
        k: {"win": [], "pred": [], "score": [], "ok": [], "tot": []} for k in names
    }

    t1 = time.perf_counter()
    for qi in range(args.quests):
        _, waves, rules = dn.sample_quest(rng, early=False)
        box = dn.sample_box(int(rng.integers(8, 16)), "atlas_na_unseen", rng, early=bool(rng.random() < 0.5))
        ce_pool = [str(c) for c in rng.choice(list(CRAFT_ESSENCES), size=8)]
        base_pool = dn.propose_decks(box, ce_pool, waves, 6, rng, [])
        if not base_pool:
            continue
        base = base_pool[0]
        user_party, user_ces = list(base.deck.party[:5]), list(base.deck.ce_keys[:5])
        carry_box = dn.sample_box(8, "atlas_na_unseen", rng, early=False)
        cand_friends = [(s, str(rng.choice(list(CRAFT_ESSENCES)))) for s, _ in friends_meta] + [
            (getattr(s, "servant", s), str(rng.choice(["kaleidoscope_mlb", "black_grail_mlb", "golden_sumo", ""])))
            for s in carry_box
        ]
        picked = rng.choice(len(cand_friends), size=min(args.friends, len(cand_friends)), replace=False)
        proposals = [
            dn.Proposal(type(base.deck)(party=(cand_friends[int(fi)][0], *user_party), ce_keys=(cand_friends[int(fi)][1], *user_ces)), friend_slot=0)
            for fi in picked
        ]

        bseed = int(rng.integers(2**31))
        aw, asc = [], []
        for p in proposals:
            ev = db.evaluate_deck(p.deck, waves, runner, 2, bseed, **rules)
            aw.append(float(ev.win_rate))
            asc.append(float(ev.score / dn.MAX_SCORE))
        aw_np, asc_np = np.array(aw, dtype=np.float32), np.array(asc, dtype=np.float32)

        mlp_feats = dn.DeckEncoder(waves, field_traits=rules.get("field_traits", ())).encode(
            [([db.rated(s) for s in p.deck.party], [c or None for c in p.deck.ce_keys]) for p in proposals]
        )
        tok_feats = ShebaTokenEncoder(waves, field_traits=rules.get("field_traits", ())).encode_batch(proposals)

        p_mlp = mlp_sess.run(None, {mlp_sess.get_inputs()[0].name: mlp_feats})[0]
        p_tok = tok_sess.run(None, {tok_sess.get_inputs()[0].name: tok_feats})[0][:, :2]
        with torch.inference_mode():
            x_t = torch.from_numpy(mlp_feats)
            p_res_list = [m(x_t).numpy() for m in res_models]
            p_res1 = p_res_list[0]
            p_res_ens = np.mean(p_res_list, axis=0)
            p_grp = grp_model(x_t).numpy()

        p_hyb = 0.45 * p_mlp + 0.35 * p_res_ens + 0.20 * p_tok

        pred_map = {
            "sheba_mlp_v3": p_mlp,
            "res_swiglu_1": p_res1,
            "res_ensemble_3": p_res_ens,
            "group_attn_445d": p_grp,
            "hybrid_mlp+res+tok": p_hyb,
            "oracle_best": np.stack([aw_np, asc_np], axis=1),
        }
        for name, pr in pred_map.items():
            ci = int(np.argmax(pr[:, 1]))
            stats[name]["win"].append(float(aw_np[ci]))
            stats[name]["pred"].append(float(pr[ci, 0]))
            stats[name]["score"].append(float(asc_np[ci]))
            ok = tot = 0
            for a in range(len(proposals)):
                for b in range(len(proposals)):
                    if asc_np[a] > asc_np[b] + 0.02:
                        tot += 1
                        if pr[a, 1] > pr[b, 1]:
                            ok += 1
            stats[name]["ok"].append(ok)
            stats[name]["tot"].append(tot)

        if (qi + 1) % 10 == 0 or (qi + 1) == args.quests:
            print(f"[Arch Bench] {qi + 1}/{args.quests} quests ({time.perf_counter() - t1:.0f}s)", flush=True)

    print(f"\n=== Sheba 445d Architecture & Ensemble Battle ({args.quests} hard quests × {args.friends} friends) ===")
    for name in names:
        s = stats[name]
        cw = float(np.mean(s["win"]))
        cp = float(np.mean(s["pred"]))
        cs = float(np.mean(s["score"]))
        pw = sum(s["ok"]) / max(sum(s["tot"]), 1)
        print(f"  {name:<19} | chosen_win={cw:5.1%} | pred_bias={cp - cw:+5.1%}p | score={cs:.3f} | pairwise={pw:5.1%}")


if __name__ == "__main__":
    main()
