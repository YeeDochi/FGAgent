"""Battles of the engine Chaldeas as the app sees them, and what Laplace v2 gets and answers there.

    python scripts/export_laplace_v2_cases.py          # writes android/scripts/src/test/resources/ai/laplace_v2_cases.json
    python scripts/export_laplace_v2_cases.py --play 200   # how many battles it wins with what the app can see

It needs the engine and its pool of quests (`python -m laplace.stages`). `seen` leaves out what the app can't know, so the numbers of
the test are those that the app has to come to by itself.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import chaldeas as ce  # noqa: E402
from laplace import accounts  # noqa: E402
from laplace.battles import Battles, Sampler  # noqa: E402
from laplace.stages import Pool  # noqa: E402

ASSETS = ROOT / "android/app/src/main/assets/ai"
OUT = ROOT / "android/scripts/src/test/resources/ai/laplace_v2_cases.json"
MODEL = ASSETS / "laplace_v2_gdn.onnx"
LOOKUP = json.loads((ASSETS / "v2_gdn_lookup.json").read_text(encoding="utf-8"))
TABLES = json.loads((ASSETS / "laplace_v2_tables.json").read_text(encoding="utf-8"))
APP = json.loads((ASSETS / "fgo_android_tables.json").read_text(encoding="utf-8"))
CARDS = {"ARTS": 1, "BUSTER": 2, "QUICK": 3}
# Servant -> the card of its Noble Phantasm, and whether it hits all enemies. The app doesn't know those that change with the looks
KNOWN = {s["id"]: (CARDS[s["nps"][0]["card"].upper()], "0" in s["nps"][0]["features"]) for s in APP["servants"] if s["no"] > 0}

LEFT_OUT = {"svt", "uid", "skill", "np_id", "buffs", "limit", "cards", "class", "attribute"}
UNIT = [name for name, _ in ce._UNIT_FIELDS if name not in LEFT_OUT]
GLOBAL = [name for name, _ in ce._GLOBAL_FIELDS if name not in ("master_skill", "finished", "won")]
# What the app can't see. The skills of an enemy count as well
UNSEEN = {"ally_target", "master_level", "turn_limit", "survive_turn", "enemies_to_end", "ends_otherwise"}
UNSEEN_OF_ENEMY = {"rarity", "np_card", "np_level", "skill_cooldown", "skill_ready", "skill_level", "key", "breaks_to_end", "hp_to_end"}
BUFFS, MARKS = 16, 4
# Engine number of a buff -> what the app calls it, where only one name has it
NAMES: dict[int, list[str]] = {}
for _name, _about in TABLES["buffs"].items():
    NAMES.setdefault(_about["type"], []).append(_name)


def small(x: Any) -> np.ndarray:
    x = np.asarray(x, np.float64)
    return (np.sign(x) * np.log1p(np.abs(x)) / 8).astype(np.float32)


def buffs_of(unit: np.ndarray) -> list[dict[str, Any]]:
    """Newest first, only those that the app has a name for"""
    out = []
    for buff in unit["buffs"]:
        names = NAMES.get(int(buff["type"]), [])
        if int(buff["type"]) and len(names) == 1:
            about = TABLES["buffs"][names[0]]
            turns = int(buff["turns"])
            out.append({"name": names[0], "value": int(buff["value"]) / about["per"] if about["per"] else 0.0,
                        "turns": -1.0 if turns < 0 else (turns + about["short"]) / 2, "times": None if buff["count"] < 0 else int(buff["count"])})
    return out


def rows(unit: np.ndarray) -> list[int]:
    svt = LOOKUP["servants"].get(str(int(unit["svt"])))
    if svt is None:
        return [0] * 4
    skills = [0 if lv == 0 else (svt["sk1"] if lv - 1 < 10 - lv else svt["sk10"])[i] for i, lv in enumerate(unit["skill_level"].tolist())]
    return [*skills, svt["np1"] if unit["np_level"] - 1 < 5 - unit["np_level"] else svt["np5"]]


def seen(obs: np.ndarray, later: np.ndarray) -> dict[str, np.ndarray]:
    """The inputs of the model for one battle, as far as the app can know them"""
    v = ce.view(obs[None])[0]
    crit = v["hand"]["crit"].astype(int)
    glob = {name: v[name] * (name not in UNSEEN) for name in GLOBAL} | {"stars": crit.sum() * 100}
    ahead = np.zeros((later.shape[0] * later.shape[1],), v["enemies"].dtype)
    ahead.view(np.int32).reshape(len(ahead), -1)[:, :later.shape[-1]] = later.reshape(len(ahead), -1)
    units = [*((u, False) for u in v["allies"]), *((u, True) for u in v["enemies"]), *((u, False) for u in v["bench"]), *((u, True) for u in ahead)]
    x = {
        "global": np.concatenate([small(glob[name]).reshape(-1) for name in GLOBAL]),
        "unit_numbers": np.zeros((24, 33), np.float32), "unit_class": np.zeros(24, np.int32), "unit_attribute": np.zeros(24, np.int32),
        "unit_exists": np.zeros(24, bool), "unit_effects": np.zeros((24, 4), np.int32),
        "buffs": np.zeros((12, BUFFS), np.int32), "buff_amount": np.zeros((12, BUFFS, 3), np.float32), "buff_marks": np.zeros((12, BUFFS, MARKS), np.int32),
        "who": np.zeros(6, np.int32), "master": np.zeros(3, np.int32),
        "owner": v["hand"]["servant"].clip(0, 2).astype(np.int32), "color": v["hand"]["type"].astype(np.int32),
        "np_color": v["allies"]["np_card"].astype(np.int32),
        "card": np.stack([crit / 100, v["hand"]["playable"]], -1).astype(np.float32), "codes": np.zeros((5, 2), np.int32),
    }
    for n, (u, is_enemy) in enumerate(units):
        if not u["exists"]:
            continue
        found = buffs_of(u) if n < 12 else []
        # The numbers count what the app knows of
        about = {name: u[name] * (not is_enemy or name not in UNSEEN_OF_ENEMY) for name in UNIT}
        about["buff_count"] = len(found)
        about |= {field: sum(b["name"] == name for b in found) for field, name in (("guts", "GUTS"), ("invincible", "INVULN"), ("evade", "EVADE"))}
        x["unit_numbers"][n] = np.concatenate([small(about[name]).reshape(-1) for name in UNIT])
        x["unit_class"][n], x["unit_attribute"][n], x["unit_exists"][n] = u["class"], u["attribute"], True
        if not is_enemy:
            x["unit_effects"][n] = rows(u)
            x["who"][n if n < 3 else n - 6] = LOOKUP["servants"].get(str(int(u["svt"])), {"cno": 0})["cno"]
        for i, b in enumerate(found[:BUFFS]):
            kind = TABLES["buffs"][b["name"]]
            x["buffs"][n, i] = kind["type"]
            x["buff_amount"][n, i] = small([0 if is_enemy else b["value"] * kind["per"], 2 * b["turns"] - kind["short"], -1 if b["times"] is None else b["times"]])
            x["buff_marks"][n, i, :len(kind["marks"])] = kind["marks"]
    return x


def battle(obs: np.ndarray, later: np.ndarray, code: int) -> dict[str, Any]:
    """The same as the app has it"""
    v = ce.view(obs[None])[0]

    def ally(u: np.ndarray) -> dict[str, Any] | None:
        return {"id": int(u["svt"]), "level": int(u["level"]), "hp": int(u["hp"]), "max_hp": int(u["max_hp"]), "atk": int(u["atk"]), "np": int(u["np"]) / 100,
                "cooldowns": [99 if c < 0 else c for c in u["skill_cooldown"].tolist()], "skill_levels": [max(n, 1) for n in u["skill_level"].tolist()],
                "np_level": int(u["np_level"]), "buffs": buffs_of(u)} if u["exists"] else None

    def enemy(u: np.ndarray, buffs: bool = True) -> dict[str, Any] | None:
        return {"class": int(u["class"]), "attribute": int(u["attribute"]), "level": int(u["level"]), "hp": int(u["hp"]), "max_hp": int(u["max_hp"]),
                "atk": int(u["atk"]), "charge": int(u["charge"]), "max_charge": int(u["max_charge"]), "np_all": bool(u["np_all"]),
                "breaks": int(u["breaks"]), "crit": int(u["crit_rate"]) / 1000, "buffs": buffs_of(u) if buffs else []} if u["exists"] else None

    ahead = np.zeros(later.shape[:2], v["enemies"].dtype)
    ahead.view(np.int32).reshape(*later.shape[:2], -1)[..., :later.shape[-1]] = later
    waves = int(v["waves"] - v["wave"])
    return {
        "wave": int(v["wave"]), "wave_turn": int(v["turn"]), "turn": int(v["total_turn"]), "target": int(v["enemy_target"]),
        "enemies_left": int(v["enemy_bench"] + (v["enemies"]["exists"] > 0).sum()), "first_skill": bool(v["first_skill"]),
        "spells": int(v["spells"]), "cards_left": int(v["cards_left"]), "mystic_code": code,
        "master_cooldowns": v["master_cooldown"].tolist(), "master_ready": v["master_ready"].tolist(),
        "front": [ally(u) for u in v["allies"]], "reserve": [a for u in v["bench"] if (a := ally(u))], "enemies": [enemy(u) for u in v["enemies"]],
        "later": [[enemy(u, buffs=False) for u in ahead[w][:3]] if w < len(ahead) else [] for w in range(waves)],
        "hand": [{"slot": int(h["servant"]), "card": int(h["type"]), "stars": int(h["crit"]) // 10} for h in v["hand"]],
    }


class Player:
    def __init__(self) -> None:
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self.net = ort.InferenceSession(str(MODEL), options, providers=["CPUExecutionProvider"])

    def __call__(self, x: dict[str, np.ndarray], memory: np.ndarray) -> tuple[np.ndarray, float, np.ndarray]:
        logits, value, after = self.net.run(None, {k: a[None] for k, a in x.items()} | {"state_in": memory})
        return logits[0], float(value[0, 0]), after


def can_compare(obs: np.ndarray, x: dict[str, np.ndarray]) -> bool:
    """Without what the app is known not to follow: other classes, servants that it doesn't have, and skills that ask for more than a
    cooldown of 0. A card that nobody can play belongs to somebody who can't act."""
    v = ce.view(obs[None])[0]
    own = [u for side in ("allies", "bench") for u in v[side] if u["exists"]]
    acts = all(((u["skill_cooldown"] == 0) & bool(u["can_act"]) == (u["skill_ready"] > 0)).all() and u["can_swap"] for u in own)
    ready = all((u["np"] >= 10000 and u["can_act"]) == bool(u["np_ready"]) for u in own)
    foes = all(bool(u["max_charge"] and u["charge"] >= u["max_charge"] and u["can_act"]) == bool(u["np_ready"]) for u in v["enemies"] if u["exists"])
    cards = all(h["servant"] >= 0 and bool(h["playable"]) == bool(v["allies"][h["servant"]]["can_act"]) for h in v["hand"])
    return bool(acts and ready and foes and cards and all(KNOWN.get(int(u["svt"])) == (u["np_card"], bool(u["np_all"])) for u in own)
                and not v["enemies"]["exists"][3:].any() and not x["unit_exists"][[15, 16, 17, 21, 22, 23]].any()
                and set(x["unit_class"].tolist()) <= {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 23, 25, 28, 33})


