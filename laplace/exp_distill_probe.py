"""Research Experiment C: Probe Lookahead-Guided Distillation potential on Part 2 hard bosses.

Compares bare `fgo_sim_token_v1_best.onnx` vs `token_v1 + plan_turn_with_lookahead` on tough
Part 1/2 bosses (Gawain, Arjuna Alter, Demeter, Cernunnos). If Lookahead wins significantly
more often than bare `token_v1`, collecting its winning trajectories for DAgger/BC distillation
before Colab PPO fine-tuning is a high-leverage path to break the 2nd-Part boss ceiling!
"""
from __future__ import annotations

import argparse
import time
from typing import Any

import numpy as np

from env.fgo_sim_env import FGOSimEnv
from laplace.lookahead import plan_turn_with_lookahead
from laplace.rollout_search import plan_turn_to_the_end
from server.advisor import PolicyRunner
from simulator import load_preset
from simulator.quests import load_quest, load_quest_rules


def _draft_sheba_party(quest_key: str, seed: int = 42) -> tuple[list[Any], list[str]]:
    """Use Sheba (`models/deck_net.onnx`) to draft a counter-party + CEs for this boss."""
    import onnxruntime as ort
    from sheba import deck_net as dn
    from simulator import CRAFT_ESSENCES

    waves = load_quest(quest_key)
    rules = load_quest_rules(quest_key)
    rng = np.random.default_rng(seed)
    box = dn.sample_box(36, "atlas_na_train", rng, early=False)
    ce_pool = list(CRAFT_ESSENCES)
    props = dn.propose_decks(box, ce_pool, waves, 120, rng, [])
    enc = dn.DeckEncoder(waves, field_traits=rules["field_traits"])
    feats = enc.encode([(p.deck.party, [c or None for c in p.deck.ce_keys]) for p in props])
    sess = ort.InferenceSession("models/deck_net.onnx", providers=["CPUExecutionProvider"])
    scores = sess.run(None, {sess.get_inputs()[0].name: feats})[0][:, 1]
    best = props[int(np.argmax(scores))].deck
    return list(best.party), [c or "" for c in best.ce_keys]


