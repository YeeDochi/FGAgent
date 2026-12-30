"""Unit tests for Trismegistus v2 (242d obs, 42 actions, CampaignEnv, safety gates, ONNX contract)."""
from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import torch

from trismegistus.campaign_env import (
    APP_AP_UNKNOWN,
    APP_MAX_DEFEATS,
    APP_MAX_STEPS,
    APP_MIN_QP,
    APP_RETRY_WIN,
    CampaignEnv,
)
from trismegistus.trismegistus_v2 import (
    ACTION_FARM_EMBER,
    ACTION_FARM_MAT,
    ACTION_FARM_QP,
    ACTION_FIGHT,
    ACTION_LEVEL_BASE,
    ACTION_RANKUP_BASE,
    ACTION_SKILL_BASE,
    ACTION_SUMMON_FP,
    ACTION_SUMMON_SQ,
    DEFAULT_ONNX_V2,
    NUM_ACTIONS_V2,
    OBS_DIM_V2,
    CandidateStateV2,
    GrowthStateV2,
    TrismegistusV2Net,
    decode_action_v2,
    encode_growth_state_v2,
    oracle_action_v2,
)

ANDROID = Path(__file__).parents[1] / "android"


def _sample_candidate(
    sid: str = "svt_0",
    *,
    dlv: float = 0.15,
    dsk: float = 0.08,
    dru: float = 0.12,
    can_lv: bool = True,
    can_sk: bool = True,
    has_ru: bool = True,
) -> CandidateStateV2:
    return CandidateStateV2(
        servant_id=sid,
        in_current_party=True,
        rarity=4,
        level=50,
        natural_max_level=80,
        ascension=2,
        avg_skill_level=4.0,
        np_level=2,
        class_advantage=1.5,
        delta_win_level=dlv,
        delta_score_level=dlv * 0.8,
        delta_win_skill=dsk,
        can_level_now=can_lv,
        can_ascend_now=False,
        can_skill_now=can_sk,
        is_support_role=False,
        has_open_rankup=has_ru,
        delta_win_rankup=dru,
    )


def _sample_state(**overrides) -> GrowthStateV2:
    base = dict(
        current_win_rate=0.45,
        current_strength=0.40,
        quest_total_hp=250_000,
        quest_waves=3,
        quest_break_bars=1,
        quest_is_boss=True,
        qp=2_000_000,
        embers=30,
        ap=100,
        usable_apples=5,
        roster_size=12,
        avg_top6_lv_ratio=0.65,
        has_ember_shortage=False,
        has_qp_shortage=False,
        has_mat_shortage=False,
        consecutive_losses=0,
        candidates=(_sample_candidate("2", dlv=0.15, dsk=0.08, dru=0.14),),
        saint_quartz=90,
        summon_tickets=5,
        friend_points=20_000,
        pickup_known=True,
        pickup_delta_win=0.18,
        pickup_already_owned=False,
        allow_fp_summon=False,
        allow_sq_summon=False,
    )
    base.update(overrides)
    return GrowthStateV2(**base)


def test_encode_shapes_bounds_and_safety_gates() -> None:
    st = _sample_state(allow_fp_summon=False, allow_sq_summon=False)
    obs, mask = encode_growth_state_v2(st)
    assert obs.shape == (OBS_DIM_V2,)
    assert mask.shape == (NUM_ACTIONS_V2,)
    assert obs.dtype == np.float32 and mask.dtype == np.float32
    assert float(obs.min()) >= 0.0 and float(obs.max()) <= 1.0

    # Safety: SQ and FP summons MUST stay masked off unless harness explicitly allows them
    assert mask[ACTION_SUMMON_FP] == 0.0
    assert mask[ACTION_SUMMON_SQ] == 0.0

    # Rank Up legal when open & AP >= 80
    assert mask[ACTION_RANKUP_BASE + 0] == 1.0

    # Rank Up illegal when AP < 80 and no apples
    st_no_ap = _sample_state(ap=40, usable_apples=0)
    _, mask_no_ap = encode_growth_state_v2(st_no_ap)
    assert mask_no_ap[ACTION_RANKUP_BASE + 0] == 0.0

    # Allow gates enable summons only when currency is sufficient
    st_allowed = _sample_state(allow_fp_summon=True, allow_sq_summon=True, friend_points=2000, saint_quartz=30)
    _, mask_allowed = encode_growth_state_v2(st_allowed)
    assert mask_allowed[ACTION_SUMMON_FP] == 1.0
    assert mask_allowed[ACTION_SUMMON_SQ] == 1.0

    st_broke = _sample_state(allow_fp_summon=True, allow_sq_summon=True, friend_points=1999, saint_quartz=29)
    _, mask_broke = encode_growth_state_v2(st_broke)
    assert mask_broke[ACTION_SUMMON_FP] == 0.0
    assert mask_broke[ACTION_SUMMON_SQ] == 0.0


