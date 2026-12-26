"""The JSON API of the controller app. No device, and no harness process, is started."""
import http.client
import io
import json
import re
import sys
import threading
from contextlib import contextmanager
from dataclasses import fields
from http.server import ThreadingHTTPServer

import pytest

from harness import __main__ as cli
from harness.app import ROOT, SETTINGS, App, AppError, ModelServer, make_handler, progress
from harness.config import BridgeConfig, DelayConfig, load_config, parse_config
from harness.face_cache import Face
from harness.logging_fmt import render, turn_line
from harness.navigator import NavResult
from server.dashboard import HarnessBusy

CONFIG = {"_comment": "mine", "party": ["artoria", "mash"], "np_levels": [1, 1], "log_level": "quiet",
          "waves": [[{"name": "a", "class_name": "archer", "max_hp": 1000}]], "farm": {"runs": 2}}


class Runner:
    """Stands in for the process runner."""
    commands = {"battle": [], "farm": [], "story": [], "scan": [], "update": []}

    def __init__(self):
        self.mode = None

    def start(self, mode):
        if self.mode:
            raise HarnessBusy("busy")
        self.mode = mode

    def stop(self):
        self.mode = None

    def snapshot(self):
        return {"running": bool(self.mode), "command": "", "lines": ["one"]}


class Model:
    """Stands in for the model server."""
    up = True

    def __init__(self):
        self.asked = 0

    def ready(self, bridge):
        self.asked += 1
        return self.up


@pytest.fixture
def app(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(CONFIG), encoding="utf-8")
    return App(config, faces_dir=tmp_path / "cache", runner=Runner(), model=Model())


def saved(app):
    return json.loads(app.config_path.read_text(encoding="utf-8"))


def value(settings, key):
    return next(i["value"] for g in settings["groups"] for i in g["items"] if i["key"] == key)


# -- run ----------------------------------------------------------------------------------------
def test_one_thing_runs_at_a_time(app):
    assert app.state()["running"] is False and app.state()["problem"] is None
    assert app.run("farm")["mode"] == "farm"
    with pytest.raises(AppError) as busy:
        app.run("battle")
    assert busy.value.status == 409
    stopped = app.stop()
    assert (stopped["running"], stopped["mode"], stopped["last_mode"]) == (False, "", "farm")
    with pytest.raises(AppError):
        app.run("sell")


def test_a_broken_config_is_reported_and_nothing_but_the_scan_starts(app):
    app.config_path.write_text('{"party": []}', encoding="utf-8")
    assert app.state()["problem"]
    with pytest.raises(AppError):
        app.run("farm")
    assert app.run("scan")["mode"] == "scan"
    app.config_path.unlink()
    assert "설정 파일이 없습니다" in app.state()["problem"]


def test_a_run_brings_the_model_with_it(app):
    assert app.run("farm")["warning"] is None and app.model.asked == 1
    with pytest.raises(AppError):
        app.run("farm")  # already running: nothing is started for it
    assert app.model.asked == 1
    app.stop()
    app.model.up = False
    assert "규칙으로만" in app.run("battle")["warning"]
    assert app.stop()["warning"] is None
    assert app.run("scan")["warning"] is None and app.model.asked == 2  # reading the account needs none
    app.stop()
    assert app.run("update")["warning"] is None and app.model.asked == 2
    app.stop()
    app.config_path.write_text(json.dumps({**CONFIG, "bridge": {"enabled": False}}), encoding="utf-8")
    assert "bridge.enabled" in app.run("farm")["warning"] and app.model.asked == 2  # the pages cannot turn it on again


# What the harness prints, made by itself, so that a new wording is noticed here
def turn(turn, wave):
    data = {"turn": turn, "wave": wave, "total_waves": 3}
    return [render("turn_state", {**data, "enemies": [], "party": [], "stars": 0}), turn_line(data, [], "policy", None)]


def end(outcome, battle=1, turns=5):
    return render("battle_end", {"outcome": outcome, "battle": battle, "turns": turns, "fallback_turns": 0})


@pytest.fixture
def stopped(monkeypatch, capsys):
    """The last lines of a run that ends like this."""
    def lines(outcome, battles=2, apples=1, code=0):
        result = NavResult(outcome, battles, apples)
        monkeypatch.setattr(cli, "_device", lambda *a, **k: None)
        monkeypatch.setattr(cli, "Navigator", lambda *a, **k: type("N", (), {"run": lambda self: result})())
        cli._navigate(parse_config(CONFIG), type("Args", (), {"execute": True, "save_frames": None, "config": "harness_config.json"}), "farm")
        return [*capsys.readouterr().out.splitlines(), f"[대시보드] 하네스 종료 (코드 {code})"]
    return lines


