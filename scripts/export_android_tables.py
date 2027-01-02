"""Export what the Android app needs to build the policy's input without Python, and battles to test it with.

Four files, all for the FGA source tree by default:
- fgo_android_tables.json: servants, Mystic Codes, Craft Essences and class affinity, with every skill and NP already
  turned into the numbers that the observation has for it, and the buffs that every skill and NP leaves on somebody. Run
  this again after a change to the simulator, the servant data or the observation.
- obs_parity_cases.json: battles from FGOSimEnv with their 338 inputs and 56 legal actions. ObsParityTest.kt has to get
  the same from the state and the tables.
- skill_buff_cases.json: what BattleEngine puts on whom for every skill. SkillBuffParityTest.kt has to get the same.
- np_buff_cases.json: what is left of every NP when its turn is over. NpBuffParityTest.kt has to get the same.

Lists "by level" hold one entry per skill or NP level, or a single one if it is the same at every level.

Usage:
    python scripts/export_android_tables.py
    python scripts/export_android_tables.py --cases stress.json --random-cases 3000  # more battles, for a one-off check
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from env import fgo_sim_env  # noqa: E402
from env.fgo_sim_env import (  # noqa: E402
    ATLAS_NA_PATH, FRONT_BASE_DIM, MAX_TURNS, MAX_WAVES, NP_FEAT_DIM, NUM_ACTIONS, OBS_DIM, TRAINING_FIELD_TRAITS,
    FGOSimEnv, _encode_effects, get_servant_pool,
)
from env.rich_obs import _encode as _encode_rich_effects  # noqa: E402
from env.rich_obs import rich_features  # noqa: E402
from harness import atlas_cards  # noqa: E402
from sheba.servant_lookup import ALIASES, STORY_ALIASES, find_servant  # noqa: E402
from simulator import (  # noqa: E402
    CRAFT_ESSENCES, MYSTIC_CODES, BattleEngine, Buff, CardType, CommandCard, Effect, EffectType as E, Enemy, NoblePhantasm,
    Servant, Skill, TargetType as T, equip_ce,
)
from simulator.engine import _buff  # noqa: E402
from simulator.formulas import CLASS_AFFINITY, CLASS_ATK_MOD  # noqa: E402
from simulator.models import BUFF_STATE, INSTANT, Combatant, incoming_traits, is_debuff  # noqa: E402
from simulator.servant_pool import _PRESETS, STORY_FORMS, parse_servant, read_servant_data  # noqa: E402

FGA_DIR = ROOT / "android"
TABLES_PATH = FGA_DIR / "app/src/main/assets/ai/fgo_android_tables.json"
CASES_PATH = FGA_DIR / "scripts/src/test/resources/ai/obs_parity_cases.json"
SKILL_CASES_PATH = CASES_PATH.with_name("skill_buff_cases.json")
NP_CASES_PATH = CASES_PATH.with_name("np_buff_cases.json")

SKILL_LEVELS, NP_LEVELS, OVERCHARGE_LEVELS = range(1, 11), range(1, 6), range(1, 6)
GLOBAL_DIM = 10  # the first block of the observation
FRONT_SIZE = 3
FIRST_CARD, FIRST_NP = 48, 53  # actions
CARDS = {CardType.BUSTER: "Buster", CardType.ARTS: "Arts", CardType.QUICK: "Quick"}  # names of FGA's CardTypeEnum

# The buffs that the observation or the legal actions look at. MAX_HP_UP is only there for conditions on the HP share.
BUFFS = frozenset({
    E.ATK_UP, E.ATK_DOWN, E.NP_DMG_UP, E.NP_DMG_DOWN, E.NP_DMG_BOOST, E.DEF_UP, E.DEF_DOWN,
    E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP, E.CRIT_DMG_UP, E.CRIT_DMG_DOWN, E.POWER_UP,
    E.CARD_RES_UP, E.CARD_RES_DOWN, E.DAMAGE_PLUS, E.DAMAGE_CUT, E.DAMAGE_TAKEN_PLUS,
    E.IGNORE_DEF, E.IGNORE_DAMAGE_CUT, E.OVERCHARGE_UP, E.HP_DRAIN, E.NP_REGEN,
    E.EVADE, E.INVULN, E.SPECIAL_INVULN, E.TAUNT, E.GUTS,
    E.STUN, E.CHARM, E.SKILL_SEAL, E.NP_SEAL, E.MAX_HP_UP, E.NP_NEEDS_ALLY,
})
BUFF_CONDITIONS = ("while_field", "while_has", "while_hp", "hp_scale", "per_state", "versus", "on")
NOT_SACRIFICED = "cantBeSacrificed"


@lru_cache(maxsize=1)
def owned_records() -> tuple[dict[str, Any], ...]:
    """Everybody of `harness.atlas_cards`, with what they can do in Korea, and those who are only in Atlas NA: enemies.

    The simulator learns about them too, so that the battles for the tests have the same servants. Names are the English ones
    where there are some, because that is what nicknames and setups are written with."""
    others = read_servant_data(ROOT / ATLAS_NA_PATH)  # several of them have the number 0
    english = {d["collectionNo"]: d["name"] for d in others}
    ours = {n: atlas_cards.with_upgrades(d, atlas_cards.korea(d)) | {"name": english.get(n, d["name"])}
            for d in atlas_cards.load(atlas_cards.SERVANTS) for n in [d["collectionNo"]]}
    records = [ours.get(d["collectionNo"], d) for d in others] + [d for n, d in ours.items() if n not in english]
    fgo_sim_env._ATLAS_CACHE[str(ATLAS_NA_PATH.resolve())] = [parse_servant(d) for d in simulated(records)]
    return tuple(records)


def simulated(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Without those of classes that the simulator has no rules for"""
    return [d for d in records if d["className"] in CLASS_ATK_MOD]


def table_records() -> list[dict[str, Any]]:
    """The servants of the tables: all whom somebody can own, then the story forms. Those share the number of the final form,
    and whoever looks for a number has to get the first one."""
    return [*owned_records(), *STORY_FORMS.values()]


def build_servant(record: dict[str, Any], **growth: Any) -> Servant:
    return atlas_cards.own_class(parse_servant(record, **growth))


def versions_of(record: dict[str, Any]) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]]]:
    """The record with every version of each skill that has some, by place, and with every one of the Noble Phantasm"""
    if "korea" not in record:
        return {}, []
    now = atlas_cards.korea(record)
    skills = {i: [atlas_cards.with_upgrades(record, now.with_skill(i, done)) for done in range(count)]
              for i, count in atlas_cards.skill_versions(record).items()}
    return skills, [atlas_cards.with_upgrades(record, replace(now, np=done)) for done in range(len(record["npVersions"]))]


