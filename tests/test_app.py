"""The JSON API of the controller app. No device, and no harness process, is started."""
import http.client
import json
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer

import pytest

from harness.app import SETTINGS, App, AppError, ModelServer, make_handler
from harness.config import BridgeConfig
from harness.config import load_config
from harness.face_cache import Face
from dashboard import HarnessBusy

CONFIG = {"_comment": "mine", "party": ["artoria", "mash"], "np_levels": [1, 1], "log_level": "quiet",
          "waves": [[{"name": "a", "class_name": "archer", "max_hp": 1000}]], "farm": {"runs": 2}}


class Runner:
    """Stands in for the process runner."""
    commands = {"battle": [], "farm": [], "story": [], "scan": []}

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
    app.change_settings({"bridge.enabled": False})
    assert app.run("farm")["warning"] is None and app.model.asked == 2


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
    assert mine.started == [["bridge_server.py", "--port", "9001", "--api-key", "k"]]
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
        {"name": "Mash Kyrielight", "ce": "kaleidoscope_mlb"}, {"name": "Arash", "ce": None}],
        "upgrade_plan": [{"servant": "Mash Kyrielight", "to_level": 80}]})
    mash, arash = told["best_party"]
    assert (mash["label"], mash["face"], mash["ce"]) == (
        "마슈", "f_1.png", {"label": "컬라이더스코프", "face": "f_34.png", "mlb": True})
    assert (arash["label"], arash["face"], arash["ce"]) == ("Arash", None, None)
    assert told["upgrade_plan"][0]["label"] == "마슈" and told["upgrade_plan"][0]["to_level"] == 80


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
