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

FIRST_MAX_LEVEL = {5: 50, 4: 40, 3: 30, 2: 25, 1: 20, 0: 25}  # rarity -> before the first ascension
SAME_CARDS = 8  # so many cards in the same order are the same cards
NEWEST = 30  # how many of the newest cards the roster remembers, to know next time which ones came after them

Cards = dict[int, Tile]  # place in the list, from 0, -> card


class ScanError(RuntimeError):
    """The scan cannot be trusted. Nothing should be saved."""


def agreed(tiles: list[Tile]) -> Tile | None:
    """One card from all its readings, or None if two of them contradict each other. What one page left open, e.g.
    because an animation covered it, comes from another."""
    known = {name: {value for t in tiles if (value := getattr(t, name))}
             for name in ("metal", "level", "max_level", "skill_levels", "class_name")}
    who = {(t.face.collection_no, t.face.name, t.material) for t in tiles if t.face}
    if len(who) > 1 or any(len(values) > 1 for values in known.values()):
        return None
    best = next((t for t in tiles if t.face), tiles[0])
    return replace(best, **{name: values.pop() for name, values in known.items() if values})


def is_unclear(t: Tile, layout: Layout, dated: bool = False) -> bool:
    """Whether something is missing that every card of the list shows."""
    return bool(t.face is None or t.level is None and not dated or layout.skills and t.skill_levels is None
                or t.material in ("ember", "fou") and not t.class_name)


def describe(place: int, t: Tile, columns: int) -> str:
    who = t.face.name if t.face else f"not certain ({t.runner_up})"
    return f"row {place // columns + 1}, column {place % columns + 1}: {who}, {t.level}/{t.max_level}"


def collect(pages: Iterable[tuple[int, list[Tile]]], total: int | None = None, *, servants_only: bool = False,
            layout: Layout = SPIRIT_LIST, dated: bool = False) -> Cards:
    """The cards of the whole list from (first row, tiles) of every page.

    `total` is the number of cards that the game shows. `servants_only` is for a scan that stops after the last servant:
    the materials behind it may be unreadable. `dated` is for a list that shows dates instead of levels. Raises ScanError.
    """
    seen: dict[int, list[Tile]] = defaultdict(list)
    columns = layout.columns
    for first_row, tiles in pages:
        for t in tiles:
            seen[(first_row + t.row) * columns + t.column].append(t)
    if not seen:
        raise ScanError("The scan is empty")
    cards = {place: agreed(tiles) for place, tiles in sorted(seen.items())}
    if problems := [describe(place, seen[place][0], columns) for place, card in cards.items() if card is None]:
        raise ScanError(f"{len(problems)} cards were read in two ways, e.g. {problems[0]}")
    if missing := [p for p in range(max(cards)) if p not in cards]:
        raise ScanError(f"{len(missing)} cards were not seen, the first in row {missing[0] // columns + 1}")
    if servants_only:
        cards = {place: t for place, t in cards.items() if t.face and not t.material}
    elif total is not None and len(cards) != total:
        raise ScanError(f"{len(cards)} cards were seen, but the game says {total}")
    unclear = [describe(place, t, columns) for place, t in cards.items() if is_unclear(t, layout, dated)]
    if unclear:
        raise ScanError(f"{len(unclear)} cards are not certain, e.g. {unclear[0]}")
    return cards


def collect_top(pages: Iterable[tuple[int, list[Tile]]], layout: Layout = SPIRIT_LIST) -> Cards:
    """The cards above level 1 from the first pages of a list that begins with the highest level. All behind them are at
    level 1, so nobody has to look at them. Raises ScanError if the list is in another order."""
    pages = list(pages)
    places = {(first_row + t.row) * layout.columns + t.column: t for first_row, tiles in pages for t in tiles}
    end = min((p for p, t in places.items() if t.material or t.level == 1), default=max(places, default=0) + 1)
    levels = [t.level for p, t in sorted(places.items()) if p < end and t.level is not None]
    if levels != sorted(levels, reverse=True):
        raise ScanError("The list does not begin with the highest level")
    if end == 0:
        return {}
    return collect([(row, [t for t in tiles if (row + t.row) * layout.columns + t.column < end]) for row, tiles in pages],
                   layout=layout)


