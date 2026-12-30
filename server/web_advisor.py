"""Local Web UI for the FGAgent Battle Advisor, the recorded battle trace viewer, the Deck Builder and the boss planner.

Python stdlib `http.server` plus one embedded HTML page; no extra dependencies.
  - GET  /                      Web UI (Korean / English)
  - GET  /api/meta              model info, sample state, mystic codes, enemy classes
  - GET  /api/servants?q=...    search the NA servant DB by name, nickname or collectionNo
  - GET  /api/servants/<spec>   HP / skills / deck of one servant
  - POST /api/recommend         turn plan with confidences and alternatives for a battle state
  - GET  /api/traces            list `bridge_server.py --record-dir` JSONL files
  - GET  /api/traces/<name>     recorded turns of one battle
  - GET  /api/random-roster     random servants with random growth (?size=12&seed=0), as deck_builder.py --roster JSON
  - POST /api/deck-search       the best 6-servant decks of a roster for a quest or custom waves
  - GET  /api/story-quests      the story bosses with their gimmicks
  - POST /api/orchestrate       fight a story boss now, or raise which servants first?

Rosters are those of orchestrator.load_account: a roster.json of the harness ("level", "append2", "ces", ...) or the
older format of deck_builder.py ("level_scale", "append2_level", "ce_pool", ...).

Usage:
    python -m server.web_advisor --port 8766 --model models/fgo_sim_ppo_v9_best.onnx --traces-dir traces
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from server.advisor import SAMPLE_STATE, PolicyRunner, build_env_from_state_dict, recommend_turn, resolve_default_model
from server.bridge_server import _normalize_request, decide
from sheba.deck_builder import (
    META_SUPPORTS, DeckEval, default_model as default_deck_model, random_roster_json, search_best_deck, to_harness_config,
)
from trismegistus.orchestrator import SAMPLE_ROSTER, default_model as default_plan_model, load_account, plan_quest_attempt
from sheba.servant_lookup import ALIASES, SERVANT_INDEX, find_servant
from simulator import CRAFT_ESSENCES, MYSTIC_CODES, Enemy, TargetType as T, load_quest
from simulator.formulas import CLASS_ATK_MOD
from simulator.models import append2_np
from simulator.quests import load_quest_rules
from simulator.story_quests import list_story_quests

MAX_BODY_BYTES = 1_000_000
FRONT_SIZE = 3
NUM_ALTERNATIVES = 3

# Quests the deck builder offers: every downloaded quest phase in data/
ROOT = Path(__file__).resolve().parent.parent
QUESTS = {p.stem.removeprefix("quest_"): p for p in sorted((ROOT / "data").glob("quest_*.json"))}
HARNESS_CONFIG_PATH = ROOT / "harness_config.json"
# Keep a search at a few seconds
DECK_BUDGET, MAX_DECK_BUDGET = 20, 40
DECK_EVAL_EPISODES, DECK_FINAL_EPISODES = 2, 6
MAX_ROSTER_SIZE = 500
PLAN_EVAL_EPISODES, MAX_PLAN_EVAL_EPISODES = 5, 20
MAX_FRIENDS = 12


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
    """Full turn plan: the bridge decision, plus named steps with the runner-up actions of each step.

    With "lookahead": true the turn comes from `plan_turn_with_lookahead`, and the confidences are what the policy alone
    thinks of it.
    """
    decision = decide(dict(payload, mode="turn_plan"), runner)

    # `decide` reports only the chosen actions; `recommend_turn` repeats them on the same seeded state and ranks the others.
    state, _ = _normalize_request(payload)
    env = build_env_from_state_dict(state, runner.rich_obs)
    for units, specs in ((env.eng.party, state["party"]), (env.eng.enemies, state["enemies"])):
        for unit, spec in zip(units, specs):
            if spec.get("alive") is False:
                unit.hp = 0
    ranker = _CardsOnlyRunner(runner) if payload.get("cards_only") else runner
    chosen = [act["raw_action"] for act in flatten_actions(decision)]
    plan = recommend_turn(env, ranker, top_k=NUM_ALTERNATIVES + 1, actions=chosen)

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
        "lookahead_used": decision.get("lookahead_used", False),
        "model": str(runner.model_path),
        "backend": runner.backend,
    }


# --------------------------------------------------------------------------- deck builder


def _whole(data: dict[str, Any], key: str, low: int, high: int, default: int | None = None) -> int:
    value = data.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{key} must be a whole number from {low} to {high}")
    return value


def parse_waves(data: Any) -> list[list[Enemy]]:
    """1 to 3 waves of 1 to 3 enemies: class_name and max_hp, optionally name, atk, charge_max, break_bars, np_aoe."""
    if not isinstance(data, list) or not 1 <= len(data) <= 3:
        raise ValueError("waves must be a list of 1 to 3 waves")
    waves = []
    for w, wave in enumerate(data, 1):
        if not isinstance(wave, list) or not 1 <= len(wave) <= 3:
            raise ValueError(f"wave {w} must have 1 to 3 enemies")
        enemies = []
        for i, e in enumerate(wave, 1):
            if not isinstance(e, dict):
                raise ValueError(f"wave {w}, enemy {i} must be an object")
            bars = e.get("break_bars", [])
            try:
                if e.get("class_name") not in CLASS_ATK_MOD:
                    raise ValueError(f"class_name must be one of {', '.join(CLASS_ATK_MOD)}")
                if not isinstance(bars, list) or len(bars) > 9:
                    raise ValueError("break_bars must be a list of at most 9 HP values")
                enemies.append(Enemy(
                    name=str(e.get("name") or f"Enemy {i}"), class_name=e["class_name"],
                    max_hp=_whole(e, "max_hp", 1, 99_999_999), atk=_whole(e, "atk", 0, 999_999, 10_000),
                    charge_max=_whole(e, "charge_max", 0, 9, 3), np_aoe=bool(e.get("np_aoe", False)),
                    break_bars=tuple(_whole({"break_bars": b}, "break_bars", 1, 99_999_999) for b in bars),
                ))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"wave {w}, enemy {i}: {exc}") from exc
        waves.append(enemies)
    return waves


def _roster_data(data: Any) -> dict[str, Any]:
    """The roster object of a request; load_account checks what is in it. Never a path, which load_account would open."""
    if not isinstance(data, dict):
        raise ValueError('"roster" must be an object with "servants" and "ces"')
    if isinstance(data.get("servants"), list) and len(data["servants"]) > MAX_ROSTER_SIZE:
        raise ValueError(f"the roster can hold at most {MAX_ROSTER_SIZE} servants")
    return data


def _harness_base() -> dict[str, Any] | None:
    """The config of the PC harness of before, if there is one: a copied deck keeps what else the app reads from it."""
    try:
        base = json.loads(HARNESS_CONFIG_PATH.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return base if isinstance(base, dict) else None


def _deck_view(rank: int, result: DeckEval, waves: list[list[Enemy]], base: dict[str, Any] | None) -> dict[str, Any]:
    deck = result.candidate
    members = [
        {"key": key, "name": s.name, "class_name": s.class_name, "np_level": s.np_level,
         "skill_levels": list(s.skill_levels), "append2_level": s.append2_level, "append5_level": s.append5_level, "ce": ce, "ce_name": CRAFT_ESSENCES[ce].name if ce else None}
        for key, s, ce in zip(deck.keys, deck.party, deck.ce_keys, strict=True)
    ]
    # Always written, or the lists of the previous party in `base` would be applied to this one
    config = to_harness_config(result, waves, base) | {
        "append2": [m["append2_level"] for m in members],
        "append5": [m["append5_level"] for m in members],
        "ces": [m["ce"] or "" for m in members],
    }
    return {
        "rank": rank,
        "party": [m["name"] for m in members],
        "frontline": members[:FRONT_SIZE],
        "reserve": members[FRONT_SIZE:],
        "win_rate": result.win_rate,
        "avg_turns": result.avg_turns if math.isfinite(result.avg_turns) else None,  # None without a win
        "avg_survivors": result.avg_survivors,
        "avg_progress": result.avg_progress,
        "score": result.score,
        "episodes": result.episodes,
        "harness_config": config,
    }


def deck_search(payload: dict[str, Any], runner: PolicyRunner) -> dict[str, Any]:
    """Top decks for {"roster": <roster>, "quest": key} or {..., "waves": [[enemy, ...], ...]}.

    Optional: "budget" (decks tried) and "seed". Raises ValueError for bad input.
    """
    quest = payload.get("quest")
    if (quest is None) == (payload.get("waves") is None):
        raise ValueError('give either "quest" or "waves"')
    rules: dict[str, Any] = {}
    if quest is None:
        waves = parse_waves(payload["waves"])
    elif isinstance(quest, str) and quest in QUESTS:
        waves, rules = load_quest(QUESTS[quest]), load_quest_rules(QUESTS[quest])
    else:
        raise ValueError(f"unknown quest {quest!r}, choose from {', '.join(QUESTS)}")
    budget = _whole(payload, "budget", 1, MAX_DECK_BUDGET, DECK_BUDGET)
    seed = _whole(payload, "seed", 0, 2**31, 0)
    account, ce_pool = load_account(_roster_data(payload.get("roster")))
    roster = [owned.entry for owned in account]

    start = time.perf_counter()
    results = search_best_deck(roster, ce_pool, waves, runner, budget=budget, eval_episodes=DECK_EVAL_EPISODES,
                               seed=seed, final_episodes=DECK_FINAL_EPISODES, **rules)
    base = _harness_base()
    return {
        "decks": [_deck_view(rank, r, waves, base) for rank, r in enumerate(results, 1)],
        "budget": budget,
        "elapsed_s": round(time.perf_counter() - start, 2),
        "model": str(runner.model_path),
        "keeps_harness_settings": base is not None,
    }


# --------------------------------------------------------------------------- story bosses


def story_quests() -> list[dict[str, Any]]:
    return [
        {"key": q.key, "title": q.title, "chapter": q.chapter, "gimmicks_summary": q.gimmicks_summary,
         "recommended_classes": list(q.recommended_classes), "disable_order_change": q.disable_order_change}
        for q in list_story_quests()
    ]


def orchestrate(payload: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    """`plan_quest_attempt` for {"quest": story quest key}, plus how it was computed.

    Optional: "roster" (without it, or with null, the sample account of a beginner), "friends" (names, or objects with a
    "name" and "ce", "np_level", ...), "win_threshold", "n_eval", "lookahead" and "seed". Raises ValueError for bad input.
    """
    quest = payload.get("quest")
    known = [q.key for q in list_story_quests()]
    if quest not in known:  # plan_quest_attempt would also open a file
        raise ValueError(f"unknown quest {quest!r}, choose from {', '.join(known)}")
    sample = payload.get("roster") is None
    roster = SAMPLE_ROSTER if sample else _roster_data(payload["roster"])
    friends = payload.get("friends") or []
    if not isinstance(friends, list) or len(friends) > MAX_FRIENDS:
        raise ValueError(f"friends must be a list of at most {MAX_FRIENDS} servants")
    threshold, lookahead = payload.get("win_threshold", 0.8), payload.get("lookahead", False)
    if type(threshold) not in (int, float):
        raise ValueError("win_threshold must be a number above 0 and at most 1")
    if not isinstance(lookahead, bool):
        raise ValueError("lookahead must be true or false")
    n_eval = _whole(payload, "n_eval", 1, MAX_PLAN_EVAL_EPISODES, PLAN_EVAL_EPISODES)
    seed = _whole(payload, "seed", 0, 2**31, 0)
    model = model or default_plan_model()

    start = time.perf_counter()
    result = plan_quest_attempt(roster, quest, model, threshold, n_eval, lookahead, seed, friends=friends)
    return result | {
        "win_threshold": threshold, "n_eval": n_eval, "lookahead": lookahead, "sample_roster": sample, "model": model,
        "elapsed_s": round(time.perf_counter() - start, 2),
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


def make_handler(
    runner: PolicyRunner, traces_dir: Path | None, deck_runner: PolicyRunner | None = None, plan_model: str | None = None,
):
    deck_runner = deck_runner or runner
    deck_lock = threading.Lock()  # a search keeps a core busy, so further ones wait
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
        "quests": [
            {"key": k, "name": k.replace("_", " ").title(),
             "waves": [[{"name": e.name, "class_name": e.class_name, "max_hp": e.max_hp, "break_bars": list(e.break_bars)}
                        for e in wave] for wave in load_quest(path)]}
            for k, path in QUESTS.items()
        ],
        "craft_essences": [
            {"key": k, "name": ce.name, "hp": ce.hp, "starting_np": ce.starting_np} for k, ce in CRAFT_ESSENCES.items()
        ],
        "append2_np": [append2_np(level) for level in range(11)],  # starting NP by level
        "meta_supports": [{"spec": s, **{k: servant_profile(s)[k] for k in ("name", "class_name")}} for s in META_SUPPORTS],
    }

    def run_deck_search(payload: dict[str, Any]) -> dict[str, Any]:
        with deck_lock:
            return deck_search(payload, deck_runner)

    def run_orchestrate(payload: dict[str, Any]) -> dict[str, Any]:
        with deck_lock:
            return orchestrate(payload, plan_model)

    post_routes = {
        "/api/recommend": lambda payload: recommend(payload, runner),
        "/api/deck-search": run_deck_search,
        "/api/orchestrate": run_orchestrate,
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
            elif route == "/api/random-roster":
                qs = parse_qs(url.query)
                try:
                    roster = random_roster_json(int(qs.get("size", ["12"])[0]), int(qs.get("seed", ["0"])[0]))
                except ValueError as exc:
                    self._error(400, "invalid_request", exc)
                    return
                self._send_json(200, roster)
            elif route == "/api/story-quests":
                quests = story_quests()
                self._send_json(200, {"count": len(quests), "quests": quests})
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
            action = post_routes.get(urlparse(self.path).path.rstrip("/"))
            if action is None:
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
                result = action(payload)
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
    # The deck builder and the boss planner have their own default models, but an explicit one is used for everything
    deck_runner = runner if model_path else PolicyRunner(default_deck_model())
    decide(SAMPLE_STATE, runner)  # load the servant DB and warm up, so the first request is not slow
    plan_model = str(runner.model_path) if model_path else None
    return AdvisorServer((host, port), make_handler(runner, Path(traces_dir) if traces_dir else None, deck_runner, plan_model))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FGAgent Battle Advisor Web UI + trace viewer + deck builder + boss planner")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Bind host (0.0.0.0 for LAN/phone)")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--model", type=str, default=None, help="Path to .onnx or .zip model (default: the usual ones of the advisor, the deck builder and the boss planner)")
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
button, input, select, textarea { font: inherit; color: inherit; }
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
.box { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 12px; }
.checks { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 0 16px; padding: 8px 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; }
.wave { display: grid; gap: 8px; margin-top: 12px; }
.wave h3 { font-size: 14px; }
.deck { display: grid; gap: 8px; padding: 14px 0; border-top: 1px solid var(--line); }
.deck h3 { font-size: 16px; }
.deck h4 { margin: 4px 0 0; font-size: 13px; color: var(--soft); }
.deck .members { display: grid; gap: 6px; }
.deck .members b { display: block; line-height: 1.35; }
.figures { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.figures dt { font-size: 12px; color: var(--soft); }
.figures dd { margin: 0; font-weight: 700; }
.bosses { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 8px; }
.boss { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 2px 10px; align-items: start; padding: 10px 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); cursor: pointer; }
.boss:hover { border-color: var(--soft); }
.boss:has(:checked) { border-color: var(--gold); box-shadow: inset 0 3px 0 var(--gold); }
.boss > span { display: grid; white-space: normal; font-size: 13px; }
.boss b { font-size: 15px; line-height: 1.35; color: var(--ink); }
.gimmick { margin-top: 12px; padding: 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 6px; display: grid; gap: 6px; }
.gimmick h3 { font-size: 15px; }
.json { width: 100%; min-height: 160px; margin-top: 4px; padding: 8px; border: 1px solid var(--line); border-radius: 4px; background: var(--field); font: 13px/1.5 Consolas, Menlo, monospace; resize: vertical; }
.verdict { padding: 14px 16px; border-radius: 6px; color: #fff; background: var(--A); }
.verdict.fight { background: var(--Q); }
.verdict strong { display: block; font-size: 22px; line-height: 1.25; }
.stack { display: grid; gap: 14px; }
.stack h3 { font-size: 15px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th { padding: 4px 6px; font-weight: 400; color: var(--soft); text-align: left; border-bottom: 1px solid var(--line); }
td { padding: 8px 6px; vertical-align: top; border-bottom: 1px solid var(--line); }
td b { display: block; }
th.n, td.n { text-align: right; }
td.n { white-space: nowrap; }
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
  [role=tablist] { order: 8; width: 100%; } [role=tab] { padding: 0 8px; font-size: 14px; }
  #model { order: 9; width: 100%; margin: 0; }
  input, select { height: 44px; font-size: 16px; } .json { font-size: 16px; }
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
    <button role="tab" id="tab-deck" aria-controls="deck" data-t="tabDeck"></button>
    <button role="tab" id="tab-boss" aria-controls="boss" data-t="tabBoss"></button>
  </div>
  <span id="model" class="soft"></span>
  <select id="lang" aria-label="언어 / Language" style="width:auto"><option value="ko">한국어</option><option value="en">English</option></select>
</header>
<main>
  <section id="advisor" role="tabpanel" aria-labelledby="tab-advisor" class="split">
    <div id="board" class="board"></div>
    <aside class="side">
      <button id="go" class="btn primary" data-t="recommend"></button>
      <label class="check"><input type="checkbox" id="lookahead" aria-describedby="lookaheadHint"><span data-t="lookahead"></span></label>
      <p id="lookaheadHint" class="soft" data-t="lookaheadHint"></p>
      <label class="check"><input type="checkbox" id="cardsOnly"><span data-t="cardsOnly"></span></label>
      <div id="plan" aria-live="polite"></div>
    </aside>
  </section>
  <section id="traces" role="tabpanel" aria-labelledby="tab-traces" hidden></section>
  <section id="deck" role="tabpanel" aria-labelledby="tab-deck" class="split" hidden>
    <div id="deckBoard" class="board"></div>
    <aside class="side">
      <button id="deckGo" class="btn primary" data-t="deckSearch"></button>
      <div id="deckResult" aria-live="polite"></div>
    </aside>
  </section>
  <section id="boss" role="tabpanel" aria-labelledby="tab-boss" class="split" hidden>
    <div id="bossBoard" class="board"></div>
    <aside class="side">
      <button id="bossGo" class="btn primary" data-t="bossRun"></button>
      <div id="bossResult" aria-live="polite"></div>
    </aside>
  </section>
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
    lookahead: "수읽기 모드 (Lookahead)", lookaheadHint: "다음 웨이브까지 모의 전투로 비교해 고릅니다. 다음 웨이브의 적을 입력할수록 정확합니다.", lookaheadUsed: "수읽기로 고른 순서입니다. 퍼센트는 정책 모델 단독의 확신도라 낮을 수 있습니다.",
    append2: "어펜드 2 (마력장전)", append5: "어펜드 5 (스킬 재장전)", locked: "미해금", ce: "개념예장",
    upcoming: "다음 웨이브", upcomingHint: (n, from) => `적 정보가 없는 웨이브가 ${n}개 있습니다 (웨이브 ${from}부터). 약한 적으로 가정하므로 입력해 두는 편이 좋습니다.`,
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
    tabDeck: "덱 편성 (Deck Builder)", deckSearch: "최적 6인 덱 탐색", searching: "모의 전투 중… (보통 2~6초)", quest: "목표 퀘스트", custom: "직접 입력 (1~3웨이브)",
    waveNo: n => `웨이브 ${n}`, addWave: "웨이브 추가", dropWave: "웨이브 빼기", chargeTurns: "차지 (0 = 보구 없음)", breakBars: "브레이크 HP (쉼표로 구분)", npAoe: "전체 공격 보구",
    box: n => `보유 서번트 ${n}기`, addServant: "서번트 추가", randomBox: "랜덤 12기 불러오기", replaceBox: "지금 입력한 서번트를 지우고 랜덤 12기로 바꿀까요?", clearBox: "모두 빼기", clearAsk: "입력한 서번트를 모두 뺄까요?",
    boxEmpty: "보유한 서번트를 추가하거나, 랜덤 12기로 먼저 시험해 보세요. 서로 다른 서번트가 6기 이상 필요합니다.", added: "추가됨",
    skillLv: n => `S${n} 레벨`, statPct: "스탯 % (만렙 = 100)", fouAtk: "포우 ATK", fouHp: "포우 HP",
    ces: (n, all) => `보유 예장 ${n}/${all}종`, allCes: "모두 선택", noCes: "모두 해제",
    deckEmpty: "퀘스트, 보유 서번트, 예장을 정하고 '최적 6인 덱 탐색'을 누르면 상위 3개 편성이 나옵니다.", needSix: "보유 서번트가 6기 이상 있어야 합니다.",
    deckStale: "입력이 바뀌었습니다. 다시 탐색하세요.", deckFailed: d => `덱을 찾지 못했습니다. 입력값을 확인하세요. (${d})`,
    rank: n => `${n}위 편성`, winRate: "승률", avgTurns: "평균 턴", score: "점수", noWin: "클리어 없음", noCe: "예장 없음",
    deckMeta: (r, n) => `후보 ${r.budget}덱, ${r.elapsed_s}초, 최종 평가 ${n}판씩, ${r.model.split(/[\\/]/).pop()}`, progress: p => `클리어하지 못했습니다. 적 HP를 평균 ${p} 깎았습니다.`,
    copyConfig: "battle.json 복사", copied: "복사했습니다", copyFailed: "복사하지 못했습니다. 아래 내용을 직접 복사하세요.",
    copyNote: keep => "폰의 Android/data/앱 이름/files/fgagent/battle.json으로 저장하면 앱이 스킬 선택지와 적 정보를 읽습니다." + (keep ? " 이 PC에 있는 harness_config.json의 다른 설정도 들어 있습니다." : "") + " 파티와 예장은 게임에서 직접 넣으세요.",
    tabBoss: "보스 모의전 & 육성 추천", bossRun: "모의전으로 판정하기", bossRunning: "모의전 진행 중…", bossPick: "스토리 보스", recommended: "추천 클래스", noOrderChange: "이 퀘스트에서는 오더 체인지를 쓸 수 없습니다.",
    account: "내 계정", useSample: "샘플 뉴비 계정으로 테스트", sampleHint: "Lv.40~60 서번트 8기와 예장 3장을 가진 초보 계정입니다. roster.json 없이 바로 시험할 수 있습니다.", useOwn: "내 roster.json 사용",
    rosterText: "roster.json 내용", openRoster: "roster.json 파일 열기", rosterRead: (n, c, at) => `서번트 ${n}기, 예장 ${c}장` + (at ? `, ${at} 기준` : ""), rosterNone: "roster.json 내용을 붙여넣거나 파일을 여세요. 서로 다른 서번트가 6기 이상 필요합니다.",
    rosterBad: d => `roster.json을 읽을 수 없습니다. JSON 형식을 확인하세요. (${d})`, rosterShape: "\"servants\" 목록이 없습니다.",
    friends: "프렌드 서포트", friendsHint: n => `고른 서포트 중 가장 잘 맞는 한 명이, 내 서번트보다 나을 때 전열에 들어갑니다 (최대 ${n}명 선택). 보구 1, 스킬 10/10/10, 예장 없음으로 가정합니다.`, addFriend: "다른 서번트 추가", friendsFull: n => `프렌드는 ${n}명까지 고를 수 있습니다.`,
    planSettings: "판정 기준", threshold: "목표 승률 %", evals: "모의전 횟수", bossLookahead: "수읽기 모드 (정확하지만 여러 배 느림)",
    bossEmpty: "보스와 계정을 고르고 '모의전으로 판정하기'를 누르면 지금 도전해도 되는지, 누구부터 키워야 하는지 알려 줍니다. 보통 10초 안팎, 수읽기 모드는 30초 이상 걸립니다.",
    bossStale: "입력이 바뀌었습니다. 다시 판정하세요.", bossFailed: d => `판정하지 못했습니다. 입력값을 확인하세요. (${d})`, fight: "지금 도전하세요", farm: "먼저 육성이 필요합니다", goal: "목표 승률", hpRemoved: "적 HP 제거",
    bestParty: "현재 최적 파티", friend: "프렌드", upgrades: "육성 우선순위", upgradesHint: "한 명만 육성했을 때의 예상이며, 효과가 큰 순서입니다.", noUpgrades: "한 명만 육성해서는 나아지지 않습니다. 새 서번트나 예장, 다른 프렌드 서포트가 필요합니다.",
    raise: "육성할 서번트", skillsTo: (a, b) => `스킬 ${a} → ${b}`, appendTo: (a, b) => `어펜드 2 Lv.${a} → ${b}`, upReason: p => p.reason, points: "%p",
    bossMeta: r => `${r.sample_roster ? "샘플 뉴비 계정" : "내 계정"}, 모의전 ${r.n_eval}판${r.lookahead ? " (수읽기)" : ""}, ${r.elapsed_s}초, ${r.model.split(/[\\/]/).pop()}`,
    model: (m, n) => `${m}, 서번트 ${n}명`, noDecision: "기록된 행동이 없습니다.",
    classes: { saber: "세이버", archer: "아처", lancer: "랜서", rider: "라이더", caster: "캐스터", assassin: "어새신", berserker: "버서커", ruler: "룰러", avenger: "어벤저", shielder: "실더", alterEgo: "얼터에고", moonCancer: "문캔서", foreigner: "포리너", pretender: "프리텐더" },
  },
  en: {
    tabAdvisor: "Battle advisor", tabTraces: "Recorded battles", recommend: "Recommend this turn", working: "Working…",
    lookahead: "Lookahead mode", lookaheadHint: "Compares turns by simulating the battle into the next waves. Works best when the enemies of those waves are entered.", lookaheadUsed: "Chosen by lookahead. The percentages are the confidence of the policy model alone, so they can be low.",
    append2: "Append 2 (starting NP)", append5: "Append 5 (skill reload)", locked: "Locked", ce: "Craft Essence",
    upcoming: "Upcoming waves", upcomingHint: (n, from) => `${n === 1 ? "1 wave has" : n + " waves have"} no enemies entered (from wave ${from}). Weak enemies are assumed, so it is better to enter them.`,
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
    tabDeck: "Deck builder", deckSearch: "Find the best 6-servant deck", searching: "Simulating battles… (usually 2 to 6 s)", quest: "Target quest", custom: "Custom (1 to 3 waves)",
    waveNo: n => `Wave ${n}`, addWave: "Add wave", dropWave: "Remove wave", chargeTurns: "Charge (0 = no NP)", breakBars: "Break bar HP (comma separated)", npAoe: "NP hits everyone",
    box: n => `Your servants (${n})`, addServant: "Add servants", randomBox: "Load 12 random servants", replaceBox: "Replace the servants you entered with 12 random ones?", clearBox: "Remove all", clearAsk: "Remove all the servants you entered?",
    boxEmpty: "Add the servants you own, or try it with 12 random ones first. You need at least 6 different servants.", added: "Added",
    skillLv: n => `S${n} level`, statPct: "Stats % (max level = 100)", fouAtk: "Fou ATK", fouHp: "Fou HP",
    ces: (n, all) => `Your Craft Essences (${n}/${all})`, allCes: "Select all", noCes: "Clear all",
    deckEmpty: "Set the quest, your servants and Craft Essences, then search to see the top 3 formations.", needSix: "You need at least 6 servants.",
    deckStale: "The input has changed. Search again.", deckFailed: d => `Could not find a deck. Check the values you entered. (${d})`,
    rank: n => `Formation #${n}`, winRate: "Win rate", avgTurns: "Avg. turns", score: "Score", noWin: "No clear", noCe: "No Craft Essence",
    deckMeta: (r, n) => `${r.budget} decks tried in ${r.elapsed_s} s, ${n} final battles each, ${r.model.split(/[\\/]/).pop()}`, progress: p => `Never cleared. Removed ${p} of the enemy HP on average.`,
    copyConfig: "Copy battle.json", copied: "Copied", copyFailed: "Could not copy. Copy the text below by hand.",
    copyNote: keep => "Save it on the phone as Android/data/<app>/files/fgagent/battle.json, and the app reads the choices of skills and the enemies from it." + (keep ? " It also has the other settings of the harness_config.json on this PC." : "") + " Set the party and its Craft Essences in the game yourself.",
    tabBoss: "Boss readiness & growth", bossRun: "Simulate the boss fight", bossRunning: "Simulating battles…", bossPick: "Story boss", recommended: "Recommended classes", noOrderChange: "Order Change cannot be used in this quest.",
    account: "Your account", useSample: "Try the sample beginner account", sampleHint: "A beginner with 8 servants of Lv. 40 to 60 and 3 Craft Essences. No roster.json needed.", useOwn: "Use my roster.json",
    rosterText: "Content of roster.json", openRoster: "Open roster.json", rosterRead: (n, c, at) => `${n} servants, ${c} Craft Essences` + (at ? `, as of ${at}` : ""), rosterNone: "Paste your roster.json or open the file. You need at least 6 different servants.",
    rosterBad: d => `Could not read roster.json. Check that it is valid JSON. (${d})`, rosterShape: 'There is no "servants" list.',
    friends: "Friend supports", friendsHint: n => `The one that fits best joins the front line if that beats your own servants (choose up to ${n}). Assumed: NP1, skills 10/10/10, no Craft Essence.`, addFriend: "Add another servant", friendsFull: n => `You can choose up to ${n} friends.`,
    planSettings: "Criteria", threshold: "Target win rate %", evals: "Simulated battles", bossLookahead: "Lookahead mode (more accurate, several times slower)",
    bossEmpty: "Choose a boss and an account, then simulate to see whether to fight now or whom to raise first. Usually takes about 10 s, with lookahead 30 s or more.",
    bossStale: "The input has changed. Simulate again.", bossFailed: d => `Could not simulate the fight. Check the values you entered. (${d})`, fight: "Ready to fight now", farm: "Raise your servants first", goal: "Target win rate", hpRemoved: "Enemy HP removed",
    bestParty: "Best party now", friend: "Friend", upgrades: "What to raise first", upgradesHint: "Expected result of raising only that servant, largest effect first.", noUpgrades: "Raising a single servant does not help. You need new servants or Craft Essences, or another friend support.",
    raise: "Servant", skillsTo: (a, b) => `Skills ${a} → ${b}`, appendTo: (a, b) => `Append 2 Lv. ${a} → ${b}`, points: " pts",
    upReason: p => [p.class_advantage && "Class advantage against the boss", p.grails && `needs ${p.grails} Holy Grail${p.grails === 1 ? "" : "s"} for Lv. ${p.to_level}`].filter(Boolean).join("; "),
    bossMeta: r => `${r.sample_roster ? "Sample account" : "Your account"}, ${r.n_eval} battles${r.lookahead ? " (lookahead)" : ""}, ${r.elapsed_s} s, ${r.model.split(/[\\/]/).pop()}`,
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

const ceOf = key => meta.craft_essences.find(c => c.key === key);
const ceOptions = () => [["", t.noCe], ...meta.craft_essences.map(c => [c.key, c.name])];
const levels = () => Array.from({ length: 11 }, (_, n) => [n, n ? "Lv. " + n : t.locked]);
/* HP and NP a servant enters the battle with. */
function startOf(p, info) {
  const ce = ceOf(p.ce) || { hp: 0, starting_np: 0 }, limit = p.np_level === 1 ? 100 : p.np_level < 5 ? 200 : 300;
  return { hp: info.max_hp + ce.hp, np: Math.min(meta.append2_np[p.append2] + ce.starting_np, limit) };
}
/* Enemies of a wave that has not started, from a draft or a recorded request. */
const waveOf = w => (Array.isArray(w) ? w : []).filter(Boolean).slice(0, 3).map(e => ({
  name: String(e.name || ""), class_name: meta.classes.includes(e.class_name) ? e.class_name : "saber", max_hp: int(e.max_hp ?? e.hp, 1, 99999999, 50000),
  charge_max: int(e.charge_max, 0, 9, 3), break_bars: (Array.isArray(e.break_bars) ? e.break_bars : []).map(Number).filter(n => n > 0).slice(0, 9), np_aoe: !!e.np_aoe,
}));

/* Accepts the sample, a saved draft, or any recorded bridge request. */
async function setState(src) {
  const ally = async p => {
    const spec = specOf(p), info = await profile(spec);
    const unit = { spec, np_level: int(p.np_level, 1, 5, 1), cooldowns: [0, 1, 2].map(i => int((p.cooldowns || [])[i], 0, 99, 0)),
      append2: int(p.append2, 0, 10, 0), append5: int(p.append5, 0, 10, 0), ce: ceOf(p.ce) ? p.ce : "" };
    const start = startOf(unit, info);  // for values the screen reader left out
    return { ...unit, hp: p.alive === false ? 0 : int(p.hp, 0, 9999999, start.hp), np: int(p.np, 0, 300, start.np) };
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
    remaining_waves: (Array.isArray(src.remaining_waves) ? src.remaining_waves : []).slice(0, 8).map(waveOf).filter(w => w.length),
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
  const unit = p => ({ [/^\d+$/.test(p.spec) ? "servant_id" : "name"]: /^\d+$/.test(p.spec) ? Number(p.spec) : p.spec, hp: p.hp, alive: p.hp > 0, np: p.np, np_level: p.np_level, cooldowns: p.cooldowns, append2: p.append2, append5: p.append5, ce: p.ce || null });
  return { ...S, total_waves: Math.max(S.wave + S.remaining_waves.length, S.total_waves), party: S.party.filter(Boolean).map(unit), reserve: S.reserve.filter(Boolean).map(unit), enemies: S.enemies.map(e => ({ ...e, max_hp: Math.max(e.hp, e.max_hp), alive: e.hp > 0 })) };
}
function changed() {
  if (S.party.every(Boolean)) store.set("state", toRequest());
  if (plan && !stale) { stale = true; renderPlan(); }
}

/* ---------- advisor board ---------- */
function numField(label, obj, key, lo, hi, cls, after, notify = changed) {
  return h("label", { className: cls || "", title: label }, h("span", null, label), h("input", {
    type: "number", inputMode: "numeric", min: lo, max: hi, value: obj[key],
    onchange(ev) { obj[key] = int(ev.target.value, lo, hi, obj[key]); ev.target.value = obj[key]; notify(); after && after(); },
  }));
}
function choice(label, options, value, set, cls, notify = changed) {
  return h("label", { className: cls || "" }, h("span", null, label), h("select", { onchange(ev) { set(ev.target.value); notify(); } },
    options.map(([v, text]) => h("option", { value: v, selected: String(v) === String(value) }, text))));
}
const mark = (el, on, cls) => el.classList.toggle(cls, on);

function allyCard(list, i, isFront) {
  const p = list[i];
  const pick = () => openPicker(async spec => {
    const info = await profile(spec);
    list[i] = { spec, hp: info.max_hp, np: 0, np_level: 1, cooldowns: [0, 0, 0], append2: 0, append5: 0, ce: "" };
    changed(); renderAdvisor();
  });
  if (!p) return h("div", { className: "unit empty" }, h("button", { className: "btn", onclick: pick }, t.choose));
  const info = profiles.get(p.spec);
  /* HP and NP fields that still show the starting values follow the new Append 2 or CE. */
  const equip = (key, value) => {
    const before = startOf(p, info); p[key] = value; const after = startOf(p, info);
    if (p.hp === before.hp) p.hp = after.hp;
    if (p.np === before.np && (S.turn === 1 || !isFront)) p.np = after.np;
    const [hp, np] = box.querySelectorAll("input"); hp.value = p.hp; np.value = p.np;
  };
  const box = h("div", { className: "unit" + (p.hp ? "" : " down") },
    h("button", { className: "pick", onclick: pick, "aria-label": `${info.name}, ${t.change}` }, h("span", null, info.name), h("small", null, className(info.class_name))),
    h("div", { className: "fields" },
      numField(t.hp, p, "hp", 0, 9999999, "", () => mark(box, !p.hp, "down")), numField(t.np, p, "np", 0, 300), numField(t.npLv, p, "np_level", 1, 5),
      [0, 1, 2].map(k => { const f = numField(t.cd(k + 1), p.cooldowns, k, 0, 99); f.title = info.skills[k] ? info.skills[k].name : ""; return f; }),
      choice(t.append2, levels(), p.append2, v => equip("append2", Number(v)), "w3"), choice(t.append5, levels(), p.append5, v => { p.append5 = Number(v); }, "w3"),
      choice(t.ce, ceOptions(), p.ce, v => equip("ce", v), "w6")),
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
/* The enemies of the waves after this one; lookahead plays into them. */
function upcomingView() {
  const list = S.remaining_waves, redraw = () => { changed(); renderAdvisor(); }, missing = S.total_waves - S.wave - list.length;
  return h("section", null, h("h2", null, t.upcoming),
    missing > 0 && h("p", { className: "soft" }, t.upcomingHint(missing, S.wave + list.length + 1)),
    list.map((wave, w) => h("div", { className: "wave" },
      h("div", { className: "toolbar" }, h("h3", null, t.waveNo(S.wave + w + 1)), h("button", { className: "link", onclick() { list.splice(w, 1); redraw(); } }, t.dropWave)),
      h("div", { className: "three" }, wave.map((e, i) => waveEnemy(wave, e, i, changed, renderAdvisor)),
        wave.length < 3 && h("div", { className: "unit empty" }, h("button", { className: "btn", onclick() { wave.push(newEnemy()); redraw(); } }, t.addEnemy))))),
    S.wave + list.length < 9 && h("button", { className: "btn", style: "margin-top:12px", onclick() {
      list.push([newEnemy()]); S.total_waves = Math.max(S.total_waves, S.wave + list.length); redraw();
    } }, t.addWave));
}
function renderAdvisor() {
  const codes = meta.mystic_codes, code = codes.find(m => m.key === S.mystic_code), wave = S.wave;
  $("board").replaceChildren(
    h("section", null,
      h("div", { className: "toolbar", style: "justify-content:space-between;margin-bottom:8px" }, h("h2", { style: "font-size:16px" }, t.situation),
        h("button", { className: "btn", onclick: () => setState(meta.sample) }, t.sample)),
      note && h("p", { className: "notice", style: "margin-bottom:8px" }, t[note]),
      h("div", { className: "situation" },
        numField(t.wave, S, "wave", 1, 9, "", () => { S.remaining_waves.splice(0, Math.max(S.wave - wave, 0)); S.total_waves = Math.max(S.total_waves, S.wave + S.remaining_waves.length); changed(); renderAdvisor(); }),
        numField(t.waves, S, "total_waves", 1, 9, "", () => { S.total_waves = Math.max(S.total_waves, S.wave + S.remaining_waves.length); changed(); renderAdvisor(); }), numField(t.turn, S, "turn", 1, 999), numField(t.stars, S, "stars", 0, 50),
        choice(t.mystic, codes.map(m => [m.key, m.name.replace("Mystic Code: ", "")]), S.mystic_code, v => { S.mystic_code = v; renderAdvisor(); }, "wide"),
        [0, 1, 2].map(k => { const f = numField(t.masterCd(k + 1), S.master_cooldowns, k, 0, 99); f.title = code ? code.skills[k] : ""; return f; }))),
    h("section", null, h("h2", null, t.enemies), h("div", { className: "three" }, S.enemies.map(enemyCard),
      S.enemies.length < 3 && h("div", { className: "unit empty" }, h("button", { className: "btn", onclick() {
        S.enemies.push({ name: `Enemy ${S.enemies.length + 1}`, class_name: "saber", hp: 50000, max_hp: 50000, charge: 0, charge_max: 3, break_bars: [] }); changed(); renderAdvisor();
      } }, t.addEnemy)))),
    h("section", null, h("h2", null, t.front), h("div", { className: "three" }, S.party.map((_, i) => allyCard(S.party, i, true)))),
    h("section", null, h("h2", null, t.hand), h("ol", { className: "hand" }, S.hand.map(handCard))),
    h("section", null, h("h2", null, t.reserve), h("div", { className: "three" }, S.reserve.map((_, i) => allyCard(S.reserve, i, false)))),
    upcomingView());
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
    plan.lookahead_used && h("p", { className: "soft" }, t.lookaheadUsed),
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
    plan = await api("/api/recommend", { ...toRequest(), cards_only: $("cardsOnly").checked, lookahead: $("lookahead").checked });
    stale = asked !== JSON.stringify(toRequest());
  } catch (e) { plan = { error: () => e.status ? t.failed(e.message) : e.message }; stale = false; }
  go.disabled = false; go.textContent = t.recommend;
  renderPlan();
};
$("cardsOnly").onchange = changed;
$("lookahead").checked = store.get("lookahead") === true;
$("lookahead").onchange = ev => { store.set("lookahead", ev.target.checked); changed(); };

/* ---------- servant picker ---------- */
let onPick = null, keepOpen = false, searchNo = 0, timer;
/* With `keep` the dialog stays open, to pick several servants in a row. */
function openPicker(cb, keep = false) { onPick = cb; keepOpen = keep; $("q").value = ""; $("picker").showModal(); $("q").focus(); search(); }
async function search() {
  const no = ++searchNo, q = $("q").value.trim();
  let kids;
  try {
    const { servants } = await api("/api/servants?limit=" + (q ? 50 : 500) + "&q=" + encodeURIComponent(q));
    kids = servants.filter(s => !keepOpen || s.collection_no !== 0).map(s => h("li", null, h("button", { async onclick(ev) {
      if (!keepOpen) { $("picker").close(); onPick(s.spec); return; }
      const row = ev.currentTarget; row.disabled = true;
      try { await onPick(s.spec); row.append(h("span", { className: "soft" }, t.added)); $("q").select(); }
      catch (e) { row.append(h("span", { className: "error" }, e.message)); row.disabled = false; }
    } },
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
      h("div", null, h("h4", null, t.front), h("ul", { className: "rows" }, units(r.party, n.party, p => p.np == null ? null : `NP ${Math.round(p.np)}%`))),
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
      h("p", null, h("code", null, `python -m server.bridge_server --record-dir ${dir}`)), h("p", null, h("code", null, `python -m server.web_advisor --traces-dir ${dir}`)),
      h("div", null, h("button", { className: "btn", onclick: loadTraces }, t.refresh))));
    return;
  }
  box.replaceChildren(h("div", { className: "traces" },
    h("nav", { "aria-label": t.battles }, h("div", { className: "toolbar", style: "justify-content:space-between" }, h("h2", { style: "font-size:16px" }, t.battles), h("button", { className: "link", onclick() { loadTraces(); if (open) openTrace(open.name); } }, t.refresh)),
      h("ul", { className: "files" }, list.traces.map(f => h("li", null, h("button", { "aria-current": String(!!open && open.name === f.name), onclick: () => openTrace(f.name) },
        h("b", null, f.name.replace(/\.jsonl$/, "")), h("span", { className: "soft" }, `${t.turnsN(f.turns)}, ${new Date(f.modified * 1000).toLocaleString(lang)}`)))))),
    h("div", null, !open ? h("p", { className: "blank soft" }, t.pickTrace) : [open.bad_lines > 0 && h("p", { className: "notice", style: "margin-bottom:12px" }, t.badLines(open.bad_lines)), open.turns.map(turnView)])));
}

/* ---------- deck builder ---------- */
let D, deckResult = null, deckStale = false;
const newEnemy = () => ({ name: "", class_name: "saber", max_hp: 50000, charge_max: 3, break_bars: [], np_aoe: false });
/* A saved draft, checked field by field because it may come from an older version of this page. */
async function loadDeck() {
  const d = store.get("deck") || {}, keys = meta.craft_essences.map(c => c.key), list = v => Array.isArray(v) ? v : [];
  const waves = list(d.waves).slice(0, 3).map(waveOf).filter(w => w.length);
  D = {
    quest: d.quest === "" || meta.quests.some(q => q.key === d.quest) ? d.quest : meta.quests.length ? meta.quests[0].key : "",
    waves: waves.length ? waves : [[newEnemy()]], box: list(d.box).filter(u => u && u.spec).map(boxEntry),
    ces: d.ces ? list(d.ces).filter(k => keys.includes(k)) : keys, sample: !!d.sample,
  };
  await Promise.all(D.box.map(u => profile(u.spec)));
}
const boxEntry = u => ({ spec: String(u.spec), np_level: int(u.np_level, 1, 5, 1), skills: [0, 1, 2].map(k => int((u.skills || [])[k], 1, 10, 10)), stats: int(u.stats, 1, 125, 100), fou_atk: int(u.fou_atk, 0, 2000, 0), fou_hp: int(u.fou_hp, 0, 2000, 0), append2_level: int(u.append2_level, 0, 10, 0), append5_level: int(u.append5_level, 0, 10, 0) });
function deckRequest() {
  const servants = D.box.map(u => ({ name: u.spec, np_level: u.np_level, skill_levels: u.skills, level_scale: u.stats / 100, fou_atk: u.fou_atk, fou_hp: u.fou_hp, append2_level: u.append2_level, append5_level: u.append5_level }));
  return { roster: { servants, ce_pool: D.ces }, ...(D.quest ? { quest: D.quest } : { waves: D.waves }) };
}
function deckChanged() {
  store.set("deck", D);
  if (deckResult && !deckStale) { deckStale = true; renderDecks(); }
}
const boxChanged = () => { D.sample = false; deckChanged(); };
async function randomBox() {
  if (D.box.length && !D.sample && !confirm(t.replaceBox)) return;
  try {
    const { servants } = await api("/api/random-roster?size=12&seed=" + Math.floor(Math.random() * 1e9));
    const box = servants.map(s => boxEntry({ ...s, spec: s.name, skills: s.skill_levels, stats: s.level_scale * 100 }));
    await Promise.all(box.map(u => profile(u.spec)));
    D.box = box; D.sample = true; deckChanged();
  } catch (e) { deckResult = { error: () => e.message }; deckStale = false; }
  renderDeck();
}
const addServants = () => openPicker(async spec => { await profile(spec); D.box.push(boxEntry({ spec })); boxChanged(); renderDeck(); }, true);
function boxCard(u, i) {
  const info = profiles.get(u.spec), field = (label, obj, key, lo, hi, cls) => numField(label, obj, key, lo, hi, cls, null, boxChanged);
  return h("li", { className: "unit" },
    h("div", null, h("b", null, info.name), h("div", { className: "soft" }, className(info.class_name))),
    h("div", { className: "fields" },
      [0, 1, 2].map(k => { const f = field(t.skillLv(k + 1), u.skills, k, 1, 10); f.title = info.skills[k] ? info.skills[k].name : f.title; return f; }),
      field(t.npLv, u, "np_level", 1, 5, "w3"), field(t.statPct, u, "stats", 1, 125, "w3"),
      field(t.fouAtk, u, "fou_atk", 0, 2000, "w3"), field(t.fouHp, u, "fou_hp", 0, 2000, "w3"),
      ["append2", "append5"].map(k => choice(t[k], levels(), u[k + "_level"], v => { u[k + "_level"] = Number(v); }, "w3", boxChanged))),
    h("div", null, h("button", { className: "link", "aria-label": `${info.name}, ${t.remove}`, onclick() { D.box.splice(i, 1); boxChanged(); renderDeck(); } }, t.remove)));
}
function waveEnemy(wave, e, i, notify = deckChanged, render = renderDeck) {
  return h("div", { className: "unit" },
    h("div", { className: "fields" },
      h("label", { className: "w3" }, h("span", null, t.enemyName), h("input", { value: e.name, placeholder: `Enemy ${i + 1}`, onchange(ev) { e.name = ev.target.value.trim(); notify(); } })),
      choice(t.cls, meta.classes.map(c => [c, className(c)]), e.class_name, v => { e.class_name = v; }, "w3", notify),
      numField(t.maxHp, e, "max_hp", 1, 99999999, "w3", null, notify), numField(t.chargeTurns, e, "charge_max", 0, 9, "w3", null, notify),
      h("label", { className: "w6" }, h("span", null, t.breakBars), h("input", { value: e.break_bars.join(", "), inputMode: "numeric", onchange(ev) {
        e.break_bars = ev.target.value.split(/[\s,]+/).map(v => int(v, 0, 99999999, 0)).filter(n => n > 0).slice(0, 9); ev.target.value = e.break_bars.join(", "); notify();
      } }))),
    h("div", { className: "toolbar" },
      h("label", { className: "check" }, h("input", { type: "checkbox", checked: e.np_aoe, onchange(ev) { e.np_aoe = ev.target.checked; notify(); } }), h("span", null, t.npAoe)),
      wave.length > 1 && h("button", { className: "link", onclick() { wave.splice(i, 1); notify(); render(); } }, t.remove)));
}
function questView() {
  const quest = meta.quests.find(q => q.key === D.quest);
  const redraw = () => { deckChanged(); renderDeck(); };
  return h("section", null, h("h2", null, t.quest),
    h("div", { className: "situation" }, choice(t.quest, [...meta.quests.map(q => [q.key, q.name]), ["", t.custom]], D.quest, v => { D.quest = v; }, "wide", redraw)),
    quest && h("ul", { className: "rows", style: "margin-top:8px" }, quest.waves.map((wave, w) => h("li", null, h("span", null, `${t.waveNo(w + 1)}: ` +
      wave.map(e => `${e.name} (${className(e.class_name)}, HP ${[e.max_hp, ...e.break_bars].map(num).join(" + ")})`).join(", "))))),
    !quest && D.waves.map((wave, w) => h("div", { className: "wave" },
      h("div", { className: "toolbar" }, h("h3", null, t.waveNo(w + 1)), D.waves.length > 1 && h("button", { className: "link", onclick() { D.waves.splice(w, 1); redraw(); } }, t.dropWave)),
      h("div", { className: "three" }, wave.map((e, i) => waveEnemy(wave, e, i)),
        wave.length < 3 && h("div", { className: "unit empty" }, h("button", { className: "btn", onclick() { wave.push(newEnemy()); redraw(); } }, t.addEnemy))))),
    !quest && D.waves.length < 3 && h("button", { className: "btn", style: "margin-top:12px", onclick() { D.waves.push([newEnemy()]); redraw(); } }, t.addWave));
}
function renderDeck() {
  if (!D) return;
  const all = meta.craft_essences, title = h("h2", { style: "font-size:16px" }, t.ces(D.ces.length, all.length));
  const setCes = keys => { D.ces = keys; deckChanged(); renderDeck(); };
  const bar = (heading, ...buttons) => h("div", { className: "toolbar", style: "justify-content:space-between;margin-bottom:8px" }, heading, h("div", { className: "toolbar" }, buttons));
  $("deckBoard").replaceChildren(
    questView(),
    h("section", null,
      bar(h("h2", { style: "font-size:16px" }, t.box(D.box.length)),
        D.box.length > 0 && h("button", { className: "link", onclick() { if (D.sample || confirm(t.clearAsk)) { D.box = []; boxChanged(); renderDeck(); } } }, t.clearBox),
        h("button", { className: "btn", onclick: randomBox }, t.randomBox), h("button", { className: "btn", onclick: addServants }, t.addServant)),
      D.box.length ? h("ul", { className: "box" }, D.box.map(boxCard)) : h("p", { className: "blank soft" }, t.boxEmpty)),
    h("section", null,
      bar(title, h("button", { className: "link", onclick: () => setCes(all.map(c => c.key)) }, t.allCes), h("button", { className: "link", onclick: () => setCes([]) }, t.noCes)),
      h("div", { className: "checks" }, all.map(c => h("label", { className: "check" }, h("input", { type: "checkbox", checked: D.ces.includes(c.key), onchange(ev) {
        D.ces = all.map(x => x.key).filter(k => k === c.key ? ev.target.checked : D.ces.includes(k)); title.textContent = t.ces(D.ces.length, all.length); deckChanged();
      } }), h("span", null, c.name))))));
  renderDecks();
}
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch {}  // only exists on localhost or https
  const area = h("textarea", { value: text, style: "position:fixed;opacity:0" });
  document.body.append(area); area.select();
  try { return document.execCommand("copy"); } catch { return false; } finally { area.remove(); }
}
function deckView(d) {
  const text = JSON.stringify(d.harness_config, null, 2) + "\n", status = h("span", { className: "soft", role: "status" });
  const members = (label, list) => [h("h4", null, label), h("ol", { className: "members" }, list.map(m => h("li", null, h("b", null, m.name),
    h("span", { className: "soft" }, `${className(m.class_name)}, NP${m.np_level}, ${m.skill_levels.join("/")}`), h("div", { className: "soft" }, m.ce_name || t.noCe))))];
  const box = h("li", { className: "deck" }, h("h3", null, t.rank(d.rank)),
    h("dl", { className: "figures" }, [[t.winRate, Math.round(d.win_rate * 100) + "%"], [t.avgTurns, d.avg_turns == null ? t.noWin : d.avg_turns.toFixed(1)], [t.score, d.score.toFixed(1)]].map(([k, v]) => h("div", null, h("dt", null, k), h("dd", null, v)))),
    d.win_rate === 0 && h("p", { className: "soft" }, t.progress(pct(d.avg_progress))),
    members(t.front, d.frontline), members(t.reserve, d.reserve),
    h("div", { className: "toolbar" }, h("button", { className: "btn", async onclick() {
      const ok = await copyText(text);
      status.textContent = ok ? t.copied : t.copyFailed;
      if (!ok && !box.querySelector("textarea")) box.append(h("textarea", { value: text, readOnly: true, rows: 8, style: "width:100%", "aria-label": "battle.json" }));
    } }, t.copyConfig), status));
  return box;
}
function renderDecks() {
  const box = $("deckResult"), r = deckResult;
  if (!r) { box.replaceChildren(h("p", { className: "soft" }, t.deckEmpty)); return; }
  if (r.error) { box.replaceChildren(h("p", { className: "error" }, r.error())); return; }
  box.replaceChildren(...[
    deckStale && h("p", { className: "notice", style: "margin-bottom:12px" }, t.deckStale),
    h("p", { className: "soft" }, t.deckMeta(r, r.decks[0].episodes)),
    h("ol", null, r.decks.map(deckView)), h("p", { className: "soft" }, t.copyNote(r.keeps_harness_settings)),
  ].filter(Boolean));
}
$("deckGo").onclick = async () => {
  if (!D) return;
  if (D.box.length < 6) { deckResult = { error: () => t.needSix }; deckStale = false; renderDecks(); return; }
  const go = $("deckGo"), asked = JSON.stringify(deckRequest());
  go.disabled = true; go.textContent = t.searching;
  try { deckResult = await api("/api/deck-search", JSON.parse(asked)); deckStale = asked !== JSON.stringify(deckRequest()); }
  catch (e) { deckResult = { error: () => e.status ? t.deckFailed(e.message) : e.message }; deckStale = false; }
  go.disabled = false; go.textContent = t.deckSearch;
  renderDecks();
};

/* ---------- story bosses ---------- */
const MAX_FRIENDS = 12;
let G, bosses = [], bossResult = null, bossStale = false;
async function loadBoss() {
  bosses = (await api("/api/story-quests")).quests;
  const g = store.get("boss") || {}, list = v => Array.isArray(v) ? v : [];
  const extra = list(g.extra).filter(f => f && f.spec && f.name).map(f => ({ spec: String(f.spec), name: String(f.name), class_name: String(f.class_name || "") }));
  const known = [...meta.meta_supports, ...extra].map(f => f.spec);
  G = {
    quest: bosses.some(q => q.key === g.quest) ? g.quest : bosses[0].key, own: g.own === true, text: typeof g.text === "string" ? g.text : "",
    extra, friends: g.friends ? list(g.friends).filter(s => known.includes(s)).slice(0, MAX_FRIENDS) : known.slice(0, 1),
    threshold: int(g.threshold, 1, 100, 80), n_eval: int(g.n_eval, 1, 20, 5), lookahead: g.lookahead === true,
  };
}
/* {roster}, {error}, or neither while nothing has been entered. The server checks the servants. */
function ownRoster() {
  const text = G.text.replace(/^\uFEFF/, "").trim();
  if (!text) return {};
  try {
    const roster = JSON.parse(text);
    return roster && Array.isArray(roster.servants) ? { roster } : { error: t.rosterShape };
  } catch (e) { return { error: e.message }; }
}
const bossRequest = () => ({ quest: G.quest, roster: G.own ? ownRoster().roster : null, friends: G.friends, win_threshold: G.threshold / 100, n_eval: G.n_eval, lookahead: G.lookahead });
function bossChanged() {
  store.set("boss", G);
  if (bossResult && !bossStale) { bossStale = true; renderVerdict(); }
}
function rosterView() {
  const status = h("p", { role: "status" });
  const check = () => {
    const { roster, error } = ownRoster(), ces = roster && (roster.ces || roster.ce_pool);
    status.className = error ? "error" : "soft";
    status.textContent = error ? t.rosterBad(error) : roster ? t.rosterRead(roster.servants.length, Array.isArray(ces) ? ces.length : 0, String(roster.updated_at || "").replace("T", " ")) : t.rosterNone;
  };
  const area = h("textarea", { id: "rosterJson", className: "json", value: G.text, spellcheck: false, placeholder: '{"version": 1, "servants": [{"name": "Euryale", "level": 70, "np_level": 5, "skill_levels": [10, 10, 10], "append2": 0, "append5": 0}], "ces": ["golden_sumo"]}',
    oninput() { G.text = area.value; check(); bossChanged(); } });
  const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, async onchange() {
    if (!file.files.length) return;
    area.value = G.text = await file.files[0].text(); file.value = ""; check(); bossChanged();
  } });
  check();
  return h("div", { className: "stack", style: "gap:8px;margin-top:8px" }, h("label", null, h("span", null, t.rosterText), area),
    h("div", { className: "toolbar" }, h("button", { className: "btn", onclick: () => file.click() }, t.openRoster), file, status));
}
function friendsView() {
  const all = [...meta.meta_supports, ...G.extra], full = h("p", { className: "notice", role: "status", hidden: true }, t.friendsFull(MAX_FRIENDS));
  const names = all.map(f => f.name), label = f => names.filter(n => n === f.name).length > 1 || G.extra.includes(f) ? `${f.name} (${className(f.class_name)})` : f.name;
  return h("section", null,
    h("div", { className: "toolbar", style: "justify-content:space-between;margin-bottom:8px" }, h("h2", { style: "font-size:16px" }, t.friends),
      h("button", { className: "btn", onclick: () => openPicker(async spec => {
        const { name, class_name } = await profile(spec);
        let f = all.find(x => x.name === name && x.class_name === class_name);
        if (!f) G.extra.push(f = { spec, name, class_name });
        const fits = G.friends.includes(f.spec) || G.friends.length < MAX_FRIENDS;
        if (fits && !G.friends.includes(f.spec)) G.friends.push(f.spec);
        bossChanged(); renderBoss();
        if (!fits) $("friendsFull").hidden = false;
      }) }, t.addFriend)),
    h("p", { className: "soft", style: "margin-bottom:8px" }, t.friendsHint(MAX_FRIENDS)),
    h("div", { className: "checks" }, all.map(f => h("label", { className: "check" }, h("input", { type: "checkbox", checked: G.friends.includes(f.spec), onchange(ev) {
      if (ev.target.checked && G.friends.length >= MAX_FRIENDS) { ev.target.checked = false; full.hidden = false; return; }
      full.hidden = true;
      G.friends = ev.target.checked ? [...G.friends, f.spec] : G.friends.filter(s => s !== f.spec); bossChanged();
    } }), h("span", null, label(f))))),
    Object.assign(full, { id: "friendsFull" }));
}
function renderBoss() {
  if (!G) return;
  const quest = bosses.find(q => q.key === G.quest), field = (label, key, lo, hi) => numField(label, G, key, lo, hi, "", null, bossChanged);
  const gimmick = h("div", { className: "gimmick" });
  const show = q => gimmick.replaceChildren(...[h("h3", null, q.title), h("p", { lang: "en" }, q.gimmicks_summary),
    h("p", { className: "soft" }, `${t.recommended}: ${q.recommended_classes.map(className).join(", ")}`), q.disable_order_change && h("p", { className: "notice" }, t.noOrderChange)].filter(Boolean));
  show(quest);
  const own = h("div", null, G.own ? rosterView() : h("p", { className: "soft" }, t.sampleHint));
  const source = (value, text) => h("label", { className: "check" }, h("input", { type: "radio", name: "account", checked: G.own === value, onchange() {
    G.own = value; own.replaceChildren(value ? rosterView() : h("p", { className: "soft" }, t.sampleHint)); bossChanged();
  } }), h("span", null, text));
  $("bossBoard").replaceChildren(
    h("section", null, h("h2", { id: "bossPick" }, t.bossPick),
      h("div", { className: "bosses", role: "radiogroup", "aria-labelledby": "bossPick" }, bosses.map(q => h("label", { className: "boss" },
        h("input", { type: "radio", name: "boss", checked: q.key === G.quest, onchange() { G.quest = q.key; show(q); bossChanged(); } }),
        h("span", null, h("b", null, q.title), q.chapter)))),
      gimmick),
    h("section", null, h("h2", { id: "account" }, t.account),
      h("div", { className: "toolbar", role: "radiogroup", "aria-labelledby": "account" }, source(false, t.useSample), source(true, t.useOwn)), own),
    friendsView(),
    h("section", null, h("h2", null, t.planSettings),
      h("div", { className: "situation" }, field(t.threshold, "threshold", 1, 100), field(t.evals, "n_eval", 1, 20)),
      h("label", { className: "check", style: "margin-top:8px" }, h("input", { type: "checkbox", checked: G.lookahead, onchange(ev) { G.lookahead = ev.target.checked; bossChanged(); } }), h("span", null, t.bossLookahead))));
  renderVerdict();
}
const share = p => Math.round(p * 100) + "%";
const gain = d => (d > 0 ? "+" : "") + Math.round(d * 100) + t.points;
function upgradeRow(p, i) {
  const s = list => list.join("/");
  const what = p.action === "append2" ? t.appendTo(p.from_append2, p.to_append2)
    : [p.to_level > p.from_level && `Lv.${p.from_level} → ${p.to_level}`, s(p.from_skill_levels) !== s(p.to_skill_levels) && t.skillsTo(s(p.from_skill_levels), s(p.to_skill_levels))].filter(Boolean).join(", ");
  const why = t.upReason(p);
  return h("tr", null, h("td", null, String(i + 1)),
    h("td", null, h("b", null, `${p.servant} (${className(p.class_name)})`), h("div", null, what), why && h("div", { className: "soft" }, why)),
    h("td", { className: "n" }, h("b", null, share(p.projected_win_rate)), gain(p.delta_win_rate)),
    h("td", { className: "n" }, h("b", null, share(p.projected_progress)), gain(p.delta_progress)));
}
function verdictView(r) {
  const fight = r.decision === "FIGHT", quest = bosses.find(q => q.key === r.quest);
  const figures = [[t.winRate, share(fight ? r.win_rate : r.current_win_rate)], [t.goal, share(r.win_threshold)],
    fight ? [t.avgTurns, r.avg_turns.toFixed(1)] : [t.hpRemoved, share(r.current_progress)]];
  const members = position => h("ol", { className: "members" }, r.best_party.filter(m => m.position === position).map(m => h("li", null, h("b", null, m.name),
    h("span", { className: "soft" }, `${className(m.class_name)}, ${m.friend ? t.friend : "Lv." + m.level}, NP${m.np_level}, ${m.skill_levels.join("/")}`), h("div", { className: "soft" }, m.ce ? ceOf(m.ce).name : t.noCe))));
  return h("div", { className: "stack" },
    h("div", { className: "verdict" + (fight ? " fight" : "") }, h("strong", null, r.decision), fight ? t.fight : t.farm),
    h("p", null, quest.title), h("dl", { className: "figures", style: "margin:0" }, figures.map(([k, v]) => h("div", null, h("dt", null, k), h("dd", null, v)))),
    !fight && h("div", null, h("h3", null, t.upgrades), r.upgrade_plan.length ? [h("p", { className: "soft" }, t.upgradesHint),
      h("table", null, h("thead", null, h("tr", null, h("th", { scope: "col" }, "#"), h("th", { scope: "col" }, t.raise), h("th", { scope: "col", className: "n" }, t.winRate), h("th", { scope: "col", className: "n" }, t.hpRemoved))),
        h("tbody", null, r.upgrade_plan.map(upgradeRow)))] : h("p", { className: "notice" }, t.noUpgrades)),
    h("div", { className: "deck" }, h("h3", null, t.bestParty), h("h4", null, t.front), members("front"), h("h4", null, t.reserve), members("reserve")),
    h("p", { className: "soft" }, t.bossMeta(r)));
}
function renderVerdict() {
  const box = $("bossResult"), r = bossResult;
  if (!r) { box.replaceChildren(h("p", { className: "soft" }, t.bossEmpty)); return; }
  if (r.error) { box.replaceChildren(h("p", { className: "error" }, r.error())); return; }
  box.replaceChildren(...[bossStale && h("p", { className: "notice", style: "margin-bottom:12px" }, t.bossStale), verdictView(r)].filter(Boolean));
}
$("bossGo").onclick = async () => {
  if (!G) return;
  const own = G.own ? ownRoster() : { roster: true };
  if (!own.roster) { bossResult = { error: () => own.error ? t.rosterBad(own.error) : t.rosterNone }; bossStale = false; renderVerdict(); return; }
  const go = $("bossGo"), asked = JSON.stringify(bossRequest());
  go.disabled = true; go.textContent = t.bossRunning;
  try { bossResult = await api("/api/orchestrate", JSON.parse(asked)); bossStale = asked !== JSON.stringify(bossRequest()); }
  catch (e) { bossResult = { error: () => e.status ? t.bossFailed(e.message) : e.message }; bossStale = false; }
  go.disabled = false; go.textContent = t.bossRun;
  renderVerdict();
};

/* ---------- shell ---------- */
const TABS = ["advisor", "traces", "deck", "boss"];
function route() {
  const open = TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "advisor";
  for (const id of TABS) {
    const on = id === open;
    $(id).hidden = !on;
    $("tab-" + id).setAttribute("aria-selected", on); $("tab-" + id).tabIndex = on ? 0 : -1;
  }
  if (open === "traces") loadTraces();
}
TABS.forEach((id, i) => {
  $("tab-" + id).onclick = () => { location.hash = id; };
  $("tab-" + id).onkeydown = ev => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (step) { const other = TABS[(i + step + TABS.length) % TABS.length]; location.hash = other; $("tab-" + other).focus(); }
  };
});
function applyLang() {
  t = TEXT[lang]; document.documentElement.lang = lang; $("lang").value = lang;
  document.querySelectorAll("[data-t]").forEach(el => { el.textContent = t[el.dataset.t]; });
  $("model").textContent = t.model(meta.model.split(/[\\/]/).pop(), meta.servants_indexed);
}
$("lang").onchange = ev => { lang = ev.target.value; store.set("lang", lang); applyLang(); renderAdvisor(); renderTraces(); renderDeck(); renderBoss(); };
addEventListener("hashchange", route);
(async () => {
  try {
    meta = await api("/api/meta");
    applyLang();
    const saved = store.get("state");
    try { await setState(saved || meta.sample); } catch (e) { if (!saved) throw e; await setState(meta.sample); }
    await loadDeck(); renderDeck();
    await loadBoss(); renderBoss();
    route();
  } catch (e) { $("board").replaceChildren(h("p", { className: "error" }, e.message)); }
})();
</script>
</body>
</html>"""


if __name__ == "__main__":
    main()
