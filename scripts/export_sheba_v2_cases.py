"""Cases for the test of Sheba v2 in the app: what goes into the model by the formulas of its author, and what comes out of it.

    python scripts/export_sheba_v2_cases.py

The accounts and the enemies are those that the model has trained on (`laplace.accounts`, and the pool that
`python -m laplace.stages` makes). Nothing of the app is used, so both sides can only agree by reading the same formulas right.
Friends are as the support list shows them: only the servant and the level. See `friend_of`.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from laplace import accounts  # noqa: E402

ASSETS = ROOT / "android/app/src/main/assets/ai"
OUT = ROOT / "android/scripts/src/test/resources/ai/sheba_v2_cases.json"
POOL = ROOT / "data/chaldeas_pool/stages.json"
CASES = 20
UNKNOWN_CLASS = 15  # the bucket of all classes that the table doesn't name


def stage_row(stage: dict[str, Any], tables: dict[str, Any], limit: int) -> np.ndarray:
    hp = stage["hp"]
    all_hp = [x for wave in hp for x in wave]
    out = np.zeros(36, np.float32)
    out[:8] = (len(hp) / 3, math.log1p(sum(all_hp)) / 16, math.log1p(max(all_hp)) / 16, stage["boss"], stage["own"] / 5,
               stage["friend"], limit / 115, len(all_hp) / 9)
    for w, wave in enumerate(hp[:3]):
        out[8 + 2 * w], out[9 + 2 * w] = len(wave) / 3, math.log1p(sum(wave)) / 16
    for class_id, x, _ in stage["enemies"]:
        out[14 + tables["class_bucket"].get(str(class_id), UNKNOWN_CLASS)] += x / sum(all_hp)
    return out


def servant_row(s: dict[str, Any], tables: dict[str, Any], stage: dict[str, Any]) -> list[float]:
    t, is_friend = tables["servants"][str(s["svtId"])], s.get("supportType") == "friend"
    grown = s["lv"] / t["lvMax"]
    total = sum(x for _, x, _ in stage["enemies"])
    relation, me = tables["class_relation"], str(t["classId"])
    off = sum(relation.get(me, {}).get(str(c), 1.0) * x for c, x, _ in stage["enemies"]) / total
    dfn = sum(relation.get(str(c), {}).get(me, 1.0) * x for c, x, _ in stage["enemies"]) / total
    col, *kinds, has_np, has_pt_np = t["profile"]
    ce = tables["ces"].get(str((s.get("equip1") or {}).get("id")))
    return [is_friend, 0, 0 if is_friend else t["cost"] / 16, t["rarity"] / 5, s["lv"] / 120,
            (t["atkBase"] + (t["atkMax"] - t["atkBase"]) * grown + s["atkFou"]) / 15000,
            (t["hpBase"] + (t["hpMax"] - t["hpBase"]) * grown + s["hpFou"]) / 15000,
            s["tdLv"] / 5, *(n / 10 for n in s["skillLvs"]), s["appendLvs"][1] / 10, s["appendLvs"][4] / 10,
            *(col == c for c in range(3)), *kinds, off / 2, dfn / 2, has_np, has_pt_np, ce["profile"][0] if is_friend and ce else 0]


def ce_row(c: dict[str, Any], tables: dict[str, Any]) -> list[float]:
    t = tables["ces"][str(c["id"])]
    return [0, t["cost"] / 12, t["rarity"] / 5, c["limitBreak"], c["lv"] / 100, t["atkMax"] / 2400, t["hpMax"] / 3000, *t["profile"]]


def feeds(tables: dict[str, Any], stage: dict[str, Any], own: list[dict[str, Any]], friends: list[dict[str, Any]],
          ces: list[dict[str, Any]], codes: list[tuple[int, int]], limit: int) -> dict[str, np.ndarray]:
    everybody = own + friends
    rows = [tables["servants"][str(s["svtId"])] for s in everybody]
    worn = [tables["ces"][str(c["id"])] for c in ces]
    return {
        "stage": stage_row(stage, tables, limit),
        "svt_feats": np.array([*(servant_row(s, tables, stage) for s in everybody), [0, 1] + [0] * 22], np.float32),
        "svt_cno": np.array([*(r["cno"] % 512 for r in rows), 0], np.int64),
        "svt_cost": np.array([*(r["cost"] for r in rows[:len(own)]), *[0] * (len(friends) + 1)], np.int64),
        "svt_is_friend": np.array([False] * len(own) + [True] * len(friends) + [False]),
        "svt_is_empty": np.array([False] * len(everybody) + [True]),
        "ce_feats": np.array([*(ce_row(c, tables) for c in ces), [1] + [0] * 9], np.float32),
        "ce_cost": np.array([*(r["cost"] for r in worn), 0], np.int64),
        "ce_is_empty": np.array([False] * len(ces) + [True]),
        "mc_feats": np.array([[level / 10, *tables["mystic_codes"][str(id)], 0, 0, 0] for id, level in codes], np.float32),
        "mc_ids": np.array([id % 512 for id, _ in codes], np.int64),
        "cost_limit": np.array([limit], np.int64),
        "places": np.array([min(6, len(own) + len(friends[:1]))], np.int64),
        "friend_allowed": np.array([bool(friends)]),
    }


def friend_of(friend: dict[str, Any]) -> dict[str, Any]:
    """What the support list doesn't show is what every friend had in the training (Fous, append skills), or the least that it can
    be: Noble Phantasm 1 and no Craft Essence."""
    return {k: v for k, v in friend.items() if k != "equip1"} | {"tdLv": 1}


def one_ce_level(ces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The app only knows the level of the best copy. Of the others it is 1."""
    best: dict[int, dict[str, Any]] = {}
    for c in ces:
        if c["id"] not in best or (c["limitBreak"], c["lv"]) > (best[c["id"]]["limitBreak"], best[c["id"]]["lv"]):
            best[c["id"]] = c
    return [c if c is best[c["id"]] else c | {"lv": 1} for c in ces]


