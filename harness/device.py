"""Device access: ADB for real play, still images for offline inspection."""
from __future__ import annotations

import logging
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterator, Protocol

import cv2
import numpy as np

log = logging.getLogger("harness")

# Local ADB ports of the common emulators. MuMu and Nox add an offset for a second instance.
EMULATOR_PORTS = {
    16384: "MuMu 12",
    16416: "MuMu 12 #2",
    5555: "LDPlayer/BlueStacks",
    5557: "LDPlayer #2",
    7555: "MuMu 6",
    62001: "Nox",
    62025: "Nox #2",
}
# Relative to a drive root or a Program Files folder. Nox is last: its old adb restarts newer adb servers.
ADB_LOCATIONS = (
    "platform-tools/adb.exe",
    "Netease/MuMu*/nx_main/adb.exe",
    "Netease/MuMu*/shell/adb.exe",
    "Netease/MuMu*/nx_device/*/shell/adb.exe",
    "MuMu*/emulator/nemu/vmonitor/bin/adb_server.exe",
    "LDPlayer/LDPlayer*/adb.exe",
    "LDPlayer*/adb.exe",
    "leidian/LDPlayer*/adb.exe",
    "BlueStacks_nxt/HD-Adb.exe",
    "BlueStacks*/HD-Adb.exe",
    "Nox/bin/nox_adb.exe",
    "Nox/bin/adb.exe",
)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CONNECT_TIMEOUT = 3.0
KEY_BACK = 4
MAX_SWIPE_MS = 10_000  # has to stay below the adb timeout


class DeviceError(RuntimeError):
    pass


class Device(Protocol):
    def screenshot(self) -> np.ndarray:
        """Return the current screen as a BGR image."""
        ...

    def tap(self, x: int, y: int) -> None: ...

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None: ...

    def keyevent(self, code: int) -> None: ...

    def back(self) -> None: ...


