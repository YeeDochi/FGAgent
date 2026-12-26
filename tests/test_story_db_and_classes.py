import gzip
import io
import json
import sys
import urllib.error
from pathlib import Path

import numpy as np
import pytest

from env import fgo_sim_env as fse
from env.fgo_sim_env import NUM_ACTIONS, OBS_DIM, FGOSimEnv
from scripts import build_story_db as builder
from scripts import export_android_story_db as android
from simulator import formulas as F
from simulator import story_db
from simulator.engine import BattleEngine
from simulator.models import CardType, Enemy, normalize_class_name
from simulator.quests import FIELD_SIZE, load_quest, load_quest_field, load_quest_rules, parse_enemy
from simulator.servant_pool import load_preset

QUEST_FILE = Path(__file__).resolve().parents[1] / "data" / "quest_shinjuku_moriarty.json"
BOSS_CLASSES = ("demonGodPillar", "beastI", "beastII", "beastIII", "beastIIIR", "beastIIIL", "beastIV")
PARTY = ("cu_chulainn", "zhuge_liang", "altria_caster", "artoria", "heracles", "mash")


def foe(cls, **kw):
    return Enemy(**dict(name=cls, class_name=cls, max_hp=400_000, atk=6_000, attribute="beast", np_aoe=True) | kw)


def play(env, seed):
    """One battle with random valid actions."""
    obs, info = env.reset(seed=seed)
    rng, done = np.random.default_rng(seed), False
    while not done:
        assert obs.shape == (OBS_DIM,) and env.observation_space.contains(obs)
        obs, _, terminated, truncated, info = env.step(int(rng.choice(np.flatnonzero(info["action_mask"]))))
        done = terminated or truncated
    return info


# ---------- classes ----------

def expected_advantages():
    """(attacker, defender) -> multiplier for every pair with an enemy-only class that is not 1.0 (Atlas NA)."""
    out = {}
    for boss in ("demonGodPillar", "beastI"):
        out |= {(c, boss): 2.0 for c in ("rider", "caster", "assassin")}
        out[("berserker", boss)] = 1.5
        out |= {(boss, c): 2.0 for c in ("saber", "archer", "lancer", "berserker")}
        out[(boss, "avenger")] = 0.5
    out |= {("alterEgo", b): 1.2 for b in ("beastIII", "beastIIIR", "beastIIIL")}
    out[("moonCancer", "beastIIIR")] = 1.2
    out[("foreigner", "beastIIIL")] = 1.2
    out[("beastIV", "caster")] = 0.5
    return out


def test_class_advantages_of_the_boss_classes():
    pairs = [(a, d) for a in F.VALID_CLASSES for d in F.VALID_CLASSES if {a, d} & set(BOSS_CLASSES)]
    assert {p: F.class_advantage(*p) for p in pairs if F.class_advantage(*p) != 1.0} == expected_advantages()


def test_damage_against_a_pillar():
    plain = F.card_damage(10_000, CardType.ARTS, 1, atk_class="rider", def_class="rider")
    assert F.card_damage(10_000, CardType.ARTS, 1, atk_class="rider", def_class="demonGodPillar") == pytest.approx(plain * 2)
    assert F.np_damage(10_000, CardType.ARTS, 4, atk_class="saber", def_class="demonGodPillar") == pytest.approx(
        F.np_damage(10_000, CardType.ARTS, 4, atk_class="saber", def_class="saber"))
    assert F.card_damage(10_000, CardType.ARTS, 1, atk_class="beastI", def_class="saber") == pytest.approx(plain * 2)
    assert F.card_damage(10_000, CardType.ARTS, 1, atk_class="beastI", def_class="avenger") == pytest.approx(plain / 2)


@pytest.mark.parametrize("written, name", [
    ("beastIII_r", "beastIIIR"), ("beastIII_l", "beastIIIL"), ("beastIIIR", "beastIIIR"), ("beastIII", "beastIII"),
    ("demonGodPillar", "demonGodPillar"), ("demon_god_pillar", "demonGodPillar"), ("beastI", "beastI"),
    ("saber", "saber"), ("alterEgo", "alterEgo"), ("nonsense", "nonsense"),
])
def test_class_names_are_normalized(written, name):
    assert normalize_class_name(written) == name
    assert foe(written).class_name == name


