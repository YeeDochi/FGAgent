"""What the app needs to describe a battle to Laplace v2, on top of the model's own `v2_gdn_lookup.json`.

    python scripts/export_laplace_v2_tables.py          # writes android/app/src/main/assets/ai/laplace_v2_tables.json

The model has learned from the engine Chaldeas (https://github.com/CREE1116/chaldeas), which numbers buffs as the game does. The app
knows them by the names of our simulator. So for each of these names:

    type    number of the buff type in the engine
    per     the value of the engine for a value of 1 in the app
    short   True = it is over half a turn earlier, as it ends with our own turn
    marks   the traits that such a buff usually has itself, at most four

"states" has the marks of those that only differ in them, by one of these marks. "mysticCodes" has the ids by the names that
`fgo_android_tables.json` has.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator import servant_pool as pool  # noqa: E402

ASSETS = ROOT / "android/app/src/main/assets/ai"
SERVANTS = ROOT / "data/atlas_servants_na.json"
MARKS = 4
# Atlas ids, see chaldeas/data/mysticCodes.json
MYSTIC_CODES = {"chaldea": 1, "combat_uniform": 20, "mages_association": 30, "atlas_academy": 40, "arctic": 110, "decisive_battle": 210,
                "normal_chaldea": 440}
STATES = ("buffSleep", "buffPetrify", "buffStun", "buffCharm")


def numbers() -> dict[str, int]:
    """Atlas name of a buff type -> its number, from the source of the engine"""
    text = (ROOT / "chaldeas/src/enums.rs").read_text(encoding="utf-8")
    body = text[text.index("impl BuffType"):]
    body = body[body.index("fn value"):]
    return {name: int(n) for name, n in re.findall(r"Self::(\w+) => (\d+),", body[:body.index("fn ", 10)])}


def buffs() -> Iterator[tuple[str, dict[str, Any]]]:
    """All that skills and Noble Phantasms of servants leave on somebody, with the type of the function"""
    for servant in json.loads(SERVANTS.read_text(encoding="utf-8")):
        for source in (*servant["skills"], *servant["noblePhantasms"]):
            for function in source["functions"]:
                yield from ((function["funcType"], buff) for buff in function["buffs"])


def name_of(buff: dict[str, Any]) -> tuple[str, float] | None:
    """(what the app calls it, what the value of the game is multiplied with there), as `simulator/servant_pool.py` reads it"""
    kind = buff["type"]
    if kind in pool._TRIGGERS:
        return pool._TRIGGERS[kind].name, 0
    if kind in pool._TRAIT_CHANGES:
        return pool._TRAIT_CHANGES[kind].name, 0
    if kind in pool._NP_CHANGES:
        return "NP_CHANGE", 0
    parsed = pool._parse_guard(buff) if kind in pool._GUARDS else pool._parse_plain_buff(buff)
    return parsed and (parsed[0][0].name, parsed[0][1])


def usual(marks: Counter[int], n: int) -> list[int]:
    """Those that most of `n` buffs have"""
    return [mark for mark, seen in marks.most_common(MARKS) if 2 * seen > n]


def tables() -> dict[str, Any]:
    number = numbers()
    kinds: dict[str, Counter[tuple[str, float]]] = defaultdict(Counter)
    shorts: dict[str, Counter[bool]] = defaultdict(Counter)
    marks: dict[str, Counter[int]] = defaultdict(Counter)
    states: dict[str, Counter[int]] = defaultdict(Counter)
    for function, buff in buffs():
        found = name_of(buff)
        if found is None or found[1] < 0:  # the same as another one, with the sign turned
            continue
        name, factor = found
        own = [t["id"] for t in buff["vals"]]
        kinds[name][buff["type"], factor] += 1
        shorts[name][function == "addStateShort"] += 1
        marks[name].update(own)
        if buff["type"] == "donotAct":
            for t in buff["vals"]:
                if t["name"] in STATES:
                    states[t["name"]].update(own)

    out = {}
    for name in sorted(kinds):
        (kind, factor), _ = kinds[name].most_common(1)[0]
        out[name] = {"type": number[kind], "per": round(1 / factor) if factor else 0,
                     "short": shorts[name].most_common(1)[0][0], "marks": usual(marks[name], kinds[name].total())}
    # What enemies do and hardly any servant. Nobody can count for these how they usually are
    for kind, (effect, factor) in pool._BUFFS.items():
        if factor >= 0:
            out.setdefault(effect.name, {"type": number[kind], "per": round(1 / factor) if factor else 0, "short": False, "marks": []})

    known = json.loads((ASSETS / "fgo_android_tables.json").read_text(encoding="utf-8"))["mystic_codes"]
    return {
        "buffs": out,
        "states": {name: usual(found, max(found.values())) for name, found in sorted(states.items())},
        "mysticCodes": {code["name"]: MYSTIC_CODES[key] for key, code in known.items()},
    }


if __name__ == "__main__":
    made = tables()
    file = ASSETS / "laplace_v2_tables.json"
    file.write_text(json.dumps(made, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{file}: {len(made['buffs'])} kinds of buffs, {len(made['mysticCodes'])} Mystic Codes")
