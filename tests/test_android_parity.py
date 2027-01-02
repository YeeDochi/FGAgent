"""The files that scripts/export_android_tables.py makes for the Android app.

That the app gets the same observation, legal actions and skill buffs out of them is checked by ObsParityTest.kt and
SkillBuffParityTest.kt in the FGA repo.
"""
import json
import math

import numpy as np
import pytest

from env.fgo_sim_env import (
    FRONT_BASE_DIM, FRONT_DIM, NP_FEAT_DIM, NUM_ACTIONS, OBS_DIM, SKILL_FEAT_DIM, _encode_effects,
)
from harness import atlas_cards
from scripts import export_android_tables as export
from sheba.servant_lookup import find_servant
from simulator import MYSTIC_CODES, CardType, EffectType as E, TargetType as T
from simulator.formulas import class_advantage
from simulator.models import INSTANT
from simulator.servant_pool import SERVANT_POOL, STORY_FORMS, load_preset, parse_servant

pytestmark = pytest.mark.skipif(not (export.ROOT / export.ATLAS_NA_PATH).exists(), reason="no Atlas NA data")


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("android")
    paths = folder / "tables.json", folder / "cases.json", folder / "skills.json"
    export.main(["--tables", str(paths[0]), "--cases", str(paths[1]), "--skill-cases", str(paths[2])])
    return paths