# ---------- tables ----------

def by_level(values: Sequence[Any]) -> list[Any]:
    return [values[0]] if all(v == values[0] for v in values) else list(values)


def number(x: float) -> float:
    """The shortest decimal that reads back as the same 32-bit float."""
    return float(str(np.float32(x)))


def features_by_level(vectors: Sequence[np.ndarray]) -> dict[str, list[float]]:
    """{position: values by level}, without the positions that are 0 at every level."""
    return {str(k): by_level([number(v[k]) for v in vectors])
            for k in range(len(vectors[0])) if any(v[k] for v in vectors)}


def _dummy_eng(field_traits: set[str]) -> Any:
    class _DummyEng:
        stars = 0

        def __init__(self, ft: set[str]) -> None:
            self.field_traits = ft

    return _DummyEng(field_traits)


_DUMMY_FOE = Enemy(name="", class_name="saber", max_hp=100_000, atk=1000)


def skill_entry(versions: Sequence[Skill], lasting: _SkillBuffs, owner: Servant | None) -> dict[str, Any]:
    """A skill from all its levels. `owner`: None for a Mystic Code.

    Effects can depend on the battlefield. "fields" lists what they ask for, each time one of several traits, and
    "features" has an entry for every combination: number 0b10 is for a field that only has one of fields[1].
    """
    fields = sorted({wanted for sk in versions for ef in sk.effects
                     for wanted in (ef.needs_field, ef.while_field) if wanted})
    features = []
    rich_codes = []
    party = [owner] if owner is not None else []
    for met in range(1 << len(fields)):
        there = {t for k, wanted in enumerate(fields) if met >> k & 1 for t in wanted}
        there -= {t for k, wanted in enumerate(fields) if not met >> k & 1 for t in wanted}
        features.append(features_by_level([_encode_effects(sk.effects, there) for sk in versions]))
        eng = _dummy_eng(there)
        rich_codes.append(features_by_level([
            np.array(_encode_rich_effects(sk.effects, eng, _DUMMY_FOE, party), dtype=np.float32)
            for sk in versions
        ]))

    entry: dict[str, Any] = {"cooldown": by_level([sk.cooldown for sk in versions])}
    if BattleEngine._needs_ally(versions[0]):
        entry["needs_ally"] = True
    if any(ef.effect_type is E.ORDER_CHANGE for ef in versions[0].effects):
        entry["order_change"] = True
    if any(ef.effect_type is E.CARD_SHUFFLE for ef in versions[0].effects):
        entry["card_shuffle"] = True
    for key in ("min_np", "min_stars"):
        if any(needed := [getattr(sk, key) for sk in versions]):
            entry[key] = by_level(needed)
    if fields:
        entry["fields"] = fields
    entry["features"] = features
    entry["rich_code"] = rich_codes
    if buffs := lasting.entries(versions, owner):
        entry["appliedBuffs"] = buffs
    shown, is_partial = lasting.shown(versions, owner)
    if shown:
        entry["shownAtOnce"] = shown
    if is_partial:
        entry["showsMore"] = True
    return entry


class _NpProbe:
    """Reads the NP block of the observation from the environment itself, so that its rules are not repeated here."""

    def __init__(self, anyone: Servant, lasting: _SkillBuffs) -> None:
        self.lasting = lasting
        self.env = FGOSimEnv(custom_party=[anyone], custom_waves=[[Enemy(name="", class_name="saber", max_hp=1, atk=1)]])
        self.env.reset(seed=0)

    def entry(self, versions: Sequence[NoblePhantasm], owner: Servant) -> dict[str, Any]:
        """`versions`: the NP at all its levels."""
        vectors = []
        rich_vectors = []
        eng = _dummy_eng(set())
        for np_ in versions:
            self.env.eng.party[0].noble_phantasm = np_
            vectors.append(self.env._get_obs()[GLOBAL_DIM + FRONT_BASE_DIM:][:NP_FEAT_DIM])
            rich_vectors.append(np.array(
                _encode_rich_effects((*np_.pre_effects, *np_.effects), eng, _DUMMY_FOE, [owner]),
                dtype=np.float32,
            ))
        out: dict[str, Any] = {
            "card": CARDS[versions[0].card_type],
            "features": features_by_level(vectors),
            "rich_code": features_by_level(rich_vectors),
        }
        mults = by_level([number(n.damage_mult) for n in versions])
        if any(mults):
            out["damage_mult"] = mults
        if versions[0].ignore_def:
            out["ignore_def"] = True
        before, after = self.lasting.np_entries(versions, owner)
        if before:
            out["buffsBefore"] = before
        if after:
            out["buffsAfter"] = after
        return out


def marks_asked_for(buffs: Iterable[Buff | Effect]) -> set[str]:
    """Traits of other buffs that these buffs depend on. A sacrifice always asks for one of its own."""
    return {NOT_SACRIFICED}.union(*((*b.while_has, *b.per_state, *b.versus) for b in buffs if b.effect_type in BUFFS))


def all_effects(s: Servant) -> Iterator[Effect]:
    def walk(effects: Iterable[Effect]) -> Iterator[Effect]:
        for e in effects:
            yield e
            yield from walk(e.sub_effects)

    nps = (s.noble_phantasm, *s.np_variants)
    return walk([*s.passives, *(e for sk in s.skills for e in sk.effects),
                 *(e for n in nps for e in (*n.pre_effects, *n.effects))])


def buff_entry(b: Buff, asked: set[str]) -> dict[str, Any] | None:
    """None if the app has no use for the buff. `asked`: see marks_asked_for."""
    entry: dict[str, Any] = {"kind": "OTHER"}
    if b.effect_type in BUFFS and not b.idle:
        entry = {"kind": b.effect_type.value} | ({"value": b.value} if b.value else {}) | {
            key: list(getattr(b, key)) for key in BUFF_CONDITIONS if getattr(b, key)}
        if b.versus and b.versus_all:
            entry["versus_all"] = True
        if b.card:
            entry["card"] = b.card.value
        if b.times is not None:
            entry["times"] = b.times
    if b.sub_effects:
        entry["has_sub_effects"] = True
    if marks := sorted(b.marks & asked):
        entry["marks"] = marks
    return entry if entry != {"kind": "OTHER"} else None


