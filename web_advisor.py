"""Local Web UI for the FGAgent Battle Advisor and the recorded battle trace viewer.

Python stdlib `http.server` plus one embedded HTML page; no extra dependencies.
  - GET  /                      Web UI (Korean / English)
  - GET  /api/meta              model info, sample state, mystic codes, enemy classes
  - GET  /api/servants?q=...    search the NA servant DB by name, nickname or collectionNo
  - GET  /api/servants/<spec>   HP / skills / deck of one servant
  - POST /api/recommend         turn plan with confidences and alternatives for a battle state
  - GET  /api/traces            list `bridge_server.py --record-dir` JSONL files
  - GET  /api/traces/<name>     recorded turns of one battle

Usage:
    python web_advisor.py --port 8766 --model models/fgo_sim_ppo_best.onnx --traces-dir traces
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict, recommend_turn, resolve_default_model
from bridge_server import _normalize_request, decide
from servant_lookup import ALIASES, SERVANT_INDEX, find_servant
from simulator import MYSTIC_CODES, TargetType as T
from simulator.formulas import CLASS_ATK_MOD

MAX_BODY_BYTES = 1_000_000
FRONT_SIZE = 3
NUM_ALTERNATIVES = 3


# --------------------------------------------------------------------------- servants


def _needs_ally(skill) -> bool:
    return any(ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY) for ef in skill.effects)


@lru_cache(maxsize=1024)
def servant_profile(spec: str | int) -> dict[str, Any]:
    """Static facts about one servant. Raises ValueError for an unknown spec."""
    s = find_servant(spec)
    return {
        "name": s.name,
        "class_name": s.class_name,
        "max_hp": s.max_hp,
        "deck": [c.value for c in s.deck],
        "np_card": s.noble_phantasm.card_type.value,
        "np_name": s.noble_phantasm.name,
        "skills": [{"name": sk.name, "cooldown": sk.cooldown, "needs_ally": _needs_ally(sk)} for sk in s.skills],
    }


def search_servants(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """`SERVANT_INDEX.search` plus nicknames (castoria, waver, ...). `spec` identifies the servant in a state."""
    hits = [dict(r, spec=str(r["id"])) for r in SERVANT_INDEX.search(query, limit=limit)]
    q = query.strip().lower()
    if len(q) < 2:
        return hits

    nicknamed = []
    seen = {h["name"] for h in hits}
    for alias in ALIASES:
        if not alias.startswith(q):
            continue
        try:
            profile = servant_profile(alias)
        except ValueError:  # nickname pointing at a name the DB does not have
            continue
        name = profile["name"]
        if name in seen:
            continue
        seen.add(name)
        rec = next((r for r in SERVANT_INDEX.search(name, limit=50) if r["name"] == name), None)
        hit = dict(rec, spec=str(rec["id"])) if rec else {
            "collection_no": None, "id": None, "name": name, "class_name": profile["class_name"], "rarity": None,
            "spec": alias,
        }
        nicknamed.append(dict(hit, nickname=alias))
    return (nicknamed + hits)[:limit]


# --------------------------------------------------------------------------- readable actions


def flatten_actions(response: dict[str, Any]) -> list[dict[str, Any]]:
    """Bridge response -> flat list of raw actions, with the 3 cards of a card chain as separate steps."""
    flat: list[dict[str, Any]] = []
    for act in response.get("actions") or []:
        flat.extend(act["cards"] if act.get("type") == "card_chain" else [act])
    return flat


class BattleNames:
    """Turns raw Discrete(56) actions into named steps, following Order Changes within the turn."""

    def __init__(self, request: dict[str, Any]) -> None:
        try:
            state, _ = _normalize_request(request)  # same fallbacks as the policy saw
        except (KeyError, ValueError, TypeError, AttributeError):
            state = request
        # The engine fills the front line from party + reserve in order.
        allies = [self._ally(p) for p in [*(state.get("party") or []), *(state.get("reserve") or [])]]
        self.front, self.back = allies[:FRONT_SIZE], allies[FRONT_SIZE:]
        self.enemies = [str(e.get("name") or e.get("class_name") or "?") for e in state.get("enemies") or []]
        self.hand = state.get("hand") or []
        self.mystic_code = MYSTIC_CODES.get(state.get("mystic_code", "combat_uniform"))
        self.swapped: set[int] = set()

    @staticmethod
    def _ally(p: dict[str, Any]) -> dict[str, Any]:
        spec = p.get("servant_id") or p.get("collection_no") or p.get("name") or "?"
        try:
            return servant_profile(spec)
        except (ValueError, TypeError, AttributeError):
            return {"name": str(spec), "skills": []}

    def summary(self) -> dict[str, list[str]]:
        return {
            "party": [a["name"] for a in self.front],
            "reserve": [a["name"] for a in self.back],
            "enemies": list(self.enemies),
        }

    @staticmethod
    def _name(allies: list[dict[str, Any]], idx: int) -> str:
        return allies[idx]["name"] if idx < len(allies) else f"#{idx + 1}"

    def view(self, raw: int, confidence: float) -> dict[str, Any]:
        out: dict[str, Any] = {"raw_action": raw, "confidence": round(float(confidence), 4)}
        if raw < 36:
            if raw < 27:
                slot, rem = divmod(raw, 9)
                skills = self.front[slot]["skills"] if slot < len(self.front) else []
                out.update(type="servant_skill", slot=slot, actor=self._name(self.front, slot))
            else:
                rem = raw - 27
                skills = [
                    {"name": sk.name, "needs_ally": _needs_ally(sk)}
                    for sk in (self.mystic_code.skills if self.mystic_code else ())
                ]
                out.update(type="master_skill", actor=None)
            sk_idx, ally = divmod(rem, 3)
            skill = skills[sk_idx] if sk_idx < len(skills) else {"name": "", "needs_ally": False}
            out.update(skill=sk_idx + 1, skill_name=skill["name"])
            out["target"] = self._name(self.front, ally) if skill["needs_ally"] else None
        elif raw < 45:
            front, back = divmod(raw - 36, 3)
            out.update(
                type="order_change", front=front, back=back,
                leaves=self._name(self.front, front), enters=self._name(self.back, back),
            )
        elif raw < 48:
            idx = raw - 45
            out.update(type="set_target", enemy=idx, target=self.enemies[idx] if idx < len(self.enemies) else f"#{idx + 1}")
        elif raw < 53:
            idx = raw - 48
            card = self.hand[idx] if idx < len(self.hand) else {}
            slot = card.get("servant_idx")
            swapped = slot in self.swapped
            out.update(
                type="card", hand=idx, slot=slot,
                actor=self._name(self.front, slot) if isinstance(slot, int) else None,
                # An Order Change replaces the slot's cards, so the entered color no longer applies.
                card=None if swapped else card.get("card"), card_replaced=swapped,
            )
        else:
            slot = raw - 53
            ally = self.front[slot] if slot < len(self.front) else {}
            out.update(type="np", slot=slot, actor=self._name(self.front, slot), card=ally.get("np_card"),
                       np_name=ally.get("np_name", ""))
        return out

    def apply(self, raw: int) -> None:
        if 36 <= raw < 45:
            f, b = divmod(raw - 36, 3)
            if f < len(self.front) and b < len(self.back):
                self.front[f], self.back[b] = self.back[b], self.front[f]
                self.swapped.add(f)


def describe_actions(request: dict[str, Any], response: dict[str, Any]) -> list[dict[str, Any]]:
    """Named steps for a bridge response to `request`."""
    names = BattleNames(request)
    steps = []
    for act in flatten_actions(response):
        raw = int(act["raw_action"])
        steps.append(names.view(raw, act.get("confidence", 0.0)))
        names.apply(raw)
    return steps


# --------------------------------------------------------------------------- recommendation


class _CardsOnlyRunner:
    """Restricts a policy to card / NP actions, like `cards_only` in the bridge."""

    def __init__(self, runner: PolicyRunner) -> None:
        self._runner = runner

    def action_probs(self, obs: np.ndarray, mask: np.ndarray) -> np.ndarray:
        cards = mask.copy()
        cards[:48] = False
        return self._runner.action_probs(obs, cards if cards.any() else mask)


def recommend(payload: dict[str, Any], runner: PolicyRunner) -> dict[str, Any]:
    """Full turn plan: the bridge decision, plus named steps with the runner-up actions of each step."""
    decision = decide(dict(payload, mode="turn_plan"), runner)

    # `decide` reports only the chosen actions; `recommend_turn` walks the same seeded state and ranks the others.
    state, _ = _normalize_request(payload)
    env = build_env_from_state_dict(state)
    for units, specs in ((env.eng.party, state["party"]), (env.eng.enemies, state["enemies"])):
        for unit, spec in zip(units, specs):
            if spec.get("alive") is False:
                unit.hp = 0
    ranker = _CardsOnlyRunner(runner) if payload.get("cards_only") else runner
    plan = recommend_turn(env, ranker, top_k=NUM_ALTERNATIVES + 1)

    names = BattleNames(payload)
    steps = []
    for item in plan:
        step = names.view(item["action"], item["prob"])
        step["alternatives"] = [names.view(alt["action"], alt["prob"]) for alt in item["alternatives"]]
        steps.append(step)
        names.apply(item["action"])

    return {
        "steps": steps,
        "decision": decision,
        "latency_ms": decision["latency_ms"],
        "warnings": decision["warnings"],
        "model": str(runner.model_path),
        "backend": runner.backend,
    }


# --------------------------------------------------------------------------- traces


def read_trace(path: str | Path) -> tuple[list[tuple[int, dict[str, Any]]], int]:
    """Read a JSONL trace -> ([(line number, entry)], number of unreadable lines).

    A line can be cut short while the bridge is still writing it, so bad lines are counted, not fatal.
    """
    entries, bad = [], 0
    with Path(path).open(encoding="utf-8-sig", errors="replace") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                entry = None
            if isinstance(entry, dict) and isinstance(entry.get("request"), dict):
                entries.append((line_no, entry))
            else:
                bad += 1
    return entries, bad


def list_traces(traces_dir: Path | None) -> list[dict[str, Any]]:
    """Trace files, most recently written first."""
    if traces_dir is None or not traces_dir.is_dir():
        return []
    out = []
    for p in traces_dir.glob("*.jsonl"):
        entries, bad = read_trace(p)
        stat = p.stat()
        out.append({"name": p.name, "turns": len(entries), "bad_lines": bad, "size": stat.st_size, "modified": stat.st_mtime})
    return sorted(out, key=lambda t: t["modified"], reverse=True)


def load_trace(traces_dir: Path | None, name: str) -> dict[str, Any] | None:
    """One trace with named steps per turn, or None. Only files the listing shows can be opened."""
    if traces_dir is None or not traces_dir.is_dir():
        return None
    path = next((p for p in traces_dir.glob("*.jsonl") if p.name == name), None)
    if path is None:
        return None
    entries, bad = read_trace(path)
    turns = []
    for line_no, entry in entries:
        request = entry["request"]
        response = entry["response"] if isinstance(entry.get("response"), dict) else {}
        try:
            steps = describe_actions(request, response)
            names = BattleNames(request).summary()
        except (KeyError, ValueError, TypeError, AttributeError):  # hand-edited or foreign record
            steps, names = [], {"party": [], "reserve": [], "enemies": []}
        turns.append({
            "line": line_no, "ts": entry.get("ts"), "model": entry.get("model"),
            "request": request, "response": response, "steps": steps, "names": names,
        })
    return {"name": name, "turns": turns, "bad_lines": bad}


# --------------------------------------------------------------------------- HTTP


class AdvisorServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would let a second server silently share the port.
    allow_reuse_address = os.name != "nt"


def make_handler(runner: PolicyRunner, traces_dir: Path | None):
    meta = {
        "model": str(runner.model_path),
        "backend": runner.backend,
        "servants_indexed": SERVANT_INDEX.count,
        "traces_dir": str(traces_dir) if traces_dir else None,
        "classes": list(CLASS_ATK_MOD),
        "mystic_codes": [
            {"key": k, "name": mc.name, "skills": [sk.name for sk in mc.skills]} for k, mc in MYSTIC_CODES.items()
        ],
        "sample": SAMPLE_STATE,
    }

    class AdvisorHandler(BaseHTTPRequestHandler):
        def _send(self, code: int, raw: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _send_json(self, code: int, body: dict[str, Any]) -> None:
            self._send(code, json.dumps(body, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _error(self, code: int, error: str, detail: Any) -> None:
            self._send_json(code, {"error": error, "detail": str(detail)})

        def do_GET(self) -> None:
            try:
                self._get()
            except ConnectionError:
                pass  # the browser went away
            except Exception as exc:
                self._error(500, "internal_error", exc)

        def _get(self) -> None:
            url = urlparse(self.path)
            route = url.path.rstrip("/") or "/"
            if route == "/":
                self._send(200, INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
            elif route == "/api/meta":
                self._send_json(200, meta)
            elif route == "/api/servants":
                qs = parse_qs(url.query)
                query = qs.get("q", [""])[0]
                try:
                    limit = int(qs.get("limit", ["20"])[0])
                except ValueError:
                    self._error(400, "invalid_request", "limit must be an integer")
                    return
                hits = search_servants(query, limit=max(1, min(limit, 500)))
                self._send_json(200, {"query": query, "count": len(hits), "servants": hits})
            elif route.startswith("/api/servants/"):
                try:
                    self._send_json(200, servant_profile(unquote(route.removeprefix("/api/servants/"))))
                except ValueError as exc:
                    self._error(404, "unknown_servant", exc)
            elif route == "/api/traces":
                self._send_json(200, {"traces_dir": meta["traces_dir"], "traces": list_traces(traces_dir)})
            elif route.startswith("/api/traces/"):
                name = unquote(route.removeprefix("/api/traces/"))
                trace = load_trace(traces_dir, name)
                if trace is None:
                    self._error(404, "trace_not_found", name)
                else:
                    self._send_json(200, trace)
            else:
                self._error(404, "not_found", self.path)

        def do_POST(self) -> None:
            try:
                self._post()
            except ConnectionError:
                pass
            except Exception as exc:
                self._error(500, "internal_error", exc)

        def _post(self) -> None:
            if urlparse(self.path).path.rstrip("/") != "/api/recommend":
                self._error(404, "not_found", self.path)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= MAX_BODY_BYTES:
                    self.close_connection = True
                    self._error(413, "too_large", f"Body must be at most {MAX_BODY_BYTES} bytes")
                    return
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Body must be a JSON object")
            except ValueError as exc:
                self._error(400, "invalid_json", exc)
                return
            try:
                result = recommend(payload, runner)
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                self._error(422, "invalid_request", exc)
                return
            self._send_json(200, result)

        def log_message(self, fmt: str, *args) -> None:
            print(f"[WebAdvisor] {self.address_string()} - {fmt % args}")

    return AdvisorHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8766,
    model_path: str | Path | None = None,
    traces_dir: str | Path | None = None,
) -> ThreadingHTTPServer:
    """Bind (but do not start) the server. Use port 0 for any free port, then `server.server_address[1]`."""
    runner = PolicyRunner(resolve_default_model(str(model_path) if model_path else None))
    decide(SAMPLE_STATE, runner)  # load the servant DB and warm up, so the first request is not slow
    return AdvisorServer((host, port), make_handler(runner, Path(traces_dir) if traces_dir else None))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGAgent Battle Advisor Web UI + trace viewer")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (0.0.0.0 for LAN/phone)")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--model", type=str, default=None, help="Path to .onnx or .zip model")
    parser.add_argument("--traces-dir", type=str, default=None, help="Directory written by bridge_server.py --record-dir")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        server = create_server(args.host, args.port, args.model, args.traces_dir)
    except (FileNotFoundError, OSError) as exc:
        sys.exit(f"[WebAdvisor] Cannot start: {exc}")
    print(f"[WebAdvisor] http://{args.host}:{server.server_address[1]} | traces={args.traces_dir or 'off'}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[WebAdvisor] Shutting down.")
    finally:
        server.server_close()


# --------------------------------------------------------------------------- page

INDEX_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FGAgent Battle Advisor</title>
<link rel="icon" href="data:,">
<style>
:root {
  color-scheme: light;
  --ground: #e6ecf4; --panel: #fbfcfe; --field: #fff; --ink: #14213d; --soft: #51607a; --line: #c3cedd;
  --action: #1c3a75; --on-action: #fff; --gold: #8a6212; --notice: #fdf3d9; --bad: #a8201a;
  --B: #bf2f28; --A: #1f5db8; --Q: #1d7a44; --unknown: #5b6780;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --ground: #131c30; --panel: #1c2842; --field: #141e34; --ink: #e8edf7; --soft: #a5b2cb; --line: #3a4a6b;
    --action: #a9c4f5; --on-action: #14213d; --gold: #e3bd6a; --notice: #3b3319; --bad: #ff9d94;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--ground); color: var(--ink);
  font: 15px/1.5 Pretendard, "Apple SD Gothic Neo", "Malgun Gothic", "Segoe UI", sans-serif;
  font-variant-numeric: tabular-nums; word-break: keep-all; overflow-wrap: anywhere;
}
h1, h2, h3, p, ol, ul { margin: 0; padding: 0; }
ol, ul { list-style: none; }
[hidden] { display: none !important; }
:focus-visible { outline: 3px solid var(--gold); outline-offset: 2px; }
button, input, select { font: inherit; color: inherit; }
button { cursor: pointer; }
input, select {
  width: 100%; min-width: 0; height: 36px; padding: 0 8px; border: 1px solid var(--line); border-radius: 4px; background: var(--field);
}
input[type=checkbox], input[type=radio] { width: 18px; height: 18px; margin: 0; accent-color: var(--action); flex: none; }
.btn { min-height: 40px; padding: 6px 14px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); }
.btn:hover { border-color: var(--soft); }
.btn.primary { background: var(--action); border-color: var(--action); color: var(--on-action); font-weight: 700; }
.btn:disabled { opacity: .6; cursor: progress; }
.link { padding: 4px 0; border: 0; background: none; color: var(--action); text-decoration: underline; text-underline-offset: 3px; }
.soft { color: var(--soft); font-size: 13px; }

header { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 24px; padding: 10px 24px; background: var(--panel); border-bottom: 1px solid var(--line); }
header h1 { font-size: 18px; letter-spacing: -.01em; }
[role=tablist] { display: flex; gap: 4px; }
[role=tab] { min-height: 40px; padding: 0 12px; border: 0; background: none; color: var(--soft); border-bottom: 3px solid transparent; }
[role=tab][aria-selected=true] { color: var(--ink); font-weight: 700; border-color: var(--gold); }
#model { margin-left: auto; }

main { max-width: 1440px; margin: 0 auto; padding: 20px 24px 48px; }
.split { display: grid; grid-template-columns: minmax(0, 1fr) 400px; gap: 24px; align-items: start; }
.board { display: grid; gap: 24px; }
.board > section > h2, .side h2, dialog h2 { font-size: 16px; margin-bottom: 8px; }
.toolbar { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; }
.three { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.unit { padding: 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; display: grid; gap: 8px; align-content: start; }
.unit.targeted { border-color: var(--gold); box-shadow: inset 0 3px 0 var(--gold); }
.unit.down { opacity: .65; }
.unit.empty { place-content: center; min-height: 80px; border-style: dashed; background: none; }
.fields { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 8px; }
.fields > label { grid-column: span 2; }
.fields > .w3 { grid-column: span 3; }
.fields > .w6 { grid-column: span 6; }
label > span { display: block; font-size: 12px; color: var(--soft); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.check { display: flex; align-items: center; gap: 8px; min-height: 32px; }
.check > span { display: inline; font-size: 14px; color: inherit; white-space: normal; }
.pick { display: flex; justify-content: space-between; align-items: center; gap: 8px; width: 100%; min-height: 40px; padding: 4px 10px; text-align: left; border: 1px solid var(--line); border-radius: 4px; background: var(--field); font-weight: 700; line-height: 1.3; }
.pick small { font-weight: 400; color: var(--soft); flex: none; }
.pick:hover { border-color: var(--soft); }
.situation { display: grid; grid-template-columns: repeat(auto-fit, minmax(92px, 1fr)); gap: 8px 12px; padding: 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; }
.situation .wide { grid-column: span 2; }

/* Command cards: the one loud element. The same card is used for the hand and for the recommended chain. */
.hand { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; }
.cmd { --c: var(--unknown); border-radius: 8px; background: var(--c); color: #fff; padding: 10px; display: grid; gap: 8px; align-content: start; box-shadow: inset 0 0 0 3px rgb(255 255 255 / .28); }
.cmd.B { --c: var(--B); } .cmd.A { --c: var(--A); } .cmd.Q { --c: var(--Q); }
.cmd strong { font-size: 19px; line-height: 1.2; }
.cmd label > span { color: #fff; }
.cmd input, .cmd select { background: var(--field); color: var(--ink); border-color: transparent; }
.cmd.np { box-shadow: inset 0 0 0 3px #f0c75e; }

.side { position: sticky; top: 16px; max-height: calc(100vh - 32px); overflow: auto; padding: 16px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; display: grid; gap: 14px; }
.side .primary { min-height: 48px; font-size: 16px; }
.notice { padding: 10px 12px; border-radius: 4px; background: var(--notice); font-size: 14px; }
.error { color: var(--bad); font-weight: 600; }
.steps { counter-reset: step; display: grid; }
.steps > li { counter-increment: step; position: relative; padding: 10px 0 10px 32px; border-top: 1px solid var(--line); }
.steps > li:first-child { border-top: 0; }
.steps > li::before { content: counter(step); position: absolute; left: 0; top: 10px; width: 22px; text-align: right; color: var(--soft); font-weight: 700; }
.what { font-weight: 700; line-height: 1.4; }
.conf { display: grid; grid-template-columns: 1fr 48px; align-items: center; gap: 8px; font-size: 13px; }
.conf > b { font-weight: 600; text-align: right; }
.track { height: 6px; border-radius: 3px; background: var(--line); overflow: hidden; }
.track > i { display: block; height: 100%; background: var(--action); }
details { font-size: 13px; }
summary { cursor: pointer; color: var(--soft); padding: 4px 0; }
.alts li { display: grid; grid-template-columns: 1fr 48px; gap: 8px; padding: 2px 0; }
.alts b { font-weight: 400; text-align: right; }
.chain { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.chain .cmd { padding: 8px; gap: 4px; font-size: 13px; line-height: 1.35; min-height: 104px; }
.chain .cmd strong { font-size: 16px; }
.chain > li { display: grid; gap: 6px; grid-template-rows: 1fr auto auto; }
.chain .conf { grid-template-columns: 1fr; gap: 2px; }
.chain .conf > b { text-align: left; }

.files { display: grid; gap: 4px; }
.files button { width: 100%; padding: 8px 12px; text-align: left; border: 1px solid transparent; border-radius: 4px; background: none; }
.files button:hover { background: var(--panel); }
.files button[aria-current=true] { background: var(--panel); border-color: var(--line); box-shadow: inset 3px 0 0 var(--gold); }
.files b { display: block; }
.traces { display: grid; grid-template-columns: 280px minmax(0, 1fr); gap: 24px; align-items: start; }
.turn { padding: 16px; margin-bottom: 16px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr); gap: 12px 24px; }
.turn > .head { grid-column: 1 / -1; display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 4px 16px; }
.turn h3 { font-size: 17px; }
.turn h4 { margin: 0 0 4px; font-size: 13px; color: var(--soft); }
.turn .recorded { display: grid; gap: 12px; align-content: start; }
.rows li { display: flex; justify-content: space-between; gap: 12px; padding: 2px 0; }
.rows li > :last-child { flex: none; color: var(--soft); }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chips li { padding: 2px 8px; border-radius: 4px; background: var(--unknown); color: #fff; font-size: 13px; }
.chips .B { background: var(--B); } .chips .A { background: var(--A); } .chips .Q { background: var(--Q); }
.blank { padding: 32px 0; max-width: 60ch; display: grid; gap: 8px; }
code { padding: 2px 6px; border-radius: 4px; background: var(--field); border: 1px solid var(--line); font-size: 13px; }

dialog { width: min(520px, calc(100vw - 24px)); max-height: min(640px, calc(100vh - 24px)); padding: 0; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); color: var(--ink); }
dialog::backdrop { background: rgb(12 20 38 / .5); }
dialog > div { padding: 16px; display: grid; gap: 12px; }
dialog h2 { margin: 0; }
dialog .bar { display: flex; justify-content: space-between; align-items: center; }
#hits { max-height: 420px; overflow: auto; }
#hits button { display: grid; grid-template-columns: 1fr auto; gap: 0 12px; width: 100%; padding: 8px; text-align: left; border: 0; border-top: 1px solid var(--line); background: none; }
#hits button:hover { background: var(--ground); }

@media (max-width: 1080px) {
  .split, .traces { grid-template-columns: minmax(0, 1fr); }
  .side { position: static; max-height: none; }
}
@media (max-width: 720px) {
  header { padding: 8px 16px; } main { padding: 16px 16px 40px; }
  header > select { margin-left: auto; }
  #model { order: 9; width: 100%; margin: 0; }
  input, select { height: 44px; font-size: 16px; }
  .three, .turn { grid-template-columns: minmax(0, 1fr); }
  .hand { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .situation { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .situation .wide { grid-column: 1 / -1; }
}
</style>
</head>
<body>
<header>
  <h1>FGAgent</h1>
  <div role="tablist">
    <button role="tab" id="tab-advisor" aria-controls="advisor" data-t="tabAdvisor"></button>
    <button role="tab" id="tab-traces" aria-controls="traces" data-t="tabTraces"></button>
  </div>
  <span id="model" class="soft"></span>
  <select id="lang" aria-label="언어 / Language" style="width:auto"><option value="ko">한국어</option><option value="en">English</option></select>
</header>
<main>
  <section id="advisor" role="tabpanel" aria-labelledby="tab-advisor" class="split">
    <div id="board" class="board"></div>
    <aside class="side">
      <button id="go" class="btn primary" data-t="recommend"></button>
      <label class="check"><input type="checkbox" id="cardsOnly"><span data-t="cardsOnly"></span></label>
      <div id="plan" aria-live="polite"></div>
    </aside>
  </section>
  <section id="traces" role="tabpanel" aria-labelledby="tab-traces" hidden></section>
</main>
<dialog id="picker" aria-labelledby="pickerTitle"><div>
  <div class="bar"><h2 id="pickerTitle" data-t="pickTitle"></h2><button class="btn" id="pickerClose" data-t="close"></button></div>
  <label><span data-t="pickHint"></span><input id="q" type="search" autocomplete="off"></label>
  <ul id="hits"></ul>
</div></dialog>

<script>
"use strict";
const TEXT = {
  ko: {
    tabAdvisor: "실시간 전황 추천", tabTraces: "실전 로그 뷰어", recommend: "AI 행동 추천", working: "계산 중…",
    cardsOnly: "스킬은 이미 썼어요 (카드 3장만 추천)", sample: "예시 전황 불러오기",
    situation: "전투 상황", wave: "웨이브", waves: "총 웨이브", turn: "턴", stars: "스타", mystic: "마술예장", masterCd: n => `마스터 S${n} 쿨`,
    enemies: "적", enemyName: "이름", cls: "클래스", hp: "현재 HP", maxHp: "최대 HP", charge: "차지", chargeMax: "최대 차지",
    breaks: "남은 브레이크 HP (쉼표로 구분)", target: "현재 타겟", addEnemy: "적 추가", remove: "빼기",
    front: "전열", reserve: "후열", np: "NP %", npLv: "보구 레벨", cd: n => `S${n} 쿨타임`, choose: "서번트 선택", change: "변경",
    hand: "커맨드 카드 5장", card: "카드", owner: "서번트", crit: "크리티컬", cardNo: n => `${n}번 카드`,
    pickTitle: "서번트 선택", pickHint: "영문 이름, 별명, 도감 번호로 검색 (예: castoria, 316)", close: "닫기",
    noHits: q => `'${q}'에 맞는 서번트가 없습니다. 영문 이름이나 도감 번호로 찾아보세요.`,
    planEmpty: "전황을 입력하고 'AI 행동 추천'을 누르면 이번 턴에 할 행동이 순서대로 나옵니다.",
    planTitle: "이번 턴 행동 순서", chainTitle: "커맨드 카드 순서", latency: ms => `계산 시간 ${ms} ms`,
    alts: n => `다른 선택지 ${n}개`, showAlts: "대안 모두 펼치기", hideAlts: "대안 모두 접기",
    stale: "전황이 바뀌었습니다. 다시 추천을 받으세요.",
    ocNote: "오더 체인지를 하면 그 자리의 카드가 바뀝니다. 교체한 뒤 실제 카드를 입력하고 '카드 3장만 추천'으로 다시 확인하세요.",
    needFront: "전열 3명을 모두 선택하세요.", needEnemy: "HP가 남은 적이 한 명 이상 있어야 합니다.", needAlive: "HP가 남은 전열 서번트가 한 명 이상 있어야 합니다.",
    failed: d => `추천을 계산하지 못했습니다. 입력값을 확인하세요. (${d})`, offline: "서버에 연결할 수 없습니다. web_advisor.py가 실행 중인지 확인하세요.",
    skill: (a, n, s) => `${a} S${n} ${s}`, master: (n, s) => `마스터 스킬 ${n} ${s}`, on: t => ` (대상: ${t})`,
    order: (o, i) => `오더 체인지: ${o} 빼고 ${i} 투입`, aim: (n, t) => `타겟 변경: ${n}번 적 ${t}`,
    npCard: "보구", replaced: "교체된 카드", cardStep: (a, c, n) => `${a} ${c} (${n}번 카드)`, npStep: (a, n) => `${a} 보구 ${n}`,
    warnings: "자동으로 보정한 값", defeated: "쓰러짐",
    traceNone: "아직 기록된 전투가 없습니다.", traceOff: "기록 폴더가 지정되지 않았습니다.",
    traceHow: "브리지 서버를 기록 모드로 실행한 다음, 같은 폴더를 지정해 이 화면을 다시 여세요.",
    refresh: "목록 새로고침", battles: "전투 기록", turnsN: n => `${n}턴`, pickTrace: "왼쪽 목록에서 전투를 선택하세요.",
    turnHead: (t, w, n) => `턴 ${t}, 웨이브 ${w}/${n}`, state: "기록된 전황", decision: "모델의 결정", openState: "이 전황으로 추천받기",
    badLines: n => `읽지 못한 줄 ${n}개를 건너뛰었습니다.`, handFilled: "기록에 카드 5장이 없어 임의의 카드로 채웠습니다. 실제 카드로 바꿔 주세요.",
    model: (m, n) => `${m}, 서번트 ${n}명`, noDecision: "기록된 행동이 없습니다.",
    classes: { saber: "세이버", archer: "아처", lancer: "랜서", rider: "라이더", caster: "캐스터", assassin: "어새신", berserker: "버서커", ruler: "룰러", avenger: "어벤저", shielder: "실더", alterEgo: "얼터에고", moonCancer: "문캔서", foreigner: "포리너", pretender: "프리텐더" },
  },
  en: {
    tabAdvisor: "Battle advisor", tabTraces: "Recorded battles", recommend: "Recommend this turn", working: "Working…",
    cardsOnly: "Skills already used (recommend 3 cards only)", sample: "Load sample battle",
    situation: "Battle", wave: "Wave", waves: "Total waves", turn: "Turn", stars: "Stars", mystic: "Mystic Code", masterCd: n => `Master S${n} CD`,
    enemies: "Enemies", enemyName: "Name", cls: "Class", hp: "HP", maxHp: "Max HP", charge: "Charge", chargeMax: "Max charge",
    breaks: "Break bars left, HP each (comma separated)", target: "Current target", addEnemy: "Add enemy", remove: "Remove",
    front: "Front line", reserve: "Reserve", np: "NP %", npLv: "NP level", cd: n => `S${n} CD`, choose: "Choose servant", change: "Change",
    hand: "Command cards", card: "Card", owner: "Servant", crit: "Critical", cardNo: n => `Card ${n}`,
    pickTitle: "Choose servant", pickHint: "Search by name, nickname or collection number (castoria, 316)", close: "Close",
    noHits: q => `No servant matches "${q}". Try the English name or collection number.`,
    planEmpty: "Enter the battle, then choose Recommend this turn to see what to do, in order.",
    planTitle: "This turn, in order", chainTitle: "Card order", latency: ms => `Computed in ${ms} ms`,
    alts: n => n === 1 ? "1 alternative" : `${n} alternatives`, showAlts: "Show all alternatives", hideAlts: "Hide all alternatives",
    stale: "The battle has changed. Ask for a new recommendation.",
    ocNote: "Order Change replaces that slot's cards. After swapping, enter the real cards and ask again with 3 cards only.",
    needFront: "Choose all three front-line servants.", needEnemy: "At least one enemy needs HP left.", needAlive: "At least one front-line servant needs HP left.",
    failed: d => `Could not compute a plan. Check the values you entered. (${d})`, offline: "Cannot reach the server. Check that web_advisor.py is running.",
    skill: (a, n, s) => `${a} S${n} ${s}`, master: (n, s) => `Master skill ${n} ${s}`, on: t => ` (on ${t})`,
    order: (o, i) => `Order Change: ${o} out, ${i} in`, aim: (n, t) => `Target enemy ${n}, ${t}`,
    npCard: "NP", replaced: "Replaced card", cardStep: (a, c, n) => `${a} ${c} (card ${n})`, npStep: (a, n) => `${a} NP ${n}`,
    warnings: "Values adjusted automatically", defeated: "Defeated",
    traceNone: "No battles recorded yet.", traceOff: "No trace folder is set.",
    traceHow: "Run the bridge server with recording on, then start this page with the same folder.",
    refresh: "Refresh list", battles: "Battles", turnsN: n => n === 1 ? "1 turn" : `${n} turns`, pickTrace: "Choose a battle from the list.",
    turnHead: (t, w, n) => `Turn ${t}, wave ${w}/${n}`, state: "Recorded battle", decision: "Model decision", openState: "Open in Battle advisor",
    badLines: n => `Skipped ${n} unreadable line(s).`, handFilled: "This record has no 5-card hand, so placeholder cards were filled in. Replace them with the real ones.",
    model: (m, n) => `${m}, ${n} servants`, noDecision: "No actions recorded.",
    classes: { alterEgo: "Alter Ego", moonCancer: "Moon Cancer" },
  },
};
const CARD = { B: "Buster", A: "Arts", Q: "Quick" };
const $ = id => document.getElementById(id);
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("fgagent." + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("fgagent." + k, JSON.stringify(v)); } catch {} },
};
let lang = store.get("lang") === "en" ? "en" : "ko";
let t = TEXT[lang], meta, S, plan = null, stale = false, note = null, traceView = { list: null, open: null };
const profiles = new Map();

/* Element builder. Text always goes through text nodes, so recorded names cannot inject markup. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(Infinity).filter(x => x != null && x !== false));
  return el;
}
async function api(path, body) {
  let res;
  try {
    res = await fetch(path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { throw new Error(t.offline); }
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.detail || data.error), { status: res.status });
  return data;
}
const className = c => t.classes[c] || (c ? c[0].toUpperCase() + c.slice(1) : "?");
const pct = p => (p * 100).toFixed(p < 0.1 ? 1 : 0) + "%";
const num = n => Number(n ?? 0).toLocaleString("en-US");
const int = (v, lo, hi, dflt) => { const n = Math.round(Number(v)); return v === "" || v == null || !Number.isFinite(n) ? dflt : Math.min(hi, Math.max(lo, n)); };

/* ---------- battle state ---------- */
async function profile(spec) {
  if (!profiles.has(spec)) {
    let p;
    try { p = await api("/api/servants/" + encodeURIComponent(spec)); }
    catch (e) { if (e.status !== 404) throw e; p = { name: spec, class_name: "", max_hp: 10000, skills: [], deck: [], missing: true }; }
    profiles.set(spec, p);
  }
  return profiles.get(spec);
}
const specOf = p => String(p.servant_id || p.collection_no || p.name || "mash");

/* Accepts the sample, a saved draft, or any recorded bridge request. */
async function setState(src) {
  const ally = async p => {
    const spec = specOf(p), info = await profile(spec);
    return { spec, hp: p.alive === false ? 0 : int(p.hp, 0, 9999999, info.max_hp), np: int(p.np, 0, 300, 0), np_level: int(p.np_level, 1, 5, 1), cooldowns: [0, 1, 2].map(i => int((p.cooldowns || [])[i], 0, 99, 0)) };
  };
  const pad = a => [0, 1, 2].map(i => a[i] || null);
  const all = await Promise.all([...(src.party || []), ...(src.reserve || [])].map(ally));
  const hand = Array.isArray(src.hand) && src.hand.length === 5 ? src.hand : null;
  S = {
    turn: int(src.turn, 1, 999, 1), wave: int(src.wave, 1, 9, 1), total_waves: int(src.total_waves, 1, 9, int(src.wave, 1, 9, 1)),
    stars: int(src.stars, 0, 50, 0), target_idx: int(src.target_idx, 0, 2, 0),
    mystic_code: src.mystic_code || "combat_uniform", master_cooldowns: [0, 1, 2].map(i => int((src.master_cooldowns || [])[i], 0, 99, 0)),
    party: pad(all.slice(0, 3)), reserve: pad(all.slice(3)),
    enemies: (src.enemies || []).slice(0, 3).map((e, i) => {
      const max = int(e.max_hp ?? e.hp, 1, 99999999, 100000);
      return { name: String(e.name || `Enemy ${i + 1}`), class_name: meta.classes.includes(e.class_name) ? e.class_name : "shielder", hp: e.alive === false ? 0 : int(e.hp, 0, 99999999, max), max_hp: max, atk: e.atk, np_aoe: e.np_aoe, charge: int(e.charge, 0, 9, 0), charge_max: int(e.charge_max, 1, 9, 3), break_bars: (e.break_bars || []).map(Number) };
    }),
    hand: (hand || ["B", "A", "Q", "B", "A"].map((card, i) => ({ card, servant_idx: i % 3 }))).map(c => ({
      servant_idx: int(c.servant_idx, 0, 2, 0), card: CARD[c.card] ? c.card : "B", stars: int(c.stars ?? (c.crit_pct ?? 0) / 10, 0, 10, 0),
    })),
  };
  note = hand ? null : "handFilled";
  plan = null; stale = false;
  store.set("state", toRequest());
  renderAdvisor();
}
function toRequest() {
  const unit = p => ({ [/^\d+$/.test(p.spec) ? "servant_id" : "name"]: /^\d+$/.test(p.spec) ? Number(p.spec) : p.spec, hp: p.hp, alive: p.hp > 0, np: p.np, np_level: p.np_level, cooldowns: p.cooldowns });
  return { ...S, total_waves: Math.max(S.wave, S.total_waves), party: S.party.filter(Boolean).map(unit), reserve: S.reserve.filter(Boolean).map(unit), enemies: S.enemies.map(e => ({ ...e, max_hp: Math.max(e.hp, e.max_hp), alive: e.hp > 0 })) };
}
function changed() {
  if (S.party.every(Boolean)) store.set("state", toRequest());
  if (plan && !stale) { stale = true; renderPlan(); }
}

/* ---------- advisor board ---------- */
function numField(label, obj, key, lo, hi, cls, after) {
  return h("label", { className: cls || "", title: label }, h("span", null, label), h("input", {
    type: "number", inputMode: "numeric", min: lo, max: hi, value: obj[key],
    onchange(ev) { obj[key] = int(ev.target.value, lo, hi, obj[key]); ev.target.value = obj[key]; changed(); after && after(); },
  }));
}
function choice(label, options, value, set, cls) {
  return h("label", { className: cls || "" }, h("span", null, label), h("select", { onchange(ev) { set(ev.target.value); changed(); } },
    options.map(([v, text]) => h("option", { value: v, selected: String(v) === String(value) }, text))));
}
const mark = (el, on, cls) => el.classList.toggle(cls, on);

function allyCard(list, i, isFront) {
  const p = list[i];
  const pick = () => openPicker(async spec => {
    const info = await profile(spec);
    list[i] = { spec, hp: info.max_hp, np: 0, np_level: 1, cooldowns: [0, 0, 0] };
    changed(); renderAdvisor();
  });
  if (!p) return h("div", { className: "unit empty" }, h("button", { className: "btn", onclick: pick }, t.choose));
  const info = profiles.get(p.spec);
  const box = h("div", { className: "unit" + (p.hp ? "" : " down") },
    h("button", { className: "pick", onclick: pick, "aria-label": `${info.name}, ${t.change}` }, h("span", null, info.name), h("small", null, className(info.class_name))),
    h("div", { className: "fields" },
      numField(t.hp, p, "hp", 0, 9999999, "", () => mark(box, !p.hp, "down")), numField(t.np, p, "np", 0, 300), numField(t.npLv, p, "np_level", 1, 5),
      [0, 1, 2].map(k => { const f = numField(t.cd(k + 1), p.cooldowns, k, 0, 99); f.title = info.skills[k] ? info.skills[k].name : ""; return f; })),
    !isFront && h("div", null, h("button", { className: "link", onclick() { list[i] = null; changed(); renderAdvisor(); } }, t.remove)));
  return box;
}
function enemyCard(e, i) {
  const box = h("div", { className: "unit" + (S.target_idx === i ? " targeted" : "") + (e.hp ? "" : " down") },
    h("div", { className: "fields" },
      h("label", { className: "w3" }, h("span", null, t.enemyName), h("input", { value: e.name, onchange(ev) { e.name = ev.target.value.trim() || `Enemy ${i + 1}`; ev.target.value = e.name; changed(); } })),
      choice(t.cls, meta.classes.map(c => [c, className(c)]), e.class_name, v => { e.class_name = v; }, "w3"),
      numField(t.hp, e, "hp", 0, 99999999, "w3", () => mark(box, !e.hp, "down")), numField(t.maxHp, e, "max_hp", 1, 99999999, "w3"),
      numField(t.charge, e, "charge", 0, 9, "w3"), numField(t.chargeMax, e, "charge_max", 1, 9, "w3"),
      h("label", { className: "w6" }, h("span", null, t.breaks), h("input", { value: e.break_bars.join(", "), inputMode: "numeric", onchange(ev) {
        e.break_bars = ev.target.value.split(/[\s,]+/).map(Number).filter(n => n > 0).map(Math.round); ev.target.value = e.break_bars.join(", "); changed();
      } }))),
    h("div", { className: "toolbar" },
      h("label", { className: "check" }, h("input", { type: "radio", name: "target", checked: S.target_idx === i, onchange() {
        S.target_idx = i; [...box.parentNode.children].forEach((el, k) => mark(el, k === i, "targeted")); changed();
      } }), h("span", null, t.target)),
      S.enemies.length > 1 && h("button", { className: "link", onclick() {
        S.enemies.splice(i, 1); S.target_idx = S.target_idx > i ? S.target_idx - 1 : Math.min(S.target_idx, S.enemies.length - 1); changed(); renderAdvisor();
      } }, t.remove)));
  return box;
}
function handCard(c, i) {
  const owners = S.party.map((p, k) => [k, p ? profiles.get(p.spec).name : `#${k + 1}`]);
  const title = h("strong", null, CARD[c.card]);
  const box = h("li", { className: "cmd " + c.card }, title,
    choice(t.cardNo(i + 1), Object.entries(CARD), c.card, v => { c.card = v; box.className = "cmd " + v; title.textContent = CARD[v]; }),
    choice(t.owner, owners, c.servant_idx, v => { c.servant_idx = Number(v); }),
    choice(t.crit, Array.from({ length: 11 }, (_, k) => [k, k * 10 + "%"]), c.stars, v => { c.stars = Number(v); }));
  return box;
}
function renderAdvisor() {
  const codes = meta.mystic_codes, code = codes.find(m => m.key === S.mystic_code);
  $("board").replaceChildren(
    h("section", null,
      h("div", { className: "toolbar", style: "justify-content:space-between;margin-bottom:8px" }, h("h2", { style: "font-size:16px" }, t.situation),
        h("button", { className: "btn", onclick: () => setState(meta.sample) }, t.sample)),
      note && h("p", { className: "notice", style: "margin-bottom:8px" }, t[note]),
      h("div", { className: "situation" },
        numField(t.wave, S, "wave", 1, 9), numField(t.waves, S, "total_waves", 1, 9), numField(t.turn, S, "turn", 1, 999), numField(t.stars, S, "stars", 0, 50),
        choice(t.mystic, codes.map(m => [m.key, m.name.replace("Mystic Code: ", "")]), S.mystic_code, v => { S.mystic_code = v; renderAdvisor(); }, "wide"),
        [0, 1, 2].map(k => { const f = numField(t.masterCd(k + 1), S.master_cooldowns, k, 0, 99); f.title = code ? code.skills[k] : ""; return f; }))),
    h("section", null, h("h2", null, t.enemies), h("div", { className: "three" }, S.enemies.map(enemyCard),
      S.enemies.length < 3 && h("div", { className: "unit empty" }, h("button", { className: "btn", onclick() {
        S.enemies.push({ name: `Enemy ${S.enemies.length + 1}`, class_name: "saber", hp: 50000, max_hp: 50000, charge: 0, charge_max: 3, break_bars: [] }); changed(); renderAdvisor();
      } }, t.addEnemy)))),
    h("section", null, h("h2", null, t.front), h("div", { className: "three" }, S.party.map((_, i) => allyCard(S.party, i, true)))),
    h("section", null, h("h2", null, t.hand), h("ol", { className: "hand" }, S.hand.map(handCard))),
    h("section", null, h("h2", null, t.reserve), h("div", { className: "three" }, S.reserve.map((_, i) => allyCard(S.reserve, i, false)))));
  renderPlan();
}

/* ---------- plan ---------- */
function actionText(a) {
  switch (a.type) {
    case "servant_skill": return t.skill(a.actor, a.skill, a.skill_name) + (a.target ? t.on(a.target) : "");
    case "master_skill": return t.master(a.skill, a.skill_name) + (a.target ? t.on(a.target) : "");
    case "order_change": return t.order(a.leaves, a.enters);
    case "set_target": return t.aim(a.enemy + 1, a.target);
    case "np": return t.npStep(a.actor, a.np_name);
    default: return t.cardStep(a.actor || "?", CARD[a.card] || t.replaced, a.hand + 1);
  }
}
const confidence = p => h("div", { className: "conf" }, h("div", { className: "track" }, h("i", { style: `width:${(p * 100).toFixed(1)}%` })), h("b", null, pct(p)));
const alternatives = a => a.alternatives && a.alternatives.length ? h("details", null, h("summary", null, t.alts(a.alternatives.length)),
  h("ul", { className: "alts" }, a.alternatives.map(x => h("li", null, h("span", null, actionText(x)), h("b", null, pct(x.confidence)))))) : null;
function stepsView(steps) {
  const isCard = a => a.type === "card" || a.type === "np";
  const acts = steps.filter(a => !isCard(a)), cards = steps.filter(isCard);
  return [
    acts.length > 0 && h("ol", { className: "steps" }, acts.map(a => h("li", null, h("p", { className: "what" }, actionText(a)), confidence(a.confidence), alternatives(a)))),
    cards.length > 0 && h("div", null, h("h3", { style: "font-size:14px;margin:8px 0" }, t.chainTitle), h("ol", { className: "chain" }, cards.map(a => h("li", null,
      h("div", { className: `cmd ${a.card || ""} ${a.type === "np" ? "np" : ""}` }, h("strong", null, a.type === "np" ? t.npCard : CARD[a.card] || t.replaced),
        h("span", null, a.actor || "?"), h("span", null, a.type === "np" ? a.np_name : t.cardNo(a.hand + 1))),
      confidence(a.confidence), alternatives(a))))),
  ];
}
const warningsView = list => list && list.length ? h("div", { className: "notice" }, h("b", null, t.warnings), h("ul", null, list.map(w => h("li", null, w)))) : null;
function renderPlan() {
  const box = $("plan");
  if (!plan) { box.replaceChildren(h("p", { className: "soft" }, t.planEmpty)); return; }
  if (plan.error) { box.replaceChildren(h("p", { className: "error" }, plan.error())); return; }
  const toggle = h("button", { className: "link", onclick() {
    const open = toggle.textContent === t.showAlts;
    box.querySelectorAll("details").forEach(d => { d.open = open; });
    toggle.textContent = open ? t.hideAlts : t.showAlts;
  } }, t.showAlts);
  box.replaceChildren(...[
    stale && h("p", { className: "notice", style: "margin-bottom:12px" }, t.stale),
    h("div", { className: "toolbar", style: "justify-content:space-between" }, h("h2", { style: "margin:0" }, t.planTitle), h("span", { className: "soft" }, t.latency(plan.latency_ms.toFixed(1)))),
    toggle, ...stepsView(plan.steps),
    plan.steps.some(a => a.type === "order_change") && h("p", { className: "notice", style: "margin-top:12px" }, t.ocNote),
    warningsView(plan.warnings),
  ].filter(Boolean));
}
$("go").onclick = async () => {
  const problem = !S.party.every(Boolean) ? "needFront" : !S.party.some(p => p.hp) ? "needAlive" : !S.enemies.some(e => e.hp) ? "needEnemy" : null;
  if (problem) { plan = { error: () => t[problem] }; stale = false; renderPlan(); return; }
  const go = $("go"), asked = JSON.stringify(toRequest());
  go.disabled = true; go.textContent = t.working;
  try {
    plan = await api("/api/recommend", { ...toRequest(), cards_only: $("cardsOnly").checked });
    stale = asked !== JSON.stringify(toRequest());
  } catch (e) { plan = { error: () => e.status ? t.failed(e.message) : e.message }; stale = false; }
  go.disabled = false; go.textContent = t.recommend;
  renderPlan();
};
$("cardsOnly").onchange = changed;

/* ---------- servant picker ---------- */
let onPick = null, searchNo = 0, timer;
function openPicker(cb) { onPick = cb; $("q").value = ""; $("picker").showModal(); $("q").focus(); search(); }
async function search() {
  const no = ++searchNo, q = $("q").value.trim();
  let kids;
  try {
    const { servants } = await api("/api/servants?limit=" + (q ? 50 : 500) + "&q=" + encodeURIComponent(q));
    kids = servants.map(s => h("li", null, h("button", { onclick() { $("picker").close(); onPick(s.spec); } },
      h("b", null, s.name), h("span", { className: "soft" }, s.collection_no ? "No. " + s.collection_no : ""),
      h("span", { className: "soft" }, className(s.class_name) + (s.rarity ? " " + "★".repeat(s.rarity) : "") + (s.nickname ? `, "${s.nickname}"` : "")))));
    if (!kids.length) kids = [h("li", { className: "soft" }, t.noHits(q))];
  } catch (e) { kids = [h("li", { className: "error" }, e.message)]; }
  if (no === searchNo) $("hits").replaceChildren(...kids);
}
$("q").oninput = () => { clearTimeout(timer); timer = setTimeout(search, 120); };
$("q").onkeydown = async ev => {
  if (ev.key !== "Enter" || ev.isComposing) return;
  ev.preventDefault(); clearTimeout(timer); await search();
  const first = $("hits").querySelector("button"); if (first) first.click();
};
$("pickerClose").onclick = () => $("picker").close();
$("picker").onclick = ev => { if (ev.target === $("picker")) $("picker").close(); };

/* ---------- recorded battles ---------- */
async function loadTraces() {
  try { traceView.list = await api("/api/traces"); traceView.error = null; } catch (e) { traceView.error = e.message; }
  renderTraces();
}
async function openTrace(name) {
  try { traceView.open = await api("/api/traces/" + encodeURIComponent(name)); traceView.error = null; } catch (e) { traceView.error = e.message; }
  renderTraces();
}
function turnView(turn) {
  const r = turn.request, n = turn.names, ms = turn.response.latency_ms;
  const row = (name, hp, extra) => h("li", null, h("span", null, name), h("span", null, hp === 0 ? t.defeated : [hp == null ? null : "HP " + num(hp), extra].filter(Boolean).join(", ")));
  const units = (list, names, extra) => (list || []).map((u, i) => row(names[i] || u.name || "?", u.alive === false ? 0 : u.hp, extra(u)));
  return h("article", { className: "turn" },
    h("div", { className: "head" }, h("div", null, h("h3", null, t.turnHead(r.turn ?? "?", r.wave ?? "?", r.total_waves ?? r.wave ?? "?")),
      h("p", { className: "soft" }, [turn.ts ? new Date(turn.ts * 1000).toLocaleString(lang) : null, turn.model, ms == null ? null : t.latency(Number(ms).toFixed(1))].filter(Boolean).join(", "))),
      h("button", { className: "btn", async onclick() { await setState(r); location.hash = "advisor"; scrollTo(0, 0); } }, t.openState)),
    h("div", { className: "recorded" },
      h("div", null, h("h4", null, t.enemies), h("ul", { className: "rows" }, units(r.enemies, n.enemies, e => `${t.charge} ${e.charge ?? 0}/${e.charge_max ?? 3}`))),
      h("div", null, h("h4", null, t.front), h("ul", { className: "rows" }, units(r.party, n.party, p => `NP ${Math.round(p.np ?? 0)}%`))),
      Array.isArray(r.hand) && r.hand.length > 0 && h("div", null, h("h4", null, t.hand), h("ul", { className: "chips" }, r.hand.map(c =>
        h("li", { className: CARD[c.card] ? c.card : "" }, `${CARD[c.card] || "?"} ${n.party[c.servant_idx] || "?"}`))))),
    h("div", null, h("h4", null, t.decision), turn.steps.length ? stepsView(turn.steps).filter(Boolean) : h("p", { className: "soft" }, t.noDecision), warningsView(turn.response.warnings)));
}
function renderTraces() {
  const { list, open, error } = traceView, box = $("traces");
  if (error) { box.replaceChildren(h("div", { className: "blank" }, h("p", { className: "error" }, error), h("div", null, h("button", { className: "btn", onclick: loadTraces }, t.refresh)))); return; }
  if (!list) return;
  if (!list.traces.length) {
    const dir = list.traces_dir || "traces";
    box.replaceChildren(h("div", { className: "blank" }, h("h2", { style: "font-size:18px" }, list.traces_dir ? t.traceNone : t.traceOff), h("p", null, t.traceHow),
      h("p", null, h("code", null, `python bridge_server.py --record-dir ${dir}`)), h("p", null, h("code", null, `python web_advisor.py --traces-dir ${dir}`)),
      h("div", null, h("button", { className: "btn", onclick: loadTraces }, t.refresh))));
    return;
  }
  box.replaceChildren(h("div", { className: "traces" },
    h("nav", { "aria-label": t.battles }, h("div", { className: "toolbar", style: "justify-content:space-between" }, h("h2", { style: "font-size:16px" }, t.battles), h("button", { className: "link", onclick() { loadTraces(); if (open) openTrace(open.name); } }, t.refresh)),
      h("ul", { className: "files" }, list.traces.map(f => h("li", null, h("button", { "aria-current": String(!!open && open.name === f.name), onclick: () => openTrace(f.name) },
        h("b", null, f.name.replace(/\.jsonl$/, "")), h("span", { className: "soft" }, `${t.turnsN(f.turns)}, ${new Date(f.modified * 1000).toLocaleString(lang)}`)))))),
    h("div", null, !open ? h("p", { className: "blank soft" }, t.pickTrace) : [open.bad_lines > 0 && h("p", { className: "notice", style: "margin-bottom:12px" }, t.badLines(open.bad_lines)), open.turns.map(turnView)])));
}

/* ---------- shell ---------- */
function route() {
  const traces = location.hash === "#traces";
  for (const [id, on] of [["advisor", !traces], ["traces", traces]]) {
    $(id).hidden = !on;
    $("tab-" + id).setAttribute("aria-selected", on); $("tab-" + id).tabIndex = on ? 0 : -1;
  }
  if (traces) loadTraces();
}
for (const id of ["advisor", "traces"]) {
  $("tab-" + id).onclick = () => { location.hash = id; };
  $("tab-" + id).onkeydown = ev => { if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") { const other = id === "advisor" ? "traces" : "advisor"; location.hash = other; $("tab-" + other).focus(); } };
}
function applyLang() {
  t = TEXT[lang]; document.documentElement.lang = lang; $("lang").value = lang;
  document.querySelectorAll("[data-t]").forEach(el => { el.textContent = t[el.dataset.t]; });
  $("model").textContent = t.model(meta.model.split(/[\\/]/).pop(), meta.servants_indexed);
}
$("lang").onchange = ev => { lang = ev.target.value; store.set("lang", lang); applyLang(); renderAdvisor(); renderTraces(); };
addEventListener("hashchange", route);
(async () => {
  try {
    meta = await api("/api/meta");
    applyLang();
    const saved = store.get("state");
    try { await setState(saved || meta.sample); } catch (e) { if (!saved) throw e; await setState(meta.sample); }
    route();
  } catch (e) { $("board").replaceChildren(h("p", { className: "error" }, e.message)); }
})();
</script>
</body>
</html>"""


if __name__ == "__main__":
    main()
