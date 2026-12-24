"""Automated tests for Phase 4 tools: Break-Bar RL env, Shinjuku quest, ONNX, Advisor, and FGA Bridge."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from advisor import (
    SAMPLE_STATE, PolicyRunner, buff_to_dict, build_env_from_state_dict, parse_buff, recommend_turn, resolve_default_model,
)
from bridge_server import _normalize_request, decide
from env.fgo_sim_env import FGOSimEnv, OBS_DIM, TRAINING_FIELD_TRAITS, _buff_sum, _encode_effects, _has_any_buff
from lookahead import _PlanEnv
from servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, SERVANT_POOL, Buff, CardType, Effect, EffectType as E, Skill, TargetType as T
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


def test_onnx_policy_advisor_and_fga_bridge_modes():
    onnx_path = Path("models/fgo_sim_ppo_best.onnx")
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

    from bridge_server import make_handler

    onnx_path = Path("models/fgo_sim_ppo_best.onnx")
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
    from servant_lookup import SERVANT_INDEX, find_servant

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

    from bridge_server import BridgeContext, make_handler

    onnx_path = Path("models/fgo_sim_ppo_best.onnx")
    break_onnx = Path("models/fgo_sim_ppo_break_best.onnx")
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
