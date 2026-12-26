"""Reference local HTTP JSON bridge server for FGA (Fate-Grand-Automata) harness integration.

Implements `docs/FGA_BRIDGE_API.md` (v1.0) using Python stdlib `http.server` + ONNX Runtime:
  - GET  /v1/health
  - POST /v1/decide
  - POST /v1/recommend-support

Usage:
    python -m server.bridge_server --host 127.0.0.1 --port 8765
    adb reverse tcp:8765 tcp:8765   # expose to Android device running FGA
"""
from __future__ import annotations

import argparse
import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import numpy as np

from server.advisor import PolicyRunner, _party_member, build_env_from_state_dict, parse_buff, quest_enemy, resolve_default_model
from sheba.deck_builder import SUPPORT_SLOT, recommend_support
from env.fgo_sim_env import FGOSimEnv
from laplace.lookahead import MAX_HORIZON, plan_turn_with_lookahead
from laplace.rollout_search import plan_turn_to_the_end
from sheba.servant_lookup import SERVANT_INDEX
from simulator import CRAFT_ESSENCES, TargetType as T
from simulator.quests import STORY_QUESTS, load_quest

SCHEMA_VERSION = "1.0"
DEFAULT_ENEMY_HP = 100_000
DEFAULT_LOOKAHEAD_CANDIDATES = 12
DEFAULT_LOOKAHEAD_HORIZON = 2


def _normalize_buffs(section: str, idx: int, unit: dict[str, Any], warnings: list[str]) -> None:
    """Drop the buffs that the simulator cannot use, each with a warning."""
    where, raw = f"{section}[{idx}].buffs", unit.get("buffs")
    if raw is None:
        return
    if not isinstance(raw, list):
        warnings.append(f"{where} is not a list; ignored")
        raw = []
    changes_np = section != "enemies" and any(isinstance(b, dict) and b.get("type") == "NP_CHANGE" for b in raw)
    servant = _party_member(unit) if changes_np else None
    unit["buffs"] = []
    for k, b in enumerate(raw):
        if isinstance(b, dict) and b.get("passive"):  # known from the servant's data
            continue
        try:
            parse_buff(b, servant)
        except ValueError as exc:
            warnings.append(f"{where}[{k}] ignored: {exc}")
        else:
            unit["buffs"].append(b)


def _normalize_growth(where: str, p: dict[str, Any], warnings: list[str]) -> None:
    """Drop stats and skill levels that cannot be right; the servant then counts as fully raised."""
    levels = p.get("skill_levels")
    if levels is not None and not (isinstance(levels, list) and len(levels) == 3
                                   and all(type(lv) is int and 1 <= lv <= 10 for lv in levels)):
        del p["skill_levels"]
        warnings.append(f"{where}.skill_levels {levels!r} ignored")
    for key in ("max_hp", "atk"):
        if p.get(key) is not None and not (type(p[key]) in (int, float) and 0 < p[key] <= 1e6):
            warnings.append(f"{where}.{key} {p[key]!r} ignored")
            del p[key]


def _normalize_source(where: str, e: dict[str, Any], warnings: list[str]) -> None:
    """An enemy of a quest that is not the one on the screen would be worse than none."""
    if not e.get("source"):
        return
    try:
        if quest_enemy(e["source"]).class_name == e["class_name"]:
            return
        warnings.append(f"{where}.source {e['source']!r} has another class; ignored")
    except ValueError as exc:
        warnings.append(f"{where}.source ignored: {exc}")
    del e["source"]