def test_pickup_unknown_encoding() -> None:
    st = _sample_state(pickup_known=False, pickup_delta_win=0.30, pickup_already_owned=True)
    obs, _ = encode_growth_state_v2(st)
    assert obs[23] == 0.0
    assert obs[24] == pytest.approx(0.5)
    assert obs[25] == 0.0


def test_three_loss_fight_mask_exception() -> None:
    # Case 1: 3 losses + meaningful upgrade available -> FIGHT masked out
    st_stuck = _sample_state(consecutive_losses=3, current_win_rate=0.40)
    _, mask_stuck = encode_growth_state_v2(st_stuck)
    assert mask_stuck[ACTION_FIGHT] == 0.0

    # Case 2: 3 losses + already high win rate (>= 0.85) -> FIGHT stays legal
    st_high = _sample_state(consecutive_losses=3, current_win_rate=0.88)
    _, mask_high = encode_growth_state_v2(st_high)
    assert mask_high[ACTION_FIGHT] == 1.0

    # Case 3: 3 losses + NO meaningful upgrade (all Δwin < 0.01) & no farming/summon -> FIGHT stays legal
    zero_cand = _sample_candidate("2", dlv=0.002, dsk=0.001, dru=0.003)
    st_no_alt = _sample_state(
        consecutive_losses=3,
        current_win_rate=0.50,
        ap=0,
        usable_apples=0,
        avg_top6_lv_ratio=0.98,
        candidates=(zero_cand,),
    )
    _, mask_no_alt = encode_growth_state_v2(st_no_alt)
    assert mask_no_alt[ACTION_FIGHT] == 1.0


def test_decode_all_42_actions() -> None:
    cands = tuple(_sample_candidate(f"s{i}") for i in range(12))
    assert decode_action_v2(ACTION_FIGHT, cands)["action"] == "FIGHT"
    assert decode_action_v2(ACTION_LEVEL_BASE + 3, cands)["action"] == "LEVEL_UP"
    assert decode_action_v2(ACTION_LEVEL_BASE + 3, cands)["servant_id"] == "s3"
    assert decode_action_v2(ACTION_SKILL_BASE + 5, cands)["action"] == "SKILL_UP"
    assert decode_action_v2(ACTION_FARM_EMBER, cands)["action"] == "FARM_EMBER"
    assert decode_action_v2(ACTION_FARM_QP, cands)["action"] == "FARM_QP"
    assert decode_action_v2(ACTION_FARM_MAT, cands)["action"] == "FARM_MAT"
    assert decode_action_v2(ACTION_RANKUP_BASE + 2, cands)["action"] == "RANK_UP"
    assert decode_action_v2(ACTION_RANKUP_BASE + 2, cands)["servant_id"] == "s2"
    assert decode_action_v2(ACTION_SUMMON_FP, cands)["action"] == "SUMMON_FP"
    assert decode_action_v2(ACTION_SUMMON_SQ, cands)["action"] == "SUMMON_SQ"
    with pytest.raises(ValueError):
        decode_action_v2(42, cands)


def test_network_respects_mask() -> None:
    net = TrismegistusV2Net(hidden=96)
    net.eval()
    st = _sample_state()
    obs, mask = encode_growth_state_v2(st)
    with torch.inference_mode():
        logits = net(torch.from_numpy(obs[None]), torch.from_numpy(mask[None]))[0].numpy()
    assert logits.shape == (NUM_ACTIONS_V2,)
    illegal = mask < 0.5
    assert np.all(logits[illegal] < -1e8)
    chosen = int(np.argmax(logits))
    assert mask[chosen] == 1.0


def test_campaign_env_fast_rollout() -> None:
    env = CampaignEnv(mode="fast", n_stages=3, max_steps=25, seed=7)
    obs, info = env.reset(seed=7)
    assert obs.shape == (OBS_DIM_V2,)
    mask = info["action_mask"]
    assert mask.shape == (NUM_ACTIONS_V2,)
    for _ in range(25):
        act = oracle_action_v2(env.current_growth_state, mask)
        obs, rew, term, trunc, info = env.step(act)
        mask = info["action_mask"]
        assert np.isfinite(rew)
        if term or trunc:
            assert "campaign_stats" in info
            break


