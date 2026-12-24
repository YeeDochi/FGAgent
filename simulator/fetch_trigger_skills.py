"""Build data/trigger_skills.json: the skills that triggered buffs ("attackAfterFunction", "delayFunction", ...) run.

    python -m simulator.fetch_trigger_skills <nice_servant.json> [more files]

Servant data only holds the id and level of such a skill, so its functions are looked up in the Atlas Academy API.
Only needed when servants are added; the simulator itself never goes online.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

API = "https://api.atlasacademy.io/nice/{region}/skill/{id}"
# Altria (Saber)'s 10% NP on Buster attacks: tests/test_simulator.py still pins her preset without it.
HELD_BACK = {970928}
OUT_PATH = Path(__file__).with_name("data") / "trigger_skills.json"


def _functions(node: dict | list) -> Iterator[dict]:
    """Every skill / NP function anywhere in Atlas data."""
    if isinstance(node, dict):
        if "funcType" in node:
            yield node
            return
        node = list(node.values())
    for child in node:
        if isinstance(child, (dict, list)):
            yield from _functions(child)


def referenced(data: dict | list) -> set[int]:
    """Ids of the skills run by the triggered buffs in `data`."""
    return {v["Value"] for f in _functions(data) for b in f["buffs"] if "Function" in b["type"]
            for key in ("svals", "svals2", "svals3", "svals4", "svals5") for v in f.get(key, ()) if v.get("Value")}


def _fetch(skill_id: int) -> dict | None:
    for region in ("NA", "JP"):  # JP has everything, NA has English names
        request = urllib.request.Request(API.format(region=region, id=skill_id), headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
    return None


def _trim(function: dict) -> dict:
    out = {k: function.get(k, []) for k in ("funcType", "funcTargetType", "funcTargetTeam", "functvals",
                                            "funcquestTvals", "traitVals")}
    out["buffs"] = [{"type": b["type"], "ckSelfIndv": b["ckSelfIndv"], "ckOpIndv": b["ckOpIndv"],
                     "script": b.get("script") or {}, "vals": b["vals"]} for b in function["buffs"]]
    levels = function["svals"]
    out["svals"] = levels[:1] if all(v == levels[0] for v in levels) else levels
    if function.get("overWriteTvalsList"):
        out["overWriteTvalsList"] = function["overWriteTvalsList"]
    return out


def main(paths: list[str]) -> None:
    table: dict[int, dict] = {}
    todo = set().union(*(referenced(json.loads(Path(p).read_text(encoding="utf-8"))) for p in paths)) - HELD_BACK
    while todo:
        ids = sorted(todo)
        with ThreadPoolExecutor(8) as pool:
            found = dict(zip(ids, pool.map(_fetch, ids)))
        if missing := [i for i, s in found.items() if s is None]:
            print(f"not in Atlas: {missing}")
        table |= {i: {"name": s["name"], "functions": [_trim(f) for f in s["functions"]]} for i, s in found.items() if s}
        todo = referenced(list(table.values())) - table.keys() - set(missing)  # triggered skills can trigger more
    lines = ",\n".join(f'"{i}": {json.dumps(table[i], ensure_ascii=False, separators=(",", ":"))}' for i in sorted(table))
    OUT_PATH.write_text("{\n" + lines + "\n}\n", encoding="utf-8", newline="\n")
    print(f"saved {len(table)} skills -> {OUT_PATH} ({OUT_PATH.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1:])
