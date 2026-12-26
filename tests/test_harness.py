"""Harness tests: geometry, protocol validation, and full battles against a synthetic game screen."""
from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np
import pytest

from server.advisor import PolicyRunner, build_env_from_state_dict, resolve_default_model
from server.bridge_server import _normalize_request, decide, make_handler
from harness import battle_ocr, device, logging_fmt
from harness.__main__ import main
from harness.battle_ocr import read_apples_left
from harness.choices import resolve_choices
from harness.client import (
    BridgeClient, BridgeError, CardChain, CardPick, MasterSkill, OrderChange, ServantSkill, SetTarget, parse_action,
    wave_specs,
)
from harness.config import SUPPORT_TABS, BridgeConfig, ChoiceSkill, ConfigError, load_config, parse_config
from harness.device import AdbDevice, DeviceError, ImageDevice, find_adb, pick_serial
from harness.executor import Executor, ScreenLost
from harness.face_cache import DEFAULT_DIR as FACES
from harness.fallback import choose_cards
from harness.geometry import Geometry, Point, Region
from harness.locations import Locations
from harness.loop import BattleLoop
from harness.navigator import Navigator
from harness.party_reader import (
    UNREADABLE, PartySlotRead, choose_best_support_class, classify_party_badge, parse_append_bar_text,
    parse_skill_bar_text, party_support_slot, read_party_from_frames, support_tab,
)
from harness.recorder import FrameRecorder
from harness.state import CARD_TEMPLATES, NEVER_READY, BattleState, Hand, HandCard
from harness.story_menu import BELOW
from harness.vision import (
    ASSETS, DigitReader, Frame, dialog_kind, has_recommended_support_tab, is_apple, is_loading, load_template,
    party_dot, read_enemy_gauge, read_mini_hand_colors, screen_name, skill_look, support_tabs_shown,
)
from sheba.servant_lookup import find_servant
from simulator import MYSTIC_CODES, BattleEngine, CardChoice, Enemy
from samples import sample_picture

PARTY = ["artoria", "zhuge_liang", "cu_chulainn", "altria_caster", "heracles", "mash"]
ENEMY = {"name": "Moriarty", "class_name": "archer", "max_hp": 218960, "break_bars": [177905]}
NO_DELAY = {k: 0.0 for k in ("before_turn", "before_cards", "skill_target", "after_order_change",
                             "servant_details", "master_menu")}


# The pictures belong to the game, so they are not in the repository.
needs_faces = pytest.mark.skipif(not (FACES / "kr" / "basic_servant.json").is_file(),
                                 reason="needs the pictures of python -m harness.face_cache")


def make_config(**over):
    return parse_config({"party": PARTY, "waves": [[ENEMY]], "delays": {**NO_DELAY, "poll": 0.01},
                         "save_unknown_dir": "", **over})


SKILL_FRAME = cv2.imread(str(ASSETS / "skills" / "frame.png"), cv2.IMREAD_GRAYSCALE)
SKILL_FRAME[6:-6, 6:-6] = 200


class FakeGame:
    """Minimal FGO UI: draws FGA's templates where the real game shows them and reacts to taps."""

    HAND = [("buster", 0), ("quick", 2), ("buster", 2), ("art", 1), ("art", 0)]

    def __init__(self, size=(1920, 1080), turns=2, server="Kr", np_slots=(), stunned=()):
        self.w, self.h = size
        self.geo = Geometry(*size)
        self.loc = Locations(self.geo, server)
        self.server, self.turns, self.np_slots, self.stunned = server, turns, np_slots, stunned
        self.turn, self.mode, self.busy = 1, "battle", 0
        self.field, self.reserve = [0, 1, 2], [3, 4, 5]
        self.used: set[tuple[int, int]] = set()
        self.locked: set[tuple[int, int]] = set()  # skills without an icon
        self.picked: list = []
        self.plays: list[list] = []
        self.skills: list = []
        self.orders: list = []
        self.oc: list = []
        self.details = 0
        self.taps = 0
        self.dialogs: dict = {}  # (slot, skill) -> [(kind, option points), ...], answered one after another
        self.pending: list = []
        self.greyed: set[int] = set()  # button options that do not react
        self.answers: list = []
        self.cancelled = 0
        rng = np.random.default_rng(7)
        self.bg = cv2.GaussianBlur(rng.integers(60, 110, (720, round(self.geo.right / 2)), np.uint8), (0, 0), 3)

        def texture(h, w):
            return cv2.resize(rng.integers(0, 256, (max(h // 5, 3), max(w // 5, 3)), np.uint8), (w, h))

        self.portrait = [texture(40, 20) for _ in PARTY]
        self.face = [texture(30, 55) for _ in PARTY]
        self.icon = [[texture(15, 15) for _ in range(3)] for _ in PARTY]
        self.stage = texture(26, 16)

    def _paste(self, img, tpl, x, y):
        x, y = round(x / 2), round(y / 2)
        h, w = tpl.shape
        img[y : y + h, x : x + w] = tpl[: img.shape[0] - y, : img.shape[1] - x]

    def _center(self, img, name, r):
        t = load_template(name, self.server)
        self._paste(img, t, r.center.x - t.shape[1], r.center.y - t.shape[0])

    def screenshot(self):
        img, loc = self.bg.copy(), self.loc
        mode = self.mode
        if self.busy > 0:
            self.busy -= 1
            mode = "busy"
        if mode == "dialog":  # Attack stays visible behind the dialog, as in the real game
            close = loc.dialog_close(self.pending[0][0] == "buttons")
            t = load_template("dialog_close", self.server)
            self._paste(img, t, close.x - t.shape[1], close.y - t.shape[0])
        if mode in ("battle", "dialog"):
            self._center(img, "battle", loc.screen_check)
            self._paste(img, self.stage, loc.stage_count.x, loc.stage_count.y)
            for s, m in enumerate(self.field):
                self._center(img, "servant_exist", loc.servant_present(s))
                r = loc.servant_change_check(s)
                self._paste(img, self.portrait[m], r.x, r.y)
                for k in range(3):
                    if (m, k) in self.locked:
                        continue
                    r = loc.skill_frame(s, k)
                    self._paste(img, SKILL_FRAME, r.x + 6, r.y + 6)
                    r = loc.skill_icon(s, k)
                    icon = self.icon[m][k]
                    self._paste(img, 255 - icon if (m, k) in self.used else icon, r.x, r.y)
        elif mode == "details":
            r = loc.details_face
            self._paste(img, self.face[self.field[self.details]], r.x, r.y)
        elif mode == "cards":
            for i, (kind, slot) in enumerate(self.HAND):
                if i in self.stunned:
                    self._center(img, "stun", loc.card_stun(i))
                else:
                    self._center(img, kind, loc.card_type(i))
                r = loc.card_face(i)
                self._paste(img, self.face[self.field[slot]], r.x + 100, r.y + 20)
            self._center(img, "weak", loc.card_affinity(3))
            for s in self.np_slots:
                r = loc.np_face(s)
                self._paste(img, self.face[self.field[s]], r.x + 100, r.y + 100)
        elif mode == "result":
            self._center(img, "result", loc.result)
        return self._to_device(img)

    def _to_device(self, img):
        full = np.zeros((self.h, self.w), np.uint8)
        g = self.geo
        area = cv2.resize(img, (g.area_w, g.area_h), interpolation=cv2.INTER_CUBIC)
        full[g.offset_y : g.offset_y + g.area_h, g.offset_x : g.offset_x + g.area_w] = area
        return cv2.cvtColor(full, cv2.COLOR_GRAY2BGR)

    def _hit(self, x, y, p: Point):
        px, py = self.geo.to_screen(p)
        return abs(px - x) <= 3 and abs(py - y) <= 3

    def tap(self, x, y):
        self.taps += 1
        loc = self.loc
        hit = lambda p: self._hit(x, y, p)  # noqa: E731
        if self.mode == "battle":
            if hit(loc.attack):
                self.mode, self.picked = "cards", []
            elif hit(loc.master_open):
                self.mode = "master"
            for s in range(3):
                if hit(loc.servant_details(s)):
                    self.mode, self.details = "details", s
                for k in range(3):
                    if hit(loc.skill(s, k)):
                        assert (self.field[s], k) not in self.used, "tapped a skill on cooldown"
                        if (s, k) in self.dialogs:
                            self.mode, self.pending, self.casting = "dialog", list(self.dialogs[s, k]), (s, k)
                            return
                        self.used.add((self.field[s], k))
                        self.skills.append((s, k))
                        self.busy = 2
        elif self.mode == "dialog":
            kind, points = self.pending[0]
            option = next((i for i, p in enumerate(points) if hit(p)), None)
            if kind == "buttons" and hit(loc.first_button):
                option = 0
            if hit(loc.dialog_close(kind == "buttons")):
                self.cancelled += 1
                self.mode = "battle"
            elif option is not None and not (kind == "buttons" and option in self.greyed):
                self.answers.append((kind, option))
                self.pending.pop(0)
                if not self.pending:
                    s, k = self.casting
                    self.used.add((self.field[s], k))
                    self.skills.append((s, k))
                    self.mode, self.busy = "battle", 2
        elif self.mode == "details" and hit(loc.close_info):
            self.mode = "battle"
        elif self.mode == "master":
            if hit(loc.master_skill(2)):
                self.mode, self.oc = "order", []
            elif hit(loc.master_skill(0)) or hit(loc.master_skill(1)):
                self.mode, self.busy = "battle", 2
        elif self.mode == "order":
            for i in range(3):
                if hit(loc.order_change_member(i, False)) or hit(loc.order_change_member(i, True)):
                    self.oc.append(i)
            if hit(loc.order_change_ok):
                f, b = self.oc
                self.field[f], self.reserve[b] = self.reserve[b], self.field[f]
                self.orders.append((f, b))
                self.mode, self.busy = "battle", 2
        elif self.mode == "cards":
            if hit(loc.attack_back):
                self.mode = "battle"
                return
            for i in range(5):
                if hit(loc.card(i)) and i not in self.picked:
                    self.picked.append(i)
            for s in range(3):
                if hit(loc.np(s)) and s in self.np_slots:
                    self.picked.append(f"np{s}")
            if len(self.picked) == 3:
                self.plays.append(self.picked)
                self.turn += 1
                self.mode, self.busy = ("battle" if self.turn <= self.turns else "result"), 2


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.05
        return self.t

    def sleep(self, s):
        self.t += s


def make_loop(game, client=None, **over):
    cfg = make_config(**over)
    clock = Clock()
    return BattleLoop(cfg, Executor(game, cfg, clock.sleep, clock), client)


class StubClient:
    """Answers from a script and records the requests."""

    def __init__(self, *plans):
        self.plans, self.requests = list(plans), []

    def decide(self, state):
        json.dumps(state)
        self.requests.append(state)
        plan = self.plans.pop(0) if self.plans else BridgeError("script exhausted")
        if isinstance(plan, Exception):
            raise plan
        return plan, []


@pytest.fixture
def http_server():
    servers = []

    def start(handler):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}"

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def raw_handler(body: bytes, code=200, delay=0.0):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            if delay:
                threading.Event().wait(delay)
            try:
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *a):
            pass

    return H


# -- geometry ----------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "size,wide,offset,right",
    [
        ((1280, 720), False, (0, 0), 2560),
        ((1920, 1080), False, (0, 0), 2560),
        ((2560, 1600), False, (0, 80), 2560),
        ((2160, 1080), False, (120, 0), 2560),
        ((2400, 1080), True, (0, 0), 3200),
        ((2640, 1080), True, (60, 0), 3360),
    ],
)
def test_geometry_matches_fga_scaling(size, wide, offset, right):
    g = Geometry(*size)
    assert g.is_wide is wide and (g.offset_x, g.offset_y) == offset
    assert g.right == pytest.approx(right, abs=1)


def test_portrait_screen_is_rejected():
    with pytest.raises(ValueError):
        Geometry(1080, 1920)


def test_skill_target_recentres_with_fewer_servants():
    loc = Locations(Geometry(2560, 1440))
    x = lambda slot, alive: loc.skill_target(slot, alive).x - 1280  # noqa: E731
    assert [x(i, [True] * 3) for i in range(3)] == [-580, 0, 660]
    assert (x(0, [True, True, False]), x(1, [True, True, False])) == (-290, 330)
    assert (x(1, [False, True, True]), x(2, [False, True, True])) == (-290, 330)
    assert x(2, [False, False, True]) == 0


# -- config / protocol -------------------------------------------------------------------------
def test_example_config_is_valid():
    cfg = load_config("harness/config.example.json")
    assert cfg.party[0] == "artoria" and cfg.bridge.lookahead is False
    old = make_config()  # a config from before these settings existed
    assert (old.append2, old.append5, old.ces, old.bridge.lookahead) == ([], [], [], False)


@pytest.mark.parametrize(
    "bad",
    [{"typo": 1}, {"party": []}, {"server": "XX"}, {"bridge": {"url": "file:///etc/passwd"}},
     {"ocr": {"party_hp": [[1, 2, 3, 4]]}}, {"waves": [[{"name": "x"}]]}, {"ocr": {"stars": [[1, 2]]}},
     {"append2": [10]}, {"append5": [11] * 6}, {"append2": [True] * 6}, {"append5": 10}, {"ces": ["kaleidoscope"]},
     {"ces": [None] * 6}, {"bridge": {"lookahead": 1}}, {"bridge": {"api_key": 1}}],
)
def test_bad_config_is_rejected(bad):
    with pytest.raises(ConfigError):
        make_config(**bad)


@pytest.mark.parametrize(
    "bad",
    [None, {"type": "dance"}, {"type": "servant_skill", "servant_idx": 3, "skill_idx": 0},
     {"type": "servant_skill", "servant_idx": True, "skill_idx": 0}, {"type": "set_target"},
     {"type": "card_chain", "cards": [{"kind": "card", "hand_idx": 0}] * 3},
     {"type": "card_chain", "cards": [{"kind": "card", "hand_idx": 0}]}],
)
def test_malformed_actions_raise(bad):
    with pytest.raises(BridgeError):
        parse_action(bad)


def test_client_turns_every_failure_into_bridge_error(http_server):
    state = {"battle_id": "b"}
    ok = {"schema_version": "1.0", "battle_id": "b", "actions": []}
    cases = [
        raw_handler(b"not json"),
        raw_handler(b"[]"),
        raw_handler(b"\xff\xfe"),
        raw_handler(b'{"error":"x"}', 500),
        raw_handler(json.dumps({**ok, "schema_version": "2.0"}).encode()),
        raw_handler(json.dumps({**ok, "battle_id": "other"}).encode()),
        raw_handler(json.dumps({**ok, "actions": None}).encode()),
        raw_handler(json.dumps(ok).encode(), delay=1.0),
    ]
    for handler in cases:
        with pytest.raises(BridgeError):
            BridgeClient(BridgeConfig(url=http_server(handler), timeout_s=0.3)).decide(state)
    with pytest.raises(BridgeError):
        BridgeClient(BridgeConfig(url="http://127.0.0.1:1", timeout_s=0.3)).health()
    assert BridgeClient(BridgeConfig(url=http_server(raw_handler(json.dumps(ok).encode())))).decide(state) == ([], [])


def test_client_asks_for_a_support(http_server):
    seen, answer = [], {"recommended": {"name": "Oberon", "class_name": "pretender"}, "rankings": [], "warnings": []}

    class H(raw_handler(json.dumps(answer).encode())):
        def do_POST(self):
            seen.append((self.path, self.headers["X-API-Key"]))
            super().do_POST()

    url = http_server(H)
    assert BridgeClient(BridgeConfig(url=url, api_key="secret")).recommend_support([{"name": "arcueid"}]) == answer
    assert BridgeClient(BridgeConfig(url=url)).recommend_support(["arcueid"], ["oberon"]) == answer
    assert seen == [("/v1/recommend-support", "secret"), ("/v1/recommend-support", None)]
    assert "secret" not in repr(BridgeConfig(api_key="secret"))


def test_client_without_a_recommendation_returns_none(http_server):
    for handler in (raw_handler(b"not json"), raw_handler(b"[]"), raw_handler(b'{"error":"x"}', 400),
                    raw_handler(b"{}", 500), raw_handler(b"{}", delay=1.0)):
        assert BridgeClient(BridgeConfig(url=http_server(handler))).recommend_support(["mash"], timeout=0.3) is None
    assert BridgeClient(BridgeConfig(url="http://127.0.0.1:1")).recommend_support(["mash"], timeout=0.3) is None


def test_support_request_has_its_own_timeout(http_server):
    slow = BridgeClient(BridgeConfig(url=http_server(raw_handler(b"{}", delay=0.5)), timeout_s=0.1))
    assert slow.recommend_support(["mash"]) == {}


def test_server_accepts_enemies_fga_cannot_read():
    runner = PolicyRunner(resolve_default_model(None))
    out = decide({"party": [{"name": n} for n in PARTY[:3]], "enemies": [{}]}, runner)
    assert out["actions"][-1]["type"] == "card_chain"
    assert any("hp omitted" in w for w in out["warnings"])


# -- fallback / vision -------------------------------------------------------------------------
def test_fallback_prefers_np_then_affinity_and_avoids_stunned():
    cards = [HandCard(0, "B", 0, -1), HandCard(1, "Q", 1, 1), HandCard(2, None, 2, stunned=True),
             HandCard(3, "A", 0), HandCard(4, None, None)]
    chain = choose_cards(Hand(cards, [False, True, False]))
    assert chain.cards == (CardPick("np", 1), CardPick("card", 1), CardPick("card", 3))


def test_digit_reader_learns_and_never_guesses(tmp_path):
    def draw(text):
        img = np.full((60, 40 * len(text) + 20), 30, np.uint8)
        cv2.putText(img, text, (5, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 255, 4)
        return img

    reader = DigitReader(tmp_path)
    assert reader.read("hp", draw("123")) is None  # untaught
    reader.teach("hp", draw("0123456789"), "0123456789")
    assert reader.read("hp", draw("90817")) == 90817
    assert reader.read("hp", draw("12,345")) == 12345
    assert reader.read("hp", np.full((60, 200), 30, np.uint8)) is None
    with pytest.raises(ValueError):
        reader.teach("hp", draw("12"), "123")


def test_still_image_device_never_taps(tmp_path):
    path = tmp_path / "s.png"
    path.write_bytes(cv2.imencode(".png", FakeGame().screenshot())[1].tobytes())
    with pytest.raises(DeviceError):
        ImageDevice(path).tap(1, 1)


# -- full battles ------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2560, 1600)])
def test_hand_and_np_are_recognised(size):
    game = FakeGame(size, np_slots=(1,))
    loop = make_loop(game, StubClient())
    frame = loop.ex.frame()
    assert loop.ex.is_idle(frame)
    loop.state.begin_turn(frame, loop.ex.loc)
    loop._sync()
    hand = loop.state.read_hand(loop.ex.open_cards(), loop.ex.loc)
    assert [(c.card, c.slot) for c in hand.cards] == [("B", 0), ("Q", 2), ("B", 2), ("A", 1), ("A", 0)]
    assert hand.np_ready == [False, True, False]
    assert [c.affinity for c in hand.cards] == [0, 0, 0, 1, 0]


def test_battle_against_real_bridge_server(http_server):
    class Quiet(make_handler(PolicyRunner(resolve_default_model(None)))):
        def log_message(self, *a):
            pass

    game = FakeGame(turns=3, np_slots=(0,))
    loop = make_loop(game, bridge={"url": http_server(Quiet), "timeout_s": 20})
    assert loop.run() == "won"
    assert loop.fallback_turns == 0
    assert len(game.plays) == 3 and game.skills
    assert loop.state.field == game.field and loop.state.queue == game.reserve


def test_skill_icons_on_real_screens():
    """Two rows of a Korean 1920x1080 battle: Mash without her third skill, all others lighting up, and Gilgamesh with only his
    first, next to one on cooldown."""
    rows = np.vsplit(sample_picture("skill_icons.png"), 2)
    looks = [["ready", "ready", None, *["ready"] * 6], ["ready", None, None, "ready", "cooldown", *["ready"] * 4]]
    for row, expected in zip(rows, looks, strict=True):
        img = np.zeros((1080, 1920, 3), np.uint8)
        img[800:930, 20:1420] = row
        frame = Frame(img, "Kr")
        loc = Locations(frame.geo, "Kr")
        assert [skill_look(frame, loc, s, k) for s in range(3) for k in range(3)] == expected


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (2400, 1080)])
def test_skills_that_are_not_unlocked_are_never_offered(size):
    chain = CardChain((CardPick("card", 4), CardPick("card", 0), CardPick("card", 1)))
    game = FakeGame(size, turns=2)
    game.locked = {(0, 1), (0, 2)}
    client = StubClient([ServantSkill(0, 2, None), chain], [chain])  # taken from a servant with every skill
    loop = make_loop(game, client)
    assert loop.run() == "won"
    assert not game.skills and loop.fallback_turns == 1  # refused before anything was tapped
    assert all(r["party"][0]["cooldowns"] == [0, NEVER_READY, NEVER_READY] for r in client.requests)
    assert all(p["cooldowns"] == [0, 0, 0] for r in client.requests for p in r["party"][1:3])


