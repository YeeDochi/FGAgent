"""Policy-guided lookahead: legality, latency, saving resources, the Arcueid loop, and the bridge integration."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

from server.advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict
from server.bridge_server import BridgeContext, decide, make_handler
from env.fgo_sim_env import FGOSimEnv
from laplace.lookahead import _LowRollRNG, _PlanEngine, _PlanEnv, _Planner, plan_turn_with_lookahead
from sheba.servant_lookup import find_servant
from simulator import Effect, EffectType as E, Enemy, Skill, TargetType as T
from simulator.formulas import damage_roll

ORDER_CHANGE = range(36, 45)
# Not the default model: these tests need a policy that wastes skills and misses the 3-turn clear on its own
MODEL = Path(__file__).resolve().parents[1] / "models/archive/fgo_sim_ppo_v5_best.onnx"


@pytest.fixture(scope="module")
def runner():
    return PolicyRunner(MODEL)


def quest(*hps, cls="saber"):
    return [[Enemy(name=f"w{w}e{i}", class_name=cls, max_hp=hp, atk=5000) for i in range(3)] for w, hp in enumerate(hps)]


def make_env(party, waves, seed=0, **kw):
    env = FGOSimEnv(custom_party=party, custom_waves=waves, **kw)
    env.reset(seed=seed)
    return env


def greedy_turn(env, runner):
    env, plan, turn = _PlanEnv.fork(env, (0,)), [], env.eng.turn
    while not env.over and env.eng.turn == turn:
        plan.append(int(np.argmax(runner.action_probs(env.observe(), env.action_masks()))))
        env.step(plan[-1])
    return plan


def skills(plan):
    return [a for a in plan if a < 45]


def play_turn(env, plan):
    """env.step raises on every action that is not legal."""
    turn = env.eng.turn
    assert sum(a >= 48 for a in plan) == 3 and all(a >= 48 for a in plan[-3:])
    for action in plan:
        assert env.eng.turn == turn
        env.step(action)
    assert env.eng.turn == turn + 1


def arcueid_env(append5_level=1, extra=(), **kw):
    koyan = find_servant("koyan")
    party = [replace(find_servant("arcueid"), append5_level=append5_level), koyan, koyan, *map(find_servant, extra)]
    return make_env(party, quest(15_000, 20_000, 25_000, cls=kw.pop("cls", "saber")), **kw)


# ---------- planner ----------


def test_plan_is_legal_fast_repeatable_and_leaves_the_env_alone(runner):
    build_env_from_state_dict(SAMPLE_STATE)  # loads the servant DB
    for env in (build_env_from_state_dict(SAMPLE_STATE), make_env(None, None, seed=3), arcueid_env(record_replay=True)):
        before, dice = env.eng.get_state_snapshot(), env.eng.rng.bit_generator.state
        start = time.perf_counter()
        plan = plan_turn_with_lookahead(env, runner)
        assert time.perf_counter() - start < 1.0
        assert env.eng.get_state_snapshot() == before and env.eng.rng.bit_generator.state == dice
        assert env.selected_cards == [] and not env.battle_log[1:]
        assert plan_turn_with_lookahead(env, runner) == plan
        play_turn(env, plan)


@pytest.mark.parametrize("seed", range(3))
def test_whole_battles_stay_legal(runner, seed):
    env = make_env(None, None, seed=seed, pool_mode="atlas_na_unseen", break_bar_prob=1.0)
    while env.eng.state == "ongoing" and not env.truncated and env.eng.turn <= 5:
        play_turn(env, plan_turn_with_lookahead(env, runner, num_candidates=6, seed=seed))
    if env.eng.state != "ongoing":
        assert plan_turn_with_lookahead(env, runner) == []


def test_arguments(runner):
    env = build_env_from_state_dict(SAMPLE_STATE)
    for bad in ({"num_candidates": 0}, {"horizon_turns": 0}, {"horizon_turns": 4}, {"seed": -1},
                {"damage_roll_floor": 0.89}, {"damage_roll_floor": 1.2}):
        with pytest.raises(ValueError):
            plan_turn_with_lookahead(env, runner, **bad)
    for horizon in (1, 3):
        assert len(plan_turn_with_lookahead(env, runner, num_candidates=4, horizon_turns=horizon)) >= 3
    cards = plan_turn_with_lookahead(env, runner, cards_only=True)
    assert len(cards) == 3 and min(cards) >= 48
    env.step(cards[0])  # the rest of a chain that was already started
    rest = plan_turn_with_lookahead(env, runner)
    assert len(rest) == 2 and min(rest) >= 48 and cards[0] not in rest


def test_fast_observation_is_the_env_observation(runner):
    for include_break_obs in (False, True):
        env = make_env(None, None, seed=5, break_bar_prob=1.0, ce_prob=1.0, include_break_obs=include_break_obs)
        rng = np.random.default_rng(0)
        for _ in range(80):
            np.testing.assert_array_equal(_PlanEnv.fork(env, (0,)).observe(), env._get_obs())
            if env.eng.state != "ongoing":
                break
            env.step(int(rng.choice(np.flatnonzero(env.action_masks()))))


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("later_waves", [(20_000, 25_000), (60_000, 90_000)])  # 3 turns are possible / are not
def test_easy_wave_keeps_order_change_and_skills(runner, later_waves, seed):
    party = [find_servant(n) for n in ("arcueid", "koyan", "koyan", "waver", "castoria", "mash")]
    env = make_env(party, quest(5_000, *later_waves), seed=seed)
    env.eng.party[0].np = 100.0
    greedy = greedy_turn(env, runner)
    assert len(skills(greedy)) >= 3  # what the planner is there to prevent

    plan = plan_turn_with_lookahead(env, runner)
    assert not set(plan) & set(ORDER_CHANGE)
    assert skills(plan) == []
    play_turn(env, plan)
    assert env.eng.wave_idx == 1 and env.eng.master_cooldowns == [0, 0, 0]
    assert all(cd == 0 for s in env.eng.party for cd in s.cooldowns)


@pytest.mark.parametrize("cls, extra", [("saber", ()), ("ruler", ()), ("lancer", ("waver", "castoria", "mash"))])
def test_arcueid_double_koyanskaya_three_turn_clear(runner, cls, extra):
    for seed in range(3):
        env = arcueid_env(cls=cls, extra=extra, seed=seed)
        for wave in range(3):
            assert (env.eng.turn, env.eng.wave_idx) == (wave + 1, wave)
            play_turn(env, plan_turn_with_lookahead(env, runner))
        assert env.eng.state == "win" and env.eng.turn - 1 == 3


def test_policy_alone_misses_the_three_turn_clear(runner):
    env = arcueid_env()
    for _ in range(3):
        for action in greedy_turn(env, runner):
            if not env.action_masks()[action]:
                break
            env.step(action)
    assert env.eng.state == "ongoing"


class CardsBeforeNP:
    """A policy without skills that plays two cards of the supports and then the NP of the dealer."""

    def action_probs(self, obs, mask):
        cards = np.flatnonzero(mask[48:53])
        favourite = 53 if len(cards) == 3 and mask[53] else 48 + cards[0]
        return np.where(mask, 1e-6, 0.0) + np.eye(len(mask))[favourite]


def cards_played(env, plan):
    env = _PlanEnv.fork(env, (0,))
    for action in plan:
        env.step(action)
    assert env.eng.wave_idx == 1 or env.eng.state == "win"
    return env.cards_played


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("later_waves", [(20_000, 25_000), (60_000, 90_000), ()])  # () = this is the last wave
def test_np_first_when_it_clears_the_wave_alone(later_waves, seed):
    runner = CardsBeforeNP()
    env = make_env([find_servant(n) for n in ("arcueid", "koyan", "koyan")], quest(5_000, *later_waves), seed=seed)
    env.eng.party[0].np = 100.0
    slow = greedy_turn(env, runner)
    assert slow[2] == 53 and cards_played(env, slow) == 3
    for kw in ({}, {"cards_only": True}, {"num_candidates": 4}):
        plan = plan_turn_with_lookahead(env, runner, **kw)
        assert plan[-3] >= 53 and cards_played(env, plan) == 1
        if kw.get("cards_only") or later_waves != (60_000, 90_000):  # else a support charges its NP and saves this one
            assert plan[-3] == 53

    # A chain that was already started: the NP comes next
    env.step(slow[0])
    assert plan_turn_with_lookahead(env, runner)[0] == 53


def test_faster_order_does_not_spend_an_np_that_was_not_needed(runner):
    env = make_env([find_servant(n) for n in ("arcueid", "koyan", "koyan")], quest(20_000, 60_000), seed=0)
    env.eng.party[0].np = 100.0
    for e in env.eng.enemies[1:]:
        e.hp = 0
    env.eng.enemies[0].hp = 5_000
    planner = _Planner(env, runner, 16, 2, 0, False)
    slow = next((a, b, 53) for a in range(48, 53) for b in range(48, 53) if a != b and planner._clears((a, b, 53)) == 2)
    assert planner._fastest(slow)[0] == 53  # one card less, but it costs the NP
    assert planner._speed_up(slow) == slow


# ---------- damage roll floor ----------


def test_low_roll_rng_only_changes_the_damage_roll():
    plain, low = np.random.default_rng(7), _LowRollRNG(np.random.default_rng(7), 0.9)
    rolls = []
    for _ in range(50):
        rolls.append(damage_roll(plain))  # also proves that the engine's own damage roll is the one that is caught
        assert damage_roll(low) == 0.9
        assert low.random() == plain.random()
        assert low.uniform(0.0, 1.0) == plain.uniform(0.0, 1.0)
        assert low.uniform(0.9, 1.1) == plain.uniform(0.9, 1.1)
        assert low.integers(5) == plain.integers(5) and low.integers(900, 1000) == plain.integers(900, 1000)
        assert low.random(4).tolist() == plain.random(4).tolist()
        assert low.permutation(15).tolist() == plain.permutation(15).tolist()
        a, b = list(range(15)), list(range(15))
        low.shuffle(a)
        plain.shuffle(b)
        assert a == b
    assert len(set(rolls)) > 10
    assert low.bit_generator.state == plain.bit_generator.state
    assert damage_roll(_LowRollRNG(np.random.default_rng(7), 0.95)) == 0.95


@pytest.mark.parametrize("floor", [0.9, None])
def test_floor_is_for_our_attacks_and_not_for_the_enemies(monkeypatch, floor):
    rolls = {True: [], False: []}  # by an enemy?
    battle_mods = _PlanEngine._battle_mods

    def spy(self, attacker, *args, **kwargs):
        mods = battle_mods(self, attacker, *args, **kwargs)
        rolls[isinstance(attacker, Enemy)].append(mods["rand"])
        return mods

    monkeypatch.setattr(_PlanEngine, "_battle_mods", spy)
    env = make_env([find_servant(n) for n in ("arcueid", "koyan", "koyan")], quest(300_000))
    root = _PlanEnv.fork(env, (0,))
    root.damage_roll_floor = floor
    copy = _PlanEnv.fork(root, (0,))  # copies inherit it
    for action in (48, 49, 50) * 3:
        copy.step(action)
    assert len(rolls[True]) == 9 and len(set(rolls[True])) > 3
    assert set(rolls[False]) == {0.9} if floor else len(set(rolls[False])) > 3


@pytest.mark.parametrize("hp", [14_500, 15_500])
def test_buffs_when_only_a_low_roll_would_leave_the_wave_alive(runner, hp):
    env = make_env([find_servant(n) for n in ("arcueid", "koyan", "koyan")], quest(hp, 60_000, 90_000))
    env.eng.party[0].np = 100.0

    def survives(plan, floor):
        return not _Planner(env, runner, 16, 2, 0, False, floor)._clears(tuple(plan))

    risky = plan_turn_with_lookahead(env, runner, damage_roll_floor=None)
    assert skills(risky) == [] and 53 in risky
    assert not survives(risky, 1.0) and survives(risky, 0.9)  # fine on average, not with a low roll

    safe = plan_turn_with_lookahead(env, runner)
    assert safe == plan_turn_with_lookahead(env, runner, damage_roll_floor=0.9)
    assert skills(safe) and not survives(safe, 0.9)
    damage_buffs = {E.ATK_UP, E.BUSTER_UP, E.POWER_UP, E.NP_DMG_UP, E.DEF_DOWN}
    used = [env.eng.party[a // 9].skills[a % 9 // 3] for a in safe if a < 27]
    assert any(e.effect_type in damage_buffs for sk in used for e in sk.effects)


def test_np_first_only_if_a_low_roll_is_enough():
    """An NP that ends the wave on an average roll but not on a low one gets no credit for ending it alone."""
    env = make_env([find_servant(n) for n in ("arcueid", "koyan", "koyan")], quest(5_000, 60_000))
    env.eng.party[0].np = 100.0
    for e in env.eng.enemies[1:]:
        e.hp = 1

    def cards_needed(hp, floor):
        env.eng.enemies[0].hp = hp
        return _Planner(env, CardsBeforeNP(), 16, 2, 0, False, floor)._clears((53, 48, 49))

    most = {f: max(hp for hp in range(9_000, 20_000, 100) if cards_needed(hp, f) == 1) for f in (0.9, 1.0)}
    assert most[0.9] / most[1.0] == pytest.approx(0.9, abs=0.01)
    assert cards_needed(most[1.0], None) != 1  # None keeps the proof that a clear is certain at the game's lowest roll


# ---------- critical stars ----------


def star_env(waves, star_gain=20, seed=0):
    """Three servants with nothing but one skill that makes stars."""
    stars = Skill("Stars", 7, (Effect(E.STAR_GAIN, star_gain, T.SELF),))
    party = [replace(find_servant("arcueid"), skills=(stars,)), *[replace(find_servant("koyan"), skills=())] * 2]
    return make_env(party, waves, seed=seed, mystic_code_key=None)


@pytest.mark.parametrize("seed", range(4))
def test_star_skill_is_used_when_face_cards_have_to_do_the_work(seed):
    boss = [[Enemy(name="boss", class_name="saber", max_hp=600_000, atk=5000)]]
    for waves in (boss, boss + quest(20_000)):
        plan = plan_turn_with_lookahead(star_env(waves, seed=seed), CardsBeforeNP())
        assert skills(plan) == [0]


@pytest.mark.parametrize("seed", range(4))
def test_star_skill_is_saved_when_it_is_not_needed(seed):
    env = star_env(quest(5_000, 60_000, 90_000), seed=seed)
    env.eng.party[0].np = 100.0
    assert skills(plan_turn_with_lookahead(env, CardsBeforeNP())) == []  # the NP ends the wave
    # One star does nothing for the cards
    boss = [[Enemy(name="boss", class_name="saber", max_hp=600_000, atk=5000)]] + quest(20_000)
    assert skills(plan_turn_with_lookahead(star_env(boss, star_gain=1, seed=seed), CardsBeforeNP())) == []


def test_stars_for_the_next_turn_only_count_if_no_np_is_ready():
    def shortage(np_, stars, wave_hp=8_000):
        env = star_env([quest(1)[0][:1], *quest(wave_hp)])
        planner = _Planner(env, CardsBeforeNP(), 16, 2, 0, False)
        after = planner._fork()
        for action in (48, 49, 50):
            after.step(action)
        assert after.eng.wave_idx == 1
        after.eng.party[0].np = np_
        after.eng.hand = [replace(c, stars=stars) for c in after.eng.hand]
        return planner._star_shortage(after)

    assert shortage(0.0, 0) > shortage(0.0, 5) > shortage(0.0, 10) == 0
    assert shortage(100.0, 0) == 0  # the NP is enough
    assert shortage(100.0, 0, wave_hp=200_000) > 0  # it is not


# ---------- bridge ----------


ARCUEID_STATE = {
    "turn": 1, "wave": 1, "total_waves": 3, "mystic_code": "combat_uniform", "battle_id": "loop",
    "party": [{"name": "arcueid", "np": 0, "append5": 1}, {"name": "koyan"}, {"name": "koyan"}],
    "reserve": [{"name": "waver"}],
    "enemies": [{"name": f"e{i}", "class_name": "saber", "hp": 15_000} for i in range(3)],
    "hand": [{"servant_idx": i % 3, "card": c, "stars": 0} for i, c in enumerate("BAQBA")],
}


def raw_actions(response):
    return [a["raw_action"] for step in response["actions"] for a in step.get("cards", [step])]


def test_decide_with_lookahead(runner):
    plain = decide(ARCUEID_STATE, runner)
    assert "lookahead_used" not in plain
    out = decide(dict(ARCUEID_STATE, lookahead=True), runner)
    assert out.pop("lookahead_used") is True
    assert out.keys() == plain.keys() and out["schema_version"] == "1.0" and out["battle_id"] == "loop"
    assert out["actions"][-1]["type"] == "card_chain" and len(out["actions"][-1]["cards"]) == 3
    assert all(0 <= a["confidence"] <= 1 for step in out["actions"] for a in step.get("cards", [step]))
    json.dumps(out)
    assert len(skills(raw_actions(out))) < len(skills(raw_actions(plain)))
    play_turn(build_env_from_state_dict(ARCUEID_STATE), raw_actions(out))

    # Modes work the same way
    first = decide(dict(ARCUEID_STATE, lookahead=True, mode="next_action"), runner)
    assert raw_actions(first) == raw_actions(out)[:1] and first["lookahead_used"]
    cards = decide(dict(ARCUEID_STATE, lookahead=True, cards_only=True), runner)
    assert [a["type"] for a in cards["actions"]] == ["card_chain"]

    # The request wins over the server default
    assert decide(ARCUEID_STATE, runner, lookahead=True)["lookahead_used"]
    off = decide(dict(ARCUEID_STATE, lookahead=False), runner, lookahead=True)
    assert "lookahead_used" not in off and off["actions"] == plain["actions"]
    with pytest.raises(ValueError, match="lookahead"):
        decide(dict(ARCUEID_STATE, lookahead="false"), runner)


def test_policy_finishes_the_turn_when_the_plan_stops_being_legal(runner, monkeypatch):
    monkeypatch.setattr("server.bridge_server.plan_turn_with_lookahead", lambda *a, **kw: [53, 48, 49])  # NP is not ready
    out = decide(dict(ARCUEID_STATE, lookahead=True), runner)
    assert out["actions"] == decide(ARCUEID_STATE, runner)["actions"]


def test_http_server_lookahead_default_and_override(runner):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(BridgeContext(runner, lookahead=True, lookahead_candidates=4)))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(**extra):
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/v1/decide",
                                     data=json.dumps(ARCUEID_STATE | extra).encode(), method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.loads(r.read())
    try:
        assert post()["lookahead_used"] is True
        assert "lookahead_used" not in post(lookahead=False)
        with pytest.raises(urllib.error.HTTPError) as err:
            post(lookahead=1)
        assert err.value.code == 422
    finally:
        server.shutdown()
        server.server_close()
