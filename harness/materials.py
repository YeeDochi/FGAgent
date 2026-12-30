"""What an ascension or the next level of a skill takes, and whether the account has it.

The costs are in `data/servant_rankup_mats.json`, and what the account has in "_items" and "_resources" of the roster file, as
the last scan has read it. Nothing here touches the game. The app does the same in `fgagent/growth/Materials.kt`.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
from typing import Any, NamedTuple

CLASSES = ("saber", "archer", "lancer", "rider", "caster", "assassin", "berserker")
DAILY_LEVELS = (5, 10, 25, 40, 60, 80)  # that the game recommends for the daily quests
QUARTZ_CARDS = 11  # of one summon with quartz

ASCENSIONS, STEP = 4, 10  # how many there are, and the levels that each of them adds
MAX_SKILL = 10
# Atlas Academy's number of an item -> its picture in `assets/items`. Servants of events ascend with items of their event. Those
# have no picture, so it is never certain that they are there, and these servants are left to the player.
_GEMS = {6000: "skill_blue", 6100: "skill_red", 6200: "skill_gold", 7000: "piece", 7100: "monument"}
ITEM_KEYS: dict[int, str] = {base + n: f"{kind}_{name}" for base, kind in _GEMS.items() for n, name in enumerate(CLASSES, start=1)} | {
    6501: "feather", 6502: "seed", 6503: "proof", 6505: "dust", 6506: "scale", 6507: "claw", 6508: "ghost_lantern",
    6509: "serpent_jewel", 6510: "gear", 6511: "page", 6512: "fang", 6513: "horseshoe", 6514: "homunculus_baby",
    6515: "octuplet_crystal", 6516: "bone", 6517: "heart", 6518: "spirit_root", 6519: "young_horn", 6520: "tear_stone",
    6521: "grease", 6522: "chain", 6523: "lamp_of_evil_sealing", 6524: "medal", 6525: "scarab", 6526: "shell_of_reminiscence",
    6527: "stinger", 6528: "lanugo", 6529: "gallstone", 6530: "fluid", 6531: "mysterious_wine", 6532: "magatama", 6533: "stake",
    6534: "gunpowder", 6535: "ice", 6536: "steel", 6537: "giant_ring", 6538: "bell", 6539: "core", 6540: "mirror",
    6541: "arrow", 6542: "egg", 6543: "tiara", 6544: "star_shard", 6545: "particle", 6546: "fruit", 6547: "thread",
    6548: "demon_lantern", 6549: "amnesty_bell", 6550: "fantasy_scales", 6551: "ceremonial_blade", 6552: "ashes",
    6553: "sunscale", 6554: "obsidian_edge", 6555: "vestige", 6556: "converger", 6557: "flower_of_the_end",
    6558: "golden_cauldron", 6559: "universal_cube", 6560: "moonlight_nucleus", 6999: "lore"}
LORE = "lore"  # never spent: the last level of a skill takes it, so nobody gets there by itself


class Cost(NamedTuple):
    qp: int
    items: tuple[tuple[str, int], ...]  # picture in `assets/items`, or "" for an item that has none, and how many


@lru_cache(maxsize=None)
def _costs(number: int) -> tuple[tuple[Cost, ...], tuple[Cost, ...]]:
    """(of each ascension, of each level of a skill)"""
    from simulator.servant_pool import get_growth_materials

    known = get_growth_materials(number)

    def read(kind: str, first: int) -> tuple[Cost, ...]:
        steps = known[kind]
        return tuple(Cost(cost["qp"], tuple((ITEM_KEYS.get(i["id"], ""), i["amount"]) for i in cost["items"]))
                     for n in range(first, first + len(steps)) if (cost := steps.get(str(n))))

    return read("ascension", 0), read("skill", 1)


def ascension_cost(number: int, done: int) -> Cost | None:
    """Of the next one after `done` ascensions. None if there is none, or if it takes no materials (Mash ascends with the story)."""
    steps = _costs(number)[0]
    return steps[done] if 0 <= done < len(steps) else None


def skill_cost(number: int, level: int) -> Cost | None:
    """From this level to the next. None at the highest one."""
    steps = _costs(number)[1]
    return steps[level - 1] if 1 <= level <= len(steps) else None


class Stock:
    """What the account had at the last scan. Without a scan of its items nothing is certain, so there is enough for nothing."""

    def __init__(self, roster: dict[str, Any]) -> None:
        self.items: Counter[str] = Counter()
        for item in roster.get("_items") or ():
            self.items[item["key"]] += item["count"]
        self.qp = (roster.get("_resources") or {}).get("qp") or 0

    def lacks(self, cost: Cost) -> dict[str, int]:
        """The items that are not there, and how many of them. "" stands for those that no scan can recognise."""
        return {key: need - have for key, need in cost.items if need > (have := self.items[key] if key else 0)}

    def has(self, cost: Cost | None) -> bool:
        return cost is not None and LORE not in dict(cost.items) and cost.qp <= self.qp and not self.lacks(cost)

    def without(self, cost: Cost) -> Stock:
        left = Stock({})
        left.items, left.qp = self.items - Counter(dict(cost.items)), self.qp - cost.qp
        return left


def ascensions_done(natural: int, max_level: int) -> int:
    """By the highest level that it can have now."""
    return min(max(ASCENSIONS - (natural - max_level) // STEP, 0), ASCENSIONS)


def locked_after(done: int, locked: Iterable[int]) -> list[int]:
    """Of these skills, those that are still locked after so many ascensions. The first opens skill 2, the third skill 3."""
    return [n for n in locked if done < {2: 1, 3: 3}.get(n, 0)]


def open_skills(skills: Iterable[int], locked: Iterable[int] = ()) -> list[int]:
    """The skills, from 1, that a level can be added to without Crystallized Lore."""
    return [n for n, level in enumerate(skills, start=1) if level < MAX_SKILL - 1 and n not in set(locked)]


def farm_classes(costs: Iterable[Cost | None], stock: Stock) -> tuple[str, ...]:
    """Whose training grounds have something that is missing for these, the most urgent first. They give gems, pieces and
    monuments. Everything else comes from the story and its free quests."""
    out: dict[str, None] = {}
    for cost in costs:
        for key in stock.lacks(cost) if cost else ():
            kind, _, name = key.rpartition("_")
            if kind in _GEMS.values() and name in CLASSES:
                out.setdefault(name)
    return tuple(out)
