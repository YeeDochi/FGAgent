"""Export a trained MaskablePPO policy to a lightweight (<1MB) ONNX model and verify inference."""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

import laplace.token_policy  # noqa: F401  (checkpoints name its class)


class MaskedPolicyONNX(nn.Module):
    """Actor-only wrapper: (obs[B, obs_dim], action_mask[B, n_actions]) -> masked_logits[B, n_actions]."""

    def __init__(self, policy) -> None:
        super().__init__()
        self.features_extractor = policy.features_extractor
        self.policy_net = policy.mlp_extractor.policy_net
        self.action_net = policy.action_net

    def forward(self, obs: torch.Tensor, action_mask: torch.Tensor) -> torch.Tensor:
        features = self.features_extractor(obs)
        latent_pi = self.policy_net(features)
        logits = self.action_net(latent_pi)
        # Mask invalid actions with a large negative constant
        neg_inf = torch.tensor(-1e9, dtype=logits.dtype, device=logits.device)
        return torch.where(action_mask > 0.5, logits, neg_inf)


def export_model(model_path: str | Path, onnx_path: str | Path, opset: int = 17) -> tuple[int, int]:
    from sb3_contrib import MaskablePPO

    model = MaskablePPO.load(
        str(model_path),
        device="cpu",
        custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
    )
    obs_dim = int(model.observation_space.shape[0])
    n_actions = int(model.action_space.n)

    wrapper = MaskedPolicyONNX(model.policy).eval()
    dummy_obs = torch.zeros((1, obs_dim), dtype=torch.float32)
    dummy_mask = torch.ones((1, n_actions), dtype=torch.float32)

    onnx_path = Path(onnx_path)
    onnx_path.parent.mkdir(parents=True, exist_ok=True)

    # Use legacy TorchScript exporter (dynamo=False) to emit a single self-contained .onnx file
    torch.onnx.export(
        wrapper,
        (dummy_obs, dummy_mask),
        str(onnx_path),
        export_params=True,
        opset_version=opset,
        do_constant_folding=True,
        input_names=["obs", "action_mask"],
        output_names=["masked_logits"],
        dynamic_axes={
            "obs": {0: "batch"},
            "action_mask": {0: "batch"},
            "masked_logits": {0: "batch"},
        },
        dynamo=False,
    )
    return obs_dim, n_actions


def verify_onnx(model_path: str | Path, onnx_path: str | Path, n_steps: int = 100, bench_runs: int = 1000) -> dict:
    import onnx
    import onnxruntime as ort
    from sb3_contrib import MaskablePPO

    from env.fgo_sim_env import OBS_DIM, FGOSimEnv

    onnx_model = onnx.load(str(onnx_path))
    onnx.checker.check_model(onnx_model)

    ppo = MaskablePPO.load(
        str(model_path),
        device="cpu",
        custom_objects={"learning_rate": 0.0, "lr_schedule": lambda _: 0.0, "clip_range": lambda _: 0.2},
    )
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    env = FGOSimEnv(enable_logging=False, pool_mode="atlas_unseen", rich_obs=ppo.observation_space.shape[0] > OBS_DIM)
    obs, _ = env.reset(seed=42)
    matches = 0
    tested = 0
    while tested < n_steps:
        mask = env.action_masks()
        pt_action, _ = ppo.predict(obs, action_masks=mask, deterministic=True)
        logits = sess.run(
            ["masked_logits"],
            {
                "obs": obs.astype(np.float32)[None, :],
                "action_mask": mask.astype(np.float32)[None, :],
            },
        )[0][0]
        ort_action = int(np.argmax(logits))
        if int(pt_action) == ort_action:
            matches += 1
        tested += 1
        obs, _, terminated, truncated, _ = env.step(ort_action)
        if terminated or truncated:
            obs, _ = env.reset(seed=42 + tested)

    # Latency benchmark (single-sample CPU inference)
    sample_obs = obs.astype(np.float32)[None, :]
    sample_mask = env.action_masks().astype(np.float32)[None, :]
    # Warmup
    for _ in range(50):
        sess.run(["masked_logits"], {"obs": sample_obs, "action_mask": sample_mask})

    times_ms = []
    for _ in range(bench_runs):
        t0 = time.perf_counter()
        sess.run(["masked_logits"], {"obs": sample_obs, "action_mask": sample_mask})
        times_ms.append((time.perf_counter() - t0) * 1000.0)

    size_kb = os.path.getsize(onnx_path) / 1024.0
    return {
        "size_kb": size_kb,
        "tested_steps": tested,
        "exact_matches": matches,
        "match_rate_pct": matches / max(1, tested) * 100.0,
        "avg_ms": float(np.mean(times_ms)),
        "p95_ms": float(np.percentile(times_ms, 95)),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Export MaskablePPO policy to lightweight ONNX")
    parser.add_argument("--model", type=str, default="models/fgo_sim_ppo_v9_best.zip", help="Input .zip model")
    parser.add_argument("--out", type=str, default="models/fgo_sim_ppo_v9_best.onnx", help="Output .onnx path")
    parser.add_argument("--opset", type=int, default=17, help="ONNX opset version")
    parser.add_argument("--verify-steps", type=int, default=100, help="Env steps for PyTorch vs ONNX match check")
    parser.add_argument("--bench-runs", type=int, default=1000, help="Inference runs for latency benchmark")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    obs_dim, n_actions = export_model(args.model, args.out, opset=args.opset)
    stats = verify_onnx(args.model, args.out, n_steps=args.verify_steps, bench_runs=args.bench_runs)
    print(f"\n[ONNX Export Complete] {args.model} -> {args.out}")
    print(f"  Shape        : obs({obs_dim}) + mask({n_actions}) -> masked_logits({n_actions})")
    print(f"  File Size    : {stats['size_kb']:.1f} KB ({stats['size_kb'] / 1024.0:.2f} MB)")
    print(f"  Action Match : {stats['exact_matches']}/{stats['tested_steps']} ({stats['match_rate_pct']:.1f}%) vs PyTorch")
    print(f"  CPU Latency  : avg {stats['avg_ms']:.4f} ms | p95 {stats['p95_ms']:.4f} ms ({args.bench_runs} runs)")


if __name__ == "__main__":
    main()
