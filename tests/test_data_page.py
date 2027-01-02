"""The page with which a person makes the game data and publishes it."""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from harness import data_page as page


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setattr(page, "published", lambda: {"version": 5, "summary": "old"})
    ran = []

    def commands(action, start=1):
        ran.append((action, start))
        return [[sys.executable, "-X", "utf8", "-c", desk.code]]

    monkeypatch.setattr(page, "commands", commands)
    desk = page.Desk(tmp_path)
    desk.ran, desk.code = ran, ""
    return desk


def offer(desk, version, sha="a"):
    (desk.out / page.gd.VERSION).write_text(json.dumps({"version": version, "sha256": sha, "summary": "new"}), encoding="utf-8")


def done(desk, action, note=""):
    problem = desk.start(action, note)
    end = time.time() + 20
    while desk.action and time.time() < end:
        time.sleep(0.02)
    assert not desk.action
    return problem


def test_nothing_goes_out_before_it_was_checked(desk):
    assert done(desk, "publish") and done(desk, "check")
    offer(desk, 5)
    assert done(desk, "check")  # that is what the apps have already
    offer(desk, 6)
    assert done(desk, "publish") and not desk.ran

    desk.code = "raise SystemExit(1)"
    assert not done(desk, "check") and not desk.last["isGood"]
    assert done(desk, "publish")
    desk.code = ""
    assert not done(desk, "check") and desk.is_checked()
    # Another bundle has to be checked again
    offer(desk, 7, sha="b")
    assert not desk.is_checked() and done(desk, "publish")


def test_publish_with_other_words(desk):
    offer(desk, 6)
    done(desk, "check")
    assert not done(desk, "publish", " 토우코 추가 ")
    assert desk.ran[-1][0] == "publish" and desk.online["summary"] == "토우코 추가"
    assert desk.offer() is None


def test_goes_on_where_it_stopped(desk):
    desk.code = "print('[6/22] Names'); raise SystemExit('After it is repaired, go on with: update --from 6')"
    done(desk, "make")
    assert desk.step == [6, 22, "Names"] and not desk.last["isGood"]
    desk.code = ""
    done(desk, "make")
    assert desk.ran == [("make", 1), ("make", 6)] and desk.again == 1


def test_says_what_was_left_out(desk):
    desk.code = "print('LEFT OUT, the app does not know it: 蒼崎橙子: NP_DMG_UP. what Effect(...)')"
    done(desk, "make")
    assert desk.state()["leftOut"] == ["蒼崎橙子: NP_DMG_UP"]


def test_one_thing_at_a_time(desk):
    desk.code = "import time; time.sleep(1)"
    assert not desk.start("look")
    assert desk.start("make")
    while desk.action:
        time.sleep(0.05)


def test_only_our_page_can_start_something(desk):
    server = page.Server(("127.0.0.1", 0), None)
    port = server.server_address[1]
    server.RequestHandlerClass = page.handler(desk, "secret", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(headers, path="/do", body=b'{"action": "look"}'):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers)
        try:
            return urllib.request.urlopen(request, timeout=5).status
        except urllib.error.HTTPError as error:
            return error.code

    try:
        assert ask({}) == 403
        assert ask({"X-Token": "secret", "Host": "evil.test"}) == 403
        assert ask({"Host": "evil.test"}, "/", None) == 403
        assert ask({"X-Token": "secret"}, body=b'{"action": "rm"}') == 404
        assert not desk.ran
        assert ask({}, "/", None) == 200 and ask({"X-Token": "secret"}) == 200
    finally:
        server.shutdown()
        server.server_close()


def test_the_commands_are_there():
    for action in ("look", "make", "check", "publish"):
        assert page.commands(action)
    assert page.commands("make", 7)[0][-2:] == ["--from", "7"]
    assert b"__TOKEN__" in page.PAGE.read_bytes()