def test_other_spellings_work_everywhere():
    assert F.class_advantage("alterEgo", "beastIII_l") == 1.2 and F.class_advantage("beastIII_r", "saber") == 1.0
    assert "classBeastIIIR" in foe("beastIII_r").identity()  # the trait name of the game data
    assert F.card_damage(1_000, CardType.ARTS, 1, atk_class="beastIII_r", def_class="saber") > 0


def test_boss_classes_are_not_playable():
    assert F.VALID_CLASSES - F.CLASS_ATK_MOD.keys() == set(BOSS_CLASSES)
    assert len(F.CLASS_ATK_MOD) == 14  # as many class inputs as the trained deck_net has


@pytest.mark.parametrize("cls", [*BOSS_CLASSES, "beastIII_r", "beastIII_l"])
def test_full_battle_against_a_boss_class(cls):
    eng = BattleEngine()
    eng.reset([load_preset(k) for k in PARTY], [[foe(cls, charge_max=1)]], seed=3)
    dealt = 0
    while eng.state == "ongoing" and eng.turn <= 30:
        for skill in eng.get_valid_skills():
            if skill in eng.get_valid_skills():
                eng.use_skill(*skill, next(i for i, s in enumerate(eng.party) if s.alive))
        dealt += eng.execute_cards(eng.get_valid_cards()[-3:]).total_damage
    assert dealt > 0 and eng.state in ("win", "lose")


@pytest.mark.parametrize("cls", BOSS_CLASSES)
def test_env_shows_boss_classes(cls):
    env = FGOSimEnv(custom_party=[load_preset(k) for k in PARTY], custom_waves=[[foe(cls, max_hp=150_000)]])
    play(env, 1)
    obs, _ = env.reset(seed=1)
    front, enemies = 10, OBS_DIM - fse.NUM_HAND_CARDS * fse.HAND_DIM - fse.NUM_ENEMY_SLOTS * fse.ENEMY_DIM
    expected = F.class_advantage(env.eng.party[0].class_name, cls) / 2
    assert obs[front + 5] == pytest.approx(expected) and obs[enemies + 8] == pytest.approx(expected)
    assert (OBS_DIM, NUM_ACTIONS) == (338, 56)


# ---------- new accounts ----------

@pytest.mark.parametrize("pool", ["atlas_train", "atlas_na_train", "atlas_na_unseen", "preset"])
def test_newbie_parties(pool):
    env = FGOSimEnv(newbie_prob=1.0, pool_mode=pool, ce_prob=1.0, append_prob=1.0, meta_prob=1.0, story_boss_prob=1.0)
    records, mash = fse.get_newbie_records(pool)
    full = {(d["name"], d["className"]): d for d in (*records, *([mash] if mash else []))}
    sizes, unlocked_counts, with_mash = set(), set(), 0
    for seed in range(120):
        _, info = env.reset(seed=seed)
        party = env.eng.party
        assert info["story_quest_key"] is None and env.meta_archetype is None and not env.eng.reserve
        assert 1 <= env.newbie_level <= 60
        sizes.add(len(party))
        with_mash += any(s.name == "Mash Kyrielight" for s in party)
        for s in party:
            data = full[s.name, s.class_name]
            assert s.ce is None and s.append2_level == s.append5_level == 0 and s.np_level in (1, 2)
            assert all(1 <= lv <= 4 for lv in s.skill_levels)
            assert 0.14 * data["atkMax"] < s.atk <= data["atkMax"]
            locked = [sk.min_stars >= fse.NEVER_STARS for sk in s.skills]
            assert locked == sorted(locked) and not any(locked[:1])  # only the last ones
            assert all((cd == fse.LOCKED_COOLDOWN) is no for cd, no in zip(s.cooldowns, locked))
            unlocked_counts.add(locked.count(False))
    assert sizes == {1, 2, 3} and unlocked_counts >= {1, 2, 3}
    assert (with_mash > 20) == (mash is not None)


