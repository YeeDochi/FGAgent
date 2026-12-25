"""Build data/servant_rankup_mats.json: growth materials, and skills and NPs as they are before Rank Up Quests and Interludes.

    python scripts/fetch_rankup_and_mats.py [nice_servant.json]

Downloads the Atlas Academy NA export unless a file is given. Covers the servants of data/atlas_servants_na.json, which holds
the strengthened versions. The simulator itself never goes online.

Layout: {"items": {item id: name}, "servants": {collectionNo: {
    "name", "ascension_materials": {"0".."3": {"qp", "items": [{"id", "name", "amount"}]}}, "skill_materials": {"1".."9": ...},
    "un_strengthened_skills": {skill slot: skill}, "un_strengthened_np": NP or null, "un_strengthened_np_variants": [NP]}}}
Skills and NPs have the fields of data/atlas_servants_na.json plus "has_rankup", "base_name", "strengthened_name" and
"quest_id". Only the first and the last version are kept: Emiya's "Projection A", between two upgrades, is not in here.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.build_servant_db import ATLAS_NA_URL, trim_servant  # noqa: E402
from simulator.fetch_np_variants import variants  # noqa: E402

DB_PATH = ROOT / "data" / "atlas_servants_na.json"
OUT_PATH = ROOT / "data" / "servant_rankup_mats.json"
HIDDEN_NAME = "???"  # NP names before the story reveals them. Next to the named copy they are no version of their own.


def trim_materials(stages: dict, items: dict[int, str]) -> dict[str, dict]:
    """Costs per stage. Adds the names of the items to `items`."""
    out = {}
    for stage, cost in sorted(stages.items(), key=lambda s: int(s[0])):
        found = [{"id": i["item"]["id"], "name": i["item"]["name"], "amount": i["amount"]} for i in cost["items"]]
        items.update((i["id"], i["name"]) for i in found)
        out[stage] = {"qp": cost["qp"], "items": found}
    return out


def rankup(versions: list[dict], best_priority: int, trim) -> tuple[dict, dict] | None:
    """(first version as Atlas has it, its trimmed form) of a skill slot or NP, None if no quest strengthens it.

    `best_priority`: of the version in the servant DB. Not counted as strengthened: forms that come with an ascension
    (Mélusine), NPs a skill switches to (priority 0) and quests that only reveal a name.
    """
    line = sorted((v for v in versions if 0 < v["priority"] <= best_priority), key=lambda v: v["priority"])
    named = [v for v in line if v["name"] != HIDDEN_NAME] or line
    if len(named) < 2 or not any(v["condQuestId"] for v in named[1:]):
        return None
    base, best = named[0], named[-1]

    def content(version: dict) -> dict:
        return {k: v for k, v in trim(version).items() if k not in ("name", "priority")}

    if content(base) == content(best) and base["name"] == best["name"]:
        return None
    # A copy with the same effects can come first, under a hidden name: its quest is the one that strengthens
    first_best = next(v for v in line if v is best or v is not base and content(v) == content(best) and v["condQuestId"])
    extra = {"has_rankup": True, "base_name": base["name"], "strengthened_name": best["name"]}
    if first_best["condQuestId"]:
        extra["quest_id"] = first_best["condQuestId"]
    return base, trim(base) | extra


def extract(raw: dict, record: dict, items: dict[int, str]) -> dict:
    """The entry of one servant. `raw`: from the Atlas export, `record`: the same servant in the servant DB."""
    def trim_skill(skill: dict) -> dict:
        return trim_servant(raw | {"skills": [skill]})["skills"][0]

    def trim_np(np: dict) -> dict:
        return trim_servant(raw | {"noblePhantasms": [np]})["noblePhantasms"][0]

    skills = {}
    for best in record["skills"]:
        versions = [s for s in raw["skills"] if s["num"] == best["num"]]
        if found := rankup(versions, best["priority"], trim_skill):
            skills[str(best["num"])] = found[1]
    out = {
        "name": record["name"],
        "ascension_materials": trim_materials(raw["ascensionMaterials"], items),
        "skill_materials": trim_materials(raw["skillMaterials"], items),
        "un_strengthened_skills": skills, "un_strengthened_np": None,
    }
    if found := rankup(raw["noblePhantasms"], record["noblePhantasms"][0]["priority"], trim_np):
        base, out["un_strengthened_np"] = found
        early = [n for n in raw["noblePhantasms"] if n is base or n["priority"] < base["priority"]]
        if switched := variants({"noblePhantasms": early}):  # Emiya: the Arts version gets stronger with the same quest
            out["un_strengthened_np_variants"] = [trim_np(n) for n in switched]
    return out


def build(raw: list[dict], records: list[dict]) -> dict:
    by_id = {d["id"]: d for d in raw}
    items: dict[int, str] = {}
    servants = {}
    for record in sorted(records, key=lambda r: r["collectionNo"]):
        # Number 0 are forms that servants turn into during a battle (Hyde, Aoko): nobody owns or raises those
        if record["collectionNo"] > 0:
            if record["id"] not in by_id:
                raise ValueError(f"{record['name']} ({record['id']}) is not in the Atlas export")
            servants[str(record["collectionNo"])] = extract(by_id[record["id"]], record, items)
    return {"items": {str(i): items[i] for i in sorted(items)}, "servants": servants}


def main(argv: list[str]) -> None:
    if argv:
        raw = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    else:
        print(f"Downloading {ATLAS_NA_URL} ...")
        request = urllib.request.Request(ATLAS_NA_URL, headers={"User-Agent": "FGAgent/1.0"})
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = json.loads(response.read().decode("utf-8"))
    table = build(raw, json.loads(DB_PATH.read_text(encoding="utf-8")))
    OUT_PATH.write_text(json.dumps(table, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    found = table["servants"].values()
    print(f"Saved {len(found)} servants, {len(table['items'])} items -> {OUT_PATH.name} ({OUT_PATH.stat().st_size / 2**20:.2f} MB)")
    print(f"  with ascension / skill materials: {sum(bool(s['ascension_materials']) for s in found)} / "
          f"{sum(bool(s['skill_materials']) for s in found)}")
    print(f"  with skill upgrades: {sum(bool(s['un_strengthened_skills']) for s in found)} "
          f"({sum(len(s['un_strengthened_skills']) for s in found)} slots), with an NP upgrade: "
          f"{sum(bool(s['un_strengthened_np']) for s in found)}, with either: "
          f"{sum(bool(s['un_strengthened_skills'] or s['un_strengthened_np']) for s in found)}")


if __name__ == "__main__":
    main(sys.argv[1:])
