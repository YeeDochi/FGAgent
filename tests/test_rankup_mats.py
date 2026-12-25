"""Growth materials, and skills and NPs from before Rank Up Quests and Interludes (data/servant_rankup_mats.json)."""
import json
from functools import lru_cache
from pathlib import Path

import pytest

from scripts.fetch_rankup_and_mats import build, rankup, trim_materials
from simulator import servant_pool as sp
from simulator.models import CardType, EffectType as E
from simulator.servant_pool import get_growth_materials, get_rankup_slots, load_rankup_mats, parse_servant

DATA = Path(__file__).parents[1] / "data"
MASH, ALTRIA, EMIYA, CU, HERACLES = 1, 2, 11, 17, 47
PLAIN = dict(strengthened_skills=(False, False, False), strengthened_np=False)


@lru_cache
def records() -> list[dict]:
    return json.loads((DATA / "atlas_servants_na.json").read_text("utf-8"))


def record(number: int) -> dict:
    return next(r for r in records() if r["collectionNo"] == number)


def types(skill) -> set[E]:
    return {e.effect_type for e in skill.effects}


# ---------- the file ----------

def test_covers_every_numbered_servant_and_stays_small():
    assert load_rankup_mats().keys() == {r["collectionNo"] for r in records()} - {0}
    assert (DATA / "servant_rankup_mats.json").stat().st_size < 4 * 2**20


def test_item_table_names_every_item():
    items = json.loads((DATA / "servant_rankup_mats.json").read_text("utf-8"))["items"]
    for number in load_rankup_mats():
        for costs in get_growth_materials(number).values():
            for item in (i for cost in costs.values() for i in cost["items"]):
                assert items[str(item["id"])] == item["name"] and item["amount"] > 0


def test_same_schema_as_the_servant_db():
    extra = {"has_rankup", "base_name", "strengthened_name", "quest_id"}
    for r in records():
        before = load_rankup_mats().get(r["collectionNo"], {})
        for num, skill in before.get("un_strengthened_skills", {}).items():
            best = next(s for s in r["skills"] if s["num"] == int(num))
            assert skill.keys() - extra == best.keys()
            assert skill["has_rankup"] is True and skill["quest_id"] and skill["priority"] < best["priority"]
            assert (skill["base_name"], skill["strengthened_name"]) == (skill["name"], best["name"])
        if np := before.get("un_strengthened_np"):
            best = r["noblePhantasms"][0]
            assert np.keys() - extra == best.keys() and 0 < np["priority"] < best["priority"] and np["name"] != "???"


@pytest.mark.parametrize("number, skills, np", [
    (MASH, [1, 2, 3], True), (ALTRIA, [2, 3], True), (EMIYA, [1, 2, 3], True), (CU, [1], True), (HERACLES, [3], False),
    (312, [], False), (394, [], False),  # Mélusine and Ptolemaios: the other versions come with an ascension
    (405, [], False), (268, [], False),  # Iori: a hidden name. Space Ishtar: NPs that a skill switches to
])
def test_rankup_slots(number, skills, np):
    assert get_rankup_slots(number) == {"skills": skills, "np": np}


def test_quest_is_the_one_that_strengthens_not_the_one_that_reveals_the_name():
    assert load_rankup_mats()[184]["un_strengthened_np"]["quest_id"] == 91202101  # Tomoe Gozen


# ---------- materials ----------

def test_altria_materials():
    costs = get_growth_materials(ALTRIA)
    assert list(costs["ascension"]) == list("0123") and list(costs["skill"]) == list("123456789")
    for cost in (*costs["ascension"].values(), *costs["skill"].values()):
        assert cost["qp"] > 0 and cost["items"]
        assert all(i["id"] > 0 and i["name"] and i["amount"] > 0 for i in cost["items"])
    assert costs["ascension"]["0"] == {"qp": 100000, "items": [{"id": 7001, "name": "Saber Piece", "amount": 5}]}
    assert [i["name"] for i in costs["skill"]["9"]["items"]] == ["Crystallized Lore"]


def test_servants_without_materials():
    complete = [n for n in load_rankup_mats() if (len(get_growth_materials(n)["ascension"]),
                                                  len(get_growth_materials(n)["skill"])) == (4, 9)]
    assert load_rankup_mats().keys() - set(complete) == {MASH, 152}  # Mash ascends with the story, Solomon is an enemy
    assert get_growth_materials(MASH)["ascension"] == {} and len(get_growth_materials(MASH)["skill"]) == 9
    assert get_growth_materials(99999) == {"ascension": {}, "skill": {}}


# ---------- parse_servant ----------

