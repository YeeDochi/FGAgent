"""Harness configuration (JSON). Unknown keys are rejected so that typos do not pass silently."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .geometry import Region
from .locations import STORY_TABS
from .vision import SERVERS

# OCR field -> number of regions it takes
OCR_FIELDS = {"party_hp": 3, "party_np": 3, "enemy_hp": 3, "crit": 5, "stars": 1}
# Choice-skill layout -> number of options. "np*" shows NP cards, "choice*" shows buttons, "none" turns a default off.
CHOICE_KINDS = {"np2": 2, "np3": 3, "choice2": 2, "choice3": 3, "transform": 1, "none": 1}

SUPPORT_TABS = STORY_TABS  # "recommended" means "all" where there is no such tab
LOG_LEVELS = ("quiet", "normal", "verbose")
APPLES = ("none", "bronze", "silver", "gold", "cobalt")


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
    timeout_s: float = 30.0  # bridge_server.py --to-the-end takes seconds per turn
    lookahead: bool = False  # ask for turns planned by simulator lookahead; False leaves it to the server
    api_key: str = field(default="", repr=False)  # the server's --api-key, "" = none

    def __post_init__(self) -> None:
        parsed = urlparse(self.url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ConfigError(f"bridge.url is not an http(s) URL: {self.url}")
        if not self.timeout_s > 0:
            raise ConfigError("bridge.timeout_s must be positive")
        _flag("bridge.lookahead", self.lookahead)
        if not isinstance(self.api_key, str):
            raise ConfigError("bridge.api_key must be a string")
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


@dataclass(frozen=True)
class ChoiceSkill:
    kind: str
    option: int = 0  # 0-based, from the left

    def __post_init__(self) -> None:
        if self.kind not in CHOICE_KINDS:
            raise ConfigError(f"Choice kind must be one of {', '.join(CHOICE_KINDS)}: {self.kind!r}")
        if isinstance(self.option, bool) or self.option not in range(CHOICE_KINDS[self.kind]):
            raise ConfigError(f"Choice option for {self.kind} must be 0 to {CHOICE_KINDS[self.kind] - 1}")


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
    navigation: float = 2.0  # after a tap that opens another screen outside battle


def _choice(where: str, value: Any, options: tuple[str, ...]) -> None:
    if value not in options:
        raise ConfigError(f"{where} must be one of {', '.join(options)}: {value!r}")


def _count(where: str, value: Any, least: int = 0) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise ConfigError(f"{where} must be a whole number of at least {least}: {value!r}")


def _flag(where: str, value: Any) -> None:
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false: {value!r}")


@dataclass
class SupportConfig:
    """How to pick a support. "template" looks for an image cropped from a `harness capture` screenshot."""

    class_tab: str = "all"
    mode: str = "first"
    template_path: str = ""
    max_scrolls: int = 4  # per refresh
    max_refreshes: int = 3
    auto_backtrack: bool = False  # farm: look at the party first, then come back for the class that suits it
    use_bridge_recommend: bool = True  # let the bridge simulate which support suits it; False = by NP card type
    # Plan battles with the recommended servant in the support's slot. Only the class tab is picked, so turn this on
    # only if the pick is sure to be that servant, e.g. with a template of it.
    update_runtime_support_name: bool = False

    def __post_init__(self) -> None:
        _choice("support.class_tab", self.class_tab, SUPPORT_TABS)
        _choice("support.mode", self.mode, ("first", "template"))
        if not isinstance(self.template_path, str) or (self.mode == "template" and not self.template_path):
            raise ConfigError("support.template_path must name an image when support.mode is 'template'")
        _count("support.max_scrolls", self.max_scrolls)
        _count("support.max_refreshes", self.max_refreshes)
        _flag("support.auto_backtrack", self.auto_backtrack)
        _flag("support.use_bridge_recommend", self.use_bridge_recommend)
        _flag("support.update_runtime_support_name", self.update_runtime_support_name)


@dataclass
class PartyReadConfig:
    """Timing for reading the blinking status bars of the party screen, which change about every 2 seconds."""

    interval_s: float = 2.2  # between the first two frames
    max_frames: int = 4  # more than two are taken only if one of the views was missed

    def __post_init__(self) -> None:
        if isinstance(self.interval_s, bool) or not isinstance(self.interval_s, (int, float)) or self.interval_s <= 0:
            raise ConfigError(f"party_read.interval_s must be a positive number: {self.interval_s!r}")
        _count("party_read.max_frames", self.max_frames, 2)


@dataclass
class FarmConfig:
    runs: int = 1  # 0 = until something stops it
    refill_apple: str = "none"  # Saint Quartz is deliberately not an option
    max_refills: int = 0  # apples are used only if this is raised as well
    decline_friend_request: bool = True

    def __post_init__(self) -> None:
        _count("farm.runs", self.runs)
        _choice("farm.refill_apple", self.refill_apple, APPLES)
        _count("farm.max_refills", self.max_refills)
        _flag("farm.decline_friend_request", self.decline_friend_request)


@dataclass
class StoryConfig:
    skip_cutscenes: bool = True
    max_steps: int = 200  # screens handled before stopping
    auto_pick_support: bool = True

    def __post_init__(self) -> None:
        _flag("story.skip_cutscenes", self.skip_cutscenes)
        _count("story.max_steps", self.max_steps, 1)
        _flag("story.auto_pick_support", self.auto_pick_support)


@dataclass
class Config:
    party: list[str]
    waves: list[list[EnemyConfig]]  # may be left out with a `quest`
    quest: str = ""  # key of simulator STORY_QUESTS: lets the server plan with everything its enemies can do
    server: str = "Kr"
    mystic_code: str = "combat_uniform"
    np_levels: list[int] = field(default_factory=lambda: [1] * 6)
    # One entry per party member, or empty if there is nothing to say
    append2: list[int] = field(default_factory=list)  # append skill levels, 0 (locked) to 10
    append5: list[int] = field(default_factory=list)
    ces: list[str] = field(default_factory=list)  # keys of simulator.CRAFT_ESSENCES, "" = none or not listed there
    treat_support_like_own: bool = False
    read_cards_first: bool = True  # look at the card screen before using skills, to plan them with the real hand
    # Read the hand from the small cards over the Attack button instead, without a tap. If that fails, the card screen
    # is opened when read_cards_first is on; when it is off, the skills are planned without the hand.
    mini_card_peek: bool = False
    visual_gauges: bool = True  # read enemy break and charge gauges from the screen
    max_turns: int = 50
    screen_timeout_s: float = 120.0
    log_level: str = "normal"
    adb_path: str = ""
    adb_serial: str = ""
    digits_dir: str = "harness_digits"
    save_unknown_dir: str = "unknown_screens"  # farm and story: screenshots of screens without a rule, "" = off
    bridge: BridgeConfig = field(default_factory=BridgeConfig)
    delays: DelayConfig = field(default_factory=DelayConfig)
    ocr: dict[str, list[Region]] = field(default_factory=dict)
    choice_skills: dict[str, dict[str, int | ChoiceSkill]] = field(default_factory=dict)  # name -> "s1".."s3"
    support: SupportConfig = field(default_factory=SupportConfig)
    read_party_on_confirm: bool = False  # take NP and append levels from the party screen before starting the quest
    party_read: PartyReadConfig = field(default_factory=PartyReadConfig)
    roster_path: str = ""  # save the own servants there whenever the party screen is read, "" = off
    farm: FarmConfig = field(default_factory=FarmConfig)
    story: StoryConfig = field(default_factory=StoryConfig)

    def __post_init__(self) -> None:
        if not 1 <= len(self.party) <= 6 or not all(isinstance(n, str) and n.strip() for n in self.party):
            raise ConfigError("party must list 1 to 6 servant names, front line first")
        if self.server not in SERVERS:
            raise ConfigError(f"server must be one of {', '.join(SERVERS)}")
        _choice("log_level", self.log_level, LOG_LEVELS)
        if len(self.np_levels) < len(self.party):
            raise ConfigError("np_levels needs one entry per party member")
        for name in ("append2", "append5", "ces"):
            values = getattr(self, name)
            if not isinstance(values, list) or values and len(values) < len(self.party):
                raise ConfigError(f"{name} needs one entry per party member")
        for name in ("append2", "append5"):
            for level in getattr(self, name):
                _count(name, level)
                if level > 10:
                    raise ConfigError(f"{name} levels go from 0 (locked) to 10: {level}")
        if not isinstance(self.save_unknown_dir, str):
            raise ConfigError(f"save_unknown_dir must be a folder name, \"\" for none: {self.save_unknown_dir!r}")
        if not isinstance(self.roster_path, str):
            raise ConfigError(f"roster_path must be a file name, \"\" for none: {self.roster_path!r}")
        _flag("mini_card_peek", self.mini_card_peek)
        _flag("read_party_on_confirm", self.read_party_on_confirm)
        if not all(isinstance(ce, str) for ce in self.ces):
            raise ConfigError('ces must list craft essence keys, "" for none')
        if not isinstance(self.quest, str):
            raise ConfigError(f"quest must be the key of a story quest, \"\" for none: {self.quest!r}")
        if not self.waves or any(not 1 <= len(w) <= 3 for w in self.waves):
            raise ConfigError("waves must list 1 to 3 enemies per wave")
        for name, regions in self.ocr.items():
            if name not in OCR_FIELDS:
                raise ConfigError(f"Unknown OCR field '{name}'. Use: {', '.join(OCR_FIELDS)}")
            if len(regions) != OCR_FIELDS[name]:
                raise ConfigError(f"ocr.{name} needs {OCR_FIELDS[name]} region(s)")
        for name, skills in self.choice_skills.items():
            if name not in self.party:
                raise ConfigError(f"choice_skills: '{name}' is not in party (use the same spelling)")
            for key, value in skills.items():
                if key not in ("s1", "s2", "s3"):
                    raise ConfigError(f"choice_skills.{name}: use s1, s2 or s3, not '{key}'")
                if isinstance(value, bool) or not isinstance(value, (int, ChoiceSkill)):
                    raise ConfigError(f"choice_skills.{name}.{key} must be an option number or an object")


SECTIONS = {"bridge": BridgeConfig, "delays": DelayConfig, "support": SupportConfig, "farm": FarmConfig,
            "story": StoryConfig, "party_read": PartyReadConfig}


def _quest_waves(key: Any) -> list[list[dict]]:
    from simulator.quests import STORY_QUESTS, load_quest

    if key not in STORY_QUESTS:
        raise ConfigError(f"quest must be one of {', '.join(STORY_QUESTS)}: {key!r}")
    return [[{"name": e.name, "class_name": e.class_name, "max_hp": e.max_hp, "charge_max": e.charge_max,
              "break_bars": list(e.break_bars), "np_aoe": e.np_aoe} for e in wave] for wave in load_quest(key)]


def parse_config(data: dict[str, Any], base_dir: Path = Path(".")) -> Config:
    if not isinstance(data, dict):
        raise ConfigError("Config must be a JSON object")
    data = {k: v for k, v in data.items() if not k.startswith("_")}  # "_comment" keys
    try:
        for name, cls in SECTIONS.items():
            if name in data:
                data[name] = _build(cls, data[name], name)
        if data.get("quest") and "waves" not in data:
            data["waves"] = _quest_waves(data["quest"])
        if "waves" in data:
            data["waves"] = [
                [_build(EnemyConfig, e, f"waves[{w}][{i}]") for i, e in enumerate(wave)]
                for w, wave in enumerate(data["waves"])
            ]
        if "ocr" in data:
            data["ocr"] = {k: [Region(*map(float, r)) for r in v] for k, v in data["ocr"].items()}
        if "choice_skills" in data:
            data["choice_skills"] = {
                name: {
                    k: _build(ChoiceSkill, v, f"choice_skills.{name}.{k}") if isinstance(v, dict) else v
                    for k, v in skills.items()
                }
                for name, skills in data["choice_skills"].items()
            }
        cfg = _build(Config, data, "config")
    except ConfigError:
        raise
    except (TypeError, ValueError, AttributeError) as exc:
        raise ConfigError(f"Malformed config: {exc}") from exc
    cfg.digits_dir = str(base_dir / cfg.digits_dir)
    if cfg.save_unknown_dir:
        cfg.save_unknown_dir = str(base_dir / cfg.save_unknown_dir)
    if cfg.roster_path:
        cfg.roster_path = str(base_dir / cfg.roster_path)
    if cfg.support.template_path:
        cfg.support.template_path = str(base_dir / cfg.support.template_path)
    return cfg


def load_config(path: str | Path) -> Config:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Cannot read {path}: {exc}") from exc
    return parse_config(data, path.parent)
