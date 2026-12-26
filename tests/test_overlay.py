"""The buttons over the game, with an app that only pretends. The windows stand outside the screen."""
import json

import pytest

from harness import overlay as o
from harness.app import App
from tests.test_app import CONFIG, Model, Runner

tk = pytest.importorskip("tkinter")
AREA = (100, 50, 1100, 650)
FAR = tuple(n - 9000 for n in AREA)


class Emulator(o.NoEmulatorWindow):
    place = FAR

    def area(self):
        return self.place

    def stay_above(self, windows):
        self.windows = windows


class Phases(Runner):
    """Prints what the harness would."""
    lines = []

    def start(self, mode):
        super().start(mode)
        self.lines = [f"$ python -m harness {mode}", "[END] Battle 1 finished in 5T", "[Turn 3 | Wave 2/3] Enemies: 1"]

    def stop(self):
        super().stop()
        self.lines = [*self.lines, "[대시보드] 정지 요청", "[대시보드] 하네스 종료 (코드 1)"]

    def snapshot(self):
        return {**super().snapshot(), "lines": list(self.lines)}


# -- words and places ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode, progress, lines", [
    ("farm", {"battles": 1, "goal": 3, "turn": 4, "wave": 2}, ("1/3판", "2웨이브 4턴")),
    ("farm", {"battles": 7, "goal": 0, "turn": None}, ("7판", "이동 중")),
    ("battle", {"battles": 0, "goal": 0, "turn": 1, "wave": 1}, ("전투 중", "1웨이브 1턴")),
    ("story", {"battles": 2, "goal": 0, "turn": None}, ("2판", "이동 중")),
    ("scan", {}, ("스캔 중", "계정 읽기"))])
def test_the_button_says_how_far_it_is(mode, progress, lines):
    assert o.badge({"mode": mode, "progress": progress}) == lines


def test_how_it_ended():
    p = {"battles": 2, "apples": 1, "result": "AP가 부족해 멈췄습니다"}
    assert o.summary({"last_mode": "farm", "progress": p}) == ("반복 파밍", "AP가 부족해 멈췄습니다", "전투 2판, 사과 1개 사용")
    assert o.summary({"last_mode": "battle", "progress": p})[2] == ""
    assert o.summary({"last_mode": "scan", "progress": None}) == ("계정 스캔", "끝났습니다", "")


def test_the_button_keeps_its_place_in_the_window():
    assert o.button_at(AREA, 56, (0, 1), 12) == (112, 582)  # bottom left, as in FGA
    for corner in ((400, 300), (112, 62), (1032, 582)):
        assert o.button_at(AREA, 56, o.share_of(AREA, 56, corner, 12), 12) == corner
    assert o.share_of(AREA, 56, (-500, 9999), 12) == (0, 1)  # never outside
    assert o.button_at(AREA, 56, (0.5, 1), 12, 220)[0] == o.button_at(AREA, 56, (0.5, 1), 12)[0]  # grows to the right
    assert o.button_at(AREA, 56, (1, 1), 12, 220)[0] == 1100 - 12 - 220  # unless there is no room


@pytest.mark.parametrize("button", [(112, 582, 168, 638), (112, 62, 168, 118), (1032, 582, 1088, 638), (1032, 62, 1088, 118)])
def test_the_panel_is_inside_and_leaves_the_button_free(button):
    x, y = o.panel_at(AREA, button, (396, 475), 8)
    assert 100 <= x and x + 396 <= 1100 and 50 <= y and y + 475 <= 650
    assert x + 396 <= button[0] or x >= button[2] or y + 475 <= button[1] or y >= button[3]


# -- the windows --------------------------------------------------------------------------------
@pytest.fixture
def overlay(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps(CONFIG), encoding="utf-8")
    pages = []
    try:
        shown = o.Overlay(App(config, faces_dir=tmp_path, runner=Phases(), model=Model()), "http://here/", Emulator(), pages.append)
    except tk.TclError as exc:
        pytest.skip(f"no screen: {exc}")
    shown.pages = pages
    yield shown
    shown.close()