def test_a_skill_icon_that_was_hidden_at_first_is_found_later():
    game = FakeGame()
    loop = make_loop(game, StubClient())
    game.locked = {(1, 0)}
    loop.state.begin_turn(loop.ex.frame(), loop.ex.loc)
    loop.state.read_battle(loop.ex.frame(), loop.ex.loc)
    assert loop.state.cooldowns[1] == [NEVER_READY, 0, 0]
    game.locked = set()
    loop.state.read_battle(loop.ex.frame(), loop.ex.loc)
    assert loop.state.cooldowns[1] == [0, 0, 0]


def test_skills_on_cooldown_are_known_when_joining_a_battle():
    row = np.vsplit(sample_picture("skill_icons.png"), 2)[1]
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[800:930, 20:1420] = row
    frame, state = Frame(img, "Kr"), make_state()
    loc = Locations(frame.geo, "Kr")
    for _ in range(2):  # and stay so
        state.read_battle(frame, loc)
        assert [state.cooldowns[m] for m in range(3)] == [[0, NEVER_READY, NEVER_READY], [0, 1, 0], [0, 0, 0]]


def test_order_change_replans_with_new_front_line():
    chain = CardChain((CardPick("card", 4), CardPick("card", 0), CardPick("card", 1)))
    client = StubClient(
        [ServantSkill(0, 0, None), OrderChange(2, 0), ServantSkill(2, 1, None), chain],  # 3rd action is stale
        [ServantSkill(2, 2, 0), chain],
        [chain],
    )
    game = FakeGame(turns=1)
    assert make_loop(game, client).run() == "won"
    assert game.orders == [(2, 0)] and game.skills == [(0, 0), (2, 2)]
    assert game.plays == [[4, 0, 1]]
    first, second, cards = client.requests
    assert first["party"][2]["name"] == "cu_chulainn" and second["party"][2]["name"] == "altria_caster"
    assert second["reserve"][0]["name"] == "cu_chulainn"
    assert second["party"][0]["cooldowns"][0] > 0 and second["master_cooldowns"][2] > 0
    assert len(first["hand"]) == 5 and cards["cards_only"] and len(cards["hand"]) == 5


def test_bridge_down_or_disabled_still_plays():
    for over in ({"bridge": {"enabled": False}}, {"bridge": {"url": "http://127.0.0.1:1", "timeout_s": 0.2}}):
        game = FakeGame(turns=2)
        loop = make_loop(game, **over)
        assert loop.run() == "won"
        assert loop.fallback_turns == 2 and not game.skills
        assert game.plays[0] == [3, 0, 2]  # weak Arts, then Busters


def test_unavailable_action_and_stunned_card_fall_back():
    client = StubClient([ServantSkill(0, 0, None), ServantSkill(0, 0, None)])
    game = FakeGame(turns=1, stunned=(0,))
    loop = make_loop(game, client)
    assert loop.run() == "won"
    assert game.skills == [(0, 0)]  # the repeated cast was refused
    assert "hand" not in client.requests[0]
    assert game.plays == [[3, 2, 4]]


def test_refused_np_is_replaced_by_a_card():
    chain = CardChain((CardPick("np", 2), CardPick("card", 1), CardPick("card", 2)))
    game = FakeGame(turns=1)  # no NP is ready, so the NP tap does nothing
    assert make_loop(game, StubClient([chain], [chain])).run() == "won"
    assert game.plays == [[1, 2, 0]]


def test_unknown_screen_stops_instead_of_tapping():
    game = FakeGame()
    game.mode = "unknown"
    with pytest.raises(ScreenLost):
        make_loop(game, StubClient(), screen_timeout_s=3).run()
    assert game.taps == 0


def test_dead_servant_and_dead_target_are_reported():
    loop = make_loop(FakeGame(), StubClient(), waves=[[ENEMY, ENEMY]])
    s = loop.state
    s.begin_turn(loop.ex.frame(), loop.ex.loc)
    s.field[1] = None
    s.queue.clear()
    s.enemy_alive[0] = False
    s.read_battle(loop.ex.frame(), loop.ex.loc)
    req = s.request()
    assert [p["alive"] for p in req["party"]] == [True, False, True] and req["party"][1]["name"] == "zhuge_liang"
    assert req["target_idx"] == 1 and req["enemies"][0]["hp"] == 0
    decide(req, PolicyRunner(resolve_default_model(None)))


# -- adb discovery -----------------------------------------------------------------------------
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
    with pytest.raises(DeviceError, match="adb_path"):
        find_adb(str(no_adb / "missing.exe"))


def test_missing_adb_explains_what_to_do(no_adb):
    with pytest.raises(DeviceError, match="adb_path"):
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
        (FakeAdb({"A": "device", "B": "device"}), "", "adb_serial"),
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


# -- enemy gauges ------------------------------------------------------------------------------
PURPLE, CRIMSON, AMBER, FULL_RED, EMPTY = (218, 21, 176), (40, 0, 214), (30, 200, 255), (90, 75, 255), (95, 97, 100)


def draw_enemy(img, slot, breaks=0, charge=0, pips=3, targeted=False):
    """Draw one enemy the way the game does (positions in 720p pixels, colours in BGR)."""
    h, w = img.shape[:2]
    geo = Geometry(w, h)
    left = 250 * slot + (78 if geo.is_wide else 0)

    def poly(points, color):
        pts = [geo.to_screen(Point((left + x) * 2, y * 2)) for x, y in points]
        cv2.fillPoly(img, [np.array(pts, np.int32)], color, cv2.LINE_AA)

    def diamond(x, y, r, color):
        poly([(x - r, y), (x, y - r), (x + r, y), (x, y + r)], color)

    if targeted:
        diamond(44, 43, 44, (255, 180, 40))
    diamond(44, 43, 36, (60, 90, 120))
    poly([(80, 34), (232, 34), (232, 54), (80, 54)], (25, 35, 45))
    poly([(85, 38), (225, 38), (225, 51), (85, 51)], PURPLE if breaks else CRIMSON)
    for i in range(breaks):
        diamond(85.5 + 16 * i, 62, 9, (30, 30, 45))
        diamond(85.5 + 16 * i, 62, 6, PURPLE)
    for i in range(pips):
        color = FULL_RED if charge == pips else AMBER if i < charge else EMPTY
        for grow, c in ((3, (0, 0, 0)), (0, color)):
            x, y0, y1 = 166.5 + 16.6 * i, 72 - grow, 84 + grow
            a, b = x - grow, x + 10 + grow
            poly([(a, y0), (b, y0), (b + 5, 78), (b, y1), (a, y1), (a + 4, 78)], c)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2560, 1600)])
def test_break_bars_and_charge_are_read_from_the_screen(size):
    img = FakeGame(size).screenshot()
    draw_enemy(img, 0, breaks=2, charge=1, pips=3)
    draw_enemy(img, 1, breaks=0, charge=0, pips=5)
    draw_enemy(img, 2, breaks=1, charge=4, pips=4, targeted=True)
    frame = Frame(img, "Kr")
    gauges = [read_enemy_gauge(frame, Locations(frame.geo, "Kr"), s) for s in range(3)]
    assert [(g.breaks, g.charge, g.charge_max) for g in gauges] == [(2, 1, 3), (0, 0, 5), (1, 4, 4)]
    assert [g.targeted for g in gauges] == [False, False, True] and all(g.present for g in gauges)


@pytest.mark.parametrize(
    "sample,size,expected",
    [
        ("break1_charge0of4_wide", (1521, 720), [None, (1, 0, 4, True), None]),
        ("break0_charge1of5_16x9", (1280, 720), [(0, 1, 5, True), (0, 1, 5, False)]),  # 3rd is behind an effect
    ],
)
def test_gauges_on_real_screenshots(sample, size, expected):
    crop = sample_picture(f"{sample}.png")
    img = np.zeros((size[1], size[0], 3), np.uint8)
    img[: crop.shape[0], : crop.shape[1]] = crop
    frame = Frame(img, "Jp")
    for slot, want in enumerate(expected):
        g = read_enemy_gauge(frame, Locations(frame.geo, "Jp"), slot)
        assert ((g.breaks, g.charge, g.charge_max, g.targeted) if g.present else None) == want


def test_unclear_gauges_read_as_unknown():
    loc = Locations(Geometry(1280, 720))
    rng = np.random.default_rng(3)
    for img in (FakeGame((1280, 720)).screenshot(), np.full((720, 1280, 3), (20, 20, 220), np.uint8),
                np.full((720, 1280, 3), 100, np.uint8), rng.integers(0, 256, (720, 1280, 3), np.uint8)):
        for slot in range(3):
            g = read_enemy_gauge(Frame(img, "Kr"), loc, slot)
            assert (g.present, g.breaks, g.charge) == (False, None, None)
    img = FakeGame((1280, 720)).screenshot()
    draw_enemy(img, 0, breaks=2)
    img[62:72, 94:112] = 0  # half of one diamond is hidden: do not report a smaller count
    assert read_enemy_gauge(Frame(img, "Kr"), loc, 0).breaks is None
    img = FakeGame((1280, 720)).screenshot()
    draw_enemy(img, 0, breaks=1, charge=1)
    img[55:90, 60:225] = 255  # a skill effect covers the diamonds and the arrows
    g = read_enemy_gauge(Frame(img, "Kr"), loc, 0)
    assert g.present and g.breaks is None and g.charge is None


def test_request_follows_the_screen_and_falls_back_to_estimates():
    boss = {**ENEMY, "break_bars": [177905, 128550]}
    game = FakeGame()
    loop = make_loop(game, StubClient(), waves=[[boss]])
    s, loc = loop.state, Locations(game.geo, "Kr")
    clean = game.screenshot()

    def see(**enemy):
        img = clean.copy()
        if enemy:
            draw_enemy(img, 2, **enemy)  # a lone enemy is drawn in the last slot
        s.read_battle(Frame(img, "Kr"), loc)
        e = s.request()["enemies"][0]
        return e["max_hp"], e["hp"], e["break_bars"], e["charge"], e["charge_max"]

    s.begin_turn(Frame(clean, "Kr"), loc)
    assert see(breaks=2, charge=0, targeted=True) == (218960, 218960, [177905, 128550], 0, 3)
    assert s.enemy_slots[0] == 2 and s.target == 0
    assert see(breaks=1, charge=2) == (177905, 177905, [128550], 2, 3)
    s.wave_turn += 1
    assert see() == (177905, 177905, [128550], 3, 3)  # nothing readable: last bars, estimated charge
    s.wave_turn += 1
    assert see()[3] == 0  # the NP was used
    assert see(breaks=0, charge=1, pips=4) == (128550, 128550, [], 1, 4)
    assert see(breaks=3)[2] == [177905, 128550, 218960]  # more bars than configured
    decide(s.request(), PolicyRunner(resolve_default_model(None)))

    off = make_loop(game, StubClient(), waves=[[boss]], visual_gauges=False).state
    off.begin_turn(Frame(clean, "Kr"), loc)
    img = clean.copy()
    draw_enemy(img, 0, breaks=1, charge=2)
    off.read_battle(Frame(img, "Kr"), loc)
    assert off.request()["enemies"][0]["break_bars"] == [177905, 128550]


def test_request_describes_builds_and_upcoming_waves():
    waves = [[{**ENEMY, "name": f"w{w}", "np_aoe": w == 2}] for w in range(3)]
    frame = FakeGame().screenshot()
    runner = PolicyRunner(resolve_default_model(None))

    def battle(**over):
        loop = make_loop(FakeGame(), StubClient(), waves=waves, **over)
        loop.state.begin_turn(loop.ex.frame(), loop.ex.loc)
        return loop.state, loop.ex.loc

    # Nothing configured: only the waves are new
    s, _ = battle()
    req = s.request()
    assert "lookahead" not in req and not {"append2", "append5", "ce"} & (req["party"][0].keys() | req["reserve"][0].keys())
    assert [u["np"] for u in req["party"] + req["reserve"]] == [0.0] * 6

    s, loc = battle(append2=[10, 0, 1, 0, 0, 0], append5=[1, 2, 3, 4, 5, 6], bridge={"lookahead": True},
                    ces=["black_grail", "", "", "kaleidoscope_mlb", "", "fragment_of_2030"])
    req = s.request()
    assert req["lookahead"] is True and (req["wave"], req["total_waves"]) == (1, 3)
    units = req["party"] + req["reserve"]
    assert [u["append2"] for u in units] == [10, 0, 1, 0, 0, 0] and [u["append5"] for u in units] == [1, 2, 3, 4, 5, 6]
    assert [u.get("ce") for u in units] == ["black_grail", None, None, "kaleidoscope_mlb", None, "fragment_of_2030"]
    assert [[e["name"] for e in wave] for wave in req["remaining_waves"]] == [["w1"], ["w2"]]
    assert req["remaining_waves"][1] == [{"name": "w2", "class_name": "archer", "max_hp": 218960, "charge_max": 3,
                                          "break_bars": [177905], "np_aoe": True}]

    # A gauge nobody has read is left out while it must still hold the starting NP
    assert ["np" in u for u in units] == [False, True, False, False, True, False]
    eng = build_env_from_state_dict(req).eng
    assert [u.np for u in eng.party + eng.reserve] == [20, 0, 10, 100, 0, 0]
    out = decide(req, runner)
    assert out["lookahead_used"] and not [w for w in out["warnings"] if "hand" not in w]
    s.np[0] = 35.0
    assert s.request()["party"][0]["np"] == 35.0
    s.np.clear()
    s.np_ready = [True, False, False]
    assert s.request()["party"][0]["np"] == 100.0
    s.np_ready = None

    # The builds stay with their servants when the formation changes
    s.order_changed(0, 0)
    req = s.request()
    assert (req["party"][0]["ce"], req["party"][0]["append5"]) == ("kaleidoscope_mlb", 4)
    assert (req["reserve"][0]["ce"], req["reserve"][0]["append5"]) == ("black_grail", 1)

    # Next wave: those who fought may have used their NP, so an unread gauge counts as empty again
    s._stage = 255 - s._stage
    s.begin_turn(Frame(frame, "Kr"), loc)
    req = s.request()
    assert s.wave == 1 and [w[0]["name"] for w in req["remaining_waves"]] == ["w2"]
    assert req["party"][0]["np"] == 0.0 and "np" not in req["reserve"][0]
    s.wave = 2
    assert s.request()["remaining_waves"] == []
    s.wave = 3  # more waves than configured
    assert s.request()["remaining_waves"] == []


# -- active buffs ------------------------------------------------------------------------------
class Screen:
    """Stands in for a frame when only the wave number matters. The wave counter cannot be read."""

    LOC = Locations(Geometry(1280, 720))
    LOC.master_x = 2392  # already calibrated

    def __init__(self, wave=0):
        self.wave = wave

    def crop_full(self, region):
        return np.zeros((40, 80), np.uint8)

    def crop(self, region):
        return self.wave

    def score(self, stage, region):
        return (float(stage == self.wave),)


def next_turn(state, wave=0):
    state.begin_turn(Screen(wave), Screen.LOC)


def make_state(party=PARTY, waves=((ENEMY,),), **over):
    state = BattleState(make_config(party=list(party), waves=[list(w) for w in waves], np_levels=[1] * 6, **over))
    next_turn(state)
    return state


def sent(unit):
    """Request entry -> {(type, card): (value, turns, times)}"""
    return {(b["type"], b["card"]): (b["value"], b["turns"], b["times"]) for b in unit["buffs"]}


def test_buffs_are_tracked_ticked_and_frozen_in_reserve():
    s = make_state(["arcueid", "koyan", "waver", "mash"], waves=[[ENEMY, ENEMY], [ENEMY]])
    assert all(u["buffs"] == [] for key in ("party", "reserve", "enemies") for u in s.request()[key])
    s.buffs_cast(ServantSkill(1, 2, 0))  # NFF Special on Arcueid
    s.buffs_cast(ServantSkill(0, 0, None))  # Mystic Eyes: defence down on all enemies
    s.buffs_cast(ServantSkill(2, 2, None))  # Tactician's Command: everybody in front
    s.buffs_cast(MasterSkill(0, None))
    s.target = 1
    s.buffs_cast(MasterSkill(1, None))  # Gandr on the target
    req = s.request()
    assert req["party"][0]["buffs"][0] == {
        "type": "BUSTER_UP", "value": 0.5, "turns": 2.5, "times": None, "card": None, "versus": []}
    assert sent(req["party"][0]).keys() == {
        ("BUSTER_UP", None), ("CRIT_DMG_UP", "B"), ("STAR_WEIGHT_UP", "B"), ("ATK_UP", None), ("DAMAGE_PLUS", None)}
    assert [(b["type"], b["value"], b["turns"]) for b in req["party"][1]["buffs"]] == [
        ("ATK_UP", 0.3, 2.5), ("DAMAGE_PLUS", 500, 2.5), ("ATK_UP", 0.3, 0.5)]
    assert req["reserve"][0]["buffs"] == []
    assert sent(req["enemies"][0]) == {("SKILL_SEAL", None): (0, 1, None), ("DEF_DOWN", None): (0.2, 2.5, None)}
    assert sent(req["enemies"][1]).keys() == {("SKILL_SEAL", None), ("DEF_DOWN", None), ("STUN", None)}

    # One turn later the 1-turn buffs are over; the seal of a dead enemy is nobody's business
    next_turn(s)
    s.enemy_alive[1] = False
    req = s.request()
    assert {b["turns"] for b in req["party"][0]["buffs"]} == {1.5} and len(req["party"][1]["buffs"]) == 2
    assert sent(req["enemies"][0]) == {("DEF_DOWN", None): (0.2, 1.5, None)} and req["enemies"][1]["buffs"] == []

    # In the back line nothing runs out, and master skills do not reach it
    s.order_changed(0, 0)
    s.buffs_cast(MasterSkill(0, None))
    for _ in range(3):
        next_turn(s)
    req = s.request()
    assert [u["buffs"] for u in req["party"]] == [[]] * 3
    assert req["reserve"][0]["name"] == "arcueid" and len(req["reserve"][0]["buffs"]) == 6
    assert {b["turns"] for b in req["reserve"][0]["buffs"]} == {1.5}
    s.order_changed(0, 0)
    next_turn(s)
    assert {b["turns"] for b in s.request()["party"][0]["buffs"]} == {0.5}

    # The next wave starts clean, the servants keep theirs
    s.buffs_cast(ServantSkill(0, 0, None))
    assert s.request()["enemies"][0]["buffs"]
    next_turn(s, wave=1)
    req = s.request()
    assert [e["buffs"] for e in req["enemies"]] == [[]] and ("ATK_UP", None) in sent(req["party"][0])
    out = decide(req, PolicyRunner(resolve_default_model(None)))
    assert not [w for w in out["warnings"] if "buffs" in w]
    s.wave = 0  # `harness plan` sets the wave itself
    assert len(s.request()["enemies"]) == 2


def test_buffs_with_uses_skills_with_choices_and_unknown_servants():
    # Waver's overcharge buff is for one NP
    s = make_state(["arcueid", "waver", "Emiya", "mash"])
    s.buffs_cast(ServantSkill(1, 0, 0))
    hand = Hand([HandCard(i, "B", 0) for i in range(5)], [True] * 3)
    s.cards_played(CardChain((CardPick("card", 0), CardPick("card", 1), CardPick("card", 2))), hand)
    assert sent(s.request()["party"][0])["OVERCHARGE_UP", None] == (2, 2.5, 1)
    s.cards_played(CardChain((CardPick("np", 0), CardPick("card", 1), CardPick("card", 2))), hand)
    assert sent(s.request()["party"][0]).keys() == {("CRIT_DMG_UP", None), ("NP_DMG_UP", None)}
    unread = Hand([HandCard(0, None, 1, stunned=True), *(HandCard(i, None, None) for i in range(1, 5))], [False] * 3)
    s.cards_played(CardChain((CardPick("card", 0), CardPick("card", 1), CardPick("card", 2))), unread)

    # Effects that will probably work count
    s = make_state(["Merlin", "Oberon", "Space Ishtar"])
    s.buffs_cast(ServantSkill(0, 0, None))  # Oberon lowers the chance of Merlin's buffs to 80%
    s.buffs_cast(ServantSkill(2, 2, None))  # 80% as well
    assert sent(s.request()["party"][2]).keys() >= {("ATK_UP", None), ("QUICK_UP", None), ("ARTS_UP", None)}

    # Emiya's NP becomes what the harness picks in the dialog: Arts, Buster, or no dialog at all
    for choice, value in ((0, 1), (1, 0), ({"kind": "none"}, 0)):
        skill = ChoiceSkill(**choice) if isinstance(choice, dict) else choice
        s = make_state(["Emiya", "waver", "mash"], choice_skills={"Emiya": {"s3": skill}})
        s.buffs_cast(ServantSkill(0, 2, None))
        assert sent(s.request()["party"][0])["NP_CHANGE", None][0] == value

    # A servant the simulator does not know has unknown skills, but still gets the buffs of others
    s = make_state(["nobody", "waver", "mash"], mystic_code="unknown")
    for action in (ServantSkill(0, 0, None), MasterSkill(0, None), ServantSkill(1, 0, None)):  # the last lacks its target
        s.buffs_cast(action)
    assert all(u["buffs"] == [] for u in s.request()["party"])
    s.buffs_cast(ServantSkill(1, 2, None))
    assert sent(s.request()["party"][0]).keys() == {("ATK_UP", None), ("DAMAGE_PLUS", None)}


