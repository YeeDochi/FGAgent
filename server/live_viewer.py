"""Lightweight live monitor web UI for `harness --save-frames <dir>`.

Polls `<dir>` every second and displays the latest annotated recognition overlay PNG
alongside the latest AI decision JSON — designed to sit cleanly beneath an emulator window.

Usage:
    python -m server.live_viewer --dir debug_run2 --port 8767
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>FGAgent 실시간 인식 모니터</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --ink:#f1f5f9; --dim:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; }
  * { box-sizing:border-box; margin:0; padding:0; }
  body { background:var(--bg); color:var(--ink); font:14px/1.45 "Malgun Gothic",system-ui,sans-serif; height:100vh; display:grid; grid-template-columns:1.6fr 1fr; gap:10px; padding:10px; overflow:hidden; }
  .panel { background:var(--card); border-radius:8px; padding:10px; display:flex; flex-direction:column; min-height:0; }
  .head { display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; font-weight:700; font-size:13px; color:var(--accent); }
  .badge { background:#0ea5e922; color:var(--accent); padding:2px 8px; border-radius:99px; font-size:12px; font-weight:600; }
  .img-wrap { flex:1; display:flex; align-items:center; justify-content:center; min-height:0; background:#020617; border-radius:6px; overflow:hidden; }
  img { max-width:100%; max-height:100%; object-fit:contain; }
  .log { flex:1; overflow-y:auto; display:flex; flex-direction:column; gap:6px; }
  .act { background:#0f172a; border-left:3px solid var(--ok); padding:6px 10px; border-radius:4px; font-size:13px; }
  .act.oc { border-left-color:var(--warn); }
  .act.card { border-left-color:var(--accent); }
  .meta { color:var(--dim); font-size:12px; margin-bottom:6px; }
  .empty { color:var(--dim); text-align:center; padding:24px; }
</style>
</head>
<body>
  <div class="panel">
    <div class="head"><span>실시간 화면 인식 오버레이</span><span id="imgName" class="badge">대기 중...</span></div>
    <div class="img-wrap"><img id="overlay" alt="waiting for overlay..."></div>
  </div>
  <div class="panel">
    <div class="head"><span>최신 AI 판단 로그</span><span id="turnBadge" class="badge">-</span></div>
    <div id="meta" class="meta">프레임 대기 중...</div>
    <div id="actions" class="log"><div class="empty">하네스가 턴을 진행하면 자동으로 표시됩니다.</div></div>
  </div>
<script>
let lastImg = "", lastJson = "";
function fmtAction(a) {
  if (a.type === "order_change") return {cls:"oc", txt:`[오더체인지] 전열 ${a.front_idx} ↔ 후열 ${a.back_idx} (${Math.round((a.confidence||0)*100)}%)`};
  if (a.type === "servant_skill") return {cls:"", txt:`[서번트 스킬] S${a.servant_idx} 스킬${a.skill_idx+1}${a.ally_target_idx!=null?` → 아군${a.ally_target_idx}`:""} (${Math.round((a.confidence||0)*100)}%)`};
  if (a.type === "master_skill") return {cls:"", txt:`[마스터 스킬] 스킬${a.skill_idx+1}${a.ally_target_idx!=null?` → 아군${a.ally_target_idx}`:""} (${Math.round((a.confidence||0)*100)}%)`};
  if (a.type === "set_target") return {cls:"oc", txt:`[타겟 변경] 적 #${a.enemy_idx}`};
  if (a.type === "card_chain") {
    const cs = (a.cards||[]).map(c => c.kind === "np" ? `★보구(S${c.servant_idx})` : `카드#${c.hand_idx}`).join(" → ");
    return {cls:"card", txt:`[카드 체인] ${cs}`};
  }
  return {cls:"", txt:JSON.stringify(a)};
}
async function poll() {
  try {
    const r = await fetch("/api/latest");
    const d = await r.json();
    if (d.image && d.image_key !== lastImg) {
      lastImg = d.image_key;
      document.getElementById("overlay").src = "/img/" + encodeURIComponent(d.image) + "?t=" + d.image_mtime;
      document.getElementById("imgName").textContent = d.image;
    }
    if (d.json_key && d.json_key !== lastJson) {
      lastJson = d.json_key;
      const j = d.turn_data || {};
      const calls = j.calls || [];
      const latest = calls[calls.length - 1] || {};
      const req = latest.request || {};
      const resp = latest.response || {};
      document.getElementById("turnBadge").textContent = `Turn ${req.turn || "?"} | Wave ${req.wave || "?"}/${req.total_waves || "?"}`;
      const enemies = (req.enemies||[]).filter(e=>e.alive!==false).map(e=>`${e.name}(${e.class_name}, 차지${e.charge}/${e.charge_max})`).join(", ");
      document.getElementById("meta").textContent = `적: ${enemies || "-"} | 추론: ${resp.latency_ms ?? "-"} ms`;
      const box = document.getElementById("actions");
      box.innerHTML = "";
      for (const a of (resp.actions || [])) {
        const f = fmtAction(a);
        const div = document.createElement("div");
        div.className = "act " + f.cls;
        div.textContent = f.txt;
        box.appendChild(div);
      }
      if (!(resp.actions||[]).length) box.innerHTML = '<div class="empty">표시할 액션 없음</div>';
    }
  } catch (e) {}
}
poll();
setInterval(poll, 1000);
</script>
</body>
</html>
"""


def make_handler(watch_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                raw = HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path == "/api/latest":
                imgs = []
                if watch_dir.exists():
                    imgs = sorted(
                        list(watch_dir.rglob("*_overlay.png")) + list(watch_dir.rglob("nav_*.png")),
                        key=lambda p: p.stat().st_mtime,
                    )
                jsons = sorted(watch_dir.rglob("turn_*.json"), key=lambda p: p.stat().st_mtime) if watch_dir.exists() else []
                body = {"image": None, "image_mtime": 0, "image_key": "", "json_key": "", "turn_data": None}
                if imgs:
                    p = imgs[-1]
                    rel = p.relative_to(watch_dir).as_posix()
                    mt = int(p.stat().st_mtime * 1000)
                    body["image"] = rel
                    body["image_mtime"] = mt
                    body["image_key"] = f"{rel}:{mt}"
                if jsons:
                    jp = jsons[-1]
                    jrel = jp.relative_to(watch_dir).as_posix()
                    mt = int(jp.stat().st_mtime * 1000)
                    body["json_key"] = f"{jrel}:{mt}"
                    try:
                        body["turn_data"] = json.loads(jp.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if path.startswith("/img/"):
                from urllib.parse import unquote
                rel = unquote(path[5:]).lstrip("/")
                base = watch_dir.resolve()
                fp = (base / rel).resolve()
                if fp.is_relative_to(base) and fp.exists() and fp.is_file():
                    raw = fp.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
            self.send_response(404)
            self.end_headers()

        def log_message(self, fmt: str, *args) -> None:
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Live overlay viewer for harness --save-frames")
    parser.add_argument("--dir", type=str, default="debug_run2")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    watch_dir = Path(args.dir)
    watch_dir.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(watch_dir))
    print(f"[LiveViewer] http://{args.host}:{args.port} (watching {watch_dir.resolve()})")
    server.serve_forever()


if __name__ == "__main__":
    main()
