"""Tests for Sheba Token v3 (9-token Attention, 384-dim input, 3 outputs: win_rate, strength, turns)."""
from __future__ import annotations

import numpy as np
import onnxruntime as ort
import torch

from sheba import deck_net as dn
from sheba import sheba_token as st


def test_sheba_token_encoder_and_onnx_parity(tmp_path):
    rng = np.random.default_rng(11)
    _, waves, rules = dn.sample_quest(rng, early=True)
    box = dn.sample_box(8, "atlas_na_train", rng, early=True)
    pool = dn.propose_decks(box, ["kaleidoscope_mlb", "black_grail"], waves, 10, rng, [])

    enc = st.ShebaTokenEncoder(waves, rules.get("field_traits", ())).encode_batch(pool[:6])
    assert enc.shape == (6, st.INPUT_DIM) == (6, 384)
    assert np.all(np.isfinite(enc))
    assert enc.min() >= 0.0 and enc.max() <= 1.0

    # Save tiny synthetic dataset, train, export ONNX, and verify exact PyTorch <-> ORT parity
    ds = tmp_path / "tiny.npz"
    np.savez_compressed(
        ds,
        tokens=np.repeat(enc, 4, axis=0),
        win_rate=rng.uniform(0, 1, size=24).astype(np.float32),
        strength=rng.uniform(0, 1, size=24).astype(np.float32),
        norm_turns=rng.uniform(0.1, 0.8, size=24).astype(np.float32),
        group=np.repeat(np.arange(4, dtype=np.int32), 6),
    )
    pt_path = tmp_path / "sheba.pt"
    onnx_path = tmp_path / "sheba.onnx"
    rep = st.train_sheba_token(ds, pt_path, onnx_path, epochs=3, verbose=False)
    assert rep["onnx_bytes"] < 1_500_000

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_out = sess.run(["preds"], {"tokens": enc})[0]
    assert ort_out.shape == (6, 3)
    assert ort_out.min() >= 0.0 and ort_out.max() <= 1.0

    model = st.ShebaTokenNet()
    model.load_state_dict(torch.load(pt_path, map_location="cpu", weights_only=True)["state_dict"])
    model.eval()
    with torch.inference_mode():
        pt_out = model(torch.from_numpy(enc)).numpy()
    assert float(np.max(np.abs(pt_out - ort_out))) < 1e-5
