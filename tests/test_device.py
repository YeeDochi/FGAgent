"""Finding adb and the emulator, and what is sent to it. No device is touched."""
from __future__ import annotations

import os
import subprocess

import cv2
import numpy as np
import pytest

from harness import device
from harness.device import AdbDevice, DeviceError, find_adb, pick_serial


# -- finding adb -------------------------------------------------------------------------------
@pytest.fixture
def no_adb(monkeypatch, tmp_path):
    """A PC without any adb; `tmp_path` stands in for the drives."""
    for var in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(device.shutil, "which", lambda name: None)
    monkeypatch.setattr(device, "_install_roots", lambda: [tmp_path])
    return tmp_path


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


@pytest.mark.skipif(os.name != "nt", reason="Windows install paths")
@pytest.mark.parametrize(
    "location",
    ["Netease/MuMuPlayer/nx_main/adb.exe", "Netease/MuMuPlayer-12.0/shell/adb.exe",
     "Netease/MuMuPlayer/nx_device/12.0/shell/adb.exe", "LDPlayer/LDPlayer9/adb.exe",
     "BlueStacks_nxt/HD-Adb.exe", "Nox/bin/nox_adb.exe", "platform-tools/adb.exe"],
)
def test_adb_is_found_in_emulator_folders(no_adb, location):
    adb = touch(no_adb / location)
    assert find_adb() == str(adb)


@pytest.mark.skipif(os.name != "nt", reason="Windows install paths")
def test_official_adb_is_preferred_and_explicit_path_wins(no_adb, monkeypatch):
    emulator = touch(no_adb / "LDPlayer/LDPlayer9/adb.exe")
    sdk = touch(no_adb / "local/Android/Sdk/platform-tools/adb.exe")
    monkeypatch.setenv("LOCALAPPDATA", str(no_adb / "local"))
    assert find_adb() == str(sdk)
    assert find_adb(str(emulator)) == find_adb(str(emulator.parent)) == str(emulator)
    with pytest.raises(DeviceError, match="missing.exe"):
        find_adb(str(no_adb / "missing.exe"))


def test_missing_adb_explains_what_to_do(no_adb):
    with pytest.raises(DeviceError, match="ANDROID_HOME"):
        find_adb()


class FakeAdb:
    """`adb` with a device table. `ports` maps a listening emulator port to the system behind it."""

    def __init__(self, devices=None, ports=None):
        self.devices, self.ports = dict(devices or {}), dict(ports or {})
        self.boot = {s: s for s in self.devices}
        self.calls = []

    def __call__(self, adb, *args, timeout=20.0):
        self.calls.append(args)
        if args[0] == "devices":
            rows = "".join(f"{s}\t{state}\r\n" for s, state in self.devices.items())
            return f"* daemon started successfully\r\nList of devices attached\r\n{rows}\r\n"
        if args[0] == "connect":
            port = int(args[1].rsplit(":", 1)[1])
            if port not in self.ports:
                return f"cannot connect to {args[1]}: refused"
            self.devices[args[1]], self.boot[args[1]] = "device", self.ports[port]
            return f"connected to {args[1]}"
        if args[0] == "disconnect":
            del self.devices[args[1]]
            return ""
        assert args[0] == "-s"
        return self.boot[args[1]].ljust(36, "0")

    def install(self, monkeypatch):
        monkeypatch.setattr(device, "_adb", self)
        monkeypatch.setattr(device, "_port_open", self.ports.__contains__)
        return self


def test_emulator_is_connected_when_nothing_is_listed(monkeypatch):
    adb = FakeAdb(ports={16384: "mumu"}).install(monkeypatch)
    assert pick_serial("adb") == "127.0.0.1:16384"
    assert [c for c in adb.calls if c[0] == "connect"] == [("connect", "127.0.0.1:16384")]  # closed ports are skipped


def test_existing_device_is_used_without_probing(monkeypatch):
    adb = FakeAdb({"PHONE": "device"}, {5555: "ld"}).install(monkeypatch)
    assert pick_serial("adb") == "PHONE" and adb.calls == [("devices",)]
    assert pick_serial("adb", auto_connect=True) == "127.0.0.1:5555"  # the flag asks for the emulator


def test_one_emulator_on_many_ports_counts_once(monkeypatch):
    adb = FakeAdb({"emulator-5554": "device"}, {16384: "mumu", 5555: "mumu", 7555: "mumu"})
    adb.boot["emulator-5554"] = "mumu"
    adb.install(monkeypatch)
    assert pick_serial("adb", auto_connect=True) == "emulator-5554"
    assert list(adb.devices) == ["emulator-5554"]  # the duplicates were disconnected again


def test_ambiguous_or_unusable_devices_are_explained(monkeypatch):
    cases = [
        (FakeAdb({"A": "device", "B": "device"}), "", "--serial"),
        (FakeAdb({"PHONE": "unauthorized"}, {5555: "ld"}), "", "허용"),  # not silently replaced by the emulator
        (FakeAdb({"PHONE": "device"}), "OTHER", "PHONE"),
        (FakeAdb(), "", "ADB"),
        (FakeAdb(ports={5555: "ld", 62001: "nox"}), "", "여러 대"),
    ]
    for adb, serial, hint in cases:
        adb.install(monkeypatch)
        with pytest.raises(DeviceError, match=hint):
            pick_serial("adb", serial)


def test_configured_or_stale_emulator_is_reconnected(monkeypatch):
    adb = FakeAdb({"127.0.0.1:7000": "offline"}, {7000: "custom"}).install(monkeypatch)
    assert pick_serial("adb", "127.0.0.1:7000") == "127.0.0.1:7000"
    assert ("disconnect", "127.0.0.1:7000") in adb.calls


def test_adb_device_survives_warnings_and_dropped_connections(monkeypatch, tmp_path):
    png = cv2.imencode(".png", np.zeros((72, 128, 3), np.uint8))[1].tobytes()
    replies = [(1, b"", b"error: device offline"), (0, b"[Warning] Multiple displays were found\n" + png, b"")]
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, *replies.pop(0))

    monkeypatch.setattr(device.subprocess, "run", run)
    monkeypatch.setattr(device.time, "sleep", lambda s: None)
    dev = AdbDevice("PHONE", str(touch(tmp_path / "adb.exe")))
    assert dev.screenshot().shape == (72, 128, 3)
    replies += [(1, b"", b"error: device offline"), (0, b"", b"")]
    dev.tap(3, 4)
    assert calls[-1][-2:] == ["3", "4"] and not replies
    replies.append((1, b"", b"Killed"))  # may have landed, so it is not repeated
    with pytest.raises(DeviceError):
        dev.tap(3, 4)


def test_adb_input_commands(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(device.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, b"", b""))
    dev = AdbDevice("PHONE", str(touch(tmp_path / "adb.exe")))
    dev.tap(1, 2)
    dev.keyevent(3)
    assert [c[3:] for c in calls] == [["shell", "input", "tap", "1", "2"], ["shell", "input", "keyevent", "3"]]
