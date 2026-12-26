"""The enemies of story battles: the files in harness/assets/story, and which battle is on the screen."""
import json
from dataclasses import replace

import numpy as np
import pytest

from server.advisor import build_env_from_state_dict, quest_enemy
from server.bridge_server import _normalize_request
from harness import battle_ocr
from harness.client import ServantSkill
from harness.config import EnemyConfig, parse_config
from harness.geometry import Geometry
from harness.locations import Locations
from harness.state import BattleState
from harness.story_battles import FOLDER, StoryBattle, StoryFinder, Wave, export, load_battles
from harness.vision import EnemyGauge, Frame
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


# -- in a battle ------------------------------------------------------------------------------------
@pytest.fixture
def play(monkeypatch):
    """Lets a BattleState look at made-up enemies on a black screen."""
    config = {"party": ["artoria", "zhuge_liang"], "waves": [[{"name": "x", "class_name": "lancer", "max_hp": 77}]]}
    frame, loc = Frame(np.zeros((1080, 1920, 3), np.uint8), "Kr"), Locations(Geometry(1920, 1080))

    def start(**story):
        state = BattleState(parse_config({**config, "story": story}))

        def look(wave, enemies, new_turn=True):
            """`enemies`: slot -> HP, or (HP, gauge)"""
            seen = {s: e if isinstance(e, tuple) else (e, {}) for s, e in enemies.items()}
            gauges = [EnemyGauge(**{"present": True, "breaks": 0, **seen[s][1]}) if s in seen else EnemyGauge() for s in range(3)]
            monkeypatch.setattr(battle_ocr, "read_wave_counter", lambda *a: wave)
            monkeypatch.setattr("harness.state.read_enemy_gauge", lambda f, l, s: gauges[s])
            monkeypatch.setattr(battle_ocr, "read_enemy_hp", lambda *a: [seen[s][0] if s in seen else None for s in range(3)])
            if new_turn:
                state.begin_turn(frame, loc)
            state.read_battle(frame, loc)
            request = state.request()
            return [(e["class_name"], e["hp"], e["max_hp"]) for e in request["enemies"] if e["alive"]], request

        return state, look

    return start


def test_enemies_come_from_the_database(play, caplog):
    state, look = play()
    enemies, request = look((1, 1), {0: 2207, 1: 1004, 2: 1807})
    assert enemies == [("saber", 2207, 2207), ("saber", 1004, 1004), ("saber", 1807, 1807)]
    assert state.snapshot()["story_battle"] == "마슈의 특훈 (1000008/1)"
    assert "not in the config" not in caplog.text and "config lists" not in caplog.text
    # The reserve counts as another wave, as it did in the training
    assert (request["wave"], request["total_waves"]) == (1, 2)
    assert [[e["max_hp"] for e in wave] for wave in request["remaining_waves"]] == [[2207, 2207, 3227]]
    assert state.cfg.waves[0][0].max_hp == 77


def test_reserve_takes_the_places_of_the_fallen(play):
    state, look = play()
    look((1, 1), {0: 2207, 1: 1004, 2: 1807})
    state.buffs_cast(ServantSkill(1, 2, None))
    debuffed = [len(e["buffs"]) for e in state.request()["enemies"]]

    # The one in the middle was only hurt, the others have been replaced by the first two of the reserve
    enemies, request = look((1, 1), {0: (2207, {"charge": 0, "charge_max": 4}), 1: 900, 2: 2207})
    assert enemies == [("saber", 2207, 2207), ("saber", 900, 1004), ("saber", 2207, 2207)]
    # The left one looks as before: nobody can tell that it is new, but it is the same to the model
    assert len(state.enemy_reserve) == 2 and state.enemy_reserve[-1].max_hp == 3227
    now = [len(e["buffs"]) for e in request["enemies"]]
    assert now[1] == debuffed[1] and now[2] == 0

    # Now there is room for one more, so nobody is left in reserve
    enemies, request = look((1, 1), {0: 3227, 1: 10})
    assert enemies == [("saber", 3227, 3227), ("saber", 10, 1004)]
    assert (request["wave"], request["total_waves"], request["remaining_waves"]) == (1, 1, [])


def test_reserve_enters_a_place_that_was_empty(play):
    b = next(b for b in BATTLES.values() if list(b.waves[-1].front) == [1] and len(b.waves[-1].reserve) > 3)
    state, look = play()
    wave, total = b.waves[-1], len(b.waves)
    look((total, total), {1: (wave.front[1].max_hp, {"charge_max": wave.front[1].charge_max})})
    assert state.found
    entering = wave.reserve[0]
    enemies, _ = look((total, total), {1: 5, 2: entering.max_hp})
    assert (entering.class_name, entering.max_hp, entering.max_hp) in enemies and not state.guessed


def test_other_battles_use_the_config(play):
    state, look = play()
    enemies, request = look((1, 2), {2: 76})
    assert enemies == [("lancer", 76, 77)] and state.found is None and request["total_waves"] == 1
    state, look = play(recognize_battles=False)
    assert look((1, 1), {0: 2207, 1: 1004, 2: 1807})[0][0][0] == "lancer" and state.found is None