def test_loop_tracks_what_it_casts_but_not_what_was_cancelled():
    client = StubClient([ServantSkill(1, 2, None), MasterSkill(0, None), OrderChange(0, 2)], [CHAIN], [CHAIN], [CHAIN], [CHAIN])
    assert make_loop(FakeGame(turns=2), client).run() == "won"
    first, replanned, cards, later = client.requests[:4]
    assert first["party"][0]["buffs"] == []
    for req in (replanned, cards):  # the same turn already knows about them
        assert [b["type"] for b in req["party"][1]["buffs"]] == ["ATK_UP", "DAMAGE_PLUS", "ATK_UP"]
        assert req["party"][0]["name"] == "mash" and req["party"][0]["buffs"] == []
        assert req["reserve"][2]["name"] == "artoria" and len(req["reserve"][2]["buffs"]) == 3
    assert [b["turns"] for b in later["party"][1]["buffs"]] == [1.5, 1.5]
    assert [b["turns"] for b in later["reserve"][2]["buffs"]] == [2.5, 2.5, 0.5]

    _, loop = play_choice("heracles", 1, ["np2"])
    assert (0, 1) in loop.state.refused and loop.state.request()["party"][0]["buffs"] == []


def test_fallen_servants_lose_their_buffs():
    game = FakeGame()
    loop = make_loop(game, StubClient())
    s, frame = loop.state, loop.ex.frame()
    s.begin_turn(frame, loop.ex.loc)
    loop._sync()
    s.buffs_cast(ServantSkill(1, 2, None))
    game.field[0] = game.reserve.pop(0)  # altria_caster takes the place of artoria
    loop._sync()
    party = s.request()["party"]
    assert party[0]["name"] == "altria_caster" and party[0]["buffs"] == [] and party[1]["buffs"]
    assert s.buffs.members[0].buffs == []
    s.check_slot(1, Frame(np.zeros((1080, 1920, 3), np.uint8), "Kr"), loop.ex.loc)
    dead = s.request()["party"][1]
    assert dead["alive"] is False and dead["buffs"] == []


def foreseeable(kind, times):
    """Enemy attacks and critical hits use up buffs in ways the screen does not show."""
    return times is None or kind not in ("EVADE", "INVULN", "SPECIAL_INVULN", "GUTS", "CRIT_DMG_UP")


@pytest.mark.parametrize("party", [
    ["arcueid", "koyan", "koyan", "waver", "castoria", "mash"], ["merlin", "skadi", "waver", "reines", "Morgan", "castoria"],
    ["Emiya", "Space Ishtar", "Gilgamesh", "Lady Avalon", "summer skadi", "heracles"],
])
def test_tracked_buffs_are_those_of_a_simulated_battle(party):
    """Random skills, order changes and cards (no NPs): the tracker has to end up with the buffs of the real engine."""
    for seed in range(4):
        rng = np.random.default_rng(seed)
        enemies = [{"name": "e", "class_name": "saber", "max_hp": 10**8, "charge_max": 0} for _ in range(3)]
        s = make_state(party, waves=[enemies])
        eng = BattleEngine()
        eng.reset([find_servant(n) for n in party], [[Enemy(**e, atk=1) for e in enemies]], seed, MYSTIC_CODES["combat_uniform"])

        def compare():
            req = s.request()
            for key, units in (("party", eng.party), ("reserve", eng.reserve), ("enemies", eng.enemies)):
                for entry, unit in zip(req[key], units, strict=True):
                    real = [(b.effect_type.value, b.value, b.turns, b.times, b.card and b.card.value, list(b.versus))
                            for b in unit.buffs if not b.passive and not b.sub_effects and foreseeable(b.effect_type.value, b.times)]
                    assert [tuple(b.values())[:6] for b in entry["buffs"] if foreseeable(b["type"], b["times"])] == real, unit.name

        casts = 0
        for _ in range(8):
            for _ in range(4):
                valid = eng.get_valid_actions()
                s.stars = eng._held_stars()
                sure = [(i, k, a) for i, k, a in valid["skills"] if all(
                    e.probability >= 1 and not e.sub_effects and not getattr(e, "needs_hp", ()) for e in eng.party[i].skills[k].effects)]
                if valid["order_changes"] and rng.random() < 0.3:
                    front, back = valid["order_changes"][rng.integers(len(valid["order_changes"]))]
                    eng.order_change(front, back)
                    s.order_changed(front, back)
                elif sure:
                    i, k, a = sure[rng.integers(len(sure))]
                    choice = s.choices.get((s.field[i], k))
                    nps = eng.get_np_choices(i, k)
                    pick = next((n for n, np_ in enumerate(nps) if np_.card_type.value == "A"), None) if choice else None
                    eng.use_skill(i, k, a, pick)
                    s.buffs_cast(ServantSkill(i, k, a))
                    casts += 1
                compare()
            cards = rng.permutation(5)[:3]
            hand = Hand([HandCard(n, c.card_type.value, c.servant_idx) for n, c in enumerate(eng.hand)], [False] * 3)
            s.cards_played(CardChain(tuple(CardPick("card", int(c)) for c in cards)), hand)
            eng.execute_cards([CardChoice("card", int(c)) for c in cards])
            next_turn(s)
            compare()
        assert casts > 10


def loop_battle(runner, seed, send_buffs=True):
    """Arcueid + double Koyanskaya against 15k / 40k / 60k waves the way the harness plays: `BattleState.request` before
    the skills and again before the cards. Returns the turns it took, or None if 3 were not enough."""
    names = ["arcueid", "koyan", "koyan", "waver"]
    ces = ["kaleidoscope", "", "", "fragment_of_2030_mlb"]
    waves = [[{"name": f"e{i}", "class_name": "saber", "max_hp": hp} for i in range(3)] for hp in (15_000, 40_000, 60_000)]
    s = BattleState(make_config(party=names, waves=waves, ces=ces, append5=[1, 0, 0, 0], bridge={"lookahead": True}))
    units = [{"name": n, "ce": ce, "append5": int(n == "arcueid")} for n, ce in zip(names, ces)]
    env = build_env_from_state_dict({"party": units[:3], "reserve": units[3:], "enemies": waves[0], "remaining_waves": waves[1:],
                                     "seed": seed})
    eng = env.eng

    def ask(cards_only):
        for m, unit in zip(s.field + s.queue, eng.party + eng.reserve):  # what the screen shows
            s.hp[m], s.np[m], s.cooldowns[m] = unit.hp, unit.np, list(unit.cooldowns)
        for i, e in enumerate(eng.enemies):
            s.enemy_hp[i], s.enemy_alive[i] = e.hp, e.alive
        s.stars, s.target = eng._held_stars(), eng.target_idx
        hand = Hand([HandCard(i, c.card_type.value, c.servant_idx, crit_pct=c.stars * 10) for i, c in enumerate(eng.hand)],
                    [False] * 3)
        req = s.request(hand, cards_only)
        if not send_buffs:
            for unit in (*req["party"], *req["reserve"], *req["enemies"]):
                del unit["buffs"]
        response = decide(json.loads(json.dumps(req)), runner)
        assert response["lookahead_used"] and response["warnings"] == []
        return hand, response["actions"]

    while eng.state == "ongoing" and eng.turn <= 3:
        next_turn(s, eng.wave_idx)
        replan = True
        while replan:
            replan = False
            for raw in ask(cards_only=False)[1]:
                action = parse_action(raw)
                if isinstance(action, CardChain):
                    break
                if isinstance(action, SetTarget):
                    eng.set_target(action.enemy)
                    continue
                env.step(raw["raw_action"])
                if isinstance(action, OrderChange):
                    s.master_skill_used(2)
                    s.order_changed(action.front, action.back)
                    replan = True
                    break
                if isinstance(action, MasterSkill):
                    s.master_skill_used(action.skill)
                s.buffs_cast(action)
        hand, (chain,) = ask(cards_only=True)
        for card in chain["cards"]:
            env.step(card["raw_action"])
        s.cards_played(parse_action(chain), hand)
    return eng.turn - 1 if eng.state == "win" else None


def test_tracked_buffs_make_the_three_turn_clear():
    runner = PolicyRunner(resolve_default_model(None))
    assert [loop_battle(runner, seed) for seed in range(6)] == [3] * 6
    assert None in [loop_battle(runner, seed, send_buffs=False) for seed in range(2)]  # why requests carry them


# -- choice skills -----------------------------------------------------------------------------
CHAIN = CardChain((CardPick("card", 0), CardPick("card", 1), CardPick("card", 2)))


def play_choice(front, skill, dialogs, target=None, greyed=(), **over):
    game = FakeGame(turns=1)
    loc = game.loc
    points = {
        "np2": ("portraits", [loc.skill_choice("np2", i) for i in range(2)]),
        "np3": ("portraits", [loc.skill_choice("np3", i) for i in range(3)]),
        "choice2": ("buttons", [loc.skill_choice("choice2", i) for i in range(2)]),
        "choice3": ("buttons", [loc.skill_choice("choice3", i) for i in range(3)]),
        "allies": ("portraits", [loc.skill_target(i, [True] * 3) for i in range(3)]),
    }
    game.dialogs = {(0, skill): [points[d] for d in dialogs]} if dialogs else {}
    game.greyed = set(greyed)
    client = StubClient([ServantSkill(0, skill, target), CHAIN], [CHAIN])
    loop = make_loop(game, client, party=[front, *PARTY[1:]], **over)
    assert loop.run() == "won"
    return game, loop


@pytest.mark.parametrize(
    "front,skill,dialogs,over,answers",
    [
        ("Emiya", 2, ["np2"], {}, [("portraits", 0)]),
        ("Emiya", 2, ["np2"], {"choice_skills": {"Emiya": {"s3": 1}}}, [("portraits", 1)]),
        ("Space Ishtar", 1, ["np3"], {}, [("portraits", 1)]),  # Arts is in the middle
        ("Sizuki Soujyuro", 2, ["choice3"], {"choice_skills": {"Sizuki Soujyuro": {"s3": 2}}}, [("buttons", 2)]),
        ("heracles", 0, ["choice2"], {"choice_skills": {"heracles": {"s1": {"kind": "choice2", "option": 1}}}},
         [("buttons", 1)]),
        ("heracles", 0, ["choice3"], {}, [("buttons", 0)]),  # not configured: first button
    ],
)
def test_choice_dialog_is_answered(front, skill, dialogs, over, answers):
    game, _ = play_choice(front, skill, dialogs, **over)
    assert game.answers == answers and game.skills == [(0, skill)] and not game.cancelled


def test_choice_followed_by_ally_target():
    game, _ = play_choice("Kukulcan", 1, ["choice2", "allies"], target=2)
    assert game.answers == [("buttons", 0), ("portraits", 2)]
    # "Spend 10 stars" is greyed out without stars: take the free option instead of getting stuck.
    game, _ = play_choice("Kukulcan", 1, ["choice2", "allies"], target=1, greyed={1},
                          choice_skills={"Kukulcan": {"s2": 1}})
    assert game.answers == [("buttons", 0), ("portraits", 1)]


def test_skill_without_its_dialog_still_casts():
    game, _ = play_choice("Emiya", 2, [])  # S3 before its upgrade
    assert game.skills == [(0, 2)] and not game.answers


def test_unknown_portrait_dialog_is_cancelled_and_not_retried():
    game, loop = play_choice("heracles", 1, ["np2"])
    assert game.cancelled == 1 and not game.skills and len(game.plays) == 1
    loop.state.read_battle(Frame(FakeGame().screenshot(), "Kr"), loop.ex.loc)
    assert loop.state.cooldowns[0][1] > 0


def test_transformed_servant_is_captured_again():
    class Transforming(FakeGame):
        def tap(self, x, y):
            before = len(self.skills)
            super().tap(x, y)
            if len(self.skills) > before:
                self.portrait[0], self.face[0] = self.portrait[5].copy(), self.face[5].copy()

    game = Transforming(turns=2)
    client = StubClient([ServantSkill(0, 2, None), CHAIN], [CHAIN], [CHAIN], [CHAIN])
    loop = make_loop(game, client, party=["Mélusine", *PARTY[1:]])
    assert loop.run() == "won"
    assert loop.state.field == [0, 1, 2] and loop.state.queue == [3, 4, 5]  # not mistaken for a new servant
    assert [c["servant_idx"] for c in client.requests[1]["hand"]] == [0, 2, 2, 1, 0]
    assert loop.fallback_turns == 0


def test_choice_config_is_validated():
    assert resolve_choices(make_config(party=["11", "melusine"])) == {
        (0, 2): ChoiceSkill("np2", 0), (1, 2): ChoiceSkill("transform")}  # collectionNo and nickname work too
    off = make_config(party=["Emiya"], choice_skills={"Emiya": {"s3": {"kind": "none"}}})
    assert resolve_choices(off) == {}
    for bad in ({"Nobody": {"s1": 0}}, {"artoria": {"4": 0}}, {"artoria": {"s1": "arts"}},
                {"artoria": {"s1": {"kind": "np2", "option": 2}}}, {"artoria": {"s1": {"kind": "np9"}}}):
        with pytest.raises(ConfigError):
            make_config(choice_skills=bad)
    with pytest.raises(ConfigError):
        resolve_choices(make_config(choice_skills={"artoria": {"s1": 0}}))  # layout unknown
    with pytest.raises(ConfigError):
        resolve_choices(make_config(party=["Emiya"], choice_skills={"Emiya": {"s3": 2}}))


@pytest.mark.parametrize("size", [(1280, 720), (2400, 1080)])
def test_dialog_kinds_are_told_apart(size):
    game = FakeGame(size)
    seen = lambda: dialog_kind(Frame(game.screenshot(), "Kr"), game.loc)  # noqa: E731
    assert seen() is None
    game.mode = "dialog"
    for kind in ("portraits", "buttons"):
        game.pending = [(kind, [])]
        assert seen() == kind


# -- debug recorder ----------------------------------------------------------------------------
def save_png(path, img):
    path.write_bytes(cv2.imencode(".png", img)[1].tobytes())
    return str(path)


def test_recorder_saves_every_turn(tmp_path):
    game = FakeGame(turns=2, np_slots=(1,))
    plan = [ServantSkill(0, 0, None), CHAIN]
    loop = make_loop(game, StubClient(plan, [CHAIN]), ocr={"stars": [[2000, 1300, 60, 40]]})
    loop.recorder = FrameRecorder(tmp_path / "debug")
    assert loop.run() == "won"
    names = {p.name for p in (tmp_path / "debug").iterdir()}
    for turn in ("01", "02"):
        assert f"turn_{turn}.json" in names
        for tag in ("battle", "peek", "cards"):
            if turn == "01" or tag != "peek" or f"turn_{turn}_peek.png" in names:
                assert {f"turn_{turn}_{tag}.png", f"turn_{turn}_{tag}_overlay.png"} <= names
    first = json.loads((tmp_path / "debug" / "turn_01.json").read_text(encoding="utf-8"))
    assert [e["phase"] for e in first["exchanges"]] == ["skills", "cards"]
    assert first["exchanges"][0]["request"] == loop.client.requests[0]
    assert len(first["actions"]) == 2 and first["battle_id"] == loop.state.battle_id
    second = json.loads((tmp_path / "debug" / "turn_02.json").read_text(encoding="utf-8"))
    assert "script exhausted" in second["exchanges"][-1]["error"]
    raw, overlay = (cv2.imread(str(tmp_path / "debug" / f"turn_01_cards{s}.png")) for s in ("", "_overlay"))
    assert raw.shape == overlay.shape == (1080, 1920, 3) and (raw != overlay).any()


def test_recorder_keeps_the_screen_that_stopped_the_battle(tmp_path):
    game = FakeGame()
    game.mode = "unknown"
    loop = make_loop(game, StubClient(), screen_timeout_s=3)
    loop.recorder = FrameRecorder(tmp_path)
    with pytest.raises(ScreenLost):
        loop.run()
    assert (tmp_path / "turn_00_lost.png").exists() and (tmp_path / "turn_00.json").exists()


def test_recorder_write_errors_do_not_stop_the_battle(tmp_path):
    loop = make_loop(FakeGame(turns=1), StubClient([CHAIN], [CHAIN]))
    loop.recorder = FrameRecorder(tmp_path / "gone")
    (tmp_path / "gone").rmdir()
    assert loop.run() == "won"


# -- command line ------------------------------------------------------------------------------
@pytest.fixture
def cli(tmp_path, http_server):
    class Quiet(make_handler(PolicyRunner(resolve_default_model(None)))):
        def log_message(self, *a):
            pass

    cfg = {"party": PARTY, "waves": [[ENEMY]], "bridge": {"url": http_server(Quiet), "timeout_s": 20}}
    (tmp_path / "cfg.json").write_text(json.dumps(cfg), encoding="utf-8")
    return lambda *args: main(["--config", str(tmp_path / "cfg.json"), *args])


def test_plan_saves_frames_and_exact_bridge_traffic(cli, tmp_path):
    img = FakeGame().screenshot()
    draw_enemy(img, 2, breaks=1, charge=2)
    shot = save_png(tmp_path / "s.png", img)
    assert cli("plan", "--screenshot", shot, "--save-frames", str(tmp_path / "out")) == 0
    assert {p.name for p in (tmp_path / "out").iterdir()} == {
        "turn_01.json", "turn_01_battle.png", "turn_01_battle_overlay.png"}
    data = json.loads((tmp_path / "out" / "turn_01.json").read_text(encoding="utf-8"))
    exchange = data["exchanges"][0]
    assert exchange["request"]["enemies"][0]["charge"] == 2 and exchange["error"] is None
    assert exchange["response"]["battle_id"] == exchange["request"]["battle_id"] and exchange["response"]["actions"]


def test_check_reports_in_korean(cli, tmp_path, capsys, monkeypatch):
    img = FakeGame().screenshot()
    draw_enemy(img, 2, breaks=1, charge=2)
    assert cli("check", "--screenshot", save_png(tmp_path / "s.png", img)) == 0
    out = capsys.readouterr().out
    assert "전투 화면 인식됨" in out and "남은 브레이크 1, 차지 2/3" in out

    assert cli("check", "--screenshot", save_png(tmp_path / "p.png", np.zeros((1280, 720, 3), np.uint8))) == 1
    assert "세로 화면" in capsys.readouterr().out

    FakeAdb().install(monkeypatch)
    monkeypatch.setattr("harness.__main__.find_adb", lambda path: "adb")
    monkeypatch.setattr(device, "find_adb", lambda path="": "adb")
    assert cli("check", "--auto-connect") == 1
    assert "연결된 기기가 없습니다" in capsys.readouterr().out


def test_inspect_reads_gauges_from_the_clean_screen(cli, tmp_path, capsys):
    img = FakeGame().screenshot()
    draw_enemy(img, 1, breaks=1, charge=2)
    assert cli("inspect", str(tmp_path / "grid.png"), "--screenshot", save_png(tmp_path / "s.png", img)) == 0
    assert "breaks=1, charge=2, charge_max=3" in capsys.readouterr().out


