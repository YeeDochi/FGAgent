"""Behavioral cloning warm start: demonstrations, cloning, and handing the checkpoint to train.py and export_onnx.py."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import torch
from sb3_contrib import MaskablePPO

from laplace import bc_pretrain as bc
from server.advisor import PolicyRunner, resolve_default_model
from env.fgo_sim_env import FGOSimEnv
from laplace.export_onnx import export_model
from laplace.train import new_model

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def runner():
    try:
        return PolicyRunner(resolve_default_model(None))
    except FileNotFoundError:
        pytest.skip("no exported model")


@pytest.fixture(scope="module")
def collected(runner):
    return bc.collect_demos(runner, 2, num_candidates=2, horizon_turns=1, seed=1)


@pytest.fixture(scope="module")
def trained(collected, tmp_path_factory):
    """(history, kept epoch, checkpoint) after two epochs."""
    model = new_model(FGOSimEnv(**bc.DEMO_ENV), seed=0, device="cpu")
    history, best = bc.train_bc(model, collected[0], epochs=2, batch_size=8, val_fraction=0, seed=0)
    path = tmp_path_factory.mktemp("bc") / "bc_init.zip"
    model.save(path)
    return history, best, path


def test_demos_are_legal_wins(collected):
    demos, results = collected
    n = len(demos.actions)
    assert n > 0 and sum(results.values()) == 2 and results["win"] == len(np.unique(demos.episodes))
    assert demos.obs.shape == (n, 338) and demos.obs.dtype == np.float32
    assert demos.masks.shape == (n, 56) and demos.masks.dtype == bool
    assert demos.masks[np.arange(n), demos.actions].all()
    assert demos.returns.shape == (n,) and demos.returns.dtype == np.float32
    # Replaying the recorded actions gives the same observations, a win in time and the rewards behind the returns
    env = FGOSimEnv(**bc.DEMO_ENV)
    for i in np.unique(demos.episodes):
        obs, info = env.reset(seed=1 + int(i))
        rows, rewards = np.flatnonzero(demos.episodes == i), []
        for row in rows:
            np.testing.assert_array_equal(demos.obs[row], obs)
            np.testing.assert_array_equal(demos.masks[row], info["action_mask"])
            obs, reward, _, _, info = env.step(demos.actions[row])
            rewards.append(reward)
        assert info["win"] and info["turn"] <= info["total_waves"] + 1
        expected = [sum(r * 0.99 ** k for k, r in enumerate(rewards[t:])) for t in range(len(rows))]
        np.testing.assert_allclose(demos.returns[rows], expected, rtol=1e-5)
        assert demos.returns[rows[-1]] == pytest.approx(rewards[-1]) and rewards[-1] > 18  # the win itself


def test_discounted_returns():
    assert bc.discounted_returns([1.0, 0.0, 2.0], gamma=0.5).tolist() == [1.5, 1.0, 2.0]
    assert bc.discounted_returns([]).shape == (0,)
    assert new_model(FGOSimEnv(), device="cpu").gamma == bc.GAMMA


def test_slow_wins_are_only_kept_on_request(runner):
    kw = dict(num_candidates=4, seed=0)
    strict, strict_results = bc.collect_demos(runner, 8, max_extra_turns=0, **kw)
    every, all_results = bc.collect_demos(runner, 8, keep_all_wins=True, **kw)
    assert strict_results["slow"] > 0 and all_results["slow"] == 0
    assert 0 < strict_results["win"] < all_results["win"]
    assert set(strict.episodes) < set(every.episodes)


def test_dataset_round_trip(collected, tmp_path):
    demos, _ = collected
    path = bc.save_demos(tmp_path / "new" / "demos", demos)
    assert path.name == "demos.npz"
    for before, after in zip(demos, bc.load_demos(path)):
        np.testing.assert_array_equal(before, after)
    masks = demos.masks.copy()
    masks[0, demos.actions[0]] = False
    broken = demos.returns.copy()
    broken[0] = np.nan
    for bad in (demos._replace(obs=demos.obs[:, :-1]), demos._replace(masks=masks),
                demos._replace(returns=demos.returns[:-1]), demos._replace(returns=broken)):
        with pytest.raises(ValueError):
            bc.load_demos(bc.save_demos(tmp_path / "bad", bad))


def _weights(model, part):
    """The weights of the actor ("policy_net", "action_net") or the critic ("value_net")."""
    return {k: v.clone() for k, v in model.policy.state_dict().items() if any(name in k for name in part)}


ACTOR, CRITIC = ("policy_net", "action_net"), ("value_net",)


def _same(a, b):
    return bool(a) and a.keys() == b.keys() and all(a[k].equal(b[k]) for k in a)


def test_dataset_without_returns_still_trains_the_policy(collected, tmp_path):
    old = bc.save_demos(tmp_path / "old", collected[0]._replace(returns=None))
    with np.load(old) as data:
        assert set(data.files) == {"obs", "masks", "actions", "episodes"}
    demos = bc.load_demos(old)
    assert demos.returns is None
    model = new_model(FGOSimEnv(**bc.DEMO_ENV), seed=0, device="cpu")
    actor, critic = _weights(model, ACTOR), _weights(model, CRITIC)
    history, best = bc.train_bc(model, demos, epochs=2, batch_size=8, val_fraction=0)
    assert history[-1].train_loss < history[0].train_loss and np.isnan(best.train_value_mse)
    assert _same(critic, _weights(model, CRITIC)) and not _same(actor, _weights(model, ACTOR))


def test_critic_learns_the_returns_without_disturbing_the_policy():
    n = 400
    rng = np.random.default_rng(0)
    obs = rng.random((n, 338), dtype=np.float32)
    returns = (40 + 30 * obs[:, 0] - 20 * obs[:, 1]).astype(np.float32)
    demos = bc.Demos(obs, np.ones((n, 56), dtype=bool), (obs[:, 2] * 4).astype(np.int64), np.arange(n) // 8, returns)
    models, runs = [], []
    for vf_coef in (0.01, 0.0):
        model = new_model(FGOSimEnv(**bc.DEMO_ENV), seed=0, device="cpu")
        before = _weights(model, CRITIC)
        runs.append(bc.train_bc(model, demos, epochs=12, batch_size=32, val_fraction=0.2, vf_coef=vf_coef))
        models.append(model)
        assert _same(before, _weights(model, CRITIC)) == (vf_coef == 0)
    (history, best), (plain, _) = runs
    assert all(np.isfinite(s).all() for s in history)
    assert history[0].val_value_mse > 1000  # it starts out near 0
    assert history[-1].val_value_mse < 0.6 * returns.var() and history[-1].train_value_mse < 0.4 * returns.var()
    # Actor and critic share no weights, so the policy comes out the same
    assert [s.val_loss for s in history] == pytest.approx([s.val_loss for s in plain], rel=1e-4)
    # The kept model predicts plain returns, not scaled ones
    values = models[0].policy.predict_values(torch.as_tensor(obs)).detach().numpy().ravel()
    assert values.mean() == pytest.approx(returns.mean(), abs=5)


def test_validation_battles_stay_whole_and_the_best_epoch_is_kept(collected):
    n = 60
    rng = np.random.default_rng(0)
    actions = rng.integers(56, size=n)  # nothing to learn but noise, so validation gets worse
    demos = bc.Demos(rng.random((n, 338), dtype=np.float32), np.ones((n, 56), dtype=bool), actions, np.arange(n) // 6)
    train_rows, val_rows = bc._split(demos, 0.2, np.random.default_rng(0))
    assert len(val_rows) == 12 and len(train_rows) == 48
    assert not set(demos.episodes[train_rows]) & set(demos.episodes[val_rows])

    model = new_model(FGOSimEnv(**bc.DEMO_ENV), seed=0, device="cpu")
    history, best = bc.train_bc(model, demos, epochs=15, batch_size=8, val_fraction=0.2)
    assert best.val_loss == min(s.val_loss for s in history) < history[-1].val_loss
    rerun, _ = bc.train_bc(model, demos, epochs=1, val_fraction=0.2)
    assert rerun[0].val_loss == pytest.approx(best.val_loss)  # the model has the weights of that epoch


def test_bc_training_and_checkpoint(collected, trained):
    history, best, path = trained
    assert len(history) == 3 and best == history[-1]
    assert history[0].train_loss > history[1].train_loss > history[2].train_loss
    assert history[0].train_value_mse > 10 * history[2].train_value_mse
    model = MaskablePPO.load(path, device="cpu")
    assert model.policy_kwargs["net_arch"] == dict(pi=[256, 256], vf=[256, 256])
    demos, _ = collected
    predicted, _ = model.predict(demos.obs, action_masks=demos.masks, deterministic=True)
    assert demos.masks[np.arange(len(predicted)), predicted].all()
    assert (predicted == demos.actions).mean() == pytest.approx(best.train_acc)
    values = model.policy.predict_values(torch.as_tensor(demos.obs)).detach().numpy().ravel()
    assert ((values - demos.returns) ** 2).mean() == pytest.approx(best.train_value_mse, rel=1e-3)


def test_checkpoint_exports_to_onnx(collected, trained, tmp_path):
    path = trained[2]
    assert export_model(path, tmp_path / "bc.onnx") == (338, 56)
    onnx, ppo = PolicyRunner(tmp_path / "bc.onnx"), PolicyRunner(path)
    for obs, mask in zip(collected[0].obs[:10], collected[0].masks):
        np.testing.assert_allclose(onnx.action_probs(obs, mask), ppo.action_probs(obs, mask), atol=1e-5)


def run_module(name, *args):
    return subprocess.run([sys.executable, "-m", name, *map(str, args)], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300)


def test_bc_command_line(collected, tmp_path):
    dataset = bc.save_demos(tmp_path / "demos", collected[0])
    run = run_module("laplace.bc_pretrain", "--load-dataset", dataset, "--epochs", 1, "--device", "cpu",
                     "--vf-coef", 0.02, "--save", tmp_path / "out" / "bc_v1.5")
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "out" / "bc_v1.5.zip").exists()
    assert "Transitions" in run.stdout and "bc_v1.5.zip" in run.stdout
    assert "accuracy" in run.stdout and "Value       :" in run.stdout and "vf_coef=0.02" in run.stdout


@pytest.mark.parametrize("n_envs", [1, 2])  # the checkpoint was made with one
def test_train_resumes_from_checkpoint(trained, tmp_path, n_envs):
    run = run_module("laplace.train", "--resume", trained[2], "--timesteps", 256, "--n-envs", n_envs, "--lr", 1e-4,
                     "--ent-coef", 0.02, "--seed", 7, "--device", "cpu", "--save-dir", tmp_path, "--save-prefix", "resumed",
                     "--log-dir", tmp_path / "logs")
    assert run.returncode == 0, run.stderr
    assert "Resuming MaskablePPO" in run.stdout and str(trained[2]) in run.stdout
    model = MaskablePPO.load(tmp_path / "resumed_final.zip", device="cpu")
    assert model.num_timesteps == 512 * n_envs  # one rollout; counted from 0 again
    assert (model.n_envs, model.ent_coef, model.seed) == (n_envs, 0.02, 7)
    assert model.lr_schedule(1.0) == pytest.approx(1e-4) and model.lr_schedule(0.0) == pytest.approx(5e-5)


def test_train_resume_missing_checkpoint(tmp_path):
    run = run_module("laplace.train", "--resume", tmp_path / "nope.zip", "--save-dir", tmp_path)
    assert run.returncode != 0 and "no such checkpoint" in run.stderr
