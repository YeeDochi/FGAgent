"""Download the main story battles from Atlas Academy, one compressed file per war, for simulator/story_db.py.

    python scripts/build_story_db.py                    # every war of WARS, about 90 MB of downloads
    python scripts/build_story_db.py --wars 100 101

Enemy data comes from NA, Korean titles from KR, matched by quest id. Wars that are already saved are skipped, so an
interrupted run can simply be started again; delete a file to download that war anew.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulator.quests import load_quest  # noqa: E402
from simulator.story_db import DEFAULT_DB_DIR, war_path  # noqa: E402

API = "https://api.atlasacademy.io/nice"
WARS = (100, *range(101, 109), *range(201, 205), *range(301, 312))
USER_AGENT = "atlas-quest-downloader/1.0"
ATTEMPTS = 3
RETRY_WAIT = 2.0  # seconds, doubled after every failure


def fetch_json(url: str, delay: float = 0.0) -> Any | None:
    """The JSON behind `url`, None if there is nothing (404). Waits `delay` seconds first."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    time.sleep(delay)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            if attempt == ATTEMPTS or error.code < 500 and error.code != 429:
                raise
        except (OSError, ValueError):  # no connection, or cut off in the middle
            if attempt == ATTEMPTS:
                raise
        time.sleep(RETRY_WAIT * 2 ** (attempt - 1))


def main_quests(war: dict) -> list[dict]:
    """The main story quests of a war, each once, in the order of their ids."""
    quests = {q["id"]: q for spot in war.get("spots", []) for q in spot.get("quests", []) if q.get("type") == "main"}
    return [quests[i] for i in sorted(quests)]


def battle_phases(quest: dict) -> tuple[list[int], list[int]]:
    """(phases that have enemy data, phases with a battle that Atlas has no enemy data for)."""
    battles = [p for p in quest.get("phases", []) if p not in quest.get("phasesNoBattle", [])]
    known = quest.get("phasesWithEnemies", battles)
    return [p for p in battles if p in known], [p for p in battles if p not in known]


def fetch_war(war_id: int, delay: float = 0.05) -> dict[str, Any] | None:
    """Everything story_db needs of one war, None if NA does not have it. Gaps are printed."""
    war = fetch_json(f"{API}/NA/war/{war_id}", delay)
    if war is None:
        return None
    korean = fetch_json(f"{API}/KR/war/{war_id}", delay)
    if korean is None:
        print(f"  war {war_id}: not on KR, saved without Korean titles")
        korean = {}
    titles = {q["id"]: q["name"] for q in main_quests(korean)}
    quests = []
    for quest in main_quests(war):
        wanted, missing = battle_phases(quest)
        phases = {}
        for phase in wanted:
            battle = fetch_json(f"{API}/NA/quest/{quest['id']}/{phase}", delay)
            if battle is None:
                missing.append(phase)
                continue
            phases[str(phase)] = battle
            try:
                load_quest(battle)
            except (KeyError, TypeError, ValueError, IndexError) as error:
                print(f"  quest {quest['id']} phase {phase}: saved, but load_quest cannot read it: {error!r}")
        if missing:
            print(f"  quest {quest['id']}: no enemy data for phase {', '.join(map(str, sorted(missing)))}")
        if phases:
            quests.append({"id": quest["id"], "name": quest["name"], "name_kr": titles.get(quest["id"]), "phases": phases})
    return {"war_id": war_id, "name": war.get("longName") or war.get("name"),
            "name_kr": korean.get("longName") or korean.get("name"), "quests": quests}


def save_war(war: dict[str, Any], path: Path) -> None:
    """Written under another name first, so that an interrupted run never leaves half a file that looks finished."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(gzip.compress(json.dumps(war, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0))
    os.replace(part, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download the main story battles of Atlas Academy")
    parser.add_argument("--wars", type=int, nargs="+", default=list(WARS), help="War ids (default: all of the main story)")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_DB_DIR, help="Where to put war_{id}.json.gz")
    parser.add_argument("--delay", type=float, default=0.05, help="Seconds to wait before every request")
    args = parser.parse_args(argv)

    failed = []
    for war_id in args.wars:
        path = war_path(war_id, args.out_dir)
        if path.exists():
            print(f"war {war_id}: already saved")
            continue
        print(f"war {war_id}: downloading ...")
        try:
            war = fetch_war(war_id, args.delay)
        except (OSError, ValueError) as error:  # the other wars may still work
            print(f"war {war_id}: failed, nothing saved: {error}")
            failed.append(war_id)
            continue
        if not war or not war["quests"]:
            print(f"war {war_id}: no battles on NA, nothing saved")
            continue
        save_war(war, path)
        print(f"war {war_id}: {sum(len(q['phases']) for q in war['quests'])} battles -> {path} "
              f"({path.stat().st_size / 1e6:.2f} MB)")
    if failed:
        print(f"Failed: {', '.join(map(str, failed))}. Run the script again to retry.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