# -- outside battle ----------------------------------------------------------------------------
class FakeWorld(FakeGame):
    """The screens around the battles. `after` lists what follows each battle; `mode` is the current screen."""

    NAV = ("menu", "stamina", "apple_popup", "support", "refresh", "party", "story", "skip_popup", "results", "drops",
           "friend", "repeat", "withdraw", "retry", "novel")
    APPLES = {"gold": (28, 240, 250), "silver": (0, 10, 240), "cobalt": (97, 190, 240), "bronze": (15, 100, 250)}

    def __init__(self, size=(1280, 720), mode="support", turns=1, after=("drops", "repeat"), ap=99, lists=((0, 1, 2),),
                 scenes=(), lose=False, story_bar=False, **kw):
        super().__init__(size, turns, **kw)
        self.story_bar = story_bar  # eleven class tabs on the support screen instead of ten
        self.lose = lose
        self.mode, self.after, self.ap = mode, after, ap
        self.queue: list = []
        self.lists, self.scroll, self.tab = list(lists), 0, None
        self.scenes = list(scenes)  # where cutscenes play: "quest", "start", "battle"
        self.after_story = None
        self.repeated = self.bottom = False
        self.log: list = []
        self.lines = 0  # dialogue lines tapped
        self.shown, self.dots_dead = 8, False  # party on the party screen, from 0
        self.quartz = 0
        self.left: dict = {}  # apples whose number is written in the AP list
        self.marked = True  # whether the quest on the menu is the next one of the story
        rng = np.random.default_rng(11)
        self.supports = [cv2.resize(rng.integers(0, 256, (12, 12), np.uint8), (70, 70)) for _ in range(12)]

    # -- flow --
    def _story_then(self, place, mode):
        if place in self.scenes:
            self.scenes.remove(place)
            self.mode, self.after_story = "story", mode
        else:
            self.mode = mode

    def _enter_quest(self):
        if self.ap <= 0:
            self.mode, self.bottom = "stamina", False
        else:
            self.ap -= 1
            self._story_then("quest", "support")

    def _start_battle(self):
        self.turn, self.used, self.field, self.reserve = 1, set(), [0, 1, 2], [3, 4, 5]
        self.queue = list(self.after)
        self.log.append("battle")
        self.mode = "battle"

    def _next(self):
        self.mode = self.queue.pop(0) if self.queue else "menu"

    # -- drawing --
    def _rows(self):
        return [(i, 460 + 400 * n - self.scroll) for n, i in enumerate(self.lists[0])]

    def screenshot(self):
        if self.mode == "result":  # drawn by the battle; from here on this class takes over
            self._story_then("battle", "withdraw" if self.lose else "results")
        if self.mode not in self.NAV:
            return super().screenshot()
        img, loc, mode = self.bg.copy(), self.loc, self.mode
        simple = {"menu": ("menu", loc.menu), "results": ("result", loc.result), "drops": ("mat_rewards", loc.drops_next),
                  "friend": ("support_extra", loc.friend_request), "repeat": ("repeat", loc.repeat),
                  "withdraw": ("withdraw", loc.withdraw), "retry": ("retry", loc.retry),
                  "story": ("storyskip", loc.story_skip_search)}
        if mode in simple:
            self._center(img, *simple[mode])
            if mode == "menu" and self.marked:
                mark, at = load_template("marks/next", "Kr"), loc.top_quest
                self._paste(img, mark, at.x - mark.shape[1], at.y - BELOW - mark.shape[0])
        elif mode == "stamina" and not self.bottom:
            self._center(img, "stamina", loc.stamina)
        elif mode in ("support", "refresh"):
            self._center(img, "support_screen", loc.support_screen)
            if mode == "support":
                for name in ("all", "extra"):
                    icon, at = load_template(f"support_{name}", self.server), loc.support_class(name, self.story_bar)
                    if self.story_bar:
                        icon = cv2.resize(icon, None, fx=0.9, fy=0.9, interpolation=cv2.INTER_AREA)
                    self._paste(img, icon, at.x - icon.shape[1], at.y - icon.shape[0])
                self._center(img, "support_refresh", loc.support_refresh_icon)
                if not self.lists[0]:
                    self._center(img, "support_not_found", loc.support_not_found)
                for i, y in self._rows():
                    if 340 <= y <= 1200:
                        self._paste(img, self.supports[i], loc.support_list.x + 60, y)
                        self._paste(img, load_template("support_region_tool", self.server),
                                    loc.support_setup_button.x + 60, y)
        elif mode == "novel":
            img[200:260, 300:420] = 255
        if mode == "story":
            img[600:640, 100 : 110 + 13 * (self.lines % 30)] = 230
        if mode == "apple_popup":
            img[520:600, 200:-200] = 220
        full = self._to_device(img)
        if mode == "party":
            self._disc(full, loc.party_dot(self.shown), 11, (24, 250, 220))
        if mode == "stamina":
            for kind in (("cobalt", "bronze") if self.bottom else ("gold", "silver")):
                self._disc(full, loc.apple(kind), 75, self.APPLES[kind])
                if kind in self.left:
                    self._number(full, loc.apple(kind), self.left[kind])
        return full

    def _number(self, full, apple, n):
        x, y = self.geo.to_screen(Point(apple.x + 1022, apple.y - 64))
        size = self.geo.scale / 0.75
        for i, digit in enumerate(reversed(str(n))):
            img = cv2.imread(str(ASSETS / "item_digits" / f"{digit}.png"), 0)
            img = cv2.resize(img, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
            h, w = img.shape
            left, top = round(x - 20.25 * size * i - w / 2), round(y - h / 2)
            part = full[top : top + h, left : left + w]
            part[img > 0] = img[img > 0][:, None]

    def _disc(self, full, p, radius, hsv):
        bgr = cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
        cv2.circle(full, self.geo.to_screen(p), round(radius * self.geo.scale), bgr, -1)

    # -- input --
    def tap(self, x, y):
        if self.mode not in self.NAV:
            super().tap(x, y)
            return
        self.taps += 1
        loc, mode = self.loc, self.mode
        hit = lambda p: self._hit(x, y, p)  # noqa: E731
        if mode == "menu" and hit(loc.top_quest):
            self.repeated = False
            self._enter_quest()
        elif mode == "stamina":
            if hit(loc.stamina_scroll(True)) or hit(loc.stamina_scroll(False)):
                self.bottom = hit(loc.stamina_scroll(True))
            for kind in (("cobalt", "bronze") if self.bottom else ("gold", "silver")):
                if hit(loc.apple(kind)):
                    self.mode, self.kind = "apple_popup", kind
            if not self.bottom and loc.stamina.y * self.geo.scale <= y <= 500 * self.geo.scale and x < self.w / 2:
                self.quartz += 1
        elif mode == "apple_popup" and hit(loc.stamina_ok):
            self.log.append(self.kind)
            if self.kind in self.left:
                self.left[self.kind] -= 1
            self.ap += 1
            self._enter_quest()
        elif mode == "support":
            if hit(loc.support_list_top):
                self.scroll = 0
            for tab in SUPPORT_TABS:
                if hit(loc.support_class(tab, self.story_bar)):
                    self.tab, self.scroll = tab, 0
            picked = next((i for i, ry in self._rows() if ry >= 340 and
                           self._hit(x, y, Point(loc.support_list.x + 130, ry + 70))), None)
            if hit(loc.first_support) and self.lists[0]:
                picked = self.lists[0][0]
            if hit(loc.support_refresh):
                self.mode = "refresh"
            elif picked is not None:
                self.log.append(f"{self.tab}:{picked}")
                if self.repeated:
                    self._start_battle()
                else:
                    self.mode = "party"
        elif mode == "refresh" and hit(loc.support_refresh_yes):
            self.log.append("refresh")
            self.lists, self.scroll, self.mode = self.lists[1:] or self.lists, 0, "support"
        elif mode == "party" and (dot := next((i for i in range(15) if hit(loc.party_dot(i))), None)) is not None:
            assert dot != self.shown, "the game would block Start Quest"
            self.log.append(f"party {dot + 1}")
            self.shown = self.shown if self.dots_dead else dot
        elif mode == "party" and hit(loc.start_quest):
            self._story_then("start", "battle")
            if self.mode == "battle":
                self._start_battle()
        elif mode == "story":
            if hit(loc.story_skip):
                self.mode = "skip_popup"
            elif hit(loc.dialogue):
                self.lines += 1
                if self.lines % 5 == 0:
                    self._end_story("read")
        elif mode == "skip_popup" and hit(loc.story_skip_yes):
            self._end_story("skip")
        elif mode == "results" and hit(loc.result_next):
            self._next()
        elif mode == "drops" and hit(loc.drops_next.center):
            self._next()
        elif mode == "friend" and hit(loc.friend_request_reject):
            self.log.append("declined")
            self._next()
        elif mode == "repeat":
            if hit(loc.repeat.center):
                self.log.append("repeat")
                self.repeated = True
                self._enter_quest()
            elif hit(loc.repeat_close(loc.repeat.center)):
                self.log.append("close")
                self.mode = "menu"
        elif mode == "retry" and hit(loc.retry.center):
            self.log.append("retry")
            self.mode = self.queue.pop(0) if self.queue else "support"
        elif mode == "novel":
            self.log.append((x, y))
            self.mode = "menu"

    def _end_story(self, how):
        self.log.append(how)
        self.mode = self.after_story
        if self.mode == "battle":
            self._start_battle()

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        assert self.mode == "support" and y2 < y1
        self.log.append("scroll")
        end = 400 * (len(self.lists[0]) - 1)  # the last row is at the top then
        self.scroll = min(self.scroll + round((y1 - y2) / self.geo.scale), end)


def navigate(world, mode="farm", on_unknown=None, save_frames=None, client=None, **over):
    cfg = make_config(**{"bridge": {"enabled": False}, **over})
    clock = Clock()
    return Navigator(cfg, Executor(world, cfg, clock.sleep, clock), mode, client, on_unknown, save_frames)


class NoticeWorld(FakeWorld):
    """Login bonuses in front of the menu."""

    def __init__(self, notices, **kw):
        super().__init__(mode="menu", **kw)
        self.notices = notices

    def screenshot(self):
        img = super().screenshot()
        if self.mode == "menu" and self.notices:
            img = self.bg.copy()
            self._center(img, "menu", self.loc.menu)
            self._center(img, "notice_close", self.loc.notice_close)
            img = self._to_device(img)
        return img

    def tap(self, x, y):
        if self.mode == "menu" and self.notices:
            assert self._hit(x, y, self.loc.notice_close.center)
            self.notices -= 1
        else:
            super().tap(x, y)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
def test_login_bonuses_are_closed_before_the_quest(size):
    world = NoticeWorld(2, size=size, server="Kr", after=("results",))
    assert navigate(world, farm={"runs": 1}).run().outcome == "done"
    assert not world.notices and world.log.count("battle") == 1


class WindowWorld(FakeWorld):
    """Something in front of the menu that has to be tapped away, as on the first look at the Terminal of a day."""

    def __init__(self, template, x, y, tap=None, **kw):  # where it is on a screen of 1440 lines, from the right or the middle
        super().__init__(mode="menu", server="Kr", **kw)
        self.template, self.x, self.y, self.closed = template, (self.geo.right if x < 0 else self.geo.center_x) + x, y, False
        self.at = Point(self.geo.center_x, tap) if tap else Point(self.x, self.y)

    def screenshot(self):
        img = super().screenshot()
        if self.mode != "menu" or self.closed:
            return img
        img = self.bg.copy()
        self._center(img, "menu", self.loc.menu)  # it stays visible behind the window
        self._center(img, self.template, Region(self.x - 50, self.y - 50, 100, 100))
        return self._to_device(img)

    def tap(self, x, y):
        if self.mode == "menu" and not self.closed:
            assert self._hit(x, y, self.at)
            self.closed = True
        else:
            super().tap(x, y)


@pytest.mark.parametrize("size", [(1920, 1080), (2340, 1080)])
@pytest.mark.parametrize("template, x, y, tap", [
    ("news_close", -259, 96, None), ("help_close", -68, 68, None), ("touch_screen", 107, 1348, 720)])
def test_what_is_in_front_of_the_quest_is_tapped_away(size, template, x, y, tap):
    world = WindowWorld(template, x, y, tap, size=size, after=("results",))
    assert navigate(world, farm={"runs": 1}).run().outcome == "done"
    assert world.closed and world.log.count("battle") == 1


class QuestionWorld(FakeWorld):
    """Asks whether to start each quest, because its party is only chosen right before the battle."""

    def __init__(self, button=True, **kw):
        super().__init__(mode="menu", server="Kr", **kw)
        self.button, self.asks, self.started = button, False, 0

    def screenshot(self):
        img = super().screenshot()
        if not self.asks:
            return img
        img = self.bg.copy()
        self._center(img, "menu", self.loc.menu)  # it stays visible behind the window, but the mark of the quest is too dark
        self._center(img, "start_question", self.loc.start_question)
        if self.button:
            self._center(img, "start_yes", self.loc.start_yes)
        return self._to_device(img)

    def tap(self, x, y):
        if self.asks:
            assert self._hit(x, y, self.loc.start_yes.center)
            self.asks, self.started = False, self.started + 1
            super()._enter_quest()
        else:
            super().tap(x, y)

    def _enter_quest(self):
        self.asks = True


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2340, 1080)])
def test_a_quest_that_asks_before_it_starts_is_started(size):
    world = QuestionWorld(size=size, scenes=["quest"], after=["results"], ap=1)
    result = navigate(world, "story").run()
    assert (result.outcome, result.runs, world.started) == ("out_of_ap", 1, 2)
    assert world.log == ["skip", "all:0", "battle"]


def test_a_question_without_the_known_button_is_left_alone():
    world = QuestionWorld(button=False)
    with pytest.raises(ScreenLost, match="start_question"):
        navigate(world, "story").run()
    assert world.asks and not world.started


@pytest.mark.parametrize("server, name", [("Kr", "notice"), ("En", None)])
def test_only_the_korean_notice_is_known(server, name):
    world = FakeWorld((1280, 720), mode="none", server=server)
    img = np.full((720, 1280, 3), 60, np.uint8)
    button = cv2.cvtColor(load_template("notice_close", "Kr"), cv2.COLOR_GRAY2BGR)
    at = world.loc.notice_close.center
    x, y = round(at.x / 2 - button.shape[1] / 2), round(at.y / 2 - button.shape[0] / 2)
    img[y : y + button.shape[0], x : x + button.shape[1]] = button
    assert screen_name(Frame(img, server), world.loc) == name


@pytest.mark.parametrize("template", ["start_quest", "start_quest_small", "start_battle"])
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1440)])
def test_the_party_screen_is_known_by_each_of_its_buttons(size, template):
    world = FakeWorld(size, server="Kr")
    img = np.full((720, 1280), 60, np.uint8)
    world._center(img, template, world.loc.start_quest_search)
    assert screen_name(Frame(world._to_device(img), "Kr"), world.loc) == "party"


def test_an_almost_black_screen_is_waited_for():
    loc = Locations(Geometry(1920, 1080), "Kr")
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[450:620, 650:1270] = 170  # "BATTLE 1/3"
    assert is_loading(Frame(img, "Kr"), loc)
    img[:300] = 90
    assert not is_loading(Frame(img, "Kr"), loc)


def test_a_list_left_scrolled_down_is_searched_from_its_top(tmp_path):
    world = FakeWorld((1920, 1080), lists=[tuple(range(8))])
    world.scroll = 1600
    path = support_image(world, 0, tmp_path / "s.png")
    nav = navigate(world, support={"mode": "template", "template_path": path, "max_scrolls": 1, "max_refreshes": 0})
    assert nav._scan_supports(nav.ex.frame()) and world.log == ["None:0"]


def support_image(world, i, path):
    """Crop a support portrait at device resolution, as a player would."""
    size = round(70 * 2 * world.geo.scale)
    return save_png(path, cv2.resize(world.supports[i], (size, size), interpolation=cv2.INTER_CUBIC))


def support_only(world, **support):
    nav = navigate(world, support=support)
    nav.ex.frame()
    return nav._select_support()


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
@pytest.mark.parametrize("tab", ["all", "caster", "berserker", "mix"])
def test_first_support_in_the_chosen_class(size, tab):
    world = FakeWorld(size, lists=[(4, 5)])
    assert support_only(world, class_tab=tab)
    assert world.log == [f"{tab}:4"] and world.mode == "party"


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
def test_support_template_is_found_by_scrolling_and_refreshing(size, tmp_path):
    world = FakeWorld(size, lists=[(0, 1, 2, 3), (), (4, 5, 6, 7, 8)])
    path = support_image(world, 8, tmp_path / "s.png")
    assert support_only(world, class_tab="caster", mode="template", template_path=path, max_scrolls=3)
    # Four looks at the first list, none at the empty one, then down to the fifth row.
    assert world.log == ["scroll"] * 3 + ["refresh"] * 2 + ["scroll"] * 2 + ["caster:8"]


def test_missing_support_stops_a_farm_but_not_a_story(tmp_path):
    over = {"mode": "template", "max_scrolls": 1, "max_refreshes": 1, "class_tab": "saber"}
    world = FakeWorld()
    over["template_path"] = support_image(world, 9, tmp_path / "s.png")
    assert navigate(world, support=over).run().outcome == "support_not_found"
    assert world.log == ["scroll", "refresh", "scroll"]
    world = FakeWorld(after=["withdraw"])  # a story quest with its own guests
    assert navigate(world, "story", support=over).run().outcome == "defeated"
    assert "all:0" in world.log and world.log[-1] == "battle"


def test_empty_support_list_is_refreshed_only_so_often():
    world = FakeWorld(lists=[()])
    assert not support_only(world, max_refreshes=2)
    assert world.log == ["refresh"] * 2


@pytest.mark.parametrize("size", [(1280, 720), (2400, 1080)])
@pytest.mark.parametrize("party, taps", [(0, []), (9, []), (1, ["party 1"]), (15, ["party 15"])])
def test_the_party_of_the_config_is_selected(size, party, taps):
    world = FakeWorld(size)
    assert navigate(world, farm={"party": party}).run().outcome == "done"
    assert world.log[:3 + len(taps) - 1] == ["all:0", *taps, "battle"]


def test_a_party_that_cannot_be_selected_ends_the_run():
    world = FakeWorld()
    world.dots_dead = True
    with pytest.raises(ScreenLost, match="Party 3"):
        navigate(world, farm={"party": 3}).run()
    assert "battle" not in world.log and set(world.log[1:]) == {"party 3"}
    story = FakeWorld()  # stories often need another party
    navigate(story, "story", farm={"party": 3}).run()
    assert "party 3" not in story.log


@pytest.mark.parametrize("size", [(1280, 720), (2400, 1080)])
def test_farm_repeats_the_quest(size, tmp_path):
    world = FakeWorld(size, after=["drops", "friend", "repeat"])
    nav = navigate(world, farm={"runs": 2}, save_frames=tmp_path / "out")
    result = nav.run()
    assert (result.outcome, result.runs, result.refills) == ("done", 2, 0)
    assert world.log == ["all:0", "battle", "declined", "repeat", "all:0", "battle", "declined", "close"]
    assert len(world.plays) == 2
    names = {p.name for p in (tmp_path / "out").iterdir()}
    assert {"nav_001_support.png", "nav_002_party.png", "battle_01", "battle_02"} <= names
    assert (tmp_path / "out" / "battle_02" / "turn_01_battle.png").exists()


def test_farm_from_the_quest_list_without_a_repeat_button():
    world = FakeWorld(mode="menu", after=["drops"])
    assert navigate(world, farm={"runs": 2}).run().outcome == "done"
    assert world.log == ["all:0", "battle"] * 2
    # Started at the support screen: the top quest of the list may be another one.
    world = FakeWorld(after=["drops"])
    result = navigate(world, farm={"runs": 2}).run()
    assert (result.outcome, result.runs, world.mode) == ("quest_list", 1, "menu")


def test_out_of_ap_never_spends_anything_by_default():
    for farm in ({"runs": 0}, {"runs": 0, "refill_apple": "gold"}, {"runs": 0, "max_refills": 5}):
        world = FakeWorld(mode="menu", ap=1)
        result = navigate(world, farm=farm).run()
        assert (result.outcome, result.runs, result.refills) == ("out_of_ap", 1, 0)
        assert world.mode == "stamina" and world.quartz == 0
        taps = world.taps
        assert navigate(world, "story").run().outcome == "out_of_ap" and world.taps == taps


@pytest.mark.parametrize("kind", ["gold", "silver", "cobalt", "bronze"])
def test_only_the_chosen_apple_is_used_up_to_the_limit(kind):
    world = FakeWorld(mode="menu", ap=0)
    result = navigate(world, farm={"runs": 0, "refill_apple": kind, "max_refills": 2}).run()
    assert (result.outcome, result.runs, result.refills) == ("out_of_ap", 2, 2)
    assert world.log.count(kind) == 2 and world.quartz == 0


def test_refill_stops_when_the_apple_is_not_where_expected():
    world = FakeWorld(mode="stamina", ap=0)
    world.APPLES = {**FakeWorld.APPLES, "gold": (90, 100, 235)}  # Saint Quartz moved into the row
    result = navigate(world, farm={"refill_apple": "gold", "max_refills": 1}).run()
    assert (result.outcome, result.refills, world.mode) == ("refill_failed", 0, "stamina")


def korean_ap_list(part, size=(1920, 1080)):
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[160:860, 440:1480] = sample_picture(f"ap_list_{part}_kr.jpg")
    return cv2.resize(img, size, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (2560, 1440)])
def test_apples_left_are_read_from_the_korean_ap_list(size):
    top, bottom = (Frame(korean_ap_list(part, size), "Kr") for part in ("top", "bottom"))
    loc = Locations(top.geo, "Kr")
    assert [read_apples_left(top, loc, k) for k in ("gold", "silver")] == [165, 46]
    assert [k for k in ("gold", "silver") if is_apple(top, loc, k)] == ["gold", "silver"]
    assert read_apples_left(bottom, loc, "cobalt") == 0 and not is_apple(bottom, loc, "cobalt")
    assert read_apples_left(bottom, loc, "gold") is None  # another row is there now


@pytest.mark.parametrize("keep, outcome, eaten", [(164, "apples_kept", 1), (165, "apples_kept", 0), (0, "out_of_ap", 3)])
def test_some_apples_are_kept(keep, outcome, eaten):
    world = FakeWorld(ap=0, server="Kr")
    world.left = {"gold": 165}
    result = navigate(world, farm={"runs": 0, "refill_apple": "gold", "max_refills": 3}, policy={"keep_apples": {"gold": keep}}).run()
    assert (result.outcome, result.refills, world.quartz) == (outcome, eaten, 0)
    world = FakeWorld(ap=0, server="Kr")  # their number cannot be read
    if keep:
        assert navigate(world, farm={"refill_apple": "gold", "max_refills": 3}, policy={"keep_apples": {"gold": 1}}).run().refills == 0


def test_apples_are_told_apart_on_real_screenshots():
    loc = Locations(Geometry(1584, 720))
    r = loc.stamina_list
    seen = {}
    for name in ("top", "bottom"):
        crop = sample_picture(f"ap_list_{name}_wide.png")
        img = np.zeros((720, 1584, 3), np.uint8)
        x, y = round(r.x / 2), round(r.y / 2)
        img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        frame = Frame(img, "En")
        seen[name] = {k for k in ("gold", "silver", "cobalt", "bronze") if is_apple(frame, loc, k)}
        assert screen_name(frame, loc) == ("stamina" if name == "top" else None)
    assert seen == {"top": {"gold", "silver"}, "bottom": {"cobalt", "bronze"}}