@pytest.mark.parametrize("form", [0, 1])  # log level normal and quiet
def test_progress_of_a_run(form):
    now = progress(["$ python", turn(1, 1)[form], turn(3, 2)[form]])
    assert (now["battles"], now["turn"], now["wave"], now["waves"], now["result"]) == (0, 3, 2, 3, None)
    now = progress([turn(3, 2)[form], end("won")])
    assert now["battles"] == 1 and now["turn"] is None
    now = progress([turn(1, 1)[form]], now)  # the end of the first battle has scrolled out of the log
    assert now["battles"] == 1 and now["turn"] == 1
    assert progress(["Used a refill (gold), 2 of 3"])["apples"] == 2


def test_the_end_of_a_run_is_told_without_names_from_the_config(stopped):
    for outcome in cli.OUTCOMES:
        end_ = progress([end("won"), *stopped(outcome)])
        assert end_["battles"] == 2 and end_["apples"] == 1
        # AP, QP and NEXT are what the game itself writes on the screen
        text = re.sub("AP|QP|NEXT", "", end_["result"])
        assert text and text != "끝났습니다" and not any(c.isascii() and c.isalpha() for c in text), outcome
    assert progress([*stopped("done")[:-1], "[대시보드] 정지 요청", "[대시보드] 하네스 종료 (코드 1)"])["result"] == "직접 멈췄습니다"
    last = "[대시보드] 하네스 종료 (코드 {})"
    assert progress([end("won", None, 7), last.format(0)])["result"] == "전투를 7턴 만에 마쳤습니다"
    assert progress([end("defeated", None), last.format(1)])["result"] == "전투에서 졌습니다"
    assert "The game" in progress(["Error: The game was still loading", last.format(2)])["result"]
    assert progress(["Traceback", last.format(1)])["result"] == "예상하지 못한 문제로 멈췄습니다"


def test_the_progress_starts_again_with_each_run(app):
    app.runner.snapshot = lambda: {"running": bool(app.runner.mode), "lines": [end("won")]}
    assert app.state()["progress"] is None
    assert app.run("farm")["progress"] | {"battles": 1, "goal": 2} == app.state()["progress"]
    app.stop()
    app.runner.snapshot = lambda: {"running": bool(app.runner.mode), "lines": []}
    assert app.run("story")["progress"]["battles"] == 0 and app.state()["progress"]["goal"] == 0


class Process:
    """Stands in for the process of the model server: it answers after some looks, or ends at once."""

    def __init__(self, after=2, dies=False):
        self.commands, self.after, self.dies, self.started, self.on = {}, after, dies, [], False

    def start(self, name):
        self.started.append(self.commands[name])
        self.on = not self.dies

    def stop(self):
        self.on = False

    def snapshot(self):
        return {"running": self.on, "command": "", "lines": []}

    def answers(self, url):
        self.after -= self.on
        return self.on and self.after < 0


def test_the_model_server_is_started_only_if_none_answers():
    sleep = lambda s: None  # noqa: E731
    other = Process()
    assert ModelServer(other, lambda url: True, sleep).ready(BridgeConfig()) and not other.started
    mine = Process()
    server = ModelServer(mine, mine.answers, sleep)
    assert server.ready(BridgeConfig(url="http://127.0.0.1:9001", api_key="k"))
    assert mine.started == [["-m", "server.bridge_server", "--port", "9001", "--model", BridgeConfig().model, "--api-key", "k"]]
    assert (ROOT / BridgeConfig().model).is_file()
    server.stop()
    assert not mine.on
    broken = Process(dies=True)
    assert not ModelServer(broken, broken.answers, sleep).ready(BridgeConfig()) and len(broken.started) == 1
    far = Process()
    assert not ModelServer(far, far.answers, sleep).ready(BridgeConfig(url="http://192.0.2.1:8765")) and not far.started


def test_the_commands_are_those_of_the_harness(app):
    from harness.__main__ import build_parser

    for mode, args in App(app.config_path).runner.commands.items():
        parsed = build_parser().parse_args(args[2:])
        assert parsed.execute and parsed.config == str(app.config_path), mode