def newer_than(numbers: list[int], known: list[int]) -> tuple[int, int] | None:
    """Where `numbers` (servants, the newest first) meets `known`, the beginning of the same list at an earlier time: the
    place in both. All before it came later. None if they do not meet yet, so that more has to be read. Cards that are gone
    since then only break one place of `known`."""
    runs = {tuple(known[i : i + SAME_CARDS]): i for i in reversed(range(len(known) - SAME_CARDS + 1))}
    return next(((i, runs[run]) for i in range(len(numbers) - SAME_CARDS + 1)
                 if (run := tuple(numbers[i : i + SAME_CARDS])) in runs), None)


def numbers_of(cards: Cards) -> list[int]:
    return [t.face.collection_no for _, t in sorted(cards.items())]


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
            raise ScanError(f"A maximum level that does not exist: {describe(place, t, SPIRIT_LIST.columns)}")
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


def is_scanned(roster: dict[str, Any]) -> bool:
    """Whether the servants come from a whole scan. Only then is it enough to read what changed."""
    return any("_cards" in e for e in roster["servants"])


def is_other_account(roster: dict[str, Any], cards: Cards) -> bool:
    """Whether these cards, at least all above level 1, belong to somebody else than the roster. Levels never fall and
    hardly anybody sells a servant with levels, so more than a third of them cannot be missing or lower."""
    from .roster_scanner import _collection_no

    saved = {_collection_no(e["name"]): e for e in roster["servants"]} | {
        e["collection_no"]: e for e in roster.get("_unsupported_servants", [])}
    grown = {n: e["level"] for n, e in saved.items() if "_cards" in e and e.get("level", 1) > 1}
    now = {n: max(t.level for t in tiles) for n, tiles in servants_of(cards).items()}
    return 3 * sum(now.get(n, 0) < level for n, level in grown.items()) > len(grown)


def remember_newest(roster: dict[str, Any], newest: Cards) -> None:
    """Keep the order of the newest cards. What was not read this time follows from the last time."""
    numbers, known = numbers_of(newest), roster.get("_newest", [])
    if meet := newer_than(numbers, known):
        numbers += known[meet[1] + len(numbers) - meet[0] :]
    roster["_newest"] = numbers[:NEWEST]


