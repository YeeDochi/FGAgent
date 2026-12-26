"""Benchmark Sheba models on Part 2 high-difficulty friend-support discrimination.

Evaluates the exact failure mode noted in docs/GOAL_AND_REQUIREMENTS.md #31/#32:
  Given a fixed user 5-servant party and a Part 2 / hard story quest, rank 6 diverse
  Lv.90-120 friend carries/supports. Compares:
    - `deck_net.onnx` (Sheba MLP v3 calibrated, 445d)
    - `sheba_token_v3.onnx` (9-token Attention v3, 384d)
    - `sheba_token_v4.onnx` (9-token Attention v4 + friend-pair ranking + calibration, 384d)
    - Rule baseline (class advantage + ATK/level)

Metrics:
  - `chosen_win`: actual Laplace (`token_v1`) win rate of the model's #1 chosen friend
  - `pred_bias`: mean(predicted_win - actual_win) of the #1 chosen friend (calibration error)
  - `pairwise`: within-quest pairwise friend ranking accuracy
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from server.advisor import PolicyRunner
from sheba import deck_builder as db
from sheba import deck_net as dn
from sheba.sheba_token import ShebaTokenEncoder
from simulator import CRAFT_ESSENCES
from simulator import formulas as F


def _load_ort(path: Path) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def _rule_score(friend: Any, waves: Any) -> float:
    boss_wave = waves[-1]
    hps = [e.max_hp + sum(e.break_bars) for e in boss_wave]
    hsum = max(float(sum(hps)), 1.0)
    off = sum(F.class_advantage(friend.class_name, e.class_name) * hp / hsum for e, hp in zip(boss_wave, hps, strict=True))
    return off * 100.0 + friend.atk / 1000.0


def run_friend_benchmark(
    n_quests: int = 30,
    n_friends: int = 6,
    n_eval: int = 2,
    seed: int = 2026,
    pool_mode: str = "atlas_na_unseen",
) -> None:
    runner = PolicyRunner("models/fgo_sim_token_v1_best.onnx")
    rng = np.random.default_rng(seed)

    models: dict[str, tuple[str, ort.InferenceSession]] = {}
    for name, kind, path in (
        ("sheba_mlp_v3", "mlp", Path("models/deck_net.onnx")),
        ("sheba_token_v3", "token", Path("models/sheba_token_v3.onnx")),
        ("sheba_token_v4", "token", Path("models/sheba_token_v4.onnx")),
    ):
        if path.exists():
            models[name] = (kind, _load_ort(path))

    friends_meta = [db._support_member(spec, "friend") for spec in dn.FRIEND_SUPPORTS]

    stats: dict[str, dict[str, list[float]]] = {
        k: {"chosen_win": [], "chosen_pred": [], "chosen_score": [], "pair_ok": [], "pair_tot": []}
        for k in ("rule_baseline", *models.keys(), "oracle_best")
    }

    t0 = time.perf_counter()
    for q_idx in range(n_quests):
        # Hard / Part 2 quest (early=False)
        _, waves, rules = dn.sample_quest(rng, early=False)
        box = dn.sample_box(int(rng.integers(8, 16)), pool_mode, rng, early=bool(rng.random() < 0.5))
        ce_pool = [str(c) for c in rng.choice(list(CRAFT_ESSENCES), size=8)]
        base_pool = dn.propose_decks(box, ce_pool, waves, 6, rng, [])
        if not base_pool:
            continue
        base = base_pool[0]
        user_party = list(base.deck.party[:5])
        user_ces = list(base.deck.ce_keys[:5])

        carry_box = dn.sample_box(8, pool_mode, rng, early=False)
        cand_friends = [(s, str(rng.choice(list(CRAFT_ESSENCES)))) for s, _ in friends_meta] + [
            (getattr(s, "servant", s), str(rng.choice(["kaleidoscope_mlb", "black_grail_mlb", "golden_sumo", ""])))
            for s in carry_box
        ]
        picked = rng.choice(len(cand_friends), size=min(n_friends, len(cand_friends)), replace=False)
        proposals = []
        for fi in picked:
            f_svt, f_ce = cand_friends[int(fi)]
            deck = type(base.deck)(party=(f_svt, *user_party), ce_keys=(f_ce, *user_ces))
            proposals.append(dn.Proposal(deck, friend_slot=0))

        # Ground truth via Laplace token_v1
        bseed = int(rng.integers(2**31))
        actual_wins = []
        actual_scores = []
        for p in proposals:
            ev = db.evaluate_deck(p.deck, waves, runner, n_eval, bseed, **rules)
            actual_wins.append(float(ev.win_rate))
            actual_scores.append(float(ev.score / dn.MAX_SCORE))
        aw = np.array(actual_wins, dtype=np.float32)
        asc = np.array(actual_scores, dtype=np.float32)

        # Oracle
        best_i = int(np.argmax(asc))
        stats["oracle_best"]["chosen_win"].append(float(aw[best_i]))
        stats["oracle_best"]["chosen_pred"].append(float(aw[best_i]))
        stats["oracle_best"]["chosen_score"].append(float(asc[best_i]))

        # Rule baseline
        r_scores = np.array([_rule_score(p.deck.party[0], waves) for p in proposals], dtype=np.float32)
        ri = int(np.argmax(r_scores))
        stats["rule_baseline"]["chosen_win"].append(float(aw[ri]))
        stats["rule_baseline"]["chosen_pred"].append(float("nan"))
        stats["rule_baseline"]["chosen_score"].append(float(asc[ri]))
        ok = tot = 0
        for a in range(len(proposals)):
            for b in range(len(proposals)):
                if asc[a] > asc[b] + 0.02:
                    tot += 1
                    if r_scores[a] > r_scores[b]:
                        ok += 1
        stats["rule_baseline"]["pair_ok"].append(ok)
        stats["rule_baseline"]["pair_tot"].append(tot)

        # Evaluate each ONNX model
        mlp_enc = dn.DeckEncoder(waves, field_traits=rules.get("field_traits", ()))
        tok_enc = ShebaTokenEncoder(waves, field_traits=rules.get("field_traits", ()))
        mlp_feats = mlp_enc.encode([([db.rated(s) for s in p.deck.party], [c or None for c in p.deck.ce_keys]) for p in proposals])
        tok_feats = tok_enc.encode_batch(proposals)

        for mname, (kind, sess) in models.items():
            in_name = sess.get_inputs()[0].name
            feats = mlp_feats if kind == "mlp" else tok_feats
            preds = sess.run(None, {in_name: feats})[0]
            p_win = preds[:, 0]
            p_score = preds[:, 1]
            ci = int(np.argmax(p_score))
            stats[mname]["chosen_win"].append(float(aw[ci]))
            stats[mname]["chosen_pred"].append(float(p_win[ci]))
            stats[mname]["chosen_score"].append(float(asc[ci]))
            ok = tot = 0
            for a in range(len(proposals)):
                for b in range(len(proposals)):
                    if asc[a] > asc[b] + 0.02:
                        tot += 1
                        if p_score[a] > p_score[b]:
                            ok += 1
            stats[mname]["pair_ok"].append(ok)
            stats[mname]["pair_tot"].append(tot)

        if (q_idx + 1) % 10 == 0 or (q_idx + 1) == n_quests:
            print(f"[Friend Bench] {q_idx + 1}/{n_quests} quests ({time.perf_counter() - t0:.0f}s)", flush=True)

    print(f"\n=== Part 2 Friend Discrimination Benchmark ({n_quests} hard quests × {n_friends} friends, unseen pool) ===")
    for name in ("rule_baseline", *models.keys(), "oracle_best"):
        s = stats[name]
        cw = float(np.mean(s["chosen_win"]))
        cs = float(np.mean(s["chosen_score"]))
        tot = sum(s["pair_tot"])
        pw = sum(s["pair_ok"]) / max(tot, 1) if tot > 0 else 1.0
        preds = [x for x in s["chosen_pred"] if not np.isnan(x)]
        bias_str = f"{(float(np.mean(preds)) - cw):+5.1%}p" if preds else "  N/A "
        print(f"  {name:<15} | chosen_win={cw:5.1%} | pred_bias={bias_str} | score={cs:.3f} | pairwise={pw:5.1%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quests", type=int, default=30)
    parser.add_argument("--friends", type=int, default=6)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    run_friend_benchmark(n_quests=args.quests, n_friends=args.friends, seed=args.seed)
