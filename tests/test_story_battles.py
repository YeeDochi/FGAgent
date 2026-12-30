"""The enemies of story battles: the files in harness/assets/story, and which battle is on the screen."""
import json
from dataclasses import replace

import pytest

from server.advisor import build_env_from_state_dict, quest_enemy
from server.bridge_server import _normalize_request
from harness.story_battles import FOLDER, EnemyConfig, StoryBattle, StoryFinder, Wave, export, load_battles
from harness.vision import EnemyGauge
from sheba.servant_lookup import find_servant
from simulator import story_db
from simulator.quests import load_quest, load_quest_field

BATTLES = {b.key: b for b in load_battles()}


def screen(front, **gauge):
    """(HP, gauges) of a wave's enemies as they look before anybody was hurt."""
    hp = [front[s].max_hp if s in front else None for s in range(3)]
    gauges = [EnemyGauge(True, False, len(front[s].break_bars), 0, front[s].charge_max or None) if s in front else EnemyGauge()
              for s in range(3)]
    return hp, [replace(g, **gauge) if g.present else g for g in gauges]


def enemy(hp, class_name="saber", charge_max=3, **more):
    return EnemyConfig("Skeleton", class_name, hp, charge_max, **more)


def battle(key, *waves, field=()):
    return StoryBattle(key, f"Battle {key}", field, waves)


# -- the files --------------------------------------------------------------------------------------
@pytest.mark.parametrize("war", story_db.list_wars() or [pytest.param(0, marks=pytest.mark.skip("no story database"))])
def test_files_are_those_of_the_database(war, tmp_path, monkeypatch):
    monkeypatch.setattr(story_db, "list_wars", lambda *a: [war])
    export(tmp_path)
    [path] = tmp_path.iterdir()
    assert path.read_bytes() == (FOLDER / path.name).read_bytes(), "run python -m harness.story_battles"


def test_what_enemies_can_leave_on_somebody():
    """Each buff once, with the value that the icon on the screen does not show."""
    enemies = [e for path in FOLDER.glob("war_*.json") for b in json.loads(path.read_text("utf8"))["battles"]
               for w in b["waves"] for e in (*w["front"].values(), *w.get("reserve", ()))]
    casts = [e["casts"] for e in enemies if "casts" in e]
    assert {c["to"] for of in casts for c in of} == {"self", "allies", "foes"}
    assert any(c["buff"].get("value") for of in casts for c in of)
    for of in casts:
        assert len(of) == len({json.dumps(c, sort_keys=True) for c in of})


def test_places_are_those_of_the_screen():
    """In the game, the first enemy of the data stands on the right. Seen in this battle on the Korean server."""
    [wave] = BATTLES["1000008/1"].waves
    assert {slot: e.max_hp for slot, e in wave.front.items()} == {0: 2207, 1: 1004, 2: 1807}
    assert [e.max_hp for e in wave.reserve] == [2207, 2207, 3227]
    assert BATTLES["1000008/1"].name == "마슈의 특훈"


def test_most_waves_are_known_at_first_sight():
    waves = known = 0
    for b in BATTLES.values():
        finder = StoryFinder(load_battles())
        for i, wave in enumerate(b.waves):
            found = finder.look(i, len(b.waves), *screen(wave.front))
            waves += 1
            if found:
                known += 1
                assert found.wave.facts == wave.facts and b in found.battles
    assert waves > 2100 and known / waves > 0.93


# -- finding ----------------------------------------------------------------------------------------
def test_what_cannot_be_read_does_not_matter():
    front = BATTLES["1000008/1"].waves[0].front
    hp, gauges = screen(front, breaks=None, charge_max=None)
    found = StoryFinder(load_battles()).look(0, 1, [None, *hp[1:]], gauges)
    assert found.battles == (BATTLES["1000008/1"],) and str(found) == "마슈의 특훈 (1000008/1)"
    assert StoryFinder(load_battles()).look(0, 1, [None] * 3, gauges) is None


