"""The account's servants and craft essences in a local `roster.json`. `app_account` makes it from what the app has read.

The file is what `orchestrator.py` and `deck_builder.py --roster` read. A level that is not known is left out of it, and
those programs then assume the best: natural maximum level, NP1, skills 10/10/10, append skills locked.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from collections.abc import Iterable, Sequence
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger("harness")

VERSION = 1
LIMITS = {"level": (1, 120), "np_level": (1, 5), "append2": (0, 10), "append5": (0, 10)}
SKILL_LIMITS = (1, 10)
# Names of deck_builder.load_roster, which rejects a file that uses both
OLD_KEYS = {"ce_pool": "ces"}
OLD_SERVANT_KEYS = {"append2_level": "append2", "append5_level": "append5"}
PARTY_OUTDATED = "_party_outdated"  # a servant is new or stronger since the party of the game was chosen


# -- the file ----------------------------------------------------------------------------------
def _renamed(data: dict[str, Any], names: dict[str, str], where: str) -> dict[str, Any]:
    if both := [k for k, v in names.items() if k in data and v in data]:
        raise ValueError(f'{where}: give either "{both[0]}" or "{names[both[0]]}"')
    return {names.get(k, k): v for k, v in data.items()}


def load_roster(path: str | Path) -> dict[str, Any]:
    """The roster in `path`, or an empty one if there is no such file. Rosters of deck_builder are fine too.

    Raises ValueError if the file is not a roster, so that a damaged one is not taken for empty and overwritten.
    """
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {"version": VERSION, "updated_at": "", "servants": [], "ces": []}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path}: a roster must be a JSON object")
    data = {"version": VERSION, "updated_at": "", "servants": [], "ces": []} | _renamed(data, OLD_KEYS, str(path))
    if data["version"] != VERSION:
        raise ValueError(f"{path}: roster version {data['version']!r} is not supported, only {VERSION}")
    if not isinstance(data["servants"], list) or not isinstance(data["ces"], list):
        raise ValueError(f'{path}: "servants" and "ces" must be lists')
    if not all(isinstance(ce, str) for ce in data["ces"]):
        raise ValueError(f'{path}: "ces" must list craft essence keys')
    servants = []
    for i, entry in enumerate(data["servants"], start=1):
        name = entry.get("name") if isinstance(entry, dict) else None
        if isinstance(name, bool) or not isinstance(name, (str, int)):
            raise ValueError(f'{path}: servant {i} needs a "name"')
        servants.append(_renamed(entry, OLD_SERVANT_KEYS, f"{path}: servant {i}"))
    data["servants"] = servants
    return data


def remember(path: str | Path, key: str, value: Any) -> None:
    """Something else than what the account has, so the file keeps its time. Nothing happens if there is no file."""
    path = Path(path)
    if not path.is_file() or (roster := load_roster(path)).get(key) == value:
        return
    time, before = roster["updated_at"], path.stat()
    save_roster(path, roster | {key: value}, updated_at=time)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def _is_stronger(servants: Iterable[dict[str, Any]], before: Iterable[dict[str, Any]]) -> bool:
    """Whether one of the servants is new, or has something higher than before. What is not known does not count."""
    known = {canonical_name(e["name"]): e for e in before}

    def grew(new: dict[str, Any], old: dict[str, Any]) -> bool:
        pairs = [(new[k], old[k]) for k in LIMITS if k in new and k in old]
        pairs += zip(new.get("skill_levels") or (), old.get("skill_levels") or ())
        return any(a > b for a, b in pairs)

    return any((old := known.get(canonical_name(e["name"]))) is None or grew(e, old) for e in servants)


def save_roster(path: str | Path, roster: dict[str, Any], *, updated_at: str | None = None) -> None:
    """Write the roster, creating its folder. Sets "updated_at". A reader sees the old file or the new one, never a part."""
    path = Path(path)
    if path.is_file() and _is_stronger(roster["servants"], load_roster(path)["servants"]):
        roster[PARTY_OUTDATED] = True
    now = datetime.now().isoformat(timespec="seconds")
    roster["version"], roster["updated_at"] = VERSION, now if updated_at is None else updated_at
    text = json.dumps(roster, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


# -- servants ----------------------------------------------------------------------------------
@lru_cache(maxsize=1024)
def _collection_no(spec: str | int) -> int | None:
    """The number that tells servants apart; names do not (three Medusas). None if the servant is not known."""
    from sheba.servant_lookup import SERVANT_INDEX, find_servant
    from simulator import SERVANT_POOL
    from simulator.servant_pool import _PRESETS

    try:
        servant = find_servant(spec)
    except ValueError:
        return None
    for key, preset in SERVANT_POOL.items():
        if preset == servant:
            return _PRESETS[key]["collectionNo"]
    for row in SERVANT_INDEX.search(servant.name, limit=1000):
        if (row["name"], row["class_name"]) == (servant.name, servant.class_name) and find_servant(row["id"]) == servant:
            return row["collection_no"] or None  # 0 = cannot be owned
    return None


@lru_cache(maxsize=1024)
def canonical_name(spec: str | int) -> str:
    """One spelling per servant: "koyan" -> "Koyanskaya of Light". Unknown names are returned as they are.

    Every result means the same servant to `find_servant`. Where the name alone would find somebody else, it is the
    collection number: the Rider Medusa is "23", because "Medusa" is the Saber.
    """
    from sheba.servant_lookup import find_servant

    number = _collection_no(spec)
    if number is None:
        return str(spec).strip()
    name = find_servant(number).name  # the presets spell some names differently ("Zhuge Liang", "Cu Chulainn")
    return name if _collection_no(name) == number else str(number)


def _checked(growth: dict[str, Any]) -> dict[str, Any]:
    """The known values, or ValueError if a program that reads the roster would reject one."""
    out = {}
    for key, value in growth.items():
        if value is None:
            continue
        if key == "skill_levels":
            value = list(value) if isinstance(value, (list, tuple)) else [value]
            (low, high), levels = SKILL_LIMITS, value
            if len(value) != 3:
                raise ValueError(f"skill_levels must be three levels: {value}")
        else:
            (low, high), levels = LIMITS[key], [value]
        if any(type(v) is not int or not low <= v <= high for v in levels):
            raise ValueError(f"{key} must be from {low} to {high}: {value!r}")
        out[key] = value
    return out


def upsert_servant(
    roster: dict[str, Any], name: str | int, *, level: int | None = None, np_level: int | None = None,
    skill_levels: Sequence[int] | None = None, append2: int | None = None, append5: int | None = None,
) -> dict[str, Any]:
    """Add a servant, or update the one that is there under any of its names. Returns `roster`, which is changed.

    None means "not known" and leaves the value alone. If the roster lists several copies, the first one is updated.
    Raises ValueError for levels that do not exist.
    """
    growth = _checked({"level": level, "np_level": np_level, "skill_levels": skill_levels, "append2": append2,
                       "append5": append5})
    if not str(name).strip():
        raise ValueError("a servant needs a name")
    name = canonical_name(name)
    if _collection_no(name) is None:
        log.warning("Roster: %r is not a known servant; the deck builder will not accept it", name)
    entry = next((e for e in roster["servants"] if canonical_name(e["name"]) == name), None)
    if entry is None:
        entry = {}
        roster["servants"].append(entry)
    entry["name"] = name
    if "level" in growth:
        entry.pop("level_scale", None)  # deck_builder's way to say the same
    entry.update(growth)
    return roster
