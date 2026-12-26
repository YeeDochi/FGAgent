"""Train 23.8k-deck 2-stage ShebaGroupAttn (445d -> 8 semantic tokens Transformer) & export drop-in ONNX.

In Experiment D, `ShebaGroupAttn` achieved the #1 win rate (80.0% vs oracle 81.2%) and #1 score (0.684)
using only 5.8k decks. Here we scale it up with 2-stage training (23,820 decks pretrain -> 5,820 token_v1
calibrated fine-tune) + optional 3-seed ensemble, and export a compact drop-in 445d ONNX (`sheba_group_attn_v4.onnx`)
that requires ZERO Android DeckEncoder.kt changes.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

from server.advisor import PolicyRunner
from sheba import deck_builder as db
from sheba import deck_net as dn
from sheba.exp_architectures import ShebaGroupAttn, ShebaResEnsemble, _load_445d_datasets, _train_model
from simulator import CRAFT_ESSENCES


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n-members", type=int, default=3)
    parser.add_argument("--quests", type=int, default=40)
    parser.add_argument("--friends", type=int, default=6)
    parser.add_argument("--export-onnx", type=Path, default=Path("models/sheba_group_attn_v4.onnx"))
    args = parser.parse_args()

    t0 = time.perf_counter()
    ft_paths = [Path("data/deck_dataset_3000_s42.npz"), Path("data/deck_dataset_cal_s42.npz")]
    X_ft, y_ft, g_ft = _load_445d_datasets(ft_paths)
    X_pre, y_pre, g_pre = _load_445d_datasets([Path("data/deck_dataset_18000_v9.npz"), *ft_paths])
    print(f"[GroupAttn 23.8k] pretrain={len(X_pre):,} | fine-tune={len(X_ft):,} | members={args.n_members}")

    members = []
    for i in range(args.n_members):
        s = 101 + i * 37
        m = ShebaGroupAttn(in_dim=445, n_tokens=8, dim=96, heads=4, dropout=0.15)
        m, _ = _train_model(m, X_pre, y_pre, g_pre, epochs=12, lr=1e-3, calibrate=0.15, seed=s)
        m, vl = _train_model(m, X_ft, y_ft, g_ft, epochs=15, lr=3e-4, calibrate=0.25, seed=s + 500)
        members.append(m)
        print(f"  GroupAttn #{i + 1} (seed={s}) | best_val={vl:.4f}", flush=True)

    ens = ShebaResEnsemble(members) if len(members) > 1 else members[0]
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
    print(f"  [Export] {args.export_onnx} ({args.export_onnx.stat().st_size:,} bytes) in {time.perf_counter() - t0:.1f}s")

    # Head-to-head benchmark vs current production `deck_net.onnx` (sheba_mlp_v3)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    sess_mlp = ort.InferenceSession("models/deck_net.onnx", opts, providers=["CPUExecutionProvider"])
    sess_ga = ort.InferenceSession(str(args.export_onnx), opts, providers=["CPUExecutionProvider"])

    runner = PolicyRunner("models/fgo_sim_token_v1_best.onnx")
    rng = np.random.default_rng(2026)
    friends_meta = [db._support_member(spec, "friend") for spec in dn.FRIEND_SUPPORTS]

    stats = {k: {"win": [], "pred": [], "score": [], "ok": [], "tot": []} for k in ("sheba_mlp_v3", "group_attn_v4", "oracle_best")}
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

        feats = dn.DeckEncoder(waves, field_traits=rules.get("field_traits", ())).encode(
            [([db.rated(s) for s in p.deck.party], [c or None for c in p.deck.ce_keys]) for p in proposals]
        )
        p_mlp = sess_mlp.run(None, {sess_mlp.get_inputs()[0].name: feats})[0]
        p_ga = sess_ga.run(None, {sess_ga.get_inputs()[0].name: feats})[0]

        for name, pr in (("sheba_mlp_v3", p_mlp), ("group_attn_v4", p_ga), ("oracle_best", np.stack([aw_np, asc_np], axis=1))):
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

    print(f"\n=== Drop-In 445d Benchmark ({args.quests} hard quests × {args.friends} friends, unseen pool) ===")
    for name in ("sheba_mlp_v3", "group_attn_v4", "oracle_best"):
        s = stats[name]
        cw, cp, cs = float(np.mean(s["win"])), float(np.mean(s["pred"])), float(np.mean(s["score"]))
        pw = sum(s["ok"]) / max(sum(s["tot"]), 1)
        print(f"  {name:<15} | chosen_win={cw:5.1%} | pred_bias={cp - cw:+5.1%}p | score={cs:.3f} | pairwise={pw:5.1%}")


if __name__ == "__main__":
    main()