def wait(overlay, until, seconds=5.0):
    import time
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "nothing happened"
        overlay.root.update()
        time.sleep(0.01)


def words(widget):
    own = [widget.cget("text")] if widget.winfo_class() == "Label" and widget.winfo_manager() else []
    return own + [w for child in widget.winfo_children() if child.winfo_manager() for w in words(child)]


def press(overlay, text):
    def find(widget):
        if widget.winfo_class() == "Label" and widget.cget("text") == text:
            return widget
        return next((hit for child in widget.winfo_children() if (hit := find(child))), None)

    label = find(overlay.panel)
    overlay.root.update()
    label.event_generate("<Button-1>")
    overlay.root.update()


def saved(overlay):
    return json.loads(overlay.app.config_path.read_text(encoding="utf-8"))


def test_from_start_to_stop(overlay):
    overlay.tap()
    assert {"반복 파밍", "반복 횟수", "시작"} <= set(words(overlay.panel)) and overlay.app.runner.mode is None
    press(overlay, "시작")
    wait(overlay, lambda: not overlay.starting)
    overlay.refresh()
    assert overlay.app.runner.mode == "farm" and overlay.panel is None and o.badge(overlay.state) == ("1/2판", "2웨이브 3턴")
    overlay.tap()  # only offers to stop
    assert overlay.asking and overlay.app.runner.mode == "farm"
    overlay.tap(stop=True)
    wait(overlay, lambda: overlay.panel)
    assert overlay.app.runner.mode is None
    assert words(overlay.panel) == ["반복 파밍", "직접 멈췄습니다", "전투 1판, 사과 0개 사용", "확인"]
    press(overlay, "확인")
    assert overlay.panel is None and not overlay.busy


def test_what_is_chosen_is_saved(overlay):
    overlay.tap()
    assert "최대 개수" not in words(overlay.panel)
    press(overlay, "금")
    assert {"최대 개수", "0개라서 먹지 않습니다"} <= set(words(overlay.panel))
    press(overlay, "인연 10 달성")
    press(overlay, "+")  # the first one is that of the runs
    assert saved(overlay) == {**CONFIG, "farm": {"runs": 3, "refill_apple": "gold"}, "policy": {"stop_on": ["bond10"]}}
    press(overlay, "스토리")
    assert "반복 횟수" not in words(overlay.panel) and overlay.mode == "story"
    press(overlay, "설정 열기")
    assert overlay.pages == ["http://here/#settings"]


def test_a_number_that_was_typed_counts_without_enter(overlay):
    overlay.tap()

    def entry(widget):
        return widget if widget.winfo_class() == "Entry" else next((e for c in widget.winfo_children() if (e := entry(c))), None)

    field = entry(overlay.panel)
    field.delete(0, "end")
    field.insert(0, "12")
    press(overlay, "시작")
    wait(overlay, lambda: not overlay.starting)
    assert saved(overlay)["farm"]["runs"] == 12


def test_a_broken_config_is_explained(overlay):
    overlay.app.config_path.write_text("{", encoding="utf-8")
    overlay.refresh()
    overlay.tap()
    assert "시작" not in words(overlay.panel) and any("설정 파일" in text for text in words(overlay.panel))
    overlay.app.config_path.write_text(json.dumps(CONFIG), encoding="utf-8")
    press(overlay, "다시 확인")
    assert "시작" in words(overlay.panel)


def test_it_hides_with_the_emulator(overlay):
    overlay._place()
    assert overlay.button.state() == "normal" and overlay.emulator.windows == [overlay.button]
    overlay.emulator.place = (0, 0, 0, 0)  # minimised
    overlay._place()
    assert overlay.button.state() == "withdrawn"
    overlay.emulator.place = FAR
    overlay._place()
    assert overlay.button.state() == "normal"