def test_hurt_enemies_are_not_looked_up(play):
    state, look = play()
    look((1, 1), {2: 5})
    look((1, 1), {0: 2207, 1: 1004, 2: 1807})
    assert state.found is None


def test_first_look_can_be_repeated(play):
    state, look = play()
    look((1, 1), {0: (None, {}), 1: (None, {}), 2: (None, {})})
    assert state.found is None
    enemies, _ = look((1, 1), {0: 2207, 1: 1004, 2: 1807}, new_turn=False)
    assert state.found and [e[0] for e in enemies] == ["saber"] * 3 and len(state.wave_enemies) == 3


def test_huge_reserves_do_not_go_beyond_the_training(play):
    b = max(BATTLES.values(), key=lambda b: len(b.waves[0].reserve) if b.waves[0].front and len(b.waves) == 1 else 0)
    front = b.waves[0].front
    hp, gauges = screen(front)
    state, look = play()
    _, request = look((1, 1), {s: (hp[s], {"breaks": gauges[s].breaks, "charge_max": gauges[s].charge_max}) for s in front})
    assert state.found and len(b.waves[0].reserve) > 9 and request["total_waves"] == 3 and len(request["remaining_waves"]) == 2


def test_files_have_what_the_app_reads():
    """`StoryBattle` and `BattleSetup.Enemy` in the FGAgent app have the same names."""
    enemies = [e for path in FOLDER.glob("war_*.json") for b in json.loads(path.read_text(encoding="utf-8"))["battles"]
               for w in b["waves"] for e in (*w["front"].values(), *w.get("reserve", ()))]
    assert {k for e in enemies for k in e} == {
        "name", "class_name", "max_hp", "charge_max", "break_bars", "np_aoe",
        "atk", "attribute", "np_mult", "max_actions", "crit_rate", "skill_count", "buffs"}
    assert all("atk" in e for e in enemies)
    data = json.loads((FOLDER / "war_100.json").read_text(encoding="utf-8"))
    assert set(data) == {"war", "battles"} and {k for b in data["battles"] for k in b} == {"key", "name", "phases", "field", "waves"}
    assert {k for b in data["battles"] for w in b["waves"] for k in w} == {"front", "reserve"}


# -- how strong everybody really is ------------------------------------------------------------------
def test_servants_are_as_strong_as_they_look(play, monkeypatch):
    state, look = play()
    state.cfg.skill_levels = [[4, 2, 1], [1, 1, 1]]
    monkeypatch.setattr(battle_ocr, "read_ally_hp", lambda *a: [1500, 6000, None])
    look((1, 1), {2: 5})
    monkeypatch.setattr(battle_ocr, "read_ally_hp", lambda *a: [900, None, None])
    _, request = look((1, 1), {2: 5})
    assert [(p["hp"], p["max_hp"], p["skill_levels"]) for p in request["party"]] == [(900, 1500, [4, 2, 1]), (6000, 6000, [1, 1, 1])]

    data, warnings = _normalize_request(request)
    assert not [w for w in warnings if "party" in w]
    env = build_env_from_state_dict(data)
    artoria, full = env.eng.party[0], find_servant("artoria")
    assert (artoria.hp, artoria.max_hp, artoria.skill_levels) == (900, 1500, (4, 2, 1))
    assert artoria.atk == round(full.atk * 1500 / full.max_hp)


def test_hp_seen_late_is_no_full_hp(play, monkeypatch):
    state, look = play()
    monkeypatch.setattr(battle_ocr, "read_ally_hp", lambda *a: [1500, 6000, None])
    _, request = look((2, 3), {2: 5})
    assert all("max_hp" not in p for p in request["party"])


def test_server_knows_what_no_screen_shows(play):
    state, look = play()
    _, request = look((1, 1), {0: 2207, 1: 900, 2: 1807})
    assert state.found is None  # hurt
    state, look = play()
    look((1, 1), {0: 2207, 1: 1004, 2: 1807})
    _, request = look((1, 1), {0: 2207, 1: 900, 2: 1807})
    known = [e for wave in load_quest("1000008/1") for e in wave]
    data, warnings = _normalize_request(request)
    assert not [w for w in warnings if "source" in w]
    env = build_env_from_state_dict(data)
    for shown, real in zip([*env.eng.enemies, *env.eng.waves[1]], [known[i] for i in (2, 1, 0, 3, 4, 5)], strict=True):
        assert (shown.name, shown.max_hp, shown.atk, shown.traits, shown.crit_rate) == (
            real.name, real.max_hp, real.atk, real.traits, real.crit_rate)
    assert env.eng.enemies[1].hp == 900
    assert env.eng.field_traits == set(load_quest_field("1000008/1"))


@pytest.mark.parametrize("key, class_name", [("1000411/4", "demonGodPillar"), ("1000718/5", "beastII")])
def test_server_knows_enemies_of_classes_that_no_servant_has(play, key, class_name):
    wave = BATTLES[key].waves[0]
    _, look = play()
    _, request = look((1, 1), {s: (e.max_hp, {"breaks": len(e.break_bars)}) for s, e in wave.front.items()})
    data, warnings = _normalize_request(request)
    assert not [w for w in warnings if "source" in w or "class_name" in w]
    [boss] = [e for e in build_env_from_state_dict(data).eng.enemies if e.class_name == class_name][:1]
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
