"""A page on this PC with which a person makes the game data and puts it on GitHub, without an agent and without commands.

    python -m harness.data_page     # or a double click on launch_game_data.bat

It only runs `harness.game_data` and the tests that read the files as the app does. Nothing goes out before these tests have passed for
that bundle and the button for it was pressed twice. The page can only be opened on this PC.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import game_data as gd

PAGE = Path(__file__).with_name("assets") / "data_page.html"
PORT = 8770
RELEASE = f"https://github.com/{gd.REPOSITORY}/releases/download/{gd.TAG}/{gd.VERSION}"
CHECKED = "checked.json"  # the sum of the bundle whose tests have passed
LINES = 400
APP_TESTS = ("*JapanesePartsTest", "*GameDataStoreTest")
STEP = re.compile(r"\[(\d+)/(\d+)\] (.+)")
LEFT_OUT = re.compile(r"LEFT OUT, the app does not know it: (.+?)\. ")
AGAIN = re.compile(r"update --from (\d+)")


def java() -> dict[str, str]:
    """Where Java and Android are, as `scripts/build_release.ps1` looks for them"""
    found = dict(os.environ)
    if not found.get("JAVA_HOME") and (jdks := sorted(glob.glob(str(Path.home() / ".jdks" / "*21*")))):
        found["JAVA_HOME"] = jdks[-1]
    if not found.get("ANDROID_HOME"):
        local = os.environ.get("LOCALAPPDATA", "")
        places = [f"{local}/Android/Sdk", *glob.glob(f"{local}/Packages/Claude_*/LocalCache/Local/Android/Sdk*")]
        found["ANDROID_HOME"] = next((p for p in places if Path(p, "build-tools").is_dir()), "")
    return found


def commands(action: str, start: int = 1) -> list[list[str]]:
    python = [sys.executable, "-X", "utf8", "-u", "-m"]
    data = [*python, "harness.game_data"]
    gradle = str(gd.ROOT / "android" / ("gradlew.bat" if os.name == "nt" else "gradlew"))
    return {
        "look": [[*data, "status"]],
        "make": [[*data, "update", "--from", str(start)], [*data, "pack"]],
        "check": [[*python, "pytest", "-q", "tests/test_game_data.py", "tests/test_japan.py"],
                  [gradle, "--console=plain", ":app:testCiUnitTest", "--rerun", *(part for name in APP_TESTS for part in ("--tests", name))]],
        "publish": [[*data, "publish"]],
    }[action]


def published() -> dict[str, Any] | None:
    """What the apps find now"""
    try:
        with urllib.request.urlopen(urllib.request.Request(RELEASE, headers={"User-Agent": gd.AGENT}), timeout=15) as answer:
            return json.load(answer)
    except (urllib.error.URLError, TimeoutError, ValueError):
        return None


class Desk:
    """One thing at a time"""

    def __init__(self, out: Path = gd.OUT) -> None:
        self.out = out
        self.lock = threading.Lock()
        self.action = ""  # what runs now
        self.last: dict[str, Any] = {}  # how the last one ended
        self.lines: list[str] = []
        self.step: list[Any] = []
        self.left_out: list[str] = []  # effects of skills that the app can't follow yet
        self.again = 1
        self.is_new: bool | None = None
        self.online = published()

    def offer(self) -> dict[str, Any] | None:
        """The bundle that is here and not on GitHub yet"""
        file = self.out / gd.VERSION
        found = gd._json(file) if file.exists() else None
        return found if found and found["version"] > (self.online or {}).get("version", 0) else None

    def is_checked(self) -> bool:
        file, offer = self.out / CHECKED, self.offer()
        return bool(offer and file.exists() and gd._json(file) == offer["sha256"])

    def state(self) -> dict[str, Any]:
        return {"action": self.action, "last": self.last, "step": self.step, "log": self.lines[-60:], "leftOut": self.left_out, "again": self.again, "isNew": self.is_new,
                "online": self.online, "offer": self.offer(), "isChecked": self.is_checked()}

    def start(self, action: str, note: str = "") -> str:
        """Returns why it can't be done, or nothing"""
        with self.lock:
            if self.action:
                return "다른 일을 하는 중입니다"
            if action in ("check", "publish") and not self.offer():
                return "올릴 묶음이 없습니다"
            if action == "publish":
                if not self.is_checked():
                    return "확인을 먼저 통과해야 합니다"
                if note.strip():
                    offer = gd._json(self.out / gd.VERSION) | {"summary": note.strip()[:80]}
                    (self.out / gd.VERSION).write_text(json.dumps(offer, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
            self.action, self.lines, self.step = action, [], []
            if action == "make":
                self.left_out = []
        threading.Thread(target=self._run, args=(action, commands(action, self.again if action == "make" else 1)), daemon=True).start()
        return ""

    def _run(self, action: str, todo: list[list[str]]) -> None:
        sha = (self.offer() or {}).get("sha256")
        is_good = True
        try:
            for command in todo:
                folder = gd.ROOT / "android" if "gradlew" in command[0] else gd.ROOT
                run = subprocess.Popen(command, cwd=folder, env=java(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, encoding="utf-8", errors="replace")
                for line in run.stdout or ():
                    self._hear(line.rstrip())
                if run.wait():
                    is_good = False
                    break
            if is_good and action == "make":
                self.again, self.is_new = 1, False
            if is_good and action == "check":
                (self.out / CHECKED).write_text(json.dumps(sha), encoding="utf-8")
            if is_good and action == "publish":
                # GitHub shows the old one for a moment
                self.online = gd._json(self.out / gd.VERSION)
        except Exception as error:  # the page has to say it, or it would wait for ever
            self._hear(f"{type(error).__name__}: {error}")
            is_good = False
        self.last, self.action = {"action": action, "isGood": is_good}, ""

    def _hear(self, line: str) -> None:
        if not line:
            return
        self.lines = [*self.lines, line][-LINES:]
        if found := STEP.match(line):
            self.step = [int(found[1]), int(found[2]), found[3]]
        if found := AGAIN.search(line):
            self.again = int(found[1])
        if found := LEFT_OUT.match(line):
            self.left_out.append(found[1])
        if line in ("There is something new", "Nothing is new"):
            self.is_new = line == "There is something new"


def handler(desk: Desk, token: str, port: int) -> type[BaseHTTPRequestHandler]:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _is_ours(self) -> bool:
            """Other pages in the browser can reach this address too"""
            return self.headers.get("Host") in hosts

        def do_GET(self) -> None:
            if not self._is_ours():
                self._answer(403, b"{}")
            elif self.path == "/":
                self._answer(200, PAGE.read_bytes().replace(b"__TOKEN__", token.encode()), "text/html")
            elif self.path == "/state":
                self._answer(200, json.dumps(desk.state(), ensure_ascii=False).encode())
            else:
                self._answer(404, b"{}")

        def do_POST(self) -> None:
            # Also if it is refused: Windows cuts the connection if something stays unread
            body = self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000))
            if not self._is_ours() or not secrets.compare_digest(self.headers.get("X-Token", ""), token):
                self._answer(403, b"{}")
                return
            asked = json.loads(body or b"{}")
            if asked.get("action") not in ("look", "make", "check", "publish"):
                self._answer(404, b"{}")
                return
            problem = desk.start(asked["action"], str(asked.get("note", "")))
            self._answer(409 if problem else 200, json.dumps({"problem": problem}, ensure_ascii=False).encode())

        def log_message(self, *_: Any) -> None:
            pass

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows a second one would open beside the first


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m harness.data_page", description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    address = f"http://127.0.0.1:{args.port}/"
    try:
        server = Server(("127.0.0.1", args.port), handler(Desk(), secrets.token_urlsafe(24), args.port))
    except OSError:
        print(f"이미 열려 있습니다: {address}")
        webbrowser.open(address)
        return
    print(f"{address}\n이 창을 닫으면 끝납니다.")
    if not args.no_browser:
        webbrowser.open(address)
    server.serve_forever()


if __name__ == "__main__":
    main()
