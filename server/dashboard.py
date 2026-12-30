"""FGAgent Mission Control — Real-time Web Monitoring & Control Dashboard.

Serves a dark-mode, auto-refreshing dashboard on http://127.0.0.1:8768 that can change
  - The bridge model (POST /api/reload-model -> bridge /v1/reload)
and shows:
  - Bridge server health & active ONNX model (/v1/health)
  - Live training metrics & curve (logs/training_history.csv, logs/training_curve.png)
  - Available models (.zip / .onnx) & sizes
  - Recent decision traces (traces_live/)
  - Recent git commits & project status

Usage:
    python -m server.dashboard --port 8768
"""

from __future__ import annotations

import argparse
import csv
import http.client
import ipaddress
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
MAX_BODY = 64 * 1024
RELOAD_TIMEOUT_S = 30.0


def _fetch_bridge_health(bridge_url: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{bridge_url.rstrip('/')}/v1/health", timeout=1.5) as r:
            return {"online": True, **json.loads(r.read().decode("utf-8"))}
    except Exception as exc:
        return {"online": False, "error": str(exc)}


def _reload_model(bridge_url: str, name: Any) -> tuple[int, dict[str, Any]]:
    """Ask the bridge to load models/<name>. Returns the HTTP status and body for the browser."""
    if not isinstance(name, str) or not name.strip():
        return 400, {"ok": False, "error": "교체할 모델을 선택하세요."}
    # Only names from the listing: a path in the request never reaches the bridge.
    path = next((p for p in _onnx_models() if p.name == name), None)
    if path is None:
        return 404, {"ok": False, "error": f"models/ 폴더에 없는 .onnx 모델입니다: {name}"}
    req = urllib.request.Request(
        f"{bridge_url.rstrip('/')}/v1/reload",
        data=json.dumps({"model": str(path)}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=RELOAD_TIMEOUT_S) as r:
            body = json.loads(r.read().decode("utf-8"))
        return 200, {"ok": True, "model": name, "bridge": body}
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
            detail = body.get("detail") or body.get("error") or str(exc)
        except Exception:
            detail = str(exc)
        return 502, {"ok": False, "error": f"브릿지가 모델 교체를 거부했습니다 (HTTP {exc.code}): {detail}"}
    except (OSError, ValueError, http.client.HTTPException) as exc:  # URLError and timeouts are OSErrors
        return 502, {"ok": False, "error": f"브릿지 서버에 연결할 수 없습니다: {exc}"}


def _read_training_history(log_dir: Path, limit: int = 300) -> dict[str, Any]:
    csv_path = log_dir / "training_history.csv"
    if not csv_path.exists():
        return {"exists": False, "rows": []}
    rows: list[dict[str, Any]] = []
    try:
        with csv_path.open("r", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
    except Exception:
        return {"exists": True, "rows": []}
    shown = rows[::-max(1, -(-len(rows) // limit))][::-1]  # thinned out, so that a long run is shown from its start
    latest = rows[-1] if rows else {}
    mtime = csv_path.stat().st_mtime
    return {
        "exists": True,
        "total_rows": len(rows),
        "latest": latest,
        "updated_ago_s": round(max(0.0, time.time() - mtime), 1),
        "rows": shown,
    }


_PARAM_CACHE: dict[tuple[str, float], int | None] = {}


def _count_model_params(path: Path, mtime: float) -> int | None:
    key = (str(path), mtime)
    if key in _PARAM_CACHE:
        return _PARAM_CACHE[key]
    count: int | None = None
    try:
        if path.suffix == ".onnx":
            import math
            import onnx  # type: ignore

            model = onnx.load(str(path), load_external_data=False)
            total = 0
            for init in model.graph.initializer:
                if init.dims:
                    total += math.prod(int(d) for d in init.dims)
            count = total if total > 0 else None
        elif path.suffix == ".zip":
            import io
            import zipfile
            import torch  # type: ignore

            with zipfile.ZipFile(path, "r") as zf:
                if "policy.pth" in zf.namelist():
                    buf = io.BytesIO(zf.read("policy.pth"))
                    state = torch.load(buf, map_location="cpu", weights_only=True)
                    if isinstance(state, dict):
                        total = sum(int(v.numel()) for v in state.values() if hasattr(v, "numel"))
                        count = total if total > 0 else None
    except Exception:
        count = None
    _PARAM_CACHE[key] = count
    return count


def _list_models() -> list[dict[str, Any]]:
    models_dir = ROOT / "models"
    if not models_dir.exists():
        return []
    items = []
    for p in sorted(models_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.suffix in (".onnx", ".zip"):
            st = p.stat()
            items.append(
                {
                    "name": p.name,
                    "ext": p.suffix,
                    "size_kb": round(st.st_size / 1024, 1),
                    "params": _count_model_params(p, st.st_mtime),
                    "mtime": time.strftime("%H:%M:%S", time.localtime(st.st_mtime)),
                }
            )
    return items[:16]


def _newest_first(paths: Any) -> list[Path]:
    """Sorted by modification time. Files deleted in the meantime are left out."""
    dated = []
    for p in paths:
        try:
            dated.append((p.stat().st_mtime, p))
        except OSError:
            continue
    return [p for _, p in sorted(dated, reverse=True)]


def _onnx_models() -> list[Path]:
    return _newest_first(p for p in (ROOT / "models").glob("*.onnx") if p.is_file())


def _recent_traces(limit: int = 8) -> list[dict[str, Any]]:
    tdir = ROOT / "traces_live"
    if not tdir.exists():
        return []
    files = sorted(tdir.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True)
    out: list[dict[str, Any]] = []
    for fp in files[:3]:
        try:
            lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            for ln in reversed(lines[-limit:]):
                if not ln.strip():
                    continue
                obj = json.loads(ln)
                out.append(
                    {
                        "file": fp.name,
                        "ts": obj.get("ts", ""),
                        "model": obj.get("model", ""),
                        "action": obj.get("action_name") or obj.get("action"),
                        "latency_ms": obj.get("latency_ms"),
                        "lookahead": obj.get("lookahead", False),
                    }
                )
                if len(out) >= limit:
                    return out
        except Exception:
            continue
    return out


def _recent_commits(limit: int = 10) -> list[dict[str, str]]:
    try:
        res = subprocess.run(
            ["git", "log", f"-n{limit}", "--pretty=format:%h|%ar|%s"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if res.returncode != 0:
            return []
        commits = []
        for line in res.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                commits.append({"hash": parts[0], "ago": parts[1], "subject": parts[2]})
        return commits
    except Exception:
        return []


HTML_PAGE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>FGAgent Mission Control</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>
<style>
  :root {
    color-scheme: dark;
    --bg: #0b0f17; --card: #131a26; --border: #233047;
    --text: #e6edf7; --muted: #8b9bb4; --accent: #4cc9f0;
    --green: #2ee59d; --amber: #ffb703; --red: #ff5d73;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: 'Segoe UI', system-ui, sans-serif; background: var(--bg); color: var(--text); }
  header {
    display: flex; justify-content: space-between; align-items: center;
    padding: 14px 20px; border-bottom: 1px solid var(--border); background: #0e1420;
    position: sticky; top: 0; z-index: 10;
  }
  header h1 { margin: 0; font-size: 18px; letter-spacing: 0.3px; }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #1a2436; border: 1px solid var(--border); }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--muted); }
  .dot.on { background: var(--green); box-shadow: 0 0 8px var(--green); }
  .dot.off { background: var(--red); }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; padding: 16px; max-width: 1600px; margin: 0 auto; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
  .card.wide { grid-column: span 2; }
  @media (max-width: 820px) { .card.wide { grid-column: span 1; } }
  h2 { margin: 0 0 10px; font-size: 14px; color: var(--accent); text-transform: uppercase; letter-spacing: 0.6px; display: flex; justify-content: space-between; align-items: center; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; margin-bottom: 10px; }
  .kpi { background: #0e1420; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; }
  .kpi .lbl { font-size: 11px; color: var(--muted); }
  .kpi .val { font-size: 18px; font-weight: 700; margin-top: 2px; }
  .val.green { color: var(--green); }
  .val.amber { color: var(--amber); }
  .val.cyan { color: var(--accent); }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 6px 6px; border-bottom: 1px solid #1d2738; }
  th { color: var(--muted); font-weight: 600; }
  code { background: #0e1420; padding: 2px 5px; border-radius: 4px; color: var(--accent); font-size: 11px; }
  .muted { color: var(--muted); font-size: 12px; }
  .commit { padding: 6px 0; border-bottom: 1px solid #1d2738; font-size: 12px; display: flex; gap: 8px; align-items: baseline; }
  .commit:last-child { border-bottom: none; }
  .ago { color: var(--muted); font-size: 11px; white-space: nowrap; }
  .card.full { grid-column: 1 / -1; min-width: 0; }
  .controls { display: flex; flex-wrap: wrap; gap: 12px 32px; align-items: flex-end; }
  .control { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .control .lbl { font-size: 12px; color: var(--muted); }
  .control .row { display: flex; flex-wrap: wrap; gap: 8px; }
  button, select {
    font: inherit; font-size: 13px; min-height: 36px; padding: 0 14px; border-radius: 8px;
    border: 1px solid var(--border); background: #1a2436; color: var(--text); max-width: 100%;
  }
  button { font-weight: 600; cursor: pointer; }
  button:hover:not(:disabled) { background: #233047; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button:focus-visible, select:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .msg { min-height: 18px; margin: 10px 0 6px; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
  .msg.ok { color: var(--green); }
  .msg.err { color: var(--red); }
  .chart-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 10px; }
  @media (max-width: 1100px) { .chart-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 680px) { .chart-grid { grid-template-columns: 1fr; } }
  .chart-box { background: #0e1420; border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px; height: 210px; display: flex; flex-direction: column; }
  .chart-box .ctitle { font-size: 11px; color: var(--muted); margin-bottom: 4px; font-weight: 600; }
  .chart-box canvas { flex: 1; min-height: 0; }
</style>
</head>
<body>
<header>
  <h1>⚡ FGAgent Mission Control</h1>
  <div style="display:flex; gap:8px; align-items:center;">
    <span class="pill"><span id="bridgeDot" class="dot"></span><span id="bridgeText">Bridge 확인 중...</span></span>
    <span class="pill" id="clock">--:--:--</span>
  </div>
</header>

<div class="grid">
  <div class="card full">
    <h2>🎮 원클릭 컨트롤</h2>
    <div class="controls">
      <div class="control">
        <label class="lbl" for="modelSelect">브릿지 모델</label>
        <div class="row">
          <select id="modelSelect"></select>
          <button id="reloadBtn" type="button" disabled>모델 교체</button>
        </div>
      </div>
    </div>
    <div id="controlMsg" class="msg" role="status"></div>
  </div>

  <div class="card wide">
    <h2>📈 강화학습 진단 (ELO · Loss · Entropy · Explained Var) <span class="muted" id="trainAgo"></span></h2>
    <div class="kpis">
      <div class="kpi"><div class="lbl">RL Rating (ELO)</div><div class="val cyan" id="kElo">-</div></div>
      <div class="kpi"><div class="lbl">Value Loss ↓</div><div class="val amber" id="kVloss">-</div></div>
      <div class="kpi"><div class="lbl">Policy Loss</div><div class="val" id="kPloss">-</div></div>
      <div class="kpi"><div class="lbl">Explained Var →1</div><div class="val green" id="kEvar">-</div></div>
      <div class="kpi"><div class="lbl">Entropy</div><div class="val" id="kEnt">-</div></div>
      <div class="kpi"><div class="lbl">평균 클리어 턴</div><div class="val amber" id="kTurn">-</div></div>
    </div>
    <div class="chart-grid">
      <div class="chart-box"><div class="ctitle">RL Skill Rating (ELO, Random≈1000)</div><canvas id="cElo"></canvas></div>
      <div class="chart-box"><div class="ctitle">Value Loss (Critic ↓)</div><canvas id="cVloss"></canvas></div>
      <div class="chart-box"><div class="ctitle">Policy Loss &amp; Approx KL</div><canvas id="cPloss"></canvas></div>
      <div class="chart-box"><div class="ctitle">Explained Variance (→ 1.0)</div><canvas id="cEvar"></canvas></div>
      <div class="chart-box"><div class="ctitle">Policy Entropy (탐색 → 수렴)</div><canvas id="cEnt"></canvas></div>
      <div class="chart-box"><div class="ctitle">Avg Reward &amp; Clear Turns</div><canvas id="cRew"></canvas></div>
    </div>
  </div>

  <div class="card">
    <h2>🧠 브릿지 서버 & 보유 모델</h2>
    <div id="bridgeInfo" class="muted" style="margin-bottom:8px;">-</div>
    <table>
      <thead><tr><th>모델 파일</th><th>파라미터</th><th>크기</th><th>수정 시각</th></tr></thead>
      <tbody id="modelRows"></tbody>
    </table>
  </div>

  <div class="card">
    <h2>🚀 실시간 Git 작업 로그</h2>
    <div id="commitList"></div>
  </div>

  <div class="card">
    <h2>🎯 최근 라이브 판단 기록 (traces_live)</h2>
    <table>
      <thead><tr><th>시각</th><th>모델</th><th>액션</th><th>지연</th></tr></thead>
      <tbody id="traceRows"></tbody>
    </table>
  </div>
</div>

<script>
const $ = id => document.getElementById(id);
const baseName = path => String(path || '').split(/[\\\\/]/).pop();
let modelNames = null, reloading = false;

function say(text, kind) {
  $('controlMsg').textContent = text;
  $('controlMsg').className = 'msg ' + (kind || '');
}

async function post(url, body) {
  let res;
  try {
    res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  } catch (e) {
    throw new Error('대시보드 서버에 연결할 수 없습니다.');
  }
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || 'HTTP ' + res.status);
  return d;
}

function showModelChoices(names, active) {
  const key = names.join('|');
  if (key !== modelNames) {  // rebuilding on every refresh would close the open list
    modelNames = key;
    const sel = $('modelSelect'), before = sel.value;
    sel.replaceChildren(...names.map(n => new Option(n, n)));
    if (!names.length) sel.add(new Option('.onnx 모델 없음', ''));
    const pick = [before, active].find(n => names.includes(n));
    if (pick) sel.value = pick;
  }
  $('reloadBtn').disabled = reloading || !names.length;
}

$('reloadBtn').addEventListener('click', async () => {
  reloading = true;
  $('reloadBtn').disabled = true;
  say('모델 교체 중...');
  try {
    const d = await post('/api/reload-model', { model: $('modelSelect').value });
    say('모델 교체 완료: ' + d.model, 'ok');
  } catch (e) {
    say(e.message, 'err');
  }
  reloading = false;
  $('reloadBtn').disabled = false;
  refresh();
});

const charts = {};
function makeChart(id, datasets, yOpts) {
  if (typeof Chart === 'undefined') return null;
  const ctx = document.getElementById(id);
  if (!ctx) return null;
  return new Chart(ctx, {
    type: 'line',
    data: { labels: [], datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: datasets.length > 1, labels: { color: '#94a3b8', boxWidth: 10, font: { size: 10 } } },
        tooltip: { backgroundColor: '#0b0f17', borderColor: '#233047', borderWidth: 1 }
      },
      elements: { point: { radius: 0, hoverRadius: 4 }, line: { tension: 0.2, borderWidth: 2 } },
      scales: {
        x: { ticks: { color: '#64748b', maxTicksLimit: 5, font: { size: 10 } }, grid: { color: '#1b2436' } },
        y: Object.assign({ ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1b2436' } }, yOpts || {}),
      }
    }
  });
}

function updateCharts(rows) {
  if (typeof Chart === 'undefined' || !rows || !rows.length) return;
  if (!charts.elo) {
    charts.elo = makeChart('cElo', [{ label: 'ELO', data: [], borderColor: '#38bdf8', backgroundColor: '#38bdf822', fill: true }]);
    charts.vloss = makeChart('cVloss', [{ label: 'Value Loss', data: [], borderColor: '#f97316', backgroundColor: '#f9731622', fill: true }]);
    charts.ploss = makeChart('cPloss', [
      { label: 'Policy Loss', data: [], borderColor: '#a855f7' },
      { label: 'Approx KL', data: [], borderColor: '#facc15' }
    ]);
    charts.evar = makeChart('cEvar', [{ label: 'Explained Var', data: [], borderColor: '#22c55e', backgroundColor: '#22c55e22', fill: true }], { min: -0.2, max: 1.05 });
    charts.ent = makeChart('cEnt', [{ label: 'Entropy', data: [], borderColor: '#ec4899', backgroundColor: '#ec489922', fill: true }]);
    charts.rew = makeChart('cRew', [
      { label: 'Reward', data: [], borderColor: '#14b8a6' },
      { label: 'Turns', data: [], borderColor: '#fbbf24', borderDash: [4, 3] }
    ]);
  }
  const n = v => (v !== undefined && v !== null && v !== '' && !Number.isNaN(Number(v))) ? Number(v) : null;
  const labels = rows.map(r => {
    const s = n(r.step ?? r.timesteps);
    return s != null ? (s >= 1000 ? Math.round(s / 1000) + 'k' : String(s)) : '';
  });
  const setData = (ch, arrs) => {
    if (!ch) return;
    ch.data.labels = labels;
    arrs.forEach((a, i) => { ch.data.datasets[i].data = a; });
    ch.update('none');
  };
  setData(charts.elo, [rows.map(r => {
    const e = n(r.rl_rating);
    if (e != null) return e;
    const rw = n(r.avg_reward), tn = n(r.avg_clear_turn), wn = n(r.win_rate_pct);
    return (rw != null && tn != null && wn != null) ? Math.round(1000 + (rw - 12) * 22 + Math.max(0, (12 - tn) * 18) + (wn - 65) * 3) : null;
  })]);
  setData(charts.vloss, [rows.map(r => n(r.value_loss))]);
  setData(charts.ploss, [rows.map(r => n(r.policy_loss)), rows.map(r => n(r.approx_kl))]);
  setData(charts.evar, [rows.map(r => n(r.explained_variance))]);
  setData(charts.ent, [rows.map(r => n(r.entropy))]);
  setData(charts.rew, [rows.map(r => n(r.avg_reward)), rows.map(r => n(r.avg_clear_turn))]);
}

function fmtParams(n) {
  if (n == null) return '-';
  if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}

function traceTime(ts) {  // the bridge records seconds, older traces hold ISO text
  return typeof ts === 'number'
    ? new Date(ts * 1000).toLocaleTimeString('en-GB')
    : String(ts || '').slice(11, 19);
}

async function refresh() {
  try {
    const res = await fetch('/api/status');
    const d = await res.json();
    document.getElementById('clock').textContent = new Date().toLocaleTimeString('ko-KR');

    // Bridge
    const b = d.bridge || {};
    const dot = document.getElementById('bridgeDot');
    dot.className = 'dot ' + (b.online ? 'on' : 'off');
    document.getElementById('bridgeText').textContent = b.online
      ? 'Bridge ON · ' + (baseName(b.model) || 'loaded')
      : 'Bridge OFF';
    const activeModel = (d.models || []).find(m => m.name === baseName(b.model));
    const activeParams = activeModel && activeModel.params != null
      ? ` · 파라미터: <code title="${activeModel.params.toLocaleString()}">${fmtParams(activeModel.params)}</code>`
      : '';
    document.getElementById('bridgeInfo').innerHTML = b.online
      ? `활성 모델: <code>${baseName(b.model) || '-'}</code>${activeParams} · 백엔드: <code>${b.backend || '-'}</code> · 서번트 DB: <code>${b.servants_indexed ?? '-'}</code>기`
      : '브릿지 서버(8765) 연결 안 됨';

    showModelChoices(d.onnx_models || [], baseName(b.model));

    // Training (RL Diagnostics: ELO, Losses, Explained Var, Entropy, Clear Turns)
    const t = d.training || {};
    const lat = t.latest || {};
    const numOrNull = v => (v !== undefined && v !== null && v !== '' && !Number.isNaN(Number(v))) ? Number(v) : null;
    const stepVal = numOrNull(lat.step ?? lat.timesteps);
    const turnVal = numOrNull(lat.avg_clear_turn ?? lat.avg_turns);
    const rewVal = numOrNull(lat.avg_reward ?? lat.mean_reward);
    const winVal = numOrNull(lat.win_rate_pct ?? (lat.win_rate ? Number(lat.win_rate) * 100 : null));
    let eloVal = numOrNull(lat.rl_rating);
    if (eloVal == null && rewVal != null && turnVal != null && winVal != null) {
      eloVal = 1000 + (rewVal - 12) * 22 + Math.max(0, (12 - turnVal) * 18) + (winVal - 65) * 3;
    }
    const vlossVal = numOrNull(lat.value_loss);
    const plossVal = numOrNull(lat.policy_loss);
    const evarVal = numOrNull(lat.explained_variance);
    const entVal = numOrNull(lat.entropy);
    document.getElementById('kElo').textContent = eloVal != null ? Math.round(eloVal).toLocaleString() : '-';
    document.getElementById('kVloss').textContent = vlossVal != null ? vlossVal.toFixed(2) : '-';
    document.getElementById('kPloss').textContent = plossVal != null ? plossVal.toFixed(4) : '-';
    document.getElementById('kEvar').textContent = evarVal != null ? evarVal.toFixed(3) : '-';
    document.getElementById('kEnt').textContent = entVal != null ? entVal.toFixed(3) : '-';
    document.getElementById('kTurn').textContent = turnVal != null ? turnVal.toFixed(2) + 'T' : '-';
    document.getElementById('trainAgo').textContent = t.exists
      ? `${stepVal ? stepVal.toLocaleString() + ' steps · ' : ''}${t.updated_ago_s}s 전 갱신`
      : '기록 없음';
    updateCharts(t.rows || []);

    // Models
    const mHtml = (d.models || []).slice(0, 8).map(m =>
      `<tr><td><code>${m.name}</code></td><td title="${m.params != null ? m.params.toLocaleString() + ' params' : ''}">${fmtParams(m.params)}</td><td>${m.size_kb} KB</td><td class="muted">${m.mtime}</td></tr>`
    ).join('');
    document.getElementById('modelRows').innerHTML = mHtml || '<tr><td colspan="4" class="muted">모델 없음</td></tr>';

    // Commits
    const cHtml = (d.commits || []).map(c =>
      `<div class="commit"><code>${c.hash}</code><span style="flex:1">${c.subject}</span><span class="ago">${c.ago}</span></div>`
    ).join('');
    document.getElementById('commitList').innerHTML = cHtml || '<div class="muted">커밋 없음</div>';

    // Traces
    const trHtml = (d.traces || []).map(tr =>
      `<tr><td class="muted">${traceTime(tr.ts)}</td><td><code>${baseName(tr.model).slice(0,24)}</code></td><td>${tr.action ?? '-'}</td><td>${tr.latency_ms ? tr.latency_ms.toFixed(1)+'ms' : '-'}</td></tr>`
    ).join('');
    document.getElementById('traceRows').innerHTML = trHtml || '<tr><td colspan="4" class="muted">최근 라이브 기록 없음</td></tr>';
  } catch (e) {
    console.error(e);
  }
}
refresh();
setInterval(refresh, 3000);
</script>
</body>
</html>
"""


def make_handler(bridge_url: str, log_dir: Path = ROOT / "logs"):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # quiet

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: dict[str, Any]) -> None:
            self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _same_origin(self) -> bool:
            """Any web page can POST to localhost, and here a POST changes the model: accept only our own page.

            Requests without an Origin come from scripts, not from pages. The host must be an address, so that a
            foreign domain name pointed at this machine is refused as well.
            """
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            try:
                name = urlsplit(f"//{host}").hostname or ""
                if name != "localhost":
                    ipaddress.ip_address(name)
            except ValueError:
                return False
            return origin is None or origin == f"http://{host}"

        def _read_json(self) -> dict[str, Any] | None:
            """The request body, {} if there is none, None if it is not a JSON object."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if not 0 <= length <= MAX_BODY:
                    return None
                raw = self.rfile.read(length)
                body = json.loads(raw.decode("utf-8")) if raw.strip() else {}
            except ValueError:
                return None
            return body if isinstance(body, dict) else None

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            body = self._read_json()
            if not self._same_origin():
                self._json(403, {"ok": False, "error": "다른 사이트에서 온 요청은 받지 않습니다."})
            elif body is None:
                self._json(400, {"ok": False, "error": "요청 본문이 올바른 JSON 객체가 아닙니다."})
            elif path == "/api/reload-model":
                self._json(*_reload_model(bridge_url, body.get("model")))
            else:
                self._json(404, {"ok": False, "error": "not found"})

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/status":
                payload = {
                    "bridge": _fetch_bridge_health(bridge_url),
                    "training": _read_training_history(log_dir),
                    "models": _list_models(),
                    "onnx_models": [p.name for p in _onnx_models()],
                    "commits": _recent_commits(),
                    "traces": _recent_traces(),
                }
                self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")
            elif path == "/img/training_curve.png":
                fp = log_dir / "training_curve.png"
                if fp.exists():
                    self._send(200, fp.read_bytes(), "image/png")
                else:
                    self._send(404, b"not found", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="FGAgent Mission Control Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--bridge-url", default="http://127.0.0.1:8765")
    parser.add_argument("--log-dir", default="logs", help="--log-dir of the train.py run to show")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.bridge_url, ROOT / args.log_dir))
    print(f"FGAgent Mission Control running at http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
