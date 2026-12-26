import random
import subprocess
import sys

import numpy as np
import pytest

from sheba import deck_builder as db
from laplace import quest_eval
from sheba import scout_redeck as sr
from env.fgo_sim_env import OBS_DIM, FGOSimEnv
from simulator import formulas as F
from simulator import quests
from simulator.engine import BattleEngine
from simulator.models import Effect, EffectType as E, Enemy, TargetType as T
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


def test_gawain_loses_his_blessing_without_the_sun():
    spec = get_story_quest("camelot_gawain")
    for night in (False, True):
        eng = start(spec)
        if night:
            eng._apply_effects([Effect(E.FIELD_REMOVE, 0, 3, grants=("fieldSunlight",))], eng.party[0], eng.party, eng.enemies,
                               None, eng.enemies[0], [])
        assert (eng.enemies[0].def_mod, eng.enemies[0].atk_mod) == ((0, 0) if night else (0.3, 0.2))


def layers(eng):
    return eng.enemies[0].count_states(("layeredCurse",))


def test_cernunnos_sheds_curse_layers_on_his_attackers():
    eng = start(get_story_quest("lb6_cernunnos"), hp=10**7)
    boss = eng.enemies[0]
    boss.atk, boss.skills, boss.charge_max, boss.hp = 0, (), 0, 10**7
    assert layers(eng) == 5 and boss.def_mod == pytest.approx(0.5)
    eng._apply_effects([Effect(E.BUFF_CLEAR, target=T.ONE_ENEMY)], eng.party[0], eng.party, eng.enemies, None, boss, [])
    assert layers(eng) == 5  # cannot be dispelled
    result = play_turn(eng)
    assert layers(eng) == 5 - len(result.attacks) and sum(s.count_states(("buffCurse",)) for s in eng.party) == len(result.attacks)
    play_turn(eng)
    assert layers(eng) == 0 and boss.def_mod == 0
    cursed = sum(s.count_states(("buffCurse",)) for s in eng.party)
    play_turn(eng)
    assert sum(s.count_states(("buffCurse",)) for s in eng.party) <= cursed  # nothing left to shed


def test_cernunnos_grows_layers_back_on_a_break_but_never_beyond_five():
    eng = start(get_story_quest("lb6_cernunnos"), hp=10**7)
    boss = eng.enemies[0]
    regrow = boss.break_effects[2]
    boss.buffs = []
    for expected in (1, 2, 3, 4, 5, 5):
        eng._apply_effects(regrow, boss, eng.enemies, eng.party, boss, eng.party[0], [])
        assert layers(eng) == expected


# ---------- training env ----------

ORDER_CHANGE = slice(36, 45)


class AttackOnly:
    """A policy without a model: NPs and cards, never a skill."""
    rich_obs = False

    def action_probs(self, obs, mask):
        return mask * np.arange(1, len(mask) + 1)


@pytest.fixture
def battles(monkeypatch):
    """(field, Order Change ban) of every battle that an FGOSimEnv starts."""
    seen, reset = [], FGOSimEnv.reset

    def spy(self, **kw):
        result = reset(self, **kw)
        seen.append((frozenset(self.eng.field_traits), self.story_disable_order_change))
        return result

    monkeypatch.setattr(FGOSimEnv, "reset", spy)
    return seen


def test_env_samples_story_bosses_with_their_rules():
    env = FGOSimEnv(story_boss_prob=1.0, field_prob=1.0, farming_prob=1.0)
    seen = set()
    for seed in range(80):
        obs, info = env.reset(seed=seed)
        spec = STORY_QUESTS[info["story_quest_key"]]
        assert env.story_quest_key == spec.key
        assert [[(e.name, e.max_hp, e.break_bars) for e in w] for w in env.eng.waves] == [
            [(e.name, e.max_hp, e.break_bars) for e in w] for w in spec.waves]
        assert env.eng.field_traits == set(spec.field_traits)  # and no random one on top
        assert obs.shape == (OBS_DIM,) == (338,) and env.observation_space.contains(obs)
        # Six servants and a ready Combat Uniform: Order Change is there unless the quest forbids it
        assert env.story_disable_order_change is spec.disable_order_change
        assert env.eng.get_valid_order_changes()
        assert info["action_mask"][ORDER_CHANGE].any() == (not spec.disable_order_change) == bool(obs[9])
        seen.add(spec.key)
    assert seen == set(STORY_QUESTS)