def _eval_boss(
    quest_key: str,
    runner: PolicyRunner,
    party_or_keys: list[Any],
    ce_keys: list[str] | None = None,
    episodes: int = 5,
    seed_start: int = 2000,
    use_lookahead: bool = False,
    to_the_end: bool = False,
    num_candidates: int = 12,
    horizon: int = 2,
) -> dict[str, Any]:
    from simulator import equip_ce
    waves = load_quest(quest_key)
    rules = load_quest_rules(quest_key)
    party = [load_preset(k, np_level=1) if isinstance(k, str) else k for k in party_or_keys]
    if ce_keys:
        party = [equip_ce(s, c) if c else s for s, c in zip(party, ce_keys, strict=True)]
    env = FGOSimEnv(
        enable_logging=False,
        custom_party=party,
        custom_waves=waves,
        mystic_code_key="combat_uniform",
        custom_field_traits=rules["field_traits"],
        disable_order_change=rules["disable_order_change"],
        rich_obs=True,
    )

    wins = 0
    turns_list: list[int] = []
    hp_left_pcts: list[float] = []
    total_enemy_hp = sum(e.max_hp + sum(e.break_bars) for w in waves for e in w)

    for ep in range(episodes):
        seed = seed_start + ep
        obs, _ = env.reset(seed=seed)
        done = False
        plan_queue: list[int] = []
        while not done:
            mask = env.action_masks()
            if to_the_end:
                if not plan_queue:
                    plan_queue = plan_turn_to_the_end(
                        env, runner, rounds=((8, 2), (3, 3)), seed=seed * 100 + env.eng.turn
                    )
                act = plan_queue.pop(0) if plan_queue else int(runner.best_actions(obs[None], mask[None])[0])
                if not mask[act]:
                    plan_queue.clear()
                    act = int(runner.best_actions(obs[None], mask[None])[0])
            elif use_lookahead:
                if not plan_queue:
                    plan_queue = plan_turn_with_lookahead(
                        env, runner, num_candidates=num_candidates, horizon_turns=horizon, seed=seed * 100 + env.eng.turn
                    )
                act = plan_queue.pop(0) if plan_queue else int(runner.best_actions(obs[None], mask[None])[0])
                if not mask[act]:
                    plan_queue.clear()
                    act = int(runner.best_actions(obs[None], mask[None])[0])
            else:
                act = int(runner.best_actions(obs[None], mask[None])[0])
            obs, _, term, trunc, info = env.step(act)
            done = term or trunc

        if info["win"]:
            wins += 1
            turns_list.append(int(info["turn"]))
            hp_left_pcts.append(0.0)
        else:
            eng = env.eng
            rem = sum(e.hp + sum(e.break_bars[e.bars_broken:]) for e in eng.enemies if e.alive)
            rem += sum(e.max_hp + sum(e.break_bars) for w in eng.waves[eng.wave_idx + 1 :] for e in w)
            hp_left_pcts.append(100.0 * rem / max(1, total_enemy_hp))

    return {
        "wins": wins,
        "episodes": episodes,
        "win_rate": 100.0 * wins / max(1, episodes),
        "avg_turn": float(np.mean(turns_list)) if turns_list else 0.0,
        "avg_hp_left": float(np.mean(hp_left_pcts)),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--episodes", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=10)
    parser.add_argument("--sheba-party", action="store_true", help="Draft counter-party + CEs per boss with Sheba")
    parser.add_argument("--to-the-end", action="store_true", help="Use horizon-free rollout-to-the-end instead of 2T lookahead")
    args = parser.parse_args()

    runner = PolicyRunner("models/fgo_sim_token_v1_best.onnx")
    default_party = ["cu_chulainn", "zhuge_liang", "altria_caster", "artoria", "heracles", "mash"]
    bosses = ["lb4_arjuna_alter", "lb5_demeter", "lb6_cernunnos"] if args.to_the_end else ["camelot_gawain", "lb4_arjuna_alter", "lb5_demeter", "lb6_cernunnos"]

    t0 = time.perf_counter()
    mode_tag = "Sheba Counter-Party + CEs" if args.sheba_party else "Fixed Preset Party (No CEs)"
    search_tag = "Rollout-To-The-End (No Horizon)" if args.to_the_end else f"Lookahead({args.candidates},2T)"
    print(f"=== Laplace Part 2 Boss Probe ({args.episodes} eps/boss, {mode_tag}) ===")
    print(f"  {'Boss':<18} | {'Bare token_v1':<24} | {search_tag:<30}")
    print("  " + "-" * 78)
    for bi, b in enumerate(bosses):
        if args.sheba_party:
            party, ces = _draft_sheba_party(b, seed=100 + bi)
        else:
            party, ces = default_party, None
        r_bare = _eval_boss(b, runner, party, ce_keys=ces, episodes=args.episodes, use_lookahead=False)
        r_look = _eval_boss(
            b, runner, party, ce_keys=ces, episodes=args.episodes,
            use_lookahead=(not args.to_the_end), to_the_end=args.to_the_end, num_candidates=args.candidates,
        )
        s_bare = f"{r_bare['wins']}/{r_bare['episodes']} ({r_bare['win_rate']:4.0f}%, rem {r_bare['avg_hp_left']:4.1f}%)"
        s_look = f"{r_look['wins']}/{r_look['episodes']} ({r_look['win_rate']:4.0f}%, rem {r_look['avg_hp_left']:4.1f}%)"
        print(f"  {b:<18} | {s_bare:<24} | {s_look:<30}", flush=True)
    print(f"  Elapsed: {time.perf_counter() - t0:.1f}s")


if __name__ == "__main__":
    main()
