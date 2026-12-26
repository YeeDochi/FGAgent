"""The tool calls of `harness.tools` and their MCP server. Devices, bridge and orchestrator are always fakes."""
from __future__ import annotations

import inspect
import io
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness import mcp_server, menus, tools
from harness.account_scan import ScanError
from harness.client import BridgeClient
from harness.daily_quests import Quest
from harness.config import BridgeConfig, load_config
from harness.formation import open_party_slot, select_mystic_code, switch_party_preset
from harness.party_setup import Member
from harness.geometry import Geometry, Point
from harness.locations import Locations
from harness.mcp_server import McpServer
from harness.menus import enhance_servant_auto_embers, go_to_menu
from harness.tools import PACKAGES, TOOL_SCHEMAS, FGOToolbox, tool_definitions
from test_harness import (
    ENEMY, PARTY, REAL_PARTY, Clock, FakeGame, FakeWorld, MiniGame, PartyWorld, Recommender, draw_enemy, make_config,
    recommended, needs_faces,
)
from test_out_of_battle import Enhancing, Recorder, Screen, expected_calls
from test_summons import PICKUPS, SummonGame

ROOT = Path(__file__).parents[1]
OFF = {"bridge": {"enabled": False}, "policy": {"spend": ["ap", "friend_points", "embers", "qp"]}}

# Every tool that was asked for: required arguments, and all others with a valid value
TOOLS = {
    "get_screen_state": ({}, {}), "read_battle_state": ({}, {}), "read_party_screen": ({}, {}), "get_roster": ({}, {}),
    "get_resources": ({}, {}), "scan_account": ({}, {"parts": ["resources"]}),
    "open_daily_quest": ({"kind": "embers"}, {"level": 60}),
    "open_screen": ({"screen": "servant_level"}, {"servant": "헤라클레스", "level": 15}),
    "use_servant_skill": ({"servant_idx": 0, "skill_idx": 2}, {"ally_target_idx": 1}),
    "use_master_skill": ({"skill_idx": 0}, {"ally_target_idx": None}),
    "order_change": ({"front_idx": 0, "back_idx": 2}, {}),
    "set_enemy_target": ({"enemy_idx": 1}, {}),
    "play_cards": ({"picks": [{"kind": "np", "index": 0}, {"kind": "card", "index": 4}, {"kind": "card", "index": 0}]}, {}),
    "go_to_menu": ({"section": "formation"}, {"sub": "party_setup"}),
    "switch_party_preset": ({"party_index": 9}, {}),
    "open_party_slot": ({"slot_idx": 5}, {"ce": True}),
    "get_party_limit": ({}, {}),
    "set_party": ({"members": [{"name": "Gilgamesh"}]}, {"party_index": 3, "overwrite": True}),
    "select_mystic_code": ({"current_idx": 0, "target_idx": 2}, {}),
    "enhance_servant_embers": ({}, {"rounds": 2}),
    "raise_skill": ({"servant": "Heracles", "skill": 1}, {"level": 15}),
    "ascend_servant": ({"servant": "Heracles"}, {"level": 40}),
    "open_summon": ({}, {}),
    "roll_fp_summon": ({}, {"multis": 2}),
    "read_pickups": ({}, {"quest_key": "camelot_gawain"}),
    "roll_quartz_summon": ({"pickup": [316, 335]}, {}),
    "run_farm": ({}, {"runs": 2, "refill_apple": "gold"}),
    "advance_story": ({}, {"max_steps": 5}),
    "tap": ({"x_norm": 0.5, "y_norm": 0.5}, {}),
    "swipe": ({"x1_norm": 0.5, "y1_norm": 0.8, "x2_norm": 0.5, "y2_norm": 0.2}, {"duration_ms": 600}),
    "press_back": ({}, {}),
    "restart_game_app": ({}, {"package": "com.aniplex.fategrandorder"}),
    "recommend_support": ({"my_servants": ["arcueid"]}, {"candidates": [{"name": "koyan", "np_level": 2}], "use_lookahead": False}),
    "check_quest_readiness": ({"quest_key": "camelot_gawain"}, {"roster_path": "r.json", "friends": ["waver"], "n_eval": 1,
                                                                    "max_cost": 113, "must_borrow": True}),
    "next_growth_step": ({"quest_key": "camelot_gawain"}, {"losses": 1, "ap": 40, "run": True}),
}
PERCEPTION = {"get_screen_state", "read_battle_state", "read_party_screen", "get_roster", "get_resources", "scan_account", "open_daily_quest",
              "open_screen", "read_pickups"}
ACTIONS = [name for name in TOOLS if name not in PERCEPTION | {"recommend_support", "check_quest_readiness", "next_growth_step",
                                                              "raise_skill", "ascend_servant"}]  # these read the roster file


class Taps:
    """Notes what reaches a fake game."""

    def __init__(self, game):
        self.game, self.calls = game, []

    def screenshot(self):
        return self.game.screenshot()

    def tap(self, x, y):
        self.calls.append(("tap", x, y))
        self.game.tap(x, y)

    def swipe(self, *args):
        self.calls.append(("swipe", *args))
        self.game.swipe(*args)


