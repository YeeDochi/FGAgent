"""Download and trim Atlas Academy NA nice_servant.json into a compact DB for FGAgent.

Keeps only the highest-priority version of each skill/NP and the exact fields needed by
`simulator.servant_pool.parse_servant`, plus `id` and `collectionNo` for FGA lookup.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from simulator.formulas import CLASS_ATK_MOD
from simulator.servant_pool import _CARDS, parse_servant

ATLAS_NA_URL = "https://api.atlasacademy.io/export/NA/nice_servant.json"
OUT_PATH = Path("data/atlas_servants_na.json")
SKILL_CONDITIONS = ("NP_HIGHER", "STAR_HIGHER")  # when a skill may be used, one value per skill level


def _trim_func(f: dict) -> dict:
    out = {
        "funcType": f["funcType"],
        "funcTargetType": f["funcTargetType"],
        "funcTargetTeam": f["funcTargetTeam"],
        "functvals": f.get("functvals", []),
        "funcquestTvals": f.get("funcquestTvals", []),
        "traitVals": f.get("traitVals", []),
        "buffs": [
            {
                "type": b["type"],
                "ckSelfIndv": b.get("ckSelfIndv", []),
                "ckOpIndv": b.get("ckOpIndv", []),
                "script": b.get("script") or {},
                # The buff's own traits: the only place that tells burn, poison, curse and charm apart
                "vals": [{"id": t["id"], "name": t["name"]} for t in b.get("vals", [])],
            }
            for b in f.get("buffs", [])
        ],
        "svals": f.get("svals", []),
    }
    for k in ("svals2", "svals3", "svals4", "svals5", "overWriteTvalsList"):
        if k in f:
            out[k] = f[k]
    return out


def trim_servant(d: dict) -> dict:
    # Keep only highest-priority version of each skill slot (1..3)
    best_skills: dict[int, dict] = {}
    for s in d.get("skills", []):
        num = s["num"]
        if num not in best_skills or s["priority"] > best_skills[num]["priority"]:
            best_skills[num] = s
    skills = [
        {
            "num": s["num"],
            "priority": s["priority"],
            "name": s["name"],
            "coolDown": s["coolDown"],
            "script": {k: v for k, v in (s.get("script") or {}).items() if k in SKILL_CONDITIONS},
            "functions": [_trim_func(f) for f in s.get("functions", [])],
        }
        for _, s in sorted(best_skills.items())
    ]

    best_np = max(d["noblePhantasms"], key=lambda n: n["priority"])
    np_trimmed = {
        "priority": best_np["priority"],
        "name": best_np["name"],
        "card": best_np["card"],
        "npDistribution": best_np.get("npDistribution", [100]),
        "npGain": best_np["npGain"],
        "functions": [_trim_func(f) for f in best_np.get("functions", [])],
    }

    passives = [
        {"functions": [_trim_func(f) for f in p.get("functions", [])]}
        for p in d.get("classPassive", [])
    ]

    return {
        "id": d["id"],
        "collectionNo": d["collectionNo"],
        "name": d["name"],
        "className": d["className"],
        "rarity": d.get("rarity", 0),
        "attribute": d.get("attribute"),
        "traits": [{"id": t["id"], "name": t["name"]} for t in d.get("traits", [])],
        "hpMax": d["hpMax"],
        "atkMax": d["atkMax"],
        "instantDeathChance": d.get("instantDeathChance", 0),
        "cards": d["cards"],
        "hitsDistribution": d["hitsDistribution"],
        "starGen": d["starGen"],
        "starAbsorb": d["starAbsorb"],
        "skills": skills,
        "noblePhantasms": [np_trimmed],
        "classPassive": passives,
    }


def main() -> None:
    print(f"Downloading {ATLAS_NA_URL} ...")
    req = urllib.request.Request(ATLAS_NA_URL, headers={"User-Agent": "FGAgent/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    kept = []
    skipped_cnt = 0
    for d in raw:
        if (
            d.get("className") not in CLASS_ATK_MOD
            or not d.get("noblePhantasms")
            or not (_CARDS.keys() <= d.get("hitsDistribution", {}).keys())
        ):
            skipped_cnt += 1
            continue
        trimmed = trim_servant(d)
        # Validate parse_servant works cleanly
        parse_servant(trimmed, np_level=1)
        kept.append(trimmed)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(kept, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    size_mb = OUT_PATH.stat().st_size / (1024 * 1024)
    print(f"Saved {len(kept)} playable NA servants (skipped {skipped_cnt}) -> {OUT_PATH} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
