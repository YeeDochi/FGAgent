"""What the app gets to rate parties without the simulator."""
from __future__ import annotations

import json

import pytest

from harness import atlas_cards
from harness import port_decks as pd
from simulator import CardType, Effect, EffectType, TargetType
from fake_screens import needs_faces


def test_only_what_changes_with_the_level_is_written_for_every_level():
    assert pd._levels([5, 5, 5]) == 5 and pd._levels([1, 2, 2]) == ["=", 1, 2, 2]
    rows = [{"type": "ATK_UP", "value": v, "turns": 3} for v in (0.1, 0.2)]
    assert pd._levels(rows) == {"type": "ATK_UP", "value": ["=", 0.1, 0.2], "turns": 3}
    assert pd._levels([[1, 2], [1, 3]]) == [1, ["=", 2, 3]]
    assert pd._levels([[1], [1, 2]]) == ["=", [1], [1, 2]]  # not the same effects


def test_numbers_are_written_without_noise():
    assert pd._plain(3.0) == 3 and isinstance(pd._plain(3.0), int)
    assert pd._plain((0.5, 2.0)) == [0.5, 2] and pd._plain(True) is True


def effect(kind, **more):
    return Effect(kind, value=0.3, target=TargetType.SELF, **more)


def test_an_effect_without_what_is_usual():
    assert pd._effect(effect(EffectType.ATK_UP, turns=3)) == {"type": "ATK_UP", "target": "SELF", "value": 0.3, "turns": 3}
    assert pd._effect(effect(EffectType.ATK_UP, turns=3, probability=0.6))["chance"] == 0.6


def test_only_the_first_option_of_a_choice_counts():
    found = pd._effects([effect(EffectType.ATK_UP), effect(EffectType.ATK_UP, choice=1), effect(EffectType.ATK_UP, choice=2)])
    assert [e.get("other", False) for e in found] == [False, False, True]


def test_a_servant():
    altria = pd.servant(2)
    assert (altria["className"], altria["rarity"], len(altria["skills"]), len(altria["deck"])) == ("saber", 5, 3, 5)
    assert set(altria["hits"]) == {c.name for c in pd.ALL}
    atk = next(e for e in altria["skills"][0]["effects"] if e["type"] == "ATK_UP")
    for level in (1, 6, 10):
        [there] = [e for e in pd._build(2, skill_levels=(level,) * 3).skills[0].effects if e.effect_type is EffectType.ATK_UP]
        assert atk["value"][level] == pytest.approx(there.value)
    # Her Noble Phantasm grows with its own level only
    assert altria["np"]["card"] == CardType.BUSTER.name and altria["np"]["aoe"] and len(altria["np"]["mult"]) == 6


def test_craft_essences_with_and_without_all_limit_breaks():
    kaleidoscope = next(ce for ce in pd.craft_essences() if ce["number"] == 34)
    assert (kaleidoscope["usual"]["np"], kaleidoscope["full"]["np"]) == (80, 100)


def test_a_servant_before_and_after_each_rank_up():
    emiya = pd.servant(11)
    assert [len(v) for v in emiya["skillVersions"].values()] == [2, 2, 3] and len(emiya["npVersions"]) == 2
    korea = atlas_cards.korea(pd._records()[11])
    assert emiya["skills"] == [emiya["skillVersions"][str(i + 1)][done] for i, done in enumerate(korea.skills)]
    assert emiya["np"] == emiya["npVersions"][korea.np]["np"] != emiya["npVersions"][0]["np"]
    assert len(emiya["atkByLevel"]) == len(emiya["hpByLevel"]) == 120 and emiya["atkByLevel"][79] == emiya["atk"]


def test_versions_by_the_number_of_upgrades():
    def versions(*rows):
        return atlas_cards.upgrades({"priority": p, "strengthStatus": s, "condQuestId": q, "id": i} for i, (p, s, q) in enumerate(rows))

    assert [v["id"] for v in versions((1, 0, 0)).values()] == [0]
    assert {n: v["id"] for n, v in versions((1, 1, 0), (2, 99, 5)).items()} == {0: 0, 1: 1}
    assert {n: v["id"] for n, v in versions((1, 2, 0), (2, 1, 5), (3, 99, 6)).items()} == {0: 0, 1: 1, 2: 2}
    # Forms: the last one counts. What Mash only has with a costume does not
    assert {n: v["id"] for n, v in versions((1, 1, 0), (2, 1, 0), (3, 99, 5)).items()} == {0: 1, 1: 2}
    assert {n: v["id"] for n, v in versions((1, 0, 0), (2, 0, 7), (7, 0, 0)).items()} == {0: 1}


def test_a_craft_essence_of_a_bond_names_its_servant():
    [castle] = [ce for ce in pd.craft_essences() if ce["number"] == 197]
    assert castle["only"] == [47] and castle["full"]["effects"]


def test_traits_that_matter_to_nobody_are_left_out():
    rows = [{"traits": ["fae"], "skills": [{"effects": [{"versus": ["dragon"]}, {"needs": ["divine"]}]}], "np": {"traits": ["king"]}}]
    assert pd.known_traits(rows) == {"dragon", "divine", "king"}


def test_story_battles_share_their_enemies(monkeypatch):
    war = pd.story_battles()[0]
    some = {**war, "battles": war["battles"][:3]}
    monkeypatch.setattr(pd, "story_battles", lambda: [some])
    out = pd.stories({"divine"})
    [found] = out["wars"]
    assert found["id"] == war["id"] and [b["key"] for b in found["battles"]] == [b["key"] for b in some["battles"]]
    waves, _ = pd._battle(some["battles"][0]["key"])
    first = found["battles"][0]["waves"]
    assert [[out["enemies"][i]["hp"] for i in wave] for wave in first] == [[e.max_hp for e in wave] for wave in waves]
    assert len({json.dumps(e) for e in out["enemies"]}) == len(out["enemies"])
    assert {t for e in out["enemies"] for t in e["traits"]} <= {"divine"}


def test_a_boss_that_starts_with_a_buff_has_its_state():
    [boss] = [b for b in pd.bosses({"buffDefUp", "divine", "fae"}) if b["key"] == "lb6_cernunnos"]
    assert "buffDefUp" in boss["waves"][0][0]["traits"]


@needs_faces
def test_samples(tmp_path, monkeypatch):
    wars = pd.story_battles()[:3]  # there have to be 48 battles to choose from
    monkeypatch.setattr(pd, "story_battles", lambda: wars)
    assert pd.main(["samples", str(tmp_path), "--decks", "2"]) == 0
    parties, scores, seeds = (json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8")) for name in ("parties", "scores", "seeds"))
    assert len(parties) == len(scores) == 2 and all(len(p["members"]) == 6 and len(p["features"]) == 445 for p in parties)
    assert all(0 <= p["forecast"][0] <= 1 for p in parties)
    stories = json.loads((tmp_path / "stories.json").read_text(encoding="utf-8"))
    assert len(stories) == 24 and any(s["plan"] for s in stories) and any(s["limit"] for s in stories)
    for story in (s for s in stories if s["plan"]):
        plan, numbers = story["plan"], {m["number"] for m in story["members"]}
        assert plan["friend"] in {number for number, _ in story["friends"]} and 0 <= plan["forecast"][0] <= 1
        assert {number for number, _, _ in plan["members"]} <= numbers and len(plan["members"]) <= 5
    for box in seeds:
        owned = [tuple(ce) for ce in box["ces"]]
        for party in box["parties"]:
            assert len(set(party["members"])) == 6 and all(owned.count(tuple(ce)) for ce in party["ces"] if ce)
