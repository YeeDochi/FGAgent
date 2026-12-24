"""Automated tests for Phase 4 tools: Break-Bar RL env, Shinjuku quest, ONNX, Advisor, and FGA Bridge."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict, recommend_turn
from bridge_server import _normalize_request, decide
from env.fgo_sim_env import FGOSimEnv, OBS_DIM
from simulator.quests import load_quest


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
