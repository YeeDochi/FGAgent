"""Tests for Trismegistus v1 (212-dim obs, 28-action masked growth orchestrator) & ONNX parity."""
from __future__ import annotations

import numpy as np
import onnxruntime as ort
import pytest

from trismegistus import trismegistus as tm


def test_encoding_and_action_mask_invariants():
    rng = np.random.default_rng(7)
    for _ in range(50):
        st = tm.sample_synthetic_state(rng)
        obs, mask = tm.encode_growth_state(st)
        assert obs.shape == (tm.OBS_DIM,) == (212,)
        assert mask.shape == (tm.NUM_ACTIONS,) == (28,)
        assert np.all(np.isfinite(obs))
        assert obs.min() >= 0.0 and obs.max() <= 1.0
        assert mask.sum() >= 1.0
        act = tm.oracle_action(st, mask)
        assert mask[act] == 1.0
        decoded = tm.decode_action(act, st.candidates)
        assert decoded["action_id"] == act


def test_train_export_and_onnx_parity(tmp_path):
    pt_path = tmp_path / "tris.pt"
    onnx_path = tmp_path / "tris.onnx"
    rep = tm.train_trismegistus_v1(n_samples=1200, epochs=12, batch_size=64, seed=0, save_pt=pt_path, save_onnx=onnx_path)
    assert rep["val_acc"] > 0.55
    assert rep["legal_rate"] == 1.0
    assert onnx_path.exists() and onnx_path.stat().st_size < 400_000

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(99)
    for _ in range(20):
        st = tm.sample_synthetic_state(rng)
        obs, mask = tm.encode_growth_state(st)
        logits = sess.run(["masked_logits"], {"obs": obs[None, :], "action_mask": mask[None, :]})[0][0]
        act = int(np.argmax(logits))
        assert mask[act] == 1.0
