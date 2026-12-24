"""Turns scans of the Spirit Origin List into a roster.

`collect` puts the pages of one scan together and refuses it if anything is missing or was read in two ways.
`merge_into_roster` writes what the scans say into a roster of `roster_scanner`: one of the Spirit Origin List sorted by
level, one sorted by NP level, and those of the lists to enhance skills and append skills.

The keys with an underscore are for the harness. `deck_builder` and `orchestrator` skip them, so they can hold what those
programs do not know: materials, and servants that are not in their data, one of which would make the roster unusable.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from .roster_scanner import canonical_name, upsert_servant
from .spirit_list import SPIRIT_LIST, Layout, Tile

Cards = dict[int, Tile]  # place in the list, from 0, -> card


class ScanError(RuntimeError):
    """The scan cannot be trusted. Nothing should be saved."""


def _agreed(tiles: list[Tile]) -> Tile | None:
    """One card from all its readings, or None if two of them contradict each other. What one page left open, e.g.
    because an animation covered it, comes from another."""
    known = {name: {value for t in tiles if (value := getattr(t, name))}
             for name in ("metal", "level", "max_level", "skill_levels", "class_name")}
    who = {(t.face.collection_no, t.face.name, t.material) for t in tiles if t.face}
    if len(who) > 1 or any(len(values) > 1 for values in known.values()):
        return None
    best = next((t for t in tiles if t.face), tiles[0])
    return replace(best, **{name: values.pop() for name, values in known.items() if values})


def _describe(place: int, t: Tile, columns: int) -> str:
    who = t.face.name if t.face else f"not certain ({t.runner_up})"
    return f"row {place // columns + 1}, column {place % columns + 1}: {who}, {t.level}/{t.max_level}"


def collect(pages: Iterable[tuple[int, list[Tile]]], total: int | None = None, *, servants_only: bool = False,
            layout: Layout = SPIRIT_LIST) -> Cards:
    """The cards of the whole list from (first row, tiles) of every page.

    `total` is the number of cards that the game shows. `servants_only` is for a scan that stops after the last servant:
    the materials behind it may be unreadable. Raises ScanError.
    """
    seen: dict[int, list[Tile]] = defaultdict(list)
    columns = layout.columns
    for first_row, tiles in pages:
        for t in tiles:
            seen[(first_row + t.row) * columns + t.column].append(t)
    if not seen:
        raise ScanError("The scan is empty")
    cards = {place: _agreed(tiles) for place, tiles in sorted(seen.items())}
    if problems := [_describe(place, seen[place][0], columns) for place, card in cards.items() if card is None]:
        raise ScanError(f"{len(problems)} cards were read in two ways, e.g. {problems[0]}")
    if missing := [p for p in range(max(cards)) if p not in cards]:
        raise ScanError(f"{len(missing)} cards were not seen, the first in row {missing[0] // columns + 1}")
    if servants_only:
        cards = {place: t for place, t in cards.items() if t.face and not t.material}
    elif total is not None and len(cards) != total:
        raise ScanError(f"{len(cards)} cards were seen, but the game says {total}")
    unclear = [_describe(place, t, columns) for place, t in cards.items()
               if t.face is None or t.level is None or layout.skills and t.skill_levels is None
               or t.material in ("ember", "fou") and not t.class_name]
    if unclear:
        raise ScanError(f"{len(unclear)} cards are not certain, e.g. {unclear[0]}")
    return cards


def _growth(t: Tile) -> tuple[int, int]:
    return t.level, t.max_level


def _best_skills(tiles: list[Tile]) -> tuple[int, ...]:
    return max(tiles, key=lambda t: (*_growth(t), t.skill_levels)).skill_levels


def servants_of(cards: Cards) -> dict[int, list[Tile]]:
    """Collection number -> its cards, in the order of the list."""
    out: dict[int, list[Tile]] = defaultdict(list)
    for tile in cards.values():
        if not tile.material:
            out[tile.face.collection_no].append(tile)
    return dict(out)


def count_materials(cards: Cards) -> dict[str, dict[str, int]]:
    """{"embers": {"5*/ALL": 131}, "fous": {"<name>/ALL": 36}, "np_up": {"<collection number>": 4}}"""
    out = {"embers": Counter(), "fous": Counter(), "np_up": Counter()}
    for t in cards.values():
        if t.material == "ember":
            out["embers"][f"{t.face.rarity}*/{t.class_name}"] += 1
        elif t.material == "fou":
            out["fous"][f"{t.face.name}/{t.class_name}"] += 1
        elif t.material == "np_up":
            out["np_up"][str(t.face.collection_no)] += 1
    return {kind: dict(sorted(counts.items(), key=lambda c: (-c[1], c[0]))) for kind, counts in out.items()}


CE_MAX_LEVELS = {5: (20, 40, 60, 80, 100), 4: (20, 35, 50, 65, 80), 3: (20, 30, 40, 50, 60), 2: (15, 25, 35, 45, 55),
                 1: (10, 20, 30, 40, 50)}  # rarity -> maximum level after 0 to 4 limit breaks
# Collection number -> the keys of simulator.CRAFT_ESSENCES for one that is not fully limit broken, and for one that is.
# None: the simulator only has the numbers of the other.
SIMULATED_CES: dict[int, tuple[str | None, str]] = {
    34: ("kaleidoscope", "kaleidoscope_mlb"), 48: ("black_grail", "black_grail_mlb"),
    28: ("imaginary_element", "imaginary_element_mlb"), 67: ("fragment_of_2030", "fragment_of_2030_mlb"),
    40: ("prisma_cosmos", "prisma_cosmos_mlb"), 62: ("poster_girl", "poster_girl"),
    185: ("volumen_hydrargyrum", "volumen_hydrargyrum"), 261: (None, "golden_sumo"), 683: (None, "aerial_drive"),
    390: (None, "holy_night_supper"), 1596: (None, "cranking"), 1126: (None, "traces_of_christmases_past"),
    1474: (None, "ocean_flyer"), 412: (None, "first_sunrise"), 400: (None, "devilish_bodhisattva"),
    428: (None, "fondant_au_chocolat")}


def merge_ces(roster: dict[str, Any], cards: Cards) -> dict[str, Any]:
    """Replace the craft essences of the roster by those of a scan. Returns it.

    "_ces" gets every one, with the level and limit breaks of the best copy, and "_ce_exp" the cards that are only
    there to level others. "ces" gets one key per copy that the simulator knows. It counts them at their maximum
    level, whatever their level is.
    """
    copies: dict[int, list[tuple[int, int]]] = defaultdict(list)
    faces = {}
    exp: dict[str, int] = defaultdict(int)
    for place, t in cards.items():
        if t.max_level == 1:  # the lowest maximum of any other is 10
            exp[f"{t.face.rarity}*"] += 1
            continue
        if t.max_level not in (levels := CE_MAX_LEVELS[t.face.rarity]):
            raise ScanError(f"A maximum level that does not exist: {_describe(place, t, SPIRIT_LIST.columns)}")
        copies[t.face.collection_no].append((levels.index(t.max_level), t.level))
        faces[t.face.collection_no] = t.face
    roster["_ces"], roster["ces"], roster["_ce_exp"] = [], [], dict(exp)
    for number, owned in sorted(copies.items(), key=lambda c: (-faces[c[0]].rarity, -max(c[1])[0], c[0])):
        breaks, level = max(owned)
        roster["_ces"].append({"collection_no": number, "name": faces[number].name, "rarity": faces[number].rarity,
                               "copies": len(owned), "limit_breaks": breaks, "level": level,
                               "mlb_copies": sum(b == 4 for b, _ in owned)})
        keys = [SIMULATED_CES[number][b == 4] for b, _ in owned] if number in SIMULATED_CES else []
        roster["ces"] += [key for key in keys if key]
    return roster


def changes(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """What a scan changed, one line for each servant."""
    keys = ("level", "np_level", "skill_levels", "append2", "append5")
    before, out = {canonical_name(e["name"]): e for e in old["servants"]}, []
    for e in new["servants"]:
        name, was = e.get("_name_kr", e["name"]), before.get(canonical_name(e["name"]))
        if was is None:
            out.append(f"+ {name}")
        elif differ := [f"{k} {was.get(k, '-')} -> {e[k]}" for k in keys if k in e and was.get(k) != e[k]]:
            out.append(f"  {name}: {', '.join(differ)}")
    return out


def merge_into_roster(roster: dict[str, Any], by_level: Cards, by_np: Cards | None = None,
                      by_skill: Cards | None = None, by_append: Cards | None = None) -> dict[str, Any]:
    """Bring the roster up to date with the scans. Returns it.

    A servant with several cards counts once, with the best of them. A skill that is not unlocked yet counts as level 1,
    the least that the other programs know, and is listed in "_locked_skills". Servants that are in the roster but not in
    the list stay, because they may have been added by hand; their names are in "_not_in_last_scan".
    """
    from servant_lookup import find_servant

    levels = servants_of(by_level)
    nps, skills, appends = (servants_of(c) if c is not None else {} for c in (by_np, by_skill, by_append))
    for other in filter(None, (nps, skills, appends)):
        if differ := [n for n in levels.keys() | other.keys() if len(levels.get(n, ())) != len(other.get(n, ()))]:
            raise ScanError(f"The scans do not show the same cards of {len(differ)} servants, e.g. No.{min(differ)}")
    unsupported, names = [], set()
    for number, tiles in levels.items():
        best = max(tiles, key=_growth)
        growth: dict[str, Any] = {"level": best.level}
        if number in nps:
            growth["np_level"] = max(t.level for t in nps[number])
        extra: dict[str, Any] = {}
        if number in skills:
            shown = _best_skills(skills[number])
            growth["skill_levels"] = [max(n, 1) for n in shown]
            extra["_locked_skills"] = [i for i, n in enumerate(shown, start=1) if n == 0]
        if number in appends:
            shown = _best_skills(appends[number])
            growth |= {"append2": shown[1], "append5": shown[4]}
            extra["_append_skills"] = list(shown)
        extra |= {"_name_kr": best.face.name, "_max_level": best.max_level, "_cards": len(tiles)}
        try:
            find_servant(number)
        except ValueError:
            unsupported.append({"collection_no": number, "class": best.face.class_name, **growth, **extra})
            continue
        name = canonical_name(number)
        names.add(name)
        upsert_servant(roster, number, **growth)
        next(e for e in roster["servants"] if canonical_name(e["name"]) == name).update(extra)
    roster["_unsupported_servants"] = unsupported
    roster["_materials"] = count_materials(by_level)
    roster["_not_in_last_scan"] = [e["name"] for e in roster["servants"] if canonical_name(e["name"]) not in names]
    return roster
