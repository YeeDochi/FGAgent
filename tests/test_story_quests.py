import random
import subprocess
import sys

import numpy as np
import pytest

from simulator import formulas as F
from simulator import quests
from simulator.engine import BattleEngine
from simulator.models import EffectType as E, Enemy
from simulator.mystic_codes import MYSTIC_CODES
from simulator.servant_pool import FIELD_TRAITS, load_preset
from simulator.story_quests import STORY_QUESTS, StoryQuestSpec, get_story_quest, list_story_quests, sample_story_quest

PARTY = ("cu_chulainn", "zhuge_liang", "altria_caster", "artoria", "heracles", "mash")
SPECS = pytest.mark.parametrize("spec", list_story_quests(), ids=lambda s: s.key)
# key -> (class, HP of every bar, charge, AoE NP) of each enemy, as in the Atlas Academy quest data
EXPECTED = {
    "camelot_gawain": [("saber", (480_849,), 4, True)],
    "camelot_lion_king": [("lancer", (671_058,), 4, True)],
    "babylonia_tiamat": [("shielder", (704_822,), 4, True)],
    "lb1_ivan": [("rider", (245_005, 309_229, 356_803), 5, True)],
    "lb2_skadi_valkyrie": [("lancer", (108_563, 170_599), 4, True), ("caster", (115_248, 129_654, 201_684), 5, False)],
    "lb3_qsh": [("ruler", (250_082, 270_658, 300_732), 4, False)],
    "lb4_arjuna_alter": [("berserker", (315_483, 325_169, 360_453), 5, True), ("berserker", (120_761,), 5, True)],
    "lb5_demeter": [("caster", (230_360, 270_540, 321_433), 5, True)],
    "lb5_aphrodite": [("assassin", (220_948, 276_185, 344_169), 3, True)],
    "lb6_barghest": [("saber", (252_972, 307_181, 352_354), 4, True)],
    "lb6_cernunnos": [("berserker", (176_126, 244_620, 342_468, 538_164), 5, True)],
    "lb6_oberon_vortigern": [("pretender", (203_856, 302_496, 407_712), 4, True)],
}


def start(spec, seed=0, hp=None):
    party = [load_preset(k) for k in PARTY]
    for s in party:
        s.max_hp = hp or s.max_hp
    eng = BattleEngine()
    eng.reset(party, spec.build_waves(), seed, MYSTIC_CODES["combat_uniform"], spec.field_traits)
    return eng


def play_turn(eng, rng=None):
    """Three normal cards of the hand, or with `rng` random skills and any three cards."""
    if rng is not None:
        for s, k in eng.get_valid_skills():
            if rng.random() < 0.4 and (s, k) in eng.get_valid_skills():
                eng.use_skill(s, k, next(i for i, x in enumerate(eng.party) if x.alive))
    valid = eng.get_valid_cards()
    if rng is None:
        return eng.execute_cards([c for c in valid if c.kind == "card"][:3])
    return eng.execute_cards([valid[i] for i in rng.permutation(len(valid))[:3]])


def break_bar(eng, idx):
    """Leave enemy `idx` with 1 HP and nothing to hide behind, then hit it."""
    e = eng.enemies[idx]
    e.hp, e.buffs = 1, []
    for s in eng.party:
        s.buffs = []
    eng.set_target(idx)
    return play_turn(eng)


# ---------- the data ----------

def test_all_the_expected_bosses_are_there():
    assert {k: [(e.class_name, (e.max_hp, *e.break_bars), e.charge_max, e.np_aoe) for w in s.build_waves() for e in w]
            for k, s in STORY_QUESTS.items()} == EXPECTED


@SPECS
def test_spec_is_complete_and_valid(spec):
    assert isinstance(spec, StoryQuestSpec) and STORY_QUESTS[spec.key] is spec
    assert spec.title and spec.chapter and spec.gimmicks_summary
    assert isinstance(spec.field_traits, tuple) and FIELD_TRAITS.issuperset(spec.field_traits)
    waves = spec.build_waves()
    assert waves and all(1 <= len(w) <= quests.FIELD_SIZE for w in waves)
    for e in (e for w in waves for e in w):
        assert isinstance(e, Enemy) and e.class_name in F.CLASS_ATK_MOD and e.attribute in F.ATTRIBUTE_AFFINITY
        assert e.max_hp > 0 and e.atk > 0 and e.traits and all(b > 0 for b in e.break_bars)
        assert len(e.break_effects) == len(e.break_bars)
        assert e.np_mult > 0 or e.np_effects


@SPECS
def test_recommended_classes_have_an_edge(spec):
    enemies = [e.class_name for w in spec.build_waves() for e in w]
    assert spec.recommended_classes
    for c in spec.recommended_classes:
        assert max(F.class_advantage(c, e) * F.CLASS_ATK_MOD[c] for e in enemies) > 1


