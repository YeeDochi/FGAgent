"""Harness configuration (JSON). Unknown keys are rejected so that typos do not pass silently."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .geometry import Region
from .vision import SERVERS

# OCR field -> number of regions it takes
OCR_FIELDS = {"party_hp": 3, "party_np": 3, "enemy_hp": 3, "crit": 5, "stars": 1}


class ConfigError(ValueError):
    pass


def _build(cls, data: Any, where: str):
    if not isinstance(data, dict):
        raise ConfigError(f"{where} must be an object")
    known = {f.name for f in fields(cls)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(f"Unknown key(s) in {where}: {', '.join(unknown)}")
    try:
        return cls(**data)
    except TypeError as exc:
        raise ConfigError(f"{where}: {exc}") from exc


@dataclass
class BridgeConfig:
    enabled: bool = True
    url: str = "http://127.0.0.1:8765"
    timeout_s: float = 2.0

    def __post_init__(self) -> None:
        parsed = urlparse(self.url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ConfigError(f"bridge.url is not an http(s) URL: {self.url}")
        if not self.timeout_s > 0:
            raise ConfigError("bridge.timeout_s must be positive")
        self.url = self.url.rstrip("/")


@dataclass
class EnemyConfig:
    """Static facts about one enemy; FGA cannot recognise these on screen."""

    name: str
    class_name: str
    max_hp: int
    charge_max: int = 3
    break_bars: list[int] = field(default_factory=list)
    np_aoe: bool = False

    def __post_init__(self) -> None:
        if self.max_hp <= 0:
            raise ConfigError(f"Enemy '{self.name}': max_hp must be positive")


@dataclass
class DelayConfig:
    """Seconds. Defaults are FGA's."""

    before_turn: float = 0.5
    before_cards: float = 2.0
    skill_target: float = 0.5
    after_order_change: float = 1.0
    servant_details: float = 0.25
    master_menu: float = 1.5
    poll: float = 0.3


@dataclass
class Config:
    party: list[str]
    waves: list[list[EnemyConfig]]
    server: str = "Kr"
    mystic_code: str = "combat_uniform"
    np_levels: list[int] = field(default_factory=lambda: [1] * 6)
    treat_support_like_own: bool = False
    read_cards_first: bool = True
    max_turns: int = 50
    screen_timeout_s: float = 120.0
    adb_path: str = ""
    adb_serial: str = ""
    digits_dir: str = "harness_digits"
    bridge: BridgeConfig = field(default_factory=BridgeConfig)
    delays: DelayConfig = field(default_factory=DelayConfig)
    ocr: dict[str, list[Region]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 1 <= len(self.party) <= 6 or not all(isinstance(n, str) and n.strip() for n in self.party):
            raise ConfigError("party must list 1 to 6 servant names, front line first")
        if self.server not in SERVERS:
            raise ConfigError(f"server must be one of {', '.join(SERVERS)}")
        if len(self.np_levels) < len(self.party):
            raise ConfigError("np_levels needs one entry per party member")
        if not self.waves or any(not 1 <= len(w) <= 3 for w in self.waves):
            raise ConfigError("waves must list 1 to 3 enemies per wave")
        for name, regions in self.ocr.items():
            if name not in OCR_FIELDS:
                raise ConfigError(f"Unknown OCR field '{name}'. Use: {', '.join(OCR_FIELDS)}")
            if len(regions) != OCR_FIELDS[name]:
                raise ConfigError(f"ocr.{name} needs {OCR_FIELDS[name]} region(s)")


def parse_config(data: dict[str, Any], base_dir: Path = Path(".")) -> Config:
    if not isinstance(data, dict):
        raise ConfigError("Config must be a JSON object")
    data = {k: v for k, v in data.items() if not k.startswith("_")}  # "_comment" keys
    try:
        if "bridge" in data:
            data["bridge"] = _build(BridgeConfig, data["bridge"], "bridge")
        if "delays" in data:
            data["delays"] = _build(DelayConfig, data["delays"], "delays")
        if "waves" in data:
            data["waves"] = [
                [_build(EnemyConfig, e, f"waves[{w}][{i}]") for i, e in enumerate(wave)]
                for w, wave in enumerate(data["waves"])
            ]
        if "ocr" in data:
            data["ocr"] = {k: [Region(*map(float, r)) for r in v] for k, v in data["ocr"].items()}
        cfg = _build(Config, data, "config")
    except ConfigError:
        raise
    except (TypeError, ValueError, AttributeError) as exc:
        raise ConfigError(f"Malformed config: {exc}") from exc
    cfg.digits_dir = str(base_dir / cfg.digits_dir)
    return cfg


def load_config(path: str | Path) -> Config:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    return parse_config(data, path.parent)
