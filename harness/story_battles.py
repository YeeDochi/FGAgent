"""The enemies of the main story battles, and which battle this is.

Nobody has to say which one it is: the HP that the enemies have on the first look at a wave tell most of the 1,195 battles
apart. `harness/assets/story` has only what that and the model need. The FGAgent app comes with the same files, so its
`StoryFinder.kt` and this module have to find the same. Some of it is only for the app: here, the server looks up what no
screen shows (`EnemyConfig.source`), but the model in the app has nobody to ask.

    python -m harness.story_battles        # writes assets/story again, after data/story_quests has changed
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field, fields, replace
from functools import lru_cache
from itertools import count
from pathlib import Path
from typing import Any

from .vision import ASSETS, EnemyGauge

FOLDER = ASSETS / "story"
SLOTS = 3


@dataclass
class EnemyConfig:
    """What the files say about one enemy that can be told from the screen, or that the server needs to look up the rest."""

    name: str
    class_name: str
    max_hp: int
    charge_max: int = 3
    break_bars: list[int] = field(default_factory=list)
    np_aoe: bool = False
    # "<quest>#<number>", counted from 0 in the order of simulator.load_quest: the server then knows its ATK, traits, skills
    # and NP as well
    source: str = ""


def _facts(enemy: EnemyConfig) -> tuple:
    """What matters about an enemy. Two battles that only differ in names are the same to the model."""
    return enemy.class_name, enemy.max_hp, enemy.charge_max, *enemy.break_bars


@dataclass(frozen=True)
class Wave:
    front: dict[int, EnemyConfig]  # by screen slot, from the left
    reserve: tuple[EnemyConfig, ...] = ()  # enter when there is room, in this order

    @property
    def facts(self) -> tuple:
        return {slot: _facts(e) for slot, e in self.front.items()}, [_facts(e) for e in self.reserve]

    def fits(self, enemy_hp: Sequence[int | None], gauges: Sequence[EnemyGauge]) -> bool:
        """Whether this wave can be the one on the screen, before anybody was hurt. What could not be read fits always."""
        shown = {s for s in range(SLOTS) if gauges[s].present or enemy_hp[s] is not None}
        return shown == set(self.front) and all(
            enemy_hp[s] in (None, e.max_hp) and gauges[s].breaks in (None, len(e.break_bars)) for s, e in self.front.items()
        )

    def other_gauges(self, gauges: Sequence[EnemyGauge]) -> int:
        """How many charge gauges look different. Part of one can be hidden, and some enemies have none."""
        return sum((gauges[s].charge_max or 0) != e.charge_max for s, e in self.front.items())


@dataclass(frozen=True)
class StoryBattle:
    key: str  # "<quest id>/<phase>", as load_quest takes it
    name: str
    field: tuple[str, ...]  # Atlas traits of the battlefield
    waves: tuple[Wave, ...]
    phases: int = 1  # how many the quest has. Some of them may have no battle
    limited: bool = False  # the game asks for certain servants or for fewer, so not every party can go

    @property
    def phase(self) -> int:
        return int(self.key.partition("/")[2] or 1)


@dataclass(frozen=True)
class Found:
    """What is known about the current wave."""

    battles: tuple[StoryBattle, ...]  # more than one if they start alike
    wave: Wave
    later: tuple[Wave, ...]  # the waves after it, empty if the battles do not agree
    field: tuple[str, ...]  # the same

    def __str__(self) -> str:
        first = self.battles[0]
        more = len(self.battles) - 1
        return f"{first.name} ({first.key})" + (f" or {more} more like it" if more else "")


class StoryFinder:
    """Finds out which battle is on the screen. One for each battle."""

    def __init__(self, battles: Sequence[StoryBattle]) -> None:
        self.battles = battles
        self.left = battles  # those that fit all waves so far

    def look(self, wave: int, total: int, enemy_hp: Sequence[int | None], gauges: Sequence[EnemyGauge]) -> Found | None:
        """The first look at a wave (0-based). None if no battle has such a wave, or if those that do disagree about it."""
        if all(hp is None for hp in enemy_hp):
            return None

        def fitting(battles: Sequence[StoryBattle]) -> list[StoryBattle]:
            fits = [b for b in battles if len(b.waves) == total and wave < total and b.waves[wave].fits(enemy_hp, gauges)]
            # The gauges only decide between battles that are alike otherwise
            misses = [b.waves[wave].other_gauges(gauges) for b in fits]
            return [b for b, n in zip(fits, misses) if n == min(misses)]

        # If the first waves were from another battle by chance, this one may still be known
        fits = fitting(self.left) or fitting(self.battles)
        self.left = fits or self.battles
        if not fits or any(b.waves[wave].facts != fits[0].waves[wave].facts for b in fits):
            return None
        first = fits[0]
        same_end = all([w.facts for w in b.waves[wave:]] == [w.facts for w in first.waves[wave:]] for b in fits)
        return Found(tuple(fits), first.waves[wave], first.waves[wave + 1:] if same_end else (),
                     first.field if all(b.field == first.field for b in fits) else ())


@lru_cache(maxsize=1)
def load_battles(folder: Path = FOLDER) -> tuple[StoryBattle, ...]:
    return tuple(battle for path in sorted(folder.glob("war_*.json")) for battle in _read(path))


def _read(path: Path) -> list[StoryBattle]:
    known = {f.name for f in fields(EnemyConfig)}

    def enemy(data: dict[str, Any], source: str) -> EnemyConfig:
        return EnemyConfig(**{key: value for key, value in data.items() if key in known}, source=source)

    def battle(data: dict[str, Any]) -> StoryBattle:
        numbers, waves = count(), []
        for wave in data["waves"]:
            # load_quest starts with the enemy on the right, and the reserve comes last
            sources = {slot: f"{data['key']}#{next(numbers)}" for slot in sorted(wave["front"], reverse=True)}
            waves.append(Wave({int(slot): enemy(e, sources[slot]) for slot, e in wave["front"].items()},
                              tuple(enemy(e, f"{data['key']}#{next(numbers)}") for e in wave.get("reserve", ()))))
        return StoryBattle(data["key"], data["name"], tuple(data["field"]), tuple(waves), data.get("phases", 1),
                           data.get("limited", False))

    return list(map(battle, json.loads(path.read_text(encoding="utf-8"))["battles"]))


# -- making the files ------------------------------------------------------------------------------
# What the game calls a battle that has its own party screen, or several guests
LIMITING_FLAGS = {"userEventDeck", "noSupportList", "supportSvtMultipleSet", "supportSvtEditablePosition", "supportOnlyBattle",
                  "supportOnlyForceBattle"}
HARMLESS = {"fixedSupportPosition"}  # the support has to be at the front, where it is anyway


def _is_limited(battle: dict[str, Any]) -> bool:
    kinds = {r["restriction"]["type"] for r in battle.get("restrictions") or ()}
    return bool(kinds - HARMLESS or LIMITING_FLAGS.intersection(battle.get("flags") or ()))


def _enemy(enemy) -> dict[str, Any]:
    """What `EnemyConfig` has to say about an Enemy of the simulator, then what only the app needs. The app takes the same
    for granted as the simulator if something is left out."""
    from scripts.export_android_tables import buff_entry, marks_asked_for

    out = {"name": enemy.name, "class_name": enemy.class_name, "max_hp": enemy.max_hp, "charge_max": enemy.charge_max}
    if enemy.break_bars:
        out["break_bars"] = list(enemy.break_bars)
    if enemy.np_aoe:
        out["np_aoe"] = True
    out["atk"] = enemy.atk
    if enemy.attribute:
        out["attribute"] = enemy.attribute
    if enemy.skills:
        out["skill_count"] = len(enemy.skills)
    usual = {f.name: f.default for f in fields(enemy)}
    out |= {key: value for key in ("np_mult", "max_actions", "crit_rate") if (value := getattr(enemy, key)) != usual[key]}
    # Not in the files: buffs that only count against some foes, cards or attacks, and what goes off later
    lasting = [replace(b, sub_effects=()) for b in enemy.buffs if not (b.versus or b.card or b.on)]
    asked = marks_asked_for(lasting)
    if buffs := [entry for buff in lasting if (entry := buff_entry(buff, asked))]:
        out["buffs"] = buffs
    if casts := _casts(enemy):
        out["casts"] = casts
    return out


def _casts(enemy) -> list[dict[str, Any]]:
    """What its skills and its NP can leave on somebody, each once. The app sees that there is such a buff, but not how
    strong it is. Nobody knows what a skill does that comes with a broken bar: Atlas does not have those."""
    from scripts.export_android_tables import buff_entry
    from simulator import TargetType as T
    from simulator.engine import _buff
    from simulator.models import INSTANT

    sides = {T.SELF: "self", T.ONE_ENEMY: "foes", T.ALL_ENEMIES: "foes"}
    found: list[dict[str, Any]] = []
    for effect in (*(e for skill in enemy.skills for e in skill.effects), *enemy.np_effects):
        if effect.effect_type in INSTANT:
            continue
        buff = buff_entry(replace(_buff(effect, effect.turns), sub_effects=()), set())
        if not buff:
            continue
        if effect.turns > 0:
            buff["turns"] = effect.turns
        cast = {"to": sides.get(effect.target, "allies"), "buff": buff}
        if cast not in found:
            found.append(cast)
    return found


def _waves(battle: dict[str, Any]) -> list[dict[str, Any]]:
    """The waves of an Atlas quest phase."""
    from sheba.servant_lookup import find_servant
    from simulator import BattleEngine
    from simulator.quests import load_quest, load_quest_field

    engine = BattleEngine(enable_logging=False)
    # The passives of the enemies become buffs, some of them on others
    engine.reset([find_servant("mash")], load_quest(battle), seed=0, field_traits=load_quest_field(battle))
    enemies = (e for wave in engine.waves for e in wave)

    waves = []
    for stage in battle["stages"]:
        places = sorted(e["deckId"] for e in stage["enemies"] if e["deck"] == "enemy")
        parsed = [(place, _enemy(next(enemies))) for place in places]
        # The first place is the one on the right. A lone enemy often stands on the second one.
        wave = {"front": {str(SLOTS - place): e for place, e in reversed(parsed) if place <= SLOTS}}
        if reserve := [e for place, e in parsed if place > SLOTS]:
            wave["reserve"] = reserve
        waves.append(wave)
    return waves


def _chapter(war: int) -> str:
    """What players call it: the last line of its title without its first word, e.g. 오를레앙 of 사룡백년전쟁 오를레앙."""
    from simulator import story_db

    with gzip.open(story_db.war_path(war), "rt", encoding="utf-8") as f:
        return json.load(f)["name_kr"].split("\n")[-1].split(" ", 1)[-1]


def export(folder: Path = FOLDER) -> int:
    """Write one file for each war of the story database, and return the number of battles.

    A battle with something that the simulator does not know is left out. It is played like one that is not in the files."""
    from simulator import story_db
    from simulator.quests import load_quest_field

    def line(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    folder.mkdir(parents=True, exist_ok=True)
    total = 0
    for war in story_db.list_wars():
        lines = []
        for meta in story_db.list_battles(war_id=war, playable=False):
            battle = story_db.get_battle(meta["quest_id"], meta["phase"])
            try:
                waves = _waves(battle)
            except ValueError as error:
                print(f"{meta['key']} is left out: {error}")
                continue
            entry = {"key": meta["key"], "name": meta["kr_name"] or meta["en_name"]}
            if (meta["total_phases"] or 1) > 1:
                entry["phases"] = meta["total_phases"]
            if _is_limited(battle):
                entry["limited"] = True
            lines.append(line(entry | {"field": load_quest_field(battle), "waves": waves}))
        text = '{"war":%d,"name":%s,"battles":[\n%s\n]}\n' % (war, line(_chapter(war)), ",\n".join(lines))
        (folder / f"war_{war}.json").write_text(text, encoding="utf-8", newline="\n")
        total += len(lines)
    return total


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m harness.story_battles", description=__doc__.splitlines()[0]).parse_args(argv)
    print(f"{export()} battles in {FOLDER}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