# -- mock battle --------------------------------------------------------------------------------
class Planner(Runner):
    commands, lines = {}, ["$ python"]

    def snapshot(self):
        return {"running": bool(self.mode), "command": "", "lines": self.lines}


def test_mock_battle(app):
    app.planner = Planner()
    idle = app.mock()
    assert idle["result"] is None and not idle["running"] and {"key", "title", "chapter"} <= set(idle["quests"][0])
    quest = idle["quests"][0]["key"]
    with pytest.raises(AppError, match="스캔"):
        app.start_mock(quest)
    app.roster_path.write_text("{}", encoding="utf-8")
    for wrong in (("nowhere",), (quest, "endless"), ("--help",)):
        with pytest.raises(AppError):
            app.start_mock(*wrong)
    assert app.start_mock(quest, "quick")["running"] and app.planner.commands["mock"][-1] == "quick"
    app.planner.stop()
    assert "error" in app.mock()["result"]
    app.planner.lines = ["$ python", "warning", '{"decision": "FIGHT"}', "[대시보드] 하네스 종료 (코드 0)"]
    assert app.mock()["result"] == {"decision": "FIGHT"} and app.mock()["quest"] == quest
    assert app.stop_mock()["result"] is None


def test_a_mock_battle_is_told_with_the_names_of_the_game(app, monkeypatch):
    faces = {"servants": {1: Face(1, "마슈", "shielder", 3, "f_1.png")}, "ces": {34: Face(34, "컬라이더스코프", "", 5, "f_34.png")}}
    monkeypatch.setattr(App, "_faces", lambda self, kind="servants": faces[kind])
    told = app._named({"decision": "FARM_AND_LEVEL", "best_party": [
        {"name": "Mash Kyrielight", "ce": "kaleidoscope_mlb", "friend": False}, {"name": "Arash", "ce": None, "friend": False}],
        "upgrade_plan": [{"servant": "Mash Kyrielight", "to_level": 80}],
        "next_step": {"action": "LEVEL_UP", "servant": "Mash Kyrielight", "ascend": False, "gain": 0.1}})
    mash, arash = told["best_party"]
    assert (mash["label"], mash["face"], mash["ce"]) == (
        "마슈", "f_1.png", {"key": "kaleidoscope_mlb", "label": "컬라이더스코프", "face": "f_34.png", "rarity": 5, "mlb": True})
    assert (arash["label"], arash["face"], arash["ce"]) == ("Arash", None, None)
    assert told["upgrade_plan"][0]["label"] == "마슈" and told["upgrade_plan"][0]["to_level"] == 80
    assert told["next_step"] == {"action": "LEVEL_UP", "servant": "Mash Kyrielight", "ascend": False, "gain": 0.1,
                                 "label": "마슈", "face": "f_1.png", "rarity": 3}
    assert app._named({"next_step": {"action": "FIGHT", "servant": None}})["next_step"] == {"action": "FIGHT", "servant": None}
    assert app._named({"next_step": None})["next_step"] is None
    assert told["cost"] == 12  # Mash costs nothing, her craft essence does


def test_the_recommended_party_can_be_put_into_the_game(app):
    """The run gets the members by their keys, and says how far it is."""
    from harness.__main__ import build_parser

    app.planner = Planner()
    app.roster_path.write_text("{}", encoding="utf-8")
    with pytest.raises(AppError, match="추천"):
        app.put_party()
    party = [{"name": n, "key": n, "level": 50, "ce": ce, "friend": False, "position": "front", "rarity": 3}
             for n, ce in (("Gilgamesh", "kaleidoscope"), ("mash", None), ("Arash", None))]
    app.start_mock(app.mock()["quests"][0]["key"])
    app.planner.stop()
    app.planner.lines = [json.dumps({"decision": "FIGHT", "best_party": party})]
    idle = {"party": 15, "running": False, "asked": False, "status": ""}
    assert app.mock()["put"] == idle

    app.change_settings({"recommended_party": 3})
    app.runner = Runner()
    app.runner.commands = {}
    running = app.put_party()["put"]
    assert running == {"party": 3, "running": True, "asked": False, "status": "게임 화면을 찾는 중"}
    args = build_parser().parse_args(app.runner.commands["party"][2:])
    assert args.execute and args.roster == str(app.roster_path) and args.party_index is None
    assert json.loads(args.members)[0] == {"key": "Gilgamesh", "level": 50, "friend": False, "ce": "kaleidoscope"}
    with pytest.raises(AppError) as busy:
        app.put_party()
    assert busy.value.status == 409

    lines = ["one", "[편성] 편성 2/3"]
    app.runner.snapshot = lambda: {"running": bool(app.runner.mode), "command": "", "lines": lines}
    assert app.mock()["put"]["status"] == "편성 2/3"
    app.runner.stop()
    for line, says in (("[저장] 파티 3, 코스트 44/64", "파티 3에 넣었습니다 (코스트 44/64)"),
                       ("Error: The party costs 70, but the limit is 64. The party was not changed.", "한도를 넘어"),
                       ("Error: The servant No.12 is not in the list. A filter may hide it", "목록에 없어")):
        lines[1:] = [line, "[대시보드] 하네스 종료 (코드 0)"]
        assert says in app.mock()["put"]["status"]
    app.stop_mock()
    assert app.mock()["put"]["status"] == ""


