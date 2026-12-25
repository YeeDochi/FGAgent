"""Export the main story battles in the smallest form that the Android app needs: one gzipped JSON file.

Reads data/story_quests/war_*.json.gz (made by scripts/build_story_db.py) and writes into the FGA source tree:

    {"battles": [{"key": "1000011/1", "warId": 100, "krName": ..., "enName": ..., "recommendLv": 9, "ap": 8,
                  "totalPhases": 1, "hasGuestSupport": true, "hasPartyRestriction": false, "fieldTraits": [...],
                  "waves": [[{"cls": "saber", "hp": 22416, "chargeMax": 4, "breaks": [], "npAoe": true}, ...], ...]}, ...]}

- recommendLv, ap and totalPhases are null if unknown; see simulator.story_db.get_battle_meta.
- "waves" has one entry for each wave that the screen counts ("1/3"), unlike simulator.quests.load_quest, which makes extra
  waves out of enemies that do not fit on the field. Here a wave can have more than three: the first three are there from
  the start, and the others follow in this order.
- "hp" is the first HP bar, "breaks" are the ones after it. "chargeMax" is 0 for enemies without an NP.

Usage:
    python scripts/export_android_story_db.py
    python scripts/export_android_story_db.py --copy data/story_quests_android.json.gz
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator.models import Enemy  # noqa: E402
from simulator.quests import load_quest, load_quest_field  # noqa: E402
from simulator.story_db import DEFAULT_DB_DIR, get_battle, list_battles  # noqa: E402

OUT_PATH = ROOT.parent / "FGA/app/src/main/assets/ai/story_quests_android.json.gz"


def enemy_entry(e: Enemy) -> dict[str, Any]:
    return {"cls": e.class_name, "hp": e.max_hp, "chargeMax": e.charge_max, "breaks": list(e.break_bars), "npAoe": e.np_aoe}


def battle_entry(meta: dict[str, Any], battle: dict[str, Any]) -> dict[str, Any]:
    """`meta`: from list_battles, `battle`: from get_battle."""
    return {
        "key": meta["key"], "warId": meta["war_id"], "krName": meta["kr_name"], "enName": meta["en_name"],
        "recommendLv": meta["recommend_lv"], "ap": meta["ap"], "totalPhases": meta["total_phases"],
        "hasGuestSupport": meta["has_guest_support"], "hasPartyRestriction": meta["has_party_restriction"],
        "fieldTraits": list(load_quest_field(battle)),
        # One stage at a time, so that what load_quest makes of it can be put together again
        "waves": [[enemy_entry(e) for part in load_quest({"stages": [stage]}) for e in part] for stage in battle["stages"]],
    }


def build_story_db(db_dir: str | Path = DEFAULT_DB_DIR) -> dict[str, Any]:
    if not (battles := list_battles(db_dir)):
        raise FileNotFoundError(f"no story battles in {db_dir}; download them with scripts/build_story_db.py")
    return {"battles": [battle_entry(b, get_battle(b["quest_id"], b["phase"], db_dir)) for b in battles]}


def pack(data: dict[str, Any]) -> bytes:
    """The same data always gives the same file."""
    return gzip.compress(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export the main story battles for the Android app")
    parser.add_argument("--db-dir", type=Path, default=DEFAULT_DB_DIR, help="Where the war_{id}.json.gz files are")
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--copy", type=Path, help="Write the same file here too")
    args = parser.parse_args(argv)

    data = build_story_db(args.db_dir)
    packed = pack(data)
    for path in filter(None, (args.out, args.copy)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(packed)
        print(f"{path}: {len(data['battles']):,} battles of {len({b['warId'] for b in data['battles']})} wars, {len(packed):,} bytes")


if __name__ == "__main__":
    main()
