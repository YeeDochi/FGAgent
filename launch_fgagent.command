#!/bin/bash
# macOS version of launch_fgagent.bat: double-click in Finder, Ctrl+C stops the servers it started.
cd "$(dirname "$0")" || exit 1
PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  echo "가상환경이 없습니다: uv venv --python 3.14 .venv && uv pip install -r requirements.txt"
  exit 1
fi

trap 'kill $(jobs -p) 2>/dev/null' EXIT
trap 'exit 0' INT TERM HUP

start() {  # port, script, args...
  local port=$1; shift
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null; then
    echo "포트 $port: 이미 사용 중이라 건너뜁니다"
  else
    "$PY" "$@" --host 127.0.0.1 --port "$port" &
  fi
}

start 8765 bridge_server.py --model models/fgo_sim_token_v1_best.onnx --to-the-end --record-dir traces_live
start 8767 live_viewer.py --dir debug_run2
start 8768 dashboard.py --bridge-url http://127.0.0.1:8765 --watch-dir debug_run2

sleep 2
open http://127.0.0.1:8768
echo "대시보드: http://127.0.0.1:8768 (종료: Ctrl+C)"
wait