def _normalize_request(payload: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Normalize FGA-friendly / noisy OCR fields into a valid advisor state dict."""
    from simulator.formulas import VALID_CLASSES

    warnings: list[str] = []
    data = copy.deepcopy(payload)

    if not data.get("party"):
        raise ValueError("party must contain at least 1 servant")
    if not data.get("enemies"):
        raise ValueError("enemies must contain at least 1 enemy")

    # Normalize party & reserve names/HP/NP
    for section in ("party", "reserve"):
        for idx, p in enumerate(data.get(section, [])):
            has_id = p.get("servant_id") is not None or p.get("collection_no") is not None
            name = str(p.get("name") or "").strip()
            if not has_id and (not name or name.lower() == "unknown"):
                p["name"] = "mash"
                warnings.append(f"{section}[{idx}].name unknown; fallback to 'mash'")
            if p.get("alive") is False:
                p["hp"] = 0
            elif "hp" in p and int(p["hp"]) <= 0:
                p["hp"] = 1
            if "np" in p:
                p["np"] = float(np.clip(float(p["np"]), 0.0, 300.0))
            for key in ("append2", "append5"):
                if p.get(key) is not None:
                    level = int(p[key])
                    p[key] = int(np.clip(level, 0, 10))
                    if p[key] != level:
                        warnings.append(f"{section}[{idx}].{key} {level} out of range; clamped to {p[key]}")
            ce = p.get("ce")
            if ce and (not isinstance(ce, str) or ce not in CRAFT_ESSENCES):
                p["ce"] = None
                warnings.append(f"{section}[{idx}].ce {ce!r} unknown; playing without a craft essence")
            _normalize_growth(f"{section}[{idx}]", p, warnings)
            _normalize_buffs(section, idx, p, warnings)

    # Normalize enemies (unknown class -> shielder neutral)
    living_enemies = []
    for idx, e in enumerate(data["enemies"]):
        cls = str(e.get("class_name") or "").strip()
        if cls not in VALID_CLASSES:
            e["class_name"] = "shielder"
            warnings.append(f"enemies[{idx}].class_name '{cls}' unsupported; fallback to 'shielder'")
        if e.get("name") is None:
            e["name"] = f"Enemy{idx}"
        if e.get("hp") is None:
            e["hp"] = e.get("max_hp") or DEFAULT_ENEMY_HP
            if e.get("alive") is not False:
                warnings.append(f"enemies[{idx}].hp omitted; assuming {e['hp']}")
        if e.get("alive") is False:
            e["hp"] = 0
        else:
            if "hp" in e and int(e["hp"]) <= 0:
                e["hp"] = 1
            living_enemies.append(idx)
        _normalize_buffs("enemies", idx, e, warnings)
        _normalize_source(f"enemies[{idx}]", e, warnings)

    # Upcoming waves arrive at full HP, so only max_hp matters (hp is accepted in its place)
    upcoming = data.get("remaining_waves") or []
    if not isinstance(upcoming, list) or not all(
        isinstance(wave, list) and wave and all(isinstance(e, dict) for e in wave) for wave in upcoming
    ):
        raise ValueError("remaining_waves must be a list of waves, each a list of at least 1 enemy")
    for w, wave in enumerate(upcoming):
        for idx, e in enumerate(wave):
            where = f"remaining_waves[{w}][{idx}]"
            cls = str(e.get("class_name") or "").strip()
            if cls not in VALID_CLASSES:
                e["class_name"] = "shielder"
                warnings.append(f"{where}.class_name '{cls}' unsupported; fallback to 'shielder'")
            e["name"] = str(e.get("name") or f"Enemy{idx}")
            hp = e.get("max_hp") or e.get("hp")
            e["max_hp"] = max(int(hp or DEFAULT_ENEMY_HP), 1)
            if not hp:
                warnings.append(f"{where}.max_hp omitted; assuming {e['max_hp']}")
            _normalize_source(where, e, warnings)

    field = data.get("field_traits")
    if field is not None and not (isinstance(field, list) and all(isinstance(t, str) for t in field)):
        del data["field_traits"]
        warnings.append(f"field_traits {field!r} ignored")

    # A quest that does not fit what is on the screen would be worse than none
    if quest := data.pop("quest", None):
        waves = load_quest(quest) if isinstance(quest, str) and quest in STORY_QUESTS else []
        wave = int(data.get("wave", 1)) - 1
        if not waves:
            warnings.append(f"quest {quest!r} unknown; ignored")
        elif not (0 <= wave < len(waves) and [e.class_name for e in waves[wave]] == [e["class_name"] for e in data["enemies"]]):
            warnings.append(f"quest {quest!r} has other enemies in wave {wave + 1}; ignored")
        else:
            data["quest"] = quest

    # Ensure target_idx points to a living enemy
    tgt = int(data.get("target_idx", 0))
    if living_enemies and tgt not in living_enemies:
        data["target_idx"] = living_enemies[0]
        warnings.append(f"target_idx {tgt} not living; retargeted to {living_enemies[0]}")

    # Clamp stars
    if "stars" in data:
        data["stars"] = int(np.clip(int(data["stars"]), 0, 50))

    # Normalize hand cards (crit_pct -> stars, unknown servant_idx / card fallback)
    living_front = [i for i, p in enumerate(data["party"]) if p.get("alive") is not False] or [0]
    if "hand" in data and isinstance(data["hand"], list) and len(data["hand"]) == 5:
        for idx, c in enumerate(data["hand"]):
            if "stars" not in c and "crit_pct" in c:
                c["stars"] = int(np.clip(round(float(c["crit_pct"]) / 10.0), 0, 10))
            s_idx = int(c.get("servant_idx", -1))
            if s_idx < 0 or s_idx >= len(data["party"]):
                c["servant_idx"] = living_front[0]
                warnings.append(f"hand[{idx}].servant_idx {s_idx} invalid; fallback to {living_front[0]}")
            card_str = str(c.get("card") or "").upper()
            if card_str not in ("B", "A", "Q"):
                c["card"] = "B"
                warnings.append(f"hand[{idx}].card '{card_str}' unknown; fallback to 'B'")
    else:
        data.pop("hand", None)
        warnings.append("hand omitted or incomplete; using default dealt hand")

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


def decide(
    payload: dict[str, Any],
    runner: PolicyRunner,
    *,
    lookahead: bool = False,
    lookahead_candidates: int = DEFAULT_LOOKAHEAD_CANDIDATES,
    lookahead_horizon: int = DEFAULT_LOOKAHEAD_HORIZON,
    to_the_end: bool = False,
) -> dict[str, Any]:
    """Answer a decide request. `lookahead` is the default for requests without a "lookahead" field of their own.

    `to_the_end` is how to look ahead: battles are played until they are over (rollout_search.py, stronger but takes
    seconds) instead of `lookahead_horizon` turns.
    """
    t0 = time.perf_counter()
    mode = payload.get("mode", "turn_plan")
    if mode not in ("turn_plan", "next_action"):
        raise ValueError(f"Unsupported mode: {mode}")
    cards_only = bool(payload.get("cards_only", False))
    if payload.get("lookahead") is not None:
        lookahead = payload["lookahead"]
        if not isinstance(lookahead, bool):
            raise ValueError("lookahead must be true or false")

    norm_data, warnings = _normalize_request(payload)
    env = build_env_from_state_dict(norm_data, runner.rich_obs)

    # Apply alive=False flags if provided by FGA
    for i, p in enumerate(norm_data.get("party", [])):
        if p.get("alive") is False and i < len(env.eng.party):
            env.eng.party[i].hp = 0
    for i, e in enumerate(norm_data.get("enemies", [])):
        if e.get("alive") is False and i < len(env.eng.enemies):
            env.eng.enemies[i].hp = 0

    # Actions the planner chose for this turn; without lookahead the policy picks them one by one
    plan: list[int] = []
    if lookahead:
        seed = abs(int(norm_data.get("seed", 0)))
        if to_the_end:
            plan = plan_turn_to_the_end(env, runner, seed=seed, cards_only=cards_only)
        else:
            plan = plan_turn_with_lookahead(env, runner, num_candidates=lookahead_candidates,
                                            horizon_turns=lookahead_horizon, seed=seed, cards_only=cards_only)

    actions: list[dict[str, Any]] = []
    card_chain: list[dict[str, Any]] = []
    start_turn = env.eng.turn
    guard = 0

    while env.eng.state == "ongoing" and env.eng.turn == start_turn and guard < max(20, len(plan)):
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
        if plan:
            planned = plan.pop(0)
            if mask[planned]:
                best = planned
            else:  # a skill effect went differently than planned; the policy finishes the turn
                plan = []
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
    response = {
        "schema_version": SCHEMA_VERSION,
        "battle_id": payload.get("battle_id", ""),
        "mode": mode,
        "actions": actions,
        "latency_ms": round(latency_ms, 3),
        "warnings": warnings,
    }
    if lookahead:
        response["lookahead_used"] = True
    return response


def recommend(payload: Any, runner: PolicyRunner) -> dict[str, Any]:
    """Answer a recommend-support request. Raises ValueError if it is invalid."""
    t0 = time.perf_counter()
    if not isinstance(payload, dict):
        raise ValueError("the request must be a JSON object")
    if not payload.get("my_servants"):
        raise ValueError("my_servants must contain at least 1 servant")
    options = {k: v for k, v in payload.items() if v is not None}
    use_lookahead = options.get("use_lookahead", False)
    if not isinstance(use_lookahead, bool):
        raise ValueError("use_lookahead must be true or false")
    # The slot belongs to the request, but it may also come with one of the servants
    servants, support_slot = options["my_servants"], options.get("support_slot")
    if isinstance(servants, list):
        given = [s["support_slot"] for s in servants if isinstance(s, dict) and s.get("support_slot") is not None]
        if support_slot is None and given:
            support_slot = given[0]
        servants = [{k: v for k, v in s.items() if k != "support_slot"} if isinstance(s, dict) else s for s in servants]
    warnings: list[str] = []
    rankings = recommend_support(
        servants,
        options.get("candidates"),
        options.get("quest_waves"),
        runner,
        n_eval=options.get("n_eval", 2),
        use_lookahead=use_lookahead,
        support_slot=SUPPORT_SLOT if support_slot is None else support_slot,
        warnings=warnings,
    )
    return {
        "recommended": rankings[0],
        "rankings": rankings,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "warnings": warnings,
    }


class BridgeContext:
    """Thread-safe holder for hot-reloadable policy runner, telemetry recorder, API key, and lookahead defaults."""

    def __init__(
        self,
        runner: PolicyRunner,
        record_dir: str | Path | None = None,
        api_key: str | None = None,
        lookahead: bool = False,
        lookahead_candidates: int = DEFAULT_LOOKAHEAD_CANDIDATES,
        lookahead_horizon: int = DEFAULT_LOOKAHEAD_HORIZON,
        to_the_end: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self.runner = runner
        self.record_dir = Path(record_dir) if record_dir else None
        if self.record_dir is not None:
            self.record_dir.mkdir(parents=True, exist_ok=True)
        self.api_key = api_key or None
        self.lookahead = lookahead
        self.lookahead_candidates = lookahead_candidates
        self.lookahead_horizon = lookahead_horizon
        self.to_the_end = to_the_end

    def decide(self, payload: dict[str, Any]) -> dict[str, Any]:
        return decide(
            payload,
            self.get_runner(),
            lookahead=self.lookahead,
            lookahead_candidates=self.lookahead_candidates,
            lookahead_horizon=self.lookahead_horizon,
            to_the_end=self.to_the_end,
        )

    def get_runner(self) -> PolicyRunner:
        with self._lock:
            return self.runner

    def reload_model(self, model_path: str | Path) -> PolicyRunner:
        new_runner = PolicyRunner(model_path)
        with self._lock:
            self.runner = new_runner
        return new_runner

    def record(self, payload: dict[str, Any], response: dict[str, Any]) -> None:
        if self.record_dir is None:
            return
        bid = str(payload.get("battle_id") or "default")
        safe_bid = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in bid)[:80] or "default"
        entry = {
            "ts": time.time(),
            "model": str(self.get_runner().model_path),
            "request": payload,
            "response": response,
        }
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._lock:
            with (self.record_dir / f"{safe_bid}.jsonl").open("a", encoding="utf-8") as f:
                f.write(line)


def make_handler(
    runner_or_ctx: PolicyRunner | BridgeContext,
    record_dir: str | Path | None = None,
    api_key: str | None = None,
):
    ctx = (
        runner_or_ctx
        if isinstance(runner_or_ctx, BridgeContext)
        else BridgeContext(runner_or_ctx, record_dir=record_dir, api_key=api_key)
    )

    class BridgeHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _check_auth(self) -> bool:
            if not ctx.api_key:
                return True
            hdr_key = self.headers.get("X-API-Key", "")
            auth = self.headers.get("Authorization", "")
            bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if hdr_key == ctx.api_key or bearer == ctx.api_key:
                return True
            self._send_json(401, {"error": "unauthorized", "detail": "Missing or invalid API key"})
            return False

        def _read_json(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"error": "invalid_json", "detail": str(exc)})
                return None

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path.rstrip("/")
            if route == "/v1/health":
                runner = ctx.get_runner()
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "schema_version": SCHEMA_VERSION,
                        "backend": runner.backend,
                        "model": str(runner.model_path),
                        "obs_dim": runner.obs_dim,
                        "num_actions": 56,
                        "servants_indexed": SERVANT_INDEX.count,
                        "recording": ctx.record_dir is not None,
                        "auth_enabled": ctx.api_key is not None,
                    },
                )
            elif route == "/v1/servants":
                if not self._check_auth():
                    return
                qs = parse_qs(parsed.query)
                q = qs.get("q", [""])[0]
                limit = int(qs.get("limit", ["15"])[0])
                results = SERVANT_INDEX.search(q, limit=max(1, min(limit, 50)))
                self._send_json(200, {"query": q, "count": len(results), "servants": results})
            else:
                self._send_json(404, {"error": "not_found", "detail": self.path})

        def do_POST(self) -> None:
            route = urlparse(self.path).path.rstrip("/")
            if not self._check_auth():
                return
            if route == "/v1/reload":
                payload = self._read_json()
                if payload is None:
                    return
                model_path = payload.get("model")
                if not model_path:
                    self._send_json(400, {"error": "invalid_request", "detail": "Missing 'model' path"})
                    return
                try:
                    runner = ctx.reload_model(model_path)
                    self._send_json(
                        200,
                        {
                            "status": "reloaded",
                            "backend": runner.backend,
                            "model": str(runner.model_path),
                        },
                    )
                except FileNotFoundError as exc:
                    self._send_json(404, {"error": "model_not_found", "detail": str(exc)})
                except Exception as exc:
                    self._send_json(500, {"error": "reload_failed", "detail": str(exc)})
                return

            if route == "/v1/recommend-support":
                payload = self._read_json()
                if payload is None:
                    return
                try:
                    self._send_json(200, recommend(payload, ctx.get_runner()))
                except ValueError as exc:
                    self._send_json(400, {"error": "invalid_request", "detail": str(exc)})
                except Exception as exc:
                    self._send_json(500, {"error": "internal_error", "detail": str(exc)})
                return

            if route != "/v1/decide":
                self._send_json(404, {"error": "not_found", "detail": self.path})
                return
            payload = self._read_json()
            if payload is None:
                return
            try:
                resp = ctx.decide(payload)
                ctx.record(payload, resp)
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
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (0.0.0.0 for LAN/phone)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", type=str, default=None, help="Path to .onnx or .zip model")
    parser.add_argument("--record-dir", type=str, default=None, help="Directory to record battle JSONL traces")
    parser.add_argument("--api-key", type=str, default=None, help="Optional API key for X-API-Key / Bearer auth")
    parser.add_argument("--lookahead", action="store_true",
                        help='Plan turns with simulator lookahead (a request can override it with "lookahead": true/false)')
    parser.add_argument("--lookahead-candidates", type=int, default=DEFAULT_LOOKAHEAD_CANDIDATES,
                        help="Different turns to score per decision")
    parser.add_argument("--lookahead-horizon", type=int, default=DEFAULT_LOOKAHEAD_HORIZON,
                        choices=range(1, MAX_HORIZON + 1), help="Turns each of them is played out")
    parser.add_argument("--to-the-end", action="store_true",
                        help="Lookahead plays battles to their end: stronger, but takes seconds per turn")
    args = parser.parse_args()
    if args.lookahead_candidates < 1:
        parser.error("--lookahead-candidates must be at least 1")
    return args


def main() -> None:
    args = parse_args()
    model_path = resolve_default_model(args.model)
    ctx = BridgeContext(
        PolicyRunner(model_path),
        record_dir=args.record_dir,
        api_key=args.api_key,
        lookahead=args.lookahead,
        lookahead_candidates=args.lookahead_candidates,
        lookahead_horizon=args.lookahead_horizon,
        to_the_end=args.to_the_end,
    )
    planner = "to the end" if args.to_the_end else f"{args.lookahead_candidates}x{args.lookahead_horizon}"
    server = ThreadingHTTPServer((args.host, args.port), make_handler(ctx))
    print(
        f"[Bridge] Listening on http://{args.host}:{args.port} | backend={ctx.runner.backend} | "
        f"model={model_path} | record_dir={args.record_dir or 'off'} | auth={'on' if args.api_key else 'off'} | "
        f"lookahead={planner if args.lookahead else f'off unless requested ({planner})'}"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Bridge] Shutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
