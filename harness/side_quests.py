"""The battles outside the main story, for Sheba: free quests, daily quests, interludes and Rank Up Quests.

    python -m harness.side_quests    # downloads the battles that are missing, and lists the quests in side_quests.json

The app reads the name of the quest that it opens, or knows the kind and the level of a daily one. With the enemies its party
model chooses the friend and the own servants, as it does for the story. `harness.port_decks assets` makes the file for that.

Which quests there are and their names come from the Korean server, and the enemies from NA. Some chapters are in Korea first,
as was the third Ordeal Call: the enemies of those come from Japan until NA has them. Downloads stay in
`harness_cache/atlas/quests`, and what is there is not asked for again. Run `harness.missions` before, for the list of the
quests, and `harness.quest_row` after it, for the letters in their names.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import missions, quest_row

FOLDER = missions.CACHE / "quests"
REGIONS = "NA", "JP"  # the names of the skills are better known from the first
RANK_UPS = 1001  # the war that all Rank Up Quests belong to
EMBERS = re.compile(r"^종화 수집<")


@dataclass(frozen=True)
class SideQuest:
    kind: str  # Free, Interlude, RankUp, or a kind of daily quests: Embers, Training, Qp
    quest: dict[str, Any]  # as the Korean server has it, without enemies
    class_name: str | None = None  # of a training ground

    @property
    def id(self) -> int:
        return self.quest["id"]

    @property
    def level(self) -> int:
        return int(re.match(r"\d*", str(self.quest["recommendLv"]))[0] or 0)


def listed(wars: list[dict[str, Any]], now: float) -> list[SideQuest]:
    """Every quest once, those of one kind together. Of the daily ones, those that are open some day of the week."""
    every = {q["id"]: (war["id"], q) for war in wars for spot in war["spots"] for q in spot["quests"]}
    found = [SideQuest("Free", quest) for _, _, quest in missions.free_quests(wars)]
    found += [SideQuest("Interlude", q) for _, q in every.values() if q["type"] == "friendship"]
    found += [SideQuest("RankUp", q) for war, q in every.values() if war == RANK_UPS]
    # The names of the training grounds and the doors to QP are those of `missions`. That leaves out campaigns with the same enemies
    found += [SideQuest(kind, quest, class_name) for kind, class_name, _, quest in missions.daily_quests(wars, now)]
    found += [SideQuest("Embers", q) for war, q in every.values()
              if war == missions.GATE and EMBERS.match(q["name"]) and q["openedAt"] <= now < q["closedAt"]]
    return list({q.id: q for q in found}.values())


def _path(quest: int, phase: int, region: str) -> Path:
    return FOLDER / f"{quest}_{phase}{'' if region == 'NA' else '_' + region}.json.gz"


def battle(quest: int, phase: int, regions: tuple[str, ...] = REGIONS) -> dict[str, Any] | None:
    """What Atlas Academy knows about a battle in the first of these regions that has it, from the cache if it is there. `None`
    if it knows nothing."""
    for region in regions:
        path = _path(quest, phase, region)
        if not path.exists():
            data = missions.download(f"{missions.API}/nice/{region}/quest/{quest}/{phase}")
            if data is None or not any(stage["enemies"] for stage in json.loads(data).get("stages", ())):
                continue
            FOLDER.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(gzip.compress(data, mtime=0))
            part.replace(path)
        return json.loads(gzip.decompress(path.read_bytes()))
    return None


def fetch(quests: list[SideQuest]) -> dict[int, list[int]]:
    """Downloads all of their battles that are missing. The phases of each quest whose enemies are known"""
    path = missions.cached("nice_war_NA.json", f"{missions.API}/export/NA/nice_war.json", fresh=True)
    known = {q["id"]: q["phasesWithEnemies"] for war in json.loads(path.read_text(encoding="utf-8"))
             for spot in war["spots"] for q in spot["quests"]}
    todo = [(q.id, phase) for q in quests for phase in known.get(q.id, ()) if phase in q.quest["phases"]]
    missing = [(quest, phase) for quest, phase in todo if not _path(quest, phase, "NA").exists()]
    print(f"{len(todo)} battles, {len(missing)} of them to download", flush=True)
    with ThreadPoolExecutor(missions.WORKERS) as pool:
        for i, _ in enumerate(pool.map(lambda q: battle(*q, ("NA",)) and None, missing), 1):
            if i % 200 == 0:
                print(f"{i} of {len(missing)}", flush=True)
        # Whether Japan has them is only known by asking
        later = [(q.id, phase) for q in quests if not known.get(q.id) for phase in q.quest["phases"]]
        todo += [q for q, found in zip(later, pool.map(lambda q: battle(*q, ("JP",)) is not None, later)) if found]
    out: dict[int, list[int]] = {}
    for quest, phase in todo:
        out.setdefault(quest, []).append(phase)
    return out


def rows(quests: list[SideQuest], known: dict[int, list[int]]) -> list[dict[str, Any]]:
    """What is written down about those with enemies. `battles` are the phases that have some, of all `phases`."""
    return [{"id": q.id, "kind": q.kind, "name": q.quest["name"], "level": q.level} | ({"className": q.class_name} if q.class_name else {}) |
            {"phases": len(q.quest["phases"]), "battles": known[q.id]} for q in quests if known.get(q.id)]


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m harness.side_quests", description=__doc__.splitlines()[0]).parse_args(argv)
    wars = json.loads((missions.CACHE / "nice_war.json").read_text(encoding="utf-8"))
    quests = listed(wars, time.time())
    found = rows(quests, fetch(quests))
    lines = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in found)
    path = quest_row.FOLDER / quest_row.SIDE_QUESTS
    path.write_text(f"[\n{lines}\n]\n", encoding="utf-8", newline="\n")
    print(f"{path}: {len(found)} of {len(quests)} quests, {sum(len(row['battles']) for row in found)} battles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
