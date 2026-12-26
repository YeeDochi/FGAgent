"""Going to a screen of the menus by its name."""
import cv2
import numpy as np
import pytest

from harness import account_walk as walk, party_setup, screens
from harness.executor import ScreenLost
from harness.face_cache import Face
from harness.list_scroll import Page
from harness.screens import RAISING, SCREENS, NotInList, ScreenWalk
from harness.spirit_list import Tile
from test_account_scan import MenuPhone
from test_harness import needs_faces

HERACLES = 47


class Phone(MenuPhone):
    """All screens of SCREENS. A list has the title of the screen that it belongs to, as in the game."""

    ENTRIES = {"enhance": {"entry_level": 240, "entry_skill": 455, "entry_ascension": 905, "entry_append": 1400},
               "my_room": {"entry_items": 935}}
    ICONS = MenuPhone.ICONS | {"terminal": walk.TERMINAL}
    chosen = False
    asleep = 0  # taps on MENU that come too early

    def _put(self, image, name, y=None):
        return super()._put(image, "title_level" if name == "title_level_list" else name.replace("ascension_list", "ascension"), y)

    def screenshot(self):
        image = super().screenshot()
        if self.screen in ("level", "ascension", "skill", "append") and not self.chosen:
            sample, (x, y) = walk._sample("no_servant"), screens.NO_SERVANT
            image[y - 50 : y + 50, x - 50 : x + 50] = sample[:, :, None]
        return image

    def tap(self, x, y):
        near = lambda p: abs(x - p[0]) < 60 and abs(y - p[1]) < 30
        if near(walk.MENU) and self.asleep:
            self.asleep -= 1
            return
        if self.screen in ("level", "ascension") and near(walk.CHOOSE_SERVANT):
            self.taps.append((self.screen, x, y))
            self.screen += "_list"
        elif self.screen in ("level", "ascension") and near(walk.CLOSE):
            self.screen, self.chosen = "enhance", False
        else:
            if self.screen in ("skill", "append") and near(walk.CLOSE):
                self.chosen = False
            super().tap(x, y)


@pytest.fixture
def phone(monkeypatch):
    def make(screen="terminal", cards=((HERACLES, 1), (HERACLES, 15), (2, 90)), sorting=(walk.BY_LEVEL, frozenset())):
        game = Phone(screen)
        game.sorting, game.cards, game.log = sorting, cards, []
        monkeypatch.setattr(walk, "find_tiles", lambda image, layout: game.screen.endswith("_list"))
        monkeypatch.setattr(screens, "find_tiles", lambda image, layout: game.screen.endswith("_list"))

        def sort(self, title, key, on=(), switches=walk.ENHANCE_SWITCHES):
            before, game.sorting = game.sorting, (key, frozenset(on))
            game.log.append(game.sorting)
            return before

        class Scroller:
            def __init__(self, device, layout, sleep, uncover=None):
                pass

            def pages(self):
                in_order = sorted(game.cards, key=lambda c: -c[1]) if game.sorting == (walk.BY_LEVEL, frozenset()) else game.cards
                return [Page(0, "picture", in_order)]

        def read(image, matcher, layout):
            cards = Scroller(None, layout, None).pages()[0].tiles
            return [Tile(0, n, 113 + 200 * n, 300, "gold", level, 50, face=Face(number, f"No.{number}", "saber", 4, ""))
                    for n, (number, level) in enumerate(cards)]

        def choose(self, x, y, tap=game.tap):
            if game.screen.endswith("_list") and y > 300:
                game.picked = Scroller(None, None, None).pages()[0].tiles[round((x / 1.3418 - 113 - screens.TILE_W / 2) / 200)]
                game.screen, game.chosen = game.screen.removesuffix("_list"), True
            else:
                tap(x, y)

        monkeypatch.setattr(ScreenWalk, "_set_sorting", sort)
        monkeypatch.setattr(ScreenWalk, "_direct", lambda self, order: False)
        monkeypatch.setattr(screens, "ListScroller", Scroller)
        monkeypatch.setattr(screens, "read_page", read)
        monkeypatch.setattr(type(game), "tap", lambda self, x, y: choose(self, x, y, lambda *a: Phone_tap(self, *a)))
        return game

    Phone_tap = Phone.tap
    return make


def going(game):
    return ScreenWalk(game, sleep=lambda s: None)


@pytest.mark.parametrize("start", ["terminal", "my_room", "items", "card", "level_list", "skill"])
@pytest.mark.parametrize("name", SCREENS)
def test_every_screen_is_reached_from_everywhere(phone, name, start):
    game = phone(start)
    assert going(game).open(name) == {"screen": name}
    assert walk.find(game.screenshot(), SCREENS[name].title) and not game.screen.endswith(("_bar", "_list"))


def test_a_tap_that_comes_too_early_is_done_again(phone):
    game = phone("terminal")
    game.asleep = 1
    going(game).open("enhance")
    assert game.screen == "enhance"
    game.asleep = 99
    with pytest.raises(ScreenLost, match="not reached"):
        going(game).open("terminal")


@pytest.mark.parametrize("name", RAISING)
def test_the_highest_card_of_the_servant_is_chosen(phone, name):
    smart = walk.BY_DATE, frozenset([walk.SMART_SORTING])
    game = phone(sorting=smart)
    assert going(game).open(name, "Heracles") == {"screen": name, "servant": "No.47", "level": 15}
    assert game.picked == (HERACLES, 15) and game.chosen
    assert game.sorting == smart and len(game.log) == 2  # the player's own order is back


def test_a_list_that_is_sorted_by_level_already_is_left_alone(phone):
    game = phone()
    going(game).open("servant_level", HERACLES)
    assert game.picked == (HERACLES, 15) and len(game.log) == 1


def test_a_certain_card_needs_no_sorting(phone):
    game = phone()
    assert going(game).open("servant_level", "Heracles", 1)["level"] == 1
    assert game.picked == (HERACLES, 1) and not game.log


def test_a_servant_that_is_not_there(phone):
    game = phone()
    with pytest.raises(NotInList, match="No.47 with level 60 is not in the list"):
        going(game).open("servant_level", "Heracles", 60)
    assert game.screen == "level_list" and not game.chosen


@needs_faces
@pytest.mark.parametrize("wrong", [("items", "Heracles"), ("servant_level", None, 5), ("servant_level", "nobody at all")])
def test_impossible_wishes_tap_nothing(phone, wrong):
    game = phone()
    with pytest.raises(ValueError):
        going(game).open(*wrong)
    assert not game.taps


def test_the_lists_of_the_game_screens():
    """A bonus of the day is written across the portraits of the level list."""
    assert screens.LEVEL_LIST.skills == 0 and screens.LEVEL_LIST.covered == (60, 114)
    assert walk.shows(np.dstack([cv2.copyMakeBorder(walk._sample("no_servant"), 560, 420, 246, 1574, cv2.BORDER_CONSTANT)] * 3),
                              "no_servant", screens.NO_SERVANT)