@pytest.mark.parametrize("mode", ["farm", "story"])
def test_defeat_stops_without_touching_the_revive_screen(mode):
    world = FakeWorld(lose=True)
    result = navigate(world, mode).run()
    assert (result.outcome, result.runs) == ("defeated", 0)
    taps = world.taps
    assert navigate(world, mode, farm={"refill_apple": "gold", "max_refills": 9}).run().outcome == "defeated"
    assert world.taps == taps and world.mode == "withdraw"


def test_connection_retry_outside_battle():
    world = FakeWorld(mode="retry")
    assert navigate(world).run().outcome == "done"
    assert world.log[0] == "retry"


def test_connection_retry_during_and_after_a_battle():
    class DropsOut(FakeWorld):
        def screenshot(self):
            if self.mode == "battle" and self.turn == 2 and "retry" not in self.log:
                self.mode, self.queue = "retry", ["battle", *self.queue]
            return super().screenshot()

    world = DropsOut(turns=2, after=["drops", "retry", "friend", "repeat"])
    result = navigate(world).run()
    assert (result.outcome, result.runs, len(world.plays)) == ("done", 1, 2)
    assert world.log == ["all:0", "battle", "retry", "retry", "declined", "close"]


def test_connection_retry_gives_up_and_never_touches_the_revive_screen():
    world = FakeWorld(mode="retry")
    spots = []
    world.tap = lambda x, y: spots.append((x, y))  # still offline
    with pytest.raises(ScreenLost, match="connection"):
        navigate(world).run()
    assert len(spots) > 1 and all(world._hit(*p, world.loc.retry.center) for p in spots)

    class Both(FakeWorld):  # Saint Quartz revives there, so not even a button that looks like Retry is tapped
        def _center(self, img, name, r):
            super()._center(img, name, r)
            if name == "withdraw":
                super()._center(img, "retry", self.loc.retry)

    world = Both(mode="withdraw")
    assert Frame(world.screenshot(), "Kr").has("retry", world.loc.retry)
    assert navigate(world).run().outcome == "defeated" and world.taps == 0


@pytest.mark.parametrize("mode", ["farm", "story"])
def test_friend_request_is_declined_or_left_to_the_player(mode):
    world = FakeWorld(mode="friend")
    assert navigate(world, mode, farm={"decline_friend_request": False}).run().outcome == "friend_request"
    assert world.taps == 0
    world.queue = ["withdraw"]
    assert navigate(world, mode).run().outcome == "defeated"
    assert world.log == ["declined"] and world.taps == 1


@pytest.mark.parametrize("server", ["En", "Jp", "Kr", "Cn", "Tw"])
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
def test_popups_are_recognised_on_every_server(server, size):
    names = {"friend": "friend_request", "repeat": "repeat", "retry": "retry"}
    world = FakeWorld(size, server=server)
    for world.mode, name in names.items():
        assert screen_name(Frame(world.screenshot(), server), world.loc) == name


def test_story_skips_scenes_and_asks_about_new_screens(tmp_path):
    asked = []

    def handler(frame, device):
        asked.append(frame.bgr.shape)
        if len(asked) == 1:
            return False  # not sure yet: the navigator waits and asks again
        device.tap(700, 460)
        return True

    world = FakeWorld(mode="menu", scenes=["quest", "start", "battle"], after=["friend", "novel"], ap=1)
    result = navigate(world, "story", handler, save_frames=tmp_path).run()
    assert (result.outcome, result.runs) == ("out_of_ap", 1)
    assert world.log == ["skip", "all:0", "skip", "battle", "skip", "declined", (700, 460)]
    assert asked == [(720, 1280, 3)] * 2


def test_story_dialogue_is_read_when_skipping_is_off():
    world = FakeWorld(mode="menu", scenes=["quest", "battle"], ap=1, after=[])
    assert navigate(world, "story", story={"skip_cutscenes": False}).run().outcome == "out_of_ap"
    assert world.log == ["read", "all:0", "battle", "read"] and world.lines == 10


def test_story_closes_the_repeat_dialog_and_notices_free_quests():
    world = FakeWorld(mode="menu", after=["repeat"])
    result = navigate(world, "story").run()
    assert (result.outcome, result.runs) == ("no_story_quest", 2)
    assert "repeat" not in world.log and world.log.count("close") == 2


def test_story_looks_for_the_next_quest():
    world = FakeWorld(mode="menu")
    world.marked = False
    world.swipe = lambda *a, **k: world.log.append("swipe")
    assert navigate(world, "story").run().outcome == "no_story_quest"
    assert world.log == ["swipe"] * 8  # after some looks, and there is no button that leads back
    world.log.clear()

    def appear(*a, **k):
        world.log.append("swipe")
        world.marked, world.ap = True, 0

    world.swipe = appear
    assert navigate(world, "story").run().outcome == "out_of_ap" and world.log == ["swipe"]


def test_story_limits():
    world = FakeWorld(mode="menu")
    result = navigate(world, "story", story={"max_steps": 3}).run()
    assert (result.outcome, result.steps) == ("max_steps", 3)
    world = FakeWorld()
    assert navigate(world, "story", story={"auto_pick_support": False}).run().outcome == "support"
    assert world.taps == 0


def test_unknown_or_stuck_screens_end_the_run_without_guessing(tmp_path, monkeypatch):
    world = FakeWorld(mode="novel")
    with pytest.raises(ScreenLost):
        navigate(world, screen_timeout_s=20, save_frames=tmp_path).run()
    assert world.taps == 0 and (tmp_path / "turn_00_lost.png").exists()
    with pytest.raises(ScreenLost, match="No known screen for 60s"):  # in the story it may be a movie
        navigate(FakeWorld(mode="novel"), "story", screen_timeout_s=20).run()

    world = FakeWorld(mode="menu")
    world._enter_quest = lambda: None  # the tap does nothing
    with pytest.raises(ScreenLost, match="menu"):
        navigate(world).run()
    assert world.taps == 3

    monkeypatch.setattr("harness.navigator.MAX_HANDLED", 3)
    world = FakeWorld(mode="novel")
    world.tap = lambda x, y: None
    with pytest.raises(ScreenLost, match="handler"):  # a handler that always claims success cannot loop forever
        navigate(world, on_unknown=lambda frame, device: True).run()


def test_unknown_screens_are_saved_once_each(tmp_path, caplog):
    folder = tmp_path / "new" / "unknown"

    class Popups(FakeWorld):
        """Unknown for so many looks, then the next screen."""
        looks = 0

        def screenshot(self):
            if self.mode == "novel":
                self.looks -= 1
                if self.looks < 0:
                    self._next()
            return super().screenshot()

    def play(looks, after, mode="farm", **over):
        world = Popups(mode="novel")
        world.looks, world.queue = looks, list(after)
        with caplog.at_level(logging.INFO, "harness"):
            caplog.clear()
            assert navigate(world, mode, **{"save_unknown_dir": str(folder), **over}).run().outcome == "defeated"
        return sorted(folder.glob("*")) if folder.exists() else []

    assert play(1, ["withdraw"]) == []  # a single look can be a fade
    assert play(40, ["withdraw"], save_unknown_dir="") == [] and "Unknown screen" not in caplog.text
    saved, = play(40, ["withdraw"])
    assert re.fullmatch(r"unknown_\d{8}_\d{6}_farm\.png", saved.name)
    assert str(saved) in caplog.text and caplog.text.count("Unknown screen") == 1
    assert (cv2.imread(str(saved)) == FakeWorld(mode="novel").screenshot()).all()
    assert len(play(2, ["withdraw"], "story")) == 2 and len(list(folder.glob("*_story.png"))) == 1

    # A known screen in between starts anew, even within the same second.
    world = Popups(mode="novel")
    world.queue = ["drops", "novel", "withdraw"]
    world.looks = 5
    tap = world.tap
    world.tap = lambda x, y: (tap(x, y), setattr(world, "looks", 5))
    navigate(world, save_unknown_dir=str(folder)).run()
    assert len(list(folder.glob("*"))) == 4


def test_the_unknown_screen_that_stops_the_run_replaces_the_loading_screen(tmp_path):
    class Loading(FakeWorld):
        looks = 0

        def screenshot(self):
            self.looks += 1
            img = super().screenshot()
            return img if self.looks > 5 else np.full_like(img, 40)

    world = Loading(mode="novel")
    with pytest.raises(ScreenLost):
        navigate(world, save_unknown_dir=str(tmp_path), screen_timeout_s=20).run()
    saved, = tmp_path.iterdir()
    assert (cv2.imread(str(saved)) == world.screenshot()).all() and world.taps == 0


def test_loading_screens_are_known_and_waited_for(tmp_path):
    class Loading(FakeWorld):
        looks, last = 0, 40

        def screenshot(self):
            self.looks += 1
            if self.looks > self.last:
                self.mode = "withdraw"
                return super().screenshot()
            img = np.full((720, 1280), 20, np.uint8)
            self._center(img, "loading_tips", self.loc.loading_tips)
            return self._to_device(img)

    asked = []
    world = Loading(mode="novel")
    result = navigate(world, on_unknown=lambda *a: asked.append(1), save_unknown_dir=str(tmp_path / "a")).run()
    assert result.outcome == "defeated" and not asked and not (tmp_path / "a").exists()

    world = Loading(mode="novel")
    world.last = 10**6
    with pytest.raises(ScreenLost, match="still loading"):
        navigate(world, save_unknown_dir=str(tmp_path / "a"), screen_timeout_s=20).run()
    assert not (tmp_path / "a").exists() and world.taps == 0


def test_unknown_screens_in_battle_are_saved_only_when_stuck(tmp_path):
    world = FakeWorld(turns=2, after=["withdraw"])
    assert navigate(world, save_unknown_dir=str(tmp_path / "a")).run().outcome == "defeated"
    assert not (tmp_path / "a").exists()  # attack animations are nothing new

    class Stuck(FakeWorld):
        def screenshot(self):
            if self.mode == "battle" and self.turn == 2:
                self.mode = "novel"
            return super().screenshot()

    world = Stuck(turns=2)
    with pytest.raises(ScreenLost):
        navigate(world, save_unknown_dir=str(tmp_path / "b")).run()
    assert len(list((tmp_path / "b").iterdir())) == 1


def test_a_full_disk_does_not_stop_the_run(tmp_path, caplog):
    (tmp_path / "file").write_text("x")
    world = FakeWorld(mode="novel")
    with pytest.raises(ScreenLost, match="No known screen"):
        navigate(world, save_unknown_dir=str(tmp_path / "file"), screen_timeout_s=20).run()
    assert "Could not save" in caplog.text


def test_unknown_screen_folder_is_configurable(tmp_path):
    def folder(**over):
        return parse_config({"party": PARTY, "waves": [[ENEMY]], **over}, tmp_path).save_unknown_dir

    assert folder() == str(tmp_path / "unknown_screens")
    assert folder(save_unknown_dir="x") == str(tmp_path / "x") and folder(save_unknown_dir="") == ""
    with pytest.raises(ConfigError, match="save_unknown_dir"):
        folder(save_unknown_dir=False)


def test_battle_screens_are_not_mistaken_for_the_party_screen():
    world = FakeWorld(mode="party")
    frame = Frame(world.screenshot(), "Kr")
    assert party_dot(frame, world.loc) == 8 and screen_name(frame, world.loc) is None
    game = FakeGame()
    for game.mode in ("battle", "cards", "result", "unknown"):
        assert party_dot(Frame(game.screenshot(), "Kr"), game.loc) is None


def test_navigation_config_is_validated(tmp_path):
    cfg = make_config()
    assert (cfg.farm.refill_apple, cfg.farm.max_refills, cfg.farm.runs) == ("none", 0, 1)
    assert cfg.farm.decline_friend_request and cfg.story.skip_cutscenes and cfg.story.max_steps == 200
    for bad in ({"farm": {"refill_apple": "quartz"}}, {"farm": {"runs": -1}}, {"farm": {"runs": True}},
                {"support": {"class_tab": "ruler"}}, {"support": {"mode": "template"}}, {"story": {"max_steps": 0}},
                {"story": {"skip_cutscenes": "no"}}, {"support": {"typo": 1}}):
        with pytest.raises(ConfigError):
            make_config(**bad)
    with pytest.raises(ConfigError, match="template_path"):
        navigate(FakeWorld(), support={"mode": "template", "template_path": str(tmp_path / "missing.png")})
    relative = parse_config({"party": PARTY, "waves": [[ENEMY]], "support": {"template_path": "a.png"}}, tmp_path)
    assert relative.support.template_path == str(tmp_path / "a.png")


# -- party screen ------------------------------------------------------------------------------
YELLOW, CYAN, BLUE = (27, 200, 230), (95, 210, 240), (110, 200, 230)  # HSV


def bgr(hsv):
    return cv2.cvtColor(np.uint8([[hsv]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()


def status_bar(text, icon, background=(100, 60, 80)):
    """The bar of one card at 1920x1080: an icon made of dots, then white text with a black outline."""
    img = np.full((40, 272, 3), bgr(background), np.uint8)
    for a in np.arange(8) * np.pi / 4:
        centre = round(19 + 12 * np.cos(a)), round(20 + 12 * np.sin(a))
        cv2.circle(img, centre, 5, (0, 0, 0), -1)
    for a in np.arange(8) * np.pi / 4:
        centre = round(19 + 12 * np.cos(a)), round(20 + 12 * np.sin(a))
        cv2.circle(img, centre, 3, bgr(icon), -1)
    ink, x = np.zeros((40, 272), np.uint8), 41
    for char in text:
        if char == " ":
            x += 44
        elif char == "/":
            cv2.line(ink, (x + 2, 30), (x + 9, 14), 255, 2)
            x += 18
        elif char == "-":
            ink[22:26, x + 1 : x + 10] = 255
            x += 17
        else:
            glyph = cv2.imread(str(ASSETS / "party_digits" / f"{char}_0.png"), 0)
            columns = np.flatnonzero(glyph.max(axis=0) > 127)
            glyph = cv2.resize(glyph[:, columns[0] : columns[-1] + 1], None, fx=22 / 24, fy=22 / 24)
            ink[11:33, x : x + glyph.shape[1]] = glyph
            x += glyph.shape[1] + 7
    img[cv2.dilate(ink, np.ones((5, 5), np.uint8)) > 127] = 0
    img[ink > 127] = 255
    return img


class PartyWorld(FakeWorld):
    """Adds the status bars, the SUPPORT ribbon and the Back button to the party screen."""

    BARS = [("7/10/1 2", "-/-/-/-/1"), ("10/1/6 1", "-/10/-/-/6"), ("10/10/10 2", "-/-/-/-/-"),
            ("10/9/9 3", "-/2/-/-/3"), ("1/1/5 5", "-/-/-/-/-"), ("1/1/3 1", "10/9/8/7/4")]

    def __init__(self, *args, period=2.0, support=2, **kw):
        super().__init__(*args, **kw)
        self.bars, self.period, self.support, self.clock = list(self.BARS), period, support, None
        self.stuck = False

    def screenshot(self):
        full = super().screenshot()
        if self.mode != "party":
            return full
        view = int(self.clock.t / self.period) % 2 if self.clock else 0
        for slot, texts in enumerate(self.bars):
            r = self.loc.party_status_icon(slot)
            self._put(full, status_bar(texts[view], (YELLOW, CYAN)[view]), r._replace(w=363))
        if self.support is not None:
            ribbon = np.full((37, 165, 3), 250, np.uint8)
            ribbon[8:30, 20:150:4] = ribbon[8:30, 21:150:4] = bgr((178, 200, 200))
            self._put(full, ribbon, self.loc.party_support_ribbon(self.support))
        return full

    def _put(self, full, img, r):
        (x0, y0), (x1, y1) = self.geo.to_screen(Point(r.x, r.y)), self.geo.to_screen(Point(r.x + r.w, r.y + r.h))
        full[y0:y1, x0:x1] = cv2.resize(img, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)

    def tap(self, x, y):
        if self._hit(x, y, self.loc.back):
            assert self.mode == "party", "Back on the support screen leaves the quest"
            self.log.append("back")
            self.mode = "party" if self.stuck else "support"
        else:
            super().tap(x, y)


def party_nav(world, mode="farm", **over):
    nav = navigate(world, mode, **{"party": ["arcueid", "koyan", "koyan", "mash", "arash", "waver"], **over})
    world.clock = nav.ex.clock
    return nav


def test_party_badge_colours():
    crop = lambda icon, background=(0, 0, 80): status_bar("", icon, background)[:, :38]  # noqa: E731
    assert classify_party_badge(crop(YELLOW)) == "skills"
    assert classify_party_badge(crop(CYAN)) == classify_party_badge(crop(BLUE)) == "append"
    # Card art of the other colour behind the icon
    assert classify_party_badge(crop(YELLOW, CYAN)) == "skills" and classify_party_badge(crop(CYAN, YELLOW)) == "append"
    for other in ((0, 0, 80), (0, 0, 250), (60, 200, 200), (4, 200, 200)):
        assert classify_party_badge(crop(other)) == "unknown"
    assert classify_party_badge(np.zeros((0, 0, 3), np.uint8)) == "unknown"


@pytest.mark.parametrize(
    "text,expected",
    [("7/10/1 2", ((7, 10, 1), 2)), ("10/10/10 5", ((10, 10, 10), 5)), ("\u2738 7 / 1 0/ 1  \u271d 2", ((7, 10, 1), 2)),
     ("7|10\\1 2", ((7, 10, 1), 2)), ("7 10/1 2", ((7, 10, 1), 2)), ("lO/1/6 1", ((10, 1, 6), 1)),
     ("7/10/12", ((7, 10, 1), 2)), ("10/10/105", ((10, 10, 10), 5)), ("10/10/10", ((10, 10, 10), None)),
     ("10/10/10 9", ((10, 10, 10), None)), ("11/1/1 2", (None, 2)), ("0/1/1 2", (None, 2)),
     (f"1{UNREADABLE}/1/6 1", (None, 1)), (f"7/10/1{UNREADABLE}", (None, None)), ("-/-/-/-/1", (None, None)),
     ("7/10", (None, None)), ("", (None, None))],
)
def test_skill_bar_text(text, expected):
    assert parse_skill_bar_text(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [("-/-/-/-/1", (0, 1)), ("-/10/-/-/1", (10, 1)), ("-/-/-/-/-", (0, 0)), ("-/10/-/-/6", (10, 6)),
     ("10/9/8/7/4", (9, 4)), ("\u2756 - / 1 0 /\u2014|\u2013/ 6", (10, 6)), ("- 10 - - 6", (10, 6)), ("-/-/-/-1", (0, 1)),
     (f"-/1{UNREADABLE}/-/-/1", None), ("-/11/-/-/1", None), ("-//-/-/1", None), ("-/-/-/1", None),
     ("7/10/1 2", None), ("", None)],
)
def test_append_bar_text(text, expected):
    assert parse_append_bar_text(text) == expected


REAL_PARTY = [((7, 10, 1), 2), ((10, 1, 6), 1), ((10, 10, 10), 2), ((10, 9, 9), 3), ((1, 1, 5), 5), ((1, 1, 3), 1)]


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1600)])
def test_party_levels_on_a_real_screenshot(size):
    img = np.zeros((1080, 1920, 3), np.uint8)
    for name, y in (("ribbon", 272), ("status", 606)):
        crop = sample_picture(f"party_{name}_16x9.png")
        img[y : y + crop.shape[0]] = crop
    geo = Geometry(*size)
    full = np.zeros((size[1], size[0], 3), np.uint8)
    full[geo.offset_y : geo.offset_y + geo.area_h] = cv2.resize(img, (geo.area_w, geo.area_h), interpolation=cv2.INTER_AREA)
    frame = Frame(full, "Kr")
    reads = read_party_from_frames([frame], Locations(geo))
    assert [(r.skill_levels, r.np_level) for r in reads] == REAL_PARTY
    assert all(r.append2 is None and r.append5 is None for r in reads)  # the other view was not on screen
    assert party_support_slot(frame, Locations(geo)) == 2


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
def test_both_party_views_are_merged(size):
    world = PartyWorld(size, mode="party")
    world.clock = Clock()
    frames = []
    for world.clock.t in (0.5, 2.7):
        frames.append(Frame(world.screenshot(), "Kr"))
    levels = [(0, 1), (10, 6), (0, 0), (2, 3), (0, 0), (9, 4)]
    expected = [PartySlotRead(i, *skills, *append) for i, (skills, append) in enumerate(zip(REAL_PARTY, levels))]
    assert read_party_from_frames(frames, world.loc) == expected
    assert read_party_from_frames(frames[::-1], world.loc) == expected
    assert party_support_slot(frames[0], world.loc) == 2

    world.bars[0], world.clock.t = ("7/10/1 3", ""), 0.5  # contradicts the first frame
    reads = read_party_from_frames([*frames, Frame(world.screenshot(), "Kr")], world.loc)
    assert reads[0] == PartySlotRead(0, (7, 10, 1), None, 0, 1) and reads[1:] == expected[1:]
    blank = Frame(FakeWorld(size, mode="party").screenshot(), "Kr")
    assert read_party_from_frames([blank], world.loc) == [PartySlotRead(i) for i in range(6)]
    assert party_support_slot(blank, world.loc) is None
    custom = read_party_from_frames(frames[:1], world.loc, reader=lambda crop: "1/2/3 4")
    assert custom == [PartySlotRead(i, (1, 2, 3), 4) for i in range(6)]