@pytest.mark.parametrize("wrong", [0, 16, 2.5, "3", None])
def test_the_place_for_the_recommended_party_is_one_of_the_fifteen(app, wrong):
    with pytest.raises(AppError):
        app.change_settings({"recommended_party": wrong})
    assert app.mock()["put"]["party"] == 15


def test_a_mock_battle_keeps_to_the_known_cost_limit(monkeypatch, tmp_path, capsys):
    """And the servant who gives way to the support does not count."""
    from harness import mock_battle

    asked = []
    monkeypatch.setattr("trismegistus.orchestrator.plan_quest_attempt", lambda *a, cost_limit, **kw: asked.append(cost_limit) or {"decision": "FIGHT"})
    roster = tmp_path / "roster.json"
    for known in (None, 64):
        roster.write_text(json.dumps({"servants": [], "_party_limit": known}), encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["mock", "camelot_gawain", "--roster", str(roster)])
        monkeypatch.setattr("sys.stdout", type("Out", (io.StringIO,), {"reconfigure": lambda self, **kw: None})())
        assert mock_battle.main() == 0
        assert json.loads(sys.stdout.getvalue())["max_cost"] == known
    assert asked[0] is None and (asked[1].limit, asked[1].without_last) == (64, True)


def test_a_mock_battle_comes_with_the_advice_of_trismegistus(tmp_path):
    from harness.mock_battle import advice

    roster = tmp_path / "roster.json"
    weak = {"name": "mash", "level": 1, "np_level": 1, "skill_levels": [1, 1, 1]}
    roster.write_text(json.dumps({"servants": [weak]}), encoding="utf-8")
    told = advice(str(roster), "camelot_gawain")
    assert set(told) == {"action", "servant", "level", "ascend", "gain"} and told["gain"] >= 0
    assert (told["servant"], told["level"]) in ((None, None), ("mash", 1))
    assert advice(str(roster), "nowhere") is None
    roster.write_text(json.dumps({"servants": []}), encoding="utf-8")
    assert advice(str(roster), "camelot_gawain") is None


def test_story_battles_can_be_chosen_for_a_mock_battle(app):
    app.planner = Planner()
    [first, *_] = wars = app.mock_battles()["wars"]
    assert len({b["key"] for w in wars for b in w["battles"]}) == sum(len(w["battles"]) for w in wars) > 1000
    app.roster_path.write_text(json.dumps({"servants": []}), encoding="utf-8")
    battle = first["battles"][0]["key"]
    assert app.start_mock(battle)["quest"] == battle and battle in app.planner.commands["mock"]


def test_every_boss_has_a_korean_name():
    from harness.mock_battle import KOREAN, quests

    assert {q["key"] for q in quests()} == set(KOREAN)


# -- settings -----------------------------------------------------------------------------------
def test_every_setting_exists_in_the_config(app):
    settings = app.settings()
    items = [i for g in settings["groups"] for i in g["items"]]
    assert len({i["key"] for i in items}) == len(items) and all("value" in i for i in items)
    assert value(settings, "farm.runs") == 2 and "성배" in settings["locked"]
    for item in items:  # and accepts every option that is offered
        for option in item.get("options", ()):
            v = option["value"]
            app.change_settings({item["key"]: {"choices": [v], "counts": {v: 1}}.get(item["kind"], v)})


def test_each_setting_has_one_place():
    places = {g["id"]: g["place"] for g in SETTINGS}
    assert set(places.values()) == {"overlay", "app", "advanced"} and places["delays"] == "advanced"
    overlay = [i["key"] for g in SETTINGS if g["place"] == "overlay" for i in g["items"]]
    assert overlay == ["farm.runs", "farm.refill_apple", "farm.max_refills", "policy.stop_on"]


