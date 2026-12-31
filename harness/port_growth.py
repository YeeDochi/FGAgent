"""Accounts with what Trismegistus sees of them and says, to check the Kotlin port in FGA against `growth.py`.

    python -m harness.port_growth android/scripts/src/test/resources/growth

Run it again after a change of `growth.py`, `trismegistus_v2.py`, one of the two models, or anything that `port_decks` names.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from . import port_decks as pd
from .growth import as_step, decide, farm_level, outlook, rate_pickups
from .materials import ASCENSIONS, STEP, ascension_cost, ascensions_done, open_skills, skill_cost
from .spirit_list import default_matcher

QUESTS = 40  # story battles besides the bosses
MEMBERS = (1, 3, 5, 8, 14, 25)  # how many servants an account has


def _servant(rng: np.random.Generator, number: int, natural: int, early: bool) -> dict[str, Any]:
    cap = natural - STEP * int(rng.integers(0, ASCENSIONS + 1))
    skills = [int(v) for v in rng.integers(1, 7 if early else 11, size=3)]
    locked = [3] if cap < natural - STEP and rng.random() < 0.5 else []
    for k in locked:
        skills[k - 1] = 1
    level = cap if rng.random() < 0.3 else int(rng.integers(1, cap + 1))
    return {"number": number, "level": level, "maxLevel": cap, "np": int(rng.integers(1, 6)), "skills": skills, "locked": locked}


def _items(rng: np.random.Generator, servants: list[dict[str, Any]], rarity: dict[int, int]) -> dict[str, int]:
    """Enough for some ascensions and skills, and not quite enough for others"""
    out: dict[str, int] = {}
    for s in servants:
        done = ascensions_done(pd.orc.NATURAL_LEVEL[rarity[s["number"]]], s["maxLevel"])
        costs = [ascension_cost(s["number"], done), *(skill_cost(s["number"], s["skills"][n - 1]) for n in open_skills(s["skills"], s["locked"]))]
        for cost in costs:
            if cost and rng.random() < 0.6:
                less = int(rng.random() < 0.3)
                for key, n in cost.items:
                    if key:
                        out[key] = max(out.get(key, 0), n - less)
    return dict(sorted((k, n) for k, n in out.items() if n))


def _pickups(rng: np.random.Generator, known: list[int]) -> list[list[int]]:
    """Some banners. The simulator does not know the last servant."""
    return [[int(n) for n in rng.choice(known, size=size, replace=False)] for size in (1, 2, 3)] + [[int(rng.choice(known)), 9999]]


def _roster(sample: dict[str, Any]) -> dict[str, Any]:
    """The same account as a file of the harness."""
    return {
        "servants": [{"name": str(s["number"]), "level": s["level"], "np_level": s["np"], "skill_levels": s["skills"],
                      "_max_level": s["maxLevel"], "_locked_skills": s["locked"]} for s in sample["servants"]],
        "ces": [pd.SIMULATED_CES[number][full] for number, full in sample["ces"]],
        "_materials": {"embers": {"5*/ALL": sample["embers"]}}, "_resources": {"qp": sample["qp"]},
        "_items": [{"key": key, "count": n} for key, n in sample["items"].items()],
        **({"_party_limit": sample["limit"]} if sample["limit"] else {})}


def samples(seed: int = 0) -> list[dict[str, Any]]:
    with pd.real_growth():
        return _samples(seed)


def _samples(seed: int) -> list[dict[str, Any]]:
    from trismegistus import trismegistus_v2 as tm

    rng, rarity = np.random.default_rng(seed), pd.orc._rarities()
    playable = {face.collection_no for face in default_matcher().faces}  # the others have no cost
    known = [n for n in sorted(rarity) if n in playable]
    keys = [(number, i == 1) for number, pair in pd.SIMULATED_CES.items() for i, key in enumerate(pair) if key and (i or key != pair[1])]
    battles = [b["key"] for war in pd.story_battles() for b in war["battles"]]
    quests = [boss["key"] for boss in pd.quests()] + [battles[int(i)] for i in rng.choice(len(battles), size=QUESTS, replace=False)]
    out = []
    with tempfile.TemporaryDirectory() as folder:
        for i, quest in enumerate(quests):
            numbers = [int(n) for n in rng.choice(known, size=MEMBERS[i % len(MEMBERS)], replace=False)]
            worn = dict(keys[int(k)] for k in rng.integers(len(keys), size=int(rng.integers(0, 8))))
            servants = [_servant(rng, n, pd.orc.NATURAL_LEVEL[rarity[n]], early=i % 2 == 0) for n in numbers]
            sample: dict[str, Any] = {
                "quest": quest, "servants": servants, "items": _items(rng, servants, rarity),
                "ces": sorted(worn.items()), "embers": int(rng.choice([0, 9, 10, 150])), "qp": int(10 ** rng.uniform(4.5, 8.5)),
                "limit": int(rng.integers(75, 114)) if rng.random() < 0.5 else None, "losses": int(rng.integers(0, 5)),
                "ap": None if rng.random() < 0.3 else int(rng.integers(0, 140)), "apples": int(rng.choice([0, 0, 3])),
                "materials": bool(rng.random() < 0.8), "pickups": _pickups(rng, known)}
            path = Path(folder) / "roster.json"
            path.write_text(json.dumps(_roster(sample)), encoding="utf-8")
            seen = outlook(path, quest, losses=sample["losses"], ap=sample["ap"], apples=sample["apples"], materials=sample["materials"])
            state = seen.state
            rated = rate_pickups(path, quest, [tuple(p) for p in sample["pickups"]])
            obs, mask = tm.encode_growth_state_v2(state)
            action = decide(obs, mask)
            step = as_step(seen, action)
            sample |= {"candidates": [int(c.servant_id) for c in state.candidates], "obs": [float(f"{v:.7g}") for v in obs],
                       "mask": [int(v) for v in mask], "action": action, "name": step.action, "servant": step.servant,
                       "farmLevel": farm_level(state), "helps": step.helps, "isAscension": step.ascend, "skill": step.skill,
                       "bestSkills": seen.skills, "classes": seen.classes,
                       "rated": [float(f"{rated.get(tuple(p), 0.0):.7g}") for p in sample["pickups"]]}
            out.append(sample)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_growth", description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    rows = samples()
    text = "[\n" + ",\n".join(json.dumps(row, separators=(",", ":")) for row in rows) + "\n]\n"
    (args.out / "growth.json").write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(rows)} accounts in {args.out}: " + ", ".join(f"{n} {name}" for name, n in sorted(
        {name: sum(r["name"] == name for r in rows) for name in {r["name"] for r in rows}}.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
