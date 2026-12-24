"""Harness tests: geometry, protocol validation, and full battles against a synthetic game screen."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np
import pytest

from advisor import PolicyRunner, resolve_default_model
from bridge_server import decide, make_handler
from harness.client import BridgeClient, BridgeError, CardChain, CardPick, OrderChange, ServantSkill, parse_action
from harness.config import BridgeConfig, ConfigError, load_config, parse_config
from harness.device import DeviceError, ImageDevice
from harness.executor import Executor, ScreenLost
from harness.fallback import choose_cards
from harness.geometry import Geometry, Point
from harness.locations import Locations
from harness.loop import BattleLoop
from harness.state import Hand, HandCard
from harness.vision import DigitReader, Frame, load_template

PARTY = ["artoria", "zhuge_liang", "cu_chulainn", "altria_caster", "heracles", "mash"]
ENEMY = {"name": "Moriarty", "class_name": "archer", "max_hp": 218960, "break_bars": [177905]}
NO_DELAY = {k: 0.0 for k in ("before_turn", "before_cards", "skill_target", "after_order_change",
                             "servant_details", "master_menu")}


def make_config(**over):
    return parse_config({"party": PARTY, "waves": [[ENEMY]], "delays": {**NO_DELAY, "poll": 0.01}, **over})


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
        self.picked: list = []
        self.plays: list[list] = []
        self.skills: list = []
        self.orders: list = []
        self.oc: list = []
        self.details = 0
        self.taps = 0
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
        if mode == "battle":
            self._center(img, "battle", loc.screen_check)
            self._paste(img, self.stage, loc.stage_count.x, loc.stage_count.y)
            for s, m in enumerate(self.field):
                self._center(img, "servant_exist", loc.servant_present(s))
                r = loc.servant_change_check(s)
                self._paste(img, self.portrait[m], r.x, r.y)
                for k in range(3):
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
                        self.used.add((self.field[s], k))
                        self.skills.append((s, k))
                        self.busy = 2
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
    assert load_config("harness/config.example.json").party[0] == "artoria"


@pytest.mark.parametrize(
    "bad",
    [{"typo": 1}, {"party": []}, {"server": "XX"}, {"bridge": {"url": "file:///etc/passwd"}},
     {"ocr": {"party_hp": [[1, 2, 3, 4]]}}, {"waves": [[{"name": "x"}]]}, {"ocr": {"stars": [[1, 2]]}}],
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
