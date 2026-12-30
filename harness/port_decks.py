"""Writes what the app needs to rate parties: raw numbers of the servants, craft essences and battles.

    python -m harness.port_decks assets android/app/src/main/assets
    python -m harness.port_decks samples android/scripts/src/test/resources/decks

`deck_net.py` turns a party into the numbers its network takes, and `deck_builder.py` has the rules of thumb that parties
start from. The app has both in Kotlin (`fgagent/decks`). `samples` writes parties with the numbers that Python gets for
them, so that the tests there can compare. Run both again after a change of the simulator, of deck_net.py or deck_builder.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sheba import deck_builder as db  # noqa: E402
from sheba import deck_net as dn  # noqa: E402
from trismegistus import orchestrator as orc  # noqa: E402
from sheba.servant_lookup import find_servant  # noqa: E402
from simulator import CRAFT_ESSENCES, CardType, Effect, Enemy, Servant, load_quest  # noqa: E402
from simulator import formulas as F  # noqa: E402
from simulator import story_db  # noqa: E402
from simulator.quests import load_quest_field, load_quest_rules  # noqa: E402

from . import quest_row, side_quests, story_party  # noqa: E402
from .account_scan import SIMULATED_CES  # noqa: E402
from .mock_battle import quests, story_battles  # noqa: E402
from .party_plan import Member, cost_limit  # noqa: E402
from .spirit_list import default_matcher  # noqa: E402
from .story_battles import _is_limited  # noqa: E402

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


def servant(number: int, rarity: int, build: Any) -> dict[str, Any]:
    """`build` takes the arguments of parse_servant."""
    by_skill = [build(skill_levels=[level] * 3) for level in range(1, 11)]
    by_np = [build(np_level=level) for level in range(1, 6)]
    s = by_skill[-1]
    return {
        "number": number, "name": s.name, "className": s.class_name, "rarity": rarity, "attribute": s.attribute,
        "traits": sorted(s.identity()), "atk": s.atk, "hp": s.max_hp, "deck": [c.name for c in s.deck],
        "hits": {c.name: len(s.hits[c]) for c in ALL}, "npGain": _levels([_plain(x.np_gain) for x in by_np]),
        "cardNpGain": _levels([{c.name: _plain(v) for c, v in x.card_np_gain.items()} for x in by_np]),
        "skills": [{"cooldown": _levels([x.skills[i].cooldown for x in by_skill]),
                    "effects": _levels([_effects(x.skills[i].effects) for x in by_skill])} for i in range(len(s.skills))],
        "np": _levels([_phantasm(x) for x in by_np]), "passives": _effects(s.passives)}


def _source(number: int) -> Any:
    try:
        find_servant(str(number))
        return db._source(str(number))[0]
    except (KeyError, ValueError):
        return None


def servants() -> list[dict[str, Any]]:
    """Everybody whom an account can own and the simulator knows, as the PC finds them by their collection number."""
    return [servant(number, rarity, build) for number, rarity in sorted(orc._rarities().items()) if number > 0 and (build := _source(number))]


def craft_essences() -> list[dict[str, Any]]:
    """Their names here, and the numbers of those that are not fully limit broken, or `null`, and of those that are."""
    def about(key: str | None) -> dict[str, Any] | None:
        if key is None:
            return None
        ce = CRAFT_ESSENCES[key]
        return {"np": _plain(ce.starting_np), "atk": ce.atk, "hp": ce.hp, "effects": _effects(ce.effects)}

    return [{"number": number, "keys": sorted({key for key in (usual, full) if key}), "usual": about(usual), "full": about(full)}
            for number, (usual, full) in SIMULATED_CES.items()]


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
    classes = sorted(F.VALID_CLASSES)
    return {
        "fieldTraits": sorted(dn.FIELD_TRAITS), "classes": list(F.CLASS_ATK_MOD),
        "attack": {c: _plain(F._ATK_MOD[c]) for c in classes},
        "affinity": {a: {d: _plain(v) for d in classes if (v := F.class_advantage(a, d)) != 1} for a in classes},
        "attributes": {a: {d: _plain(v) for d, v in row.items()} for a, row in F.ATTRIBUTE_AFFINITY.items()},
        "naturalLevel": {str(k): v for k, v in orc.NATURAL_LEVEL.items()}, "level1Share": {str(k): v for k, v in orc.LEVEL_1_SHARE.items()}}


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


def _member(rng: np.random.Generator, number: int) -> dict[str, Any]:
    return {"number": number, "level": int(rng.integers(1, 101)), "np": int(rng.integers(1, 6)),
            "skills": [int(v) for v in rng.integers(1, 11, size=3)], "append2": int(rng.choice([0, 0, 5, 10])),
            "append5": int(rng.choice([0, 0, 6, 10])), "locked": [[], [], [3], [2, 3]][int(rng.integers(4))]}


def _entry(member: dict[str, Any]) -> dict[str, Any]:
    """A member as the roster file has it."""
    return {"name": str(member["number"]), "level": member["level"], "np_level": member["np"], "skill_levels": member["skills"],
            "append2": member["append2"], "append5": member["append5"], db.LOCKED: member["locked"]}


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
    """Every servant is in some party, and every boss is fought. Rounded to what a float can hold."""
    from onnxruntime import InferenceSession

    net = InferenceSession(str(NET), providers=["CPUExecutionProvider"])
    rng, known = np.random.default_rng(seed), [n for n in sorted(orc._rarities()) if n > 0 and _source(n)]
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