class _StartingBuffs:
    """The passives and CE effects that matter to the app: what the engine puts on the party when a battle starts."""

    def __init__(self, records: Sequence[dict[str, Any]]) -> None:
        self.everyone = {d["id"]: build_servant(d) for d in records}
        others = [build_servant(d) for record in records for skills, nps in [versions_of(record)] for d in (*sum(skills.values(), []), *nps)]
        effects = [e for s in (*self.everyone.values(), *others) for e in all_effects(s)]
        self.asked = marks_asked_for(effects).union(*((*e.needs, *e.forbids) for e in effects if e.effect_type in BUFFS))

    def entries(self, effects: Sequence[Effect], owner: Servant) -> list[dict[str, Any]]:
        entries = []
        for e in effects:
            buff = buff_entry(_buff(e, -1), self.asked)
            if not buff or e.target is T.SELF and not e.reaches(owner):
                continue
            if e.needs_field or e.needs_hp:
                raise ValueError(f"{owner.name}: the app does not know this condition of a passive: {e}")
            if e.turns > 0:
                buff["turns"] = BattleEngine._buff_turns(e)
            entry: dict[str, Any] = {"buff": buff}
            if e.target is not T.SELF:
                entry["target"] = e.target.value
                reached = [servant_id for servant_id, s in self.everyone.items() if e.reaches(s)]
                if len(reached) < len(self.everyone):
                    entry["only"] = reached
            entries.append(entry)
        return entries


class NotKnown(ValueError):
    """A new kind of condition. Somebody has to teach it to the app, but nobody else waits for that: the effect is left out."""


def same_places(effects: Sequence[Effect], full: Sequence[Effect]) -> list[Effect | None]:
    """The effects of a skill at some level next to `full`, those of all levels. None = only comes at another level."""
    left = list(effects)
    found = [left.pop(0) if left and (left[0].effect_type, left[0].target) == (e.effect_type, e.target) else None
             for e in full]
    if left:
        raise ValueError(f"these effects are not in the order of the other levels: {left}")
    return found


