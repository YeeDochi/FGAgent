import numpy as np
from sb3_contrib.common.maskable.utils import get_action_masks, is_masking_supported
from stable_baselines3.common.vec_env import DummyVecEnv

from laplace.grouped_vec_env import GroupedVecEnv
from laplace.train import make_env


def test_same_battles_as_one_env_after_another():
    make = [make_env(i, "sim", "atlas_na_train", ce_prob=0.9, rich_obs=True) for i in range(5)]
    ours, plain = GroupedVecEnv(make, 2), DummyVecEnv(make)
    try:
        assert is_masking_supported(ours)
        for vec in (ours, plain):
            vec.seed(7)
        assert np.array_equal(ours.reset(), plain.reset())
        rng, finished = np.random.default_rng(0), 0
        for _ in range(400):
            masks = get_action_masks(ours)
            assert np.array_equal(masks, get_action_masks(plain))
            actions = np.array([rng.choice(np.flatnonzero(m)) for m in masks])
            (obs, rewards, dones, infos), expected = ours.step(actions), plain.step(actions)
            assert np.array_equal(obs, expected[0]) and np.array_equal(rewards, expected[1])
            assert np.array_equal(dones, expected[2])
            for i in np.flatnonzero(dones):
                finished += 1
                assert infos[i]["win"] == expected[3][i]["win"] and infos[i]["episode"]["r"] == expected[3][i]["episode"]["r"]
                assert np.array_equal(infos[i]["terminal_observation"], expected[3][i]["terminal_observation"])
                assert infos[i]["TimeLimit.truncated"] == expected[3][i]["TimeLimit.truncated"]
        assert finished > 5
    finally:
        ours.close()
        plain.close()