def case(rng: np.random.Generator, session: ort.InferenceSession, tables: dict[str, Any], stage: dict[str, Any]) -> dict[str, Any]:
    account = accounts.sample_account(rng)
    own = [s for s in account.servants if str(s["svtId"]) in tables["servants"]]
    friends = []
    while len(friends) < rng.integers(1, 9):
        friend = friend_of(accounts.sample_friend(rng))
        if str(friend["svtId"]) in tables["servants"]:
            friends.append(friend)
    # In the order of the app: by Craft Essence, the best copy first
    ces = sorted((c for c in one_ce_level(account.ces) if str(c["id"]) in tables["ces"]),
                 key=lambda c: (c["id"], not c["limitBreak"], -c["lv"]))
    codes = [(id, 0) for id, _ in account.mystic_codes if str(id) in tables["mystic_codes"]]
    given = feeds(tables, stage, own, friends, ces, codes, account.cost_limit)
    out = dict(zip((o.name for o in session.get_outputs()), session.run(None, given)))
    copies, full = Counter(c["id"] for c in ces), Counter(c["id"] for c in ces if c["limitBreak"])
    first = {c["id"]: c for c in reversed(ces)}
    return {
        "battle": "{}/{}".format(*stage["key"]),
        "limit": account.cost_limit,
        "servants": [{"id": s["svtId"], "number": tables["servants"][str(s["svtId"])]["cno"], "level": s["lv"], "np": s["tdLv"],
                      "skills": s["skillLvs"], "appends": s["appendLvs"], "fouHp": s["hpFou"], "fouAtk": s["atkFou"]} for s in own],
        "friends": [{"number": tables["servants"][str(s["svtId"])]["cno"], "level": s["lv"]} for s in friends],
        "craftEssences": [{"id": id, "copies": n, "full": full[id], "level": first[id]["lv"]} for id, n in copies.items()],
        "mysticCodes": [id for id, _ in codes],
        "inputs": {k: [round(float(x), 6) for x in v.ravel()] for k, v in given.items()},
        "outputs": {k: [round(float(x), 6) for x in v] for k, v in out.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pool", type=Path, default=POOL)
    pool = json.loads(parser.parse_args().pool.read_text(encoding="utf-8"))["stages"]
    tables = json.loads((ASSETS / "sheba_v2_tables.json").read_text(encoding="utf-8"))
    session = ort.InferenceSession(ASSETS / "sheba_v2.onnx")
    rng = np.random.default_rng(0)
    # The contract always has a friend, and five places for the own servants
    stages = [s for s in pool if s["kind"] == "story" and (s["places"], s["own"], s["friend"]) == (6, 5, True)]
    chosen = [stages[int(i)] for i in rng.choice(len(stages), CASES, replace=False)]
    OUT.write_text(json.dumps([case(rng, session, tables, s) for s in chosen], separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
