"""Device access: ADB for real play, still images for offline inspection."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np


class DeviceError(RuntimeError):
    pass


class Device(Protocol):
    def screenshot(self) -> np.ndarray:
        """Return the current screen as a BGR image."""
        ...

    def tap(self, x: int, y: int) -> None: ...


def decode_image(raw: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
    if img is None:
        raise DeviceError("Screen capture did not return a readable image")
    return img


def find_adb(explicit: str = "") -> str:
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise DeviceError(f"adb not found at configured path: {explicit}")
    exe = "adb.exe" if os.name == "nt" else "adb"
    for var, sub in (("ANDROID_HOME", ""), ("ANDROID_SDK_ROOT", ""), ("LOCALAPPDATA", "Android/Sdk")):
        if os.environ.get(var):
            cand = Path(os.environ[var]) / sub / "platform-tools" / exe
            if cand.is_file():
                return str(cand)
    found = shutil.which("adb")
    if found:
        return found
    raise DeviceError("adb not found. Install Android platform-tools or set 'adb_path' in the config.")


class AdbDevice:
    def __init__(self, serial: str = "", adb_path: str = "", timeout: float = 15.0) -> None:
        self._base = [find_adb(adb_path)] + (["-s", serial] if serial else [])
        self._timeout = timeout

    def _run(self, *args: str) -> bytes:
        try:
            res = subprocess.run([*self._base, *args], capture_output=True, timeout=self._timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DeviceError(f"adb {args[0]} failed: {exc}") from exc
        if res.returncode != 0:
            raise DeviceError(f"adb {args[0]} failed: {res.stderr.decode(errors='replace').strip()}")
        return res.stdout

    def screenshot(self) -> np.ndarray:
        return decode_image(self._run("exec-out", "screencap", "-p"))

    def tap(self, x: int, y: int) -> None:
        self._run("shell", "input", "tap", str(int(x)), str(int(y)))


class ImageDevice:
    """A single still image. Taps are refused, so it can never be used to play."""

    def __init__(self, path: str | Path) -> None:
        self._img = decode_image(Path(path).read_bytes())

    def screenshot(self) -> np.ndarray:
        return self._img

    def tap(self, x: int, y: int) -> None:
        raise DeviceError("Still-image device cannot tap")
