"""rollout_search.py: legal plans, the battle left alone, and no peeking at the real dice."""
import copy
from pathlib import Path

import numpy as np
import pytest

from server import web_advisor
from server.advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict
from server.bridge_server import BridgeContext, _normalize_request, recommend
from env.fgo_sim_env import NUM_ACTIONS, FGOSimEnv
from laplace.rollout_search import _ToTheEnd, plan_turn_to_the_end
from simulator.quests import load_quest

ROUNDS = (4, 1), (2, 2)


class FirstLegal:
    """Stands in for a PolicyRunner: every legal action is as good as any other."""

    def action_probs(self, obs, mask):
        return mask / mask.sum()

    def best_actions(self, obs, masks):
        return masks.argmax(1)


@pytest.fixture
def env():
    e = FGOSimEnv()
    e.reset(seed=3)
    return e


@pytest.mark.parametrize("critic", [None, lambda obs: np.zeros(len(obs))])
def test_plan_is_legal_and_leaves_the_battle_alone(env, critic):
    before, dice = env._get_obs().copy(), copy.deepcopy(env.eng.rng.bit_generator.state)
    plan = plan_turn_to_the_end(env, FirstLegal(), rounds=ROUNDS, critic=critic)
    assert np.array_equal(before, env._get_obs()) and dice == env.eng.rng.bit_generator.state
    assert plan and all(0 <= a < NUM_ACTIONS for a in plan)
    assert env.action_masks()[plan[0]]


def test_does_not_see_the_real_dice(env):
    scores = _ToTheEnd(env, FirstLegal(), ROUNDS, 0, None, 1).scores()
    env.eng.rng = np.random.default_rng(12345)
    assert _ToTheEnd(env, FirstLegal(), ROUNDS, 0, None, 1).scores() == scores


# ---------- in the bridge, with a model that takes the long observations ----------

TOKEN_MODEL = Path("models/fgo_sim_token_v1_best.onnx")


@pytest.fixture(scope="module")
def token_runner():
    if not TOKEN_MODEL.exists():
        pytest.skip("token model not in models/")
    return PolicyRunner(TOKEN_MODEL)


@pytest.mark.parametrize("cards_only", [False, True])
def test_bridge_plays_a_token_model_to_the_end(token_runner, cards_only):
    assert token_runner.rich_obs
    ctx = BridgeContext(token_runner, lookahead=True, to_the_end=True)
    answer = ctx.decide(SAMPLE_STATE | {"cards_only": cards_only})
    assert answer["lookahead_used"] and answer["warnings"] == []
    *skills, chain = answer["actions"]
    assert chain["type"] == "card_chain" and len(chain["cards"]) == 3
    assert not (cards_only and skills)
    assert "lookahead_used" not in ctx.decide(SAMPLE_STATE | {"lookahead": False})


def test_the_other_tools_take_a_token_model(token_runner):
    assert web_advisor.recommend(SAMPLE_STATE, token_runner)["steps"]
    team = [{"name": n} for n in ("artoria", "zhuge_liang", "cu_chulainn", "heracles", "mash")]
    waves = [[{"name": "e", "class_name": "saber", "max_hp": 20000}]]
    assert recommend({"my_servants": team, "candidates": ["waver"], "quest_waves": waves, "n_eval": 1}, token_runner)["rankings"]


# ---------- "quest": what the screen does not show ----------

def quest_request(**over):
    waves = [[{"name": e.name, "class_name": e.class_name, "max_hp": e.max_hp, "charge_max": e.charge_max, "break_bars": list(e.break_bars),
               "np_aoe": e.np_aoe} for e in wave] for wave in load_quest("lb1_ivan")]
    return {"party": [{"name": n} for n in ("artoria", "waver", "mash")], "reserve": [{"name": "heracles"}], "quest": "lb1_ivan",
            "wave": len(waves), "total_waves": len(waves), "enemies": waves[-1]} | over


def test_quest_fills_in_the_enemies():
    boss = next(e for e in load_quest("lb1_ivan")[-1] if e.break_bars)
    data = quest_request()
    spec = next(e for e in data["enemies"] if e["name"] == boss.name)
    spec |= {"hp": 1234, "charge": 2, "max_hp": boss.break_bars[0], "break_bars": list(boss.break_bars[1:])}
    data, warnings = _normalize_request(data)
    env = build_env_from_state_dict(data)
    foe = next(e for e in env.eng.enemies if e.name == boss.name)
    assert not [w for w in warnings if "quest" in w]
    assert (foe.skills, foe.traits, foe.break_effects, foe.atk) == (boss.skills, boss.traits, boss.break_effects, boss.atk)
    assert (foe.hp, foe.charge, foe.max_hp, foe.break_bars_remaining) == (1234, 2, boss.break_bars[0], len(boss.break_bars) - 1)
    assert not env.action_masks()[36:45].any()  # this quest has no Order Change


@pytest.mark.parametrize("over", [{"quest": "../secret"}, {"quest": ["x"]}, {"wave": 9},
                                  {"enemies": [{"class_name": "moonCancer", "max_hp": 5}]}])
def test_a_quest_that_does_not_fit_is_ignored(over):
    data, warnings = _normalize_request(quest_request(**over))
    assert "quest" not in data and any("quest" in w for w in warnings)
    build_env_from_state_dict(data)