class _SkillBuffs:
    """What skills leave on somebody, and apart from that how they change NP and stars. A battle shows those on the screen,
    but a rehearsal does not. HP, charge and cooldowns are not in here."""

    SHOWN = (E.NP_CHARGE, E.NP_LOSS, E.STAR_GAIN, E.STAR_LOSS)
    UNCLEAR = (E.NP_ABSORB, E.NP_MULTIPLY)  # depend on the NP of somebody

    ENEMIES = (T.ONE_ENEMY, T.ALL_ENEMIES)
    BY_LEVEL = ("value", "probability", "hp_scale", "use_rate", "sub_effects")  # may differ from level to level
    BY_OVERCHARGE = {"value": "overchargedValues", "probability": "overchargedChance", "times": "overchargedTimes"}

    def __init__(self, starting: _StartingBuffs) -> None:
        self.everyone, self.asked = starting.everyone, starting.asked
        self.left_out: dict[str, str] = {}  # by what it is, and who has it

    def _try(self, e: Effect, levels: Sequence[Effect | None], full: Sequence[Effect], owner: Servant | None) -> dict[str, Any] | None:
        try:
            return self._entry(e, levels, full, owner)
        except NotKnown as error:
            self.left_out[f"{owner.name if owner else 'a Mystic Code'}: {e.effect_type.value}"] = str(error)
            return None

    def is_known(self, sk: Skill, owner: Servant | None) -> bool:
        """Whether the app can follow all of it. Otherwise nobody can expect the same of both."""
        kept, self.left_out = self.left_out, {}
        self.entries([sk], owner)
        found, self.left_out = self.left_out, kept
        return not found

    def entries(self, versions: Sequence[Skill], owner: Servant | None) -> list[dict[str, Any]]:
        """`versions`: the skill at all its levels. `owner`: None for a Mystic Code."""
        full = max((sk.effects for sk in reversed(versions)), key=len)
        by_place = zip(*(self._surer(same_places(sk.effects, full), owner) for sk in versions))
        return [entry for e, levels in zip(full, by_place) if e.effect_type not in INSTANT and (entry := self._try(e, levels, full, owner))]

    def shown(self, versions: Sequence[Skill], owner: Servant | None) -> tuple[list[dict[str, Any]], bool]:
        """Changes of NP and stars, and whether there are some that the app can't work out."""
        full = max((sk.effects for sk in reversed(versions)), key=len)
        found, is_partial = [], any(e.effect_type in self.UNCLEAR for e in full)
        for e, levels in zip(full, zip(*(same_places(sk.effects, full) for sk in versions))):
            if e.effect_type not in self.SHOWN:
                continue
            if e.per_state or e.max_stars is not None:  # as many times as there are such buffs, or up to so many stars
                is_partial = True
            elif entry := self._try(e, levels, full, owner):
                found.append(entry)
            else:
                is_partial = True
        return found, is_partial

    def np_entries(self, versions: Sequence[NoblePhantasm], owner: Servant) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """What an NP leaves before and after its damage. `versions`: the NP at all its levels.

        Not in here: what is over before anybody looks at the battle again, and what needs an instant death, because that
        is less likely than not."""
        split = len(versions[0].pre_effects)
        is_last = any(e.effect_type is E.FORCE_DEATH and e.target is T.SELF for e in versions[0].effects)
        grid = [[(*o.pre_effects, *o.effects) for level in OVERCHARGE_LEVELS for o in [n.at_overcharge(level)]] for n in versions]
        surer = [self._surer(row[0], owner) for row in grid]
        parts: tuple[list, list] = [], []
        for i, e in enumerate(grid[0][0]):
            full = grid[0][0][split:] if i >= split else grid[0][0][:split]
            if e.effect_type in INSTANT or 0 < e.turns <= 1 or is_last and e.target is T.SELF or (
                    (e.after_func or 0) > 0 and full[e.after_func - 1].effect_type is E.INSTANT_DEATH):
                continue
            if (entry := self._try(e, [row[i] for row in surer], full, owner)) is None:
                continue
            parts[i >= split].append(entry | self._overcharged([[effects[i] for effects in row] for row in grid]))
        return parts

    def _overcharged(self, grid: Sequence[Sequence[Effect]]) -> dict[str, Any]:
        """What changes with Overcharge. `grid`: one effect by NP level and Overcharge. Nothing may change with both."""
        found = {}
        for key, name in self.BY_OVERCHARGE.items():
            rows = [[getattr(e, key) for e in row] for row in grid]
            if any(len(set(row)) > 1 for row in rows):
                if any(row != rows[0] for row in rows):
                    raise ValueError(f"{key} changes with the NP level and with Overcharge: {grid[0][0]}")
                found[name] = [x if key == "times" else number(x) for x in rows[0]]
        same = {key: getattr(grid[0][0], key) for key in (*self.BY_LEVEL, *self.BY_OVERCHARGE)}
        if any(replace(e, **same) != grid[0][0] or e.hp_scale != row[0].hp_scale for row in grid for e in row):
            raise ValueError(f"the app does not know how this changes with Overcharge: {grid[0][0]}")
        return found

    @staticmethod
    def _surer(effects: Sequence[Effect | None], owner: Servant | None) -> list[Effect | None]:
        """With the chances that debuffs have after the same skill has raised the user's success rate (Hyde's stun), or has made
        the user immune to the next one, which then is a debuff of their own."""
        found, user, immune = [], owner and replace(owner, buffs=[]), 0
        for e in effects:
            if user and e and e.effect_type is E.DEBUFF_IMMUNE and e.target is T.SELF and e.probability >= 1:
                immune += e.times or 0
            elif immune and e and is_debuff(e) and e.effect_type not in INSTANT and e.target is T.SELF:
                immune, e = immune - 1, replace(e, probability=0.0)
            if user and e and e.effect_type is E.DEBUFF_CHANCE and e.target is T.SELF and e.reaches(user):
                user.buffs.append(_buff(e, -1))
            elif user and user.buffs and e and is_debuff(e) and e.effect_type not in INSTANT:
                rate = user.rate_for(E.DEBUFF_CHANCE, incoming_traits(e.effect_type, e.states), None)
                e = replace(e, probability=e.probability + rate)
            found.append(e)
        return found

    def _entry(self, e: Effect, levels: Sequence[Effect | None], full: Sequence[Effect], owner: Servant | None,
               ) -> dict[str, Any]:
        """Leaves out whatever is the default in SkillBuffEffect of ServantTables.kt, which also explains the keys."""
        known = [x or e for x in levels]
        if any(replace(x, **{key: getattr(e, key) for key in self.BY_LEVEL}) != e for x in known):
            raise ValueError(f"more than numbers changes with the level: {known}")
        if e.while_field or e.max_stars is not None or e.pick not in ("", "random", "first"):
            raise NotKnown(f"this condition of a skill: {e}")

        entry: dict[str, Any] = {"target": e.target.value.lower(), "type": e.effect_type.value, "value": number(e.value)}
        if len(values := by_level([number(x.value) for x in known])) > 1:
            entry["values"] = values
        if e.turns > 0:
            entry["turns"] = math.ceil(e.turns)  # the app only looks at whole turns
        if e.times is not None:
            entry["times"] = e.times
        if e.card:
            entry["card"] = e.card.value
        if e.versus and e.versus_all:
            entry["versusAll"] = True
        if e.sub_effects:
            entry["hasSubEffects"] = True
        if e.pick == "first":
            entry["onlyFirst"] = True
        share = 1 / FRONT_SIZE if e.pick == "random" else 1
        if (chance := by_level([number(x.probability * share) if x else 0.0 for x in levels])) != [1.0]:
            entry["chance"] = chance
        if any(x.hp_scale for x in known):
            entry["hpScale"] = by_level([[number(v) for v in x.hp_scale] for x in known])
        if e.choice is not None:
            entry["choice"] = e.choice
        if e.effect_type is E.FIELD_ADD:
            entry["addsField"] = list(e.grants)
        if e.min_stars:
            entry["minStars"] = e.min_stars
        for key, listed in {
            "versus": e.versus, "on": e.on, "whileField": e.needs_field, "roll": e.roll, "needsHp": e.needs_hp,
            "whileHas": e.while_has, "whileHp": e.while_hp, "perState": e.per_state, "marks": sorted(_buff(e, -1).marks & self.asked),
        }.items():
            if listed:
                entry[key] = list(listed)
        return entry | self._reached(e, owner) | self._depends(e, full)

    def _reached(self, e: Effect, owner: Servant | None) -> dict[str, Any]:
        """Which of its targets the effect passes over. The traits of enemies are not known to the app."""
        found: dict[str, Any] = {key: list(names) for key in ("needs", "forbids") if (names := getattr(e, key))}
        if e.target not in self.ENEMIES and (found or e.needs_any):
            by_nature = replace(e, needs_hp=())
            if e.target is T.SELF:
                reached, limited = [], not by_nature.reaches(owner)
            else:
                reached = [servant_id for servant_id, s in self.everyone.items() if by_nature.reaches(s)]
                limited = len(reached) < len(self.everyone)
            if limited:
                found["only"] = reached
        return found

    def _depends(self, e: Effect, full: Sequence[Effect]) -> dict[str, Any]:
        """Conditions on an earlier effect of the same skill, as something that can be told before the skill is used."""
        if not e.after_func:
            return {}
        before = full[abs(e.after_func) - 1]
        if e.after_func > 0 and before.effect_type is E.CHECK and e.after_who == "any" and before.target is T.ALL_ALLIES:
            return {"onlyWith": [servant_id for servant_id, s in self.everyone.items() if before.reaches(s)]}
        if e.after_func > 0 and before.effect_type is E.BUFF_CLEAR and e.after_who == "same" and not e.needs:
            return {"needs": list(before.removes or (BUFF_STATE,))}  # there has to be something to remove
        if e.after_func > 0 and before.effect_type not in INSTANT and before.probability >= 1 and before.target is e.target:
            return {}  # that one always works
        raise NotKnown(f"what {e} depends on: {before}")


def servant_entry(
    record: dict[str, Any], probe: _NpProbe, starting: _StartingBuffs, lasting: _SkillBuffs,
) -> dict[str, Any]:
    def by_levels(d: dict[str, Any]) -> list[Servant]:
        return [build_servant(d, np_level=min(level, NP_LEVELS[-1]), skill_levels=(level,) * 3) for level in SKILL_LEVELS]

    def phantasms(levels: Sequence[Servant]) -> dict[str, Any]:
        """Its own NP, then those that skills can change it to"""
        found: dict[str, Any] = {"np_gain": number(levels[0].np_gain)}
        if card_np := {CARDS[c]: number(v) for c, v in levels[0].card_np_gain.items() if c in CARDS}:
            found["card_np_gain"] = card_np
        return found | {"nps": [probe.entry(n, levels[0]) for n in zip(*((v.noble_phantasm, *v.np_variants) for v in levels[:len(NP_LEVELS)]))]}

    versions = by_levels(record)
    s = versions[0]
    entry: dict[str, Any] = {
        "id": record["id"], "no": record["collectionNo"], "name": s.name, "class": s.class_name,
        "rarity": record["rarity"], "hp": s.max_hp, "atk": s.atk, "deck": [CARDS[c] for c in s.deck],
        "star_weight": number(s.star_weight), **phantasms(versions),
        "card_hits": {CARDS[c]: len(h) for c, h in s.hits.items() if c in CARDS},
        "skills": [skill_entry(k, lasting, s) for k in zip(*(v.skills for v in versions))],
        "passives": starting.entries(s.passives, s),
    }
    if s.attribute:
        entry["attribute"] = s.attribute
    skills, nps = versions_of(record)
    if skills:
        entry["skill_versions"] = {str(i): [skill_entry([v.skills[i] for v in levels], lasting, levels[0]) for levels in map(by_levels, some)]
                                   for i, some in skills.items()}
    if nps:
        entry["np_versions"] = [phantasms(by_levels(d)) for d in nps]
    return entry