def test_campaign_env_as_the_app_asks() -> None:
    from harness import growth

    def in_kotlin(file: str, pattern: str) -> float:
        [number] = re.findall(pattern + r"([\d.]+)", (ANDROID / file).read_text(encoding="utf-8"))
        return float(number)

    scripts = "scripts/src/main/java/io/github/fate_grand_automata/scripts"
    assert APP_RETRY_WIN == in_kotlin(f"{scripts}/ai/trismegistus/GrowthDecider.kt", "const val RETRY_WIN = ")
    assert APP_MAX_STEPS == in_kotlin(f"{scripts}/fgagent/growth/Comeback.kt", "const val MAX_STEPS = ")
    assert APP_MAX_DEFEATS == in_kotlin("prefs/src/main/java/io/github/fate_grand_automata/prefs/core/PrefsCore.kt", '"story_max_defeats", ')
    assert (APP_AP_UNKNOWN, APP_MIN_QP) == (growth.AP_UNKNOWN, growth.ASCENSION_QP)
    env = CampaignEnv(mode="fast", seed=3, app=True)
    for seed in range(20):
        _, info = env.reset(seed=seed)
        done = False
        while not done:
            mask, st = info["action_mask"], env.current_growth_state
            assert not mask[ACTION_RANKUP_BASE:].any()  # neither Rank Up quests nor summons
            assert (st.ap, st.usable_apples, st.saint_quartz) == (APP_AP_UNKNOWN, 0, 0)
            assert st.has_ember_shortage + st.has_mat_shortage < 2 and st.has_qp_shortage + st.has_mat_shortage < 2
            wins = env._stats["wins"]
            _, reward, term, trunc, info = env.step(oracle_action_v2(st, mask))
            assert (reward > 0) == (env._stats["wins"] > wins)  # nothing but a won battle pays
            done = term or trunc


def test_campaign_env_gives_up_like_the_story_run() -> None:
    env = CampaignEnv(mode="fast", seed=3, app=True)
    for win, fights in ((APP_RETRY_WIN - 0.01, 0), (APP_RETRY_WIN, 1)):
        env.reset(seed=1)
        env._last_state = replace(env.current_growth_state, current_win_rate=win, has_mat_shortage=False)
        _, _, _, trunc, _ = env.step(ACTION_FARM_MAT)  # there are enough
        assert (trunc, env._stats["fights"], env._stats["farm_mat"]) == (not fights, fights, 0)

    env.reset(seed=1)
    for tries in range(1, APP_MAX_DEFEATS + 2):
        env._last_mask[ACTION_FIGHT], env._last_state = 1.0, replace(env.current_growth_state, current_win_rate=0.0)
        _, _, term, trunc, _ = env.step(ACTION_FIGHT)
        assert not term and trunc == (tries > APP_MAX_DEFEATS)


def test_campaign_env_sheba_smoke() -> None:
    if not Path("models/deck_net.onnx").exists():
        pytest.skip("models/deck_net.onnx not present")
    env = CampaignEnv(mode="sheba", n_stages=2, max_steps=5, seed=11)
    obs, info = env.reset(seed=11)
    assert obs.shape == (OBS_DIM_V2,)
    mask = info["action_mask"]
    for _ in range(3):
        act = oracle_action_v2(env.current_growth_state, mask)
        obs, rew, term, trunc, info = env.step(act)
        mask = info["action_mask"]
        assert np.isfinite(rew)
        if term or trunc:
            break


def test_v2_onnx_contract_if_exported() -> None:
    if not DEFAULT_ONNX_V2.exists():
        pytest.skip("models/trismegistus_mlp_v2.onnx not exported yet")
    import onnxruntime as ort

    sess = ort.InferenceSession(str(DEFAULT_ONNX_V2), providers=["CPUExecutionProvider"])
    in_names = [i.name for i in sess.get_inputs()]
    out_names = [o.name for o in sess.get_outputs()]
    assert in_names == ["obs", "action_mask"]
    assert out_names == ["masked_logits"]

    st = _sample_state()
    obs, mask = encode_growth_state_v2(st)
    logits = sess.run(["masked_logits"], {"obs": obs[None], "action_mask": mask[None]})[0][0]
    assert logits.shape == (NUM_ACTIONS_V2,)
    assert mask[int(np.argmax(logits))] == 1.0
