"""Everything the harness can do in FGO as tool calls, for LLM agents and other programs.

    from harness.tools import FGOToolbox, tool_definitions

    toolbox = FGOToolbox("harness_config.json")              # dry run: may look at the screen, never touches it
    toolbox = FGOToolbox("harness_config.json", dry_run=False)
    toolbox.call("use_servant_skill", {"servant_idx": 0, "skill_idx": 1})   # or toolbox.use_servant_skill(0, 1)
    tool_definitions("openai")                               # also "anthropic", "gemini" and "mcp"

Every tool returns {"ok": True, "tool": name, "data": ...} or {"ok": False, "tool": name, "error": text}, made of plain
JSON values, and never raises. "warnings" is added if the harness had something to say meanwhile. `mcp_server` offers the
same tools over MCP.

A method with `@_tool` is a tool: its signature and the decorator's arguments make the entry in TOOL_SCHEMAS.
"""
from __future__ import annotations

import functools
import inspect
import itertools
import json
import logging
import math
import re
import reprlib
import time
from collections.abc import Callable, Iterable, Sequence
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from . import formation, menus, summons as gacha
from .account_scan import ScanError, changes
from .account_walk import EMBERS, PARTS as ACCOUNT_PARTS, UPDATE, scan_into_roster
from .battle_ocr import read_battle_hud, read_wave_counter
from .client import BridgeClient, BridgeError, CardChain, CardPick, MasterSkill, OrderChange, ServantSkill, SetTarget, wave_specs
from .config import APPLES, Config, ConfigError, load_config, parse_config
from .daily_quests import CLASSES as DAILY_CLASSES, KINDS as DAILY_KINDS, LEVELS as DAILY_LEVELS, DailyWalk
from .device import MAX_SWIPE_MS, Device, DeviceError, open_device
from .executor import Executor, MasterSkillFailed, ScreenLost
from .formation import PARTIES, PARTY_SIZE
from .geometry import SCRIPT_TO_IMAGE, Geometry, Point, Region
from .growth import GrowthStep, next_step, rate_pickups, summons
from .locations import ENHANCE_CARD_Y, FORMATION_CARD_Y, PARTY_COUNT, Locations
from .logging_fmt import describe
from .loop import MINI_PEEKS, BattleLoop
from .materials import Cost
from .menus import SECTIONS, MenuStep
from .navigator import RECOMMEND_TIMEOUT_S, Navigator
from .party_reader import party_support_slot, read_party_from_frames
from .party_setup import PartyWalk, cost_limit, member
from .policy import GuardedDevice, allowed_apples, check_spending
from .raising import ascend, ascension_price, raise_skill, skill_price
from .roster_scanner import load_roster
from .screens import RAISING, SCREENS as GAME_SCREENS, ScreenWalk
from .state import BattleState
from .story_run import StoryRun
from .vision import Frame, dialog_kind, locations_for, party_dot, screen_name

log = logging.getLogger("harness")

EXPECTED_ERRORS = (ConfigError, DeviceError, BridgeError, ScreenLost, MasterSkillFailed, ScanError, ValueError, OSError)
DRY_RUN_SCREEN = 1920, 1080  # for the points of a dry run without a device

# Names of `vision.screen_name` -> those of get_screen_state; the others are the same
SCREENS = {"stamina": "ap_refill", "story": "story_cutscene"}
# After one of these, the next battle screen belongs to another battle
BATTLE_OVER = {"menu", "start_question", "ap_refill", "support", "party", "results", "drops", "rank_up", "friend_request", "repeat",
               "interlude", "inventory_full"}
# Android packages, as listed in FGA's `GameServerEnum.kt`
PACKAGES = {"Kr": "com.netmarble.fgok", "En": "com.aniplex.fategrandorder.en", "Jp": "com.aniplex.fategrandorder",
            "Cn": "com.bilibili.fatego", "Tw": "com.komoe.fgomycard"}

# Answers in a story scene: black boxes of one size between two bright lines. Measured on 7 Japanese screenshots of
# 640x360, where the lines reach at least 211 (upper) and 101 (lower); the same rows of 51 other screenshots stay below 27.
CHOICE_SIDES = (-920, 840)  # left edges of two strips inside the box, relative to the middle, where text never comes
CHOICE_HEIGHT = 140, 180  # between the lines; 158 to 160 there
CHOICE_BLACK = 45
CHOICE_LINES = 150, 70


# -- schemas -----------------------------------------------------------------------------------
TOOL_SCHEMAS: list[dict[str, Any]] = []  # MCP tool definitions: "name", "description", "inputSchema"
_METHODS: dict[str, tuple[Callable, dict[str, Any]]] = {}  # name -> (method, its input schema)


def _index(text: str, size: int) -> dict[str, Any]:
    return {"type": "integer", "description": text, "minimum": 0, "maximum": size - 1}


def _count(text: str, top: int) -> dict[str, Any]:
    return {"type": "integer", "description": text, "minimum": 1, "maximum": top}


def _share(text: str) -> dict[str, Any]:
    return {"type": "number", "description": text, "minimum": 0, "maximum": 1}


_RAISED = {"type": "string", "description": "Name, nickname or collection number of the servant"}
_CARD = _count("Level of the card, if there are several of this servant. Left out: the highest", 120)


def _servants(text: str, top: int | None = None) -> dict[str, Any]:
    level = {"type": "integer", "minimum": 0, "maximum": 10}
    detailed = {"name": {"type": "string"}, "np_level": {"type": "integer", "minimum": 1, "maximum": 5},
                "skill_levels": {"type": "array", "items": level | {"minimum": 1}, "minItems": 3, "maxItems": 3},
                "append2": level, "append5": level,
                "ce": {"type": "string", "description": "Craft essence key, e.g. black_grail"}}
    one = [{"type": "string", "description": "Name, nickname or collection number, e.g. koyan"},
           {"type": "object", "properties": detailed, "required": ["name"], "additionalProperties": False}]
    return {"type": "array", "description": text, "items": {"anyOf": one}, "minItems": 1} | (
        {"maxItems": top} if top else {})


def _tool(description: str, **properties: dict[str, Any]) -> Callable[[Callable], Callable]:
    """Make a method a tool. `properties` has the JSON schema of every parameter; the signature has the defaults."""
    def decorate(method: Callable) -> Callable:
        name, signature = method.__name__, inspect.signature(method)
        params = list(signature.parameters.values())[1:]
        for p in params:
            if p.default not in (p.empty, None):
                properties[p.name]["default"] = p.default
        schema = {"type": "object", "properties": {p.name: properties[p.name] for p in params},
                  "required": [p.name for p in params if p.default is p.empty], "additionalProperties": False}
        TOOL_SCHEMAS.append({"name": name, "description": description, "inputSchema": schema})
        _METHODS[name] = method, schema

        @functools.wraps(method)
        def call(self: FGOToolbox, *args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                arguments = signature.bind(self, *args, **kwargs).arguments
            except TypeError as exc:
                return _failure(name, str(exc))
            return self.call(name, dict(list(arguments.items())[1:]))

        return call

    return decorate


def tool_definitions(style: str = "mcp") -> list[dict[str, Any]]:
    """TOOL_SCHEMAS as an API for function calling wants them: "mcp", "anthropic", "openai" (Chat Completions) or "gemini"."""
    tools = deepcopy(TOOL_SCHEMAS)
    if style == "mcp":
        return tools
    if style == "anthropic":
        return [{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]} for t in tools]
    if style == "openai":
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["inputSchema"]}} for t in tools]
    if style == "gemini":  # its schemas know no "additionalProperties", and an object without properties is an error
        return [{"name": t["name"], "description": t["description"]} | (
            {"parameters": _without(t["inputSchema"], "additionalProperties")} if t["inputSchema"]["properties"] else {})
            for t in tools]
    raise ValueError(f"Unknown style {style!r}, expected mcp, anthropic, openai or gemini")