def class_table() -> dict[str, dict[str, float]]:
    """With the classes of servants that the simulator has no rules for"""
    new = atlas_cards.load(atlas_cards.CLASSES)
    return CLASS_AFFINITY | {
        a: CLASS_AFFINITY.get(a, {}) | {d: v for d, v in row.items() if a in new["attack"] or d in new["attack"]}
        for a, row in new["affinity"].items()}


def alias_entries(records: Sequence[dict[str, Any]]) -> dict[str, int]:
    """Preset keys and nicknames -> servant id. Presets have the skills of another server; the app gets the NA ones."""
    ids = {key: next(d["id"] for d in records if d["collectionNo"] == preset["collectionNo"])
           for key, preset in _PRESETS.items()} | {alias: STORY_FORMS[key]["id"] for alias, key in STORY_ALIASES.items()}
    for alias, spec in ALIASES.items():
        if spec not in _PRESETS:
            s = find_servant(spec)
            ids[alias] = next(d["id"] for d in records if (d["name"], d["className"]) == (s.name, s.class_name))
        else:
            ids.setdefault(alias, ids[spec])
    return ids


def build_tables() -> dict[str, Any]:
    records = table_records()
    anyone = parse_servant(records[0])
    starting = _StartingBuffs(records)
    lasting = _SkillBuffs(starting)
    probe = _NpProbe(anyone, lasting)
    tables = {
        # The app refuses tables that were made for another model input
        "obs_dim": OBS_DIM, "num_actions": NUM_ACTIONS, "max_turns": MAX_TURNS, "max_waves": MAX_WAVES,
        "class_affinity": class_table(),  # attacker -> defender; 1 for pairs that are not listed
        "mystic_codes": {key: {"name": mc.name, "skills": [skill_entry([sk], lasting, None) for sk in mc.skills]}
                         for key, mc in MYSTIC_CODES.items()},
        "craft_essences": {
            key: {"name": ce.name, "hp": ce.hp, "atk": ce.atk, "np": ce.starting_np,
                  "effects": starting.entries(ce.effects, anyone)}
            for key, ce in CRAFT_ESSENCES.items()},
        "aliases": alias_entries(records),
        "servants": [servant_entry(d, probe, starting, lasting) for d in records],
    }
    for what, why in lasting.left_out.items():
        print(f"LEFT OUT, the app does not know it: {what}. {why[:300]}")
    return tables


# ---------- battles ----------

class Roster:
    """Servants for the test battles that still know their Atlas id, which the simulator does not keep."""

    def __init__(self) -> None:
        self.records = simulated(owned_records())  # what random parties are made of
        self._by_id = {d["id"]: d for d in table_records()}
        self._ids: dict[int, tuple[int, Servant]] = {}
        for record, s in zip(self.records, get_servant_pool("atlas_na_all"), strict=True):
            self._note(record, s)

    def _note(self, record: dict[str, Any], s: Servant) -> Servant:
        # All copies that the engine and the environment make share this dict. Keeping `s` keeps its address taken.
        self._ids[id(s.hits)] = record["id"], s
        return s

    def id_of(self, s: Servant) -> int:
        return self._ids[id(s.hits)][0]

    def record(self, servant_id: int) -> dict[str, Any]:
        return self._by_id[servant_id]

    def get(self, servant_id: int, ce: str | None = None, **growth: Any) -> Servant:
        record = self.record(servant_id)
        s = self._note(record, parse_servant(record, **growth))
        return equip_ce(s, ce) if ce else s

    def raised(self, rng: np.random.Generator, size: int = 6) -> list[Servant]:
        """Random servants at random levels, as on a real account."""
        ces = [None, *CRAFT_ESSENCES]
        return [self.get(
            self.records[int(i)]["id"], ce=ces[int(rng.integers(len(ces)))], np_level=int(rng.integers(1, 6)),
            skill_levels=[int(lv) for lv in rng.integers(1, 11, size=3)], level_scale=float(rng.uniform(0.15, 1.25)),
            fou_atk=int(rng.integers(0, 101)) * 10, fou_hp=int(rng.integers(0, 101)) * 10,
            append2_level=int(rng.integers(0, 11)),
        ) for i in rng.choice(len(self.records), size=size, replace=False)]


def _unit(u: Combatant, start: bool = False) -> dict[str, Any]:
    if start:  # nothing but passives and CEs so far, and the app has to know those by itself
        return {"hp": u.hp}
    asked = marks_asked_for(u.buffs)
    return {"hp": u.hp, "buffs": [entry for b in u.buffs if (entry := buff_entry(b, asked))]}


def _ally(s: Servant, roster: Roster, start: bool) -> dict[str, Any]:
    """Growth and stats are left out where they are those in the tables."""
    record = roster.record(roster.id_of(s))
    out = {"id": record["id"], "np": s.np, "cooldowns": list(s.cooldowns), **_unit(s, start)}
    if s.ce:
        out["ce"] = next(key for key, ce in CRAFT_ESSENCES.items() if ce is s.ce)
    if s.max_hp != record["hpMax"] + (s.ce.hp if s.ce else 0):
        out["max_hp"] = s.max_hp
    if s.atk != record["atkMax"] + (s.ce.atk if s.ce else 0):
        out["atk"] = s.atk
    if s.np_level != 1:
        out["np_level"] = s.np_level
    if s.skill_levels != (10, 10, 10):
        out["skill_levels"] = list(s.skill_levels)
    if in_use := next(i for i, n in enumerate((s.own_np, *s.np_variants)) if n is s.noble_phantasm):
        out["np_in_use"] = in_use
    return out