def test_order_change_stays_masked_for_the_whole_battle():
    env, rng = FGOSimEnv(story_boss_prob=1.0), np.random.default_rng(0)
    seed = next(s for s in range(200) if env.reset(seed=s)[1]["story_quest_key"] == "lb1_ivan")
    _, info = env.reset(seed=seed)
    done = False
    while not done:
        assert not info["action_mask"][ORDER_CHANGE].any()
        _, _, terminated, truncated, info = env.step(rng.choice(np.flatnonzero(info["action_mask"])))
        done = terminated or truncated
    assert info["story_quest_key"] == "lb1_ivan"
    # The next battle has its own rules
    seed = next(s for s in range(200) if env.reset(seed=s)[1]["story_quest_key"] == "lb6_cernunnos")
    assert env.reset(seed=seed)[1]["action_mask"][ORDER_CHANGE].any()


def test_story_boss_prob_is_a_chance_and_custom_waves_win():
    env = FGOSimEnv(story_boss_prob=0.5)
    assert 25 < sum(env.reset(seed=s)[1]["story_quest_key"] is not None for s in range(80)) < 55
    off = FGOSimEnv()
    assert off.story_boss_prob == 0 and off.reset(seed=0)[1]["story_quest_key"] is None
    waves = [[Enemy(name="mine", class_name="saber", max_hp=1000, atk=1)]]
    env = FGOSimEnv(story_boss_prob=1.0, custom_waves=waves)
    _, info = env.reset(seed=0)
    assert info["story_quest_key"] is None and env.eng.enemies[0].name == "mine" and info["action_mask"][ORDER_CHANGE].any()


def _reward_for_winning_on(turn, key, monkeypatch, **kw):
    """Reward of the last card against a story boss with one hit left, played on this turn."""
    monkeypatch.setattr("env.fgo_sim_env.sample_story_quest", lambda rng: STORY_QUESTS[key])
    env = FGOSimEnv(story_boss_prob=1.0, custom_party=[load_preset(k) for k in PARTY], **kw)
    env.reset(seed=0)
    for e in env.eng.enemies:
        e.bars_broken, e.hp, e.buffs = len(e.break_bars), 1, []
    env.eng.turn = turn
    while env.eng.state == "ongoing":  # a wave of two takes more than one card
        _, reward, *_ = env.step(48 + len(env.selected_cards))
    assert env.eng.state == "win" and env.eng.turn - 1 == turn
    return reward


@pytest.mark.parametrize("key, par", [("camelot_gawain", 1), ("lb1_ivan", 3), ("lb6_cernunnos", 4)])
def test_speed_clear_bonus_allows_a_turn_per_break_bar(key, par, monkeypatch):
    rewards = [_reward_for_winning_on(t, key, monkeypatch, speed_clear_mode=True) for t in range(par, par + 3)]
    late = rewards[2]  # each turn is worth 0.45 anyway
    assert [r - late for r in rewards] == pytest.approx([14 + 0.9, 7 + 0.45, 0])
    normal = [_reward_for_winning_on(t, key, monkeypatch) for t in (par, par + 1)]
    assert normal[0] - normal[1] == pytest.approx(0.25)


def test_breaking_a_bar_is_still_rewarded(monkeypatch):
    monkeypatch.setattr("env.fgo_sim_env.sample_story_quest", lambda rng: STORY_QUESTS["lb1_ivan"])
    rewards = []
    for bar_hp in (1, 200_000):
        env = FGOSimEnv(story_boss_prob=1.0, custom_party=[load_preset(k) for k in PARTY], speed_clear_mode=True)
        env.reset(seed=0)
        boss = env.eng.enemies[0]
        boss.hp, boss.atk, env.wave_initial_hp = bar_hp, 0, 1e12  # without the reward for damage
        for action in (48, 49, 50):
            _, reward, *_ = env.step(action)
        rewards.append(reward)
        assert boss.bars_broken == (bar_hp == 1)
    assert rewards[0] - rewards[1] == pytest.approx(0.8, abs=1e-3)