def _skills_entry(shown: tuple[int, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    return ({"skill_levels": [max(n, 1) for n in shown]}, {"_locked_skills": [i for i, n in enumerate(shown, start=1) if n == 0]})


def _appends_entry(shown: tuple[int, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    return {"append2": shown[1], "append5": shown[4]}, {"_append_skills": list(shown)}


def _put(roster: dict[str, Any], face: Any, growth: dict[str, Any], extra: dict[str, Any]) -> None:
    """Update one servant, among those that the simulator does not know if need be."""
    from sheba.servant_lookup import find_servant

    number = face.collection_no
    extra = {"_name_kr": face.name} | extra
    try:
        find_servant(number)
    except ValueError:
        others = roster.setdefault("_unsupported_servants", [])
        entry = next((e for e in others if e["collection_no"] == number), None)
        if entry is None:
            others.append(entry := {"collection_no": number, "class": face.class_name})
        entry.update(growth | extra)
        return
    upsert_servant(roster, number, **growth)
    name = canonical_name(number)
    next(e for e in roster["servants"] if canonical_name(e["name"]) == name).update(extra)


def merge_changes(roster: dict[str, Any], newest: Cards, by_skill: Cards, by_append: Cards, by_np: Cards) -> dict[str, Any]:
    """Bring a scanned roster up to date with the tops of the lists. Returns it.

    `newest`: the servants that came since the last time, and perhaps some more. The others: the cards above level 1 (for
    `by_np`, NP level 1). Embers and other materials stay as they were. Raises ScanError if the lists contradict each other.
    """
    from .roster_scanner import _collection_no

    known = {_collection_no(e["name"]): e for e in roster["servants"]} | {
        e["collection_no"]: e for e in roster.get("_unsupported_servants", [])}
    new, skills, appends, nps = (servants_of(c) for c in (newest, by_skill, by_append, by_np))
    if differ := [n for n in skills.keys() | appends.keys() if len(skills.get(n, ())) != len(appends.get(n, ()))]:
        raise ScanError(f"The lists do not show the same cards of {len(differ)} servants, e.g. No.{min(differ)}")
    if lost := (skills.keys() | nps.keys()) - known.keys() - new.keys():
        raise ScanError(f"No.{min(lost)} is new, but not among the newest servants. Read all servants again")
    for number in skills.keys() | nps.keys() | (new.keys() - known.keys()):
        cards = skills.get(number) or nps.get(number) or [replace(t, level=1, max_level=1) for t in new[number]]
        best, growth, extra = max(cards, key=_growth), {}, {}
        if number in skills or number not in known:
            developed = number in skills  # all others are at level 1
            skill = _skills_entry(_best_skills(cards) if developed else max(t.skill_levels for t in new[number]))
            append = _appends_entry(_best_skills(appends[number]) if developed else (0,) * 5)
            growth = {"level": best.level if developed else 1} | skill[0] | append[0]
            extra = {"_max_level": best.max_level if developed else FIRST_MAX_LEVEL[best.face.rarity]} | skill[1] | append[1]
        if number not in known:
            growth["np_level"] = 1
            extra["_cards"] = len(new.get(number, cards))
        if number in nps:
            growth["np_level"] = max(t.level for t in nps[number])
        _put(roster, best.face, growth, extra)
    # Levels never fall, so a servant that was above level 1 and is not there any more was sold, or added by hand
    gone = {n for n, e in known.items() if e.get("level", 1) > 1 and n not in skills}
    before = {canonical_name(n) for n in roster.get("_not_in_last_scan", [])}
    roster["_not_in_last_scan"] = [e["name"] for e in roster["servants"] if (n := _collection_no(e["name"])) in gone
                                   or canonical_name(e["name"]) in before and n not in skills.keys() | nps.keys() | new.keys()]
    remember_newest(roster, newest)
    return roster


def merge_into_roster(roster: dict[str, Any], by_level: Cards, by_np: Cards | None = None,
                      by_skill: Cards | None = None, by_append: Cards | None = None, newest: Cards | None = None,
                      ) -> dict[str, Any]:
    """Bring the roster up to date with the scans. Returns it.

    A servant with several cards counts once, with the best of them. A skill that is not unlocked yet counts as level 1,
    the least that the other programs know, and is listed in "_locked_skills". Servants that are in the roster but not in
    the list stay, because they may have been added by hand; their names are in "_not_in_last_scan".
    """
    levels = servants_of(by_level)
    nps, skills, appends = (servants_of(c) if c is not None else {} for c in (by_np, by_skill, by_append))
    for other in filter(None, (nps, skills, appends)):
        if differ := [n for n in levels.keys() | other.keys() if len(levels.get(n, ())) != len(other.get(n, ()))]:
            raise ScanError(f"The scans do not show the same cards of {len(differ)} servants, e.g. No.{min(differ)}")
    roster["_unsupported_servants"], names = [], set()
    for number, tiles in levels.items():
        best = max(tiles, key=_growth)
        growth: dict[str, Any] = {"level": best.level}
        if number in nps:
            growth["np_level"] = max(t.level for t in nps[number])
        extra: dict[str, Any] = {}
        for read, entry in ((skills, _skills_entry), (appends, _appends_entry)):
            if number in read:
                known, shown = entry(_best_skills(read[number]))
                growth, extra = growth | known, extra | shown
        _put(roster, best.face, growth, extra | {"_max_level": best.max_level, "_cards": len(tiles)})
        names.add(canonical_name(number))
    if newest is not None:
        remember_newest(roster, newest)
    roster["_materials"] = count_materials(by_level)
    roster["_not_in_last_scan"] = [e["name"] for e in roster["servants"] if canonical_name(e["name"]) not in names]
    return roster