def battle_state(env: FGOSimEnv, roster: Roster, start: bool = False) -> dict[str, Any]:
    """Everything the app has to know. `start`: nobody has done anything yet, so buffs are left for the app to find."""
    eng = env.eng
    return {
        "over": eng.state != "ongoing", "turn": eng.turn, "wave": eng.wave_idx + 1, "waves": len(eng.waves),
        "unassigned_stars": eng.stars, "field": sorted(eng.field_traits),
        "front": [_ally(s, roster, start) for s in eng.party], "reserve": [_ally(s, roster, start) for s in eng.reserve],
        "enemies": [{"class": e.class_name, "max_hp": e.max_hp, "charge": e.charge, "max_charge": e.charge_max, **_unit(e)}
                    for e in eng.enemies],
        "target": eng.target_idx, "target_switched": env.target_switched_this_turn,
        "mystic_code": env.mystic_code_key if eng.mystic_code else None, "master_cooldowns": list(eng.master_cooldowns),
        "order_change_allowed": not env.story_disable_order_change,
        "hand": [{"slot": c.servant_idx, "card": CARDS[c.card_type], "stars": c.stars} for c in eng.hand],
        "selected": [(FIRST_CARD if c.kind == "card" else FIRST_NP) + c.index for c in env.selected_cards],
    }


def play(env: FGOSimEnv, seed: int) -> Iterator[int]:
    """A battle of random legal actions. Yields the number of actions so far, before each of them and at the end."""
    rng = np.random.default_rng(seed)
    env.reset(seed=seed)
    step = 0
    while not env.truncated:  # a battle cut short after 30 turns is nothing the app can meet
        yield step
        if env.terminated:
            return
        env.step(int(rng.choice(np.flatnonzero(env.action_masks()))))
        step += 1


def make_case(name: str, env: FGOSimEnv, roster: Roster, step: int) -> dict[str, Any]:
    return {"name": name, "state": battle_state(env, roster, start=step == 0),
            "obs": [number(x) for x in env._get_obs()], "mask": env.action_masks().tolist()}


def _named(*party: tuple[int, str] | int, **kw: Any) -> Callable[[Roster, int], FGOSimEnv]:
    """Battles of these servants: ids, or (id, CE)."""
    def make(roster: Roster, seed: int) -> FGOSimEnv:
        members = [roster.get(*p) if isinstance(p, tuple) else roster.get(p) for p in party]
        return FGOSimEnv(custom_party=members, **kw)
    return make


def _random(**kw: Any) -> Callable[[Roster, int], FGOSimEnv]:
    return lambda roster, seed: FGOSimEnv(**{"pool_mode": "atlas_na_all", "ce_prob": 0.7, "field_prob": 0.3} | kw)


def _raised(**kw: Any) -> Callable[[Roster, int], FGOSimEnv]:
    return lambda roster, seed: FGOSimEnv(custom_party=roster.raised(np.random.default_rng(seed)), **kw)


def _beside_a_sleeper(roster: Roster, seed: int) -> FGOSimEnv:
    """Chen Gong with an ally whom Oberon has put to sleep for good, which takes too much luck to come by."""
    asleep = Effect(E.STUN, 0, -1, states=("buffSleep", NOT_SACRIFICED))
    return FGOSimEnv(custom_party=[roster.get(CHEN_GONG, "kaleidoscope_mlb"), replace(roster.get(CU), passives=(asleep,))])


def _front(env: FGOSimEnv) -> list[Servant]:
    return [s for s in env.eng.party if s.alive]


def _first_card(env: FGOSimEnv) -> CardType | None:
    """Type of the first chosen card if it is not an NP."""
    first = env.selected_cards[0]
    return env.eng.hand[first.index].card_type if first.kind == "card" else None


def _carries(units: Sequence[Combatant], *kinds: E) -> bool:
    return any(u.has(kind) for u in units for kind in kinds)


def _conditional(env: FGOSimEnv, *conditions: str, counts: bool) -> bool:
    """Whether a buff with one of these conditions is there and counts, or does not."""
    return any(getattr(b, c) and b.effect_type in BUFFS and s.active(b) is counts
               for s in _front(env) for b in s.buffs for c in conditions)


CU, AESC, PASSIONLIP, KINGPROTEA, FIRST_HASSAN, CAREN, CNOC = 300100, 505300, 1000100, 1000900, 602500, 901100, 2501200
CHEN_GONG, SPACE_ISHTAR, BB_DUBAI, EMIYA, MORIARTY, SEMIRAMIS, ELISABETH_BRAVE, HAKUNO = (
    504400, 1100900, 2300600, 200100, 202300, 603200, 101000, 2300700)
GAWAIN, YU_LANCER, NEMO, ARCHETYPE_EARTH, SOLOMON = 100700, 304400, 403700, 2300500, 9935530
MASH_PART_1 = STORY_FORMS["mash_base"]["id"]

