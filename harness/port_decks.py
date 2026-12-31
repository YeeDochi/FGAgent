"""Writes what the app needs to rate parties: raw numbers of the servants, craft essences and battles.

    python -m harness.port_decks assets android/app/src/main/assets
    python -m harness.port_decks samples android/scripts/src/test/resources/decks

`deck_net.py` turns a party into the numbers its network takes, and `deck_builder.py` has the rules of thumb that parties
start from. The app has both in Kotlin (`fgagent/decks`). `samples` writes parties with the numbers that Python gets for
them, so that the tests there can compare. Run both again after a change of the simulator, of deck_net.py or deck_builder.py.

Servants and craft essences are those of `atlas_cards`, with every version of their skills and Noble Phantasms. The account says
which one a servant has, at which level it really is and what Fous have added. `load_roster` of the simulator has no words for
that, so `real_growth` puts it there for the samples.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sheba import deck_builder as db  # noqa: E402
from sheba import deck_net as dn  # noqa: E402
from trismegistus import orchestrator as orc  # noqa: E402
from simulator import CRAFT_ESSENCES, CardType, Effect, Enemy, Servant, load_quest  # noqa: E402
from simulator import formulas as F  # noqa: E402
from simulator import models, story_db  # noqa: E402
from simulator.models import EffectType  # noqa: E402
from simulator.quests import load_quest_field, load_quest_rules  # noqa: E402
from simulator.servant_pool import _PASSIVE_TARGETS, parse_effects, parse_servant  # noqa: E402

from . import atlas_cards, party_plan, quest_row, side_quests, story_party  # noqa: E402
from .atlas_cards import Upgrades  # noqa: E402
from .account_scan import SIMULATED_CES  # noqa: E402
from .mock_battle import quests, story_battles  # noqa: E402
from .party_plan import Member, cost_limit, servant_number  # noqa: E402
from .spirit_list import default_matcher  # noqa: E402
from .story_battles import _is_limited  # noqa: E402
from .story_battles import load_battles as story_battles_of_the_db  # noqa: E402

NET = ROOT / "models" / "deck_net.onnx"  # the party model that the app comes with
ALL = (CardType.BUSTER, CardType.ARTS, CardType.QUICK, CardType.EXTRA)
# What the encoder and the rules of thumb look at. Everything else is left out, and so are effects that neither knows.
KNOWN = {*dn._EFFECT_KIND, *db._SUPPORT_VALUE, *db._SUPPORT_FLAT}
# Name in the file -> (field of Effect, what is left out)
FIELDS: dict[str, tuple[str, Any]] = {
    "value": ("value", 0), "turns": ("turns", 0), "chance": ("probability", 1.0), "useRate": ("use_rate", 1.0),
    "versus": ("versus", ()), "versusAll": ("versus_all", False), "needs": ("needs", ()), "needsField": ("needs_field", ()),
    "whileField": ("while_field", ())}


def _plain(value: Any) -> Any:
    """Floats without the noise of their calculation: 0.30000000000000004 -> 0.3, and 3.0 -> 3."""
    if isinstance(value, tuple):
        return [_plain(v) for v in value]
    if isinstance(value, float) and not isinstance(value, bool):
        return int(value) if value == int(value) else value
    return value


def _effect(e: Effect) -> dict[str, Any]:
    out = {"type": e.effect_type.name, "target": e.target.name}
    out |= {name: _plain(v) for name, (field, usual) in FIELDS.items() if (v := getattr(e, field)) != usual}
    if e.roll:
        out["share"] = _plain(e.roll[1] - e.roll[0])  # of several things that can happen
    return out


def _effects(effects: Sequence[Effect]) -> list[dict[str, Any]]:
    """`other` = belongs to another option of the skill than the one that the battles use."""
    option = min((e.choice for e in effects if e.choice is not None), default=None)
    return [_effect(e) | ({"other": True} if e.choice not in (None, option) else {}) for e in effects if e.effect_type in KNOWN]


def _levels(rows: list[Any]) -> Any:
    """The same thing at every level -> once, with a list where the levels differ. ["=", a, b, ...] is such a list."""
    if all(r == rows[0] for r in rows):
        return rows[0]
    if all(isinstance(r, dict) for r in rows) and len({tuple(sorted(r)) for r in rows}) == 1:
        return {k: _levels([r[k] for r in rows]) for k in rows[0]}
    if all(isinstance(r, list) for r in rows) and len({len(r) for r in rows}) == 1:
        return [_levels([r[i] for r in rows]) for i in range(len(rows[0]))]
    return ["=", *rows]


def _phantasm(s: Servant) -> dict[str, Any]:
    n = s.noble_phantasm
    out: dict[str, Any] = {"card": n.card_type.name, "mult": _plain(n.damage_mult), "aoe": n.is_aoe, "before": _effects(n.pre_effects),
                           "after": _effects(n.effects)}
    if n.special_traits:
        out |= {"special": _plain(n.special_mult), "traits": list(n.special_traits), "own": n.special_own, "all": n.special_all}
    return out


# Append skills: 2 (NP at the start) and 5 (cooldowns) have inputs of their own, and nothing looks at Extra attacks, which 1 is for
PASSIVE_APPENDS = (3, 4)


@lru_cache(maxsize=1)
def _records() -> dict[int, dict[str, Any]]:
    return {r["collectionNo"]: r for r in atlas_cards.load(atlas_cards.SERVANTS)}


@lru_cache(maxsize=4096)
def _build(number: int, done: Upgrades | None = None, np_level: int = 1, skill_levels: tuple[int, ...] = (10, 10, 10),
           append2_level: int = 0, append5_level: int = 0, others: tuple[int, int] = (0, 0)) -> Servant:
    """`others`: levels of the append skills 3 and 4, which work like passive skills"""
    record = _records()[number]
    now = atlas_cards.with_upgrades(record, done or atlas_cards.korea(record))
    s = parse_servant(now, np_level=np_level, skill_levels=skill_levels, append2_level=append2_level, append5_level=append5_level)
    more = [e for n, level in zip(PASSIVE_APPENDS, others, strict=True) if level for e in _append(number, n, level)]
    return atlas_cards.own_class(replace(s, passives=(*s.passives, *more)))


def _append(number: int, n: int, level: int) -> list[Effect]:
    functions = [f | {"svals": [f["svals"][level - 1]]} for f in _records()[number]["appends"].get(str(n), ())]
    return parse_effects(functions, _PASSIVE_TARGETS, [], live_conditions=True)


def servant(number: int) -> dict[str, Any]:
    """`skills` and `np` are the versions that are out in Korea. `skillVersions` (from skill 1) and `npVersions` have those of
    everybody with upgrades, by how many are done."""
    record = _records()[number]
    korea = atlas_cards.korea(record)

    def skill(i: int, done: Upgrades) -> dict[str, Any]:
        levels = [_build(number, done, skill_levels=(level,) * 3).skills[i] for level in range(1, 11)]
        return {"cooldown": _levels([s.cooldown for s in levels]), "effects": _levels([_effects(s.effects) for s in levels])}

    def phantasm(done: Upgrades) -> dict[str, Any]:
        levels = [_build(number, done, np_level=level) for level in range(1, 6)]
        return {"npGain": _levels([_plain(x.np_gain) for x in levels]),
                "cardNpGain": _levels([{c.name: _plain(v) for c, v in x.card_np_gain.items()} for x in levels]),
                "np": _levels([_phantasm(x) for x in levels])}

    s = _build(number, korea)
    skill_versions = {str(i + 1): [skill(i, korea.with_skill(i, done)) for done in range(count)]
                      for i, count in atlas_cards.skill_versions(record).items()}
    np_versions = [phantasm(replace(korea, np=done)) for done in range(len(record["npVersions"]))]
    return {
        "number": number, "name": s.name, "className": s.class_name, "rarity": record["rarity"], "isInKorea": record["isInKorea"],
        "attribute": s.attribute,
        "traits": sorted(s.identity()), "atk": s.atk, "hp": s.max_hp, "atkByLevel": record["atkGrowth"], "hpByLevel": record["hpGrowth"],
        "deck": [c.name for c in s.deck], "hits": {c.name: len(s.hits[c]) for c in ALL}, **phantasm(korea),
        "skills": [skill(i, korea) for i in range(len(s.skills))], **({"skillVersions": skill_versions} if skill_versions else {}),
        **({"npVersions": np_versions} if np_versions else {}), "passives": _effects(s.passives),
        "appends": {str(n): _levels([_effects(_append(number, n, level)) for level in range(1, 11)]) for n in PASSIVE_APPENDS}}


def servants() -> list[dict[str, Any]]:
    return [servant(number) for number in sorted(_records())]


def _essence(functions: list[dict[str, Any]]) -> dict[str, Any]:
    effects = parse_effects(functions, _PASSIVE_TARGETS, [], live_conditions=True)
    return {"np": _plain(sum(e.value for e in effects if e.effect_type is EffectType.NP_CHARGE)),
            # What it does to its own servant can't be resisted, so a chance above 100% says nothing
            "effects": _effects([replace(e, probability=min(e.probability, 1.0)) for e in effects if e.effect_type is not EffectType.NP_CHARGE])}


def _simulated_ces() -> dict[str, Any]:
    """Those that the simulator knows by a name, with what Atlas says about them: it has one version of some that have two"""
    cards = {c["collectionNo"]: c for c in atlas_cards.load(atlas_cards.CRAFT_ESSENCES)}
    out = {}
    for number, pair in SIMULATED_CES.items():
        for key, functions in zip(pair, (cards[number]["usual"], cards[number]["full"] or cards[number]["usual"]), strict=True):
            if key:  # the last one counts, which is the one with all limit breaks
                effects = parse_effects(functions, _PASSIVE_TARGETS, [], live_conditions=True)
                out[key] = replace(
                    CRAFT_ESSENCES[key], atk=cards[number]["atk"][1], hp=cards[number]["hp"][1],
                    starting_np=sum(e.value for e in effects if e.effect_type is EffectType.NP_CHARGE),
                    effects=tuple(replace(e, probability=min(e.probability, 1.0)) for e in effects if e.effect_type is not EffectType.NP_CHARGE))
    return out


def craft_essences() -> list[dict[str, Any]]:
    """`usual` without and `full` with all limit breaks, `atk` and `hp` at level 1 and at the highest level. `keys` are the names
    in the simulator. `only`: the servants for whom it does something, if that is not everybody."""
    numbers = {r["id"]: number for number, r in _records().items()}
    out = []
    for card in atlas_cards.load(atlas_cards.CRAFT_ESSENCES):
        usual = _essence(card["usual"])
        full = usual if card["full"] is None else _essence(card["full"])
        row = {"number": card["collectionNo"], "keys": sorted({k for k in SIMULATED_CES.get(card["collectionNo"], ()) if k}),
               "lvMax": card["lvMax"], "atk": card["atk"], "hp": card["hp"], "usual": usual, "full": full}
        out.append(row | ({"only": [numbers[n] for n in card["only"] if n in numbers]} if card["only"] else {}))
    return out


def known_traits(rows: Sequence[dict[str, Any]]) -> set[str]:
    """The traits of enemies that make a difference to somebody."""
    found: set[str] = set()

    def look(value: Any) -> None:
        if isinstance(value, dict):
            for key in ("versus", "needs", "traits"):
                found.update(str(t) for t in value.get(key, ()))
            for v in value.values():
                look(v)
        elif isinstance(value, list):
            for v in value:
                look(v)

    for row in rows:
        look({k: v for k, v in row.items() if k != "traits"})  # what the servant is does not matter here
    return found


def _waves(waves: Sequence[Sequence[Enemy]], field: Sequence[str], traits: set[str]) -> list[list[dict[str, Any]]]:
    encoder = dn.DeckEncoder(waves, field)
    return [[{
        "className": e.class_name, "attribute": e.attribute, "traits": sorted((e.identity() | e.states()) & traits), "hp": e.max_hp,
        "bars": list(e.break_bars), "atk": e.atk, "defence": _plain(encoder._defence(e)), "charge": e.charge_max,
        "npMult": _plain(e.np_mult), "npAoe": e.np_aoe, "actions": e.max_actions, "crit": _plain(e.crit_rate)} for e in wave] for wave in waves]


def bosses(traits: set[str]) -> list[dict[str, Any]]:
    out = []
    for quest in quests():
        field = tuple(load_quest_rules(quest["key"]).get("field_traits", ()))
        out.append({
            "key": quest["key"], "title": quest["title"], "chapter": quest["chapter"], "classes": quest["classes"],
            "notes": quest["notes"], "leftOut": quest["left_out"], "orderChange": quest["order_change"], "field": sorted(field),
            "waves": _waves(load_quest(quest["key"]), field, traits)})
    return out


def stories(traits: set[str]) -> dict[str, Any]:
    """Every battle of the main story that the simulator can play. Many have the same enemies, so those are only once in it."""
    enemies: dict[str, int] = {}
    wars = []
    for war in story_battles():
        rows = []
        for battle in war["battles"]:
            quest, phase = map(int, battle["key"].split("/"))
            try:
                waves, field = story_db.load_battle_waves(quest, phase)
            except ValueError as error:  # an enemy that the simulator does not know yet
                print(f"{battle['key']} is left out: {error}")
                continue
            rows.append({**battle, "field": sorted(field), "waves": [
                [enemies.setdefault(json.dumps(e, separators=(",", ":")), len(enemies)) for e in wave] for wave in _waves(waves, field, traits)]})
        wars.append({**war, "battles": rows})
    return {"wars": wars, "enemies": [json.loads(e) for e in enemies]}


def others(traits: set[str]) -> dict[str, Any]:
    """The same for the quests outside the main story, which `harness.side_quests` lists."""
    enemies: dict[str, int] = {}
    quests, unknown = [], Counter()
    for quest in json.loads((quest_row.FOLDER / quest_row.SIDE_QUESTS).read_text(encoding="utf-8")):
        rows = []
        for phase in quest["battles"]:
            battle = side_quests.battle(quest["id"], phase)
            if battle is None:
                raise SystemExit(f"Atlas Academy does not have {quest['id']}/{phase} any more. Run `python -m harness.side_quests` again")
            try:
                waves, field = _waves(load_quest(battle), load_quest_field(battle), traits), load_quest_field(battle)
            except ValueError as error:  # an enemy that the simulator does not know yet
                unknown[str(error)] += 1
                continue
            if not waves:
                continue
            title = quest["name"] + (f" {phase}/{quest['phases']}" if quest["phases"] > 1 else "")
            rows.append({"key": f"{quest['id']}/{phase}", "title": title, **({"restricted": True} if _is_limited(battle) else {}),
                         **({"field": sorted(field)} if field else {}),
                         "waves": [[enemies.setdefault(json.dumps(e, separators=(",", ":")), len(enemies)) for e in wave] for wave in waves]})
        if rows:
            quests.append({k: v for k, v in quest.items() if k not in ("id", "battles")} | {"battles": rows})
    for error, count in unknown.items():
        print(f"{count} battles are left out: {error}")
    return {"quests": quests, "enemies": [json.loads(e) for e in enemies]}


def tables() -> dict[str, Any]:
    """The rules of the game that parties are rated with."""
    new = atlas_cards.load(atlas_cards.CLASSES)
    classes = sorted(F.VALID_CLASSES)
    affinity = {a: {d: _plain(v) for d in classes if (v := F.class_advantage(a, d)) != 1} for a in classes}
    for a, row in new["affinity"].items():
        affinity[a] = {d: _plain(v) for d, v in row.items() if a in new["attack"] or d in new["attack"]} | affinity.get(a, {})
    return {
        "fieldTraits": sorted(dn.FIELD_TRAITS), "classes": list(F.CLASS_ATK_MOD),
        "attack": {c: _plain(F._ATK_MOD[c]) for c in classes} | {c: _plain(v) for c, v in new["attack"].items()},
        "affinity": affinity,
        "attributes": {a: {d: _plain(v) for d, v in row.items()} for a, row in F.ATTRIBUTE_AFFINITY.items()},
        "naturalLevel": {str(k): v for k, v in orc.NATURAL_LEVEL.items()}}


def write_assets(out: Path) -> None:
    folder = out / "decks"
    folder.mkdir(parents=True, exist_ok=True)

    def write(name: str, data: dict[str, Any]) -> None:
        path = folder / name
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
        print(f"{path}: {path.stat().st_size / 1e6:.2f} MB, " + ", ".join(f"{len(v)} {k}" for k, v in data.items()))

    everybody, ces = servants(), craft_essences()
    traits = known_traits([*everybody, *ces])
    write("decks.json", {**tables(), "servants": everybody, "craftEssences": ces, "bosses": bosses(traits)})
    write("story.json", stories(traits))
    write("quests.json", others(traits))


CODE = 100_000  # more than Fous can add
DONE = 100  # more than the numbers for upgrades


@contextmanager
def real_growth() -> Iterator[None]:
    """For the samples: `load_roster` builds servants from `atlas_cards`, with the stats of their level instead of a straight line.
    A level goes through it as thousandths of `level_scale`, and the upgrades on top of `fou_hp`."""
    def source(spec: str | int) -> tuple[Any, int]:
        number = int(spec)
        if number not in _records():
            raise ValueError(f"no growth data for servant {spec!r}")

        def build(np_level: int = 1, skill_levels: Sequence[int] = (10, 10, 10), level_scale: float | None = None, fou_atk: int = 0,
                  fou_hp: int = 0, **appends: int) -> Servant:
            level_scale = level_scale or orc.NATURAL_LEVEL[_records()[number]["rarity"]] / 1000
            code, fou_hp = divmod(fou_hp, CODE)
            others, code = divmod(code, DONE)
            done = Upgrades(tuple((code - 1) // 3 ** i % 3 for i in range(3)), (code - 1) // 27) if code else None
            if done:
                done = replace(done, skills=done.skills[:len(_records()[number]["skills"])])
            s, at = _build(number, done, np_level, tuple(skill_levels), others=divmod(others, 11), **appends), round(level_scale * 1000) - 1
            record = _records()[number]
            atk, hp = (record[name][min(at, len(record[name]) - 1)] for name in ("atkGrowth", "hpGrowth"))
            return atlas_cards.own_class(replace(s, atk=atk + fou_atk, max_hp=hp + fou_hp))

        return build, number

    new = atlas_cards.load(atlas_cards.CLASSES)
    affinity = {a: new["affinity"].get(a, {}) | F.CLASS_AFFINITY.get(a, {}) for a in F.CLASS_AFFINITY.keys() | new["affinity"].keys()}
    def number_of(name: str | int) -> int:
        """`servant_number` only finds those who are in Atlas NA by their number."""
        return int(name) if str(name).isdigit() and int(name) in _records() else servant_number(name)

    with (mock.patch.object(db, "_source", source), mock.patch.object(party_plan, "servant_number", number_of),
          mock.patch.object(orc, "level_to_scale", lambda level, rarity: level / 1000),
          mock.patch.object(orc, "_rarities", lambda: {n: r["rarity"] for n, r in _records().items()}),
          mock.patch.dict(CRAFT_ESSENCES, _simulated_ces()),
          mock.patch.dict(models._ENEMY_CLASS_SPELLINGS, {c.lower(): c for c in new["attack"]}),
          mock.patch.object(F, "CLASS_AFFINITY", affinity), mock.patch.object(F, "_ATK_MOD", F._ATK_MOD | new["attack"])):
        # Whether a battle can be played depends on the classes, too
        remembered = (story_party._is_known, story_db._unplayable, story_battles_of_the_db)
        for each in remembered:
            each.cache_clear()
        try:
            yield
        finally:
            for each in remembered:
                each.cache_clear()


def _member(rng: np.random.Generator, number: int) -> dict[str, Any]:
    done = [int(v) for v in rng.integers(0, 3, size=3)]  # also more than there are, as Korea may get one before the next update
    return {"number": number, "level": int(rng.integers(1, 121)), "np": int(rng.integers(1, 6)),
            "skills": [int(v) for v in rng.integers(1, 11, size=3)], "append2": int(rng.choice([0, 0, 5, 10])),
            "append5": int(rng.choice([0, 0, 6, 10])), "append3": int(rng.choice([0, 0, 1, 10])), "append4": int(rng.choice([0, 0, 4, 10])),
            "locked": [[], [], [3], [2, 3]][int(rng.integers(4))],
            "fous": [int(v) * 10 for v in rng.integers(0, 201, size=2)],
            "upgrades": {"skills": done, "np": int(rng.integers(0, 3))} if rng.random() < 0.8 else None}  # None = not read


def _entry(member: dict[str, Any]) -> dict[str, Any]:
    """A member as the roster file has it, see `real_growth`"""
    done, (atk, hp) = member["upgrades"], member["fous"]
    code = 1 + sum(n * 3 ** i for i, n in enumerate(done["skills"])) + 27 * done["np"] if done else 0
    return {"name": str(member["number"]), "level": member["level"], "np_level": member["np"], "skill_levels": member["skills"],
            "append2": member["append2"], "append5": member["append5"], db.LOCKED: member["locked"],
            "fou_atk": atk, "fou_hp": hp + CODE * (code + DONE * (11 * member["append3"] + member["append4"]))}


def _battle(key: str) -> tuple[list[list[Enemy]], tuple[str, ...]]:
    """(waves, traits of the field) of a boss or a story battle."""
    if "/" in key:
        waves, field = story_db.load_battle_waves(*map(int, key.split("/")))
        return waves, tuple(field)
    return load_quest(key), tuple(load_quest_rules(key).get("field_traits", ()))


def _account(members: Sequence[dict[str, Any]]) -> list[orc.Owned]:
    return orc.load_account({"servants": [_entry(m) for m in members]})[0]


def _stories(rng: np.random.Generator, known: Sequence[int], keys: Sequence[tuple[int, bool]], battles: Sequence[str]) -> list[dict[str, Any]]:
    """Accounts and friends for story battles, with the parties to choose from and the one that is chosen."""
    of = {SIMULATED_CES[n][full]: [n, full] for n, full in keys}
    with_cost = {f.collection_no for f in default_matcher().faces}  # nobody can have the others
    known, out = [n for n in known if n in with_cost], []
    for i, battle in enumerate(battles):
        numbers = [int(n) for n in rng.choice(known, size=int(rng.integers(4, 25)), replace=False)]
        members, worn = [_member(rng, n) for n in numbers], [keys[int(n)] for n in rng.integers(len(keys), size=int(rng.integers(0, 12)))]
        roster = {"servants": [_entry(m) for m in members], "ces": [SIMULATED_CES[n][full] for n, full in worn]}
        friends = [story_party.Friend(int(n), int(rng.integers(1, 121))) for n in rng.choice(known, size=int(rng.integers(1, 9)), replace=False)]
        limit = int(rng.integers(35, 80)) if i % 2 else None
        account, pool = orc.load_account(roster)
        waves, _ = _battle(battle)
        found = db.friend_genomes([o.entry for o in account], pool, [db._dps_score(o.servant, waves) for o in account],
                                  [db._support_score(o.servant) for o in account], cost_limit(limit) if limit else None)
        with TemporaryDirectory() as folder:
            file, before = Path(folder, "roster.json"), ()
            file.write_text(json.dumps(roster), encoding="utf-8")
            if found and i % 4 != 3:  # after another battle, with the same account
                before = story_party.plan(file, battles[i - 1], friends, limit).members
            plan = story_party.plan(file, battle, friends, limit, before) if found else None  # it can't be as cheap as that
            wishes = story_party.wishes(file, battle, limit, before) if found else None

        def own(party: Iterable[Member]) -> list[list[Any]]:
            return [[m.servant, m.level, m.ce and [m.ce, m.ce_mlb]] for m in party]

        out.append({"boss": battle, "members": members, "ces": worn, "friends": [[f.servant, f.level] for f in friends], "limit": limit,
                    "parties": [{"members": list(who), "ces": [ce and of[ce] for ce in wears]} for who, wears in found],
                    "current": own(before),
                    "plan": plan and {"friend": plan.friend.servant, "members": own(plan.members), "kept": plan.kept,
                                      "forecast": [round(plan.win, 5), round(plan.strength, 5)],
                                      "reasons": plan.reasons(lambda number: f"No.{number}")},
                    "wishes": wishes and {"servants": wishes.servants, "strength": round(wishes.strength, 5),
                                          "text": wishes.text(lambda number: f"No.{number}"),
                                          "tabs": wishes.tabs(["lancer", "assassin"]), "near": wishes.is_near(plan)}})
    return out


def write_samples(out: Path, decks: int, seed: int = 0) -> None:
    with real_growth():
        _write_samples(out, decks, seed)


def _write_samples(out: Path, decks: int, seed: int) -> None:
    """Every servant is in some party, and every boss is fought. Rounded to what a float can hold."""
    from onnxruntime import InferenceSession

    net = InferenceSession(str(NET), providers=["CPUExecutionProvider"])
    rng, known = np.random.default_rng(seed), sorted(_records())
    # Some have the same numbers without all limit breaks, and are the same thing here
    keys = [(number, i == 1) for number, pair in SIMULATED_CES.items() for i, key in enumerate(pair) if key and (i or key != pair[1])]
    names, battles = [boss["key"] for boss in quests()], [b["key"] for war in story_battles() for b in war["battles"]]
    names += [battles[int(i)] for i in rng.choice(len(battles), size=48, replace=False)]
    order, parties, scores, seeds = [int(n) for n in rng.permutation(known)], [], [], []
    order += order[: -len(order) % db.DECK_SIZE]
    boxes = [order[i:i + db.DECK_SIZE] for i in range(0, len(order), db.DECK_SIZE)][:decks]
    for i, numbers in enumerate(boxes):
        quest, members = names[i % len(names)], [_member(rng, n) for n in numbers]
        account, (waves, field) = _account(members), _battle(quest)
        worn = [keys[int(rng.integers(len(keys)))] if rng.random() < 0.8 else None for _ in members]
        ces = [SIMULATED_CES[w[0]][w[1]] if w else None for w in worn]
        numbers_of = dn.DeckEncoder(waves, field).encode([([db.rated(o.servant) for o in account], ces)])[0]
        [win, strength] = net.run(None, {net.get_inputs()[0].name: numbers_of[None]})[0][0]
        parties.append({"boss": quest, "members": members, "ces": worn, "features": [float(f"{v:.7g}") for v in numbers_of],
                        "forecast": [round(float(win), 5), round(float(strength), 5)]})
        scores.append({"boss": quest, "members": members, "attack": [db._dps_score(o.servant, waves) for o in account],
                       "support": [db._support_score(o.servant) for o in account]})
    for quest in names[:16]:  # the parties that the rules of thumb begin with
        members = [_member(rng, int(n)) for n in rng.choice(known, size=20, replace=False)]
        account, (waves, _) = _account(members), _battle(quest)
        worn = [keys[int(n)] for n in rng.integers(len(keys), size=int(rng.integers(3, 12)))]
        roster = [o.entry for o in account]
        found = db._seed_genomes(roster, [SIMULATED_CES[n][full] for n, full in worn], [db._dps_score(o.servant, waves) for o in account],
                                 [db._support_score(o.servant) for o in account])
        of = {SIMULATED_CES[n][full]: [n, full] for n, full in worn}
        ups = orc._candidates(account, waves, 8)
        seeds.append({"boss": quest, "members": members, "ces": worn,
                      "parties": [{"members": list(who), "ces": [ce and of[ce] for ce in wears]} for who, wears in found],
                      "upgrades": [{"number": int(u.before.entry.key), "level": u.after.level, "action": u.action, "grails": u.grails,
                                    "counters": u.counters_boss} for u in ups]})
    stories = _stories(rng, known, keys, names[-24:])
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in {"parties": parties, "scores": scores, "seeds": seeds, "stories": stories}.items():
        (out / f"{name}.json").write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8", newline="\n")
    print(f"{out}: {len(parties)} parties, {len(seeds)} accounts")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("what", choices=("assets", "samples"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--decks", type=int, default=1000, help="at most this many parties in the samples")
    args = parser.parse_args(argv)
    if args.what == "assets":
        write_assets(args.out)
    else:
        write_samples(args.out, args.decks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