def _without(schema: Any, key: str) -> Any:
    if isinstance(schema, dict):
        return {k: _without(v, key) for k, v in schema.items() if k != key}
    return [_without(v, key) for v in schema] if isinstance(schema, list) else schema


TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": (list, tuple), "object": dict}


def _problem(schema: dict[str, Any], value: Any, where: str) -> str | None:
    """What is wrong with a value, or None. Knows the parts of JSON Schema that this module uses."""
    if options := schema.get("anyOf"):
        problems = [_problem(option, value, where) for option in options]
        return None if None in problems else " or ".join(problems)
    kind = schema["type"]
    if not isinstance(value, TYPES[kind]) or isinstance(value, bool) and kind != "boolean":
        return f"{where} must be of type {kind}, got {reprlib.repr(value)}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} must be one of {', '.join(schema['enum'])}, got {reprlib.repr(value)}"
    if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        return f"{where} has the wrong format: {reprlib.repr(value)}"
    if kind in ("integer", "number"):
        low, high = schema["minimum"], schema["maximum"]
        if not low <= value <= high:  # also true for NaN
            return f"{where} must be from {low} to {high}, got {reprlib.repr(value)}"
    if kind == "array":
        low, high = schema.get("minItems", 0), schema.get("maxItems", math.inf)
        if not low <= len(value) <= high:
            return f"{where} must have {low if low == high else f'{low} to {high}'} entries, got {len(value)}"
        return next(filter(None, (_problem(schema["items"], v, f"{where}[{i}]") for i, v in enumerate(value))), None)
    if kind == "object":
        if unknown := [str(k) for k in value if k not in schema["properties"]]:
            return f"{where}: unknown name(s) {', '.join(unknown)}; expected {', '.join(schema['properties']) or 'none'}"
        if missing := [k for k in schema["required"] if k not in value]:
            return f"{where}: missing {', '.join(missing)}"
        return next(filter(None, (_problem(schema["properties"][k], v, k if where == "arguments" else f"{where}.{k}")
                                  for k, v in value.items())), None)
    return None


# -- helpers -----------------------------------------------------------------------------------
def _failure(name: str, error: str) -> dict[str, Any]:
    return {"ok": False, "tool": name, "error": error}