# (name, how to set the battle up, what to look for). The first moment that fits in a series of random battles is taken.
SITUATIONS: tuple[tuple[str, Callable[[Roster, int], FGOSimEnv], Callable[[FGOSimEnv], bool]], ...] = (
    ("start of a battle", _random(ce_prob=1.0), lambda env: True),
    ("start with raised servants", _raised(), lambda env: True),
    ("start with a support that has no skills", _named(SOLOMON, CU, AESC), lambda env: True),
    ("raised servants later on", _raised(), lambda env: env.eng.turn > 3 and len(env.eng.reserve) > 1),
    ("Buster card chosen first", _random(),
     lambda env: len(env.selected_cards) == 1 and _first_card(env) is CardType.BUSTER and env.eng.turn > 1),
    ("Quick card chosen first", _random(), lambda env: len(env.selected_cards) == 2 and _first_card(env) is CardType.QUICK),
    ("NP chosen first", _random(meta_prob=1.0, ce_prob=1.0),
     lambda env: len(env.selected_cards) == 2 and env.selected_cards[0].kind == "np"),
    ("after an Order Change", _random(), lambda env: env.eng.master_cooldowns[2] > 0 and env.eng.turn > 1),
    ("Order Change forbidden", _random(disable_order_change=True), lambda env: env.eng.turn == 2),
    ("target switched", _random(fixed_total_waves=3), lambda env: env.target_switched_this_turn and env.eng.wave_idx == 1),
    ("story boss", _random(story_boss_prob=1.0),
     lambda env: any(e.bars_broken for e in env.eng.enemies) and bool(env.eng.field_traits)),
    ("demon god pillar", _random(custom_waves=[[
        Enemy(name="", class_name="demonGodPillar", max_hp=900_000, atk=9000, charge_max=5),
        Enemy(name="", class_name="beastIIIR", max_hp=300_000, atk=9000)]]), lambda env: env.eng.turn == 3),
    ("empty slot in front", _random(), lambda env: len(_front(env)) == 2 and env.eng.turn > 1),
    ("stunned or sealed servant", _random(),
     lambda env: _carries(_front(env), E.STUN, E.CHARM) or _carries(_front(env), E.SKILL_SEAL, E.NP_SEAL)),
    ("enemy stunned with less defence", _random(),
     lambda env: any(e.alive and e.stunned and e.has(E.DEF_DOWN) for e in env.eng.enemies)),
    ("dodging and drawing attacks", _random(),
     lambda env: _carries(_front(env), E.EVADE, E.INVULN) and _carries(_front(env), E.TAUNT, E.GUTS)),
    ("buffs that depend on HP", _named(CU, AESC, PASSIONLIP),
     lambda env: _conditional(env, "while_hp", counts=True) and _conditional(env, "while_hp", counts=False)
     and _conditional(env, "hp_scale", counts=True)),
    ("start with a debuff that a passive depends on", _named((CAREN, "black_grail_mlb"), CU, AESC), lambda env: True),
    ("buffs that depend on other buffs", _named(KINGPROTEA, FIRST_HASSAN, CAREN, CNOC),
     lambda env: _conditional(env, "per_state", counts=True) and _conditional(env, "while_has", counts=False)),
    ("skills on a fitting field",
     _named(GAWAIN, YU_LANCER, NEMO, ARCHETYPE_EARTH, custom_field_traits=("fieldSunlight", "fieldShore")),
     lambda env: env.eng.turn == 2),
    ("the same skills on another field",
     _named(ARCHETYPE_EARTH, YU_LANCER, NEMO, GAWAIN, custom_field_traits=("fieldShore", "milleniumCastle")),
     lambda env: env.eng.turn == 2),
    ("changed NPs", _named(SPACE_ISHTAR, EMIYA, BB_DUBAI),
     lambda env: sum(s.noble_phantasm is not s.own_np for s in _front(env)) >= 2),
    ("NP without anybody to sacrifice", _named((CHEN_GONG, "kaleidoscope_mlb")), lambda env: True),
    ("NP with an ally that cannot be sacrificed", _beside_a_sleeper,
     lambda env: env.eng.turn == 2 and len(_front(env)) == 2 and env.eng.party[0].np >= 100),
    ("skills with a price", _named(MORIARTY, SEMIRAMIS, ELISABETH_BRAVE, HAKUNO),
     lambda env: 8 <= env.eng._held_stars() < 10 and env.eng.turn > 1 and not env.selected_cards),
    ("Mystic Code: Chaldea", _random(mystic_code_key="chaldea"), 
     lambda env: any(env.eng.master_cooldowns) and env.eng.turn == 2),
    ("Mystic Code: Mage's Association", _random(mystic_code_key="mages_association"),
     lambda env: env.eng.master_cooldowns[1] > 0),
    ("no Mystic Code", _random(mystic_code_key="none"), lambda env: env.eng.turn == 2),
    ("battle won", _random(meta_prob=1.0, farming_prob=1.0), lambda env: env.eng.state == "win"),
    ("Mash of Part 1 with a skill for one ally", _named(MASH_PART_1, CU, AESC),
     lambda env: env.eng.turn > 1 and not env.selected_cards and len(_front(env)) == 3
     and env.eng.party[0].cooldowns[1] == 0 < env.eng.party[0].cooldowns[0]),
)


def find_case(name: str, make: Callable[[Roster, int], FGOSimEnv], wanted: Callable[[FGOSimEnv], bool],
              roster: Roster, tries: int = 500) -> dict[str, Any]:
    for seed in range(tries):
        env = make(roster, seed)
        for step in play(env, seed):
            if wanted(env):
                return make_case(name, env, roster, step)
    raise RuntimeError(f"no battle found for {name!r}")


def random_cases(count: int, roster: Roster, seed: int = 0) -> Iterator[dict[str, Any]]:
    """`count` moments from battles of all kinds, about one in eight actions."""
    rng = np.random.default_rng(seed)
    codes = [*MYSTIC_CODES, "none"]
    found = battle = 0
    while found < count:
        battle += 1
        common = dict(mystic_code_key=codes[int(rng.integers(len(codes)))] if rng.random() < 0.5 else "combat_uniform",
                      break_bar_prob=0.3, disable_order_change=bool(rng.random() < 0.1), farming_prob=0.3)
        if rng.random() < 0.5:
            picked = rng.choice(len(TRAINING_FIELD_TRAITS), size=int(rng.integers(0, 3)), replace=False)
            env = _raised(custom_field_traits=[TRAINING_FIELD_TRAITS[int(i)] for i in picked], **common)(
                roster, int(rng.integers(2**31)))
        else:
            env = _random(meta_prob=0.4, append_prob=0.3, story_boss_prob=0.2, **common)(roster, 0)
        for step in play(env, int(rng.integers(2**31))):
            if step == 0 or env.terminated or rng.random() < 0.125:
                yield make_case(f"random battle {battle}, action {step}", env, roster, step)
                found += 1
                if found == count:
                    return


def build_cases(random_count: int = 0) -> dict[str, Any]:
    roster = Roster()
    cases = [find_case(name, make, wanted, roster) for name, make, wanted in SITUATIONS]
    return {"cases": cases + list(random_cases(random_count, roster))}


# ---------- skills ----------

class _LikelyDice:
    """Lets an effect through if it is more likely to work than not, which is also what the app assumes."""

    @staticmethod
    def random() -> float:
        return 0.5


NP_BEFORE = 100.0  # so that some can be lost, and gained without reaching the end of the gauge


