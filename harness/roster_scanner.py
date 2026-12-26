"""The account's servants and craft essences in a local `roster.json`, kept up to date from the party confirm screen.

The file is what `orchestrator.py` and `deck_builder.py --roster` read. A level that is not known is left out of it, and
those programs then assume the best: natural maximum level, NP1, skills 10/10/10, append skills locked.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import Config
    from .party_reader import PartySlotRead

log = logging.getLogger("harness")

VERSION = 1
LIMITS = {"level": (1, 120), "np_level": (1, 5), "append2": (0, 10), "append5": (0, 10)}
SKILL_LIMITS = (1, 10)
# Names of deck_builder.load_roster, which rejects a file that uses both
OLD_KEYS = {"ce_pool": "ces"}
OLD_SERVANT_KEYS = {"append2_level": "append2", "append5_level": "append5"}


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


def remember_party_limit(path: str | Path, limit: int) -> None:
    """How much a party may cost, for the next recommendation."""
    remember(path, "_party_limit", limit)


def remember(path: str | Path, key: str, value: Any) -> None:
    """Something else than what the account has, so the file keeps its time. Nothing happens if there is no file."""
    path = Path(path)
    if not path.is_file() or (roster := load_roster(path)).get(key) == value:
        return
    time, before = roster["updated_at"], path.stat()
    save_roster(path, roster | {key: value}, updated_at=time)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def save_roster(path: str | Path, roster: dict[str, Any], *, updated_at: str | None = None) -> None:
    """Write the roster, creating its folder. Sets "updated_at". A reader sees the old file or the new one, never a part."""
    path = Path(path)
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


def _merge_ces(roster: dict[str, Any], equipped: Iterable[str]) -> None:
    """The inventory has one entry per copy, so it needs as many as are equipped at the same time."""
    from simulator import CRAFT_ESSENCES

    owned = Counter(roster["ces"])
    for ce, count in Counter(ce for ce in equipped if ce).items():
        if ce not in CRAFT_ESSENCES:  # one of these would make the whole roster unusable
            log.warning("Roster: skipping the unknown craft essence %r", ce)
            continue
        roster["ces"] += [ce] * (count - owned[ce])


# -- where servants come from ------------------------------------------------------------------
def sync_from_party_read(
    roster_path: str | Path, party_names: Sequence[str], party_read_result: Sequence[PartySlotRead],
    ces: Sequence[str] | None = None, *, support_slot: int | None = None,
) -> dict[str, Any]:
    """Save what the party confirm screen shows about the own servants. Returns the new roster.

    `party_names` and `ces` (keys of CRAFT_ESSENCES, "" = none) go by slot, like the config. `support_slot` is the
    card with the SUPPORT ribbon (`party_support_slot`), whose servant and CE belong to somebody else; None means that
    nobody is borrowed, so do not pass it if the ribbon was merely not found. Cards that could not be read at all are
    left out. Raises OSError or ValueError if the roster cannot be read or written.
    """
    roster, equipped = load_roster(roster_path), []
    for read in party_read_result:
        growth = {"np_level": read.np_level, "skill_levels": read.skill_levels, "append2": read.append2,
                  "append5": read.append5}
        if read.slot == support_slot or read.slot >= len(party_names) or all(v is None for v in growth.values()):
            continue
        upsert_servant(roster, party_names[read.slot], **growth)
        if ces and read.slot < len(ces):
            equipped.append(ces[read.slot])
    _merge_ces(roster, equipped)
    save_roster(roster_path, roster)
    return roster


def bootstrap_from_config(config: Config, roster_path: str | Path) -> dict[str, Any]:
    """Start a roster from the party of a config, or add what is missing in an existing one. Returns the roster.

    The config does not say who is the support. A servant that is listed twice counts once, with the levels and the CE
    of the first slot. What the roster knows already wins, because the config may only have default levels.
    """
    roster, seen, equipped = load_roster(roster_path), set(), []
    for slot, spec in enumerate(config.party):
        name = canonical_name(spec)
        if name in seen:
            continue
        seen.add(name)
        known = next((e for e in roster["servants"] if canonical_name(e["name"]) == name), {})
        levels = {"np_level": config.np_levels, "append2": config.append2, "append5": config.append5}
        upsert_servant(roster, name, **{k: v[slot] for k, v in levels.items() if v and k not in known})
        if config.ces:
            equipped.append(config.ces[slot])
    _merge_ces(roster, equipped)
    save_roster(roster_path, roster)
    return roster


# -- command line ------------------------------------------------------------------------------
_FIELDS = {
    "level": re.compile(r"lv\.?\s*(\d+)", re.I),
    "np_level": re.compile(r"np\s*(\d+)", re.I),
    "skill_levels": re.compile(r"s\s*(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", re.I),
    "append2": re.compile(r"a2\s*=\s*(\d+)", re.I),
    "append5": re.compile(r"a5\s*=\s*(\d+)", re.I),
}


def parse_servant_spec(text: str) -> dict[str, Any]:
    """"arcueid:lv90:np2:s7/10/1:a2=0:a5=1" -> arguments of upsert_servant. Only the name is required.

    Raises ValueError for anything that is not understood.
    """
    def field(part: str) -> tuple[str, Any] | None:
        for key, pattern in _FIELDS.items():
            if m := pattern.fullmatch(part):
                numbers = [int(n) for n in m.groups()]
                return key, numbers if key == "skill_levels" else numbers[0]
        return None

    parts = [p.strip() for p in text.split(":")]
    first = next((i for i, p in enumerate(parts) if field(p)), len(parts))
    name, extra = ": ".join(parts[:first]), parts[first:]
    if not parts[0] or not name:
        raise ValueError(f"{text!r} has no servant name; write e.g. euryale:lv70:np5:s10/10/10:a2=0:a5=1")
    if first > 1 and _collection_no(name) is None:  # "Archetype: Earth" is a name, "koyan:lvl80" is not
        extra = parts[1:]
    out: dict[str, Any] = {}
    for part in extra:
        found = field(part)
        if found is None:
            raise ValueError(f"{text!r}: cannot read {part!r}; use lv90, np2, s7/10/1, a2=0 or a5=1")
        if found[0] in out:
            raise ValueError(f"{text!r}: {found[0]} is given twice")
        out[found[0]] = found[1]
    try:
        return {"name": name} | _checked(out)
    except ValueError as exc:
        raise ValueError(f"{text!r}: {exc}") from exc


def format_roster(roster: dict[str, Any]) -> str:
    """The roster as a table; "-" = not known."""
    from sheba.servant_lookup import find_servant

    rows = [("Servant", "Class", "Lv", "NP", "Skills", "Append 2", "Append 5")]
    for e in roster["servants"]:
        name, class_name = str(e["name"]), "?"
        if _collection_no(name) is not None:
            servant = find_servant(name)
            class_name = servant.class_name
            if name.isdigit():
                name = f"{servant.name} (No.{name})"
        skills = "/".join(map(str, e["skill_levels"])) if e.get("skill_levels") else "-"
        rows.append((name, class_name, *(str(e.get(k, "-")) for k in ("level", "np_level")), skills,
                     *(str(e.get(k, "-")) for k in ("append2", "append5"))))
    widths = [max(map(len, column)) for column in zip(*rows)]
    lines = ["  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip() for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    ces = ", ".join(ce if n == 1 else f"{ce} x{n}" for ce, n in Counter(roster["ces"]).items())
    return "\n".join([*lines, "", f"Servants: {len(roster['servants'])}", f"Craft essences: {ces or '-'}",
                      f"Updated: {roster['updated_at'] or '-'}"])
