"""List what parse_servant leaves out, grouped by the reason: python -m simulator.audit [servants.json] [category numbers]

Reads data/atlas_servants_na.json by default, or a full Atlas Academy nice_servant.json. With category numbers every effect of those
categories is printed. The numbers in docs/KNOWN_GAPS.md and docs/NEXT_FIDELITY_AUDIT.md come from here.
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from pathlib import Path

from . import servant_pool as sp
from .formulas import CLASS_ATK_MOD
from .models import EffectType as E

DEFAULT_PATH = Path(__file__).parents[1] / "data" / "atlas_servants_na.json"
CATEGORIES = (
    "Resistance or immunity to one kind of debuff",
    "Field conditions and field traits",
    "Adding or removing traits",
    "Chosen or random branch",
    "Success of an earlier effect",
    "HP conditions",
    "Chance on every use of a buff",
    "Success rate of buffs or of one kind of state",
    "Targets picked by a state or by several traits",
    "Triggered effects",
    "Buffs active only with a state or against some attackers",
    "Gains that scale with units, states or other effects",
    "Special attack NPs",
    "Targets picked in another way",
    "Class advantage, class change",
    "Transformations and position changes",
    "Other",
    "Resistance or immunity to buffs",
    "Removal of a servant's own states",
)
_BY_BUFF = {k: c for c, kinds in {
    1: "fieldIndividuality subFieldIndividuality toFieldChangeField",
    2: "addIndividuality subIndividuality", 7: "upGrantstate downGrantstate",
    14: "overwriteClassRelation overwriteBattleclass",
}.items() for k in kinds.split()}
_BY_FUNCTION = {k: c for c, kinds in {
    18: "subState",
    11: "gainNpBuffIndividualSum gainNpIndividualSum gainNpTargetSum gainNpFromTargets gainHpFromTargets gainMultiplyNp",
    15: "transformServant moveState moveToLastSubmember",
}.items() for k in kinds.split()}


def categorize(f: dict) -> int:
    """Index into CATEGORIES. Conditions go first, because they have to be modelled whatever the effect itself is."""
    vals, buff = f["svals"][-1], f["buffs"][0] if f["buffs"] else {"type": "", "ckSelfIndv": [], "ckOpIndv": []}
    kind, script = buff["type"], buff.get("script") or {}
    own, other = sp._names(buff["ckSelfIndv"]), sp._names(buff["ckOpIndv"])
    active = (script.get("INDIVIDUALITIE") or {}).get("name", "")
    if f["funcquestTvals"] or active == "milleniumCastle" or any(n.startswith("field") for n in (active, *own)):
        return 1
    if not vals.keys().isdisjoint({"ActSet", "ActSelectIndex"}):
        return 3
    if vals.get("Rate", 0) < 0 or not vals.keys().isdisjoint(sp._AFTER_VALS):
        return 4
    if not script.keys().isdisjoint({"HP_LOWER", "HP_HIGHER"}) or any("HpRate" in k or k.startswith("RatioHP") for k in vals):
        return 5
    if kind in ("upTolerance", "downTolerance", "avoidState"):
        return 17 if not sp.POSITIVE_TRAITS.union({"buffPositiveEffect"}).isdisjoint(other) else 0
    if kind in _BY_BUFF:
        return _BY_BUFF[kind]
    if kind.endswith(("Function", "FunctionMainOnly")):
        return 9
    if "UseRate" in vals:
        return 6
    if f["functvals"] or f.get("overWriteTvalsList"):
        return 8
    if f["funcType"] in _BY_FUNCTION:
        return _BY_FUNCTION[f["funcType"]]
    if f["funcType"].startswith("damageNp"):
        return 12
    if f["funcTargetType"] not in {**sp._TARGETS, **sp._PASSIVE_TARGETS}:
        return 13
    if kind in (*sp._BUFFS, "upCommandall") and (active or own or other or script):
        return 10
    return 16


def _sources(data: dict) -> Iterator[tuple[str, list[dict], dict]]:
    latest = {}
    for s in sorted(data["skills"], key=lambda s: s["priority"]):
        latest[s["num"]] = s
    for num, s in sorted(latest.items()):
        yield f"S{num}", sp.at_level(s["functions"], 10), sp._TARGETS
    yield "NP", sp.merge_damage(sp.at_level(max(data["noblePhantasms"], key=lambda n: n["priority"])["functions"], 1)), sp._TARGETS
    for p in data["classPassive"]:
        yield "passive", p["functions"], sp._PASSIVE_TARGETS


def skipped_functions(data: dict) -> Iterator[tuple[str, dict]]:
    """(where, Atlas function) of everything of the servant that is not modelled."""
    for where, functions, targets in _sources(data):
        at = next((i for i, f in enumerate(functions) if where == "NP" and f["funcType"].startswith("damageNp")), None)
        before = 0
        for i, f in enumerate(functions):
            missing = []
            if i == at:
                sp.parse_special(f, missing)
                before = 0
            else:  # conditions refer to the functions before, so parse those too and see what this one adds
                start = 0 if at is None or i < at else at + 1
                sp.parse_effects([sp.BLANK] * start + functions[start:i + 1], targets, missing,
                                 star_conditions=where[0] == "S", live_conditions=True)
                missing, before = missing[before:], len(missing)
            unlinked = f["buffs"] and f["buffs"][0]["type"] in sp._NP_CHANGES and str(data["collectionNo"]) not in sp._NP_VARIANTS
            if any(" > " not in label for label in missing) or unlinked and f["funcTargetTeam"] != "enemy":
                yield where, f


def describe(f: dict) -> str:
    def names(traits: list[dict]) -> str:
        return ",".join(("-" if t.get("negative") else "") + n for t, n in zip(traits, sp._names(traits)))

    parts = [f["funcType"], f["funcTargetType"]]
    parts += [f"{k}={names(f[k])}" for k in ("functvals", "funcquestTvals", "traitVals") if f.get(k)]
    for b in f["buffs"]:
        parts += [b["type"], *(f"{k}={names(b[k])}" for k in ("ckSelfIndv", "ckOpIndv") if b[k])]
        if b.get("script"):
            parts.append(json.dumps(b["script"]))
    shown = {k: v for k, v in f["svals"][-1].items() if k not in ("Count", "HideMiss", "HideNoEffect", "ShowState", "DependFunc")}
    return " ".join([*parts, json.dumps(shown)])


def main(path: str, categories: Sequence[int] = ()) -> None:
    parsed, total, inner, cosmetic, servants = 0, 0, 0, 0, 0
    found: dict[int, list[tuple[str, str, dict]]] = defaultdict(list)
    for data in json.loads(Path(path).read_text(encoding="utf-8")):
        if data["className"] not in CLASS_ATK_MOD or not data["noblePhantasms"] or not (
                sp._CARDS.keys() <= data["hitsDistribution"].keys()):
            continue
        servants += 1
        skipped = []
        s = sp.parse_servant(data, skipped)
        np = s.noble_phantasm
        parsed += sum(e.effect_type is not E.CHECK for effects in (
            *(k.effects for k in s.skills), np.pre_effects, np.effects, s.passives) for e in effects)
        inner += sum(" > " in label for label in skipped)
        total += sum(" > " not in label for label in skipped)
        for where, f in skipped_functions(data):
            found[categorize(f)].append((f"{data['name']} ({data['collectionNo']})", where, f))
        cosmetic += sum(f["funcType"] in sp._COSMETIC_FUNCTIONS or any(
            b["type"] in sp._COSMETIC_BUFFS or b["type"] == "addIndividuality" and not b["vals"]
            and f["svals"][-1]["Value"] in sp._NO_TRAIT for b in f["buffs"])
                        for _, functions, _ in _sources(data) for f in functions
                        if f["funcTargetTeam"] != "enemy" and f is not sp.BLANK)
    if total != (listed := sum(map(len, found.values()))):
        raise AssertionError(f"parse_servant skipped {total} effects, but {listed} were found one by one")
    for c in categories:
        print(f"## {c} {CATEGORIES[c]}")
        for name, where, f in found[c]:
            print(f"{name} {where}: {describe(f)}")
    if categories:
        return
    print(f"{servants} servants: {parsed} effects read, {total} skipped ({parsed / (parsed + total):.2%}), "
          f"{len({n for rows in found.values() for n, *_ in rows})} servants with gaps")
    print(f"not counted: {inner} skipped inside triggers and alternative NPs, {cosmetic} functions without any battle effect")
    for c, rows in sorted(found.items(), key=lambda item: -len(item[1])):
        kinds = Counter(" ".join([f["funcType"], *(b["type"] for b in f["buffs"])]) for *_, f in rows)
        print(f"{c:3} {len(rows):4} effects {len({n for n, *_ in rows}):4} servants  {CATEGORIES[c]}: "
              + ", ".join(f"{k} x{n}" for k, n in kinds.most_common(6)))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    file = args.pop(0) if args and not args[0].isdigit() else str(DEFAULT_PATH)
    main(file, [int(c) for c in args])