def decode_image(raw: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
    if img is None:
        raise DeviceError("Screen capture did not return a readable image")
    return img


# -- finding adb -------------------------------------------------------------------------------
def _install_roots() -> list[Path]:
    roots = [os.environ.get(v) for v in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    for drive in "CDE":
        roots += [f"{drive}:/", f"{drive}:/Program Files"]
    return list(dict.fromkeys(Path(r) for r in roots if r))


def adb_candidates() -> Iterator[Path]:
    """Possible adb executables, best first. An official adb is preferred over an emulator's copy."""
    exe = "adb.exe" if os.name == "nt" else "adb"
    for var, sub in (("ANDROID_HOME", ""), ("ANDROID_SDK_ROOT", ""), ("LOCALAPPDATA", "Android/Sdk")):
        if os.environ.get(var):
            yield Path(os.environ[var]) / sub / "platform-tools" / exe
    found = shutil.which("adb")
    if found:
        yield Path(found)
    if os.name != "nt":
        return
    roots = _install_roots()
    for pattern in ADB_LOCATIONS:
        for root in roots:
            try:
                yield from sorted(root.glob(pattern))
            except OSError:  # e.g. an empty card reader
                continue


def find_adb(explicit: str = "") -> str:
    if explicit:
        path = Path(explicit)
        if path.is_dir():
            path = next((path / n for n in ("adb.exe", "HD-Adb.exe", "adb") if (path / n).is_file()), path)
        if path.is_file():
            return str(path)
        raise DeviceError(f"설정의 adb_path에 adb가 없습니다: {explicit}")
    for cand in adb_candidates():
        if cand.is_file():
            return str(cand)
    if sys.platform == "darwin":
        raise DeviceError(
            "adb를 찾지 못했습니다. 터미널에서 `brew install --cask android-platform-tools`를 실행하거나, "
            "adb 경로를 설정의 adb_path에 적어 주세요."
        )
    raise DeviceError(
        "adb를 찾지 못했습니다. 에뮬레이터를 설치했다면 그 폴더의 adb.exe(BlueStacks는 HD-Adb.exe) 경로를 "
        "설정의 adb_path에 적고, 휴대폰이라면 Android platform-tools를 C:\\platform-tools에 풀어 주세요."
    )


# -- choosing a device -------------------------------------------------------------------------
def _adb(adb: str, *args: str, timeout: float = 20.0) -> str:
    """Run adb and return everything it printed; `adb connect` reports failure in text, not in the exit code."""
    try:
        res = subprocess.run([adb, *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeviceError(f"adb {args[0]} failed: {exc}") from exc
    return (res.stdout + b"\n" + res.stderr).decode(errors="replace")


def list_devices(adb: str) -> dict[str, str]:
    """Serial -> state ('device', 'unauthorized', 'offline', ...)."""
    out, _, listing = _adb(adb, "devices").partition("List of devices attached")
    if not listing and "List of devices" not in out:
        raise DeviceError(f"adb devices failed: {out.strip()[:300]}")
    rows = (line.split("\t") for line in listing.splitlines() if "\t" in line)
    return {r[0].strip(): r[1].strip() for r in rows}


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def connect(adb: str, address: str) -> bool:
    try:
        out = _adb(adb, "connect", address, timeout=CONNECT_TIMEOUT)
    except DeviceError as exc:
        log.info("%s", exc)
        return False
    return "connected to" in out  # also matches "already connected to"


def connect_emulators(adb: str, known: dict[str, str]) -> list[str]:
    """Connect every local emulator port that answers. Returns the serials that were added."""
    added = []
    for port, name in EMULATOR_PORTS.items():
        serial = f"127.0.0.1:{port}"
        if known.get(serial) == "device" or not _port_open(port):
            continue
        if serial in known:
            _adb(adb, "disconnect", serial, timeout=CONNECT_TIMEOUT)  # a stale entry blocks reconnecting
        if connect(adb, serial):
            log.info("Connected to %s (%s)", serial, name)
            added.append(serial)
    return added


def _boot_id(adb: str, serial: str) -> str:
    """Identifies the running system: one emulator often answers on several ports."""
    try:
        out = _adb(adb, "-s", serial, "shell", "cat", "/proc/sys/kernel/random/boot_id", timeout=5.0).strip()
    except DeviceError:
        return serial
    return out if len(out) == 36 else serial


def _is_emulator(serial: str) -> bool:
    return serial.startswith(("127.0.0.1:", "localhost:", "emulator-"))


def _no_device(devices: dict[str, str], serial: str) -> DeviceError:
    state = devices.get(serial) if serial else next(iter(devices.values()), None)
    if state == "unauthorized":
        return DeviceError("기기가 USB 디버깅을 아직 허용하지 않았습니다. 기기 화면의 허용 창에서 '허용'을 누르세요.")
    if state is not None:
        return DeviceError(f"기기가 응답하지 않습니다(상태: {state}). 에뮬레이터를 다시 켜거나 USB를 다시 꽂으세요.")
    if serial:
        return DeviceError(
            f"설정의 adb_serial '{serial}' 기기가 없습니다. 연결된 기기: {', '.join(devices) or '없음'}. "
            "adb_serial을 비우면 자동으로 찾습니다."
        )
    return DeviceError(
        "연결된 기기가 없습니다. 에뮬레이터를 켜고 설정에서 ADB(디버깅)를 켜거나, 휴대폰의 USB 디버깅을 켜고 연결하세요. "
        "포트가 특이하면 adb_serial에 '127.0.0.1:포트'를 적으세요."
    )


def pick_serial(adb: str, serial: str = "", auto_connect: bool = False) -> str:
    """Decide which device to use, connecting to a local emulator if needed."""
    devices = list_devices(adb)
    if serial:
        if devices.get(serial) != "device" and ":" in serial:
            if serial in devices:
                _adb(adb, "disconnect", serial, timeout=CONNECT_TIMEOUT)
            connect(adb, serial)
            devices = list_devices(adb)
        if devices.get(serial) != "device":
            raise _no_device(devices, serial)
        return serial

    added: list[str] = []
    # A phone waiting for permission must not be silently replaced by an emulator.
    if auto_connect or not set(devices.values()) & {"device", "unauthorized"}:
        added = connect_emulators(adb, devices)
        devices = list_devices(adb) if added else devices
    ready = sorted((s for s, state in devices.items() if state == "device"), key=added.__contains__)
    if not ready:
        raise _no_device(devices, "")
    if len(ready) > 1:
        unique: dict[str, str] = {}
        for s in ready:
            unique.setdefault(_boot_id(adb, s), s)
        for s in set(added) - set(unique.values()):
            _adb(adb, "disconnect", s, timeout=CONNECT_TIMEOUT)  # do not leave duplicates behind
        ready = list(unique.values())
        emulators = [s for s in ready if _is_emulator(s)]
        if auto_connect and len(emulators) == 1:
            ready = emulators
    if len(ready) > 1:
        raise DeviceError(f"기기가 여러 대입니다: {', '.join(ready)}. 사용할 기기를 설정의 adb_serial에 적으세요.")
    return ready[0]


def open_device(serial: str = "", adb_path: str = "", auto_connect: bool = False) -> "AdbDevice":
    adb = find_adb(adb_path)
    return AdbDevice(pick_serial(adb, serial, auto_connect), adb)


class AdbDevice:
    RETRIES = 3

    def __init__(self, serial: str = "", adb_path: str = "", timeout: float = 15.0) -> None:
        self.adb, self.serial = find_adb(adb_path), serial
        self._base = [self.adb] + (["-s", serial] if serial else [])
        self._timeout = timeout

    def _run(self, *args: str) -> bytes:
        try:
            res = subprocess.run([*self._base, *args], capture_output=True, timeout=self._timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise DeviceError(f"adb {args[0]} failed: {exc}") from exc
        if res.returncode != 0:
            raise DeviceError(f"adb {args[0]} failed: {res.stderr.decode(errors='replace').strip()}")
        return res.stdout

    def _reconnect(self) -> None:
        time.sleep(1.0)
        if ":" in self.serial:
            connect(self.adb, self.serial)

    def screenshot(self) -> np.ndarray:
        for attempt in range(self.RETRIES):
            try:
                raw = self._run("exec-out", "screencap", "-p")
                # Some devices print a warning (e.g. about several displays) before the image.
                return decode_image(raw[max(raw.find(PNG_MAGIC), 0) :])
            except DeviceError as exc:
                if attempt == self.RETRIES - 1:
                    raise
                log.warning("Screen capture failed, retrying: %s", exc)
                self._reconnect()
        raise AssertionError("unreachable")

    def _input(self, *args: str | int) -> None:
        cmd = ("shell", "input", *(str(a) for a in args))
        try:
            self._run(*cmd)
        except DeviceError as exc:
            # Repeat only if adb never reached the device; after a timeout the input may have landed.
            if not any(s in str(exc) for s in ("not found", "offline")):
                raise
            log.warning("Input was not delivered, retrying: %s", exc)
            self._reconnect()
            self._run(*cmd)

    def tap(self, x: int, y: int) -> None:
        self._input("tap", int(x), int(y))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if not 0 < duration_ms <= MAX_SWIPE_MS:
            raise ValueError(f"Swipe duration must be 1 to {MAX_SWIPE_MS} ms, got {duration_ms}")
        self._input("swipe", int(x1), int(y1), int(x2), int(y2), int(duration_ms))

    def keyevent(self, code: int) -> None:
        self._input("keyevent", int(code))

    def back(self) -> None:
        self.keyevent(KEY_BACK)


class ImageDevice:
    """A single still image. Input is refused, so it can never be used to play."""

    def __init__(self, path: str | Path) -> None:
        self._img = decode_image(Path(path).read_bytes())

    def screenshot(self) -> np.ndarray:
        return self._img

    def tap(self, x: int, y: int) -> None:
        raise DeviceError("Still-image device cannot tap")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        raise DeviceError("Still-image device cannot swipe")

    def keyevent(self, code: int) -> None:
        raise DeviceError("Still-image device has no keys")

    def back(self) -> None:
        self.keyevent(KEY_BACK)
