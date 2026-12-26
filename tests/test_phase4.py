"""Automated tests for Phase 4 tools: Break-Bar RL env, Shinjuku quest, ONNX, Advisor, and FGA Bridge."""
from __future__ import annotations

from dataclasses import replace
from itertools import permutations
from pathlib import Path

import numpy as np
import pytest

from server.advisor import (
    SAMPLE_STATE, PolicyRunner, buff_to_dict, build_env_from_state_dict, parse_buff, recommend_turn, resolve_default_model,
)
from server.bridge_server import _normalize_request, decide
from env.fgo_sim_env import (
    IRREGULAR_WAVES, OBS_DIM, PARTY_ARCHETYPES, STARTING_NP_CE_KEYS, TRAINING_CE_KEYS, TRAINING_FIELD_TRAITS, FGOSimEnv,
    _buff_sum, _encode_effects, _has_any_buff,
)
from laplace.lookahead import _PlanEnv
from sheba.servant_lookup import find_servant
from simulator import (
    CRAFT_ESSENCES, SERVANT_POOL, Buff, CardType, Effect, EffectType as E, Enemy, Skill, TargetType as T, equip_ce,
)
from simulator.quests import load_quest
from simulator.servant_pool import FIELD_TRAITS


def test_shinjuku_moriarty_quest_loads_break_bars():
    path = Path("data/quest_shinjuku_moriarty.json")
    assert path.exists()
    waves = load_quest(path)
    assert len(waves) == 1 and len(waves[0]) == 2
    moriarty, enigma = waves[0]
    assert moriarty.name == "Moriarty" and moriarty.break_bars == (177905, 128550)
    assert enigma.name == "Enigma" and enigma.break_bars == (173988,)


def test_fgo_sim_env_break_bar_obs_and_custom_waves():
    waves = load_quest("data/quest_shinjuku_moriarty.json")
    env338 = FGOSimEnv(custom_waves=waves, include_break_obs=False)
    obs338, _ = env338.reset(seed=0)
    assert obs338.shape == (OBS_DIM,)

    env341 = FGOSimEnv(custom_waves=waves, include_break_obs=True)
    obs341, _ = env341.reset(seed=0)
    assert obs341.shape == (OBS_DIM + 3,)
    assert np.all((obs341 >= 0.0) & (obs341 <= 1.0))


# ---------- fields and conditional buffs in the observation ----------


SUN, SHORE = "fieldSunlight", "fieldShore"


@pytest.mark.parametrize("lock", ["needs_field", "while_field"])
def test_encode_effects_field_locked(lock):
    free = Effect(E.ATK_UP, 0.2, 3)
    locked = Effect(E.BUSTER_UP, 0.3, 3, T.ALL_ALLIES, **{lock: (SUN, "fieldCity")})
    without, both = _encode_effects((free,)), _encode_effects((free, locked))
    assert both[[0, 2, 11]] == pytest.approx([0.2, 0.3, 1])
    for field in ((), {SHORE}):
        # Its value and its target are both gone, and other effects stay
        np.testing.assert_array_equal(_encode_effects((free, locked), field), without)
        assert not _encode_effects((locked,), field).any()
    for field in ({SUN}, {"fieldCity", SHORE}):  # one of its traits is enough
        np.testing.assert_array_equal(_encode_effects((free, locked), field), both)
    np.testing.assert_array_equal(_encode_effects([free], ()), without)


