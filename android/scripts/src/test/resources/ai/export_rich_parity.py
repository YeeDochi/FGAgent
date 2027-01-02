"""Battles with the 1,611 inputs of token_v1 and what Python's onnxruntime makes of them, for Obs1611ParityTest.

Run this again after a change of the model, the simulator or the servants, with the Python environment of FGAgent:
    cd android/scripts/src/test/resources/ai
    python export_rich_parity.py ../../../../../app/src/main/assets/ai/fgo_sim_token_v1_best.onnx
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[5]))

from scripts.export_android_tables import (  # noqa: E402
    SITUATIONS, Roster, battle_state, buff_entry, marks_asked_for, number, play, rich_features, write_json,
)

model = Path(sys.argv[1]).resolve()
os.chdir(here.parents[5])  # the simulator looks for its data from there
session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])


def buffs_of(unit, asked):
    """With the turns that are left, which the 338 inputs do not look at."""
    entries = ((b, buff_entry(b, asked)) for b in unit.buffs)
    return [entry | ({"turns": b.turns} if b.turns >= 0 else {}) for b, entry in entries if entry]


def state_of(env, roster, start):
    eng = env.eng
    asked = marks_asked_for(b for u in (*eng.party, *eng.reserve, *eng.enemies) for b in u.buffs)
    state = battle_state(env, roster, start)
    for side, units in (("front", eng.party), ("reserve", eng.reserve)):
        for entry, unit in zip(state[side], units, strict=True):
            if not start:  # the app has to know by itself what is there at the start
                entry["buffs"] = buffs_of(unit, asked)
    for entry, enemy in zip(state["enemies"], eng.enemies, strict=True):
        entry |= {"buffs": buffs_of(enemy, asked), "atk": enemy.atk, "attribute": enemy.attribute or None,
                  "break_bars": list(enemy.break_bars), "bars_broken": enemy.bars_broken, "np_aoe": enemy.np_aoe,
                  "np_mult": enemy.np_mult, "max_actions": enemy.max_actions, "crit_rate": enemy.crit_rate,
                  "skill_count": len(enemy.skills)}
    later = eng.waves[eng.wave_idx + 1:]
    state["remaining_waves_hp"] = [sum(e.max_hp + sum(e.break_bars) for e in wave) for wave in later]
    state["next_wave_enemies"] = len(later[0]) if later else 0
    return state


def moment(make, wanted, roster):
    """The first one that fits, as in export_android_tables.find_case."""
    for seed in range(500):
        env = make(roster, seed)
        for step in play(env, seed):
            if wanted(env):
                return env, step
    raise RuntimeError("no battle found")


# The app works the skills out as they are against a foe without traits, so a few inputs differ. That may only turn what was nearly a
# draw. Of 29 battles on 2027-01-02 it turned three, in which the second action had 85%, 95% and 99% of the chance of the first.
CLOSE = 0.8

roster, cases = Roster(), []
for name, make, wanted in SITUATIONS:
    env, step = moment(make, wanted, roster)
    if env.eng.state != "ongoing":
        continue  # nobody asks the model any more
    obs = np.concatenate([env._get_obs(), rich_features(env)]).astype(np.float32)
    mask = env.action_masks()
    logits = session.run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None].astype(np.float32)})[0][0]
    action = int(np.argmax(logits))
    chances = np.where(mask, np.exp(logits.astype(np.float64) - logits[action]), 0)
    confidence = 1 / np.exp(logits[mask].astype(np.float64) - logits[action]).sum()
    cases.append({"name": name, "state": state_of(env, roster, start=step == 0), "obs": [number(x) for x in obs],
                  "mask": mask.tolist(), "action": action, "close": np.flatnonzero(chances >= CLOSE).tolist(),
                  "confidence": round(float(confidence), 6)})

size = write_json(here / "rich_obs_parity_cases.json",
                  {"model_sha256": hashlib.sha256(model.read_bytes()).hexdigest(), "cases": cases})
print(f"{len(cases)} battles, {len({c['action'] for c in cases})} different actions, {size:,} bytes")