def test_waves_are_fresh_every_time():
    spec = get_story_quest("lb6_cernunnos")
    first, second = spec.build_waves(), spec.build_waves()
    assert first == second and first[0][0] is not second[0][0] and first[0][0].buffs is not second[0][0].buffs
    first[0][0].hp = first[0][0].max_hp = 1
    first[0][0].buffs.append("junk")
    first[0].clear()
    assert spec.build_waves() == second


def test_order_change_is_only_taken_away_where_the_quest_does():
    assert {s.key for s in list_story_quests() if s.disable_order_change} == {"lb1_ivan", "lb3_qsh"}


# ---------- lookup ----------

def test_lookup_helpers():
    assert list_story_quests() == list(STORY_QUESTS.values()) and len(STORY_QUESTS) >= 12
    assert get_story_quest("lb3_qsh").key == "lb3_qsh"
    with pytest.raises(KeyError, match="lb7_nope.*camelot_gawain"):
        get_story_quest("lb7_nope")


@pytest.mark.parametrize("make_rng", [random.Random, np.random.default_rng])
def test_sampling_is_seeded_and_reaches_every_quest(make_rng):
    a, b = make_rng(3), make_rng(3)
    drawn = [sample_story_quest(a) for _ in range(400)]
    assert drawn == [sample_story_quest(b) for _ in range(400)]
    assert {s.key for s in drawn} == set(STORY_QUESTS)


@SPECS
def test_quests_module_looks_them_up_by_key(spec):
    assert quests.STORY_QUESTS is STORY_QUESTS and quests.get_story_quest(spec.key) is spec
    assert quests.list_story_quests() == list_story_quests()
    assert quests.load_quest(spec.key) == spec.build_waves()
    assert quests.load_quest_field(spec.key) == spec.field_traits


def test_unknown_key_is_still_a_missing_file():
    with pytest.raises(FileNotFoundError):
        quests.load_quest("lb7_nope")


def test_needs_no_learning_libraries():
    code = ("import sys, simulator.story_quests; "
            "sys.exit(any(m in sys.modules for m in ('torch', 'gymnasium', 'stable_baselines3')))")
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


# ---------- battles ----------

@SPECS
@pytest.mark.parametrize("seed", range(3))
def test_random_battles_run(spec, seed):
    eng, rng, turns = start(spec, seed, hp=200_000), np.random.default_rng(seed), 0
    assert eng.field_traits == set(spec.field_traits)
    while eng.state == "ongoing" and turns < 40:
        play_turn(eng, rng)
        turns += 1
        assert all(0 <= e.hp <= e.effective_max_hp and 0 <= e.charge <= e.charge_max for e in eng.enemies)
        eng.get_state_snapshot()
    assert turns >= 5


@SPECS
def test_bosses_use_their_np(spec):
    eng = start(spec, hp=10**7)
    assert sum(play_turn(eng).enemy_nps for _ in range(12)) >= 1


@SPECS
def test_every_bar_breaks_in_order_and_the_quest_can_be_won(spec):
    eng = start(spec, hp=10**7)
    for i, e in enumerate(eng.enemies):
        for n, bar in enumerate(e.break_bars, start=1):
            result = break_bar(eng, i)
            assert any("[Break]" in line for line in result.log)
            assert (e.bars_broken, e.max_hp, e.break_bars_remaining) == (n, bar, len(e.break_bars) - n)
            assert e.alive and eng.state == "ongoing"
        break_bar(eng, i)  # Guts of the last bar were cleared along with the other buffs
        assert not e.alive
    assert eng.state == "win"


def stunned(eng):
    return [s.stunned for s in eng.party]


def test_break_effects_last_into_the_next_player_turn():
    eng = start(get_story_quest("lb2_skadi_valkyrie"), hp=10**7)
    for e in eng.enemies:
        e.skills = ()
    break_bar(eng, 1)
    assert stunned(eng) == [True] * 3  # one whole turn of the player
    play_turn(eng)
    assert stunned(eng) == [False] * 3


def test_breaks_seal_nps_and_fill_charges():
    eng = start(get_story_quest("lb6_cernunnos"), hp=10**7)
    break_bar(eng, 0)
    assert all(s.has(E.NP_SEAL) and s.has(E.SKILL_SEAL) for s in eng.party)
    eng = start(get_story_quest("lb3_qsh"), hp=10**7)
    eng.enemies[0].skills = ()
    assert break_bar(eng, 0).enemy_nps == 1  # charged by the break, long before the 4 turns it takes otherwise


def test_gawain_is_stronger_in_the_sun():
    spec = get_story_quest("camelot_gawain")
    numeral = spec.build_waves()[0][0].skills[0]
    gains = {}
    for field in (spec.field_traits, ()):
        eng = BattleEngine()
        eng.reset([load_preset(k) for k in PARTY], spec.build_waves(), 0, field_traits=field)
        boss = eng.enemies[0]
        eng._apply_effects(numeral.effects, boss, eng.enemies, eng.party, boss, eng.party[0], [])
        gains[field] = boss.total(E.BUSTER_UP)
    assert gains == {("fieldSunlight",): pytest.approx(0.3), (): 0}