@pytest.fixture(scope="module")
def tables(files):
    return json.loads(files[0].read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cases(files):
    return json.loads(files[1].read_text(encoding="utf-8"))["cases"]


@pytest.fixture(scope="module")
def records():
    """Everybody whom somebody can own, then the forms that servants only have for a part of the story."""
    return export.table_records()


def at(values, level):
    return values[min(level, len(values)) - 1]


def vector(features, size, level):
    out = np.zeros(size, dtype=np.float32)
    for k, values in features.items():
        out[int(k)] = at(values, level)
    return out


def skill_vector(skill, level, field=()):
    met = sum(1 << k for k, wanted in enumerate(skill.get("fields", ())) if set(wanted) & set(field))
    return vector(skill["features"][met], SKILL_FEAT_DIM, level)


def test_every_servant_is_there(files, tables, records):
    assert files[0].stat().st_size < 2_500_000
    assert (tables["obs_dim"], tables["num_actions"]) == (OBS_DIM, NUM_ACTIONS) == (338, 56)
    assert len(records) >= 479 + 1 and {441, 440, 417, 377} <= {d["collectionNo"] for d in records} and len({d["id"] for d in records}) == len(records)
    keys = ("id", "collectionNo", "name", "className", "rarity", "hpMax", "atkMax")
    assert [[s[k] for k in ("id", "no", "name", "class", "rarity", "hp", "atk")] for s in tables["servants"]] == [
        [d[k] if k != "className" else export.build_servant(d).class_name for k in keys] for d in records]
    for s in tables["servants"]:
        assert len(s["deck"]) == 5 and set(s["deck"]) <= {"Buster", "Arts", "Quick"}
        assert s["class"] in tables["class_affinity"] and s["nps"]


@pytest.mark.parametrize("level", [1, 5, 6, 10])
def test_skills_and_nps_at_every_level(tables, records, level):
    np_level = min(level, 5)
    for entry, record in zip(tables["servants"], records, strict=True):
        s = parse_servant(record, np_level=np_level, skill_levels=(level,) * 3)
        for skill, sk in zip(entry["skills"], s.skills, strict=True):
            assert at(skill["cooldown"], level) == sk.cooldown
            assert skill.get("needs_ally", False) == any(e.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for e in sk.effects)
            assert at(skill.get("min_np", [0]), level) == sk.min_np
            assert at(skill.get("min_stars", [0]), level) == sk.min_stars
            wanted = [t for names in skill.get("fields", ()) for t in names]
            for field in ((), wanted, *((t,) for t in wanted)):
                np.testing.assert_array_equal(skill_vector(skill, level, field), _encode_effects(sk.effects, field), s.name)
        for entry_np, n in zip(entry["nps"], (s.noble_phantasm, *s.np_variants), strict=True):
            hits = n.damage_mult > 0
            expected = [hits and n.is_aoe, hits and not n.is_aoe, not hits, min(n.damage_mult / 12, 1),
                        {CardType.BUSTER: 0, CardType.ARTS: 0.5, CardType.QUICK: 1}[n.card_type]]
            np.testing.assert_allclose(vector(entry_np["features"], NP_FEAT_DIM, np_level), expected, atol=1e-7)


@pytest.mark.parametrize("level", [1, 5, 9, 10])
def test_applied_buffs_at_every_level(tables, records, level):
    lasting = export._SkillBuffs(export._StartingBuffs(records))
    skills = []
    for entry, record in zip(tables["servants"], records, strict=True):
        s = parse_servant(record, skill_levels=(level,) * 3)
        skills += [(skill, sk) for skill, sk in zip(entry["skills"], s.skills, strict=True) if lasting.is_known(sk, s)]
    assert len(skills) >= 3 * len(records) - 10  # only a few may be too new for the app
    if level == 10:
        skills += [(skill, sk) for key, code in tables["mystic_codes"].items()
                   for skill, sk in zip(code["skills"], MYSTIC_CODES[key].skills, strict=True)]
    for skill, sk in skills:
        if any(e.effect_type is E.DEBUFF_IMMUNE and e.target is T.SELF and e.times for e in sk.effects):
            continue  # the user is immune to the next debuff of the same skill, which gets a chance of 0
        # Those with a chance of 0 only come at a higher level
        buffs = [b for b in skill.get("appliedBuffs", ()) if at(b.get("chance", [1]), level)]
        lasting = [e for e in sk.effects if e.effect_type not in INSTANT]
        for b, e in zip(buffs, lasting, strict=True):
            assert (b["type"], b["target"]) == (e.effect_type.value, e.target.value.lower()), sk.name
            assert at(b.get("values", [b["value"]]), level) == pytest.approx(e.value, rel=1e-6), sk.name
            assert b.get("turns") == (math.ceil(e.turns) if e.turns > 0 else None)
            assert b.get("times") == e.times and b.get("card") == (e.card and e.card.value)
            assert tuple(b.get("versus", ())) == e.versus and tuple(b.get("whileField", ())) == e.needs_field
            if not any(x.effect_type is E.DEBUFF_CHANCE for x in lasting):  # raises the chances of the same skill
                assert at(b.get("chance", [1]), level) == pytest.approx(e.probability / (3 if e.pick else 1), rel=1e-6)


def test_applied_buffs_have_no_instant_effects_and_known_names(tables):
    buffs = [b for s in tables["servants"] for skill in s["skills"] for b in skill.get("appliedBuffs", ())]
    assert len(buffs) > 2500
    names = {b["type"] for b in buffs}
    assert names <= {e.value for e in E} - {e.value for e in INSTANT}
    assert {"ATK_UP", "BUSTER_UP", "EVADE", "GUTS", "DEF_DOWN", "STUN", "NP_REGEN", "IGNORE_INVULN"} <= names
    assert all(len(b.get("values", [0] * 10)) == 10 and b.get("values", [b["value"]])[-1] == b["value"] for b in buffs)


def test_who_gets_a_buff(tables, records):
    def buffs(number, skill):
        return next(s for s in tables["servants"] if s["no"] == number)["skills"][skill]["appliedBuffs"]

    assert buffs(284, 0) == [{"target": "all_allies", "type": "ATK_UP", "value": 0.2, "turns": 3,
                              "values": [0.1, 0.11, 0.12, 0.13, 0.14, 0.15, 0.16, 0.17, 0.18, 0.2]}]
    traits = {d["id"]: {t["name"] for t in d["traits"]} for d in records}
    limited = [b for s in tables["servants"] for skill in s["skills"] for b in skill.get("appliedBuffs", ())
               if b.get("needs") == ["genderFemale"] and b["target"] != "all_enemies"]
    assert limited and all(set(b["only"]) == {i for i, own in traits.items() if "genderFemale" in own} for b in limited)
    gandr = tables["mystic_codes"]["combat_uniform"]["skills"][1]["appliedBuffs"]
    assert [(b["target"], b["type"], b["turns"]) for b in gandr] == [("one_enemy", "STUN", 1)]
    assert "appliedBuffs" not in tables["mystic_codes"]["mages_association"]["skills"][0]  # only heals
    # The stun has a chance of 10%, but the same skill first raises that, and more so for Hyde
    stuns = {s["id"]: b["chance"][-1] for s in tables["servants"] if s["id"] in (600700, 600710)
             for b in s["skills"][1]["appliedBuffs"] if b["type"] == "STUN"}
    assert stuns == {600700: pytest.approx(0.25), 600710: pytest.approx(1.6)}


def test_every_version_of_a_skill_is_there(tables, records):
    """The app takes the one of the account. What counts without that is what there is in Korea."""
    entry, record = (next(s for s in some if s[key] == 11) for some, key in ((tables["servants"], "no"), (records, "collectionNo")))
    now = atlas_cards.korea(record)
    assert {i: len(v) for i, v in entry["skill_versions"].items()} == {"0": 2, "1": 2, "2": 3} and len(entry["np_versions"]) == 2
    assert entry["skills"] == [entry["skill_versions"][str(i)][done] for i, done in enumerate(now.skills)]
    assert entry["nps"] == entry["np_versions"][now.np]["nps"] != entry["np_versions"][0]["nps"]


def test_nicknames(tables, records):
    numbers = {d["id"]: d["collectionNo"] for d in records}
    assert {numbers[tables["aliases"][name]] for name in ("castoria", "altria caster", "altria_caster")} == {284}
    names = {d["id"]: d["name"] for d in records}
    for alias in ("koyan", "oberon", "skadi", "chen gong"):
        assert names[tables["aliases"][alias]] == find_servant(alias).name


def test_mash_of_part_1_in_the_simulator():
    mash = find_servant("mash_base")
    assert find_servant("mash_part1") == find_servant("part1_mash") == mash == load_preset("mash_base")
    assert "mash_base" not in SERVANT_POOL and find_servant("mash") == SERVANT_POOL["mash"] != mash
    assert (mash.class_name, mash.max_hp, mash.atk) == ("shielder", 10302, 6791)
    assert "".join(c.value for c in mash.deck) == "QAABB"

    def effects(level):
        skills = load_preset("mash_base", skill_levels=(level,) * 3).skills
        return [(sk.cooldown, [(e.effect_type, e.target, e.value, e.turns) for e in sk.effects]) for sk in skills]

    for level, cooldowns, defence, charge, np_gain in ((1, (7, 9, 8), 0.1, 10, 2.0), (10, (5, 7, 6), 0.15, 20, 4.0)):
        assert effects(level) == [
            (cooldowns[0], [(E.DEF_UP, T.ALL_ALLIES, defence, 3)]),
            (cooldowns[1], [(E.INVULN, T.ONE_ALLY, 0, 1), (E.NP_CHARGE, T.ONE_ALLY, charge, 0)]),
            (cooldowns[2], [(E.TAUNT, T.SELF, 0, 1), (E.NP_GAIN_UP, T.SELF, np_gain, 1)])]
    for np_level, cut in enumerate((100, 550, 775, 888, 1000), start=1):
        n = load_preset("mash_base", np_level=np_level).noble_phantasm
        assert (n.name, n.card_type, n.damage_mult) == ("Lord Chaldeas", CardType.ARTS, 0)
        for defence, version in zip((0.3, 0.35, 0.4, 0.45, 0.5), (n, *n.overcharged), strict=True):
            assert [(e.effect_type, e.target, e.value, e.turns) for e in version.effects] == [
                (E.DEF_UP, T.ALL_ALLIES, defence, 3), (E.DAMAGE_CUT, T.ALL_ALLIES, cut, 3)]
    for form in STORY_FORMS.values():
        skipped = []
        parse_servant(form, skipped)
        assert not skipped


def test_mash_of_part_1_in_the_tables(tables):
    ids = {alias: tables["aliases"][alias] for alias in ("mash", "mashu", "mash_base", "mash_part1", "part1_mash")}
    assert ids == {"mash": 800100, "mashu": 800100, "mash_base": 800101, "mash_part1": 800101, "part1_mash": 800101}
    late, early = (next(s for s in tables["servants"] if s["id"] == i) for i in (800100, 800101))
    assert late["no"] == early["no"] == 1 and tables["servants"].index(late) < tables["servants"].index(early)
    assert [sk.get("needs_ally", False) for sk in early["skills"]] == [False, True, False]
    assert not any(sk.get("needs_ally") for sk in late["skills"])
    assert [[(b["target"], b["type"], b["turns"]) for b in sk["appliedBuffs"]] for sk in early["skills"]] == [
        [("all_allies", "DEF_UP", 3)], [("one_ally", "INVULN", 1)], [("self", "TAUNT", 1), ("self", "NP_GAIN_UP", 1)]]


def test_classes_craft_essences_and_mystic_codes(tables):
    for attacker, rates in tables["class_affinity"].items():
        for defender in tables["class_affinity"]:
            if {attacker, defender} & atlas_cards.load(atlas_cards.CLASSES)["attack"].keys():
                continue  # the simulator has no rules for these
            assert rates.get(defender, 1) == class_advantage(attacker, defender)
    assert {"combat_uniform", "chaldea"} <= tables["mystic_codes"].keys()
    assert [bool(k.get("order_change")) for k in tables["mystic_codes"]["combat_uniform"]["skills"]] == [False, False, True]
    assert tables["craft_essences"]["golden_sumo"]["effects"] == [{"buff": {"kind": "ATK_UP", "value": 0.15}}]
    # Its drain is a debuff (tracked as HP_DRAIN for rich_obs), and some passives ask whether there is one
    assert {"buff": {"kind": "HP_DRAIN", "value": 500, "marks": ["buffNegativeEffect"]}} in tables["craft_essences"]["black_grail"]["effects"]


def test_battles_are_valid_and_diverse(cases):
    assert len(cases) >= 20 and len({c["name"] for c in cases}) == len(cases)
    legal = np.zeros(NUM_ACTIONS, dtype=bool)
    for case in cases:
        obs, mask = np.array(case["obs"]), np.array(case["mask"])
        assert obs.shape == (OBS_DIM,) and obs.min() >= 0 and obs.max() <= 1, case["name"]
        assert mask.dtype == bool and mask.shape == (NUM_ACTIONS,) and mask.any(), case["name"]
        np.testing.assert_array_equal(obs, obs.astype(np.float32).astype(str).astype(float))  # nothing got lost in the file
        legal |= mask
    for first, last in ((0, 27), (27, 36), (36, 45), (45, 48), (48, 53), (53, 56)):
        assert legal[first:last].any()
    states = [c["state"] for c in cases]
    assert any(s["over"] for s in states) and any(s["mystic_code"] is None for s in states)
    assert any(not s["order_change_allowed"] for s in states) and any(s["target_switched"] for s in states)
    assert {len(s["selected"]) for s in states} == {0, 1, 2}
    assert np.count_nonzero(np.ptp([c["obs"] for c in cases], axis=0)) > 250  # most inputs take part


def test_battles_and_tables_belong_together(tables, cases):
    servants = {s["id"]: s for s in tables["servants"]}
    checked = 0
    for case in cases:
        for slot, ally in enumerate(case["state"]["front"]):
            if ally["hp"] == 0:
                continue
            block = np.array(case["obs"], dtype=np.float32)[10 + slot * FRONT_DIM:][:FRONT_DIM]
            s, levels = servants[ally["id"]], ally.get("skill_levels", (10, 10, 10))
            for k, (skill, level, cooldown) in enumerate(zip(s["skills"], levels, ally["cooldowns"])):
                start = FRONT_BASE_DIM + NP_FEAT_DIM + k * (1 + SKILL_FEAT_DIM)
                assert block[start] == pytest.approx(min(cooldown / max(1, at(skill["cooldown"], level)), 1), abs=1e-6)
                np.testing.assert_array_equal(
                    block[start + 1:][:SKILL_FEAT_DIM], skill_vector(skill, level, case["state"]["field"]), case["name"])
                checked += 1
    assert checked > 150


def test_the_app_has_the_current_files(files):
    if not export.TABLES_PATH.exists():
        pytest.skip("the FGA repo is not next to this one")
    for made, path in zip(files, (export.TABLES_PATH, export.CASES_PATH, export.SKILL_CASES_PATH), strict=True):
        assert json.loads(path.read_text(encoding="utf-8")) == json.loads(made.read_text(encoding="utf-8")), (
            f"{path.name} is old: run python scripts/export_android_tables.py")
