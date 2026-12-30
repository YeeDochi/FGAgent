"""Asking a command what it does must not make it do it: most of them write over the files of the app."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
COMMANDS = sorted(".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__main__") for path in (ROOT / "harness").rglob("*.py")
                  if re.search(r'^if __name__ == "__main__":', path.read_text(encoding="utf-8"), re.MULTILINE))
# Runs a command that is stopped as soon as it wants to change a file or to download something
WATCHED = """
import os, platform, runpy, sys

# Some libraries ask for it, and on a busy PC Python may start a program to find out
platform.uname()

def watch(event, args):
    writes = event == "open" and (any(c in args[1] for c in "wax+") if isinstance(args[1], str) else (args[2] or 0) & (os.O_WRONLY | os.O_RDWR))
    if writes or event in ("os.mkdir", "os.remove", "os.rename", "os.rmdir", "shutil.rmtree", "socket.connect", "urllib.Request", "subprocess.Popen"):
        print("not allowed:", event, args[0], file=sys.stderr, flush=True)
        os._exit(3)

name, sys.argv = sys.argv[1], sys.argv[1:]
sys.addaudithook(watch)
runpy.run_module(name, run_name="__main__", alter_sys=True)
"""


def test_the_commands_are_found():
    assert {"harness.port_codes", "harness.side_quests", "harness.checks"} <= set(COMMANDS)


@pytest.mark.parametrize("command", COMMANDS)
def test_help_writes_nothing(command):
    done = subprocess.run([sys.executable, "-B", "-c", WATCHED, command, "--help"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("usage: ")
