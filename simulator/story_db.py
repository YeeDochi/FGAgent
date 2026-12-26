"""Offline access to the main story battles that scripts/build_story_db.py saved, one war_{id}.json.gz per war.

A file holds {"war_id", "name", "name_kr", "quests": [{"id", "name", "name_kr", "phases": {"1": <Atlas quest phase>}}]}.
"""
from __future__ import annotations

import gzip
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any

from .models import Enemy
from .quests import load_quest, load_quest_field

DEFAULT_DB_DIR = Path(__file__).resolve().parents[1] / "data" / "story_quests"
_FILE_NAME = re.compile(r"war_(\d+)\.json\.gz")
# Quest flags that fix the party or take the choice of a support away
_PARTY_FLAGS = frozenset({"supportOnlyForceBattle", "supportOnlyBattle", "eventDeckNoSupport", "userEventDeck", "noSupportList"})


def war_path(war_id: int, db_dir: str | Path = DEFAULT_DB_DIR) -> Path:
    return Path(db_dir) / f"war_{war_id}.json.gz"


def list_wars(db_dir: str | Path = DEFAULT_DB_DIR) -> list[int]:
    """Ids of the saved wars in ascending order; empty if there is no database yet."""
    return sorted(int(m[1]) for p in Path(db_dir).glob("war_*.json.gz") if (m := _FILE_NAME.fullmatch(p.name)))


# A war takes many times its file size in memory, so only the last ones stay loaded. Their time of change is part of the
# key, so that a rebuilt file is read again.
@lru_cache(maxsize=2)
def _read_war(path: Path, mtime_ns: int) -> dict[str, Any]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _recommend_lv(text: str | int | None) -> int | None:
    """Atlas has it as text, which can also be "90+" (read as 90) or no number at all (None)."""
    number = re.match(r"\d+", str(text))
    return int(number[0]) if number else None


def _ap(battle: dict[str, Any]) -> int | None:
    """0 if the quest costs something else than AP, None if the data does not say."""
    cost = battle.get("consume")
    return cost if cost is None or battle.get("consumeType", "ap") in ("ap", "apAndItem", "apOrItem") else 0


def _has_party_restriction(battle: dict[str, Any]) -> bool:
    return bool(battle.get("restrictions") or battle.get("isNpcOnly") or _PARTY_FLAGS.intersection(battle.get("flags") or ())
                or (battle.get("extraDetail") or {}).get("singleForceSvtId"))


def _meta(war_id: int, quest: dict[str, Any], phase: int, battle: dict[str, Any]) -> dict[str, Any]:
    phases = battle.get("phases")
    return {
        "quest_id": quest["id"], "phase": phase, "key": f"{quest['id']}/{phase}", "war_id": war_id,
        "kr_name": quest["name_kr"] or "", "en_name": quest["name"] or "",
        "recommend_lv": _recommend_lv(battle.get("recommendLv")), "ap": _ap(battle),
        "total_phases": len(phases) if phases else None,
        "has_guest_support": bool(battle.get("supportServants")),
        "has_party_restriction": _has_party_restriction(battle),
    }


@lru_cache(maxsize=None)
def _read_index(path: Path, mtime_ns: int) -> tuple[dict[str, Any], ...]:
    war = _read_war(path, mtime_ns)
    return tuple(_meta(war["war_id"], q, int(phase), q["phases"][phase])
                 for q in war["quests"] for phase in sorted(q["phases"], key=int))


def _war_file(war_id: int, db_dir: str | Path) -> tuple[Path, int]:
    path = war_path(war_id, db_dir).resolve()
    return path, path.stat().st_mtime_ns


def list_battles(db_dir: str | Path = DEFAULT_DB_DIR, *, war_id: int | None = None) -> list[dict[str, Any]]:
    """What get_battle_meta tells, of every saved battle or those of one war. Without `war_id` the first call reads all
    the files."""
    return [dict(b) for war in list_wars(db_dir) if war_id is None or war == war_id for b in _read_index(*_war_file(war, db_dir))]


def _find(quest_id: int, phase: int, db_dir: str | Path) -> tuple[tuple[Path, int], dict[str, Any]]:
    """(file, metadata) of a battle."""
    if not (wars := list_wars(db_dir)):
        raise FileNotFoundError(f"no story battles in {db_dir}; download them with scripts/build_story_db.py")
    for war_id in wars:
        file = _war_file(war_id, db_dir)
        for b in _read_index(*file):
            if (b["quest_id"], b["phase"]) == (int(quest_id), int(phase)):
                return file, b
    raise KeyError(f"quest {quest_id} phase {phase} is not in {db_dir}")


def get_battle_meta(quest_id: int, phase: int, db_dir: str | Path = DEFAULT_DB_DIR) -> dict[str, Any]:
    """What there is to know about a saved battle besides its enemies. Raises the same as get_battle.

    - quest_id, phase, war_id, and key: "<quest_id>/<phase>", which load_quest takes
    - kr_name, en_name: "" if there is none
    - recommend_lv, ap, total_phases: None if unknown. total_phases also counts the phases without a battle.
    - has_guest_support: the story offers servants of its own as support
    - has_party_restriction: not every party or support is allowed. Also true where only a support of the story could be
      used (isNpcOnly), as in the first battles of Fuyuki, which offer none: no support of a friend there.
    """
    return dict(_find(quest_id, phase, db_dir)[1])


def get_battle(quest_id: int, phase: int, db_dir: str | Path = DEFAULT_DB_DIR) -> dict[str, Any]:
    """The Atlas data of a quest phase, which load_quest, load_quest_field and load_quest_rules take in place of a path.

    It is shared between calls, so do not change it. FileNotFoundError if no war is saved at all, KeyError if this battle
    is not.
    """
    file, meta = _find(quest_id, phase, db_dir)
    quest, key = meta["quest_id"], str(meta["phase"])
    return next(q["phases"][key] for q in _read_war(*file)["quests"] if q["id"] == quest and key in q["phases"])


def _plain(name: str | None) -> str:
    """A title without the differences in spaces, letter case and Unicode forms that screen reading brings along."""
    return "".join(unicodedata.normalize("NFKC", name or "").casefold().split())


def find_by_korean_name(
    kr_name: str, *, war_id: int | None = None, phase: int | None = None, db_dir: str | Path = DEFAULT_DB_DIR,
) -> list[dict[str, Any]]:
    """Every battle, as in list_battles, of the quests with this Korean title, or if there are none, with it in their title.

    A list, because quests can share a title and have several phases. Spaces do not matter. With `war_id` only that war is
    searched.
    """
    if not (wanted := _plain(kr_name)):
        return []
    battles = [(b, _plain(b["kr_name"])) for b in list_battles(db_dir, war_id=war_id)]
    found = [b for b, title in battles if title == wanted] or [b for b, title in battles if wanted in title]
    return [b for b in found if phase is None or b["phase"] == phase]


def load_battle_waves(
    quest_id: int, phase: int, db_dir: str | Path = DEFAULT_DB_DIR,
) -> tuple[list[list[Enemy]], tuple[str, ...]]:
    """(waves, field_traits) of a saved battle for BattleEngine.reset. ValueError if an enemy has an unsupported class."""
    battle = get_battle(quest_id, phase, db_dir)
    return load_quest(battle), load_quest_field(battle)
