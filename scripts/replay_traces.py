"""Replay recorded battle traces against two models and compare their decisions.

Every recorded request (`bridge_server.py --record-dir`) goes through `bridge_server.decide` once per model,
so the comparison covers exactly what each model would have told the harness to do.

Usage:
    python scripts/replay_traces.py --traces traces/ \
        --model-a models/fgo_sim_ppo_v9_best.onnx --model-b models/fgo_sim_token_v1_best.onnx
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.advisor import PolicyRunner  # noqa: E402
from server.bridge_server import decide  # noqa: E402
from server.web_advisor import describe_actions, flatten_actions, read_trace  # noqa: E402

FIRST_CARD_ACTION = 48  # raw actions 48..55 are command cards and NPs
ORDER_CHANGES = range(36, 45)


def collect_trace_files(trace_paths: str | Path | Iterable[str | Path]) -> list[Path]:
    """Expand files and directories (their *.jsonl, sorted) into a list of trace files without duplicates."""
    if isinstance(trace_paths, (str, Path)):
        trace_paths = [trace_paths]
    files: dict[Path, None] = {}
    for p in map(Path, trace_paths):
        if p.is_dir():
            files.update(dict.fromkeys(sorted(p.glob("*.jsonl"))))
        elif p.is_file():
            files[p] = None
        else:
            raise FileNotFoundError(f"Trace not found: {p}")
    return list(files)


def _card_chain(raw: list[int]) -> tuple[list[int], list[int]] | None:
    """Chosen cards, with the Order Changes before them: hand slot 2 is a different card after a different swap."""
    cards = [a for a in raw if a >= FIRST_CARD_ACTION]
    return ([a for a in raw if a in ORDER_CHANGES], cards) if cards else None


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def action_text(a: dict[str, Any]) -> str:
    kind = a["type"]
    if kind in ("servant_skill", "master_skill"):
        on = f" on {a['target']}" if a["target"] else ""
        return f"{a['actor'] or 'Master'} S{a['skill']}{on}"
    if kind == "order_change":
        return f"Order Change {a['leaves']} -> {a['enters']}"
    if kind == "set_target":
        return f"Target #{a['enemy'] + 1} {a['target']}"
    if kind == "np":
        return f"NP {a['actor']}"
    return f"Card #{a['hand'] + 1} {a['actor'] or '?'} {a['card'] or '(replaced)'}"


def compare_models_on_traces(
    trace_paths: str | Path | Iterable[str | Path],
    model_a: str | Path | PolicyRunner,
    model_b: str | Path | PolicyRunner,
) -> dict[str, Any]:
    """Run both models on every recorded request.

    Rates are percentages, or None when nothing could be compared. The card-chain rate covers only the turns
    where at least one model picked cards. Confidence deltas are B minus A. `diffs` has every differing turn.
    """
    runners = [m if isinstance(m, PolicyRunner) else PolicyRunner(m) for m in (model_a, model_b)]
    files = collect_trace_files(trace_paths)

    skipped: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    unreadable = total = same_plan = same_first = chains = same_chain = 0
    latency: tuple[list[float], list[float]] = ([], [])
    plan_conf: tuple[list[float], list[float]] = ([], [])
    first_conf: tuple[list[float], list[float]] = ([], [])
    warm = False

    for path in files:
        entries, bad = read_trace(path)
        unreadable += bad
        for line_no, entry in entries:
            request = entry["request"]
            try:
                if not warm:  # first calls load the servant DB and warm the sessions; keep them out of the timing
                    for r in runners:
                        decide(request, r)
                    warm = True
                resp: list[Any] = [None, None]
                for k in (0, 1) if total % 2 == 0 else (1, 0):  # alternate, so neither model always runs on warm caches
                    resp[k] = decide(request, runners[k])
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                skipped.append({"file": str(path), "line": line_no, "reason": f"{type(exc).__name__}: {exc}"})
                continue

            total += 1
            acts = [flatten_actions(r) for r in resp]
            raw_a, raw_b = ([a["raw_action"] for a in side] for side in acts)
            for k in (0, 1):
                latency[k].append(resp[k]["latency_ms"])
                if acts[k]:
                    plan_conf[k].append(_mean([a["confidence"] for a in acts[k]]))
                    first_conf[k].append(acts[k][0]["confidence"])

            same_first += raw_a[:1] == raw_b[:1]
            chain_a, chain_b = _card_chain(raw_a), _card_chain(raw_b)
            if chain_a or chain_b:
                chains += 1
                same_chain += chain_a == chain_b
            if raw_a == raw_b:
                same_plan += 1
                continue
            step = next((i for i, (a, b) in enumerate(zip(raw_a, raw_b)) if a != b), min(len(raw_a), len(raw_b)))
            named = [describe_actions(request, r) for r in resp]
            diffs.append({
                "file": str(path), "line": line_no, "battle_id": request.get("battle_id", ""),
                "turn": request.get("turn"), "wave": request.get("wave"),
                "first_diff_step": step + 1,
                "plan_a": [dict(v, text=action_text(v)) for v in named[0]],
                "plan_b": [dict(v, text=action_text(v)) for v in named[1]],
            })

    def rate(n: int, of: int) -> float | None:
        return 100.0 * n / of if of else None

    def delta(pair: tuple[list[float], list[float]]) -> float | None:
        a, b = _mean(pair[0]), _mean(pair[1])
        return None if a is None or b is None else b - a

    return {
        "model_a": str(runners[0].model_path),
        "model_b": str(runners[1].model_path),
        "trace_files": len(files),
        "total_turns": total,
        "skipped": skipped,
        "unreadable_lines": unreadable,
        "full_plan_agreement_pct": rate(same_plan, total),
        "first_action_agreement_pct": rate(same_first, total),
        "card_chain_agreement_pct": rate(same_chain, chains),
        "card_chain_turns": chains,
        "avg_latency_ms_a": _mean(latency[0]),
        "avg_latency_ms_b": _mean(latency[1]),
        "avg_confidence_a": _mean(plan_conf[0]),
        "avg_confidence_b": _mean(plan_conf[1]),
        "confidence_delta": delta(plan_conf),
        "first_action_confidence_delta": delta(first_conf),
        "diffs": diffs,
    }


def print_report(res: dict[str, Any], max_diffs: int = 5) -> None:
    def pct(v: float | None) -> str:
        return "n/a" if v is None else f"{v:.1f}%"

    def points(v: float | None) -> str:
        return "n/a" if v is None else f"{v * 100:+.1f} pts"

    print(f"Model A: {res['model_a']}")
    print(f"Model B: {res['model_b']}\n")
    print(f"Total turns evaluated     {res['total_turns']}  ({res['trace_files']} trace files)")
    if res["skipped"] or res["unreadable_lines"]:
        print(f"Not evaluated             {len(res['skipped'])} rejected requests, {res['unreadable_lines']} unreadable lines")
        for s in res["skipped"][:3]:
            print(f"    {s['file']}:{s['line']}  {s['reason']}")
    if not res["total_turns"]:
        return
    print(f"Full-plan agreement       {pct(res['full_plan_agreement_pct'])}")
    print(f"First-action agreement    {pct(res['first_action_agreement_pct'])}")
    print(f"Card-chain agreement      {pct(res['card_chain_agreement_pct'])}  ({res['card_chain_turns']} turns with cards)")
    print(f"Average latency           A {res['avg_latency_ms_a']:.2f} ms | B {res['avg_latency_ms_b']:.2f} ms")
    print(f"Average confidence        A {pct(res['avg_confidence_a'] * 100)} | B {pct(res['avg_confidence_b'] * 100)}"
          f"  (B - A: {points(res['confidence_delta'])}, first action {points(res['first_action_confidence_delta'])})")

    diffs = res["diffs"]
    if not diffs or max_diffs <= 0:
        return
    print(f"\nDifferent decisions ({min(max_diffs, len(diffs))} of {len(diffs)} turns)")
    for d in diffs[:max_diffs]:
        print(f"\n  {d['file']}:{d['line']}  turn {d['turn']}, wave {d['wave']}  (plans split at step {d['first_diff_step']})")
        rows = max(len(d["plan_a"]), len(d["plan_b"]))
        cells = [[f"{v['text']} ({v['confidence'] * 100:.0f}%)" for v in d[k]] for k in ("plan_a", "plan_b")]
        cells = [c + ["-"] * (rows - len(c)) for c in cells]
        width = max(len(c) for c in cells[0])
        for i, (a, b) in enumerate(zip(*cells)):
            same = i < min(len(d["plan_a"]), len(d["plan_b"])) and d["plan_a"][i]["raw_action"] == d["plan_b"][i]["raw_action"]
            print(f"   {' ' if same else '*'} {i + 1:>2}. A  {a:<{width}}   B  {b}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare two models on recorded battle traces")
    parser.add_argument("--traces", nargs="+", required=True, help="JSONL trace file(s) or directories")
    parser.add_argument("--model-a", default="models/fgo_sim_ppo_v9_best.onnx")
    parser.add_argument("--model-b", default="models/fgo_sim_token_v1_best.onnx")
    parser.add_argument("--max-diffs", type=int, default=5, help="How many differing turns to print")
    parser.add_argument("--json", metavar="PATH", help="Also write the full result, with every diff, to this file")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # servant names like Mélusine do not fit the Korean Windows code page
        sys.stdout.reconfigure(errors="replace")
    try:
        res = compare_models_on_traces(args.traces, args.model_a, args.model_b)
    except FileNotFoundError as exc:
        sys.exit(str(exc))
    print_report(res, max_diffs=args.max_diffs)
    if args.json:
        Path(args.json).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nFull result written to {args.json}")
    if not res["total_turns"]:
        sys.exit("No turns could be evaluated.")


if __name__ == "__main__":
    main()
