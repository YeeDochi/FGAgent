"""Finding a quest among the drawn daily quests, and the way there."""
import cv2
import numpy as np
import pytest

from harness import daily_quests as dq
from harness.daily_quests import CLASSES, DailyWalk, Quest
from harness.executor import ScreenLost
from harness.vision import load_template
from test_account_scan import MenuPhone

COLOURS = {"embers": (3, 200, 170), "training": (39, 220, 120), "qp": (21, 250, 218)}
TODAY = [("embers", None, n) for n in (5, 10, 25, 40, 60)] + [
    ("training", c, n) for c in ("saber", "archer", "berserker") for n in (10, 25, 40, 60, 80)] + [
    ("qp", None, n) for n in (5, 10, 25, 40, 60)]
PITCH, FIRST = 281, 183


class DailyPhone(MenuPhone):
    """Terminal -> Chaldea Gate -> daily quests -> support screen."""

    ENTRIES = {**MenuPhone.ENTRIES, "terminal": {"entry_gate": 560}, "gate": {"entry_daily": 353}}

    def __init__(self, screen="daily", quests=TODAY, scrolled=0, half=0.0, **kw):
        super().__init__(screen, **kw)
        self.quests, self.at, self.half, self.opened, self.swipes = quests, scrolled, half, None, 0

    def _end(self):
        return max(0, PITCH * (len(self.quests) - 1) - 20)

    def _tops(self):
        return [(q, FIRST + PITCH * i - self.at) for i, q in enumerate(self.quests)]

    def screenshot(self):
        if self.screen == "support":
            image = np.full((720, 1280, 3), 90, np.uint8)
            sample = load_template("support_screen", "Kr")
            image[20 : 20 + sample.shape[0], 4 : 4 + sample.shape[1]] = sample[:, :, None]
            return cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_CUBIC)
        image = super().screenshot()
        if self.screen != "daily":
            return image
        title = image[:130].copy()
        for (kind, name, level), y in self._tops():
            if not 0 < y < 850 + 20:
                continue
            image[y : y + 215, 940:1840] = 200
            image[y : y + 99, 940:1840] = cv2.cvtColor(np.uint8([[COLOURS[kind]]]), cv2.COLOR_HSV2BGR)[0, 0]
            for sample, dy, dx in ((f"level_{level}", 40, 1728), *([(f"class_{name}", 60, 985)] if name else [])):
                s = dq._sample(sample)
                image[y + dy : y + dy + s.shape[0], dx : dx + s.shape[1]] = s[:, :, None]
        image[:130] = title
        if self.half:
            image[130:] = cv2.warpAffine(image[130:], np.float32([[1, 0, 0], [0, 1, self.half]]), (1920, 950))
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        if self.screen == "daily":
            self.at, self.swipes = min(self._end(), max(0, self.at + y1 - y2)), self.swipes + 1
        else:
            super().swipe(x1, y1, x2, y2, ms)

    def tap(self, x, y):
        top = (x, y) == dq.LIST_TOP
        if top and self.screen in ("daily", "terminal", "gate"):
            self.at = self.menu_y = 0
        elif self.screen == "daily" and (x, y) == dq.LIST_END:
            self.at = self._end()
        elif self.screen == "daily":
            self.opened = next(q for q, at in self._tops() if at < y < at + 215)
            self.screen = "support"
        else:
            super().tap(x, y)


@pytest.fixture(autouse=True)
def quests_open_the_support_screen(monkeypatch):
    monkeypatch.setitem(DailyPhone.ICONS, "terminal", dq.TERMINAL)


def walk_of(phone):
    return DailyWalk(phone, say=lambda text: None, sleep=lambda s: None)


@pytest.mark.parametrize("half", [0.0, 0.5])
def test_every_quest_in_view_is_read(half):
    phone, seen = DailyPhone(half=half), []
    for phone.at in range(0, PITCH * len(TODAY), PITCH):
        quests = dq.read_quests(phone.screenshot())
        assert 1 <= len(quests) <= 3
        seen.append(quests[0][:3])
    assert seen == TODAY


@pytest.mark.parametrize("ask,found", [
    (("embers",), ("embers", None, 60)), (("embers", None, 25), ("embers", None, 25)), (("qp",), ("qp", None, 60)),
    (("training", "archer"), ("training", "archer", 80)), (("training", "berserker", 10), ("training", "berserker", 10))])
@pytest.mark.parametrize("scrolled", [0, 2000])
def test_opens_the_right_quest(ask, found, scrolled):
    phone = DailyPhone(scrolled=scrolled)
    assert walk_of(phone).open(*ask)[:3] == found == phone.opened


@pytest.mark.parametrize("ask", [("training", "rider"), ("embers", None, 80), ("training", "saber", 5)])
def test_a_quest_that_is_not_there_today(ask):
    phone = DailyPhone()
    with pytest.raises(ValueError, match="no such daily quest"):
        walk_of(phone).open(*ask)
    assert phone.opened is None


def test_an_easier_quest_if_there_is_none_of_this_level():
    easiest = min(level for kind, _, level in TODAY if kind == "embers")
    for ask, found in ((80, 60), (39, 25), (60, 60)):
        phone = DailyPhone()
        assert walk_of(phone).open("embers", None, ask, True).level == found == phone.opened[2]
    with pytest.raises(ValueError, match="no such daily quest"):
        walk_of(DailyPhone()).open("embers", None, easiest - 1, True)


ALL_CLASSES = [q for q in TODAY if q[0] == "embers"] + [("training", c, n) for c in CLASSES for n in (10, 25, 40, 60, 80)] + [
    q for q in TODAY if q[0] == "qp"]


@pytest.mark.parametrize("ask,found", [
    (("qp",), 60), (("qp", None, 10), 10), (("qp", None, 80, True), 60), (("embers", None, 80, True), 60), (("embers",), 60)])
def test_a_long_list_is_not_scrolled_through(ask, found):
    """With the training grounds of all classes it took more than two minutes to find a quest for QP."""
    phone = DailyPhone(quests=ALL_CLASSES)
    assert walk_of(phone).open(*ask).level == found == phone.opened[2] and phone.opened[0] == ask[0]
    assert phone.swipes <= 6
    with pytest.raises(ValueError, match="no such daily quest"):
        phone = DailyPhone(quests=ALL_CLASSES)
        walk_of(phone).open(ask[0], None, 80)
    assert phone.swipes <= 6


def test_the_way_from_the_terminal():
    phone = DailyPhone("terminal", scrolled=500)
    assert walk_of(phone).open("embers").level == 60
    assert [s for s, *_ in phone.taps] == ["terminal", "gate"]  # nothing else was opened on the way


def test_an_unreadable_level_is_not_guessed(monkeypatch):
    monkeypatch.setattr(dq, "MIN_LEVEL", 1.01)
    phone = DailyPhone()
    with pytest.raises(ScreenLost, match="level"):
        walk_of(phone).open("embers")
    assert phone.opened is None


def test_says_so_if_the_support_screen_does_not_open():
    phone = DailyPhone()
    phone.tap = lambda x, y: None
    with pytest.raises(ScreenLost, match="did not open"):
        walk_of(phone).open("embers", None, 5)


def test_samples_do_not_look_alike():
    assert all(dq._sample(f"class_{c}").shape == (120, 130) for c in CLASSES)
    assert Quest("qp", None, 5, 1).kind in dq.KINDS
