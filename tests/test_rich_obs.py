from dataclasses import replace

import numpy as np
import pytest

from laplace import train
from server.advisor import PolicyRunner
from sheba.draft_env import DraftEnv
from env.fgo_sim_env import OBS_DIM, SERVANT_POOL, FGOSimEnv
from env.rich_obs import KINDS, RESERVE_E, RICH_DIM, encode_effects, np_damage
from laplace.export_onnx import export_model
from simulator import CardChoice, equip_ce
from simulator.models import Effect
from simulator.models import EffectType as E

HARD = dict(pool_mode="atlas_na_train", break_bar_prob=0.5, ce_prob=0.9, append_prob=0.7, meta_prob=0.3, farming_prob=0.3,
            field_prob=0.5, story_boss_prob=0.5)


def test_rich_block_is_appended_and_changes_nothing_else():
    plain, rich = FGOSimEnv(**HARD), FGOSimEnv(rich_obs=True, **HARD)
    rng = np.random.default_rng(0)
    for seed in range(12):
        a, b, done = plain.reset(seed=seed)[0], rich.reset(seed=seed)[0], False
        while not done:
            assert a.shape == (OBS_DIM,) and b.shape == (OBS_DIM + RICH_DIM,)
            assert np.array_equal(a, b[:OBS_DIM]) and rich.observation_space.contains(b)
            action = int(rng.choice(np.flatnonzero(plain.action_masks())))
            (a, ra, done, cut, _), (b, rb, *_) = plain.step(action), rich.step(action)
            assert ra == rb  # the same dice: looking at the battle used none of them
            done = done or cut


def test_expected_np_damage_is_what_the_engine_deals():
    env, ratios = FGOSimEnv(rich_obs=True, **HARD), []
    for seed in range(150):
        env.reset(seed=seed)
        eng = env.eng
        user, foe = eng.party[0], eng.enemies[eng.target_idx]
        user.np = 100.0
        # What an NP does before its damage, and buffs that only work sometimes, are not part of the estimate
        if not user.noble_phantasm.damage_mult or user.noble_phantasm.pre_effects or any(
                b.use_rate < 1 or "TRIGGER" in b.effect_type.name for b in (*user.buffs, *foe.buffs)):
            continue
        guess, target = np_damage(eng, user, foe), eng.target_idx
        hits = eng.execute_cards([CardChoice("np", 0), CardChoice("card", 0), CardChoice("card", 1)]).attacks
        ratios += [h.damage / guess for h in hits if h.is_np and h.actor_idx == 0 and h.target_idx == target][:1]
    assert len(ratios) > 30
    assert min(ratios) >= 0.89 and max(ratios) <= 1.11 and np.mean(ratios) == pytest.approx(1, abs=0.03)


def test_no_skill_effect_is_invisible_and_special_attack_needs_the_trait():
    env = FGOSimEnv(pool_mode="atlas_na_all")
    env.reset(seed=0)
    for servant in env.servant_pool:
        for skill in servant.skills:
            for effect in skill.effects:
                code = encode_effects((replace(effect, choice=None),), env.eng, env.eng.enemies[0], env.eng.party)
                assert any(code[:len(KINDS) + 1]) or code[-1] == 1  # something, or marked as useless right now

    foe = env.eng.enemies[0]
    foe.traits = frozenset({"dragon"})
    dragon, demon = (encode_effects((Effect(E.POWER_UP, 0.5, 3, versus=(t,)),), env.eng, foe, env.eng.party)
                     for t in ("dragon", "demonic"))
    special = [name for name, _, _ in KINDS].index("special attack")
    assert dragon[special] == 0.5 and dragon[-1] == 0 and demon[special] == 0 and demon[-1] == 1


@pytest.mark.parametrize("rich", [False, True])
def test_token_policy_learns_reloads_and_exports(tmp_path, rich):
    env = FGOSimEnv(rich_obs=rich)
    model = train.new_model(env, device="cpu", arch="token")
    model.n_steps = model.rollout_buffer.buffer_size = 256
    model.rollout_buffer.reset()
    model.learn(256)
    model.save(tmp_path / "m")
    assert export_model(tmp_path / "m.zip", tmp_path / "m.onnx") == (env.obs_dim, 56)
    obs, mask = env.reset(seed=3)[0], env.action_masks()
    torch_probs = PolicyRunner(tmp_path / "m.zip").action_probs(obs, mask)
    assert np.allclose(torch_probs, PolicyRunner(tmp_path / "m.onnx").action_probs(obs, mask), atol=1e-4)
    assert not np.any(torch_probs[~mask])


def test_drafted_parties_follow_the_seed_and_fit_the_quest():
    kw = dict(pool_mode="atlas_na_unseen", rich_obs=True, story_boss_prob=0.5)
    a, b = DraftEnv(**kw), DraftEnv(**kw)
    codes, levels, stories = set(), set(), 0
    for seed in range(25):
        obs, _ = a.reset(seed=seed)
        assert obs.shape == (a.obs_dim,) and obs.min() >= 0 and obs.max() <= 1
        if seed < 3:
            assert np.array_equal(obs, b.reset(seed=seed)[0])
        party = [*a.eng.party, *a.eng.reserve]
        assert len(party) == 6
        codes.add(a.mystic_code_key)
        levels |= {s.np_level for s in party}
        stories += a.story_quest_key is not None
    assert len(codes) == 3 and len(levels) >= 4 and 0 < stories < 25


def test_the_craft_essence_of_a_reserve_is_visible():
    party = [SERVANT_POOL[k] for k in list(SERVANT_POOL)[:6]]
    plain, grail = ([*party[:3], equip_ce(party[3], ce), *party[4:]] for ce in ("kaleidoscope", "black_grail_mlb"))
    obs = [FGOSimEnv(custom_party=p, rich_obs=True).reset(seed=1)[0][-3 * RESERVE_E:][:RESERVE_E] for p in (plain, grail)]
    assert obs[1][1] > obs[0][1] and obs[1][6] > obs[0][6] == 0  # NP strength, HP lost every turn
