"""FGAgent Mission Control — Real-time Web Monitoring Dashboard.

Serves a dark-mode, auto-refreshing dashboard on http://127.0.0.1:8768 showing:
  - Bridge server health & active ONNX model (/v1/health)
  - Live training metrics & curve (logs/training_history.csv, logs/training_curve.png)
  - Available models (.zip / .onnx) & sizes
  - Latest live battle overlay image (debug_run2/)
  - Recent decision traces (traces_live/)
  - Recent git commits & project status

Usage:
    python dashboard.py --port 8768
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import subprocess
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent


def _fetch_bridge_health(bridge_url: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{bridge_url.rstrip('/')}/v1/health", timeout=1.5) as r:
            return {"online": True, **json.loads(r.read().decode("utf-8"))}
    except Exception as exc:
        return {"online": False, "error": str(exc)}


def _read_training_history(limit: int = 80) -> dict[str, Any]:
    csv_path = ROOT / "logs" / "training_history.csv"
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
    tail = rows[-limit:] if len(rows) > limit else rows
    latest = rows[-1] if rows else {}
    mtime = csv_path.stat().st_mtime
    return {
        "exists": True,
        "total_rows": len(rows),
        "latest": latest,
        "updated_ago_s": round(max(0.0, time.time() - mtime), 1),
        "rows": tail,
    }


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
                    "mtime": time.strftime("%H:%M:%S", time.localtime(st.st_mtime)),
                }
            )
    return items[:16]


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


def _latest_overlay_path(watch_dir: Path) -> Path | None:
    if not watch_dir.exists():
        return None
    candidates = list(watch_dir.rglob("*_overlay.png")) + list(watch_dir.rglob("nav_*.png")) + list(watch_dir.rglob("turn_*_battle.png"))
    if not candidates:
        candidates = list(watch_dir.rglob("*.png"))
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


HTML_PAGE = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>FGAgent Mission Control</title>
<style>
  :root {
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
  img.preview { width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #070a10; display: block; }
  .muted { color: var(--muted); font-size: 12px; }
  .commit { padding: 6px 0; border-bottom: 1px solid #1d2738; font-size: 12px; display: flex; gap: 8px; align-items: baseline; }
  .commit:last-child { border-bottom: none; }
  .ago { color: var(--muted); font-size: 11px; white-space: nowrap; }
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
  <div class="card wide">
    <h2>📈 최신 학습 커브 & 지표 <span class="muted" id="trainAgo"></span></h2>
    <div class="kpis">
      <div class="kpi"><div class="lbl">최근 스텝</div><div class="val cyan" id="kStep">-</div></div>
      <div class="kpi"><div class="lbl">최근 승률</div><div class="val green" id="kWin">-</div></div>
      <div class="kpi"><div class="lbl">평균 클리어 턴</div><div class="val amber" id="kTurn">-</div></div>
      <div class="kpi"><div class="lbl">최근 리워드</div><div class="val" id="kRew">-</div></div>
    </div>
    <img id="curveImg" class="preview" src="/img/training_curve.png" alt="Training curve" onerror="this.style.display='none'" />
  </div>

  <div class="card">
    <h2>👁️ 라이브 하네스 화면 <span class="muted" id="overlayName"></span></h2>
    <img id="overlayImg" class="preview" src="/img/latest_overlay.png" alt="No overlay yet" onerror="this.alt='아직 캡처 없음'" />
    <div class="muted" style="margin-top:8px;">
      상세 오버레이 뷰어: <a href="http://127.0.0.1:8767" target="_blank" style="color:var(--accent);">localhost:8767</a>
    </div>
  </div>

  <div class="card">
    <h2>🧠 브릿지 서버 & 보유 모델</h2>
    <div id="bridgeInfo" class="muted" style="margin-bottom:8px;">-</div>
    <table>
      <thead><tr><th>모델 파일</th><th>크기</th><th>수정 시각</th></tr></thead>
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
      ? 'Bridge ON · ' + (b.model || 'loaded')
      : 'Bridge OFF';
    document.getElementById('bridgeInfo').innerHTML = b.online
      ? `활성 모델: <code>${b.model || '-'}</code> · 백엔드: <code>${b.backend || '-'}</code> · 서번트 DB: <code>${b.servants_indexed ?? '-'}</code>기`
      : '브릿지 서버(8765) 연결 안 됨';

    // Training
    const t = d.training || {};
    const lat = t.latest || {};
    const stepVal = lat.step ?? lat.timesteps;
    const winVal = lat.win_rate_pct ?? (lat.win_rate ? Number(lat.win_rate) * 100 : null);
    const turnVal = lat.avg_clear_turn ?? lat.avg_turns;
    const rewVal = lat.avg_reward ?? lat.mean_reward;
    document.getElementById('kStep').textContent = stepVal ? Number(stepVal).toLocaleString() : '-';
    document.getElementById('kWin').textContent = winVal != null ? Number(winVal).toFixed(1) + '%' : '-';
    document.getElementById('kTurn').textContent = turnVal ? Number(turnVal).toFixed(2) + 'T' : '-';
    document.getElementById('kRew').textContent = rewVal ? Number(rewVal).toFixed(2) : '-';
    document.getElementById('trainAgo').textContent = t.exists ? `${t.updated_ago_s}s 전 갱신` : '기록 없음';

    // Models
    const mHtml = (d.models || []).slice(0, 8).map(m =>
      `<tr><td><code>${m.name}</code></td><td>${m.size_kb} KB</td><td class="muted">${m.mtime}</td></tr>`
    ).join('');
    document.getElementById('modelRows').innerHTML = mHtml || '<tr><td colspan="3" class="muted">모델 없음</td></tr>';

    // Commits
    const cHtml = (d.commits || []).map(c =>
      `<div class="commit"><code>${c.hash}</code><span style="flex:1">${c.subject}</span><span class="ago">${c.ago}</span></div>`
    ).join('');
    document.getElementById('commitList').innerHTML = cHtml || '<div class="muted">커밋 없음</div>';

    // Traces
    const trHtml = (d.traces || []).map(tr =>
      `<tr><td class="muted">${(tr.ts||'').slice(11,19)}</td><td><code>${(tr.model||'').slice(0,18)}</code></td><td>${tr.action ?? '-'}</td><td>${tr.latency_ms ? tr.latency_ms.toFixed(1)+'ms' : '-'}</td></tr>`
    ).join('');
    document.getElementById('traceRows').innerHTML = trHtml || '<tr><td colspan="4" class="muted">최근 라이브 기록 없음</td></tr>';

    // Images cache-bust every tick
    const bust = Date.now();
    const curve = document.getElementById('curveImg');
    curve.style.display = 'block';
    curve.src = '/img/training_curve.png?t=' + bust;
    document.getElementById('overlayImg').src = '/img/latest_overlay.png?t=' + bust;
    document.getElementById('overlayName').textContent = d.overlay_name || '';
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


def make_handler(bridge_url: str, watch_dir: Path):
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

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/" or path == "/index.html":
                self._send(200, HTML_PAGE.encode("utf-8"), "text/html; charset=utf-8")
            elif path == "/api/status":
                ov = _latest_overlay_path(watch_dir)
                payload = {
                    "bridge": _fetch_bridge_health(bridge_url),
                    "training": _read_training_history(),
                    "models": _list_models(),
                    "commits": _recent_commits(),
                    "traces": _recent_traces(),
                    "overlay_name": ov.name if ov else "",
                }
                self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")
            elif path == "/img/training_curve.png":
                fp = ROOT / "logs" / "training_curve.png"
                if fp.exists():
                    self._send(200, fp.read_bytes(), "image/png")
                else:
                    self._send(404, b"not found", "text/plain")
            elif path == "/img/latest_overlay.png":
                ov = _latest_overlay_path(watch_dir)
                if ov and ov.exists():
                    self._send(200, ov.read_bytes(), "image/png")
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
    parser.add_argument("--watch-dir", default="debug_run2")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.bridge_url, ROOT / args.watch_dir))
    print(f"FGAgent Mission Control running at http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