@pytest.mark.parametrize("change", ["hp", "place", "waves", "breaks"])
def test_what_differs_is_another_battle(change):
    front = {2: enemy(1000, break_bars=[500])}
    finder = StoryFinder([battle("1/1", Wave(front))])
    hp, gauges = screen(front)
    assert finder.look(0, 1, hp, gauges)
    if change == "hp":
        hp = [None, None, 999]
    elif change == "place":
        hp, gauges = hp[::-1], gauges[::-1]
    elif change == "breaks":
        gauges[2] = replace(gauges[2], breaks=0)
    assert finder.look(0, 2 if change == "waves" else 1, hp, gauges) is None


def test_battles_that_start_alike():
    same, saber, archer = Wave({2: enemy(1000)}), Wave({2: enemy(2000)}), Wave({2: enemy(2000, "archer")})
    last = Wave({1: enemy(3000)})
    battles = [battle("1/1", same, saber, last), battle("1/2", same, archer, last), battle("1/3", same, saber, last)]
    finder = StoryFinder(battles)
    found = finder.look(0, 3, *screen(same.front))
    assert len(found.battles) == 3 and found.wave == same and found.later == ()
    assert str(found) == "Battle 1/1 (1/1) or 2 more like it"
    # The class cannot be read, so nothing is better than a guess
    assert finder.look(1, 3, *screen(saber.front)) is None
    assert finder.look(2, 3, *screen(last.front)).wave == last


def test_gauges_decide_between_battles_that_are_alike_otherwise():
    long, short = battle("1/1", Wave({2: enemy(1000, "saber", 5)})), battle("1/2", Wave({2: enemy(1000, "archer", 3)}))
    none = battle("1/3", Wave({2: enemy(1000, "lancer", 0)}))
    finder = StoryFinder([long, short, none])
    for b in (long, short, none):
        assert finder.look(0, 1, *screen(b.waves[0].front)).battles == (b,)
        finder = StoryFinder([long, short, none])


def test_later_waves_correct_the_first():
    first, other = battle("1/1", Wave({2: enemy(1000)}), Wave({2: enemy(1)})), battle("2/1", Wave({2: enemy(7)}), Wave({2: enemy(2)}))
    finder = StoryFinder([first, other])
    assert finder.look(0, 2, *screen(first.waves[0].front)).battles == (first,)
    assert finder.look(1, 2, *screen(other.waves[1].front)).battles == (other,)


def test_files_have_what_the_app_reads():
    """`StoryBattle` and `BattleSetup.Enemy` in the FGAgent app have the same names."""
    enemies = [e for path in FOLDER.glob("war_*.json") for b in json.loads(path.read_text(encoding="utf-8"))["battles"]
               for w in b["waves"] for e in (*w["front"].values(), *w.get("reserve", ()))]
    assert {k for e in enemies for k in e} == {
        "name", "class_name", "max_hp", "charge_max", "break_bars", "np_aoe",
        "atk", "attribute", "np_mult", "max_actions", "crit_rate", "skill_count", "buffs", "casts"}
    assert {k for e in enemies for cast in e.get("casts", ()) for k in cast} == {"to", "buff"}
    assert {cast["to"] for e in enemies for cast in e.get("casts", ())} <= {"self", "allies", "foes"}
    assert all("atk" in e for e in enemies)
    data = json.loads((FOLDER / "war_100.json").read_text(encoding="utf-8"))
    assert set(data) == {"war", "name", "battles"} and data["name"] == "후유키"
    assert {k for b in data["battles"] for k in b} == {"key", "name", "phases", "field", "waves"}
    assert {k for b in data["battles"] for w in b["waves"] for k in w} == {"front", "reserve"}


# -- how strong everybody really is ------------------------------------------------------------------
def asked(party=({"name": "mash"},), **more):
    """What the server makes of such a request, and its warnings"""
    data, warnings = _normalize_request({"party": [dict(p) for p in party], **more})
    return build_env_from_state_dict(data), warnings


def told(e, **more):
    """What a program can say about an enemy of these files"""
    return {"name": e.name, "class_name": e.class_name, "max_hp": e.max_hp, "charge_max": e.charge_max, "break_bars": list(e.break_bars),
            "source": e.source, **more}