@pytest.mark.parametrize(
    "party,support,tab",
    [(["arcueid", "koyan", "koyan", "mash", "arash", "waver"], 2, "assassin"),
     (["castoria", "Space Ishtar", "castoria"], 2, "caster"),  # her NP is Arts unless the player picks another
     (["Emiya", "castoria", "castoria"], None, "caster"),
     (["cu_chulainn", "skadi", "skadi"], None, "caster"),
     (["skadi", "summer skadi", "Jack the Ripper"], 1, "caster"),
     (["arash", "Lancelot", "castoria"], None, "caster"),  # Arash is not the main damage dealer
     (["chen gong", "arcueid"], None, "caster"),  # he sacrifices others and stays, so his Arts NP counts
     (["arash", "chen gong", "arcueid"], None, "caster"), (["arash", "arcueid", "chen gong"], None, "assassin"),
     (["koyan", "oberon", "Lancelot"], None, "caster"),  # neither are they, although their NPs do damage
     (["waver", "merlin", "mash", "heracles"], None, "assassin"),  # from the back line if need be
     (["arcueid", "Lancelot"], 0, "caster"), (["koyan", "waver"], None, "assassin"),
     (["castoria", "waver", "arcueid"], 2, "all"), (["nobody we know"], None, "all"), ([], None, "all")],
)
def test_support_class_follows_the_main_damage_dealer(party, support, tab):
    assert choose_best_support_class(party, support) == tab
    assert tab in SUPPORT_TABS


def test_support_class_follows_the_configured_np_type():
    cfg = make_config(party=["Space Ishtar"], choice_skills={"Space Ishtar": {"s2": 2}})
    assert choose_best_support_class(cfg.party, None, resolve_choices(cfg)) == "assassin"


@pytest.mark.parametrize("size", [(1280, 720), (2400, 1080)])
def test_backtrack_picks_the_support_that_suits_the_party(size, tmp_path):
    world = PartyWorld(size, lists=[(4, 5)])
    nav = party_nav(world, support={"auto_backtrack": True}, farm={"runs": 2}, save_frames=tmp_path)
    before, seen = nav.cfg, []
    enter = nav._enter
    nav._enter = lambda name, frame: seen.append(name) or enter(name, frame)
    assert nav.run().outcome == "done"
    # The second battle starts straight from the support screen, and there is no second look at the party.
    assert world.log == ["all:4", "back", "assassin:4", "battle", "repeat", "assassin:4", "battle", "close"]
    assert list(dict.fromkeys(seen))[:3] == ["support", "party", "battle"] and world.log.count("back") == 1
    # The levels of the temporary support in slot 3 are not used.
    assert (nav.cfg.np_levels, nav.cfg.append2, nav.cfg.append5) == (
        [2, 1, 1, 3, 5, 1], [0, 10, 0, 2, 0, 9], [1, 6, 0, 3, 0, 4])
    assert (before.np_levels, before.append2, before.support.class_tab) == ([1] * 6, [], "all")
    assert (tmp_path / "nav_002_party2.png").exists()


@pytest.mark.parametrize("names,tab", [
    (("saber",), "saber"), (("archer",), "archer"), (("lancer",), "lancer"), (("rider",), "rider"),
    (("caster",), "caster"), (("assassin", "Assassin"), "assassin"), (("berserker",), "berserker"),
    (("ruler", "avenger", "moon_cancer", "moonCancer", "alter_ego", "alterEgo", "foreigner", "pretender", "beast",
      "shielder"), "extra"),
    (("", "??", None, 7), None),
])
def test_support_tab_of_every_class(names, tab):
    assert {support_tab(name) for name in names} == {tab}
    assert tab is None or tab in SUPPORT_TABS


class Recommender(StubClient):
    """A bridge that always recommends the same support. Battles use the fallback."""

    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    def recommend_support(self, my_servants, candidates=None, use_lookahead=True, timeout=15.0, quest_waves=None):
        json.dumps([my_servants, quest_waves])
        self.quest_waves = quest_waves
        self.asked.append((my_servants, use_lookahead))
        return self.answer


def recommended(class_name, **over):
    return {"recommended": {"name": "Somebody", "class_name": class_name, "three_turn_rate": 1.0, "avg_turns": 3.0, **over}}


@pytest.mark.parametrize("answer,tab", [
    (recommended("pretender"), "extra"), (recommended("moonCancer"), "extra"), (recommended("caster"), "caster"),
    (recommended("ruler", avg_turns=None, three_turn_rate=None), "extra"),
])
def test_backtrack_follows_the_bridge(answer, tab):
    world, client = PartyWorld(), Recommender(answer)
    assert party_nav(world, support={"auto_backtrack": True}, farm={"runs": 2}, client=client).run().outcome == "done"
    assert world.log == ["all:0", "back", f"{tab}:0", "battle", "repeat", f"{tab}:0", "battle", "close"]
    assert len(client.asked) == 1 and client.asked[0][1] is True


def test_backtrack_logs_the_recommendation(caplog):
    client = Recommender(recommended("pretender", name="Oberon", three_turn_rate=0.5, avg_turns=3.5))
    with caplog.at_level("INFO", "harness"):
        party_nav(PartyWorld(), support={"auto_backtrack": True}, client=client).run()
    line = next(m for m in caplog.messages if m.startswith("Recommended support"))
    assert all(part in line for part in ("Oberon", "pretender", "50%", "3.5", "extra"))


def test_bridge_is_asked_about_the_own_servants():
    world, client = PartyWorld(), Recommender(recommended("assassin"))
    world.bars[1], world.bars[4] = ("", "-/10/-/-/6"), ("1/1/5 5", "")  # one view each cannot be read
    party_nav(world, support={"auto_backtrack": True}, client=client, np_levels=[1, 4, 1, 1, 1, 1], append5=[7] * 6,
              ces=["kaleidoscope_mlb", "", "black_grail", "", "", ""]).run()
    assert client.asked[0][0] == [  # not the support in slot 3
        {"name": "arcueid", "np_level": 2, "append2": 0, "append5": 1, "skill_levels": [7, 10, 1],
         "ce": "kaleidoscope_mlb"},
        {"name": "koyan", "np_level": 4, "append2": 10, "append5": 6},  # no skill levels, so the server uses its default
        {"name": "mash", "np_level": 3, "append2": 2, "append5": 3, "skill_levels": [10, 9, 9]},
        {"name": "arash", "np_level": 5, "append5": 7, "skill_levels": [1, 1, 5]},
        {"name": "waver", "np_level": 1, "append2": 9, "append5": 4, "skill_levels": [1, 1, 3]},
    ]


def test_recommendation_request_has_skill_levels_and_quest_waves(http_server):
    """What arrives at the server, and that the real server understands it."""
    from sheba.deck_builder import _support_member, _support_waves

    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            bodies.append((self.path, body))
            data = json.dumps(recommended("assassin")).encode() if "recommend" in self.path else b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    url, world = http_server(Handler), PartyWorld()
    world.bars[1] = ("", "-/10/-/-/6")
    waves = [[ENEMY, {**ENEMY, "np_aoe": True}], [{"name": "Boss", "class_name": "lancer", "max_hp": 60000, "charge_max": 4}]]
    nav = party_nav(world, support={"auto_backtrack": True}, client=BridgeClient(BridgeConfig(url=url)), waves=waves)
    assert nav.run().outcome == "done"
    body, = (body for path, body in bodies if path == "/v1/recommend-support")
    assert [s.get("skill_levels") for s in body["my_servants"]] == [[7, 10, 1], None, [10, 9, 9], [1, 1, 5], [1, 1, 3]]
    assert "skill_levels" not in body["my_servants"][1]
    enemy = {**ENEMY, "charge_max": 3, "np_aoe": False}
    assert body["quest_waves"] == [[enemy, {**enemy, "np_aoe": True}],
                                   [{"name": "Boss", "class_name": "lancer", "max_hp": 60000, "charge_max": 4,
                                     "break_bars": [], "np_aoe": False}]]
    warnings = []
    parsed = _support_waves(body["quest_waves"], warnings)
    assert [[e.max_hp for e in w] for w in parsed] == [[218960, 218960], [60000]] and not warnings
    assert parsed[0][0].break_bars == (177905,)
    assert _support_member(body["my_servants"][0], "x")[0].skill_levels == (7, 10, 1)
    BridgeClient(BridgeConfig(url=url)).recommend_support(["mash"], quest_waves=wave_specs([]) or None)
    assert "quest_waves" not in bodies[-1][1]  # nothing configured: the server's default quest


# The support is in slot 3, where the configured party has "koyan".
OBERON = recommended("pretender", name="Oberon")


def rename_nav(world, answer, client=None, support=None, **over):
    support = {"auto_backtrack": True, "update_runtime_support_name": True, **(support or {})}
    return party_nav(world, support=support, client=client or Recommender(answer), **over)


def test_runtime_support_name_follows_the_recommendation(tmp_path, caplog):
    client = Recommender(OBERON)
    nav = rename_nav(PartyWorld(), OBERON, client, farm={"runs": 2}, np_levels=[1, 1, 4, 1, 1, 1])
    before, at_pick = nav.cfg, []
    select = nav._select_support
    nav._select_support = lambda: at_pick.append(nav.cfg.party[2]) or select()
    with caplog.at_level("INFO", "harness"):
        assert nav.run().outcome == "done"
    assert nav.cfg.party == ["arcueid", "koyan", "Oberon", "mash", "arash", "waver"]
    assert at_pick == ["koyan", "Oberon"]  # renamed after the pick, and kept for the next battle
    assert before.party[2] == "koyan" and nav.cfg.np_levels[2] == 4
    assert client.requests and all(r["party"][2]["name"] == "Oberon" for r in client.requests)
    warning, = (m for m in caplog.messages if m.startswith("The recommended support is"))
    assert "Oberon" in warning and "koyan" in warning and "slot 3" in warning


@pytest.mark.parametrize("mode", ["first", "template"])
def test_runtime_support_name_is_kept_by_default(mode, tmp_path, caplog):
    assert not make_config().support.update_runtime_support_name
    world, client = PartyWorld(lists=[(0, 1, 2)]), Recommender(OBERON)
    image = support_image(world, 1, tmp_path / "s.png") if mode == "template" else ""
    nav = party_nav(world, support={"auto_backtrack": True, "mode": mode, "template_path": image}, client=client)
    assert nav.run().outcome == "done" and nav.cfg.party[2] == "koyan"
    assert any(m.startswith("The recommended support is Oberon") and "update_runtime_support_name" in m
               for m in caplog.messages)
    assert client.requests and all(r["party"][2]["name"] == "koyan" for r in client.requests)


def test_runtime_support_name_with_a_template(tmp_path):
    for picture, name, outcome in ((1, "Oberon", "done"), (3, "koyan", "support_not_found")):
        world = PartyWorld(lists=[(0, 1, 2)])
        image = support_image(world, picture, tmp_path / f"{picture}.png")
        nav = rename_nav(world, OBERON, support={"mode": "template", "template_path": image, "max_refreshes": 0})
        assert nav.run().outcome == outcome and nav.cfg.party[2] == name


def test_runtime_support_name_when_the_first_pick_stays():
    world = PartyWorld()
    nav = rename_nav(world, OBERON, support={"class_tab": "extra"})
    assert nav.run().outcome == "done" and world.log == ["extra:0", "battle", "close"]
    assert nav.cfg.party[2] == "Oberon"


@pytest.mark.parametrize("answer,warning", [
    (recommended("assassin", name="Koyanskaya of Light"), None),  # the same servant as "koyan"
    (recommended("caster"), "not a known servant"), (recommended("caster", name=None), "not a known servant"),
    (None, "No usable recommendation"),
])
def test_runtime_support_name_is_kept_without_a_different_servant(answer, warning, caplog):
    nav = rename_nav(PartyWorld(), answer)
    assert nav.run().outcome == "done" and nav.cfg.party[2] == "koyan"
    assert not any(m.startswith("The recommended support is") for m in caplog.messages)
    assert warning is None or any(warning in m for m in caplog.messages)


def test_runtime_support_name_with_choice_skills_and_a_short_party():
    skills = {"Emiya": {"s3": 1}, "Space Ishtar": {"s2": 2}}
    nav = rename_nav(PartyWorld(), OBERON, party=["Space Ishtar", "waver", "Emiya"], choice_skills=skills)
    assert nav.run().outcome == "done" and nav.cfg.party == ["Space Ishtar", "waver", "Oberon"]
    assert nav.cfg.choice_skills == {"Space Ishtar": {"s2": 2}}  # Emiya left the party, and his choice with him
    nav = rename_nav(PartyWorld(), OBERON, party=["arcueid", "waver"])  # the support's slot is not configured
    assert nav.run().outcome == "done" and nav.cfg.party == ["arcueid", "waver"]


@pytest.mark.parametrize("answer", [None, {}, {"recommended": None}, {"recommended": {"name": "x"}}, recommended("??")])
def test_backtrack_without_a_recommendation_uses_the_np_type(answer):
    world, client = PartyWorld(), Recommender(answer)
    assert party_nav(world, support={"auto_backtrack": True}, client=client).run().outcome == "done"
    assert len(client.asked) == 1 and world.log == ["all:0", "back", "assassin:0", "battle", "close"]


def test_bridge_is_not_asked_when_switched_off_or_the_support_is_unknown():
    for slot, over in ((2, {"use_bridge_recommend": False}), (None, {})):
        world, client = PartyWorld(support=slot), Recommender(recommended("rider"))
        party_nav(world, support={"auto_backtrack": True, **over}, client=client).run()
        assert not client.asked and "assassin:0" in world.log


def test_backtrack_makes_its_own_client_and_survives_a_dead_bridge():
    world = PartyWorld()
    nav = party_nav(world, support={"auto_backtrack": True}, bridge={"url": "http://127.0.0.1:1", "timeout_s": 0.3})
    assert isinstance(nav.client, BridgeClient) and nav.run().outcome == "done"
    assert world.log == ["all:0", "back", "assassin:0", "battle", "close"]


def test_backtrack_stays_when_the_first_pick_already_fits():
    world = PartyWorld()
    nav = party_nav(world, support={"auto_backtrack": True, "class_tab": "assassin"})
    assert nav.run().outcome == "done" and world.log == ["assassin:0", "battle", "close"]
    assert nav.cfg.np_levels == [2, 1, 2, 3, 5, 1]  # this support stays, so its level counts
    world = PartyWorld()  # nobody does damage: the configured class is kept
    party_nav(world, party=["waver", "mash"], support={"auto_backtrack": True, "class_tab": "saber"}).run()
    assert world.log == ["saber:0", "battle", "close"]


def test_backtrack_with_a_template_or_an_empty_class(tmp_path):
    world = PartyWorld(lists=[(0, 1, 2)])
    support = {"mode": "template", "template_path": support_image(world, 1, tmp_path / "s.png"),
               "class_tab": "assassin", "auto_backtrack": True}
    assert party_nav(world, support=support).run().outcome == "done"
    assert world.log == ["assassin:0", "back", "assassin:1", "battle", "close"]
    world = PartyWorld(lists=[()])
    assert party_nav(world, support={"auto_backtrack": True, "max_refreshes": 1}).run().outcome == "support_not_found"
    assert world.log == ["refresh"]


def test_backtrack_never_starts_the_quest_with_the_wrong_support():
    world = PartyWorld()
    world.stuck = True
    with pytest.raises(ScreenLost, match="go back"):
        party_nav(world, support={"auto_backtrack": True}).run()
    assert world.log == ["all:0"] + ["back"] * 3 and world.mode == "party"
    world = PartyWorld(support=None)  # whose levels are the temporary support's is not known
    nav = party_nav(world, support={"auto_backtrack": True})
    assert nav.run().outcome == "done" and "back" in world.log and nav.cfg.np_levels == [1] * 6


def test_backtrack_is_for_farming_and_off_by_default():
    assert not make_config().support.auto_backtrack and not make_config().read_party_on_confirm
    for mode, over in (("farm", {}), ("story", {"support": {"auto_backtrack": True}})):
        world = PartyWorld(mode="menu", ap=1, after=[])
        nav = party_nav(world, mode, farm={"runs": 1}, **over)
        nav.run()
        # In the story the party is never looked at in advance, but its levels are read before the battle
        assert world.log[:2] == ["all:0", "battle"] and nav.cfg.np_levels == ([1] * 6 if mode == "farm" else [2, 1, 2, 3, 5, 1])


@pytest.mark.parametrize("multiplier", [1.0, 0.5, 2.0])  # does not change the rhythm of the bars
@pytest.mark.parametrize("period", [2.0, 1.1])  # at 1.1 both of the first two looks find the same view
def test_party_levels_are_read_before_the_quest_starts(period, multiplier):
    world = PartyWorld(period=period)
    nav = party_nav(world, read_party_on_confirm=True, party=PARTY[:5], append5=[7] * 5,
                    delays={**NO_DELAY, "poll": 0.01, "multiplier": multiplier})
    world.bars[1] = ("10/1/6 1", "")  # unreadable, so the configured values stay
    assert nav.run().outcome == "done" and world.log == ["all:0", "battle", "close"]
    assert (nav.cfg.np_levels[:5], nav.cfg.append2, nav.cfg.append5) == ([2, 1, 2, 3, 5], [0, 0, 0, 2, 0], [1, 7, 0, 3, 0])
    assert nav.cfg.skill_levels == [[7, 10, 1], [10, 1, 6], [10, 10, 10], [10, 9, 9], [1, 1, 5]]


def test_in_the_story_levels_that_cannot_be_read_are_those_of_the_roster(tmp_path):
    """A new account has level 10 nowhere."""
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps({"version": 1, "servants": [
        {"name": str(name), "np_level": 4, "skill_levels": [1, 2, 1]} for name in PARTY[:3]]}), encoding="utf-8")
    for mode, skills in (("story", [[7, 10, 1], [1, 2, 1], [10, 10, 10]]), ("farm", [[7, 10, 1], [10, 10, 10], [10, 10, 10]])):
        world = PartyWorld(mode="menu", ap=1, after=[])
        world.bars[1] = world.bars[2] = ("", "")  # the third one is the support
        nav = party_nav(world, mode, farm={"runs": 1}, read_party_on_confirm=True, party=PARTY)
        nav.roster = roster
        nav.run()
        assert nav.cfg.skill_levels[:3] == skills and nav.cfg.np_levels[:3] == [2, 4 if mode == "story" else 1, 1]


def test_backtrack_and_reading_together_get_the_real_supports_levels():
    world = PartyWorld()
    nav = party_nav(world, support={"auto_backtrack": True}, read_party_on_confirm=True)
    tap = world.tap

    def swap(x, y):
        tap(x, y)
        if world.log[-1:] == ["assassin:0"]:
            world.bars[2] = ("10/10/10 5", "-/10/-/-/10")

    world.tap = swap
    assert nav.run().outcome == "done"
    assert (nav.cfg.np_levels[2], nav.cfg.append2[2], nav.cfg.append5[2]) == (5, 10, 10)


@pytest.mark.parametrize("bad", [{"support": {"auto_backtrack": 1}}, {"support": {"use_bridge_recommend": 1}},
                                 {"support": {"update_runtime_support_name": "yes"}}, {"read_party_on_confirm": "yes"},
                                 {"party_read": {"interval_s": 0}}, {"party_read": {"max_frames": 1}},
                                 {"party_read": {"typo": 1}}])
def test_party_reading_config_is_validated(bad):
    with pytest.raises(ConfigError):
        make_config(**bad)


def test_every_wait_can_be_made_longer_or_shorter():
    waits = []
    ex = Executor(None, make_config(delays={"multiplier": 1.5}), waits.append)
    ex.sleep(2)
    ex.sleep_exactly(2)
    assert waits == [3, 2] and make_config().delays.stretch(waits.append) == waits.append
    ex = Executor(FakeGame(), make_config(delays={"before_cards": 4, "poll": 0.01, "multiplier": 0.5}), waits.append)
    ex.frame()
    ex.open_cards()
    assert waits[-1] == 2


@pytest.mark.parametrize("bad", [{"poll": -1}, {"before_turn": "1"}, {"before_cards": True}, {"navigation": 31},
                                 {"multiplier": 0}, {"multiplier": 2.1}, {"typo": 1}])
def test_delays_are_validated(bad):
    with pytest.raises(ConfigError):
        make_config(delays=bad)


def test_reading_the_party_updates_the_roster(tmp_path):
    path = tmp_path / "sub" / "roster.json"
    nav = party_nav(PartyWorld(), read_party_on_confirm=True, roster_path=str(path),
                    ces=["black_grail", "", "kaleidoscope", "", "", ""])
    assert nav.run().outcome == "done"
    saved = json.loads(path.read_text(encoding="utf-8"))
    levels = {s["name"]: (s["skill_levels"], s["np_level"], s["append2"], s["append5"]) for s in saved["servants"]}
    # "koyan" stands in slots 2 and 3, and the one in slot 3 is the support
    assert len(levels) == 5 and levels["Koyanskaya of Light"] == ([10, 1, 6], 1, 10, 6)
    assert levels["Archetype: EARTH"] == ([7, 10, 1], 2, 0, 1) and saved["ces"] == ["black_grail"]