def test_delays(app):
    items = {i["key"]: i for g in app.settings()["groups"] for i in g["items"] if i["kind"] == "decimal"}
    assert {k.removeprefix("delays.") for k in items} == {f.name for f in fields(DelayConfig)}  # none is forgotten
    assert all(i["value"] == i["default"] and i["min"] <= i["default"] <= i["max"] for i in items.values())
    for key, item in items.items():
        for v in (item["min"], item["max"]):  # what the page offers is what the config accepts
            assert value(app.change_settings({key: v}), key) == v
        for wrong in (item["max"] + 0.1, item["min"] - 0.1, True, "1", None, float("nan"), float("inf")):
            with pytest.raises(AppError):
                app.change_settings({key: wrong})
    assert value(app.change_settings({"delays.before_turn": 1.2000000000000002}), "delays.before_turn") == 1.2
    assert load_config(app.config_path).delays.before_turn == 1.2


def test_apples_to_keep(app):
    assert value(app.settings(), "policy.keep_apples") == {}
    assert value(app.change_settings({"policy.keep_apples": {"silver": 0, "gold": 100}}), "policy.keep_apples") == {"gold": 100}
    for bad in ({"quartz": 1}, {"gold": -1}, {"gold": True}, ["gold"], 5):
        with pytest.raises(AppError):
            app.change_settings({"policy.keep_apples": bad})
    assert value(app.settings(), "policy.keep_apples") == {"gold": 100}


def test_craft_essences_of_the_support(app, tmp_path):
    faces = tmp_path / "cache" / "kr" / "faces"
    faces.mkdir(parents=True)
    rows = [{"collectionNo": n, "name": name, "rarity": 5, "face": f"https://x/f_{n}.png", "type": "servantEquip"}
            for n, name in ((80, "모나리자"), (910, "칼데아 티타임"))]
    (faces.parent / "basic_equip.json").write_text(json.dumps(rows), encoding="utf-8")
    for row in rows:
        (faces / f"f_{row['collectionNo']}.png").write_bytes(b"png")
    assert [c["name"] for c in app.all_ces()["ces"]] == ["칼데아 티타임", "모나리자"]
    done = app.change_settings({"support.ces": [910, 910, 80], "support.ces_mlb": True})
    assert saved(app)["support"] == {"ces": [910, 80], "ces_mlb": True}
    [item] = [i for g in done["groups"] for i in g["items"] if i["key"] == "support.ces"]
    assert item["value"] == [910, 80] and item["chosen"][0]["name"] == "칼데아 티타임" and item["chosen"][0]["face"] == "f_910.png"
    for wrong in ([5], ["910"], [True], 910, [910, 0]):
        with pytest.raises(AppError):
            app.change_settings({"support.ces": wrong})
    assert saved(app)["support"]["ces"] == [910, 80]
    assert value(app.change_settings({"support.ces": []}), "support.ces") == []


def test_changes_keep_the_rest_of_the_file(app):
    new = app.change_settings({"farm.max_refills": 3, "policy.stop_on": ["bond10", "new_ce"], "story.skip_cutscenes": False})
    assert value(new, "farm.max_refills") == 3 and set(value(new, "policy.stop_on")) == {"bond10", "new_ce"}
    assert saved(app) == {**CONFIG, "farm": {"runs": 2, "max_refills": 3}, "story": {"skip_cutscenes": False},
                          "policy": {"stop_on": ["new_ce", "bond10"]}}
    assert load_config(app.config_path).farm.runs == 2


@pytest.mark.parametrize("changes", [
    {}, None, {"farm.runs": -1}, {"farm.runs": True}, {"farm.runs": "3"}, {"farm.refill_apple": "saint_quartz"},
    {"policy.spend": ["ap", "saint_quartz"]}, {"policy.spend": "ap"}, {"adb_path": "x"}, {"story.skip_cutscenes": 1},
    {"farm.runs": 5, "farm.refill_apple": "rainbow"}])
def test_a_wrong_value_changes_nothing(app, changes):
    with pytest.raises(AppError):
        app.change_settings(changes)
    assert saved(app) == CONFIG