def test_newbies_are_low_rarity():
    for pool in ("atlas_train", "atlas_na_train"):
        records, mash = fse.get_newbie_records(pool)
        assert len(records) >= 3 and all(d["rarity"] <= 3 for d in records)
        assert mash is None or mash["name"] == "Mash Kyrielight"
    assert len(fse.get_newbie_records("preset")[0]) >= 3  # the presets have no rarity


def test_skills_unlock_with_the_level():
    env = FGOSimEnv(newbie_prob=1.0)
    env.reset(seed=0)
    record = fse.get_newbie_records("atlas_train")[0][0]
    for level, count in ((1, 1), (29, 1), (30, 2), (49, 2), (50, 3), (60, 3)):
        s = env._raise_newbie(record, level)
        assert sum(sk.min_stars < fse.NEVER_STARS for sk in s.skills) == count and len(s.skills) == 3


def test_newbie_battles_run_and_can_be_won():
    env = FGOSimEnv(newbie_prob=1.0, pool_mode="atlas_na_train")
    wins = [play(env, seed)["win"] for seed in range(80)]
    assert 0.35 < np.mean(wins) < 0.9  # random play: neither hopeless nor a gift


def test_newbie_prob_yields_to_what_is_given():
    waves = [[foe("beastII", max_hp=5_000, atk=100)]]
    env = FGOSimEnv(newbie_prob=1.0, custom_waves=waves)
    env.reset(seed=0)
    assert env.newbie_level is not None and [e.name for e in env.eng.enemies] == ["beastII"]
    for kw in ({"custom_party": [load_preset("artoria")]}, {"fixed_party_keys": ("artoria",)}):
        env = FGOSimEnv(newbie_prob=1.0, **kw)
        env.reset(seed=0)
        assert env.newbie_level is None and env.party_names == [load_preset("artoria").name]


def test_newbie_prob_is_a_chance_and_off_by_default():
    env = FGOSimEnv(newbie_prob=0.5)
    levels = []
    for seed in range(60):
        env.reset(seed=seed)
        levels.append(env.newbie_level)
    assert 10 < sum(lv is not None for lv in levels) < 50
    env = FGOSimEnv()
    env.reset(seed=0)
    assert env.newbie_prob == 0.0 and env.newbie_level is None and len(env.party_names) == 6


def test_train_passes_newbie_prob_on(monkeypatch):
    from laplace import train
    monkeypatch.setattr(sys, "argv", ["train.py"])
    assert train.parse_args().newbie_prob == 0.0
    monkeypatch.setattr(sys, "argv", ["train.py", "--newbie-prob", "0.3"])
    assert train.parse_args().newbie_prob == 0.3
    assert train.make_env(0, "sim")().unwrapped.newbie_prob == 0.0
    assert train.make_env(0, "sim", newbie_prob=1.0)().unwrapped.newbie_level is not None


# ---------- story database ----------

def quest(quest_id, name, phases, **kw):
    return {"id": quest_id, "name": name, "type": "main", "phases": phases, "phasesWithEnemies": phases, "phasesNoBattle": []} | kw


