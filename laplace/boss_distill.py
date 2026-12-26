"""Laplace Boss DAgger Distillation: Collect winning 2nd-Part boss trajectories via `plan_turn_to_the_end`
and fine-tune `fgo_sim_token_v1_best.zip` with Behavior Cloning (DAgger) before Colab PPO.

Pipeline:
  1. For each story boss (heavy weight on hard Part 2 bosses: Arjuna Alter, Demeter, Cernunnos, etc.),
     draft diverse counter-parties + CEs via Sheba (`models/deck_net.onnx`).
  2. Play the battle using horizon-free `plan_turn_to_the_end` (rollout_search.py).
  3. Keep ONLY winning trajectories `(obs[1611], mask[56], action)` into `data/boss_dagger_v2.npz`.
  4. Optionally fine-tune `fgo_sim_token_v1_best.zip` with KL-regularized BC (prevents forgetting
     general combat skills while distilling Part 2 boss survival/burst lines) and export ONNX.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort
import torch
import torch.nn.functional as nnf

from env.fgo_sim_env import FGOSimEnv
from laplace.rollout_search import plan_turn_to_the_end
from server.advisor import PolicyRunner
from sheba import deck_net as dn
from simulator import CRAFT_ESSENCES, equip_ce
from simulator.quests import STORY_QUESTS, load_quest, load_quest_rules

HARD_BOSSES = (
    "camelot_gawain",
    "camelot_lion_king",
    "babylonia_tiamat",
    "lb1_ivan",
    "lb2_skadi_valkyrie",
    "lb3_qsh",
    "lb4_arjuna_alter",
    "lb5_demeter",
    "lb5_aphrodite",
    "lb6_barghest",
    "lb6_cernunnos",
    "lb6_oberon_vortigern",
)
# Extra attempts on the toughest Part 2 bosses where bare token_v1 struggles most
TOUGH_BOSS_SET = frozenset({"lb1_ivan", "lb3_qsh", "lb4_arjuna_alter", "lb5_demeter", "lb6_cernunnos", "lb6_oberon_vortigern"})


def _draft_counter_party(quest_key: str, sheba_sess: ort.InferenceSession, seed: int) -> tuple[list[Any], list[str]]:
    """Draft a genuinely winnable counter-party (including meta friend supports + CEs) via Sheba."""
    from sheba import deck_builder as db

    waves = load_quest(quest_key)
    rules = load_quest_rules(quest_key)
    rng = np.random.default_rng(seed)
    box = dn.sample_box(42, "atlas_na_train", rng, early=False)
    friends = [db._support_member(spec, "friend") for spec in dn.FRIEND_SUPPORTS]
    guests = [(s, "kaleidoscope_mlb") for s, _ in friends]
    ce_pool = list(CRAFT_ESSENCES)
    props = dn.propose_decks(box, ce_pool, waves, 120, rng, guests)
    enc = dn.DeckEncoder(waves, field_traits=rules["field_traits"])
    feats = enc.encode([(p.deck.party, [c or None for c in p.deck.ce_keys]) for p in props])
    scores = sheba_sess.run(None, {sheba_sess.get_inputs()[0].name: feats})[0][:, 1]
    top3 = np.argsort(scores)[::-1][: min(3, len(scores))]
    chosen_idx = int(rng.choice(top3))
    best = props[chosen_idx].deck
    return list(best.party), [c or "" for c in best.ce_keys]


def collect_winning_boss_demos(
    bosses: tuple[str, ...] = HARD_BOSSES,
    attempts_per_boss: int = 4,
    out_path: Path = Path("data/boss_dagger_v2.npz"),
    seed: int = 2026,
) -> Path:
    runner = PolicyRunner("models/fgo_sim_token_v1_best.onnx")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    sheba_sess = ort.InferenceSession("models/deck_net.onnx", opts, providers=["CPUExecutionProvider"])

    all_obs: list[np.ndarray] = []
    all_masks: list[np.ndarray] = []
    all_acts: list[int] = []
    win_counts: dict[str, int] = {}

    t0 = time.perf_counter()
    for bi, b in enumerate(bosses):
        if b not in STORY_QUESTS:
            continue
        waves = load_quest(b)
        rules = load_quest_rules(b)
        n_try = attempts_per_boss * 2 if b in TOUGH_BOSS_SET else attempts_per_boss
        wins = 0
        for ep in range(n_try):
            party, ces = _draft_counter_party(b, sheba_sess, seed=seed + bi * 100 + ep)
            equipped = [equip_ce(s, c) if c else s for s, c in zip(party, ces, strict=True)]
            env = FGOSimEnv(
                enable_logging=False,
                custom_party=equipped,
                custom_waves=waves,
                mystic_code_key="combat_uniform",
                custom_field_traits=rules["field_traits"],
                disable_order_change=rules["disable_order_change"],
                rich_obs=True,
            )
            obs, _ = env.reset(seed=seed + bi * 1000 + ep)
            ep_obs, ep_masks, ep_acts = [], [], []
            plan_queue: list[int] = []
            done = False
            while not done:
                mask = env.action_masks()
                if not plan_queue:
                    plan_queue = plan_turn_to_the_end(
                        env, runner, rounds=((8, 2), (3, 3)), seed=seed + bi * 1000 + ep * 37 + env.eng.turn
                    )
                act = plan_queue.pop(0) if plan_queue else int(runner.best_actions(obs[None], mask[None])[0])
                if not mask[act]:
                    plan_queue.clear()
                    act = int(runner.best_actions(obs[None], mask[None])[0])
                ep_obs.append(obs.astype(np.float32))
                ep_masks.append(mask.astype(np.float32))
                ep_acts.append(int(act))
                obs, _, term, trunc, info = env.step(act)
                done = term or trunc

            if info["win"]:
                wins += 1
                all_obs.extend(ep_obs)
                all_masks.extend(ep_masks)
                all_acts.extend(ep_acts)

        win_counts[b] = wins
        print(
            f"  [DAgger] {b:<22} | wins={wins}/{n_try} | "
            f"total_steps={len(all_acts):,} ({time.perf_counter() - t0:.0f}s)",
            flush=True,
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        obs=np.array(all_obs, dtype=np.float32),
        masks=np.array(all_masks, dtype=np.float32),
        actions=np.array(all_acts, dtype=np.int64),
    )
    print(f"[DAgger Saved] {out_path} ({len(all_acts):,} winning steps across {sum(win_counts.values())} wins)")
    return out_path


def distill_into_token_v1(
    demo_path: Path,
    base_zip: Path = Path("models/fgo_sim_token_v1_best.zip"),
    save_zip: Path = Path("models/laplace_token_v2_dagger.zip"),
    save_onnx: Path = Path("models/laplace_token_v2_dagger.onnx"),
    *,
    epochs: int = 12,
    batch_size: int = 128,
    lr: float = 1e-4,
    kl_coef: float = 0.25,
) -> dict[str, Any]:
    """KL-regularized DAgger distillation: learn boss lines while anchoring to token_v1 policy."""
    from sb3_contrib import MaskablePPO
    import laplace.token_policy  # noqa: F401 - register legacy module alias

    with np.load(demo_path) as d:
        X = torch.from_numpy(d["obs"].astype(np.float32))
        M = torch.from_numpy(d["masks"].astype(np.float32))
        Y = torch.from_numpy(d["actions"].astype(np.int64))

    if len(Y) == 0:
        raise RuntimeError("No winning trajectories collected for distillation.")

    model = MaskablePPO.load(str(base_zip), device="cpu")
    policy = model.policy

    # Snapshot teacher/base logits for KL anchor (prevents catastrophic forgetting on normal fights)
    policy.eval()
    with torch.inference_mode():
        base_dist = policy.get_distribution(X, action_masks=M.numpy())
        base_logits = base_dist.distribution.logits.detach().clone()

    opt = torch.optim.AdamW(policy.parameters(), lr=lr, weight_decay=1e-4)
    n = len(Y)
    for ep in range(1, epochs + 1):
        policy.train()
        perm = torch.randperm(n)
        tot_ce = tot_kl = 0.0
        nb = 0
        for s in range(0, n, batch_size):
            idx = perm[s : s + batch_size]
            dist = policy.get_distribution(X[idx], action_masks=M[idx].numpy())
            logits = dist.distribution.logits
            ce = nnf.cross_entropy(logits, Y[idx])
            # KL(base || new) over legal actions
            p_base = nnf.softmax(base_logits[idx], dim=-1)
            log_p_new = nnf.log_softmax(logits, dim=-1)
            log_p_base = nnf.log_softmax(base_logits[idx], dim=-1)
            kl = (p_base * (log_p_base - log_p_new)).sum(dim=-1).mean()
            loss = ce + kl_coef * kl
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
            opt.step()
            tot_ce += float(ce.item())
            tot_kl += float(kl.item())
            nb += 1
        if ep == 1 or ep % 4 == 0 or ep == epochs:
            policy.eval()
            with torch.inference_mode():
                pred = policy.get_distribution(X, action_masks=M.numpy()).distribution.logits.argmax(dim=-1)
                acc = float((pred == Y).float().mean().item())
            print(f"  [Distill] epoch {ep:2d}/{epochs} | ce={tot_ce/nb:.4f} | kl={tot_kl/nb:.4f} | acc={acc:.1%}", flush=True)

    save_zip.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(save_zip))

    # Export ONNX via existing laplace.export_onnx
    from laplace.export_onnx import export_model
    export_model(str(save_zip), str(save_onnx))
    return {"steps": n, "save_zip": str(save_zip), "save_onnx": str(save_onnx)}


def benchmark_distilled(
    v1_onnx: Path = Path("models/fgo_sim_token_v1_best.onnx"),
    v2_onnx: Path = Path("models/laplace_token_v2_dagger.onnx"),
    episodes: int = 5,
    seed: int = 4000,
) -> None:
    from laplace.exp_distill_probe import _draft_sheba_party, _eval_boss

    r1 = PolicyRunner(str(v1_onnx))
    r2 = PolicyRunner(str(v2_onnx))
    w1 = w2 = 0
    rem1: list[float] = []
    rem2: list[float] = []
    bosses = list(STORY_QUESTS)
    print(f"\n=== All {len(bosses)} Story Bosses Head-to-Head ({episodes} eps/boss, Sheba counter-party) ===")
    for i, b in enumerate(bosses):
        party, ces = _draft_sheba_party(b, seed=500 + i)
        a = _eval_boss(b, r1, party, ce_keys=ces, episodes=episodes, seed_start=seed)
        c = _eval_boss(b, r2, party, ce_keys=ces, episodes=episodes, seed_start=seed)
        w1 += a["wins"]
        w2 += c["wins"]
        rem1.append(a["avg_hp_left"])
        rem2.append(c["avg_hp_left"])
        diff = c["wins"] - a["wins"]
        mark = f" ({diff:+d})" if diff != 0 else ""
        print(
            f"  {b:<22} | v1={a['wins']}/{episodes} (rem {a['avg_hp_left']:4.1f}%) | "
            f"v2_dagger={c['wins']}/{episodes} (rem {c['avg_hp_left']:4.1f}%){mark}",
            flush=True,
        )
    tot = len(bosses) * episodes
    print(f"  TOTAL: v1={w1}/{tot} ({100*w1/tot:.1f}%, avg rem {np.mean(rem1):.1f}%) | "
          f"v2_dagger={w2}/{tot} ({100*w2/tot:.1f}%, avg rem {np.mean(rem2):.1f}%)")

    # Also check early-game newbie story (40 battles) so we verify zero regression
    print("\n=== Early-Game Newbie Story Check (40 battles) ===")
    for label, runner in (("v1", r1), ("v2_dagger", r2)):
        env = FGOSimEnv(enable_logging=False, pool_mode="atlas_na_train", newbie_prob=1.0, rich_obs=True)
        nw = 0
        for ep in range(40):
            obs, _ = env.reset(seed=7000 + ep)
            done = False
            while not done:
                mask = env.action_masks()
                act = int(runner.best_actions(obs[None], mask[None])[0])
                obs, _, term, trunc, info = env.step(act)
                done = term or trunc
            if info["win"]:
                nw += 1
        print(f"  {label:<10} | newbie_wins={nw}/40 ({100*nw/40:5.1f}%)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Boss DAgger distillation via plan_turn_to_the_end")
    parser.add_argument("--attempts", type=int, default=4, help="Attempts per boss")
    parser.add_argument("--demo-path", type=Path, default=Path("data/boss_dagger_v2.npz"))
    parser.add_argument("--skip-collect", action="store_true")
    parser.add_argument("--bench-only", action="store_true")
    parser.add_argument("--epochs", type=int, default=12)
    args = parser.parse_args()

    if not args.bench_only:
        if not args.skip_collect:
            collect_winning_boss_demos(attempts_per_boss=args.attempts, out_path=args.demo_path)
        distill_into_token_v1(args.demo_path, epochs=args.epochs)
    benchmark_distilled()


if __name__ == "__main__":
    main()