class _Warnings(logging.Handler):
    """Collects what the harness logs during a call, which the caller would not see otherwise."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.texts: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.texts.append(record.getMessage())


class _LookOnly:
    """Shows the screen of a device and refuses any input, so that no mistake can make a dry run touch the game."""

    def __init__(self, device: Device) -> None:
        self.screenshot = device.screenshot

    def _refuse(self, *args: Any) -> None:
        raise DeviceError("This is a dry run; the device was not touched")

    tap = swipe = keyevent = back = _refuse


def story_choices(frame: Frame, loc: Locations) -> list[Point]:
    """Centres of the answers to choose from in a story scene, from the top. Empty if there are none."""
    middle, unit = loc.geo.center_x, 1 / SCRIPT_TO_IMAGE
    rows = np.hstack([frame.crop(Region(middle + x, 0, 80, loc.geo.bottom)) for x in CHOICE_SIDES])
    black = np.percentile(rows, 95, axis=1) < CHOICE_BLACK  # the corners are cut off, and the left side has a pattern
    edges = np.flatnonzero(np.diff(np.concatenate([[0], black, [0]])))
    found = []
    for top, end in zip(edges[::2], edges[1::2]):
        above, below = rows[max(top - 5, 0) : top], rows[end : end + 5]
        if CHOICE_HEIGHT[0] <= (end - top) * unit <= CHOICE_HEIGHT[1] and len(above) and len(below) and (
                above.min(axis=1).max() >= CHOICE_LINES[0] and below.min(axis=1).max() >= CHOICE_LINES[1]):
            found.append(Point(middle, float(top + end) / 2 * unit))
    return found


def classify_screen(frame: Frame, loc: Locations) -> str:
    """The name of the screen for `get_screen_state`."""
    name = screen_name(frame, loc) or ("party" if party_dot(frame, loc) is not None else "unknown")
    return "story_choice" if name == "story" and story_choices(frame, loc) else SCREENS.get(name, name)


def _tap(point: Point, label: str) -> MenuStep:
    return MenuStep("tap", point, label)


# -- toolbox -----------------------------------------------------------------------------------
class FGOToolbox:
    """The tools, for one account on one device.

    `config` is a Config, its JSON as a dict, or the path of a harness_config.json. Without a `device` the one from the
    config is opened when the first tool needs it. In a dry run, tools that would tap return what they would tap.
    """

    def __init__(self, config: Config | dict[str, Any] | str | Path, device: Device | None = None, dry_run: bool = True, *,
                 client: BridgeClient | None = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        folder = Path(".")
        if isinstance(config, dict):
            config = parse_config(config)
        elif not isinstance(config, Config):
            folder = Path(config).parent
            config = load_config(config)
        self.cfg, self.device, self.dry_run = config, device, dry_run is not False
        self.client = client or (BridgeClient(config.bridge) if config.bridge.enabled else None)
        self.roster_path = Path(config.roster_path or folder / "roster.json")
        self._sleep, self._clock = sleep, clock
        self._wait = config.delays.stretch(sleep)
        self._ex: Executor | None = None
        self._battle: BattleLoop | None = None  # keeps track of the battle that is going on
        self._cards_played = False  # so the next battle screen is a new turn
        self._wave = 0  # last one that was read, from 1

    def call(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Check the arguments and run a tool. null is the same as leaving an optional argument out."""
        if not isinstance(tool_name, str) or tool_name not in _METHODS:
            return _failure(str(tool_name), f"Unknown tool, expected one of: {', '.join(_METHODS)}")
        method, schema = _METHODS[tool_name]
        warnings = _Warnings()
        log.addHandler(warnings)
        try:
            if isinstance(arguments, dict):
                arguments = {k: v for k, v in arguments.items() if v is not None or k in schema["required"]}
            elif arguments is None:
                arguments = {}
            if problem := _problem(schema, arguments, "arguments"):
                raise ValueError(problem)
            data = json.loads(json.dumps(method(self, **arguments), allow_nan=False))
            result = {"ok": True, "tool": tool_name, "data": data}
        except EXPECTED_ERRORS as exc:
            result = _failure(tool_name, str(exc) or type(exc).__name__)
        except Exception as exc:  # a bug, but the caller still gets an answer
            log.removeHandler(warnings)
            log.exception("The tool %s failed", tool_name)
            result = _failure(tool_name, f"{type(exc).__name__}: {exc}")
        finally:
            log.removeHandler(warnings)
        if warnings.texts:
            result["warnings"] = warnings.texts
        return result

    # -- device --------------------------------------------------------------------------------
    def _executor(self) -> Executor:
        if self._ex is None:
            if self.device is None:
                self.device = open_device(self.cfg.adb_serial, self.cfg.adb_path)
            device = _LookOnly(self.device) if self.dry_run else GuardedDevice(self.device, self.cfg, self._clock)
            self._ex = Executor(device, self.cfg, self._sleep, self._clock)
        return self._ex

    def _start(self, *screens: str) -> tuple[Device | None, Locations]:
        """The device and the tap points of its screen. A dry run opens no device by itself.

        `screens`: where the tool may start. On any other screen that is known it is refused, because its taps would hit
        something else there. A dry run cannot get to the right screen, so it is not refused.
        """
        if self.dry_run and self.device is None:
            return None, Locations(Geometry(*DRY_RUN_SCREEN), self.cfg.server)
        ex = self._executor()
        frame = ex.frame()
        if screens and not self.dry_run:
            name = classify_screen(frame, locations_for(frame))
            if name not in screens:
                raise ScreenLost(f"Nothing was tapped: this is the {name} screen, but the tool starts on: {', '.join(screens)}")
        return ex.device, ex.loc

    def _only_korean(self, what: str) -> None:
        if self.cfg.server != "Kr":
            raise ValueError(f"{what} can only be used on the Korean server")

    def _spend(self, what: str) -> None:
        """Refuse a tool that would spend what the config does not allow. A dry run spends nothing, but says so."""
        try:
            check_spending(self.cfg.policy, what)
        except ValueError as exc:
            if not self.dry_run:
                raise
            log.warning("Would be refused: %s", exc)

    def _report(self, loc: Locations, steps: Iterable[MenuStep]) -> dict[str, Any]:
        """What was tapped, or would be, in device pixels. Repeated steps are listed once with "times"."""
        out = []
        for step, same in itertools.groupby(steps):
            x, y = loc.geo.to_screen(step.point)
            entry: dict[str, Any] = {"action": step.action, "label": step.label, "x": x, "y": y}
            if step.end is not None:
                entry["x2"], entry["y2"] = loc.geo.to_screen(step.end)
            if (times := len(list(same))) > 1:
                entry["times"] = times
            out.append(entry)
        return {"dry_run": self.dry_run, "screen_size": [loc.geo.screen_w, loc.geo.screen_h], "steps": out}

    # -- perception ----------------------------------------------------------------------------
    @_tool("Look at the game and name the screen: menu (Terminal or quest list), support, party, battle, results, drops, "
           "ap_refill, story_cutscene, story_choice, friend_request, repeat, retry (connection lost), rank_up, interlude, "
           "inventory_full, notice (login bonus; tap its button at the bottom), news and help (tap the X at the top right), "
           "touch (tap anywhere), defeated, or unknown (also "
           "while loading and during attack animations). On story_choice, \"choices\" has the places to pass to `tap`. On defeated and ap_refill some buttons spend Saint Quartz.")
    def get_screen_state(self) -> dict[str, Any]:
        image = self._executor().device.screenshot()
        h, w = image.shape[:2]
        data: dict[str, Any] = {"screen": "unknown", "width": w, "height": h, "landscape": w > h}
        if w <= h:  # FGO is always landscape, so it is not in front
            return data
        frame = Frame(image, self.cfg.server)
        loc = locations_for(frame)
        data["screen"] = classify_screen(frame, loc)
        if data["screen"] in BATTLE_OVER:
            self._battle = None
        if data["screen"] == "story_choice":
            data["choices"] = [{"x_norm": round(p.x / loc.geo.right, 4), "y_norm": round(p.y / loc.geo.bottom, 4)}
                               for p in story_choices(frame, loc)]
        return data

    def _turn(self) -> BattleState:
        """Bring the state of the battle up to date with the screen, without a tap."""
        ex = self._executor()
        frame = ex.frame()
        ex.calibrate(frame)
        if (name := classify_screen(frame, ex.loc)) != "battle":
            raise ScreenLost(f"This needs the battle screen with the Attack button, but the screen is: {name}")
        if dialog_kind(frame, ex.loc):
            raise ScreenLost("A skill dialog is open; answer or close it first")
        if wave := read_wave_counter(frame, ex.loc):
            if wave[0] < self._wave:  # it only goes up during a battle
                self._battle = None
            self._wave = wave[0]
        new = self._battle is None
        if new:
            self._battle = BattleLoop(self.cfg, ex, self.client)
        state = self._battle.state
        if new or self._cards_played:
            state.begin_turn(frame, ex.loc)
            self._cards_played = False
        for slot in range(3):
            state.check_slot(slot, frame, ex.loc)
        state.reads.clear()  # so that no number of an earlier screen is left in it
        state.read_battle(frame, ex.loc)
        return state

    @_tool("Read the battle screen without a tap. Lists go by screen slot from the left; null means empty or not readable, "
           "never zero. mini_hand is the hand over the Attack button (card: B, A or Q; servant_idx is null if the owner is "
           "not known). reserve lists the back line in the order that order_change counts. Skill cooldowns are found by "
           "comparing the icons with the first look, so call this on turn 1 of a battle before using any skill; the "
           "number of turns left is an estimate, 0 means ready.")
    def read_battle_state(self) -> dict[str, Any]:
        state = self._turn()
        ex, names = self._ex, self.cfg.party
        hud = read_battle_hud(ex.last_frame, ex.loc)

        def numbers(name: str, values: Sequence[int | None]) -> list[int | None]:  # else what the user taught the reader
            return [state.reads.get(f"{name}{i}") if v is None else v for i, v in enumerate(values)]

        hand = state.read_mini_hand(ex.last_frame, ex.loc)
        for _ in range(MINI_PEEKS - 1):
            if hand is not None:
                break
            self._wait(self.cfg.delays.poll)  # the cards may still be moving
            hand = state.read_mini_hand(ex.frame(), ex.loc)
        return {
            "turn": state.turn,
            "wave": hud.wave and hud.wave[0],
            "total_waves": hud.wave and hud.wave[1],
            "party": [None if m is None else names[m] for m in state.field],
            "reserve": [names[m] for m in state.queue],
            "ally_hp": numbers("party_hp", hud.ally_hp),
            "ally_np": numbers("party_np", hud.ally_np),
            "enemy_hp": numbers("enemy_hp", hud.enemy_hp),
            "stars": state.stars,
            "cooldowns": [None if m is None else state.cooldowns[m] for m in state.field],
            "master_cooldowns": state.master_cd,
            "mini_hand": hand and [{"index": c.index, "card": c.card, "servant_idx": c.slot} for c in hand.cards],
        }

    @_tool("Read the party screen (Party Setup or the one before a quest): active skill levels, NP level, append skills 2 "
           "and 5 (0 = locked) of the six slots, and which slot has the SUPPORT ribbon. Takes a few seconds, because the "
           "status bars alternate. null means not readable. It does not recognise who the servants are.")
    def read_party_screen(self) -> dict[str, Any]:
        ex, cfg = self._executor(), self.cfg.party_read
        frames = [ex.frame()]
        if (name := classify_screen(frames[0], ex.loc)) != "party":
            raise ScreenLost(f"This needs the party screen, but the screen is: {name}")
        while True:
            self._sleep(cfg.interval_s if len(frames) == 1 else cfg.interval_s / 2)
            frames.append(ex.frame())
            reads = read_party_from_frames(frames, ex.loc)
            both = any(r.np_level for r in reads) and any(r.append2 is not None for r in reads)
            if both or len(frames) >= cfg.max_frames:
                break
        return {"slots": [{"slot_idx" if k == "slot" else k: v for k, v in asdict(r).items()} for r in reads],
                "support_slot": party_support_slot(frames[0], ex.loc)}

    def _roster_file(self, path: str | None = None) -> Path:
        file = Path(path or self.roster_path)
        if not file.is_file():
            raise ValueError(f"There is no roster at {file}. Create it with: python -m harness roster --init")
        return file

    @_tool("The servants and craft essences of this account from the roster file. Levels that are not known are left out.")
    def get_roster(self) -> dict[str, Any]:
        file = self._roster_file()
        return {"path": str(file), **{k: v for k, v in load_roster(file).items() if k not in ("_items", "_resources")}}

    @_tool("QP, apples, embers and all other items of this account as of the last scan. scanned_at says when the roster file "
           "was last changed. scan_account reads them again. Touches no device.")
    def get_resources(self) -> dict[str, Any]:
        file = self._roster_file()
        roster = load_roster(file)
        if "_resources" not in roster:
            raise ValueError("Items were not read yet. Call scan_account with parts [\"resources\"]")
        return {**roster["_resources"], "items": roster["_items"], "embers": roster.get("_materials", {}).get("embers"),
                "scanned_at": datetime.fromtimestamp(file.stat().st_mtime).isoformat(timespec="minutes")}

    @_tool("Read the account from the lists of the game into the roster file. It opens lists, sorts and scrolls them, and never "
           "presses a button that enhances, sells or uses something. Start on the Terminal, My Room, Formation or Enhance menu. "
           "Blocks: servants take 9 minutes, ces (craft essences) 4, resources (QP and items) 2. changes takes 2 and reads only "
           "the servants that are new or have grown, once all were read. embers takes 1 and only counts the cards that raise "
           "servants. A part that cannot be read with certainty is not saved.",
           parts={"type": "array", "items": {"type": "string", "enum": [*ACCOUNT_PARTS, UPDATE, EMBERS]}, "minItems": 1,
                  "description": "What to read. Left out: everything"})
    def scan_account(self, parts: list[str] | None = None) -> dict[str, Any]:
        parts = [p for p in (*ACCOUNT_PARTS, UPDATE, EMBERS) if p in (parts or ACCOUNT_PARTS)]
        if self.dry_run:
            return {"dry_run": True, "parts": parts, "path": str(self.roster_path)}
        out: dict[str, Any] = {"dry_run": False, "path": str(self.roster_path)}
        device = self._executor().device
        for part, old, new in scan_into_roster(self.roster_path, device, parts, sleep=self._wait):
            out[part] = ({"owned": len(new["servants"]), "changes": changes(old, new)} if part in ("servants", UPDATE) else
                         {"kinds": len(new["_ces"]), "cards": sum(c["copies"] for c in new["_ces"])} if part == "ces" else
                         new["_materials"] if part == EMBERS else
                         {**new["_resources"], "items": len(new["_items"])})
        return out

    # -- battle --------------------------------------------------------------------------------
    def _act(self, steps: Callable[[Locations], list[MenuStep]], plan: Callable[[BattleState], Any]) -> dict[str, Any]:
        """Do one action of the skill phase. `plan` makes it for the current state or raises ValueError. A dry run does
        not need a battle and shows the main taps, which `steps` lists."""
        if self.dry_run:
            _, loc = self._start()
            return self._report(loc, steps(loc))
        state = self._turn()
        action = plan(state)
        self._battle._check(action)
        done = describe([action], state)[0]  # before it changes who stands where
        self._battle._perform(action)
        return {"dry_run": False, "action": done}

    @staticmethod
    def _check_target(skills: Sequence[Any], skill: int, target: int | None) -> None:
        """A missing target would leave the dialog open, and a needless one would tap something else."""
        from simulator import TargetType

        if skill >= len(skills):
            return  # an unknown servant or Mystic Code
        needed = any(e.target in (TargetType.ONE_ALLY, TargetType.NOT_ONE_ALLY) for e in skills[skill].effects)
        if needed and target is None:
            raise ValueError(f"{skills[skill].name} needs ally_target_idx")
        if target is not None and not needed:
            raise ValueError(f"{skills[skill].name} takes no target; leave ally_target_idx out")

    @_tool("Use a skill of a servant in the front line and wait for its animation. Start on the battle screen. Fails without "
           "a tap if the skill is on cooldown. Skills that open another choice, e.g. of the NP type, take the option from "
           "the config.",
           servant_idx=_index("Slot in the front line, 0 = left", 3), skill_idx=_index("0 = first skill", 3),
           ally_target_idx=_index("Slot of the ally it is used on. Only for skills that ask for one, and required there", 3))
    def use_servant_skill(self, servant_idx: int, skill_idx: int, ally_target_idx: int | None = None) -> dict[str, Any]:
        def steps(loc: Locations) -> list[MenuStep]:
            return [_tap(loc.skill(servant_idx, skill_idx), f"skill_{servant_idx}_{skill_idx}"),
                    *self._target_step(loc, ally_target_idx)]

        def plan(state: BattleState) -> ServantSkill:
            if (member := state.field[servant_idx]) is None:
                raise ValueError(f"Nobody stands in slot {servant_idx}")
            self._check_target(state.buffs.members[member].skills, skill_idx, ally_target_idx)
            return ServantSkill(servant_idx, skill_idx, ally_target_idx)

        result = self._act(steps, plan)
        if not self.dry_run:
            state = self._battle.state
            if (state.field[servant_idx], skill_idx) in state.refused:
                raise ScreenLost("The skill was cancelled because its dialog could not be answered. It counts as not usable "
                                 "for the rest of the battle; if it offers a choice, add it to choice_skills in the config")
        return result

    @staticmethod
    def _target_step(loc: Locations, target: int | None) -> list[MenuStep]:
        return [] if target is None else [_tap(loc.skill_target(target, [True] * 3), f"ally_target_{target}")]

    @_tool("Use a skill of the Mystic Code. Start on the battle screen. Use order_change for Order Change.",
           skill_idx=_index("0 = first skill", 3),
           ally_target_idx=_index("Slot of the ally it is used on. Only for skills that ask for one, and required there", 3))
    def use_master_skill(self, skill_idx: int, ally_target_idx: int | None = None) -> dict[str, Any]:
        from simulator import MYSTIC_CODES

        if skill_idx == 2 and self.cfg.mystic_code == "combat_uniform":
            raise ValueError("This skill is Order Change; use order_change")
        code = MYSTIC_CODES.get(self.cfg.mystic_code)
        self._check_target(code.skills if code else (), skill_idx, ally_target_idx)
        return self._act(lambda loc: [
            _tap(loc.master_open, "master_menu"), _tap(loc.master_skill(skill_idx), f"master_skill_{skill_idx}"),
            *self._target_step(loc, ally_target_idx)], lambda state: MasterSkill(skill_idx, ally_target_idx))

    @_tool("Swap a servant of the front line with one of the back line, with the Combat Uniform's third skill. Start on the "
           "battle screen.",
           front_idx=_index("Slot in the front line, 0 = left", 3),
           back_idx=_index("Place in the back line, as in \"reserve\" of read_battle_state", 3))
    def order_change(self, front_idx: int, back_idx: int) -> dict[str, Any]:
        if self.cfg.mystic_code != "combat_uniform":
            raise ValueError(f"The Mystic Code of the config, {self.cfg.mystic_code}, has no Order Change")
        return self._act(lambda loc: [
            _tap(loc.master_open, "master_menu"), _tap(loc.master_skill(2), "master_skill_2"),
            _tap(loc.order_change_member(front_idx, reserve=False), f"front_{front_idx}"),
            _tap(loc.order_change_member(back_idx, reserve=True), f"back_{back_idx}"),
            _tap(loc.order_change_ok, "order_change_ok")], lambda state: OrderChange(front_idx, back_idx))

    @_tool("Aim attacks and skills at an enemy. Start on the battle screen.",
           enemy_idx=_index("Screen slot of the enemy, 0 = left, as in \"enemy_hp\" of read_battle_state", 3))
    def set_enemy_target(self, enemy_idx: int) -> dict[str, Any]:
        def plan(state: BattleState) -> SetTarget:
            enemy = state.enemy_slots.index(enemy_idx)  # the battle state counts enemies, not slots
            if enemy >= len(state.wave_enemies) or not state.enemy_alive[enemy]:
                raise ValueError(f"There is no living enemy in slot {enemy_idx}")
            return SetTarget(enemy)

        return self._act(lambda loc: [_tap(loc.enemy(enemy_idx), f"enemy_{enemy_idx}")], plan)

    @_tool("End the turn: press Attack and play three cards in this order. Start on the battle screen, after the skills. "
           "Returns right after the last tap. Then call get_screen_state until it says battle (your next turn) or something "
           "else that is not unknown.",
           picks={"type": "array", "description": "Three different cards", "minItems": 3, "maxItems": 3, "items": {
               "type": "object", "required": ["kind", "index"], "additionalProperties": False, "properties": {
                   "kind": {"type": "string", "enum": ["card", "np"]},
                   "index": _index("card: place in the hand, 0 to 4 from the left. np: slot of the servant, 0 to 2", 5)}}})
    def play_cards(self, picks: list[dict[str, Any]]) -> dict[str, Any]:
        chain = CardChain(tuple(CardPick(p["kind"], p["index"]) for p in picks))
        nps = [p.index for p in chain.cards if p.kind == "np"]
        if any(slot > 2 for slot in nps):
            raise ValueError("The index of an np is the slot of its servant, 0 to 2")
        if len(set(chain.cards)) != 3:
            raise ValueError("The same card is picked twice")
        if self.dry_run:
            _, loc = self._start()
            return self._report(loc, [_tap(loc.attack, "attack"), *(
                _tap(loc.np(p.index) if p.kind == "np" else loc.card(p.index), f"{p.kind}_{p.index}") for p in chain.cards)])
        state = self._turn()
        for slot in nps:
            if (member := state.field[slot]) is None:
                raise ValueError(f"Nobody stands in slot {slot}")
            if state.np.get(member, 100) < 100:
                raise ValueError(f"The NP in slot {slot} is not ready ({state.np[member]:.0f}%)")
        hand = self._battle._read_hand("cards")
        done = describe([chain], state, hand)[0]
        self._ex.play_cards(chain)
        self._cards_played = True
        state.cards_played(chain, hand)
        return {"dry_run": False, "action": done}

    # -- menus, formation, growth --------------------------------------------------------------
    @_tool("Go to a screen of the menus and check that it is there. Start on any screen of the menus outside a quest: the Terminal, "
           "Formation, Enhance, My Room, or a list that they open. With a servant it is also chosen, so that the screen shows "
           "what raising it needs. Presses no button that uses something up. Korean server only.",
           screen={"type": "string", "enum": list(GAME_SCREENS), "description": "servant_level = raise the level with embers, "
                   "servant_ascension = raise the level limit, servant_skill and servant_append = raise skills, items = materials, "
                   "spirit_origins = all servants and craft essences"},
           servant={"type": "string", "description": f"Name, nickname or collection number. Only for {', '.join(RAISING)}"},
           level=_CARD)
    def open_screen(self, screen: str, servant: str | None = None, level: int | None = None) -> dict[str, Any]:
        self._only_korean("The menus")
        ScreenWalk.check(screen, servant, level)
        if self.dry_run:
            return {"dry_run": True, "screen": screen, "servant": servant, "level": level}
        self._start("menu", "unknown", "notice", "news", "help")
        return {"dry_run": False, **ScreenWalk(self._executor().device, sleep=self._wait).open(screen, servant, level)}

    @_tool("Open a section of the menu bar, and optionally one of its entries. Start on the Terminal with the bar closed. "
           "Taps fixed places without checking where they lead, so prefer open_screen where it can go there. Entries, only for "
           f"formation: {', '.join(FORMATION_CARD_Y)}; only for enhance: {', '.join(ENHANCE_CARD_Y)}.",
           section={"type": "string", "enum": list(SECTIONS), "description": "terminal goes back to the Terminal"},
           sub={"type": "string", "enum": [*FORMATION_CARD_Y, *ENHANCE_CARD_Y], "description": "Entry of the section"})
    def go_to_menu(self, section: str, sub: str | None = None) -> dict[str, Any]:
        device, loc = self._start("menu", "unknown")
        return self._report(loc, menus.go_to_menu(device, loc, section, sub, dry_run=self.dry_run))

    @_tool("Go to a daily quest of the Chaldea Gate and open it, up to its support screen. Spends nothing: AP is spent when the "
           "quest starts, e.g. by run_farm, which can go on from there. Start on the Terminal, another menu or the list of daily "
           "quests. Fails if there is no such quest today. If there is too little AP, it ends on the AP list. Korean server only.",
           kind={"type": "string", "enum": list(DAILY_KINDS), "description": "embers = ember gathering, training = training "
                 "grounds with gems and pieces of a class, qp = treasure vault"},
           class_name={"type": "string", "enum": list(DAILY_CLASSES), "description": "Class of the training ground"},
           level={"type": "integer", "minimum": DAILY_LEVELS[0], "maximum": DAILY_LEVELS[-1], "description":
                  f"Recommended level: {', '.join(map(str, DAILY_LEVELS))}. Left out: the hardest one"},
           or_easier={"type": "boolean", "description": "Take the hardest one below `level` if there is none of it"})
    def open_daily_quest(self, kind: str, class_name: str | None = None, level: int | None = None,
                         or_easier: bool = False) -> dict[str, Any]:
        if (kind == "training") != (class_name is not None):
            raise ValueError("class_name is needed for a training ground, and only there")
        if level is not None and level not in DAILY_LEVELS:
            raise ValueError(f"level must be one of {', '.join(map(str, DAILY_LEVELS))}")
        self._only_korean("The daily quests")
        if self.dry_run:
            return {"dry_run": True, "kind": kind, "class_name": class_name, "level": level}
        quest = DailyWalk(self._executor().device, sleep=self._wait).open(kind, class_name, level, or_easier)
        return {"dry_run": False, "kind": quest.kind, "class_name": quest.class_name, "level": quest.level,
                "screen": self.get_screen_state().get("data", {}).get("screen")}

    @_tool("Read the highest party cost of the account. Start on a party screen, or on one with the MENU button. Opens a list "
           "and closes it; changes nothing. Korean server only.")
    def get_party_limit(self) -> dict[str, Any]:
        self._only_korean("The party screen")
        if self.dry_run:
            return {"dry_run": True}
        return {"dry_run": False, "max_cost": PartyWalk(self._executor().device, sleep=self._wait).limit()}

    @_tool("Put own servants into a saved party and save it. Start on the party screen before a battle or on any screen with the "
           "MENU button, from where it opens the party screen itself. The servants fill the slots that the support leaves free, "
           "front line first. Takes about 15 seconds for each servant. Spends nothing and does not start the quest. If anything "
           "goes wrong, the party stays as it was. Korean server only.",
           members={"type": "array", "minItems": 1, "maxItems": PARTY_SIZE - 1, "description": "In the order of the party, e.g. the "
                    "members of best_party of check_quest_readiness that are not friends",
                    "items": {"type": "object", "required": ["name"], "additionalProperties": False, "properties": {
                        "name": {"type": "string", "description": "Name, nickname or collection number"},
                        "level": _count("Level of the card, if there are several of this servant", 120),
                        "ce": {"type": "string", "description": "Craft essence key, e.g. black_grail"}}}},
           party_index=_index("0 = party 1. Left out: recommended_party of the config, which may always be replaced", PARTY_COUNT),
           overwrite={"type": "boolean", "description": "Replace a party that already has servants. Only if the player has said "
                      "that this party may be replaced"})
    def set_party(self, members: list[dict[str, Any]], party_index: int | None = None, overwrite: bool = False) -> dict[str, Any]:
        self._only_korean("The party screen")
        usual = self.cfg.recommended_party - 1
        party_index = usual if party_index is None else party_index
        wanted = [member(m["name"], m.get("level"), m.get("ce")) for m in members]
        if self.dry_run:
            return {"dry_run": True, "party_index": party_index, "members": members}
        done = PartyWalk(self._executor().device, sleep=self._wait).set_party(
            wanted, party_index, overwrite=overwrite or party_index == usual)
        return {"dry_run": False, "party_index": party_index, "support_slot": done["support_slot"], "cost": done["cost"],
                "max_cost": done["limit"], "slots": dict(zip(map(str, done["slots"]), members))}

    @_tool("Switch to a saved party. Start on a party screen.", party_index=_index("0 = party 1", PARTIES))
    def switch_party_preset(self, party_index: int) -> dict[str, Any]:
        device, loc = self._start("party", "unknown")
        return self._report(loc, formation.switch_party_preset(device, loc, party_index, dry_run=self.dry_run))

    @_tool("Open the list of servants or craft essences for a slot of the party. Start on a party screen. Whom to pick has "
           "to be found on the screen; pick with `tap`.",
           slot_idx=_index("0 to 2 = front line, 3 to 5 = back line", PARTY_SIZE),
           ce={"type": "boolean", "description": "true opens the craft essences instead of the servants"})
    def open_party_slot(self, slot_idx: int, ce: bool = False) -> dict[str, Any]:
        device, loc = self._start("party", "unknown")
        return self._report(loc, formation.open_party_slot(device, loc, slot_idx, ce=ce, dry_run=self.dry_run))

    @_tool("Change the Mystic Code by swiping from the equipped one to another. Start on a party screen. The config's "
           "mystic_code is not changed, and battles are planned with that one.",
           current_idx=_index("Place of the equipped Mystic Code in the game's list, 0 = first", 100),
           target_idx=_index("Place of the wanted one", 100))
    def select_mystic_code(self, current_idx: int, target_idx: int) -> dict[str, Any]:
        device, loc = self._start("party", "unknown")
        steps = formation.select_mystic_code(device, loc, current_idx, target_idx, dry_run=self.dry_run)
        return self._report(loc, steps)

    @_tool("Level a servant with the embers that the game's Auto-Select picks. Uses up embers and QP, never cards chosen by "
           "hand. Start on the servant enhancement screen with the servant already chosen, e.g. by open_screen. Needs \"embers\" and \"qp\" in "
           "policy.spend of the config.",
           rounds=_count("How often to enhance", 100))
    def enhance_servant_embers(self, rounds: int = 1) -> dict[str, Any]:
        for what in ("embers", "qp"):
            self._spend(what)
        device, loc = self._start("unknown")  # that screen has no name yet, but no other known one is right
        return self._report(loc, menus.enhance_servant_auto_embers(device, loc, rounds=rounds, dry_run=self.dry_run))

    @_tool("Raise a skill by one level, with materials and QP. Goes to the screen by itself, from any screen of the menus, and "
           "only does it if the game asks for what the cost table says. The roster file is brought up to date. Never takes "
           "Crystallized Lore, so 9 is the highest level. Needs \"materials\" and \"qp\" in policy.spend of the config, and what "
           "it takes in the roster file. Korean server only.",
           servant=_RAISED, skill={"type": "integer", "minimum": 1, "maximum": 3, "description": "1 = the left one"}, level=_CARD)
    def raise_skill(self, servant: str, skill: int, level: int | None = None) -> dict[str, Any]:
        return self._with_materials(skill_price(load_roster(self._roster_file()), servant, level, skill),
                                    lambda device: raise_skill(self.roster_path, device, servant, level, skill, sleep=self._wait))

    @_tool("Ascend a servant once, with materials and QP, for ten more levels. It has to be at its highest level. Like raise_skill "
           "otherwise.", servant=_RAISED, level=_CARD)
    def ascend_servant(self, servant: str, level: int | None = None) -> dict[str, Any]:
        return self._with_materials(ascension_price(load_roster(self._roster_file()), servant, level),
                                    lambda device: ascend(self.roster_path, device, servant, level, sleep=self._wait))

    def _with_materials(self, cost: Cost, act: Callable[[Device], bool]) -> dict[str, Any]:
        for what in ("materials", "qp"):
            self._spend(what)
        self._only_korean("The enhancement menus")
        answer = {"dry_run": self.dry_run, "qp": cost.qp, "items": dict(cost.items)}
        if not self.dry_run:
            self._start("menu", "unknown", "notice", "news", "help")
            if not act(self._executor().device):
                raise ValueError("The game did not offer it at this price. The roster file may be out of date: scan_account")
        return answer

    @_tool("Go to the banner of the Friend Point summon. Start on a screen with the MENU button. Summons nothing.")
    def open_summon(self) -> dict[str, Any]:
        device, loc = self._start("menu")
        return self._report(loc, gacha.open_fp_summon(device, loc, dry_run=self.dry_run, sleep=self._wait))

    @_tool("Summon ten times with Friend Points, `multis` times in a row, for 2,000 points each and nothing for the free ones of the day. "
           "Start on the Friend Point banner, e.g. by open_summon. Never spends Saint Quartz: the price is checked before every summon, "
           "and it stops on any other banner or a full inventory.",
           multis=_count("How many summons of ten", 500))
    def roll_fp_summon(self, multis: int = 1) -> dict[str, Any]:
        self._spend("friend_points")
        device, loc = self._start()  # checks the screen by itself
        return self._report(loc, gacha.roll_fp_summon(device, loc, multis=multis, dry_run=self.dry_run, sleep=self._wait))

    @_tool("Who is picked up on each banner for Saint Quartz, as collection numbers. Start on the Friend Point banner, e.g. by "
           "open_summon, and it ends there. Takes about a minute and summons nothing. With `quest_key`, \"gain\" says how much more often that "
           "battle is won after eleven summons there, or null if nobody helps.",
           quest_key={"type": "string", "description": "A battle as in list_quests"})
    def read_pickups(self, quest_key: str | None = None) -> dict[str, Any]:
        self._only_korean("The summon screens")
        if self.dry_run:
            return {"dry_run": True}
        device, loc = self._start("menu")
        left = gacha.quartz(device, loc, sleep=self._wait)
        found = gacha.read_pickups(device, loc, sleep=self._wait)
        rated = rate_pickups(self.roster_path, quest_key, [p for p in found if p]) if quest_key else {}
        return {"dry_run": False, "saint_quartz": left, "cost": gacha.QUARTZ.cost,
                "banners": [{"pickup": list(p)} | ({"gain": rated.get(p)} if quest_key else {}) for p in found]}

    @_tool("Summon eleven times with 30 Saint Quartz, on the banner that picks up exactly these servants. Refused unless the player "
           "has switched it on in the settings. Start on the Friend Point banner, where read_pickups ends. The price is checked on the banner, "
           "in the dialog and afterwards.",
           pickup={"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": 9999}, "minItems": 1, "maxItems": 5,
                   "description": "Collection numbers as from read_pickups, in the same order"})
    def roll_quartz_summon(self, pickup: Sequence[int]) -> dict[str, Any]:
        self._spend("saint_quartz_summons")
        self._only_korean("The summon screens")
        if self.dry_run:
            return {"dry_run": True, "cost": gacha.QUARTZ.cost}
        device, loc = self._start("menu")
        return {"dry_run": False, "saint_quartz": gacha.roll_quartz_summon(device, loc, tuple(pickup), sleep=self._wait)}

    # -- autopilot -----------------------------------------------------------------------------
    def _navigate(self, cfg: Config, mode: str) -> dict[str, Any]:
        try:
            kind = StoryRun(cfg, self._executor(), self.client, roster=self.roster_path) if mode == "story" else Navigator(
                cfg, self._executor(), mode, self.client, roster=self.roster_path)
            result = kind.run()
        finally:
            self._battle, self._cards_played = None, False  # it kept track of its own battles
        return {"dry_run": False, **asdict(result)}

    @_tool("Repeat a quest on autopilot: support, battles, results, repeat. Spends AP. Start on the quest list, whose top "
           "quest is taken, or on the support screen. Blocks until it stops, minutes per run. \"outcome\" says why: done, "
           "out_of_ap, defeated, inventory_full, support_not_found, refill_failed, "
           "apples_kept (policy.keep_apples), quest_list, friend_request, max_turns, or "
           "what policy.stop_on of the config asks for: bond10, new_ce or first_reward. "
           "Never uses Saint Quartz.",
           runs=_count("Number of battles", 1000),
           refill_apple={"type": "string", "enum": list(APPLES), "description": "Apple to eat when AP runs out, none = never. "
                         "Left out: as in the config. farm.max_refills of the config limits how many"})
    def run_farm(self, runs: int = 1, refill_apple: str | None = None) -> dict[str, Any]:
        farm = replace(self.cfg.farm, runs=runs, refill_apple=refill_apple or self.cfg.farm.refill_apple)
        self._spend("ap")
        if refill_apple not in (None, "none") and not farm.max_refills:
            log.warning("farm.max_refills is 0 in the config, so no apple will be used")
        elif farm.refill_apple != "none" and farm.max_refills and farm.refill_apple not in allowed_apples(self.cfg.policy, farm):
            raise ValueError(f"The config does not allow to eat {farm.refill_apple} apples, only: "
                             f"{', '.join(self.cfg.policy.apples) or 'none'}")
        if self.dry_run:
            return {"dry_run": True, "runs": farm.runs, "refill_apple": farm.refill_apple, "max_refills": farm.max_refills}
        return self._navigate(replace(self.cfg, farm=farm), "farm")

    @_tool("Go on with the story on autopilot: scenes, supports, battles, results, and the top quest of the list. Spends AP. "
           "After a lost battle it withdraws, does what next_growth_step says as far as policy.spend allows it, and tries again, "
           "up to story.max_defeats times for each battle. Reading the account after that takes 4 minutes each time. "
           "Blocks until it stops. \"outcome\" says why: max_steps (call again to go on), no_story_quest, support, "
           "support_not_found, out_of_ap, defeated (the lost battle is still on the screen), too_hard (nothing helps), not_allowed "
           "(raising somebody would help, but policy.spend has no embers, materials or qp), raise_failed, no_daily_quest, inventory_full, "
           "friend_request, max_turns, or what policy.stop_on of the config asks for: bond10, new_ce or first_reward. Never uses "
           "Saint Quartz.",
           max_steps=_count("Number of screens to handle", 10_000))
    def advance_story(self, max_steps: int = 30) -> dict[str, Any]:
        self._spend("ap")
        story = replace(self.cfg.story, max_steps=max_steps)
        if self.dry_run:
            return {"dry_run": True, **asdict(story)}
        return self._navigate(replace(self.cfg, story=story), "story")

    # -- freeform ------------------------------------------------------------------------------
    @staticmethod
    def _pixel(loc: Locations, x: float, y: float) -> Point:
        """A place in the game area, which leaves out black borders. In script coordinates, so that `to_screen` is exact."""
        g = loc.geo
        return Point(min(int(x * g.area_w), g.area_w - 1) / g.scale, min(int(y * g.area_h), g.area_h - 1) / g.scale)

    @_tool("Tap any place of the game, for screens without a tool of their own. Nothing is checked: on some screens this "
           "can spend Saint Quartz or AP, so look first.",
           x_norm=_share("0 = left edge of the game, 1 = right"), y_norm=_share("0 = top edge, 1 = bottom"))
    def tap(self, x_norm: float, y_norm: float) -> dict[str, Any]:
        device, loc = self._start()
        step = _tap(self._pixel(loc, x_norm, y_norm), "freeform")
        if not self.dry_run:
            device.tap(*loc.geo.to_screen(step.point))
        return self._report(loc, [step])

    @_tool("Swipe between two places of the game, e.g. to scroll a list. Same coordinates as `tap`.",
           x1_norm=_share("Start, from the left"), y1_norm=_share("Start, from the top"),
           x2_norm=_share("End, from the left"), y2_norm=_share("End, from the top"),
           duration_ms=_count("Slow swipes (600) do not keep sliding", MAX_SWIPE_MS))
    def swipe(self, x1_norm: float, y1_norm: float, x2_norm: float, y2_norm: float, duration_ms: int = 300) -> dict[str, Any]:
        device, loc = self._start()
        step = MenuStep("swipe", self._pixel(loc, x1_norm, y1_norm), "freeform", self._pixel(loc, x2_norm, y2_norm))
        if not self.dry_run:
            device.swipe(*loc.geo.to_screen(step.point), *loc.geo.to_screen(step.end), duration_ms)
        return {**self._report(loc, [step]), "duration_ms": duration_ms}

    @_tool("Press the Back button of Android.")
    def press_back(self) -> dict[str, Any]:
        if not self.dry_run:
            self._executor().device.back()
        return {"dry_run": self.dry_run, "steps": [{"action": "back"}]}

    @_tool("Force-stop the game and start it again, after a crash or a freeze. Progress since the last save point of the game "
           "is lost. It takes about a minute until the title screen; call get_screen_state meanwhile.",
           package={"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$",
                    "description": f"Android package. Left out: the one of the config's server, e.g. {PACKAGES['Kr']} (Korea), "
                                   f"{PACKAGES['En']} (NA), {PACKAGES['Jp']} (Japan)"})
    def restart_game_app(self, package: str | None = None) -> dict[str, Any]:
        package = package or PACKAGES[self.cfg.server]
        # The pattern of the schema matters here: adb hands these words to a shell on the device.
        stop = ["shell", "am", "force-stop", package]
        launch = ["shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"]
        if not self.dry_run:
            run = getattr(self._executor().device, "_run", None)  # AdbDevice
            if run is None:
                raise DeviceError("This device cannot run adb commands")
            run(*stop)
            self._wait(1.0)
            if b"No activities found" in (run(*launch) or b""):  # monkey may still report success
                raise DeviceError(f"{package} is not installed on the device")
        return {"dry_run": self.dry_run, "package": package, "adb": [" ".join(stop), " ".join(launch)]}

    # -- strategy ------------------------------------------------------------------------------
    @_tool("Ask the bridge server which friend support clears the quest of the config best with this party. It simulates whole "
           "battles, up to a minute. Returns \"recommended\" and \"rankings\" with win rates and turns. Touches no device.",
           my_servants=_servants("The party in formation order, without the support", PARTY_SIZE),
           candidates=_servants("Supports to compare. Left out: the usual ones"),
           use_lookahead={"type": "boolean", "description": "Play with the turn planner: tells supports apart better, but is slower"})
    def recommend_support(self, my_servants: list[Any], candidates: list[Any] | None = None,
                          use_lookahead: bool = True) -> dict[str, Any]:
        if self.client is None:
            raise BridgeError("The bridge is turned off in the config (bridge.enabled)")
        answer = self.client.recommend_support(my_servants, candidates, use_lookahead, timeout=RECOMMEND_TIMEOUT_S,
                                               quest_waves=wave_specs(self.cfg.waves) or None)
        if answer is None:
            raise BridgeError("The bridge gave no recommendation; the reason is in the warnings")
        return answer

    @_tool("Simulate whether the account can beat a quest now. decision is FIGHT, or FARM_AND_LEVEL with an upgrade_plan of "
           "whom to raise first. Takes a minute or more. Touches no device.",
           quest_key={"type": "string", "description": "Main story battle as <quest id>/<phase>, such as 1000011/1, a boss such as "
                      "camelot_gawain, or the path of an Atlas Academy quest JSON"},
           roster_path={"type": "string", "description": "Roster file. Left out: the one get_roster reads"},
           friends=_servants("Friend supports to choose from"),
           n_eval=_count("Battles behind every win rate", 100),
           max_cost=_count("Highest party cost of the account, from get_party_limit. Left out: the cost is not looked at", 200),
           must_borrow={"type": "boolean", "description": "One of the friends always comes, as in most quests. Needed for a party "
                        "that set_party is to put in"})
    def check_quest_readiness(self, quest_key: str, roster_path: str | None = None, friends: list[Any] | None = None,
                              n_eval: int = 5, max_cost: int | None = None, must_borrow: bool = False) -> dict[str, Any]:
        roster = self._roster_file(roster_path)
        from trismegistus import orchestrator  # slow to load, and nothing else here needs it

        return orchestrator.plan_quest_attempt(roster, quest_key, n_eval=n_eval, friends=friends or (), must_borrow=must_borrow,
                                               cost_limit=cost_limit(max_cost) if max_cost else None)

    @_tool("Ask Trismegistus what to do next to beat a battle: FIGHT, LEVEL_UP or SKILL_UP a servant, or FARM_EMBER, FARM_QP or "
           "FARM_MAT. Answers from the roster file in a second or two. \"calls\" has the tools that do it, in order. "
           "\"spends\" is what policy.spend has to allow. "
           "\"summons\" are what else policy.spend allows: the model does not know them, so whether to summon is up to you, and for "
           "Saint Quartz read_pickups says where it helps. Touches no device unless `run` is true. Call scan_account after "
           "embers were used or something was farmed, because the roster file does not change by itself then.",
           quest_key={"type": "string", "description": "Main story battle as <quest id>/<phase>, such as 1000011/1, or a boss such as "
                      "camelot_gawain"},
           losses=_index("How often this battle was lost since somebody was raised", 100),
           ap={"type": "integer", "minimum": 0, "maximum": 999, "description": "AP left. Left out: not known"},
           run={"type": "boolean", "description": "Also do it, unless the config does not allow it"})
    def next_growth_step(self, quest_key: str, losses: int = 0, ap: int | None = None, run: bool = False) -> dict[str, Any]:
        roster = self._roster_file()
        step = next_step(roster, quest_key, losses=losses, ap=ap, apples=self._usable_apples(roster))
        answer = {"dry_run": self.dry_run, **step.to_json(), "summons": [s.to_json() for s in summons(self.cfg.policy.spend)]}
        if run and not self.dry_run:
            answer["results"] = self._run_step(step)
        return answer

    def _usable_apples(self, roster: Path) -> int:
        """How many a run may eat by the config, as far as the roster file knows how many there are."""
        kind, policy = self.cfg.farm.refill_apple, self.cfg.policy
        if kind not in allowed_apples(policy, self.cfg.farm):
            return 0
        owned = ((load_roster(roster).get("_resources") or {}).get("apples") or {}).get(kind, 0)
        return max(min(owned - policy.keep_apples.get(kind, 0), self.cfg.farm.max_refills), 0)

    def _run_step(self, step: GrowthStep) -> list[dict[str, Any]]:
        """The answers of the tools, up to the first one that fails."""
        for what in step.spends:
            self._spend(what)
        if step.servant and not step.helps:
            raise ValueError(f"Raising {step.servant} would hardly change the battle, so nothing was spent")
        results = []
        for name, arguments in step.calls:
            ways = [arguments]
            if name == "open_daily_quest" and step.classes:  # not every training ground is open today
                ways = [arguments | {"class_name": c} for c in step.classes]
            for way in ways:
                result = self.call(name, way)
                if result["ok"] or "no such daily quest" not in result["error"]:
                    break
            results.append(result)
            if not result["ok"]:
                break
        return results