def test_backtracking_updates_the_roster_without_the_temporary_support(tmp_path):
    path = tmp_path / "roster.json"
    nav = party_nav(PartyWorld(), support={"auto_backtrack": True}, roster_path=str(path))
    assert nav.run().outcome == "done"
    saved = {s["name"]: s for s in json.loads(path.read_text(encoding="utf-8"))["servants"]}
    assert len(saved) == 5 and saved["Koyanskaya of Light"]["np_level"] == 1


def test_roster_problems_do_not_stop_the_farm(tmp_path, caplog):
    damaged = tmp_path / "roster.json"
    damaged.write_text("{", encoding="utf-8")
    for path in (damaged, tmp_path):  # the second one is a folder
        nav = party_nav(PartyWorld(), read_party_on_confirm=True, roster_path=str(path))
        assert nav.run().outcome == "done" and nav.cfg.np_levels[0] == 2
    assert caplog.text.count("Could not update the roster") == 2
    assert damaged.read_text(encoding="utf-8") == "{" and list(tmp_path.iterdir()) == [damaged]

    # Without the ribbon the friend's servant could be anywhere
    path = tmp_path / "new.json"
    party_nav(PartyWorld(support=None), read_party_on_confirm=True, roster_path=str(path)).run()
    assert not path.exists() and "not updating the roster" in caplog.text


def test_roster_path_is_off_by_default_and_relative_to_the_config(tmp_path):
    def path(**over):
        return parse_config({"party": PARTY, "waves": [[ENEMY]], **over}, tmp_path).roster_path

    assert path() == path(roster_path="") == "" and path(roster_path="r.json") == str(tmp_path / "r.json")
    with pytest.raises(ConfigError, match="roster_path"):
        path(roster_path=True)


# -- freeform control --------------------------------------------------------------------------
class InputLog:
    def __init__(self, size=(1920, 1080)):
        self.size, self.calls = size, []

    def screenshot(self):
        return np.zeros((self.size[1], self.size[0], 3), np.uint8)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *args: self.calls.append((name, *args))


@pytest.fixture
def remote(tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"party": PARTY, "waves": [[ENEMY]], "bridge": {"enabled": False}}), encoding="utf-8")

    def run(dev, *args):
        monkeypatch.setattr("harness.__main__.open_device", lambda *a: dev)
        return main(["--config", str(cfg), *args])

    return run


@pytest.mark.parametrize(
    "size,args,call",
    [
        ((1920, 1080), ("tap", "960", "540"), ("tap", 960, 540)),
        ((1920, 1080), ("tap", "500", "500", "--norm"), ("tap", 960, 540)),
        ((2400, 1080), ("tap", "250", "100.5", "--norm"), ("tap", 600, 109)),
        ((1280, 720), ("tap", "1000", "1000", "--norm"), ("tap", 1279, 719)),
        ((1080, 1920), ("tap", "500", "250", "--norm"), ("tap", 540, 480)),
        ((1920, 1080), ("swipe", "500", "800", "500", "200", "--norm"), ("swipe", 960, 864, 960, 216, 300)),
        ((1920, 1080), ("swipe", "10", "20", "30", "40", "--ms", "750"), ("swipe", 10, 20, 30, 40, 750)),
        ((1920, 1080), ("back",), ("back",)),
    ],
)
def test_freeform_input(remote, size, args, call):
    dev = InputLog(size)
    assert remote(dev, *args) == 0
    assert dev.calls == [call]


@pytest.mark.parametrize("args", [("tap", "1001", "5", "--norm"), ("tap", "1920", "5"),
                                  ("swipe", "5", "5", "5", "1500", "--norm")])
def test_input_outside_the_screen_is_refused(remote, args, capsys):
    dev = InputLog()
    assert remote(dev, *args) == 2 and not dev.calls
    assert "Error" in capsys.readouterr().err


def test_adb_input_commands(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(device.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, b"", b""))
    dev = AdbDevice("PHONE", str(touch(tmp_path / "adb.exe")))
    dev.swipe(1, 2, 3, 4)
    dev.back()
    dev.keyevent(3)
    assert [c[3:] for c in calls] == [["shell", "input", "swipe", "1", "2", "3", "4", "300"],
                                      ["shell", "input", "keyevent", "4"], ["shell", "input", "keyevent", "3"]]
    with pytest.raises(ValueError):
        dev.swipe(1, 2, 3, 4, 60_000)
    still = ImageDevice(save_png(tmp_path / "s.png", np.zeros((72, 128, 3), np.uint8)))
    for act in (lambda: still.swipe(1, 2, 3, 4), still.back, lambda: still.keyevent(4)):
        with pytest.raises(DeviceError):
            act()


def test_screen_command_draws_the_grid_and_names_the_screen(cli, tmp_path, capsys):
    shot = save_png(tmp_path / "s.png", FakeWorld(mode="menu").screenshot())
    assert cli("screen", str(tmp_path / "grid.png"), "--screenshot", shot) == 0
    assert "1280x720, screen: menu" in capsys.readouterr().out
    assert (cv2.imread(str(tmp_path / "grid.png")) != cv2.imread(shot)).any()
    portrait = save_png(tmp_path / "p.png", np.zeros((1280, 720, 3), np.uint8))
    assert cli("screen", str(tmp_path / "p2.png"), "--no-grid", "--screenshot", portrait) == 0
    assert "portrait" in capsys.readouterr().out


def test_farm_and_story_commands(remote, monkeypatch, capsys):
    world = FakeWorld()
    assert remote(world, "farm", "--runs", "3") == 0 and world.taps == 0  # no --execute
    assert "screen" in capsys.readouterr().out.lower()
    clock = Clock()
    monkeypatch.setattr("harness.__main__.Executor", lambda dev, cfg: Executor(dev, cfg, clock.sleep, clock))
    assert remote(world, "farm", "--runs", "2", "--execute") == 0
    assert world.log.count("battle") == 2
    world = FakeWorld(mode="menu", ap=0)
    assert remote(world, "farm", "--runs", "1", "--execute") == 1  # stopped early
    assert "AP" in capsys.readouterr().out
    world = FakeWorld(mode="menu", scenes=["quest"], ap=1, after=[])
    assert remote(world, "story", "--execute", "--no-skip") == 0
    assert world.log[0] == "read"


# -- battle trace ------------------------------------------------------------------------------
TRACE_PARTY = ["arcueid", "koyan", "koyan", "mash", "arash", "waver"]
TRACE_WAVES = [[{"name": f"Wolf {i}", "class_name": "lancer", "max_hp": 14515} for i in "CBA"]] * 3
TRACE_HAND = Hand([HandCard(0, "B", 1), HandCard(1, "A", 0), HandCard(2, "Q", 0, 1), HandCard(3, None, 2, stunned=True),
                   HandCard(4, None, None)], [True, False, False])
TRACE_CHAIN = CardChain((CardPick("np", 0), CardPick("card", 0), CardPick("card", 1)))


def trace_state():
    state = BattleState(make_config(party=TRACE_PARTY, waves=TRACE_WAVES))
    state.turn, state.wave, state.stars = 1, 0, 0
    state.enemy_hp, state.np = [13364, 12575, 12948], {0: 0.0, 1: 0.0, 2: 10.0}
    return state


@pytest.mark.parametrize("total, read, sent", [
    (12, {}, [30, 30, 20, 20, 20]), (None, {}, [0] * 5), (99, {}, [100] * 5),
    (12, {0: 80, 3: 0}, [80, 0, 0, 0, 0]),  # what the cards show counts more
])
def test_stars_are_on_the_cards_as_in_training(total, read, sent):
    """The simulator deals them before the model acts, so it has never seen any in the engine's own counter."""
    state = trace_state()
    state.stars = total
    hand = Hand([HandCard(i, "B", 0, crit_pct=read.get(i)) for i in range(5)], [False] * 3)
    request = state.request(hand)
    assert request["stars"] == 0 and [c["crit_pct"] for c in request["hand"]] == sent
    env = build_env_from_state_dict(_normalize_request(json.loads(json.dumps(request)))[0])
    assert env.eng.stars == 0 and [c.stars * 10 for c in env.eng.hand] == sent
    assert state.request()["stars"] == (total or 0)  # without the hand there is no other place for them


@pytest.fixture
def trace():
    """Runs `send` with the harness log going to a string, and returns its lines."""
    def run(send, level="normal", json_log=False):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), logging_fmt.output(level, json_log):
            send()
        return stream.getvalue().splitlines()

    return run


def play_trace_turn(state):
    lookahead, skills = {"latency_ms": 43.4, "lookahead_used": True}, [ServantSkill(0, 1, None), ServantSkill(1, 0, 0)]
    logging_fmt.emit("screen", logging.DEBUG, name="battle", step=1)
    logging_fmt.emit_turn(state)
    logging_fmt.emit_hand(state, "peek", TRACE_HAND)
    logging_fmt.emit_plan(state, "skills", skills, lookahead)
    for action in skills:
        logging_fmt.emit_action(state, action)
    logging_fmt.emit_plan(state, "cards", [TRACE_CHAIN], lookahead, TRACE_HAND)
    logging_fmt.emit_action(state, TRACE_CHAIN, TRACE_HAND)
    logging_fmt.emit("battle_end", battle=None, outcome="won", turns=3, fallback_turns=0)


def test_log_level_config():
    assert make_config().log_level == "normal"
    for level in ("quiet", "normal", "verbose"):
        assert make_config(log_level=level).log_level == level
    for bad in ("loud", "QUIET", "", None, 1, ["quiet"]):
        with pytest.raises(ConfigError, match="log_level"):
            make_config(log_level=bad)


@pytest.mark.parametrize("action,text,short", [
    (ServantSkill(0, 1, None), "arcueid S2", "arcueid S2"),
    (ServantSkill(1, 0, 0), "koyan S1 -> arcueid", "koyan S1(arcueid)"),
    (MasterSkill(0, None), "Master S1", "Master S1"),
    (MasterSkill(1, 0), "Master S2 -> arcueid", "Master S2(arcueid)"),
    (OrderChange(0, 2), "OrderChange: arcueid <-> waver", "arcueid<->waver"),
    (SetTarget(1), "Target: Wolf B", "Target: Wolf B"),
    (TRACE_CHAIN, "★arcueid NP -> koyan B -> arcueid A", "★NP(arcueid), C1, C2"),
    (CardChain((CardPick("card", 3), CardPick("card", 4), CardPick("card", 2))),
     "koyan ? -> ? ? -> arcueid Q", "C4, C5, C3"),
])
def test_action_text(action, text, short):
    described, = logging_fmt.describe([action], trace_state(), TRACE_HAND)
    assert described["text"] == text and logging_fmt.action_short(described) == short


def test_actions_after_an_order_change_name_the_new_servant():
    state = trace_state()
    plan = [ServantSkill(1, 0, 0), OrderChange(1, 2), ServantSkill(1, 2, 1), OrderChange(1, 2)]
    assert [a["text"] for a in logging_fmt.describe(plan, state)] == [
        "koyan S1 -> arcueid", "OrderChange: koyan <-> waver", "waver S3 -> waver", "OrderChange: waver <-> koyan"]
    assert state.field == [0, 1, 2] and state.queue == [3, 4, 5]


def test_impossible_actions_can_still_be_described():
    """A plan is logged before its actions are checked against the board."""
    state = trace_state()
    state.field[1], state.queue = None, []
    plan = [ServantSkill(1, 0, 1), OrderChange(0, 2), MasterSkill(0, 1)]
    assert [a["text"] for a in logging_fmt.describe(plan, state)] == [
        "? S1 -> ?", "OrderChange: arcueid <-> ?", "Master S1 -> ?"]


def test_quiet_trace(trace):
    assert trace(lambda: play_trace_turn(trace_state()), "quiet") == [
        "[T1 W1/3] arcueid S2, koyan S1(arcueid) -> ★NP(arcueid), C1, C2 (lookahead 87ms)",
        "[END] Battle finished in 3T",
    ]


def test_normal_trace(trace):
    assert trace(lambda: play_trace_turn(trace_state())) == [
        "[Turn 1 | Wave 1/3] Enemies: 13,364 / 12,575 / 12,948 | NP: 0% / 0% / 10% | Stars: 0",
        "  Skills: arcueid S2, koyan S1 -> arcueid [Lookahead 43ms]",
        "  Cards: ★arcueid NP -> koyan B -> arcueid A [Lookahead 43ms]",
        "[END] Battle finished in 3T",
    ]


def test_unread_and_missing_values_in_the_header(trace):
    state = trace_state()
    state.stars, state.np, state.field[2] = None, {0: 105.0}, None
    state.enemy_hp[0], state.enemy_alive[1] = None, False
    assert trace(lambda: logging_fmt.emit_turn(state)) == [
        "[Turn 1 | Wave 1/3] Enemies: ? / down / 12,948 | NP: 105% / ? / - | Stars: ?"]


def test_verbose_trace(trace):
    state = trace_state()
    state.reads, state.cooldowns[0], state.hp[0] = {"party_np2": 10, "stars0": None}, [0, 7, 3], 15175
    state.buffs_cast(ServantSkill(0, 1, None))
    lines = trace(lambda: play_trace_turn(state), "verbose")
    assert all(re.match(r"\d\d:\d\d:\d\d ", line) for line in lines)
    text = "\n".join(line[9:] for line in lines)
    for part in ("Screen: battle", "[Turn 1 | Wave 1/3]", "arcueid HP 15,175 CD 0/7/3", "Master CD 0/0/0",
                 "OCR: party_np2=10, stars0=?", "Buffs of arcueid: ", "[Lookahead 43ms]", "> koyan S1 -> arcueid",
                 "Hand (peek): C1 koyan B | C2 arcueid A | C3 arcueid Q weak | C4 koyan stunned | C5 ? ? | "
                 "NP ready: arcueid", "[END] Battle finished in 3T"):
        assert part in text


def test_policy_and_fallback_tags(trace):
    state = trace_state()

    def turn(**source):
        logging_fmt.emit_turn(state)
        logging_fmt.emit_plan(state, "cards", [TRACE_CHAIN], hand=TRACE_HAND, **source)
        logging_fmt.emit_action(state, TRACE_CHAIN, TRACE_HAND)

    for source, normal, quiet in (({"response": {"latency_ms": 6.2}}, "[Policy 6ms]", "(policy 6ms)"),
                                  ({}, "[Policy]", "(policy)"),
                                  ({"fallback": "timeout"}, "[Fallback: timeout]", "(fallback)")):
        assert trace(lambda: turn(**source))[1].endswith("arcueid A " + normal)
        assert trace(lambda: turn(**source), "quiet") == [f"[T1 W1/3] ★NP(arcueid), C1, C2 {quiet}"]
    assert trace(lambda: logging_fmt.emit_plan(state, "skills", [], fallback="timeout")) == [
        "  Skills: no more this turn [Fallback: timeout]"]
    assert trace(lambda: logging_fmt.emit_plan(state, "skills", [], {"latency_ms": 6})) == [
        "  Skills: none [Policy 6ms]"]


@pytest.mark.parametrize("data,text", [
    ({"battle": 2, "outcome": "ended", "fallback_turns": 1}, "[END] Battle 2 finished in 4T (1 with local card choice)"),
    ({"battle": None, "outcome": "defeated", "fallback_turns": 0}, "[END] Battle lost in 4T"),
    ({"battle": None, "outcome": "max_turns", "fallback_turns": 0}, "[END] Battle stopped (max_turns) in 4T"),
])
def test_battle_end_text(data, text):
    assert logging_fmt.render("battle_end", {"turns": 4, **data}) == text


def test_json_trace(trace):
    def send():
        play_trace_turn(trace_state())
        logging.getLogger("harness").warning("한글\nsecond line")
        logging.getLogger("harness").info("detail")
        print("printed")
        logging_fmt.emit("error", logging.ERROR, type="ScreenLost", message="gone")

    lines = trace(send, "normal", True)
    assert all(line.isascii() for line in lines)
    events = [json.loads(line) for line in lines]
    assert [e["event"] for e in events] == ["screen", "turn_state", "plan", "action", "action", "plan", "action",
                                            "battle_end", "log", "log", "log", "error"]
    turn, skills, cards = events[1], events[2], events[5]
    assert [e["hp"] for e in turn["enemies"]] == [13364, 12575, 12948] and "detail" not in turn
    assert [(p["name"], p["np"]) for p in turn["party"]] == [("arcueid", 0), ("koyan", 0), ("koyan", 10)]
    assert (skills["phase"], skills["source"], skills["latency_ms"]) == ("skills", "lookahead", 43.4)
    assert skills["actions"][1] == {
        "type": "servant_skill", "servant_idx": 1, "skill_idx": 0, "ally_target_idx": 0, "servant": "koyan",
        "target": "arcueid", "text": "koyan S1 -> arcueid"}
    assert cards["actions"][0]["cards"][:2] == [
        {"kind": "np", "servant_idx": 0, "servant": "arcueid"},
        {"kind": "card", "hand_idx": 0, "servant_idx": 1, "servant": "koyan", "card": "B"}]
    assert (events[7]["outcome"], events[7]["turns"]) == ("won", 3)
    assert (events[8]["level"], events[8]["message"]) == ("warning", "한글\nsecond line")
    assert events[10]["message"] == "printed" and events[11]["message"] == "gone"

    quiet = [json.loads(line) for line in trace(send, "quiet", True)]  # every event, but only printed messages
    assert [e.get("message") for e in quiet if e["event"] == "log"] == ["printed"] and len(quiet) == 10
    verbose = [json.loads(line) for line in trace(send, "verbose", True)]
    assert "ocr" in verbose[1]["detail"] and verbose[2]["event"] == "hand"


def test_whole_battle_trace(trace):
    class Timed(StubClient):
        def decide(self, state):
            self.last_response = {"latency_ms": 20, "lookahead_used": True}
            return super().decide(state)

    def play():
        plans = ([ServantSkill(0, 0, None), OrderChange(1, 0), ServantSkill(2, 0, None)], [ServantSkill(1, 0, 0), CHAIN],
                 [CHAIN], [ServantSkill(0, 0, None), ServantSkill(0, 0, None)], BridgeError("timeout"))
        assert make_loop(FakeGame(turns=2, np_slots=(0,)), Timed(*plans)).run() == "won"

    quiet = trace(play, "quiet")
    assert len(quiet) == 3 and quiet[2] == "[END] Battle finished in 2T (1 with local card choice)"
    assert quiet[0].startswith("[T1 W1/1] artoria S1, zhuge_liang<->altria_caster, altria_caster S1(artoria) -> ")
    assert quiet[0].endswith(" (lookahead 60ms)") and quiet[1].endswith(" (fallback)")
    normal = trace(play)
    assert normal[1] == "  Skills: artoria S1, OrderChange: zhuge_liang <-> altria_caster [Lookahead 20ms]"
    assert normal[2] == "  Skills: altria_caster S1 -> artoria [Lookahead 20ms]"
    assert any("no more this turn [Fallback: " in line for line in normal)  # S1 is still on cooldown in turn 2
    events = [json.loads(line) for line in trace(play, "quiet", True)]
    assert events[0]["event"] == "turn_state" and events[-1]["event"] == "battle_end"


def test_the_log_is_silent_without_the_command_line(capfd):
    assert make_loop(FakeGame(turns=1), StubClient([CHAIN], [CHAIN])).run() == "won"
    assert capfd.readouterr().out == ""
    logger = logging.getLogger("harness")
    before = logger.level, list(logger.handlers)
    with pytest.raises(RuntimeError), logging_fmt.output():
        raise RuntimeError
    assert (logger.level, logger.handlers) == before


@pytest.mark.parametrize("args,expected", [
    ((), ("verbose", False)),  # from the config
    (("--log-level", "quiet", "back"), ("quiet", False)),
    (("back", "--log-level", "normal"), ("normal", False)),
    (("--json-log", "back"), ("verbose", True)),
    (("--json-log", "--log-level", "quiet", "back"), ("quiet", True)),
    (("back", "--json-log", "--log-level", "quiet"), ("quiet", True)),
    (("--log-level", "quiet", "back", "--json-log"), ("quiet", True)),
])
def test_log_flags(tmp_path, monkeypatch, args, expected):
    config, seen = tmp_path / "cfg.json", []
    config.write_text(json.dumps({"party": PARTY, "waves": [[ENEMY]], "log_level": "verbose"}), encoding="utf-8")

    def back(cfg, args):
        handler = logging.getLogger("harness").handlers[-1]
        seen.append((handler.log_level, handler.json_log))
        return 0

    monkeypatch.setattr("harness.__main__.cmd_back", back)
    assert main(["--config", str(config), *(args or ("back",))]) == 0
    assert seen == [expected]


def test_bad_log_level_flag(capsys):
    with pytest.raises(SystemExit):
        main(["--log-level", "loud", "back"])
    assert "--log-level" in capsys.readouterr().err