def test_buff_helpers_ignore_inactive_conditional_buffs():
    env = FGOSimEnv(pool_mode="preset", fixed_party_keys=("artoria", "mash", "cu_chulainn"))
    env.reset(seed=0)
    s = env.eng.party[0]
    s.buffs = [Buff(E.ATK_UP, 0.2, 3), Buff(E.ATK_UP, 0.4, 3, while_hp=(0, 0.5)), Buff(E.EVADE, 0, 3, while_hp=(0, 0.5))]
    for hp, atk, evade in ((s.max_hp, 0.2, False), (s.max_hp // 4, 0.6, True), (s.max_hp, 0.2, False)):
        s.hp = hp
        assert _buff_sum(s, (E.ATK_UP, E.NP_DMG_UP)) == pytest.approx(atk) == s.total(E.ATK_UP)
        assert _has_any_buff(s, (E.EVADE, E.INVULN)) is evade
        assert env._get_obs()[[10 + 6, 10 + 9]] == pytest.approx([atk / 1.5, float(evade)])

    # Buffs tied to the field, and ones that grow as HP falls: 10% at full HP, 50% at 0
    s.buffs = [Buff(E.DEF_UP, 0.3, 3, while_field=(SHORE,)), Buff(E.ATK_UP, 0, 3, hp_scale=(0.1, 0.5, 0, 1))]
    assert _buff_sum(s, (E.DEF_UP,)) == 0 and _buff_sum(s, (E.ATK_UP,)) == pytest.approx(0.1)
    s.field_traits, s.hp = frozenset({SHORE}), s.max_hp // 2
    assert _buff_sum(s, (E.DEF_UP,)) == 0.3 and _buff_sum(s, (E.ATK_UP,)) == pytest.approx(0.3, abs=1e-3)


def test_field_prob():
    assert FIELD_TRAITS.issuperset(TRAINING_FIELD_TRAITS)  # a misspelt one would never match anything
    env, plain = FGOSimEnv(field_prob=1.0), FGOSimEnv()
    seen, counts = set(), set()
    for seed in range(30):
        obs, _ = env.reset(seed=seed)
        assert obs.shape == (338,) == (OBS_DIM,) and np.all((obs >= 0) & (obs <= 1))
        field = env.eng.field_traits
        assert field and all(u.field_traits == field for u in (*env.eng.party, *env.eng.enemies))
        seen |= field
        counts.add(len(field))
        _, info = plain.reset(seed=seed)
        assert plain.eng.field_traits == set() and info["party"] == env.party_names
    assert seen == set(TRAINING_FIELD_TRAITS) and counts == {1, 2}
    half = FGOSimEnv(field_prob=0.5)
    assert 5 < sum(bool(half.reset(seed=seed) and half.eng.field_traits) for seed in range(30)) < 25


def test_observation_follows_the_field_during_a_battle():
    """Also as the lookahead planner sees it, whose encoding of effects is cached."""
    s = SERVANT_POOL["artoria"]
    skills = (Skill("sun", 5, (Effect(E.BUSTER_UP, 0.3, 3, needs_field=(SUN,)),)),
              Skill("change", 5, (Effect(E.FIELD_ADD, 0, 3, grants=(SUN,)),)))
    env = FGOSimEnv(custom_party=[replace(s, skills=skills)] * 4)
    env.reset(seed=0)
    plan = _PlanEnv.fork(env, (0,))
    card_up = [10 + 17 + 1 + 2, 10 + 3 * 62 + 9]  # skill 1 of the first servant; what the reserve has ready
    for obs in (env._get_obs(), plan.observe()):
        assert obs[card_up].tolist() == [0, 0]
    for e in (env, plan):
        e.step(3)  # the second skill
        assert e.eng.field_traits == {SUN}
    for obs in (env._get_obs(), plan.observe()):
        assert obs[card_up] == pytest.approx([0.3, 0.1])


# ---------- farming party archetypes ----------


def _meta_battles(archetype, seeds=300, **kw):
    """The env, and its party as pool indices, for every seed that gives this archetype."""
    env = FGOSimEnv(**{"pool_mode": "atlas_na_train", "meta_prob": 1.0, **kw})
    index = {id(s.skills): i for i, s in enumerate(env.servant_pool)}  # battle copies keep them; some names are not unique
    assert len(index) == len(env.servant_pool)
    for seed in range(seeds):
        env.reset(seed=seed)
        if env.meta_archetype == archetype:
            yield env, [index[id(s.skills)] for s in (*env.eng.party, *env.eng.reserve)]


def test_meta_prob_mixes_the_three_archetypes():
    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=0.75, farming_prob=1.0, ce_prob=0.5)
    seen = []
    for seed in range(400):
        obs, _ = env.reset(seed=seed)
        assert obs.shape == (338,) == (OBS_DIM,) and env.observation_space.contains(obs)
        assert (env.meta_system is not None) == (env.meta_archetype == "1dps_system")
        seen.append(env.meta_archetype)
    assert all(70 < seen.count(a) < 130 for a in (None, *PARTY_ARCHETYPES))


@pytest.mark.parametrize("pool_mode, expected", [
    ("atlas_na_train", {"Zhuge Liang (Lord El-Melloi II)", "Sima Yi (Reines)", "Helena Blavatsky", "Altria Caster",
                        "Koyanskaya of Light", "Scáthach-Skadi"}),
    ("atlas_na_unseen", {"Oberon", "Xu Fu", "Lady Avalon"}),
])
def test_1dps_system_has_a_support_first_in_reserve(pool_mode, expected):
    seen, n = set(), 0
    for env, members in _meta_battles("1dps_system", pool_mode=pool_mode):
        dealers, supports = env.meta_rosters[env.meta_system]
        assert any(d in dealers and s in supports for d in members[:3] for s in members[:3] if d != s)
        assert members[3] in {*supports, *env.core_rosters["universal"]} and members[3] not in members[:3]
        s = env.servant_pool[members[3]]
        assert s.name != "Scáthach-Skadi" or env.meta_system == "quick"
        assert s.name != "Koyanskaya of Light" or env.meta_system == "buster"
        seen.add(s.name)
        n += 1
    assert n > 70 and expected <= seen


def test_2dps_multicore_party_and_irregular_waves():
    counts, second_support = [], []
    for env, members in _meta_battles("2dps_multicore", farming_prob=1.0):
        r = env.core_rosters
        assert len(set(members)) == 6
        assert any(a in r["aoe"] and b in r["aoe"] + r["st"] and c in r["universal"]
                   for a, b, c in permutations(members[:3]))
        second_support.append(members[3] in r["universal"])
        waves = env.eng.waves
        counts.append(tuple(map(len, waves)))
        assert all(w[0].max_hp >= 45_000 for w in waves if len(w) == 1)  # alone, so no ordinary mob
        assert waves[-1][0].np_aoe  # the boss
    irregular = [c for c in counts if c in IRREGULAR_WAVES]
    assert set(irregular) == set(IRREGULAR_WAVES) and 0.35 < len(irregular) / len(counts) < 0.75
    assert 0.4 < np.mean(second_support) < 0.8

    # Only they have a single enemy before the last wave: no other party, no harder quest, no other number of waves
    for archetype, kw in (("1dps_system", dict(farming_prob=1.0)), ("3dps_relay", dict(farming_prob=1.0)),
                          ("2dps_multicore", {}), ("2dps_multicore", dict(farming_prob=1.0, fixed_total_waves=2))):
        for env, _ in _meta_battles(archetype, 100, **kw):
            assert all(len(w) > 1 for w in env.eng.waves[:-1])
            assert len(env.eng.waves) == kw.get("fixed_total_waves", len(env.eng.waves))


def test_3dps_relay_party_and_starting_np_ces():
    names = {CRAFT_ESSENCES[key].name for key in STARTING_NP_CE_KEYS}
    assert {"Kaleidoscope", "Imaginary Element", "Aerial Drive", "Golden Sumo"} <= names
    core, exits, fourth_dealer = [], set(), []
    for env, members in _meta_battles("3dps_relay", ce_prob=1.0):
        r = env.core_rosters
        assert len(set(members)) == 6 and all(i in r["relay"] for i in members[:3])
        for s in (env.servant_pool[i] for i in members[:3]):
            if s.name in ("Arash", "Habetrot", "Oda Nobukatsu", "Chen Gong"):
                exits.add(s.name)
                continue
            assert s.noble_phantasm.is_aoe and s.noble_phantasm.damage_mult > 0
            assert 20 <= sum(ef.value for sk in s.skills for ef in sk.effects if ef.effect_type is E.NP_CHARGE
                             and ef.target in (T.SELF, T.ONE_ALLY, T.ALL_ALLIES))
        assert members[3] in r["relay"] + r["budget"]
        fourth_dealer.append(members[3] in r["relay"])
        core += [s.ce.name in names for s in (*env.eng.party, env.eng.reserve[0])]
    assert exits == {"Arash", "Habetrot", "Oda Nobukatsu", "Chen Gong"}
    assert len(fourth_dealer) > 70 and 0.4 < np.mean(fourth_dealer) < 0.8 and np.mean(core) > 0.93
    others = [s.ce.name in names for env, _ in _meta_battles("1dps_system", ce_prob=1.0) for s in env.eng.party]
    share = np.mean([key in STARTING_NP_CE_KEYS for key in TRAINING_CE_KEYS])  # no bias outside of relay parties
    assert np.mean(others) == pytest.approx(share, abs=0.08) and np.mean(core) > np.mean(others) + 0.05
    assert not any(s.ce for env, _ in _meta_battles("3dps_relay", 30) for s in env.eng.party)  # ce_prob is still 0


# ---------- self-sacrifice ----------


HARMLESS, DEADLY = dict(atk=0, charge_max=0), dict(atk=1_000_000, charge_max=0)  # one enemy, so one death per turn


def _play_turn(first, skill=None, np_=True, np_first=False, hp=None, enemy=HARMLESS, enemy_hp=5_000_000, **kw):
    """One turn with `first` in slot 0: its NP, or a card, after two cards of the others. Returns the reward and the env."""
    waves = [[Enemy(name="foe", class_name="shielder", max_hp=enemy_hp, **enemy)] for _ in range(2)]
    env = FGOSimEnv(custom_party=[equip_ce(first, "kaleidoscope_mlb"), *(SERVANT_POOL[k] for k in ("artoria", "mash", "emiya"))],
                    custom_waves=waves, **kw)
    env.reset(seed=3)
    if hp:
        env.eng.party[0].hp = hp
    if skill is not None:
        env.step(skill)
    cards = [48 + i for i, c in enumerate(env.eng.hand) if c.servant_idx]
    chain = [*cards[:2], 53 if np_ else cards[2]]
    for action in reversed(chain) if np_first else chain:
        _, reward, *_ = env.step(action)
    assert "_apply_effects" not in vars(env.eng)  # nothing stays behind on the engine
    return reward, env


def _allies(env):
    return sum(s.alive for s in (*env.eng.party, *env.eng.reserve))


def _immortal(s):
    """The same servant, but its NP and skills no longer cost its life."""
    def keep(effects):
        return tuple(ef for ef in effects if ef.effect_type not in (E.FORCE_DEATH, E.HP_LOSS_LETHAL)
                     and all(sub.effect_type is not E.FORCE_DEATH for sub in ef.sub_effects))

    np_ = s.noble_phantasm
    return replace(s, noble_phantasm=replace(np_, effects=keep(np_.effects), overcharged=()),
                   skills=tuple(replace(sk, effects=keep(sk.effects)) for sk in s.skills))


@pytest.mark.parametrize("name, turn", [
    ("Arash", {}), ("Arash", dict(speed_clear_mode=True)), ("Arash", dict(record_replay=True)),
    ("Arash", dict(enemy_hp=1000, np_first=True)),  # clears the wave
    ("Oda Nobukatsu", {}),  # an NP without damage
    ("Jing Ke", dict(hp=500)),  # HP_LOSS_LETHAL
    ("Habetrot", dict(skill=2 * 3 + 1, np_=False)),  # leaves at the end of the turn, not through its NP
])
def test_sacrifice_is_not_punished(name, turn):
    s = find_servant(name)
    reward, env = _play_turn(s, **turn)
    survived, other = _play_turn(_immortal(s), **turn)
    assert (_allies(env), _allies(other)) == (3, 4) and env.eng.party[0].name == SERVANT_POOL["emiya"].name
    assert reward == pytest.approx(survived, abs=0.01)  # without the effect the damage dice can fall differently


def test_deaths_by_the_enemy_are_still_punished():
    mash = replace(SERVANT_POOL["mash"], passives=(Effect(E.TAUNT, 0, -1),))
    calm, _ = _play_turn(mash, np_=False)
    reward, env = _play_turn(mash, np_=False, enemy=DEADLY)
    assert _allies(env) == 3 and reward == pytest.approx(calm - 1.5)

    # Arash gives his life and the enemy takes another one: one of the two counts
    arash = find_servant("Arash")
    calm, _ = _play_turn(arash)
    reward, env = _play_turn(arash, enemy=DEADLY)
    assert _allies(env) == 2 and reward == pytest.approx(calm - 1.5)

    # He is brought back by Guts, or would have lived with that much HP, and then the enemy gets him
    taunt = Effect(E.TAUNT, 0, -1)
    for s in (replace(arash, passives=(taunt, Effect(E.GUTS, 1000, -1, times=1))),
              replace(find_servant("Jing Ke"), passives=(taunt,))):
        calm, env = _play_turn(s)
        assert _allies(env) == 4
        reward, env = _play_turn(s, enemy=DEADLY)
        assert _allies(env) == 3 and reward == pytest.approx(calm - 1.5)

    # With an NP that costs a life but was not used
    s = replace(arash, passives=(taunt,))
    reward, env = _play_turn(s, np_=False, enemy=DEADLY)
    assert _allies(env) == 3 and reward == pytest.approx(_play_turn(s, np_=False)[0] - 1.5)


def test_onnx_policy_advisor_and_fga_bridge_modes():
    onnx_path = Path("models/fgo_sim_ppo_v9_best.onnx")
    if not onnx_path.exists():
        pytest.skip("ONNX model not exported yet")

    runner = PolicyRunner(onnx_path)
    assert runner.backend == "onnx"

    env = build_env_from_state_dict(SAMPLE_STATE)
    plan = recommend_turn(env, runner, top_k=3)
    assert len(plan) >= 3
    assert all(0.0 <= step["prob"] <= 1.0 for step in plan)

    # Full turn_plan mode via bridge_server.decide
    payload = dict(SAMPLE_STATE, battle_id="test-001", mode="turn_plan")
    resp = decide(payload, runner)
    assert resp["schema_version"] == "1.0"
    assert resp["battle_id"] == "test-001"
    assert resp["actions"][-1]["type"] == "card_chain"
    assert len(resp["actions"][-1]["cards"]) == 3

    # next_action mode returns exactly 1 action
    resp_next = decide(dict(SAMPLE_STATE, mode="next_action"), runner)
    assert len(resp_next["actions"]) == 1

    # cards_only mode skips skills and returns only card_chain
    resp_cards = decide(dict(SAMPLE_STATE, cards_only=True), runner)
    assert len(resp_cards["actions"]) == 1 and resp_cards["actions"][0]["type"] == "card_chain"


def test_bridge_server_http_loopback_and_noisy_ocr_fallback():
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from server.bridge_server import make_handler

    onnx_path = Path("models/fgo_sim_ppo_v9_best.onnx")
    if not onnx_path.exists():
        pytest.skip("ONNX model not exported yet")

    runner = PolicyRunner(onnx_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(runner))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. GET /v1/health
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/health", timeout=3) as r:
            health = json.loads(r.read().decode("utf-8"))
        assert health["status"] == "ok" and health["schema_version"] == "1.0" and health["obs_dim"] == 338

        # 2. POST /v1/decide with noisy FGA OCR payload (missing hand, unknown enemy class, dead target)
        noisy = {
            "schema_version": "1.0",
            "battle_id": "ocr-noise-test",
            "mode": "turn_plan",
            "turn": 2,
            "wave": 1,
            "total_waves": 3,
            "target_idx": 0,
            "party": [
                {"slot": 0, "name": "artoria", "hp": 12000, "np": 100.0, "cooldowns": [0, 0, 0]},
                {"slot": 1, "name": "unknown", "hp": 9000, "np": 20.0, "cooldowns": [1, 1, 1]},
                {"slot": 2, "name": "cu_chulainn", "hp": 8000, "np": 0.0, "cooldowns": [0, 0, 0]},
            ],
            "enemies": [
                {"slot": 0, "name": "DeadMob", "class_name": "saber", "alive": False, "hp": 0, "max_hp": 10000},
                {"slot": 1, "name": "UnknownBoss", "class_name": "unknown", "alive": True, "hp": 50000, "max_hp": 50000},
            ],
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/decide",
            data=json.dumps(noisy).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as r:
            resp = json.loads(r.read().decode("utf-8"))
        assert resp["battle_id"] == "ocr-noise-test"
        assert resp["actions"][-1]["type"] == "card_chain"
        assert len(resp["actions"][-1]["cards"]) == 3
        assert len(resp["warnings"]) >= 3  # unknown servant, unknown class, retarget, missing hand

        # 3. GET /v1/servants?q=oberon
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/servants?q=oberon", timeout=3) as r:
            svt_resp = json.loads(r.read().decode("utf-8"))
        assert svt_resp["count"] >= 1
        assert any(s["name"] == "Oberon" for s in svt_resp["servants"])
    finally:
        server.shutdown()
        server.server_close()


def test_full_na_servant_lookup_aliases_and_collection_no():
    from sheba.servant_lookup import SERVANT_INDEX, find_servant

    assert SERVANT_INDEX.count >= 400
    assert find_servant("oberon").class_name == "pretender"
    assert find_servant("koyan").name == "Koyanskaya of Light"
    assert find_servant("junao").class_name == "berserker"
    assert find_servant("castoria").class_name == "caster"
    assert find_servant(284).name == "Altria Caster"
    assert find_servant("2").name == "Altria Pendragon"


def test_bridge_server_telemetry_hot_reload_and_api_key(tmp_path):
    import json
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from server.bridge_server import BridgeContext, make_handler

    onnx_path = Path("models/fgo_sim_ppo_v9_best.onnx")
    break_onnx = Path("models/archive/fgo_sim_ppo_break_best.onnx")
    if not onnx_path.exists():
        pytest.skip("ONNX model not exported yet")

    rec_dir = tmp_path / "traces"
    ctx = BridgeContext(PolicyRunner(onnx_path), record_dir=rec_dir, api_key="secret123")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(ctx))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # 1. Unauthorized /v1/decide returns 401
        req_unauth = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/decide",
            data=json.dumps(SAMPLE_STATE).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_unauth, timeout=3)
        assert exc_info.value.code == 401

        # 2. Authorized /v1/decide succeeds and writes JSONL telemetry
        payload = dict(SAMPLE_STATE, battle_id="rec_test_01")
        req_ok = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/decide",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-API-Key": "secret123"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=3) as r:
            resp = json.loads(r.read().decode("utf-8"))
        assert resp["battle_id"] == "rec_test_01"
        trace_file = rec_dir / "rec_test_01.jsonl"
        assert trace_file.exists()
        lines = trace_file.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1 and json.loads(lines[0])["response"]["battle_id"] == "rec_test_01"

        # 3. Hot-reload model via POST /v1/reload (Bearer auth)
        target_model = str(break_onnx if break_onnx.exists() else onnx_path)
        req_reload = urllib.request.Request(
            f"http://127.0.0.1:{port}/v1/reload",
            data=json.dumps({"model": target_model}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": "Bearer secret123"},
            method="POST",
        )
        with urllib.request.urlopen(req_reload, timeout=3) as r:
            rel = json.loads(r.read().decode("utf-8"))
        assert rel["status"] == "reloaded" and rel["backend"] == "onnx"
    finally:
        server.shutdown()
        server.server_close()


def test_state_dict_append_skills():
    def state(**kw):
        return dict(SAMPLE_STATE, party=[{"name": "artoria", **kw}, *SAMPLE_STATE["party"][1:]],
                    reserve=[{"name": "mash", "append2": 1, "append5": 6}])

    eng = build_env_from_state_dict(state(append2=10, append5=10)).eng
    s = eng.party[0]
    assert (s.append2_level, s.append5_level, s.np, s.append5_uses_left) == (10, 10, 20, 3)
    assert (eng.party[1].append2_level, eng.party[1].append5_level) == (0, 0)
    assert (eng.reserve[0].np, eng.reserve[0].append5_uses_left) == (10, 2)

    # A gauge that was read wins over the starting NP, and skills on cooldown have spent their charges
    s = build_env_from_state_dict(state(append2=10, append5=6, np=55, cooldowns=[0, 3, 0])).eng.party[0]
    assert (s.np, s.append5_uses_left, s.append5_used_skills) == (55, 1, {1})
    s = build_env_from_state_dict(state(append5=1, cooldowns=[2, 3, 0])).eng.party[0]
    assert s.append5_uses_left == 0
    with pytest.raises(ValueError, match="append"):
        build_env_from_state_dict(state(append5=11))

    data, warnings = _normalize_request(state(append2=99, append5=None))
    assert data["party"][0]["append2"] == 10 and any("append2 99" in w for w in warnings)
    s = build_env_from_state_dict(data).eng.party[0]
    assert (s.append2_level, s.append5_level) == (10, 0)


# ---------- upcoming waves, craft essences and lookahead ----------


def _wave(hp, n=3, **kw):
    return [{"name": f"e{i}", "class_name": "saber", "max_hp": hp, **kw} for i in range(n)]


LOOP_STATE = {
    "turn": 1, "wave": 1, "total_waves": 3, "mystic_code": "combat_uniform", "battle_id": "waves",
    "party": [{"name": "arcueid", "append5": 1, "ce": "kaleidoscope"}, {"name": "koyan"}, {"name": "koyan"}],
    "reserve": [{"name": "waver", "ce": "fragment_of_2030_mlb"}],
    "enemies": [dict(e, hp=15_000) for e in _wave(15_000)],
    "remaining_waves": [_wave(40_000), _wave(60_000)],
    "hand": [{"servant_idx": i % 3, "card": c, "stars": 0} for i, c in enumerate("BAQBA")],
}


def test_state_dict_remaining_waves():
    eng = build_env_from_state_dict(LOOP_STATE).eng
    assert [[e.max_hp for e in w] for w in eng.waves] == [[15_000] * 3, [40_000] * 3, [60_000] * 3]
    assert [e.hp for e in eng.waves[2]] == [60_000] * 3

    boss = {"name": "Boss", "class_name": "archer", "max_hp": 90_000, "atk": 7000, "charge_max": 5,
            "break_bars": [50_000], "np_aoe": True}
    env = build_env_from_state_dict(dict(LOOP_STATE, wave=2, total_waves=2, remaining_waves=[[boss]]))
    assert env.eng.wave_idx == 1 and len(env.eng.waves) == 3  # total_waves was too small for what is known
    assert env.wave_initial_hp == 45_000  # of the current wave, not of the placeholder in front of it
    e = env.eng.waves[2][0]
    assert (e.name, e.class_name, e.max_hp, e.atk, e.charge_max, e.break_bars, e.np_aoe) == (
        "Boss", "archer", 90_000, 7000, 5, (50_000,), True)

    # Without them (or with too few) the unknown waves keep the placeholder
    for known in (None, [], [_wave(40_000)]):
        waves = build_env_from_state_dict(dict(LOOP_STATE, remaining_waves=known)).eng.waves
        assert len(waves) == 3 and [e.max_hp for e in waves[2]] == [10_000]


def test_state_dict_craft_essences():
    def member(turn=1, **kw):
        return build_env_from_state_dict(dict(LOOP_STATE, turn=turn, party=[{"name": "arcueid", **kw}])).eng.party[0]

    bare = member()
    s = member(ce="kaleidoscope")
    assert (s.np, s.atk, s.ce.name) == (80, bare.atk + 2000, "Kaleidoscope") and bare.ce is None and bare.np == 0
    assert member(ce="golden_sumo", append2=10).np == 70
    assert member(ce="kaleidoscope", np=0).np == 0  # a gauge that was read wins
    assert member(ce="black_grail").total(E.NP_DMG_UP) - bare.total(E.NP_DMG_UP) == pytest.approx(0.6)

    reserve = build_env_from_state_dict(LOOP_STATE).eng.reserve[0]
    assert reserve.ce.name == "A Fragment of 2030 (MLB)" and reserve.total(E.STAR_REGEN) == 10

    # 3-turn effects are over on turn 4
    atk_up = [member(turn, ce="poster_girl").total(E.ATK_UP) - bare.total(E.ATK_UP) for turn in (1, 3, 4)]
    assert atk_up == pytest.approx([0.6, 0.6, 0])
    with pytest.raises(ValueError, match="craft essence"):
        member(ce="excalibur")


def test_normalize_remaining_waves_and_ce():
    party = [{"name": "arcueid", "ce": "excalibur"}, {"name": "koyan", "ce": None}, {"name": "koyan", "ce": ["x"]}]
    upcoming = [[{"class_name": "knight", "hp": 5000}, {"class_name": "saber"}]]
    request = dict(LOOP_STATE, party=party, remaining_waves=upcoming)
    data, warnings = _normalize_request(request)
    assert [p["ce"] for p in data["party"]] == [None] * 3
    assert data["remaining_waves"] == [[{"class_name": "shielder", "hp": 5000, "max_hp": 5000, "name": "Enemy0"},
                                        {"class_name": "saber", "max_hp": 100_000, "name": "Enemy1"}]]
    for text in ("party[0].ce 'excalibur'", "party[2].ce", "remaining_waves[0][0].class_name", "remaining_waves[0][1].max_hp"):
        assert sum(text in w for w in warnings) == 1
    assert len(warnings) == 4 and upcoming[0][0]["class_name"] == "knight"  # the request itself is untouched
    build_env_from_state_dict(data)

    for bad in ({"a": 1}, [[]], [{"class_name": "saber"}], [["saber"]], "x"):
        with pytest.raises(ValueError, match="remaining_waves"):
            _normalize_request(dict(LOOP_STATE, remaining_waves=bad))


# ---------- active buffs ----------


def _state(party=(), reserve=(), enemies=(), **kw):
    """LOOP_STATE with these buffs on the first servant, the reserve and the first enemy."""
    first = dict(LOOP_STATE["party"][0], buffs=list(party))
    return dict(LOOP_STATE, party=[first, *LOOP_STATE["party"][1:]],
                reserve=[dict(LOOP_STATE["reserve"][0], buffs=list(reserve))],
                enemies=[dict(LOOP_STATE["enemies"][0], buffs=list(enemies)), *LOOP_STATE["enemies"][1:]], **kw)


def test_state_dict_buffs():
    atk = {"type": "ATK_UP", "value": 0.3, "turns": 2.5, "times": None, "card": None, "versus": []}
    bare = build_env_from_state_dict(LOOP_STATE).eng
    eng = build_env_from_state_dict(_state(
        party=[atk, {"type": "CRIT_DMG_UP", "value": 0.5, "turns": 3, "card": "B"}, dict(atk, passive=True),
               {"type": "POWER_UP", "value": 0.5, "versus": ["classSaber"]}],
        reserve=[atk], enemies=[{"type": "DEF_DOWN", "value": 0.2, "turns": 0.5}, {"type": "STUN", "turns": 1}])).eng
    s, e = eng.party[0], eng.enemies[0]
    # They come on top of the passives, and the server already knows those
    assert s.total(E.ATK_UP) - bare.party[0].total(E.ATK_UP) == pytest.approx(0.3)
    assert s.total(E.CRIT_DMG_UP, CardType.BUSTER) - s.total(E.CRIT_DMG_UP, CardType.ARTS) == pytest.approx(0.5)
    assert s.total(E.POWER_UP, foe=e) - s.total(E.POWER_UP) == pytest.approx(0.5)
    assert eng.reserve[0].total(E.ATK_UP) == pytest.approx(0.3) and e.total(E.DEF_DOWN) == 0.2 and e.stunned
    assert [b.turns for b in s.buffs if not b.passive] == [2.5, 3, -1]
    assert not any(b for u in (eng.party[1], eng.enemies[1]) for b in u.buffs if not b.passive)

    # Any number of turns runs out in the simulator's half-turn steps
    s.buffs = [parse_buff(dict(atk, turns=t)) for t in (0.2, 1.3, 2)]
    left = []
    for _ in range(4):
        s.tick_buffs()
        left.append(len(s.buffs))
    assert left == [2, 2, 1, 0]


def test_buffs_that_change_cards_np_and_field():
    env = build_env_from_state_dict(dict(_state(party=[{"type": "CARD_CHANGE", "card": "Q", "turns": 0.5}]), hand=[]))
    assert {c.card_type for c in env.eng.hand if c.servant_idx == 0} <= {CardType.QUICK}

    emiya = dict(LOOP_STATE, party=[{"name": "Emiya", "buffs": [{"type": "NP_CHANGE", "value": 1, "turns": 0.5}]}])
    s = build_env_from_state_dict(emiya).eng.party[0]
    assert s.noble_phantasm is s.np_variants[0] is not s.own_np
    emiya["party"][0]["buffs"][0]["value"] = 7
    with pytest.raises(ValueError, match="no NP 7"):
        build_env_from_state_dict(emiya)
    data, warnings = _normalize_request(emiya)
    assert data["party"][0]["buffs"] == [] and "party[0].buffs[0]" in warnings[0]

    field = {"type": "FIELD_ADD", "turns": 3, "versus": ["fieldSunlight"]}  # like in engine snapshots
    assert build_env_from_state_dict(_state(party=[field])).eng.field_traits == {"fieldSunlight"}
    assert build_env_from_state_dict(_state(reserve=[field])).eng.field_traits == set()


def test_buff_round_trip():
    for b in (Buff(E.ATK_UP, 0.3, 2.5), Buff(E.EVADE, 0, 3, 2), Buff(E.CRIT_DMG_UP, 1.0, 0.5, card=CardType.BUSTER),
              Buff(E.POWER_UP, 0.5, -1, 1, versus=("dragon", "king"), versus_all=True),
              Buff(E.DEBUFF_RESIST, -0.2, 3, states=("buffNegativeEffect",)),
              Buff(E.POWER_UP, 0.5, 3, on=("cardNP",), while_field=("fieldSunlight",), while_has=("divine",)),
              Buff(E.TRAIT_ADD, 0, 3, grants=("dragon",))):
        assert parse_buff(buff_to_dict(b)) == b
    assert buff_to_dict(Buff(E.ATK_UP, 0.3, 2.5)) == {
        "type": "ATK_UP", "value": 0.3, "turns": 2.5, "times": None, "card": None, "versus": []}


def test_noisy_buffs_are_dropped_with_a_warning(runner):
    good = {"type": "ATK_UP", "value": 0.3, "turns": 2.5}
    bad = [
        {"type": "ATK_UPP"}, {}, "ATK_UP", None, 5, {"type": ["ATK_UP"]},  # not a known buff
        {"type": "NP_CHARGE", "value": 50}, {"type": "TRIGGER_ON_ATTACK", "turns": 3},
        dict(good, value="30%"), dict(good, value=float("nan")), dict(good, value=1e308), dict(good, value=[1]),
        dict(good, turns=0), dict(good, turns="x"), dict(good, times=0), dict(good, times=-1),
        dict(good, card="X"), dict(good, card=["B"]), {"type": "CARD_CHANGE", "turns": 1},
        dict(good, versus="dragon"), dict(good, versus=[1]), dict(good, on=[None]),
        dict(good, while_hp=[0.5]), dict(good, hp_scale=[0, 1, 1, 1]),
    ]
    for section in ("party", "reserve", "enemies"):
        request = _state(**{section: [*bad, good]})
        data, warnings = _normalize_request(request)
        assert data[section][0]["buffs"] == [good] and len(request[section][0]["buffs"]) == len(bad) + 1
        assert [w.split(" ")[0] for w in warnings] == [f"{section}[0].buffs[{k}]" for k in range(len(bad))]
        response = decide(request, runner)
        assert response["warnings"] == warnings and response["actions"][-1]["type"] == "card_chain"
        for b in bad:
            with pytest.raises(ValueError):
                build_env_from_state_dict(_state(**{section: [b]}))
    for nonsense in ("ATK_UP", {"type": "ATK_UP"}, 1):
        request = dict(LOOP_STATE, party=[dict(LOOP_STATE["party"][0], buffs=nonsense), *LOOP_STATE["party"][1:]])
        assert "party[0].buffs is not a list; ignored" in decide(request, runner)["warnings"]
    request["party"][0]["buffs"] = [{"type": "TRIGGER_ON_ATTACK", "passive": True}]
    assert decide(request, runner)["warnings"] == []
    request["party"][0]["buffs"] = None
    assert decide(request, runner)["warnings"] == []


@pytest.fixture(scope="module")
def runner():
    try:
        return PolicyRunner(resolve_default_model(None))
    except FileNotFoundError:
        pytest.skip("no exported model")


def _request(env, waves):
    """What a client sees of the battle, with all buffs that can be described."""
    names = {find_servant(n).name: n for n in ("arcueid", "koyan", "waver")}
    ces = {ce.name: key for key, ce in CRAFT_ESSENCES.items()}
    eng = env.eng

    def buffs(u):
        return [buff_to_dict(b) for b in u.buffs if not b.passive and not b.sub_effects]

    def unit(s):
        return {"name": names[s.name], "hp": s.hp, "np": s.np, "alive": s.alive, "cooldowns": list(s.cooldowns), "buffs": buffs(s),
                "append5": s.append5_level, "ce": ces[s.ce.name] if s.ce else None}

    return {
        "battle_id": "waves", "lookahead": True, "turn": eng.turn, "wave": eng.wave_idx + 1, "total_waves": 3,
        "stars": eng.stars, "target_idx": eng.target_idx, "mystic_code": "combat_uniform",
        "master_cooldowns": list(eng.master_cooldowns),
        "party": [unit(s) for s in eng.party], "reserve": [unit(s) for s in eng.reserve],
        "enemies": [{"name": e.name, "class_name": e.class_name, "hp": e.hp, "max_hp": e.max_hp, "buffs": buffs(e)}
                    for e in eng.enemies],
        "remaining_waves": waves[eng.wave_idx:],
        "hand": [{"servant_idx": c.servant_idx, "card": c.card_type.value, "stars": c.stars} for c in eng.hand],
    }


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("hps", [(20_000, 25_000), (40_000, 60_000)])  # the second needs the buffs of earlier turns
def test_lookahead_three_turn_clear_with_known_waves(runner, hps, seed):
    """A new request every turn; nothing else is carried over."""
    waves = [_wave(hp) for hp in hps]
    env = build_env_from_state_dict(dict(LOOP_STATE, remaining_waves=waves, seed=seed))
    for wave in range(3):
        assert (env.eng.state, env.eng.turn, env.eng.wave_idx) == ("ongoing", wave + 1, wave)
        response = decide(_request(env, waves), runner)
        assert response["lookahead_used"] and response["warnings"] == []
        for action in [a["raw_action"] for step in response["actions"] for a in step.get("cards", [step])]:
            env.step(action)
    assert env.eng.state == "win" and env.eng.turn - 1 == 3


# ---------- fast wave clears ----------


@pytest.mark.parametrize("speed_clear_mode, bonus", [(True, (0.30, 0.15, 0.0)), (False, (0.0, 0.0, 0.0))])
def test_fast_clear_bonus(speed_clear_mode, bonus):
    """The same three cards clear the wave with the 1st, 2nd or 3rd of them; the rest of the reward is the same."""
    rewards = []
    for np_position in range(3):
        waves = [[Enemy(name="foe", class_name="shielder", max_hp=100, atk=0) for _ in range(3)] for _ in range(2)]
        env = FGOSimEnv(custom_party=[find_servant(n) for n in ("arcueid", "koyan", "waver")], custom_waves=waves,
                        speed_clear_mode=speed_clear_mode)
        env.reset(seed=0)
        env.eng.party[0].np = 100.0
        chain = [48 + i for i, c in enumerate(env.eng.hand) if c.servant_idx][:2]
        chain.insert(np_position, 53)
        for action in chain:
            _, reward, *_ = env.step(action)
        assert env.eng.wave_idx == 1
        rewards.append(reward)
    assert [r - rewards[2] for r in rewards] == pytest.approx(bonus)


@pytest.mark.parametrize("bars", [(), (100,), (100, 100)])
def test_perfect_clear_bonus_counts_break_bars(bars):
    """The boss of the last wave needs a turn per bar: the bonus has to be within reach, but no later than that."""
    won = {}
    for idle in range(3):
        env = FGOSimEnv(custom_party=[SERVANT_POOL[k] for k in ("artoria", "mash", "emiya")], speed_clear_mode=True,
                        custom_waves=[[Enemy(name="foe", class_name="shielder", max_hp=100, atk=0, break_bars=bars)]])
        env.reset(seed=0)
        env.eng.turn += idle  # as if that many turns had been wasted
        while env.eng.state == "ongoing":
            for action in (48, 49, 50):
                _, reward, *_ = env.step(action)
        assert env.eng.turn - 1 == 1 + len(bars) + idle  # a bar per turn is the best there is
        won[idle] = reward
    assert won[0] - won[1] == pytest.approx(7 + 0.45, abs=0.7) and won[1] - won[2] == pytest.approx(7 + 0.45, abs=0.7)


def test_custom_field_and_order_change_ban():
    waves = load_quest("data/quest_shinjuku_moriarty.json")
    env = FGOSimEnv(custom_waves=waves, custom_field_traits=(SUN,), disable_order_change=True, field_prob=1.0)
    obs, info = env.reset(seed=0)
    assert env.eng.field_traits == {SUN} and not info["action_mask"][36:45].any() and obs[9] == 0
    plan = _PlanEnv.fork(env, (0,))  # the lookahead planner keeps to it
    assert not plan.action_masks()[36:45].any() and plan.observe()[9] == 0
    obs, info = FGOSimEnv(custom_waves=waves).reset(seed=0)
    assert info["action_mask"][36:45].any() and obs[9] == 1


def test_training_ces_include_the_farming_ones():
    assert {"holy_night_supper", "cranking", "traces_of_christmases_past", "ocean_flyer", "first_sunrise",
            "devilish_bodhisattva", "fondant_au_chocolat"} <= set(TRAINING_CE_KEYS) <= set(CRAFT_ESSENCES)
    assert len(set(TRAINING_CE_KEYS)) == len(TRAINING_CE_KEYS) == 15
