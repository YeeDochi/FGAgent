"""Reference local HTTP JSON bridge server for FGA (Fate-Grand-Automata) harness integration.

Implements `docs/FGA_BRIDGE_API.md` (v1.0) using Python stdlib `http.server` + ONNX Runtime:
  - GET  /v1/health
  - POST /v1/decide

Usage:
    python bridge_server.py --host 127.0.0.1 --port 8765
    adb reverse tcp:8765 tcp:8765   # expose to Android device running FGA
"""
from __future__ import annotations

import argparse
import copy
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import numpy as np

from advisor import PolicyRunner, build_env_from_state_dict, resolve_default_model
from env.fgo_sim_env import FGOSimEnv
from simulator import TargetType as T

SCHEMA_VERSION = "1.0"


def _normalize_request(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Normalize FGA-friendly fields (e.g. crit_pct -> stars, missing hand) into advisor state dict."""
    warnings: list[str] = []
    data = copy.deepcopy(payload)

    if "hand" in data and isinstance(data["hand"], list):
        for c in data["hand"]:
            if "stars" not in c and "crit_pct" in c:
                c["stars"] = int(round(float(c["crit_pct"]) / 10.0))
    else:
        warnings.append("hand omitted; using default dealt hand")

    return data, warnings


def _encode_structured_action(env: FGOSimEnv, action: int, prob: float) -> dict[str, Any]:
    eng = env.eng
    if action < 27:
        s_idx = action // 9
        rem = action % 9
        sk_idx = rem // 3
        a_slot = rem % 3
        sk = eng.party[s_idx].skills[sk_idx]
        needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in sk.effects)
        return {
            "type": "servant_skill",
            "servant_idx": s_idx,
            "skill_idx": sk_idx,
            "ally_target_idx": a_slot if needs_ally else None,
            "raw_action": action,
            "confidence": round(prob, 4),
        }
    if action < 36:
        rem = action - 27
        sk_idx = rem // 3
        a_slot = rem % 3
        sk = eng.mystic_code.skills[sk_idx]
        needs_ally = any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in sk.effects)
        return {
            "type": "master_skill",
            "skill_idx": sk_idx,
            "ally_target_idx": a_slot if needs_ally else None,
            "raw_action": action,
            "confidence": round(prob, 4),
        }
    if action < 45:
        rem = action - 36
        return {
            "type": "order_change",
            "front_idx": rem // 3,
            "back_idx": rem % 3,
            "raw_action": action,
            "confidence": round(prob, 4),
        }
    if action < 48:
        return {
            "type": "set_target",
            "enemy_idx": action - 45,
            "raw_action": action,
            "confidence": round(prob, 4),
        }
    if action < 53:
        return {
            "kind": "card",
            "hand_idx": action - 48,
            "raw_action": action,
            "confidence": round(prob, 4),
        }
    return {
        "kind": "np",
        "servant_idx": action - 53,
        "raw_action": action,
        "confidence": round(prob, 4),
    }


def decide(payload: dict[str, Any], runner: PolicyRunner) -> dict[str, Any]:
    t0 = time.perf_counter()
    mode = payload.get("mode", "turn_plan")
    if mode not in ("turn_plan", "next_action"):
        raise ValueError(f"Unsupported mode: {mode}")
    cards_only = bool(payload.get("cards_only", False))

    norm_data, warnings = _normalize_request(payload)
    env = build_env_from_state_dict(norm_data)

    # Apply alive=False flags if provided by FGA
    for i, p in enumerate(norm_data.get("party", [])):
        if p.get("alive") is False and i < len(env.eng.party):
            env.eng.party[i].hp = 0
    for i, e in enumerate(norm_data.get("enemies", [])):
        if e.get("alive") is False and i < len(env.eng.enemies):
            env.eng.enemies[i].hp = 0

    actions: list[dict[str, Any]] = []
    card_chain: list[dict[str, Any]] = []
    start_turn = env.eng.turn
    guard = 0

    while env.eng.state == "ongoing" and env.eng.turn == start_turn and guard < 20:
        guard += 1
        obs = env._get_obs()
        mask = env.action_masks()
        if cards_only:
            card_mask = mask.copy()
            card_mask[:48] = False
            if card_mask.any():
                mask = card_mask

        probs = runner.action_probs(obs, mask)
        best = int(np.argmax(probs))
        prob = float(probs[best])
        structured = _encode_structured_action(env, best, prob)

        if best >= 48:
            if mode == "next_action":
                actions.append({"type": "select_card", **structured})
                break
            card_chain.append(structured)
            if len(card_chain) == 3:
                actions.append({"type": "card_chain", "cards": card_chain})
                break
        else:
            actions.append(structured)
            if mode == "next_action":
                break

        env.step(best)

    latency_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "schema_version": SCHEMA_VERSION,
        "battle_id": payload.get("battle_id", ""),
        "mode": mode,
        "actions": actions,
        "latency_ms": round(latency_ms, 3),
        "warnings": warnings,
    }


def make_handler(runner: PolicyRunner):
    class BridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path.rstrip("/") == "/v1/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "schema_version": SCHEMA_VERSION,
                        "backend": runner.backend,
                        "model": str(runner.model_path),
                        "obs_dim": 338,
                        "num_actions": 56,
                    },
                )
            else:
                self._send_json(404, {"error": "not_found", "detail": self.path})

        def do_POST(self) -> None:
            if self.path.rstrip("/") != "/v1/decide":
                self._send_json(404, {"error": "not_found", "detail": self.path})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"error": "invalid_json", "detail": str(exc)})
                return
            try:
                resp = decide(payload, runner)
                self._send_json(200, resp)
            except (KeyError, ValueError) as exc:
                self._send_json(422, {"error": "invalid_request", "detail": str(exc)})
            except Exception as exc:
                self._send_json(500, {"error": "internal_error", "detail": str(exc)})

        def log_message(self, fmt: str, *args) -> None:
            print(f"[Bridge] {self.address_string()} - {fmt % args}")

    return BridgeHandler


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGAgent HTTP Bridge Server for FGA harness")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", type=str, default=None, help="Path to .onnx or .zip model")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    model_path = resolve_default_model(args.model)
    runner = PolicyRunner(model_path)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(runner))
    print(f"[Bridge] Listening on http://{args.host}:{args.port} | backend={runner.backend} | model={model_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Bridge] Shutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