def json_events(capsys):
    captured = capsys.readouterr()
    assert captured.err == ""
    return [json.loads(line) for line in captured.out.splitlines()]


def test_json_log_of_a_plan_and_an_error(cli, tmp_path, capsys):
    shot = save_png(tmp_path / "s.png", FakeGame().screenshot())
    assert cli("--json-log", "plan", "--show-request", "--screenshot", shot) == 0
    seen = json_events(capsys)
    plan, = (e for e in seen if e["event"] == "plan")
    assert {e["event"] for e in seen} == {"turn_state", "plan", "log"}
    assert plan["phase"] == "preview" and plan["source"] == "policy" and plan["latency_ms"] > 0

    assert main(["--config", str(tmp_path / "missing.json"), "--json-log", "back"]) == 2
    error, = json_events(capsys)
    assert error["event"] == "error" and error["type"] == "ConfigError" and "missing.json" in error["message"]


def test_json_log_of_a_farm(remote, monkeypatch, capsys):
    clock = Clock()
    monkeypatch.setattr("harness.__main__.Executor", lambda dev, cfg: Executor(dev, cfg, clock.sleep, clock))
    assert remote(FakeWorld(), "--json-log", "--log-level", "quiet", "farm", "--runs", "2", "--execute") == 0
    seen = json_events(capsys)
    assert [e["battle"] for e in seen if e["event"] == "battle_end"] == [1, 2]
    assert "support" in {e["name"] for e in seen if e["event"] == "screen"}


def test_quiet_plan_still_shows_the_plan(cli, tmp_path, capsys):
    shot = save_png(tmp_path / "s.png", FakeGame().screenshot())
    assert cli("--log-level", "quiet", "plan", "--screenshot", shot) == 0
    line, = (x for x in capsys.readouterr().out.splitlines() if x.startswith("[T1 W1/1] "))
    assert re.search(r"\(policy \d+ms\)$", line)


def test_opencv_and_libpng_are_quiet():
    code = ("import harness.vision as v; import cv2; v.load_template('buster', 'Kr'); v.load_template('resist', 'Jp'); "
            "print(cv2.utils.logging.getLogLevel() == cv2.utils.logging.LOG_LEVEL_ERROR)")
    env = {k: v for k, v in os.environ.items() if k != "OPENCV_LOG_LEVEL"}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ASSETS.parents[1])
    assert (done.stdout.strip(), done.stderr) == ("True", "")


# -- story quests: eleven support tabs ---------------------------------------------------------
def real_screen(sample, x, y, size=(1920, 1080)):
    """A crop of a real 1920x1080 screenshot at its place on an otherwise black screen."""
    crop = sample_picture(f"{sample}.png")
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return img if size == (1920, 1080) else cv2.resize(img, size, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize("bar,story", [("story", True), ("usual", False)])
def test_recommended_tab_on_real_support_screens(size, bar, story):
    img = real_screen(f"support_tabs_{bar}", 0, 130, size)
    loc = Locations(Geometry(*size))
    assert has_recommended_support_tab(img, loc) is story and has_recommended_support_tab(Frame(img, "Kr"), loc) is story
    assert support_tabs_shown(Frame(img, "Kr"), loc)
    img[:, : size[0] * 2 // 3] //= 3  # dimmed behind a dialog, which covers the right end of the tabs
    img[:, size[0] * 47 // 100 :] = 200
    assert not support_tabs_shown(Frame(img, "Kr"), loc)


@pytest.mark.parametrize("tab", [t for t in SUPPORT_TABS if t not in ("recommended", "assassin")])  # not the lit one
def test_story_tab_positions_on_a_real_screen(tab):
    loc = Locations(Geometry(1920, 1080))
    usual, story = (Frame(real_screen(f"support_tabs_{bar}", 0, 130), "Kr") for bar in ("usual", "story"))
    p, want = loc.support_class(tab), loc.support_class(tab, recommended=True)
    icon = usual.crop(loc.support_all_search()._replace(x=p.x - 34, y=p.y - 26, w=68, h=68))
    icon = cv2.resize(icon, None, fx=0.9, fy=0.9, interpolation=cv2.INTER_AREA)
    score, at = story.score(icon, loc.support_all_search()._replace(x=want.x - 60, y=want.y - 60, w=120, h=120))
    assert score > 0.7 and abs(at.x - want.x) <= 12


def test_no_recommended_tab_on_other_screens():
    game = FakeGame((1280, 720), np_slots=(0,))
    assert not has_recommended_support_tab(game.screenshot(), game.loc)
    assert not has_recommended_support_tab(np.zeros((720, 1280, 3), np.uint8), game.loc)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
@pytest.mark.parametrize("tab", SUPPORT_TABS)
def test_support_tabs_of_a_story_quest(size, tab):
    world = FakeWorld(size, lists=[(4, 5)], story_bar=True)
    assert support_only(world, class_tab=tab)
    assert world.log == [f"{tab}:4"]


def test_recommended_tab_means_all_in_other_quests(tmp_path):
    world = FakeWorld(lists=[(4, 5)])
    assert support_only(world, class_tab="recommended") and world.log == ["all:4"]
    # A story quest without the wanted support takes the first one of the moved "all" tab
    world = FakeWorld(after=["withdraw"], story_bar=True)
    over = {"mode": "template", "max_scrolls": 0, "max_refreshes": 0, "class_tab": "saber",
            "template_path": support_image(world, 9, tmp_path / "s.png")}
    assert navigate(world, "story", support=over).run().outcome == "defeated"
    assert world.log == ["all:0", "battle"]


# -- enemies that are not in the config --------------------------------------------------------
LISTED = [{"name": n, "class_name": "lancer", "max_hp": 14515, "charge_max": 4} for n in ("left", "right")]


@pytest.fixture
def enemies_on_screen(monkeypatch):
    """Returns see(state, {slot: (hp, gauge)}, new_turn): what the battle screen shows. Both can be None."""
    game, loc = FakeGame(), Locations(Geometry(1920, 1080))

    def see(state, enemies, new_turn=False):
        img = game.screenshot()
        for slot, (_, gauge) in enemies.items():
            if gauge is not None:
                draw_enemy(img, slot, **gauge)
        monkeypatch.setattr(battle_ocr, "read_enemy_hp", lambda *a: [enemies.get(s, (None,))[0] for s in range(3)])
        if new_turn:
            state.begin_turn(Frame(img, "Kr"), loc)
        state.read_battle(Frame(img, "Kr"), loc)
        return [(e["name"], e["class_name"], e["alive"], e["hp"], e["max_hp"], e["charge_max"])
                for e in state.request()["enemies"]]

    return see


def test_every_living_enemy_is_sent(enemies_on_screen, caplog):
    s = BattleState(make_config(waves=[LISTED, LISTED[:1]]))
    shown = {0: (13364, {"pips": 4}), 1: (12575, {"pips": 4}), 2: (12948, {"pips": 3, "charge": 1, "targeted": True})}
    third = ("Enemy 3", "lancer", True, 12948, 12948, 3)  # the class is a guess, its HP and gauge are read
    assert enemies_on_screen(s, shown, new_turn=True) == [
        ("left", "lancer", True, 13364, 14515, 4), ("right", "lancer", True, 12575, 14515, 4), third]
    assert s.enemy_slots == [0, 1, 2] and s.target == 2 and s.request()["enemies"][2]["charge"] == 1
    assert "slot 3 is not in the config" in caplog.text
    out = decide(s.request(), PolicyRunner(resolve_default_model(None)))
    assert not [w for w in out["warnings"] if "enemies" in w]
    # Buffs can be put on it, and the next turn does not add it again
    s.buffs_cast(ServantSkill(0, 0, None))
    assert enemies_on_screen(s, {**shown, 2: (900, {"pips": 3})}, new_turn=True)[2] == ("Enemy 3", "lancer", True, 900, 12948, 3)
    assert enemies_on_screen(s, {0: shown[0]})[1:] == [
        ("right", "lancer", False, 0, 14515, 4), ("Enemy 3", "lancer", False, 0, 12948, 3)]
    assert len(s.cfg.waves[0]) == 2  # the config serves the next battles as well

    # The next wave starts from its own config: one enemy there, two on the screen
    s._stage = 255 - s._stage
    assert [e[:4] for e in enemies_on_screen(s, {1: (20000, {}), 2: (30000, {})}, new_turn=True)] == [
        ("left", "lancer", True, 20000), ("Enemy 3", "lancer", True, 30000)]
    assert s.wave == 1 and s.enemy_slots[:2] == [1, 2]
    s._stage = 255 - s._stage  # one more wave than configured, so the last one is used again, without the extra enemy
    assert [e[0] for e in enemies_on_screen(s, {0: (5000, {})}, new_turn=True)] == ["left"]


def test_enemies_that_appear_later_or_without_a_number(enemies_on_screen):
    s = BattleState(make_config(waves=[LISTED]))
    two = {0: (13364, {}), 1: (12575, {})}
    assert len(enemies_on_screen(s, two, new_turn=True)) == 2
    assert enemies_on_screen(s, {**two, 2: (None, {})})[2][2:5] == (True, 14515, 14515)  # only its bar is visible
    assert enemies_on_screen(s, {**two, 2: (9000, {})})[2][2:5] == (True, 9000, 9000)
    # The numbers alone are enough, and an enemy at 0 HP is not a living one
    s = BattleState(make_config(waves=[LISTED], visual_gauges=False))
    assert len(enemies_on_screen(s, {0: (13364, None), 1: (12575, None), 2: (0, None)}, new_turn=True)) == 2
    assert [e[3] for e in enemies_on_screen(s, {0: (13364, None), 1: (12575, None), 2: (12948, None)})] == [13364, 12575, 12948]


def test_fewer_enemies_than_configured_keep_their_entries(enemies_on_screen):
    s = BattleState(make_config(waves=[LISTED]))
    seen = enemies_on_screen(s, {2: (12948, {"targeted": True})}, new_turn=True)
    assert [e[2:4] for e in seen] == [(False, 0), (True, 12948)] and s.enemy_slots[:2] == [1, 2] and s.target == 1


def test_an_enemy_that_is_not_in_the_config_can_be_targeted(enemies_on_screen):
    game = FakeGame(turns=1)
    loop = make_loop(game, StubClient(), waves=[LISTED])
    frame = loop.ex.frame()
    loop.state.begin_turn(frame, loop.ex.loc)
    enemies_on_screen(loop.state, {s: (10000 + s, {}) for s in range(3)})
    loop._check(SetTarget(2))
    taps = []
    game.tap = lambda x, y: taps.append((x, y))
    loop.ex.perform(SetTarget(2), loop.state)
    assert taps[0] == game.geo.to_screen(game.loc.enemy(2)) and loop.state.target == 2


# -- mystic codes that are not what the config says --------------------------------------------
class GimmickGame(FakeGame):
    """The mystic code of some story quests: its buttons do nothing, open some skill's dialog, or lead nowhere."""

    def __init__(self, how, **kw):
        super().__init__(**kw)
        self.how, self.master_taps = how, 0

    def tap(self, x, y):
        if self.mode == "master" and any(self._hit(x, y, self.loc.master_skill(i)) for i in range(3)):
            self.taps += 1
            self.master_taps += 1
            self.mode = {"nothing": "battle", "dialog": "dialog", "lost": "lost"}[self.how]
            self.pending = [("portraits", [])]
        else:
            super().tap(x, y)


CHAIN = CardChain((CardPick("card", 4), CardPick("card", 0), CardPick("card", 1)))


@pytest.mark.parametrize("how,action", [("nothing", OrderChange(2, 0)), ("dialog", OrderChange(2, 0)),
                                        ("dialog", MasterSkill(0, None))])
def test_failed_master_skill_locks_them_for_the_battle(how, action, caplog):
    client = StubClient([ServantSkill(0, 0, None), action, ServantSkill(1, 0, None), CHAIN], [ServantSkill(2, 2, None), CHAIN],
                        [CHAIN], [CHAIN], [CHAIN])
    game = GimmickGame(how, turns=2)
    loop = make_loop(game, client)
    assert loop.run() == "won"
    assert game.skills == [(0, 0), (2, 2)] and game.plays == [[4, 0, 1]] * 2 and loop.fallback_turns == 0
    assert game.master_taps == 1 and game.cancelled == (how == "dialog") and not game.orders
    assert loop.state.master_skills_disabled_for_battle and loop.state.field == [0, 1, 2]
    assert [r["master_cooldowns"] for r in client.requests] == [[0, 0, 0]] + [[99] * 3] * 4
    assert client.requests[1]["party"][2]["name"] == "cu_chulainn"
    assert [r.getMessage() for r in caplog.records if "master skills are off" in r.getMessage()]
    assert make_loop(game, StubClient()).state.master_cd == [0, 0, 0]  # the next battle starts afresh


@pytest.mark.parametrize("action", [OrderChange(2, 0), MasterSkill(0, None)])
def test_locked_master_skills_are_refused_and_never_planned(action):
    client = StubClient([OrderChange(1, 1)], [action], [CHAIN])
    game = GimmickGame("nothing", turns=1)
    loop = make_loop(game, client)
    assert loop.run() == "won"
    assert game.master_taps == 1 and game.plays == [[4, 0, 1]]
    out = decide(client.requests[1], PolicyRunner(resolve_default_model(None)))  # the real server understands 99
    assert not {"master_skill", "order_change"} & {a["type"] for a in out["actions"]}


def test_battle_that_does_not_come_back_after_a_master_skill_still_stops():
    for action in (OrderChange(2, 0), MasterSkill(1, None)):
        with pytest.raises(ScreenLost):
            make_loop(GimmickGame("lost"), StubClient([action])).run()


def test_order_change_between_copies_of_a_servant_is_not_doubted():
    party = ["artoria", "cu_chulainn", "koyan", "koyan", "heracles", "mash"]
    game = FakeGame(turns=1)
    game.portrait[3] = game.portrait[2]
    loop = make_loop(game, StubClient([OrderChange(2, 0)], [], [CHAIN]), party=party)
    assert loop.run() == "won"
    assert game.orders == [(2, 0)] and loop.state.field == [0, 1, 3] and not loop.state.master_skills_disabled_for_battle


def test_attack_is_tapped_again_if_the_first_tap_only_closed_a_menu():
    game = FakeGame(turns=1)
    loop, tap = make_loop(game, StubClient([], [CHAIN]), read_cards_first=False), game.tap
    ignored = []

    def closes_a_menu(x, y):
        if game._hit(x, y, game.loc.attack) and not ignored:
            ignored.append((x, y))
        else:
            tap(x, y)

    game.tap = closes_a_menu
    assert loop.run() == "won" and ignored and game.plays == [[4, 0, 1]]


# -- small cards over the Attack button --------------------------------------------------------
MINI_HANDS = ("AAAQB", "QBQBQ", "BQABA")


def mini_screen(sample, size=(1920, 1080)):
    return real_screen(f"mini_hand_{sample}", 1440, 600, size)


def real_faces():
    """Artoria's slot gets Arcueid's face, the next Waver's, the third Koyanskaya's."""
    faces = sample_picture("mini_hand_faces.png", cv2.IMREAD_GRAYSCALE)
    return [faces[30 * i : 30 * i + 30] for i in range(3)]


@pytest.mark.parametrize("size", [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440)])
def test_mini_card_colours_on_real_screens(size):
    loc = Locations(Geometry(*size))
    for hand in MINI_HANDS:
        img = mini_screen(hand, size)
        assert read_mini_hand_colors(img, loc) == list(hand) == read_mini_hand_colors(Frame(img, "Kr"), loc)
    assert read_mini_hand_colors(mini_screen("dealing", size), loc) is None  # the last card is still on its way


def test_unclear_mini_cards_read_as_none():
    loc = Locations(Geometry(1920, 1080))
    assert read_mini_hand_colors(np.zeros((1080, 1920, 3), np.uint8), loc) is None
    assert read_mini_hand_colors(FakeGame().screenshot(), loc) is None
    img = mini_screen("AAAQB")
    x, y = loc.geo.to_screen(loc.mini_card(1)[0])
    img[y - 10 : y + 110, x - 60 : x + 60] = 128  # an effect covers one of them
    assert read_mini_hand_colors(img, loc) is None


@pytest.mark.parametrize("turn", range(1, 7))
def test_mini_cards_match_the_card_screen_of_a_recorded_battle(turn):
    root = Path(__file__).parents[1] / "debug_run2"
    paths = [root / f"turn_{turn:02d}_{name}.png" for name in ("battle", "peek")]
    if not all(p.exists() for p in paths):
        pytest.skip("The recording is personal and not in the repository")
    age = [p.stat().st_mtime for p in paths]
    if time.time() - max(age) < 600 or not 0 <= age[1] - age[0] < 120:
        pytest.skip("A battle is being recorded, or the files are from different ones")
    battle, cards = (Frame(cv2.imread(str(p)), "Kr") for p in paths)
    loc = Locations(battle.geo)
    seen = read_mini_hand_colors(battle, loc)
    if screen_name(battle, loc) != "battle":
        assert seen is None
        return
    assert seen == [next((c for t, c in CARD_TEMPLATES if cards.has(t, loc.card_type(i))), None) for i in range(5)]


class MiniGame(FakeGame):
    """Shows a real fan of cards over its Attack button. Counts how often the card screen is opened."""

    def __init__(self, sample="AAAQB", **kw):
        super().__init__(**kw)
        self.sample, self.opened = sample, 0
        self.face[:3] = real_faces()

    def screenshot(self):
        img, battle = super().screenshot(), self.mode == "battle" and not self.busy
        if battle:
            img[600:900, 1440:] = mini_screen(self.sample)[600:900, 1440:]
        return img

    def tap(self, x, y):
        before = self.mode
        super().tap(x, y)
        self.opened += before == "battle" and self.mode == "cards"


def sent_hand(request):
    return [(c["card"], c["servant_idx"]) for c in request["hand"]]


CARD_SCREEN = [("B", 0), ("Q", 2), ("B", 2), ("A", 1), ("A", 0)]


def test_mini_peek_plans_skills_with_the_hand_and_without_taps(monkeypatch, tmp_path):
    monkeypatch.setattr(battle_ocr, "read_ally_np", lambda *a: [100, 30, None])
    client, game = StubClient([ServantSkill(0, 0, None)], [CHAIN]), MiniGame(turns=1)
    loop = make_loop(game, client, mini_card_peek=True, read_cards_first=False)
    loop.recorder = FrameRecorder(tmp_path)
    assert loop.run() == "won" and game.opened == 1
    skills, cards = client.requests
    assert sent_hand(skills) == [("A", 2), ("A", 1), ("A", 0), ("Q", 2), ("B", 1)]
    assert [p["np"] for p in skills["party"]] == [100.0, 30.0, 0.0]
    assert cards["cards_only"] and sent_hand(cards) == CARD_SCREEN  # the card screen has the last word
    assert {"turn_01_mini.png", "turn_01_mini_overlay.png"} <= {p.name for p in tmp_path.iterdir()}


@pytest.mark.parametrize("first,opened", [(True, 2), (False, 1)])
def test_unreadable_mini_cards_fall_back(first, opened, caplog):
    client, game = StubClient([], [CHAIN]), MiniGame("dealing", turns=1)
    assert make_loop(game, client, mini_card_peek=True, read_cards_first=first).run() == "won"
    assert game.opened == opened and "small cards were not recognised" in caplog.text
    assert sent_hand(client.requests[0]) == CARD_SCREEN if first else "hand" not in client.requests[0]


def test_mini_peek_waits_for_the_cards_and_is_off_by_default():
    game = MiniGame(turns=1)
    loop = make_loop(game, StubClient([], [CHAIN]), mini_card_peek=True)
    loop.state.begin_turn(loop.ex.frame(), loop.ex.loc)
    loop._sync()
    loop._battle_frame = Frame(mini_screen("dealing"), "Kr")
    assert [c.card for c in loop._mini_peek().cards] == list("AAAQB") and not game.opened
    game = MiniGame(turns=1)
    client = StubClient([], [CHAIN])
    assert make_loop(game, client).run() == "won" and game.opened == 2 and sent_hand(client.requests[0]) == CARD_SCREEN
    with pytest.raises(ConfigError):
        make_config(mini_card_peek="auto")


def test_mini_cards_of_two_copies_are_told_apart_by_the_ribbon():
    """Slots 2 and 3 hold the same servant; the one in slot 3 is the support."""
    arcueid, _, koyan = real_faces()
    s, loc = make_state(), Locations(Geometry(1920, 1080))
    s.faces, s.np = {0: arcueid, 1: koyan, 2: koyan}, {0: 120.0, 1: 99.0}
    frame = Frame(mini_screen("QBQBQ"), "Kr")
    s.support = 2
    hand = s.read_mini_hand(frame, loc)
    assert [(c.card, c.slot) for c in hand.cards] == [("Q", 0), ("B", 1), ("Q", 2), ("B", 0), ("Q", 1)]
    assert hand.np_ready == [True, False, False]
    s.support = None  # nothing tells them apart, so nothing is guessed
    assert [c.slot for c in s.read_mini_hand(frame, loc).cards] == [0, None, None, 0, None]
    s.support, s.field[0] = 2, None  # the owner is not known
    assert [c.slot for c in s.read_mini_hand(frame, loc).cards] == [None, 1, 2, None, 1]