@pytest.fixture
def atlas(monkeypatch):
    """A small Atlas Academy without a network. `atlas.pages` is url -> JSON or an exception, `atlas.asked` the requests."""
    battle = json.loads(QUEST_FILE.read_text("utf-8"))
    pillar = json.loads(json.dumps(battle))
    for e in pillar["stages"][0]["enemies"]:
        e["svt"]["className"] = "demonGodPillar"
    unknown = json.loads(json.dumps(battle))
    unknown["stages"][0]["enemies"][0]["svt"]["className"] = "somethingNew"

    class Atlas:
        asked: list = []
        pages = {
            "NA/war/100": {"id": 100, "name": "F", "longName": "Singularity F", "spots": [
                {"quests": [quest(1000002, "Second", [1, 2, 3], phasesNoBattle=[1], phasesWithEnemies=[2]),
                            quest(1000001, "First", [1, 2])]},
                {"quests": [quest(9, "Free Quest", [1], type="free"), quest(1000003, "Talk", [1], phasesNoBattle=[1]),
                            quest(1000001, "First", [1, 2]), quest(1000004, "Odd", [1])]},
            ]},
            "KR/war/100": {"id": 100, "name": "F", "longName": "특이점 F", "spots": [
                {"quests": [quest(1000001, "불타는 도시", [1, 2]), quest(1000002, "불타는 도시의 끝", [1])]}]},
            "NA/quest/1000001/1": battle, "NA/quest/1000001/2": pillar, "NA/quest/1000002/2": battle,
            "NA/quest/1000004/1": unknown,
        }

    def urlopen(request, timeout=None):
        page = request.full_url.removeprefix("https://api.atlasacademy.io/nice/")
        Atlas.asked.append(page)
        found = Atlas.pages.get(page, urllib.error.HTTPError(page, 404, "Not Found", None, None))
        if isinstance(found, Exception):
            raise found
        return io.BytesIO(json.dumps(found).encode("utf-8"))

    Atlas.asked = []
    monkeypatch.setattr(builder.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(builder.time, "sleep", lambda seconds: None)
    return Atlas


def build(out, *args):
    return builder.main(["--out-dir", str(out), "--delay", "0", *args])


def test_builder_writes_what_the_loader_reads(atlas, tmp_path, capsys):
    assert build(tmp_path, "--wars", "100") == 0
    assert [p.name for p in tmp_path.iterdir()] == ["war_100.json.gz"] and story_db.list_wars(tmp_path) == [100]
    saved = json.loads(gzip.decompress((tmp_path / "war_100.json.gz").read_bytes()))
    assert [(q["id"], q["name_kr"], list(q["phases"])) for q in saved["quests"]] == [
        (1000001, "불타는 도시", ["1", "2"]), (1000002, "불타는 도시의 끝", ["2"]), (1000004, None, ["1"])]
    assert sorted(p for p in atlas.asked if "quest" in p) == [
        "NA/quest/1000001/1", "NA/quest/1000001/2", "NA/quest/1000002/2", "NA/quest/1000004/1"]
    out = capsys.readouterr().out
    assert "quest 1000002: no enemy data for phase 3" in out
    assert "quest 1000004 phase 1: saved, but load_quest cannot read it" in out and "somethingNew" in out

    # The whole payload survives, and gives the same battle as the plain file
    battle = story_db.get_battle(1000001, 1, tmp_path)
    assert battle == json.loads(QUEST_FILE.read_text("utf-8"))
    waves, field = story_db.load_battle_waves(1000001, 1, tmp_path)
    assert waves == load_quest(QUEST_FILE) == load_quest(battle)
    assert field == load_quest_field(QUEST_FILE) == ("fieldCity",)
    assert load_quest_rules(battle) == {"field_traits": ("fieldCity",), "disable_order_change": False}
    with pytest.raises(KeyError, match="1000001 phase 9"):
        story_db.get_battle(1000001, 9, tmp_path)
    with pytest.raises(ValueError, match="somethingNew"):
        story_db.load_battle_waves(1000004, 1, tmp_path)


def test_pillar_battle_from_the_database_is_playable(atlas, tmp_path):
    build(tmp_path, "--wars", "100")
    waves, field = story_db.load_battle_waves(1000001, 2, tmp_path)
    assert {e.class_name for e in waves[0]} == {"demonGodPillar"}
    env = FGOSimEnv(custom_party=[load_preset(k) for k in PARTY], custom_waves=waves, custom_field_traits=field)
    assert play(env, 0)["turn"] >= 1


def test_find_by_korean_name(atlas, tmp_path):
    build(tmp_path, "--wars", "100")

    def find(name, **kw):
        return [(b["quest_id"], b["phase"]) for b in story_db.find_by_korean_name(name, db_dir=tmp_path, **kw)]

    assert find("불타는 도시") == [(1000001, 1), (1000001, 2)]  # the same title wins over one that contains it
    assert find("불타는  도시 ", phase=2) == [(1000001, 2)] and find("불타는도시의 끝") == [(1000002, 2)]
    assert find("타는") == [(1000001, 1), (1000001, 2), (1000002, 2)]
    assert find("없는 퀘스트") == find("") == find("  ") == []
    [found] = story_db.find_by_korean_name("도시의 끝", db_dir=tmp_path)
    assert found == story_db.get_battle_meta(1000002, 2, tmp_path)
    assert (found["key"], found["war_id"], found["kr_name"], found["en_name"]) == ("1000002/2", 100, "불타는 도시의 끝", "Second")


def save_battles(db_dir, war_id, *battles):
    """A war file of (quest id, Korean title, phase, Atlas data) entries, one quest each."""
    builder.save_war({"war_id": war_id, "name": "", "name_kr": "", "quests": [
        {"id": quest_id, "name": f"Quest {quest_id}", "name_kr": name, "phases": {str(phase): battle}}
        for quest_id, name, phase, battle in battles]}, story_db.war_path(war_id, db_dir))


def test_a_shared_korean_title_gives_every_battle(tmp_path):
    save_battles(tmp_path, 100, (1, "미래", 1, {}), (2, "미래", 2, {}), (3, "미래의 끝", 1, {}))
    save_battles(tmp_path, 101, (4, "미래", 1, {}), (5, "과거의 끝", 1, {}))

    def find(name, **kw):
        return [b["key"] for b in story_db.find_by_korean_name(name, db_dir=tmp_path, **kw)]

    assert find("미래") == ["1/1", "2/2", "4/1"]
    assert find("미래", war_id=100) == ["1/1", "2/2"] and find("미래", war_id=101) == ["4/1"]
    assert find("미래", phase=1) == ["1/1", "4/1"] and find("미래", war_id=100, phase=2) == ["2/2"]
    assert find("끝") == ["3/1", "5/1"] and find("끝", war_id=101) == ["5/1"]
    assert find("과거의 끝", war_id=100) == find("미래", war_id=999) == []


def test_metadata(tmp_path):
    def meta(battle, name="이름"):
        save_battles(tmp_path, 100, (1, name, 2, battle))
        meta.saves += 1
        builder.os.utime(story_db.war_path(100, tmp_path), (meta.saves, meta.saves))
        return story_db.get_battle_meta(1, 2, tmp_path)

    meta.saves = 0
    plain = {"recommendLv": "35", "consumeType": "ap", "consume": 15, "phases": [1, 2, 3], "supportServants": [],
             "restrictions": [], "isNpcOnly": False, "flags": ["actConsumeBattleWin"], "extraDetail": {}}
    expected = {"quest_id": 1, "phase": 2, "key": "1/2", "war_id": 100, "kr_name": "이름", "en_name": "Quest 1",
                "recommend_lv": 35, "ap": 15, "total_phases": 3, "has_guest_support": False, "has_party_restriction": False}
    assert meta(plain) == expected and story_db.list_battles(tmp_path) == [expected]
    # What Atlas does not tell is not made up
    assert meta({}, name=None) == expected | {"kr_name": "", "recommend_lv": None, "ap": None, "total_phases": None}

    for text, level in (("0", 0), ("90+", 90), ("90++", 90), ("??", None), ("", None), (None, None)):
        assert meta(plain | {"recommendLv": text})["recommend_lv"] == level
    for kind, ap in (("ap", 15), ("apAndItem", 15), ("item", 0), ("none", 0)):
        assert meta(plain | {"consumeType": kind})["ap"] == ap
    guest = meta(plain | {"supportServants": [{"npcSvtFollowerId": 100000}]})
    assert guest == expected | {"has_guest_support": True}
    for limit in ({"restrictions": [{"restriction": {"type": "svtNum"}}]}, {"isNpcOnly": True},
                  {"flags": ["noSupportList"]}, {"extraDetail": {"singleForceSvtId": 800100}}):
        assert meta(plain | limit) == expected | {"has_party_restriction": True}


def test_changing_metadata_does_not_change_the_database(atlas, tmp_path):
    build(tmp_path, "--wars", "100")
    story_db.get_battle_meta(1000001, 1, tmp_path)["kr_name"] = story_db.list_battles(tmp_path)[0]["kr_name"] = "?"
    assert story_db.get_battle_meta(1000001, 1, tmp_path)["kr_name"] == "불타는 도시"


def test_quests_load_by_their_key(atlas, tmp_path, monkeypatch):
    build(tmp_path / "db", "--wars", "100")
    monkeypatch.setattr(story_db, "DEFAULT_DB_DIR", tmp_path / "db")
    assert load_quest("1000001/1") == load_quest(QUEST_FILE)
    assert load_quest_field("1000001/1") == ("fieldCity",)
    assert load_quest_rules("1000001/1") == {"field_traits": ("fieldCity",), "disable_order_change": False}
    assert {e.class_name for e in load_quest("1000001/2")[0]} == {"demonGodPillar"}
    for load in (load_quest, load_quest_field, load_quest_rules):
        with pytest.raises(KeyError, match="1000001 phase 9"):
            load("1000001/9")

    # Paths and the keys of STORY_QUESTS mean what they did, even without a database
    monkeypatch.setattr(story_db, "DEFAULT_DB_DIR", tmp_path / "nothing")
    assert load_quest(str(QUEST_FILE)) == load_quest(QUEST_FILE) and load_quest("camelot_gawain")
    for load in (load_quest, load_quest_field, load_quest_rules):
        with pytest.raises(FileNotFoundError, match="build_story_db"):
            load("1000001/1")
        with pytest.raises(FileNotFoundError):
            load("no/such/quest.json")


@pytest.mark.skipif(not story_db.war_path(100).exists(), reason="Fuyuki is not downloaded")
def test_the_real_fuyuki():
    battles = story_db.list_battles(war_id=100)
    assert len(battles) == 27 and {b["war_id"] for b in battles} == {100}
    for b in battles:
        waves, rules = load_quest(b["key"]), load_quest_rules(b["key"])
        assert waves and all(waves) and rules["field_traits"] == load_quest_field(b["key"])
        assert (waves, rules["field_traits"]) == story_db.load_battle_waves(b["quest_id"], b["phase"])
    assert story_db.get_battle_meta(1000011, 1) == {
        "quest_id": 1000011, "phase": 1, "key": "1000011/1", "war_id": 100, "kr_name": "그랜드 오더", "en_name": "Grand Order",
        "recommend_lv": 9, "ap": 8, "total_phases": 1, "has_guest_support": True, "has_party_restriction": False}
    assert [b["key"] for b in battles if b["has_party_restriction"]] == ["1000000/1", "1000001/1", "1000002/1"]
    guests = {b["key"] for b in battles if b["has_guest_support"]}  # Cu Chulainn, once he has joined
    assert len(guests) == 14 and {"1000006/2", "1000010/3"} <= guests and not {"1000006/1", "1000008/4"} & guests
    found = story_db.find_by_korean_name("대교 조사", war_id=100)
    assert [(b["key"], b["total_phases"]) for b in found] == [("1000003/1", 3), ("1000003/2", 3), ("1000003/3", 3)]
    env = FGOSimEnv(custom_party=[load_preset(k) for k in PARTY], custom_waves=load_quest("1000011/1"))
    assert play(env, 0)["turn"] >= 1


def test_saved_wars_are_skipped_and_failed_ones_retried(atlas, tmp_path, capsys):
    broken = urllib.error.HTTPError("", 500, "Server Error", None, None)
    atlas.pages = atlas.pages | {"NA/war/101": broken}
    assert build(tmp_path, "--wars", "101", "100", "102") == 1  # 102 does not exist, which is no failure
    assert atlas.asked.count("NA/war/101") == builder.ATTEMPTS and story_db.list_wars(tmp_path) == [100]
    assert "Failed: 101" in capsys.readouterr().out
    atlas.asked.clear()
    assert build(tmp_path, "--wars", "100") == 0 and atlas.asked == []


def test_failure_in_the_middle_of_a_war_saves_nothing(atlas, tmp_path):
    atlas.pages = atlas.pages | {"NA/quest/1000001/2": urllib.error.URLError("cut off")}
    assert build(tmp_path, "--wars", "100") == 1 and list(tmp_path.iterdir()) == []


def test_rebuilt_files_are_read_again(tmp_path):
    def war(name):
        return {"war_id": 100, "name": "", "name_kr": "", "quests": [
            {"id": 1, "name": "", "name_kr": name, "phases": {"1": {"stages": []}}}]}

    path = story_db.war_path(100, tmp_path)
    for i, name in enumerate(("하나", "둘")):
        builder.save_war(war(name), path)
        builder.os.utime(path, (i + 1, i + 1))
        assert story_db.find_by_korean_name(name, db_dir=tmp_path)


def test_no_database_yet(tmp_path):
    assert story_db.list_wars(tmp_path / "nothing") == [] == story_db.find_by_korean_name("도시", db_dir=tmp_path)
    for get in (story_db.get_battle, story_db.get_battle_meta):
        with pytest.raises(FileNotFoundError, match="build_story_db"):
            get(1000001, 1, tmp_path / "nothing")
    assert builder.WARS == (100, 101, 102, 103, 104, 105, 106, 107, 108, 201, 202, 203, 204, *range(301, 312))


def test_unsupported_classes_are_still_refused():
    enemy = json.loads(QUEST_FILE.read_text("utf-8"))["stages"][0]["enemies"][0]
    enemy["svt"]["className"] = "beastIIIL"
    assert parse_enemy(enemy).class_name == "beastIIIL"
    enemy["svt"]["className"] = "beastVI"
    with pytest.raises(ValueError, match="beastVI"):
        parse_enemy(enemy)


# ---------- the database of the Android app ----------

@pytest.fixture(scope="module")
def android_file(tmp_path_factory):
    if not story_db.list_wars():
        pytest.skip("no story database")
    folder = tmp_path_factory.mktemp("android_story")
    android.main(["--out", str(folder / "story.json.gz"), "--copy", str(folder / "copy" / "story.json.gz")])
    assert (folder / "copy" / "story.json.gz").read_bytes() == (folder / "story.json.gz").read_bytes()
    return folder / "story.json.gz"


@pytest.fixture(scope="module")
def android_battles(android_file):
    return json.loads(gzip.decompress(android_file.read_bytes()))["battles"]


def test_the_android_file_has_every_battle(android_file, android_battles):
    assert android_file.stat().st_size < 150_000
    metas = story_db.list_battles()
    assert len(android_battles) == len(metas) == 1195 and len({b["warId"] for b in android_battles}) == 23
    names = {"key": "key", "warId": "war_id", "krName": "kr_name", "enName": "en_name", "recommendLv": "recommend_lv",
             "ap": "ap", "totalPhases": "total_phases", "hasGuestSupport": "has_guest_support",
             "hasPartyRestriction": "has_party_restriction"}
    for b, meta in zip(android_battles, metas, strict=True):
        assert b.keys() == names.keys() | {"fieldTraits", "waves"}
        assert {k: b[k] for k in names} == {k: meta[name] for k, name in names.items()}


def test_the_android_file_has_the_same_enemies(android_battles):
    long_waves = 0
    for b in android_battles[::7]:
        quest_id, phase = map(int, b["key"].split("/"))
        battle = story_db.get_battle(quest_id, phase)
        assert tuple(b["fieldTraits"]) == load_quest_field(battle)
        assert len(b["waves"]) == len(battle["stages"]) and all(b["waves"])  # as many as the screen counts
        long_waves += any(len(w) > FIELD_SIZE for w in b["waves"])
        assert [e for w in b["waves"] for e in w] == [
            {"cls": e.class_name, "hp": e.max_hp, "chargeMax": e.charge_max, "breaks": list(e.break_bars), "npAoe": e.np_aoe}
            for w in load_quest(battle) for e in w]
        assert all(e["cls"] in F.VALID_CLASSES and e["hp"] > 0 for w in b["waves"] for e in w)
    assert long_waves


def test_the_app_has_the_current_story_file(android_file):
    if not android.OUT_PATH.exists():
        pytest.skip("the FGA repo is not next to this one")
    # Not the bytes: they depend on the version of zlib
    assert gzip.decompress(android.OUT_PATH.read_bytes()) == gzip.decompress(android_file.read_bytes()), (
        "run python scripts/export_android_story_db.py")


def test_no_android_file_without_a_database(tmp_path):
    with pytest.raises(FileNotFoundError, match="build_story_db"):
        android.main(["--db-dir", str(tmp_path), "--out", str(tmp_path / "story.json.gz")])
    assert not list(tmp_path.iterdir())
