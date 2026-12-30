"""Tests for Mission Control (`dashboard.py`). No test talks to the real bridge."""
from __future__ import annotations

import http.client
import json
import os
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from server import dashboard
from server.dashboard import make_handler

DEAD_BRIDGE = "http://127.0.0.1:1"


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
def port(root):
    with serve(make_handler(DEAD_BRIDGE)) as port:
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
    assert "모델 교체" in page.decode()

    status, d = call(port, "GET", "/api/status")
    assert status == 200 and d["bridge"]["online"] is False
    assert {"training", "models", "commits", "traces"} <= d.keys()
    assert d["onnx_models"] == ["a.onnx"]


def test_every_onnx_model_can_be_chosen(root, port):
    for i in range(20):  # the table of models is cut off, the dropdown must not be
        (root / "models" / f"m{i}.onnx").write_bytes(b"m")
    d = call(port, "GET", "/api/status")[1]
    assert len(d["models"]) == 16 and len(d["onnx_models"]) == 21


# ---------- model ----------


@pytest.mark.parametrize("body, status", [
    (None, 400), ({}, 400), ({"model": ""}, 400), ({"model": 7}, 400), (b"{oops", 400), ([1], 400),
    ({"model": "nope.onnx"}, 404), ({"model": "b.zip"}, 404), ({"model": "../secret.onnx"}, 404),
])
def test_reload_rejects_bad_models(root, bridge, body, status):
    url, seen = bridge
    with serve(make_handler(url)) as port:
        got, d = call(port, "POST", "/api/reload-model", body)
        assert got == status and d["ok"] is False and d["error"]
        assert not seen
        assert call(port, "GET", "/api/status")[0] == 200  # still alive


def test_reload_is_passed_to_the_bridge(root, bridge):
    url, seen = bridge
    (root / "models" / "broken.onnx").write_bytes(b"x")
    with serve(make_handler(url + "/")) as port:
        status, d = call(port, "POST", "/api/reload-model", {"model": "a.onnx"})
        assert status == 200 and d["ok"] and d["bridge"]["status"] == "reloaded"
        assert seen == [("/v1/reload", {"model": str(root / "models" / "a.onnx")})]
        status, d = call(port, "POST", "/api/reload-model", {"model": "broken.onnx"})
        assert status == 502 and "bad obs" in d["error"]


def test_reload_without_a_bridge(port):
    status, d = call(port, "POST", "/api/reload-model", {"model": "a.onnx"})
    assert status == 502 and d["ok"] is False


def test_other_sites_cannot_control(root, bridge):
    url, seen = bridge
    with serve(make_handler(url)) as port:
        reload = ("POST", "/api/reload-model", {"model": "a.onnx"})
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"},
                        {"Host": f"evil.example:{port}", "Origin": f"http://evil.example:{port}"}):
            assert call(port, *reload, headers)[0] == 403
        assert not seen
        assert call(port, *reload, {"Origin": f"http://127.0.0.1:{port}"})[0] == 200 and len(seen) == 1