def test_servants_are_as_strong_as_they_look():
    env, warnings = asked([{"name": "artoria", "hp": 900, "max_hp": 1500, "skill_levels": [4, 2, 1]}], enemies=[{"class_name": "saber", "max_hp": 5}])
    assert not [w for w in warnings if "party" in w]
    artoria, full = env.eng.party[0], find_servant("artoria")
    assert (artoria.hp, artoria.max_hp, artoria.skill_levels) == (900, 1500, (4, 2, 1))
    assert artoria.atk == round(full.atk * 1500 / full.max_hp)


def test_server_knows_what_no_screen_shows():
    battle = BATTLES["1000008/1"]
    [wave] = battle.waves
    enemies = [told(wave.front[s], **({"hp": 900} if s == 1 else {})) for s in range(3)]
    env, warnings = asked(enemies=enemies, wave=1, total_waves=2, remaining_waves=[[told(e) for e in wave.reserve]],
                          field_traits=list(battle.field))
    assert not [w for w in warnings if "source" in w or "field" in w]
    known = [e for wave in load_quest("1000008/1") for e in wave]
    for shown, real in zip([*env.eng.enemies, *env.eng.waves[1]], [known[i] for i in (2, 1, 0, 3, 4, 5)], strict=True):
        assert (shown.name, shown.max_hp, shown.atk, shown.traits, shown.crit_rate) == (
            real.name, real.max_hp, real.atk, real.traits, real.crit_rate)
    assert env.eng.enemies[1].hp == 900
    assert env.eng.field_traits == set(load_quest_field("1000008/1"))


@pytest.mark.parametrize("key, class_name", [("1000411/4", "demonGodPillar"), ("1000718/5", "beastII")])
def test_server_knows_enemies_of_classes_that_no_servant_has(key, class_name):
    env, warnings = asked(enemies=[told(e) for _, e in sorted(BATTLES[key].waves[0].front.items())])
    assert not [w for w in warnings if "source" in w or "class_name" in w]
    [boss] = [e for e in env.eng.enemies if e.class_name == class_name][:1]
    assert boss.atk == next(e for e in load_quest(key)[0] if e.class_name == class_name).atk != 10000


@pytest.mark.parametrize("key", ["1000011/1", "3000308/3", "2000206/2"])
def test_sources_are_those_of_load_quest(key):
    if key not in BATTLES:
        pytest.skip("not in the story database")
    known = [e for wave in load_quest(key) for e in wave]
    listed = [e for wave in BATTLES[key].waves for e in (*sorted(wave.front.values(), key=lambda e: int(e.source.split("#")[1])), *wave.reserve)]
    assert [(e.name, e.max_hp) for e in map(quest_enemy, [e.source for e in listed])] == [(e.name, e.max_hp) for e in listed]
    assert [e.name for e in listed] == [e.name for e in known]


def test_broken_bars_and_their_effects():
    boss = next(e for b in BATTLES.values() for w in b.waves for e in w.front.values() if len(e.break_bars) == 2)
    env = build_env_from_state_dict({"party": [{"name": "mash"}], "enemies": [
        {"name": "x", "class_name": boss.class_name, "hp": 5, "max_hp": boss.break_bars[0], "break_bars": boss.break_bars[1:],
         "source": boss.source}]})
    [enemy] = env.eng.enemies
    assert (enemy.max_hp, enemy.break_bars_remaining, enemy.name) == (boss.break_bars[0], 1, "x")
    assert enemy.atk == quest_enemy(boss.source).atk != 10000


@pytest.mark.parametrize("field, value, where", [
    ("skill_levels", [11, 1, 1], "party"), ("skill_levels", "10", "party"), ("max_hp", -1, "party"), ("atk", "many", "party"),
    ("source", "1000008/1#99", "enemies"), ("source", "nothing", "enemies"), ("source", 5, "enemies"),
    ("source", "data/quest_shinjuku_moriarty.json#0", "enemies"), ("source", "1000008/1#0", "enemies"),
])
def test_server_ignores_nonsense(field, value, where):
    request = {"party": [{"name": "mash"}], "enemies": [{"name": "x", "class_name": "lancer", "hp": 5}], "field_traits": "sun"}
    request[where][0][field] = value
    data, warnings = _normalize_request(request)
    assert field not in data[where][0] and "field_traits" not in data
    assert any(f"{where}[0].{field}" in w for w in warnings) and any("field_traits" in w for w in warnings)
    build_env_from_state_dict(data)