def test_train_passes_story_boss_prob_on(monkeypatch):
    from laplace import train

    monkeypatch.setattr(sys, "argv", ["train.py"])
    assert train.parse_args().story_boss_prob == 0.0
    monkeypatch.setattr(sys, "argv", ["train.py", "--story-boss-prob", "0.3"])
    assert train.parse_args().story_boss_prob == 0.3
    assert train.make_env(0, "sim")().unwrapped.story_boss_prob == 0.0
    assert train.make_env(0, "sim", story_boss_prob=1.0)().unwrapped.story_quest_key in STORY_QUESTS


# ---------- quest_eval, deck_builder, scout_redeck ----------

def test_quest_eval_resolves_story_keys():
    path = "data/quest_shinjuku_moriarty.json"
    assert quest_eval.resolve_quests("camelot_gawain") == ["camelot_gawain"]
    assert quest_eval.resolve_quests(path) == [path]
    assert quest_eval.resolve_quests("all_story") == list(STORY_QUESTS)
    with pytest.raises(FileNotFoundError, match="lb7_nope.*camelot_gawain"):
        quest_eval.resolve_quests("lb7_nope")
    assert quests.load_quest_rules(path) == {"field_traits": ("fieldCity",), "disable_order_change": False}
    assert quests.load_quest_rules("lb3_qsh") == {"field_traits": ("fieldSunlight", "fieldCity"), "disable_order_change": True}


def _quest_eval(monkeypatch, *argv):
    monkeypatch.setattr(quest_eval, "load_policy", lambda path: lambda obs, mask: int(np.flatnonzero(mask)[-1]))
    monkeypatch.setattr(sys, "argv", ["quest_eval.py", "--episodes", "2", *argv])
    quest_eval.main()


@pytest.mark.parametrize("key", ["camelot_gawain", "lb1_ivan", "lb6_cernunnos"])
def test_quest_eval_plays_a_story_quest_by_its_rules(key, battles, monkeypatch, tmp_path, capsys):
    replay = tmp_path / "replay.html"
    _quest_eval(monkeypatch, "--quest", key, "--replay-out", str(replay))
    spec = STORY_QUESTS[key]
    assert battles == [(frozenset(spec.field_traits), spec.disable_order_change)] * 5  # random, PPO and the replay
    assert spec.waves[0][0].name in capsys.readouterr().out and replay.exists()


def test_quest_eval_benchmarks_all_story_quests(battles, monkeypatch, tmp_path, capsys):
    replay = tmp_path / "replay.html"
    _quest_eval(monkeypatch, "--quest", "all_story", "--replay-out", str(replay))
    table = capsys.readouterr().out.split("quest  ")[1]
    assert [line.split()[0] for line in table.splitlines() if line.split()[0] in STORY_QUESTS] == list(STORY_QUESTS)
    assert battles == [(frozenset(s.field_traits), s.disable_order_change) for s in list_story_quests() for _ in range(4)]
    assert not replay.exists()


def test_story_table_shows_wins_and_turns(capsys):
    def res(wins, avg_turn):
        return {"wins": wins, "win_rate": wins * 10.0, "avg_turn": avg_turn, "min_turn": int(avg_turn), "avg_reward": 1.0}

    quest_eval.print_story_table({"a": (res(0, 0.0), res(5, 7.5)), "b": (res(2, 9.0), res(10, 4.0))}, 10)
    rows = [line.replace("|", "").split() for line in capsys.readouterr().out.splitlines()]
    assert ["a", "0.0%", "50.0%", "-", "7.50T", "7T", "1.00"] in rows
    assert ["average", "10.0%", "75.0%"] in rows


@pytest.mark.parametrize("key, field, banned", [("camelot_gawain", {"fieldSunlight"}, False), ("lb1_ivan", {"fieldAir"}, True)])
def test_deck_tools_play_story_quests_by_their_rules(key, field, banned, battles, monkeypatch):
    for module in (db, sr):
        monkeypatch.setattr(module, "PolicyRunner", lambda model: AttackOnly())
    small = ["--quest", key, "--roster-size", "8", "--budget", "2", "--model", "none"]
    db.main([*small, "--eval-episodes", "1", "--final-episodes", "1"])
    assert battles == [(field, banned)] * 4  # two decks, twice each
    battles.clear()
    monkeypatch.setattr(db, "FINALISTS", 1)
    sr.main(small)
    assert battles == [(field, banned)] * (1 + 2 * 3 + 6 + 1)  # scouts, search, finals and retry