def cases(n: int, seed: int = 11) -> dict[str, Any]:
    """The first steps of `n` battles, so that the memory counts too"""
    pool, player, out, tried = Pool.load(), Player(), [], 0
    env = Battles(Sampler(pool), 24, seed=seed, threads=2)
    memory = [np.zeros((1, 4, 32, 32), np.float32) for _ in range(len(env))]
    steps: list[list[dict[str, Any]] | None] = [[] for _ in range(len(env))]
    while len(out) < n and (tried := tried + 1) < 200:
        actions = np.zeros(len(env), np.int64)
        for i in range(len(env)):
            x = seen(env.obs[i], env.later[i])
            code = env.starts[i].mystic_code[0]
            row = LOOKUP["mystic_codes"].get(str(code))
            x["master"] = np.array(row if row and code in TABLES["mysticCodes"].values() else [0] * 3, np.int32)
            logits, win, memory[i] = player(x, memory[i])
            legal = np.where(env.mask[i] > 0, logits, -np.inf)
            actions[i] = int(legal.argmax())
            if steps[i] is not None:
                if code not in TABLES["mysticCodes"].values() or not can_compare(env.obs[i], x):
                    steps[i] = None
                else:
                    steps[i].append({"state": battle(env.obs[i], env.later[i], code), "action": int(actions[i]), "win": round(win, 4),
                                     "legal": np.flatnonzero(env.mask[i]).tolist(),
                                     "inputs": {k: np.round(a.astype(np.float64).reshape(-1), 5).tolist() for k, a in x.items() if k != "codes"}})
                    if len(steps[i]) == 6:
                        out.append(steps[i])
                        steps[i] = None
        ends = env.step(actions)
        for end in ends:
            memory[end.index] = np.zeros((1, 4, 32, 32), np.float32)
            steps[end.index] = []
    return {"model": hashlib.sha256(MODEL.read_bytes()).hexdigest(), "battles": out[:n]}


