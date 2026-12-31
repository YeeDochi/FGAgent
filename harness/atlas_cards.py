"""Every servant and Craft Essence that parties are rated with, from the data of Atlas Academy.

    python -m harness.atlas_cards

Everybody whom Japan has, with every version of their skills and Noble Phantasms by the number of upgrades that it takes. The
account says how many a servant has, so upgrades that are not out in Korea yet do no harm, and `korea` says how many there can
be for those whose details were not read. What Korea has is from there: Mash is at an earlier part of the story than in Japan.

`harness.game_data update` downloads the files that this reads. What parties need of them goes to `harness/assets/party`.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_servant_db import _trim_func, trim_servant  # noqa: E402
from simulator import Servant  # noqa: E402
from simulator import formulas as F  # noqa: E402

CACHE = ROOT / "harness_cache" / "atlas"
FOLDER = ROOT / "harness" / "assets" / "party"
SERVANTS, CRAFT_ESSENCES, CLASSES = "servants.json.gz", "craft_essences.json.gz", "classes.json"
PLAYABLE = ("normal", "heroine")  # the others are enemies with a collection number
FULL = 4  # limit breaks
APPENDS = 100  # the first append skill has this number, the next one 101


def upgrades(versions: Iterable[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """The versions of a skill or a Noble Phantasm by the number of Rank Up quests they take. That is how many red triangles the
    game shows beside the name.

    `strengthStatus` is 0 for what has no upgrades, 1 for what can still get one and 99 for the last one. With two upgrades it
    is 2 for the first version, 1 for the next and 99 for the last. Several with the same status are forms, of which the one
    with the highest priority counts. Mash has numbers of her own, which don't say anything: only the last version that she got from
    a quest counts. The ones after it are for a costume, and only one of her skills would be from there.
    """
    line = sorted((v for v in versions), key=lambda v: v["priority"])
    line = [v for v in line if v["priority"] > 0] or line
    if quests := [i for i, v in enumerate(line) if v["condQuestId"]]:
        line = line[:quests[-1] + 1]  # only Mash has more after that
    twice = any(v["strengthStatus"] == 2 for v in line)
    counts = {2: 0, 1: 1, 99: 2} if twice else {0: 0, 1: 0, 99: 1}
    done = [counts[v["strengthStatus"]] for v in line]
    if done != sorted(done) or {v["strengthStatus"] for v in line} >= {0, 1}:
        return {0: line[-1]}
    return dict(zip(done, line))


def _lines(servant: dict[str, Any]) -> tuple[dict[int, dict[int, Any]], dict[int, Any]]:
    """(versions of each skill, versions of the Noble Phantasm)"""
    slots = sorted({s["num"] for s in servant["skills"]})
    return {n: upgrades(s for s in servant["skills"] if s["num"] == n) for n in slots}, upgrades(servant["noblePhantasms"])


def servant(japan: dict[str, Any], korea: dict[str, Any] | None) -> dict[str, Any]:
    """The last version of everything as the simulator reads it, with `skillVersions` and `npVersions` where there are more"""
    base = korea or japan
    skills, phantasms = _lines(japan)
    now = _lines(base)
    skills = {n: line | now[0].get(n, {}) for n, line in skills.items()}
    phantasms |= now[1]

    def trimmed(skill: list[dict[str, Any]], phantasm: dict[str, Any]) -> dict[str, Any]:
        return trim_servant(base | {"skills": skill, "noblePhantasms": [phantasm]})

    last = [line[max(line)] for line in skills.values()]
    best = phantasms[max(phantasms)]
    out = trimmed(last, best) | {"atkGrowth": base["atkGrowth"], "hpGrowth": base["hpGrowth"]}
    out["skillVersions"] = {str(n): {str(done): trimmed([v], best)["skills"][0] for done, v in sorted(line.items())}
                            for n, line in skills.items() if len(line) > 1}
    out["npVersions"] = {str(done): trimmed(last, v)["noblePhantasms"][0] for done, v in sorted(phantasms.items())} if len(phantasms) > 1 else {}
    appends = {a["num"] - APPENDS + 1: a["skill"]["functions"] for a in base["appendPassive"]}
    out["appends"] = {str(n): [_trim_func(f) for f in functions] for n, functions in sorted(appends.items())}
    out["isInKorea"] = korea is not None
    out["korea"] = {"skills": {str(n): max(line) for n, line in now[0].items()}, "np": max(now[1])}
    return out


def craft_essence(card: dict[str, Any]) -> dict[str, Any]:
    """Its skills without and with all limit breaks. What only works in an event is left out."""
    def functions(breaks: int) -> list[dict[str, Any]]:
        best: dict[int, dict[str, Any]] = {}
        for s in card["skills"]:
            if s["condLimitCount"] <= breaks and (s["num"] not in best or s["priority"] > best[s["num"]]["priority"]):
                best[s["num"]] = s
        return [_trim_func(f) for _, s in sorted(best.items()) for f in s["functions"] if not f["svals"][0].get("EventId")]

    # Those for a high bond only do something for one or two servants
    only = sorted({t["id"] for s in card["skills"] for t in s.get("actIndividuality") or ()})
    usual, full = functions(0), functions(FULL)
    return {"collectionNo": card["collectionNo"], "name": card["name"], "lvMax": card["lvMax"], "atk": [card["atkBase"], card["atkMax"]],
            "hp": [card["hpBase"], card["hpMax"]], "usual": usual, "full": None if full == usual else full, "only": only}


def classes(relations: dict[str, dict[str, int]], rates: dict[str, int], wanted: Iterable[str]) -> dict[str, Any]:
    """The playable classes that the simulator has no rules for, against all that it knows and each other"""
    new = sorted(set(wanted) - F.CLASS_ATK_MOD.keys())
    everybody = sorted(F.VALID_CLASSES | set(new))
    return {"attack": {c: rates[c] / 1000 for c in new},
            "affinity": {a: {d: relations[a][d] / 1000 for d in everybody if relations.get(a, {}).get(d, 1000) != 1000}
                         for a in everybody if a in relations and (a in new or any(relations[a].get(d, 1000) != 1000 for d in new))}}


def build(cache: Path = CACHE, out: Path = FOLDER) -> None:
    def load(name: str) -> Any:
        return json.loads((cache / f"{name}.json").read_text(encoding="utf-8"))

    def owned(region: str) -> dict[int, dict[str, Any]]:
        return {s["collectionNo"]: s for s in load(f"nice_servant_{region}") if s["collectionNo"] > 0 and s["type"] in PLAYABLE}

    japan, korea = owned("JP"), owned("KR")
    if missing := korea.keys() - japan.keys():
        raise SystemExit(f"Japan does not have these servants of Korea: {sorted(missing)}")
    servants = [servant(s, korea.get(n)) for n, s in sorted(japan.items())]
    essences = [craft_essence(c) for c in sorted(load("nice_equip"), key=lambda c: c["collectionNo"]) if c["collectionNo"] > 0 and c["lvMax"] > 1]
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in {SERVANTS: servants, CRAFT_ESSENCES: essences}.items():
        text = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
        (out / name).write_bytes(gzip.compress(text, mtime=0))  # the same bytes for the same data
        print(f"{name}: {len(rows)}, {(out / name).stat().st_size / 1e6:.2f} MB")
    rules = classes(load("NiceClassRelation"), load("NiceClassAttackRate"), {s["className"] for s in servants})
    (out / CLASSES).write_text(json.dumps(rules, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{CLASSES}: {', '.join(rules['attack'])}")


@dataclass(frozen=True)
class Upgrades:
    """How many Rank Up quests a servant has done for each skill, and for the Noble Phantasm"""
    skills: tuple[int, ...]
    np: int

    def with_skill(self, i: int, done: int) -> Upgrades:
        return replace(self, skills=tuple(done if n == i else k for n, k in enumerate(self.skills)))


def korea(record: dict[str, Any]) -> Upgrades:
    """As many as there are in Korea: that is what counts for somebody whose details were not read"""
    there = record["korea"]
    return Upgrades(tuple(there["skills"].get(str(s["num"]), 0) for s in record["skills"]), there["np"])


def skill_versions(record: dict[str, Any]) -> dict[int, int]:
    """How many versions there are of the skills that have more than one, by place"""
    return {i: len(record["skillVersions"][str(s["num"])]) for i, s in enumerate(record["skills"]) if str(s["num"]) in record["skillVersions"]}


def with_upgrades(record: dict[str, Any], done: Upgrades) -> dict[str, Any]:
    """What `parse_servant` takes for a servant who has done so many"""
    def version(versions: dict[str, Any] | None, count: int, usual: Any) -> Any:
        return versions[str(min(count, max(map(int, versions))))] if versions else usual

    skills = [version(record["skillVersions"].get(str(s["num"])), n, s) for s, n in zip(record["skills"], done.skills, strict=True)]
    return record | {"skills": skills, "noblePhantasms": [version(record["npVersions"], done.np, record["noblePhantasms"][0])]}


def own_class(s: Servant) -> Servant:
    """The simulator takes the beast Ereshkigal for a Tiamat, because it has only met her as an enemy."""
    if "classBeastEresh" in s.traits:
        s.class_name = "beastEresh"
    return s


@lru_cache(maxsize=None)
def load(name: str) -> Any:
    file = FOLDER / name
    return json.loads(gzip.decompress(file.read_bytes()) if file.suffix == ".gz" else file.read_bytes())


if __name__ == "__main__":
    argparse.ArgumentParser(prog="python -m harness.atlas_cards", description=__doc__.splitlines()[0]).parse_args()
    build()