@pytest.mark.parametrize("said, shown", [
    ("Expected title_card or title_party, but the screen shows something else. Nothing more is tapped.", "터미널 화면을 띄우고"),
    ("The part that was being read was not saved: The game shows another account than the one in the roster file", "저장된 계정과 달라서"),
    ("something new", "멈췄습니다: something new")])
def test_why_the_account_was_not_read(said, shown):
    from harness.app import progress

    assert shown in progress([f"Error: {said}", "[대시보드] 하네스 종료 (코드 2)"])["result"]


# -- account ------------------------------------------------------------------------------------
def test_account(app):
    assert app.account() == {"exists": False, "servants": [], "materials": {}, "ces": [], "resources": {}, "items": [],
                             "updated": None}
    app.roster_path.write_text(json.dumps({
        "servants": [{"name": "mash", "level": 80, "np_level": 5, "skill_levels": [10, 9, 9], "_name_kr": "마슈",
                      "_max_level": 80, "_append_skills": [0, 10, 0, 0, 0]}],
        "ces": [], "_materials": {"embers": {"5*/ALL": 3}}, "_ce_exp": {"4*": 11}, "_ces": [{"collection_no": 34, "name": "컬"}],
        "_resources": {"qp": 5, "apples": {"gold": 1}}, "_items": [{"key": "golden_apple", "name": "황금색 과일", "count": 1}],
        "_unsupported_servants": [{"collection_no": 434, "class": "ruler", "level": 1, "np_level": 1}]}), encoding="utf-8")
    account = app.account()
    mash, other = account["servants"]
    assert (mash["collection_no"], mash["name"], mash["level"], mash["skill_levels"]) == (1, "마슈", 80, [10, 9, 9])
    assert mash["simulated"] and not other["simulated"] and other["collection_no"] == 434
    assert not account["updatable"]  # these were entered by hand
    assert account["materials"] == {"embers": {"5*/ALL": 3}, "ce_exp": {"4*": 11}} and account["updated"]
    assert account["ces"] == [{"collection_no": 34, "name": "컬", "face": None}]  # no pictures were downloaded
    assert account["resources"]["qp"] == 5 and app.item(account["items"][0]["key"] + ".png").startswith(b"\x89PNG")
    for bad in ("names.json", "../items/bone.png", "bone", ".png"):
        with pytest.raises(AppError):
            app.item(bad)


# -- http ---------------------------------------------------------------------------------------
@contextmanager
def served(app, key=""):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app, key))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        connection.request(method, path, None if body is None else json.dumps(body), headers)
        answer = connection.getresponse()
        raw = answer.read()
        connection.close()
        return answer.status, json.loads(raw) if "json" in answer.headers["Content-Type"] else raw

    call.port = server.server_port
    try:
        yield call
    finally:
        server.shutdown()
        server.server_close()


def test_calls_over_http(app):
    with served(app) as call:
        assert call("GET", "/api/state")[1]["lines"] == ["one"]
        assert call("POST", "/api/run", {"mode": "farm"})[1]["running"] is True
        assert call("POST", "/api/run", {"mode": "farm"})[0] == 409
        assert call("POST", "/api/stop", {})[1]["running"] is False
        status, answer = call("POST", "/api/settings", {"changes": {"farm.runs": 7}})
        assert status == 200 and value(answer, "farm.runs") == 7
        assert call("POST", "/api/settings", {"changes": {"farm.runs": -7}})[0] == 400
        assert call("POST", "/api/run", [1])[0] == 400 and call("GET", "/api/nothing")[0] == 404
        for path in ("/api/face/..%2f..%2fconfig.json", "/api/face/f_1.png", "/../app.py", "/app.py", "/..%5capp.py"):
            assert call("GET", path)[0] == 404


def test_other_sites_and_devices_without_the_key_are_refused(app):
    with served(app) as call:
        assert call("POST", "/api/run", {"mode": "farm"}, Origin="https://example.com")[0] == 403
        assert call("POST", "/api/run", {"mode": "farm"}, Host="example.com")[0] == 403
        assert app.runner.mode is None
        assert call("POST", "/api/run", {"mode": "farm"}, Origin=f"http://127.0.0.1:{call.port}")[0] == 200
    app.stop()
    with served(app, key="secret") as call:
        assert call("GET", "/api/state")[0] == 403 and call("POST", "/api/run", {"mode": "farm"}, **{"X-Key": "x"})[0] == 403
        assert app.runner.mode is None
        assert call("GET", "/api/state", **{"X-Key": "secret"})[0] == 200 and call("GET", "/api/state?key=secret")[0] == 200