def test_altria_before_and_after():
    data = record(ALTRIA)
    best, before = parse_servant(data), parse_servant(data, strengthened_skills=(True, False, False), strengthened_np=False)
    assert [s.name for s in best.skills] == ["Charisma B", "Dragon's Core B", "Shining Path EX"]
    assert [s.name for s in before.skills] == ["Charisma B", "Mana Burst A", "Intuition A"]
    assert E.NP_CHARGE in types(best.skills[2]) and types(before.skills[2]) == {E.STAR_GAIN}
    assert (best.noble_phantasm.damage_mult, before.noble_phantasm.damage_mult) == (4.0, 3.0)
    assert (best.max_hp, best.atk, best.passives) == (before.max_hp, before.atk, before.passives)


def test_slots_are_independent():
    data = record(ALTRIA)
    best = parse_servant(data)
    one = parse_servant(data, strengthened_skills=[True, True, False])
    assert one.skills[:2] == best.skills[:2] and one.skills[2] != best.skills[2]
    assert one.noble_phantasm == best.noble_phantasm
    np = parse_servant(data, strengthened_np=False)
    assert np.skills == best.skills and np.noble_phantasm != best.noble_phantasm


def test_levels_apply_to_the_old_versions():
    s = parse_servant(record(ALTRIA), np_level=5, skill_levels=(1, 1, 1), **PLAIN)
    assert s.noble_phantasm.damage_mult == 5.0
    assert s.skills[1].cooldown == 7 and s.skills[1].effects[0].value == pytest.approx(0.3)


def test_flags_change_only_slots_with_an_upgrade():
    for r in records():
        best, before = parse_servant(r), parse_servant(r, **PLAIN)
        slots = get_rankup_slots(r["collectionNo"])
        assert best == parse_servant(r, strengthened_skills=(True, True, True), strengthened_np=True)
        for num, (new, old) in enumerate(zip(best.skills, before.skills, strict=True), 1):
            if num not in slots["skills"]:
                # An NP change picks its default by the NPs' card types, which no upgrade alters
                assert new == old, (r["name"], num)
        assert slots["np"] or best.noble_phantasm == before.noble_phantasm, r["name"]


def test_emiya_switches_to_the_np_of_the_same_strength():
    data = record(EMIYA)
    best, before = parse_servant(data), parse_servant(data, strengthened_np=False)
    assert [v.damage_mult for v in best.np_variants] == [6.0]
    assert [(v.card_type, v.damage_mult) for v in before.np_variants] == [(CardType.ARTS, 4.5)]
    assert parse_servant(data, **PLAIN).np_variants == ()


def test_mash_starts_with_lord_chaldeas():
    s = parse_servant(record(MASH), **PLAIN)
    assert [k.name for k in s.skills] == [k["name"] for k in sp.STORY_FORMS["mash_base"]["skills"]]
    assert s.noble_phantasm.name == "Lord Chaldeas"


def test_wrong_number_of_flags():
    with pytest.raises(ValueError, match="strengthened_skills"):
        parse_servant(record(ALTRIA), strengthened_skills=(False, True))


def test_without_the_file(monkeypatch, tmp_path):
    data = record(ALTRIA)
    best = parse_servant(data)
    monkeypatch.setattr(sp, "_RANKUP_MATS_PATH", tmp_path / "missing.json")
    load_rankup_mats.cache_clear()
    try:
        assert load_rankup_mats() == {}
        assert get_rankup_slots(ALTRIA) == {"skills": [], "np": False}
        assert get_growth_materials(ALTRIA) == {"ascension": {}, "skill": {}}
        assert parse_servant(data, **PLAIN) == best
    finally:
        load_rankup_mats.cache_clear()


# ---------- the script ----------

def version(priority: int, name: str, quest: int = 0, value: int = 0) -> dict:
    return {"priority": priority, "name": name, "condQuestId": quest, "value": value}


def trim(v: dict) -> dict:
    return {k: v[k] for k in ("priority", "name", "value")}


def test_rankup_picks_the_first_real_version():
    line = [version(0, "variant", 9), version(100, "???"), version(101, "NP", 1), version(102, "???", 2, 5), version(103, "NP", 1, 5)]
    base, trimmed = rankup(line, 103, trim)
    assert base is line[2] and trimmed == {
        "priority": 101, "name": "NP", "value": 0, "has_rankup": True, "base_name": "NP", "strengthened_name": "NP", "quest_id": 2}
    assert rankup(line, 101, trim) is None  # upgrades that the servant DB does not have yet
    assert rankup([version(1, "A"), version(2, "A", 0, 5)], 2, trim) is None  # no quest
    assert rankup([version(1, "A"), version(2, "A", 7)], 2, trim) is None  # no difference


def test_trim_materials():
    items = {}
    assert trim_materials({"1": {"qp": 5, "items": [{"item": {"id": 3, "name": "Bone", "icon": "x"}, "amount": 2}]}}, items) == {
        "1": {"qp": 5, "items": [{"id": 3, "name": "Bone", "amount": 2}]}}
    assert items == {3: "Bone"}


def test_build_refuses_an_export_without_a_known_servant():
    with pytest.raises(ValueError, match="Altria"):
        build([], [record(ALTRIA)])
