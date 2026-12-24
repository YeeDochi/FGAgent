"""Behavioral cloning warm start: demonstrations, cloning, and handing the checkpoint to train.py and export_onnx.py."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from sb3_contrib import MaskablePPO

import bc_pretrain as bc
from advisor import PolicyRunner, resolve_default_model
from env.fgo_sim_env import FGOSimEnv
from export_onnx import export_model
from train import new_model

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
    # Replaying the recorded actions gives the same observations and a win in time
    env = FGOSimEnv(**bc.DEMO_ENV)
    for i in np.unique(demos.episodes):
        obs, info = env.reset(seed=1 + int(i))
        for row in np.flatnonzero(demos.episodes == i):
            np.testing.assert_array_equal(demos.obs[row], obs)
            np.testing.assert_array_equal(demos.masks[row], info["action_mask"])
            obs, _, _, _, info = env.step(demos.actions[row])
        assert info["win"] and info["turn"] <= info["total_waves"] + 1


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
    for bad in (demos._replace(obs=demos.obs[:, :-1]), demos._replace(masks=masks)):
        with pytest.raises(ValueError):
            bc.load_demos(bc.save_demos(tmp_path / "bad", bad))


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
    model = MaskablePPO.load(path, device="cpu")
    assert model.policy_kwargs["net_arch"] == dict(pi=[256, 256], vf=[256, 256])
    demos, _ = collected
    predicted, _ = model.predict(demos.obs, action_masks=demos.masks, deterministic=True)
    assert demos.masks[np.arange(len(predicted)), predicted].all()
    assert (predicted == demos.actions).mean() == pytest.approx(best.train_acc)


def test_checkpoint_exports_to_onnx(collected, trained, tmp_path):
    path = trained[2]
    assert export_model(path, tmp_path / "bc.onnx") == (338, 56)
    onnx, ppo = PolicyRunner(tmp_path / "bc.onnx"), PolicyRunner(path)
    for obs, mask in zip(collected[0].obs[:10], collected[0].masks):
        np.testing.assert_allclose(onnx.action_probs(obs, mask), ppo.action_probs(obs, mask), atol=1e-5)


def run_script(*args):
    return subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300)


def test_bc_command_line(collected, tmp_path):
    dataset = bc.save_demos(tmp_path / "demos", collected[0])
    run = run_script("bc_pretrain.py", "--load-dataset", dataset, "--epochs", 1, "--device", "cpu",
                     "--save", tmp_path / "out" / "bc_v1.5")
    assert run.returncode == 0, run.stderr
    assert (tmp_path / "out" / "bc_v1.5.zip").exists()
    assert "Transitions" in run.stdout and "bc_v1.5.zip" in run.stdout


@pytest.mark.parametrize("n_envs", [1, 2])  # the checkpoint was made with one
def test_train_resumes_from_checkpoint(trained, tmp_path, n_envs):
    run = run_script("train.py", "--resume", trained[2], "--timesteps", 256, "--n-envs", n_envs, "--lr", 1e-4,
                     "--ent-coef", 0.02, "--seed", 7, "--device", "cpu", "--save-dir", tmp_path, "--save-prefix", "resumed",
                     "--log-dir", tmp_path / "logs")
    assert run.returncode == 0, run.stderr
    assert "Resuming MaskablePPO" in run.stdout and str(trained[2]) in run.stdout
    model = MaskablePPO.load(tmp_path / "resumed_final.zip", device="cpu")
    assert model.num_timesteps == 512 * n_envs  # one rollout; counted from 0 again
    assert (model.n_envs, model.ent_coef, model.seed) == (n_envs, 0.02, 7)
    assert model.lr_schedule(1.0) == pytest.approx(1e-4) and model.lr_schedule(0.0) == pytest.approx(5e-5)


def test_train_resume_missing_checkpoint(tmp_path):
    run = run_script("train.py", "--resume", tmp_path / "nope.zip", "--save-dir", tmp_path)
    assert run.returncode != 0 and "no such checkpoint" in run.stderr
