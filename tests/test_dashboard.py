"""Tests for Mission Control (`dashboard.py`). No test starts the real harness or talks to the real bridge."""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from server import dashboard
from server.dashboard import LOG_LINES, HarnessRunner, make_handler

DEAD_BRIDGE = "http://127.0.0.1:1"
PNG = b"\x89PNG\r\n\x1a\n"


@contextmanager
def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def call(port, method, path, body=None, headers=None):
    """(status, body): parsed if it is JSON, else the raw bytes."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        raw = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        conn.request(method, path, raw, headers or {})
        res = conn.getresponse()
        data = res.read()
        return res.status, json.loads(data) if "json" in res.getheader("Content-Type", "") else data
    finally:
        conn.close()


def wait_for(condition, timeout=15.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A project folder of its own, with two models."""
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "a.onnx").write_bytes(b"a")
    (tmp_path / "models" / "b.zip").write_bytes(b"b")
    (tmp_path / "secret.onnx").write_bytes(b"s")
    monkeypatch.setattr(dashboard, "ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def runner(root):
    beat = root / "beat"
    runner = HarnessRunner({
        "battle": ["-c", "import sys; print('전투 시작'); print('경고', file=sys.stderr); sys.exit(3)"],
        "farm": ["-c", "import time\nprint('파밍', flush=True)\n"
                       f"while True:\n    open({str(beat)!r}, 'a').write('x'); time.sleep(0.02)"],
        "chatty": ["-c", "for i in range(500): print(i)"],
    })
    yield runner
    runner.stop()


@pytest.fixture
def port(root, runner):
    with serve(make_handler(DEAD_BRIDGE, root / "frames", runner)) as port:
        yield port


@pytest.fixture
def bridge():
    """A bridge that accepts a.onnx only. `.seen` holds the requests."""
    seen = []

    class Bridge(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            ok = os.path.basename(body["model"]) == "a.onnx"
            raw = json.dumps({"status": "reloaded", **body} if ok else {"error": "reload_failed", "detail": "bad obs"})
            self.send_response(200 if ok else 500)
            self.end_headers()
            self.wfile.write(raw.encode())

    with serve(Bridge) as port:
        yield f"http://127.0.0.1:{port}", seen


def test_page_and_status(port):
    status, page = call(port, "GET", "/")
    assert status == 200
    for text in ("모델 교체", "▶ 전투 1판", "▶ 파밍 1바퀴", "■ 정지", 'id="harnessLog"', 'id="unknownCard" hidden'):
        assert text in page.decode()

    status, d = call(port, "GET", "/api/status")
    assert status == 200 and d["bridge"]["online"] is False
    assert {"training", "models", "commits", "traces", "overlay_name"} <= d.keys()
    assert d["onnx_models"] == ["a.onnx"]
    assert d["unknown_screens"] == {"count": 0, "latest": None}


def test_every_onnx_model_can_be_chosen(root, port):
    for i in range(20):  # the table of models is cut off, the dropdown must not be
        (root / "models" / f"m{i}.onnx").write_bytes(b"m")
    d = call(port, "GET", "/api/status")[1]
    assert len(d["models"]) == 16 and len(d["onnx_models"]) == 21


def test_unknown_screens(root, port):
    assert call(port, "GET", "/img/latest_unknown.png")[0] == 404
    folder = root / "unknown_screens"
    folder.mkdir()
    for name, age in (("unknown_new_farm.png", 10), ("unknown_old_story.png", 99)):
        (folder / name).write_bytes(PNG + name.encode())
        os.utime(folder / name, (time.time() - age,) * 2)
    (folder / "notes.txt").write_text("x")

    unknown = call(port, "GET", "/api/status")[1]["unknown_screens"]
    assert unknown["count"] == 2 and unknown["latest"]["name"] == "unknown_new_farm.png" and unknown["latest"]["time"]
    assert call(port, "GET", "/img/latest_unknown.png?t=1") == (200, PNG + b"unknown_new_farm.png")


# ---------- model ----------


@pytest.mark.parametrize("body, status", [
    (None, 400), ({}, 400), ({"model": ""}, 400), ({"model": 7}, 400), (b"{oops", 400), ([1], 400),
    ({"model": "nope.onnx"}, 404), ({"model": "b.zip"}, 404), ({"model": "../secret.onnx"}, 404),
])
def test_reload_rejects_bad_models(root, runner, bridge, body, status):
    url, seen = bridge
    with serve(make_handler(url, root, runner)) as port:
        got, d = call(port, "POST", "/api/reload-model", body)
        assert got == status and d["ok"] is False and d["error"]
        assert not seen
        assert call(port, "GET", "/api/harness/log")[0] == 200  # still alive


def test_reload_is_passed_to_the_bridge(root, runner, bridge):
    url, seen = bridge
    (root / "models" / "broken.onnx").write_bytes(b"x")
    with serve(make_handler(url + "/", root, runner)) as port:
        status, d = call(port, "POST", "/api/reload-model", {"model": "a.onnx"})
        assert status == 200 and d["ok"] and d["bridge"]["status"] == "reloaded"
        assert seen == [("/v1/reload", {"model": str(root / "models" / "a.onnx")})]
        status, d = call(port, "POST", "/api/reload-model", {"model": "broken.onnx"})
        assert status == 502 and "bad obs" in d["error"]


def test_reload_without_a_bridge(port):
    status, d = call(port, "POST", "/api/reload-model", {"model": "a.onnx"})
    assert status == 502 and d["ok"] is False


# ---------- harness ----------


def test_harness_commands():
    common = "--save-frames debug_run2 --log-level normal --execute"
    assert {k: " ".join(v) for k, v in dashboard.HARNESS_COMMANDS.items()} == {
        "battle": f"-m harness --config harness_config.json run {common}",
        "farm": f"-m harness --config harness_config.json farm --runs 1 {common}",
    }


def test_idle_harness(port):
    assert call(port, "GET", "/api/harness/log") == (200, {"running": False, "command": "", "lines": []})
    assert call(port, "POST", "/api/harness/stop") == (200, {"ok": True, "stopped": False})
    for body in (None, {"mode": "rm"}, {"mode": ["farm"]}):
        assert call(port, "POST", "/api/harness/start", body)[0] == 400


def test_harness_output_and_exit_code(port):
    assert call(port, "POST", "/api/harness/start", {"mode": "battle"})[0] == 200
    wait_for(lambda: "코드 3" in call(port, "GET", "/api/harness/log")[1]["lines"][-1])
    d = call(port, "GET", "/api/harness/log")[1]
    assert d["running"] is False and d["command"].startswith("python -c")
    assert {"전투 시작", "경고"} <= set(d["lines"])


def test_only_one_harness_and_stop_ends_it(root, port):
    beat = root / "beat"
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        call(port, "POST", "/api/harness/start", {"mode": "farm"})[0])) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [200, 409, 409, 409]
    wait_for(beat.exists)
    d = call(port, "GET", "/api/harness/log")[1]
    assert d["running"] is True and "파밍" in d["lines"]

    assert call(port, "POST", "/api/harness/stop") == (200, {"ok": True, "stopped": True})
    assert call(port, "GET", "/api/harness/log")[1]["running"] is False
    time.sleep(0.2)
    size = beat.stat().st_size
    time.sleep(0.3)
    assert beat.stat().st_size == size  # python.exe of a venv only starts the process that does the work
    assert call(port, "POST", "/api/harness/start", {"mode": "battle"})[0] == 200


def test_log_keeps_the_last_lines(runner):
    runner.start("chatty")
    wait_for(lambda: "종료" in runner.snapshot()["lines"][-1])
    lines = runner.snapshot()["lines"]
    assert len(lines) == LOG_LINES == 120 and lines[-2] == "499"


def test_other_sites_cannot_control(port):
    start = ("POST", "/api/harness/start", {"mode": "farm"})
    for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"},
                    {"Host": f"evil.example:{port}", "Origin": f"http://evil.example:{port}"}):
        assert call(port, *start, headers)[0] == 403
    assert call(port, "GET", "/api/harness/log")[1]["command"] == ""
    assert call(port, "POST", "/api/harness/stop", {}, {"Origin": f"http://127.0.0.1:{port}"})[0] == 200