def buff_case(eng: BattleEngine, parts: Sequence[Sequence[Effect]], user: int | None, asked: set[str], rng: np.random.Generator,
              passed: int = 0) -> dict[str, Any]:
    """These effects in the battle that `eng` has just started, with everything else left to chance. `parts`: a skill, or
    what an NP does before and after its damage. `passed`: turns that have passed when somebody looks."""
    fields = sorted({t for effects in parts for e in effects for t in e.needs_field})
    field = [t for t in fields if rng.random() < 0.5]
    options = 1 + max((e.choice for effects in parts for e in effects if e.choice is not None), default=0)
    ally, target, choice, stars = (int(rng.integers(n)) for n in (FRONT_SIZE, FRONT_SIZE, options, 51))
    # A skill that changes the field starts from what it was at first
    eng._base_field, eng.field_traits, eng.rng = frozenset(field), set(field), _LikelyDice()
    eng.hand = [CommandCard(0, CardType.BUSTER, stars)]
    front = list(eng.party)  # a copy, so that nothing is done to the cards
    for s in front:
        s.np = NP_BEFORE
    gained = 0
    for effects in parts:
        gained += eng._apply_effects(effects, None if user is None else front[user], front, eng.enemies, front[ally],
                                     eng.enemies[target], [], choice=choice if options > 1 else None)

    def buffs(unit: Combatant) -> list[dict[str, Any]]:
        entries = []
        for b in unit.buffs:
            if (entry := buff_entry(b, asked)) and not 0 < math.ceil(b.turns) <= passed:
                if "value" in entry:
                    entry["value"] = number(b.value)
                if "hp_scale" in entry:
                    entry["hp_scale"] = [number(v) for v in b.hp_scale]
                if b.turns > 0:
                    entry["turns"] = math.ceil(b.turns) - passed
                entries.append(entry)
        return entries

    return {"ally": ally, "target": target, "choice": choice, "stars": stars, "field": field,
            "np_gained": [number(s.np - NP_BEFORE) for s in front], "stars_gained": gained,
            "front_buffs": [buffs(s) for s in front], "enemy_buffs": [buffs(e) for e in eng.enemies]}


def build_skill_cases(seed: int = 0) -> dict[str, Any]:
    """Every skill once, next to random allies. Passives are left out, because the tables have those on their own."""
    rng = np.random.default_rng(seed)
    records = table_records()
    starting = _StartingBuffs(records)
    asked, lasting = starting.asked, _SkillBuffs(starting)
    waves = [[Enemy(name="", class_name="saber", max_hp=10**6, atk=1) for _ in range(FRONT_SIZE)]]
    eng = BattleEngine(enable_logging=False)
    cases, unknown = [], []

    def battle(ids: Sequence[int], level: int, code: str | None = None) -> None:
        party = [replace(build_servant(records[i], np_level=NP_LEVELS[-1], skill_levels=(level,) * 3), passives=())
                 for i in ids]
        eng.reset(party, waves, seed=0, mystic_code=MYSTIC_CODES.get(code))

    for i, record in enumerate(records):
        others = [int(k) for k in rng.choice(len(records), size=FRONT_SIZE - 1, replace=False)]
        user, level = i % FRONT_SIZE, SKILL_LEVELS[i % len(SKILL_LEVELS)]
        ids = [*others[:user], i, *others[user:]]
        for k in range(len(build_servant(record).skills)):
            battle(ids, level)
            case = {"name": f"{record['name']}, skill {k + 1}", "front": [records[j]["id"] for j in ids], "user": user,
                    "skill": k, "level": level} | buff_case(eng, [eng.party[user].skills[k].effects], user, asked, rng)
            if lasting.is_known(build_servant(record).skills[k], build_servant(record)):
                cases.append(case)
            else:
                unknown.append([record["id"], k])
    for key, code in MYSTIC_CODES.items():
        for k, skill in enumerate(code.skills):
            if any(e.effect_type is E.ORDER_CHANGE for e in skill.effects):
                continue
            ids = [int(j) for j in rng.choice(len(records), size=FRONT_SIZE, replace=False)]
            battle(ids, SKILL_LEVELS[-1], key)
            cases.append({"name": f"{code.name}, skill {k + 1}", "front": [records[j]["id"] for j in ids], "mystic_code": key,
                          "skill": k} | buff_case(eng, [skill.effects], None, asked, rng))
    return {"unknown": unknown, "cases": cases}


def build_np_cases(seed: int = 0) -> dict[str, Any]:
    """Every NP once at some level and Overcharge, as the skills above, and seen when the turn is over."""
    rng = np.random.default_rng(seed)
    records = table_records()
    asked = _StartingBuffs(records).asked
    waves = [[Enemy(name="", class_name="saber", max_hp=10**6, atk=1) for _ in range(FRONT_SIZE)]]
    eng = BattleEngine(enable_logging=False)
    cases = []
    for i, record in enumerate(records):
        others = [int(k) for k in rng.choice(len(records), size=FRONT_SIZE - 1, replace=False)]
        user, level = i % FRONT_SIZE, NP_LEVELS[i % len(NP_LEVELS)]
        ids = [*others[:user], i, *others[user:]]
        party = [replace(build_servant(records[j], np_level=level), passives=()) for j in ids]
        for k, np_ in enumerate((party[user].noble_phantasm, *party[user].np_variants)):
            eng.reset(party, waves, seed=0)
            overcharge = int(rng.choice(OVERCHARGE_LEVELS))
            np_ = np_.at_overcharge(overcharge)
            case = buff_case(eng, [np_.pre_effects, np_.effects], user, asked, rng, passed=1)
            del case["np_gained"], case["stars_gained"]  # the screen shows those before anybody asks again
            cases.append({"name": f"{record['name']}, NP {k + 1}", "front": [records[j]["id"] for j in ids], "user": user,
                          "np": k, "level": level, "overcharge": overcharge} | case)
    return {"cases": cases}


# ---------- files ----------

def write_json(path: Path, data: dict[str, Any]) -> int:
    """Compact, but with a line for every entry of a list, so that changes can be read. Returns the size in bytes."""
    def dump(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    blocks = [f"{dump(key)}:[\n" + ",\n".join(map(dump, value)) + "\n]" if isinstance(value, list) else
              f"{dump(key)}:{dump(value)}" for key, value in data.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.write_bytes(("{\n" + ",\n".join(blocks) + "\n}\n").encode("utf-8"))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tables", type=Path, default=TABLES_PATH)
    parser.add_argument("--cases", type=Path, default=CASES_PATH)
    parser.add_argument("--skill-cases", type=Path, default=SKILL_CASES_PATH)
    parser.add_argument("--np-cases", type=Path, default=NP_CASES_PATH)
    parser.add_argument("--random-cases", type=int, default=0, help="this many more battles for the parity check")
    args = parser.parse_args(argv)

    tables = build_tables()
    size = write_json(args.tables, tables)
    print(f"{args.tables}: {len(tables['servants'])} servants, {size:,} bytes")
    cases = build_cases(args.random_cases)
    size = write_json(args.cases, cases)
    print(f"{args.cases}: {len(cases['cases'])} battles, {size:,} bytes")
    cases = build_skill_cases()
    size = write_json(args.skill_cases, cases)
    print(f"{args.skill_cases}: {len(cases['cases'])} skills, {size:,} bytes")
    cases = build_np_cases()
    size = write_json(args.np_cases, cases)
    print(f"{args.np_cases}: {len(cases['cases'])} NPs, {size:,} bytes")


if __name__ == "__main__":
    main()