def play(n: int, seed: int = 5) -> None:
    pool, player = Pool.load(), Player()
    env = Battles(Sampler(pool, held_out=True), 32, seed=seed, threads=2)
    memory = [np.zeros((1, 4, 32, 32), np.float32) for _ in range(len(env))]
    ends: list[Any] = []
    while len(ends) < n:
        actions = np.zeros(len(env), np.int64)
        for i in range(len(env)):
            x = seen(env.obs[i], env.later[i])
            x["master"] = np.array(LOOKUP["mystic_codes"].get(str(env.starts[i].mystic_code[0]), [0] * 3), np.int32)
            logits, _, memory[i] = player(x, memory[i])
            actions[i] = int(np.where(env.mask[i] > 0, logits, -np.inf).argmax())
        for end in env.step(actions):
            memory[end.index] = np.zeros((1, 4, 32, 32), np.float32)
            ends.append(end)
    won = np.array([e.won for e in ends])
    print(f"{len(ends)} battles with parties of a simple rule or by chance: {won.mean():.1%} won, {np.mean([e.turns for e in ends if e.won]):.1f} turns")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--play", type=int, default=0)
    args = parser.parse_args()
    if args.play:
        play(args.play)
    else:
        made = cases(6)
        OUT.write_text(json.dumps(made, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
        print(f"{OUT}: {len(made['battles'])} battles with {sum(map(len, made['battles']))} questions, {OUT.stat().st_size // 1024} KB")