class Phone(Screen):
    """A black screen with keys and an adb shell."""

    def __init__(self, size=(1920, 1080), answer=b"Events injected: 1\n"):
        super().__init__(size)
        self.answer = answer

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self.calls.append(("swipe", x1, y1, x2, y2, duration_ms))

    def back(self):
        self.calls.append(("back",))

    def _run(self, *args):
        self.calls.append(("adb", *args))
        return self.answer if "monkey" in args else b""


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Nothing here may wait, or reach a real device."""
    def no_device(*args, **kwargs):
        raise AssertionError("tried to open a real device")

    monkeypatch.setattr(menus.time, "sleep", lambda s: None)
    monkeypatch.setattr(tools, "open_device", no_device)


def box(device=None, dry_run=False, client=None, **over) -> FGOToolbox:
    clock = Clock()
    game = getattr(device, "game", device)
    if isinstance(game, PartyWorld):
        game.clock = clock  # its status bars change over time
    return FGOToolbox(make_config(**{**OFF, **over}), device, dry_run, client=client, sleep=clock.sleep, clock=clock)


def data(result: dict) -> dict:
    json.dumps(result, allow_nan=False)
    assert result["ok"], result
    return result["data"]


def error(result: dict) -> str:
    assert result["ok"] is False and set(result) <= {"ok", "tool", "error", "warnings"}, result
    return result["error"]


# -- schemas -----------------------------------------------------------------------------------
def test_every_tool_that_was_asked_for_exists():
    assert [t["name"] for t in TOOL_SCHEMAS] and {t["name"] for t in TOOL_SCHEMAS} == set(TOOLS)
    assert len(TOOL_SCHEMAS) == len(TOOLS) == 35


def check_schema(schema, where):
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            check_schema(option, where)
        return
    assert schema["type"] in ("object", "array", "string", "integer", "number", "boolean"), where
    if schema["type"] == "object":
        assert set(schema["required"]) <= set(schema["properties"]) and schema["additionalProperties"] is False, where
        for name, part in schema["properties"].items():
            check_schema(part, f"{where}.{name}")
    if schema["type"] == "array":
        check_schema(schema["items"], f"{where}[]")
    if schema["type"] in ("integer", "number"):
        assert schema["minimum"] < schema["maximum"], where


@pytest.mark.parametrize("tool", TOOL_SCHEMAS, ids=lambda t: t["name"])
def test_schema_matches_the_method(tool):
    assert set(tool) == {"name", "description", "inputSchema"} and len(tool["description"]) > 20
    schema, params = tool["inputSchema"], list(inspect.signature(getattr(FGOToolbox, tool["name"])).parameters.values())[1:]
    assert schema["type"] == "object"
    check_schema(schema, tool["name"])
    assert list(schema["properties"]) == [p.name for p in params]
    assert schema["required"] == [p.name for p in params if p.default is p.empty] == list(TOOLS[tool["name"]][0])
    for p in params:
        part = schema["properties"][p.name]
        assert part.get("description"), p.name
        assert part.get("default") == (None if p.default is p.empty else p.default)
    json.dumps(tool, allow_nan=False)


def test_definitions_for_other_apis():
    names = [t["name"] for t in TOOL_SCHEMAS]
    mcp, anthropic, openai, gemini = (tool_definitions(s) for s in ("mcp", "anthropic", "openai", "gemini"))
    assert mcp == TOOL_SCHEMAS and mcp is not TOOL_SCHEMAS
    assert [t["name"] for t in anthropic] == [t["function"]["name"] for t in openai] == [t["name"] for t in gemini] == names
    assert anthropic[0].keys() == {"name", "description", "input_schema"}
    assert all(t["type"] == "function" and t["function"]["parameters"]["type"] == "object" for t in openai)
    assert "additionalProperties" not in json.dumps(gemini) and "additionalProperties" in json.dumps(TOOL_SCHEMAS)
    assert "parameters" not in gemini[names.index("press_back")] and gemini[names.index("tap")]["parameters"]["required"]
    with pytest.raises(ValueError, match="style"):
        tool_definitions("soap")


# -- dispatcher --------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["nope", "", "call", "_turn", "__init__", "cfg", None, 3, ["tap"]])
def test_unknown_tools(name):
    result = box(Phone()).call(name, {})
    assert "Unknown tool" in error(result) and result["tool"] == str(name)


@pytest.mark.parametrize("name,arguments,problem", [
    ("tap", {}, "missing x_norm, y_norm"), ("tap", {"x_norm": 0.5}, "missing y_norm"), ("tap", [0.5, 0.5], "type object"),
    ("tap", "x", "type object"), ("tap", {"x_norm": 0.5, "y_norm": 0.5, "z": 1}, "unknown name(s) z"),
    ("tap", {"x_norm": 1.01, "y_norm": 0}, "x_norm must be from 0 to 1"), ("tap", {"x_norm": 0, "y_norm": -0.1}, "y_norm"),
    ("tap", {"x_norm": float("nan"), "y_norm": 0}, "x_norm"), ("tap", {"x_norm": float("inf"), "y_norm": 0}, "x_norm"),
    ("tap", {"x_norm": "0.5", "y_norm": 0}, "type number"), ("tap", {"x_norm": True, "y_norm": 0}, "type number"),
    ("tap", {"x_norm": None, "y_norm": 0}, "x_norm"), ("tap", {1: 2}, "unknown name(s) 1"), ("tap", {"x_norm": 10**5000, "y_norm": 0}, "x_norm"),
    ("use_servant_skill", {"servant_idx": 3, "skill_idx": 0}, "servant_idx must be from 0 to 2"),
    ("use_servant_skill", {"servant_idx": 0, "skill_idx": 1.0}, "type integer"),
    ("use_servant_skill", {"servant_idx": 0, "skill_idx": 0, "ally_target_idx": 3}, "ally_target_idx"),
    ("order_change", {"front_idx": 0, "back_idx": True}, "type integer"), ("set_enemy_target", {"enemy_idx": -1}, "enemy_idx"),
    ("play_cards", {"picks": []}, "must have 3 entries"), ("play_cards", {"picks": [{"kind": "card", "index": 0}] * 4}, "3 entries"),
    ("play_cards", {"picks": [{"kind": "card", "index": 0}] * 3}, "picked twice"),
    ("play_cards", {"picks": [{"kind": "card", "index": 0}, {"kind": "card", "index": 5}, {"kind": "np", "index": 0}]}, "picks[1].index"),
    ("play_cards", {"picks": [{"kind": "card", "index": 0}, {"kind": "np", "index": 3}, {"kind": "np", "index": 0}]}, "0 to 2"),
    ("play_cards", {"picks": [{"kind": "ex", "index": 0}] * 3}, "picks[0].kind must be one of card, np"),
    ("play_cards", {"picks": [{"kind": "card"}] * 3}, "picks[0]: missing index"),
    ("go_to_menu", {"section": "Shop"}, "section must be one of"), ("go_to_menu", {"section": "shop", "sub": "party_setup"}, "Unknown entry"),
    ("switch_party_preset", {"party_index": 10}, "from 0 to 9"), ("open_party_slot", {"slot_idx": 6}, "slot_idx"),
    ("open_party_slot", {"slot_idx": 0, "ce": 1}, "type boolean"), ("select_mystic_code", {"current_idx": -1, "target_idx": 0}, "current_idx"),
    ("enhance_servant_embers", {"rounds": 0}, "rounds"), ("enhance_servant_embers", {"rounds": 10**9}, "rounds"),
    ("roll_fp_summon", {"multis": 0}, "multis"), ("roll_fp_summon", {"fp_only": False}, "unknown name(s) fp_only"),
    ("run_farm", {"runs": 0}, "runs"), ("run_farm", {"refill_apple": "saint_quartz"}, "refill_apple must be one of"),
    ("advance_story", {"max_steps": 0}, "max_steps"),
    ("swipe", {"x1_norm": 0, "y1_norm": 0, "x2_norm": 1, "y2_norm": 1, "duration_ms": 60_000}, "duration_ms"),
    ("press_back", {"times": 2}, "unknown name(s) times; expected none"),
    ("restart_game_app", {"package": "com.x; reboot"}, "wrong format"), ("restart_game_app", {"package": "com.x.y\n"}, "wrong format"),
    ("restart_game_app", {"package": "$(reboot).x"}, "wrong format"), ("restart_game_app", {"package": ""}, "wrong format"),
    ("recommend_support", {"my_servants": []}, "my_servants"), ("recommend_support", {"my_servants": [5]}, "my_servants[0]"),
    ("recommend_support", {"my_servants": [{"name": "mash", "np_level": 6}]}, "my_servants[0].np_level"),
    ("recommend_support", {"my_servants": [{"np_level": 1}]}, "missing name"),
    ("check_quest_readiness", {"quest_key": "camelot_gawain", "n_eval": 0}, "n_eval"),
])
def test_invalid_arguments_do_nothing(name, arguments, problem):
    dev = Phone()
    assert problem in error(box(dev).call(name, arguments)) and not dev.calls


def test_methods_check_their_arguments_like_call_does():
    t = box(Phone())
    assert "x_norm" in error(t.tap(2, 0)) and "missing" in error(t.tap(0.5)) and "unexpected" in error(t.tap(0, 0, z=1))
    assert t.tap(0.5, 0.5) == t.tap(x_norm=0.5, y_norm=0.5) == t.call("tap", {"x_norm": 0.5, "y_norm": 0.5})


def test_a_bug_in_a_tool_is_reported_and_not_raised(caplog):
    class Broken(Phone):
        def screenshot(self):
            raise RuntimeError("boom")

    t = box(Broken())
    assert error(t.get_screen_state()) == error(t.tap(0, 0)) == "RuntimeError: boom" and "Traceback" in caplog.text
    portrait = box(Phone((1080, 1920)))
    assert "landscape" in error(portrait.tap(0.5, 0.5))


@pytest.mark.parametrize("config", ["path", "dict", "object"])
def test_config_can_be_a_path_or_json_or_an_object(config, tmp_path):
    raw = {"party": ["mash"], "waves": [[ENEMY]], **OFF}
    file = tmp_path / "c.json"
    file.write_text(json.dumps(raw), encoding="utf-8")
    t = FGOToolbox({"path": str(file), "dict": raw, "object": load_config(file)}[config])
    assert t.dry_run and t.cfg.party == ["mash"] and t.client is None
    assert t.roster_path == (tmp_path if config == "path" else Path(".")) / "roster.json"


# -- dry run -----------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ACTIONS)
@pytest.mark.parametrize("extra", [False, True])
def test_dry_run_touches_nothing(name, extra):
    required, optional = TOOLS[name]
    arguments = required | (optional if extra else {})
    without = data(box(dry_run=True).call(name, arguments))  # the fixture makes opening a device an error
    dev = Phone()
    assert data(box(dev, dry_run=True).call(name, arguments)) == without  # also 1920x1080
    assert without["dry_run"] is True and not dev.calls


def test_dry_run_is_the_default_and_hides_the_device():
    dev = Phone()
    t = FGOToolbox(make_config(**OFF), dev)
    assert data(t.tap(0.5, 0.5))["dry_run"] and data(t.get_screen_state())["screen"] == "unknown"
    device = t._executor().device
    for act in (lambda: device.tap(1, 1), lambda: device.swipe(1, 1, 2, 2), lambda: device.keyevent(4), device.back):
        with pytest.raises(tools.DeviceError, match="dry run"):
            act()
    assert not dev.calls
    for value in (0, None, "no"):  # only a clear False turns the taps on
        assert FGOToolbox(make_config(**OFF), dev, value).dry_run


def test_dry_run_shows_the_points_of_the_screen():
    steps = data(box(Phone((1280, 720)), dry_run=True).use_servant_skill(1, 0, 2))
    loc = Locations(Geometry(1280, 720))
    assert steps["screen_size"] == [1280, 720]
    points = [loc.skill(1, 0), loc.skill_target(2, [True] * 3)]
    assert [(s["x"], s["y"]) for s in steps["steps"]] == [loc.geo.to_screen(p) for p in points]
    cards = data(box(dry_run=True).call("play_cards", TOOLS["play_cards"][0]))["steps"]
    assert [s["label"] for s in cards] == ["attack", "np_0", "card_4", "card_0"]


# -- perception --------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
@pytest.mark.parametrize("mode,screen", [
    ("menu", "menu"), ("support", "support"), ("party", "party"), ("battle", "battle"), ("results", "results"),
    ("drops", "drops"), ("stamina", "ap_refill"), ("story", "story_cutscene"), ("friend", "friend_request"),
    ("repeat", "repeat"), ("retry", "retry"), ("novel", "unknown"), ("withdraw", "defeated"),
])
def test_screen_names(size, mode, screen):
    dev = Taps(FakeWorld(size, mode=mode))
    assert data(box(dev).get_screen_state()) == {"screen": screen, "width": size[0], "height": size[1], "landscape": True}
    assert not dev.calls


def test_portrait_screen_is_unknown():
    assert data(box(Phone((1080, 1920))).get_screen_state()) == {
        "screen": "unknown", "width": 1080, "height": 1920, "landscape": False}


class ChoiceScene(FakeWorld):
    """A story scene with answers as on a real screenshot: a black box between two bright lines, with text in the middle."""

    def __init__(self, tops, lines=(240, 115), height=160, **kw):
        super().__init__(mode="story", **kw)
        self.tops, self.shades, self.height = tops, lines, height

    def screenshot(self):
        img = super().screenshot()
        to = lambda x, y: self.geo.to_screen(Point(self.geo.center_x + x, y))  # noqa: E731
        for top in self.tops:
            end = top + self.height
            for y0, y1, shade in ((top - 10, top, self.shades[0]), (end, end + 10, self.shades[1]), (top, end, 0)):
                cv2.rectangle(img, to(-968, y0), to(968, y1), (shade,) * 3, -1)
            cv2.rectangle(img, to(-700, top + 60), to(700, top + 100), (250, 250, 250), -1)
        return img


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2560, 1600)])
@pytest.mark.parametrize("tops", [(468,), (342, 592)])
def test_story_choices_can_be_tapped(size, tops):
    game = ChoiceScene(tops, size=size)
    dev = Taps(game)
    seen = data(box(dev).get_screen_state())
    assert seen["screen"] == "story_choice" and len(seen["choices"]) == len(tops)
    for top, choice in zip(tops, seen["choices"]):
        data(box(dev).tap(**choice))
        _, x, y = dev.calls[-1]
        want = game.geo.to_screen(Point(game.geo.center_x, top + 80))
        assert abs(x - want[0]) <= 2 and abs(y - want[1]) <= 6


@pytest.mark.parametrize("over", [{"lines": (30, 30)}, {"height": 400}, {"height": 60}, {"tops": ()}])
def test_dark_scenes_are_not_choices(over):
    scene = ChoiceScene(**{"tops": (400,), **over})
    assert data(box(scene).get_screen_state())["screen"] == "story_cutscene"


def test_read_battle_state(monkeypatch):
    dev = Taps(MiniGame())
    hud = tools.read_battle_hud
    monkeypatch.setattr(tools, "read_battle_hud", lambda *a: hud(*a).__class__([9000, None, 7000], [100, 0, None], [None, 5, 6], 7, (2, 3)))
    seen = data(box(dev).read_battle_state())
    assert not dev.calls
    assert (seen["wave"], seen["total_waves"], seen["turn"]) == (2, 3, 1)
    assert (seen["ally_hp"], seen["ally_np"], seen["enemy_hp"]) == ([9000, None, 7000], [100, 0, None], [None, 5, 6])
    assert seen["party"] == PARTY[:3] and seen["reserve"] == PARTY[3:]
    assert seen["cooldowns"] == [[0] * 3] * 3 and seen["master_cooldowns"] == [0] * 3
    assert [c["card"] for c in seen["mini_hand"]] == list("AAAQB") and [c["index"] for c in seen["mini_hand"]] == list(range(5))


def test_unreadable_numbers_are_null():
    seen = data(box(FakeGame()).read_battle_state())
    assert seen["wave"] is seen["total_waves"] is seen["stars"] is seen["mini_hand"] is None
    assert seen["ally_hp"] == seen["ally_np"] == seen["enemy_hp"] == [None] * 3


@pytest.mark.parametrize("mode", ["support", "novel", "party"])
def test_battle_tools_need_the_battle_screen(mode):
    dev = Taps(FakeWorld(mode=mode))
    t = box(dev)
    for name in ("read_battle_state", "use_servant_skill", "use_master_skill", "order_change", "set_enemy_target", "play_cards"):
        assert "battle screen" in error(t.call(name, TOOLS[name][0])), name
    assert not dev.calls


def test_read_party_screen():
    dev = Taps(PartyWorld(mode="party"))
    seen = data(box(dev).read_party_screen())
    levels = [(0, 1), (10, 6), (0, 0), (2, 3), (0, 0), (9, 4)]
    assert seen["slots"] == [{"slot_idx": i, "skill_levels": list(skills), "np_level": np_, "append2": a2, "append5": a5}
                             for i, ((skills, np_), (a2, a5)) in enumerate(zip(REAL_PARTY, levels))]
    assert seen["support_slot"] == 2 and not dev.calls
    assert "party screen" in error(box(FakeWorld(mode="menu")).read_party_screen())


def test_get_roster(tmp_path):
    file = tmp_path / "r.json"
    t = box(roster_path=str(file))
    assert "There is no roster" in error(t.get_roster())
    file.write_text(json.dumps({"servants": [{"name": "mash", "level": 80}], "ces": ["black_grail"]}), encoding="utf-8")
    seen = data(t.get_roster())
    assert seen["servants"] == [{"name": "mash", "level": 80}] and seen["ces"] == ["black_grail"] and seen["path"] == str(file)
    file.write_text("{", encoding="utf-8")
    assert "not valid JSON" in error(t.get_roster())


def test_get_resources(tmp_path):
    file = tmp_path / "r.json"
    t = box(roster_path=str(file))
    file.write_text(json.dumps({"servants": [], "ces": []}), encoding="utf-8")
    assert "scan_account" in error(t.get_resources())
    items = [{"key": "bone", "name": "흉골", "count": 33}]
    file.write_text(json.dumps({"servants": [], "ces": [], "_items": items, "_resources": {"qp": 5, "apples": {"gold": 1}},
                                "_materials": {"embers": {"5*/ALL": 3}}}), encoding="utf-8")
    seen = data(t.get_resources())
    assert (seen["qp"], seen["apples"], seen["items"], seen["embers"]) == (5, {"gold": 1}, items, {"5*/ALL": 3})
    assert "_items" not in data(t.get_roster())


def test_open_daily_quest(monkeypatch):
    asked = []

    class Walk:
        def __init__(self, device, sleep):
            pass

        def open(self, *args):
            asked.append(args)
            return Quest("training", "rider", 80, 200)

    monkeypatch.setattr(tools, "DailyWalk", Walk)
    t = box(FakeWorld(mode="support"))
    assert data(t.open_daily_quest("training", "rider")) == {
        "dry_run": False, "kind": "training", "class_name": "rider", "level": 80, "screen": "support"}
    assert asked == [("training", "rider", None, False)]
    for wrong in (("training",), ("embers", "rider"), ("quartz",), ("embers", None, 61)):
        assert error(t.open_daily_quest(*wrong))
    assert "Korean" in error(box(FakeWorld(), server="Jp").open_daily_quest("embers"))
    assert data(box(dry_run=True).open_daily_quest("embers"))["dry_run"] and len(asked) == 1


@needs_faces
def test_open_screen(monkeypatch):
    asked = []

    class Walk(tools.ScreenWalk):
        def open(self, *args):
            asked.append(args)
            return {"screen": args[0], "servant": "헤라클레스", "level": 15}

    monkeypatch.setattr(tools, "ScreenWalk", Walk)
    t = box(FakeWorld(mode="menu"))
    assert data(t.open_screen("servant_level", "헤라클레스")) == {
        "dry_run": False, "screen": "servant_level", "servant": "헤라클레스", "level": 15}
    assert asked == [("servant_level", "헤라클레스", None)]
    for wrong in (("battle",), ("items", "헤라클레스"), ("servant_level", "길가메시"), ("servant_level", None, 5)):
        assert error(t.open_screen(*wrong))
    assert "Nothing was tapped" in error(box(FakeWorld(mode="support")).open_screen("terminal"))
    assert "Korean" in error(box(FakeWorld(), server="Jp").open_screen("terminal"))
    assert data(box(dry_run=True).open_screen("servant_skill", "koyan"))["dry_run"] and len(asked) == 1


def test_scan_account(tmp_path, monkeypatch):
    file, asked = tmp_path / "r.json", []

    def scan(path, device, parts, **options):
        asked.append((path, type(device).__name__, tuple(parts)))
        yield "resources", {}, {"_resources": {"qp": 5, "apples": {}}, "_items": [{}] * 3}
        raise ScanError("one card is missing")

    monkeypatch.setattr(tools, "scan_into_roster", scan)
    assert data(box(dry_run=True, roster_path=str(file)).scan_account())["parts"] == ["servants", "ces", "resources"] and not asked
    t = box(FakeWorld(mode="menu"), roster_path=str(file))
    assert "missing" in error(t.scan_account(parts=["resources", "ces"]))
    assert asked == [(file, "GuardedDevice", ("ces", "resources"))]
    assert not t.scan_account(parts=["quartz"])["ok"] and len(asked) == 1


# -- battle ------------------------------------------------------------------------------------
def test_servant_skills():
    game = FakeGame()
    game.dialogs[1, 0] = [("portraits", [game.loc.skill_target(i, [True] * 3) for i in range(3)])]
    dev = Taps(game)
    t = box(dev)
    action = data(t.use_servant_skill(0, 1))["action"]
    assert (action["type"], action["servant_idx"], action["skill_idx"], action["servant"]) == ("servant_skill", 0, 1, "artoria")
    data(t.use_servant_skill(1, 0, 2))
    assert game.skills == [(0, 1), (1, 0)] and game.answers == [("portraits", 2)]
    assert data(t.read_battle_state())["cooldowns"] == [[0, 5, 0], [5, 0, 0], [0, 0, 0]]
    taps = len(dev.calls)
    assert "not available" in error(t.use_servant_skill(0, 1))  # on cooldown
    assert "needs ally_target_idx" in error(t.use_servant_skill(1, 0)) or "not available" in error(t.use_servant_skill(1, 0))
    assert "takes no target" in error(t.use_servant_skill(0, 0, 1))
    assert len(dev.calls) == taps and len(game.skills) == 2


def test_missing_target_is_noticed_before_the_tap():
    dev = Taps(FakeGame())
    assert "needs ally_target_idx" in error(box(dev).use_servant_skill(1, 0)) and not dev.calls


def test_skill_that_was_cancelled_is_an_error():
    game = FakeGame()
    game.dialogs[0, 1] = [("portraits", [])]  # a dialog that nobody knows how to answer
    t = box(game)
    assert "cancelled" in error(t.use_servant_skill(0, 1)) and game.cancelled == 1 and not game.skills


def test_open_dialog_blocks_the_battle_tools():
    game = FakeGame()
    game.mode, game.pending = "dialog", [("portraits", [])]
    dev = Taps(game)
    assert "dialog is open" in error(box(dev).use_servant_skill(0, 1)) and not dev.calls


def test_master_skills_and_order_change():
    game = FakeGame()
    dev = Taps(game)
    t = box(dev)
    assert data(t.use_master_skill(0))["action"]["type"] == "master_skill"
    assert ("tap", *game.geo.to_screen(game.loc.master_skill(0))) in dev.calls
    assert "takes no target" in error(t.use_master_skill(1, 0)) and "use order_change" in error(t.use_master_skill(2))
    assert data(t.order_change(1, 2))["action"]["type"] == "order_change"
    assert game.orders == [(1, 2)]
    seen = data(t.read_battle_state())
    assert seen["party"] == [PARTY[0], PARTY[5], PARTY[2]] and seen["reserve"] == [PARTY[3], PARTY[4], PARTY[1]]
    assert seen["master_cooldowns"][0] > 0 and seen["master_cooldowns"][2] > 0
    taps = len(dev.calls)
    assert "not possible" in error(t.order_change(0, 0)) and len(dev.calls) == taps  # on cooldown
    other = box(dev, mystic_code="chaldea")
    assert "no Order Change" in error(other.order_change(0, 0)) and "needs ally_target_idx" in error(other.use_master_skill(2))
    assert len(dev.calls) == taps


class TwoEnemies(FakeGame):
    """The first of the three enemy slots is empty."""

    def screenshot(self):
        img = super().screenshot()
        if self.mode == "battle" and not self.busy:
            draw_enemy(img, 1)
            draw_enemy(img, 2, targeted=True)
        return img


def test_enemy_target_counts_screen_slots():
    dev = Taps(TwoEnemies())
    t = box(dev, waves=[[ENEMY, ENEMY]])
    assert "no living enemy in slot 0" in error(t.set_enemy_target(0)) and not dev.calls
    data(t.set_enemy_target(1))
    assert dev.calls[0] == ("tap", *dev.game.geo.to_screen(dev.game.loc.enemy(1)))


def test_play_cards_and_turns():
    game = FakeGame(turns=2, np_slots=(1,))
    t = box(Taps(game))
    data(t.use_servant_skill(0, 1))
    picks = [{"kind": "np", "index": 1}, {"kind": "card", "index": 4}, {"kind": "card", "index": 0}]
    action = data(t.play_cards(picks))["action"]
    assert game.plays == [["np1", 4, 0]] and [c["kind"] for c in action["cards"]] == ["np", "card", "card"]
    while (screen := data(t.get_screen_state())["screen"]) == "unknown":  # the animation
        pass
    assert screen == "battle"
    seen = data(t.read_battle_state())
    assert seen["turn"] == 2 and seen["cooldowns"][0] == [0, 4, 0]  # one turn has passed
    assert data(t.read_battle_state())["turn"] == 2  # looking again does not end a turn
    data(t.play_cards([{"kind": "card", "index": i} for i in (2, 1, 3)]))
    assert game.plays[1] == [2, 1, 3]
    while data(t.get_screen_state())["screen"] == "unknown":
        pass
    assert data(t.get_screen_state())["screen"] == "results"
    game.mode, game.used = "battle", set()
    assert data(t.read_battle_state())["turn"] == 1  # another battle


def test_np_that_is_not_ready_is_refused(monkeypatch):
    from harness import battle_ocr

    monkeypatch.setattr(battle_ocr, "read_ally_np", lambda *a: [99, 100, None])
    dev = Taps(FakeGame(np_slots=(1,)))
    t, cards = box(dev), [{"kind": "card", "index": 0}, {"kind": "card", "index": 1}]
    assert "not ready (99%)" in error(t.play_cards([{"kind": "np", "index": 0}, *cards])) and not dev.calls
    data(t.play_cards([{"kind": "np", "index": 1}, *cards]))


def test_lower_wave_means_another_battle(monkeypatch):
    waves = [(1, 3), (2, 3), None, (2, 3), (1, 3)]
    current = []
    monkeypatch.setattr(tools, "read_wave_counter", lambda *a: current[0])
    t, battles = box(FakeGame()), []
    for wave in waves:
        current[:] = [wave]
        data(t.read_battle_state())
        battles.append(t._battle)
    assert len({id(b) for b in battles[:4]}) == 1 and battles[4] is not battles[3]


# -- menus, formation, growth ------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1920, 1080), (2400, 1080), (2640, 1080)])
def test_menu_and_formation_taps(size):
    loc = Locations(Geometry(*size))
    dry = {"dry_run": True}
    for name, arguments, steps in [
        ("go_to_menu", {"section": "enhance", "sub": "servant_level"}, go_to_menu(None, loc, "enhance", "servant_level", **dry)),
        ("go_to_menu", {"section": "summon"}, go_to_menu(None, loc, "summon", **dry)),
        ("switch_party_preset", {"party_index": 3}, switch_party_preset(None, loc, 3, **dry)),
        ("open_party_slot", {"slot_idx": 4}, open_party_slot(None, loc, 4, **dry)),
        ("open_party_slot", {"slot_idx": 4, "ce": True}, open_party_slot(None, loc, 4, ce=True, **dry)),
        ("select_mystic_code", {"current_idx": 3, "target_idx": 1}, select_mystic_code(None, loc, 3, 1, **dry)),
        ("select_mystic_code", {"current_idx": 1, "target_idx": 1}, []),
        ("enhance_servant_embers", {"rounds": 2}, enhance_servant_auto_embers(None, loc, rounds=2, **dry)),
    ]:
        dev = Enhancing(size=size) if name == "enhance_servant_embers" else Recorder()
        if name != "enhance_servant_embers":
            dev.screenshot = Screen(size).screenshot
        done = data(box(dev).call(name, arguments))
        assert dev.calls == expected_calls(loc, steps), name
        assert done["dry_run"] is False and sum(s.get("times", 1) for s in done["steps"]) == len(steps)


@pytest.mark.parametrize("name,mode", [
    ("go_to_menu", "party"), ("go_to_menu", "battle"), ("switch_party_preset", "menu"), ("open_party_slot", "support"),
    ("get_party_limit", "support"), ("get_party_limit", "battle"), ("set_party", "support"), ("set_party", "battle"), ("select_mystic_code", "battle"), ("enhance_servant_embers", "party"), ("enhance_servant_embers", "menu"),
    ("enhance_servant_embers", "stamina"), ("roll_fp_summon", "menu"),
])
def test_wrong_screen_is_not_tapped(name, mode):
    """Execute on the enhancement screen is where Start Quest is on the party screen, for example."""
    dev = Taps(FakeWorld(mode=mode))
    error(box(dev).call(name, TOOLS[name][0]))
    assert not dev.calls


def test_set_party(monkeypatch):
    calls = []

    class Walk:
        def __init__(self, device, **kwargs):
            pass

        def set_party(self, members, party, overwrite):
            calls.append((members, party, overwrite))
            return {"support_slot": 1, "cost": 44, "limit": 61, "slots": {0: members[0], 2: members[1]}}

        def limit(self):
            return 61

    monkeypatch.setattr(tools, "PartyWalk", Walk)
    t = box(Taps(FakeWorld(mode="party")))
    gil, mash = {"name": "Gilgamesh", "level": 50, "ce": "kaleidoscope"}, {"name": "mash"}
    assert data(t.set_party([gil, mash])) == {"dry_run": False, "party_index": 14, "support_slot": 1, "cost": 44, "max_cost": 61,
                                              "slots": {"0": gil, "2": mash}}
    assert data(t.set_party([gil, mash], 3))["party_index"] == 3
    assert data(t.set_party([gil, mash], 3, True))["party_index"] == 3
    # Only the party for it is replaced without asking
    assert calls == [([Member(12, 50, 34, False), Member(1)], *rest) for rest in ((14, True), (3, False), (3, True))]
    assert data(t.get_party_limit()) == {"dry_run": False, "max_cost": 61}
    for wrong in ([gil], 15), ([],), ([mash] * 6,), ([{"level": 3}],), ([{"name": "nobody"}],), ([{"name": "mash", "ce": "x"}],):
        assert error(t.set_party(*wrong))
    assert "Korean" in error(box(FakeWorld(), server="Jp").set_party([mash]))
    assert data(box(dry_run=True).set_party([mash]))["dry_run"] and len(calls) == 3


def test_summon_spends_friend_points_only():
    game = SummonGame()
    done = data(box(game).roll_fp_summon(2))
    assert game.rolls == [("fp", 2000)] * 2 and game.quartz == 93 and len(done["steps"]) < 10 < len(game.calls)  # skips are summed up
    for screen in ("quartz", "dialog", "inventory_full"):
        game = SummonGame(screen=screen)
        assert "Friend Point banner" in error(box(game).roll_fp_summon()) and not game.calls and not game.rolls


def test_quartz_summons(monkeypatch):
    monkeypatch.setattr(tools, "rate_pickups", lambda roster, quest, pickups: {PICKUPS[1]: 0.05})
    allowed = {"policy": {"spend": ["ap", "saint_quartz_summons"]}}
    game = SummonGame(banners=(*PICKUPS, ()))
    assert data(box(game).read_pickups()) == {"dry_run": False, "saint_quartz": 93, "cost": 30, "banners": [{"pickup": list(p)} for p in (*PICKUPS, ())]}
    assert [b["gain"] for b in data(box(game).read_pickups("camelot_gawain"))["banners"]] == [None, 0.05, None, None]
    assert "saint_quartz_summons" in error(box(game).roll_quartz_summon(list(PICKUPS[1]))) and not game.rolls  # off by default
    assert data(box(game, dry_run=True, **allowed).roll_quartz_summon([1])) == {"dry_run": True, "cost": 30}
    assert data(box(game, **allowed).roll_quartz_summon(list(PICKUPS[1]))) == {"dry_run": False, "saint_quartz": 63}
    assert game.rolls == [(PICKUPS[1], 30)] and game.points == 44_210


# -- autopilot ---------------------------------------------------------------------------------
def test_run_farm():
    world = FakeWorld()
    t = box(world)
    result = data(t.run_farm(2))
    assert (result["outcome"], result["runs"], result["dry_run"]) == ("done", 2, False) and world.log.count("battle") == 2
    assert t.cfg.farm.runs == 1  # the config stays as it is
    assert data(box(FakeWorld(lose=True)).run_farm())["outcome"] == "defeated"
    assert "still loading after 5s" in error(box(Phone(), screen_timeout_s=5).run_farm())  # a black screen
    strange = Phone()
    strange.screenshot = lambda: np.full((1080, 1920, 3), 90, np.uint8)
    assert "No known screen for 5s" in error(box(strange, screen_timeout_s=5).run_farm())


def test_farm_eats_apples_only_within_the_limit_of_the_config():
    def run(apple, **farm):
        world = FakeWorld(mode="menu", ap=0)
        result = box(world, farm=farm).run_farm(1, apple)
        assert world.quartz == 0
        warned = any("no apple will be used" in w for w in result.get("warnings", ()))
        return data(result)["outcome"], world.log.count("gold"), warned

    assert run("gold", max_refills=1) == ("done", 1, False)
    assert run("gold") == ("out_of_ap", 0, True)
    assert run(None, refill_apple="gold", max_refills=1) == ("done", 1, False)
    assert run("none", refill_apple="gold", max_refills=1) == ("out_of_ap", 0, False)


def test_advance_story():
    world = FakeWorld(mode="menu", scenes=("quest", "start"))
    result = data(box(world).advance_story(4))
    assert (result["outcome"], result["steps"]) == ("max_steps", 4) and world.log[0] == "skip"


# -- freeform ----------------------------------------------------------------------------------
@pytest.mark.parametrize("size,area", [((1920, 1080), (0, 0, 1920, 1080)), ((2400, 1080), (0, 0, 2400, 1080)),
                                       ((2160, 1080), (120, 0, 1920, 1080)), ((2560, 1600), (0, 80, 2560, 1440))])
def test_tap_and_swipe_stay_in_the_game_area(size, area):
    dev, (x, y, w, h) = Phone(size), area
    t = box(dev)
    for x_norm, y_norm in ((0, 0), (1, 1), (0.5, 0.25)):
        data(t.tap(x_norm, y_norm))
    assert dev.calls == [("tap", x, y), ("tap", x + w - 1, y + h - 1), ("tap", x + w // 2, y + h // 4)]
    dev.calls.clear()
    done = data(t.swipe(0.5, 1, 0.5, 0, 600))
    assert dev.calls == [("swipe", x + w // 2, y + h - 1, x + w // 2, y, 600)] and done["steps"][0]["y2"] == y


def test_press_back():
    dev = Phone()
    assert data(box(dev).press_back()) == {"dry_run": False, "steps": [{"action": "back"}]} and dev.calls == [("back",)]


@pytest.mark.parametrize("server,package,used", [("Kr", None, "com.netmarble.fgok"), ("En", None, "com.aniplex.fategrandorder.en"),
                                                 ("Jp", None, "com.aniplex.fategrandorder"), ("Kr", "io.rayshift.betterfgo", "io.rayshift.betterfgo")])
def test_restart_game_app(server, package, used):
    dev = Phone((1080, 1920))  # after a crash the home screen may be shown upright
    done = data(box(dev, server=server).restart_game_app(package))
    assert dev.calls == [("adb", "shell", "am", "force-stop", used),
                         ("adb", "shell", "monkey", "-p", used, "-c", "android.intent.category.LAUNCHER", "1")]
    assert done["package"] == used and done["adb"] == [" ".join(c[1:]) for c in dev.calls]


def test_restart_problems():
    assert set(PACKAGES) == {"Kr", "En", "Jp", "Cn", "Tw"}
    missing = Phone(answer=b"** No activities found to run, monkey aborted.\n")
    assert "not installed" in error(box(missing).restart_game_app())
    assert "adb" in error(box(Screen()).restart_game_app())


# -- strategy ----------------------------------------------------------------------------------
def test_recommend_support():
    client = Recommender(recommended("caster"))
    dev = Phone()
    servants = [{"name": "arcueid", "np_level": 2}, "waver"]
    for dry_run in (True, False):
        answer = data(box(dev, dry_run, client).recommend_support(servants, use_lookahead=False))
        assert answer["recommended"]["class_name"] == "caster"
    assert client.asked == [(servants, False)] * 2 and client.quest_waves[0][0]["name"] == ENEMY["name"] and not dev.calls


def test_support_without_a_bridge():
    assert "turned off" in error(box().recommend_support(["mash"]))
    result = box(client=BridgeClient(BridgeConfig(url="http://127.0.0.1:1"))).recommend_support(["mash"])  # nobody listens there
    assert "no recommendation" in error(result) and "did not recommend a support" in result["warnings"][0]


@needs_faces
def test_check_quest_readiness(monkeypatch, tmp_path):
    from trismegistus import orchestrator

    asked = []
    monkeypatch.setattr(orchestrator, "plan_quest_attempt",
                        lambda *a, **kw: asked.append((a, kw)) or {"decision": "FIGHT", "win_rate": 1.0})
    own, other = tmp_path / "own.json", tmp_path / "other.json"
    for file in (own, other):
        file.write_text('{"servants": []}', encoding="utf-8")
    t = box(roster_path=str(own))
    assert data(t.check_quest_readiness("camelot_gawain"))["decision"] == "FIGHT"
    data(t.check_quest_readiness("lb3_qsh", str(other), ["waver"], 2, 61, True))
    cost_limit = asked[1][1].pop("cost_limit")
    assert asked == [((own, "camelot_gawain"), {"n_eval": 5, "friends": (), "must_borrow": False, "cost_limit": None}),
                     ((other, "lb3_qsh"), {"n_eval": 2, "friends": ["waver"], "must_borrow": True})]
    assert cost_limit.limit == 61 and cost_limit.cost("Gilgamesh", "kaleidoscope") == 28
    assert "There is no roster" in error(t.check_quest_readiness("lb3_qsh", str(tmp_path / "no.json"))) and len(asked) == 2


def test_unknown_quest_is_answered_with_the_known_ones(tmp_path):
    file = tmp_path / "r.json"
    file.write_text('{"servants": [{"name": "mash"}]}', encoding="utf-8")
    assert "camelot_gawain" in error(box(roster_path=str(file)).check_quest_readiness("nope"))


# -- MCP server --------------------------------------------------------------------------------
def rpc(method, params=None, request_id=1):
    return {"jsonrpc": "2.0", "id": request_id, "method": method} | ({} if params is None else {"params": params})


def call(server, name, arguments=None):
    params = {"name": name} | ({} if arguments is None else {"arguments": arguments})
    result = server.handle(rpc("tools/call", params))["result"]
    [content] = result["content"]
    assert content["type"] == "text"
    answer = json.loads(content["text"])
    assert result["isError"] is not answer["ok"]
    return answer


@pytest.mark.parametrize("asked,answered", [("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("1999-01-01", "2025-11-25"),
                                            (None, "2025-11-25")])
def test_mcp_initialize(asked, answered):
    answer = McpServer(box(dry_run=True)).handle(rpc("initialize", {"protocolVersion": asked, "capabilities": {}}, "a"))
    assert (answer["jsonrpc"], answer["id"]) == ("2.0", "a")
    result = answer["result"]
    assert result["protocolVersion"] == answered and result["capabilities"] == {"tools": {}}
    assert result["serverInfo"].keys() == {"name", "version"} and "dry run" in result["instructions"]
    assert "real game" in McpServer(box(Phone())).handle(rpc("initialize"))["result"]["instructions"]


def test_mcp_lists_and_calls_tools():
    dev = Phone()
    server = McpServer(box(dev))
    assert server.handle(rpc("tools/list"))["result"]["tools"] == TOOL_SCHEMAS
    assert call(server, "tap", {"x_norm": 0.5, "y_norm": 0.5}) == box(Phone()).tap(0.5, 0.5) and dev.calls == [("tap", 960, 540)]
    assert call(server, "get_screen_state")["data"]["screen"] == "unknown"
    assert "Unknown tool" in call(server, "nope")["error"] and "missing" in call(server, "tap", {})["error"]
    assert call(McpServer(box(dev, dry_run=True)), "press_back")["ok"] and len(dev.calls) == 1


@pytest.mark.parametrize("message,code,request_id", [
    (rpc("server/discover"), -32601, 1), (rpc("tools/call", {}), -32602, 1), (rpc("tools/call", {"name": "tap", "arguments": [1]}), -32602, 1),
    (rpc("tools/list", [1]), -32602, 1), ({"id": 1, "method": "ping"}, -32600, None), ({"jsonrpc": "2.0", "id": 1}, -32600, None),
    (rpc("ping", request_id=None), -32600, None), (rpc("ping", request_id=[1]), -32600, None), ([], -32600, None), ("x", -32600, None),
])
def test_mcp_errors(message, code, request_id):
    dev = Phone()
    answer = McpServer(box(dev)).handle(message)
    assert (answer["error"]["code"], answer["id"], "result" in answer) == (code, request_id, False) and not dev.calls


def test_mcp_notifications_and_batches():
    dev = Phone()
    server = McpServer(box(dev))
    tap = rpc("tools/call", {"name": "press_back"})
    for silent in ({"jsonrpc": "2.0", "method": "notifications/initialized"}, {k: v for k, v in tap.items() if k != "id"},
                   {"jsonrpc": "2.0", "id": 5, "result": {}}):
        assert server.handle(silent) is None and server.handle([silent]) is None
    assert not dev.calls  # nobody would see the result
    answers = server.handle([rpc("ping", request_id=7), {"jsonrpc": "2.0", "method": "x"}, rpc("nope", request_id=8)])
    assert [(a["id"], "result" in a) for a in answers] == [(7, True), (8, False)]


def test_mcp_stream():
    lines = [json.dumps(rpc("ping")).encode(), b"", b"{not json", b"\xff\xfe\xfd", json.dumps(rpc("tools/call", {"name": "nöpe"}, 2)).encode()]
    out = io.BytesIO()
    McpServer(box()).serve(io.BytesIO(b"\xef\xbb\xbf" + b"\r\n".join(lines) + b"\n"), out)
    answers = [json.loads(line) for line in out.getvalue().splitlines()]
    assert out.getvalue().isascii() and [a["id"] for a in answers] == [1, None, None, 2]
    assert answers[1]["error"]["code"] == answers[2]["error"]["code"] == -32700 and "nöpe" in answers[3]["result"]["content"][0]["text"]


@pytest.mark.parametrize("flags,dry_run", [([], True), (["--dry-run"], True), (["--execute"], False)])
def test_mcp_command_line(flags, dry_run, monkeypatch, tmp_path):
    file = tmp_path / "c.json"
    file.write_text(json.dumps({"party": ["mash"], "waves": [[ENEMY]], **OFF}), encoding="utf-8")
    served = []
    monkeypatch.setattr(mcp_server, "claim_stdio", lambda: (None, None))
    monkeypatch.setattr(mcp_server.McpServer, "serve", lambda self, *streams: served.append(self.toolbox.dry_run))
    assert mcp_server.main(["--config", str(file), *flags]) == 0 and served == [dry_run]


def test_mcp_command_line_errors(capsys, tmp_path):
    assert mcp_server.main(["--config", str(tmp_path / "no.json")]) == 2 and "Cannot read" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        mcp_server.main(["--execute", "--dry-run"])


def test_mcp_process(tmp_path):
    """The real program: only answers on stdout, one per line, and it ends with its input."""
    file = tmp_path / "c.json"
    file.write_text(json.dumps({"party": ["mash"], "waves": [[ENEMY]], **OFF}), encoding="utf-8")
    requests = [rpc("initialize", {"protocolVersion": "2025-06-18"}), {"jsonrpc": "2.0", "method": "notifications/initialized"},
                rpc("tools/list", request_id=2), rpc("tools/call", {"name": "tap", "arguments": {"x_norm": 0, "y_norm": 1}}, 3)]
    done = subprocess.run([sys.executable, "-m", "harness.mcp_server", "--config", str(file)], cwd=ROOT, capture_output=True,
                          input="".join(json.dumps(r) + "\n" for r in requests).encode(), timeout=60)
    assert done.returncode == 0 and b"\r" not in done.stdout and b"dry run" in done.stderr
    answers = [json.loads(line) for line in done.stdout.splitlines()]
    assert [a["id"] for a in answers] == [1, 2, 3] and len(answers[1]["result"]["tools"]) == len(TOOL_SCHEMAS)
    assert json.loads(answers[2]["result"]["content"][0]["text"])["data"]["steps"][0]["y"] == 1079


def test_child_processes_and_prints_stay_out_of_the_protocol():
    """`adb shell` reads the stdin it inherits, which would swallow the next requests."""
    code = ("import subprocess, sys\n"
            "from harness.mcp_server import claim_stdio\n"
            "reader, writer = claim_stdio()\n"
            "child = subprocess.run([sys.executable, '-c', 'import sys; print(len(sys.stdin.read()))'], stdout=subprocess.PIPE)\n"
            "print('noise', flush=True)\n"
            "subprocess.run([sys.executable, '-c', 'print(\"more noise\")'])\n"
            "writer.write(child.stdout.strip() + b'|' + reader.read())\n"
            "writer.flush()\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, input=b"request\n", capture_output=True, timeout=60)
    assert done.stdout == b"0|request\n", done
    assert b"noise" in done.stderr and b"more noise" in done.stderr
