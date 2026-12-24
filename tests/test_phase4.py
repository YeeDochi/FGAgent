"""Automated tests for Phase 4 tools: Break-Bar RL env, Shinjuku quest, ONNX, Advisor, and FGA Bridge."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict, recommend_turn
from bridge_server import decide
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
