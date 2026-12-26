"""Scrolling through a drawn list, turning what was read into a roster, and the way through the menus."""
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness import account_scan as scan, account_walk as walk
from harness import list_scroll, raising, spirit_list as sl
from harness.executor import ScreenLost
from harness.face_cache import Face
from harness.party_setup import CES, SERVANTS
from harness.roster_scanner import load_roster, save_roster
from harness.spirit_list import APPEND_LIST, SKILL_LIST, SPIRIT_LIST, Tile
from harness.vision import ASSETS
from samples import sample_picture


# -- scrolling ----------------------------------------------------------------------------------
class ListPhone:
    """A phone that shows a list of tiles and scrolls like the game.

    `short`: how many pixels the scroll bar stays away from its end. `same`: rows that look like the one before.
    """

    def __init__(self, layout, rows, scrolled=0.0, slide=list_scroll.SLIDE, ignored=(), *, short=0, has_bar=True, same=()):
        self.layout, self.rows, self.offset, self.slide, self.ignored = layout, rows, scrolled, slide, ignored
        self.short, self.has_bar = short, has_bar
        random = np.random.default_rng(1)
        self.portraits = []
        for r in range(rows):
            new = random.integers(0, 80, (layout.columns, 5, 5), np.uint8)  # darker than all metals
            self.portraits.append(self.portraits[-1] if r in same else [
                cv2.resize(p, (sl.TILE_W - 8, 140), interpolation=cv2.INTER_NEAREST)[..., None] for p in new])
        self.row = sl.PITCH_Y * layout.zoom
        self.first = layout.view[0] + (24 if layout is SPIRIT_LIST else 3)  # upper end of the first tile
        self.longest = max(0.0, self.first + rows * self.row - layout.view[1] + 10)
        self.moving, self.swipes = 0, []

    def screenshot(self):
        start, end = self.layout.view
        zoom = self.layout.zoom
        view = np.full((round(1080 / zoom), round(1920 / zoom), 3), (120, 90, 40), np.uint8)
        offset = self.offset + 7 * self.moving  # still sliding on the first look
        self.moving = max(0, self.moving - 1)
        for r in range(self.rows):
            y = round((self.first - offset) / zoom + sl.PITCH_Y * r)
            if y < -sl.TILE_H or y >= view.shape[0]:
                continue
            for c in range(self.layout.columns):
                x = round(view.shape[1] / 2 + self.layout.left / zoom + sl.PITCH_X * c)
                view[max(y, 0) : max(y + sl.TILE_H, 0), x : x + sl.TILE_W] = (60, 60, 60)
                part = view[max(y + 30, 0) : max(y + 170, 0), x + 4 : x + sl.TILE_W - 4]
                part[:] = self.portraits[r][c][140 - part.shape[0] if y < 0 else 0 :][: part.shape[0]]
                view[max(y + 181, 0) : max(y + 198, 0), x + 4 : x + 180] = sl.METALS["gold"]
        image = cv2.resize(view, (1920, 1080), interpolation=cv2.INTER_NEAREST)
        image[:start] = image[end:] = (120, 90, 40)
        bar = self.layout.bar_x
        image[start:end, 960 + bar.start - 6 : 960 + bar.stop + 6] = 30
        first, last = self.layout.bar_y
        last -= self.short if self.longest else 0
        self.bar_top = top = round(first + (last - first - 75) * min(1, offset / self.longest if self.longest else 0))
        if self.has_bar:
            image[top : top + 75 if self.longest else last, 960 + bar.start - 3 : 960 + bar.stop + 3] = 230
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        bar = self.layout.bar_x
        if x1 == x2 == 960 + (bar.start + bar.stop) / 2:  # on the scroll bar
            assert abs(y1 - self.bar_top - 35) <= 5
            self.offset = max(0.0, self.offset - (y1 - y2) * self.longest / (self.layout.bar_y[1] - self.layout.bar_y[0] - 75))
            return
        assert x1 == x2 == 960 + self.layout.swipe_x and self.layout.view[0] < min(y1, y2) and max(y1, y2) < 1080
        by = y1 - y2
        if len(self.swipes) in self.ignored:
            return self.swipes.append(0)
        self.offset = float(np.clip(self.offset + by + np.sign(by) * self.slide, 0, self.longest))
        self.moving = 1
        self.swipes.append(by)


@pytest.mark.parametrize("slide", [0, list_scroll.SLIDE, 45])
@pytest.mark.parametrize("layout, rows, scrolled", [
    (SPIRIT_LIST, 14, 1200), (SPIRIT_LIST, 3, 0), (SKILL_LIST, 11, 900), (SKILL_LIST, 2, 0),
    (APPEND_LIST, 5, 0), (SERVANTS, 9, 1100), (SERVANTS, 2, 0), (CES, 9, 0), (CES, 12, 1900)])
def test_every_row_is_seen_and_known_by_its_number(layout, rows, scrolled, slide):
    phone, seen = ListPhone(layout, rows, scrolled, slide), set()
    for page in list_scroll.ListScroller(phone, layout, sleep=lambda s: None).pages():
        for t in page.tiles:
            row = page.first_row + t.row
            assert abs((phone.first - phone.offset) / layout.zoom + sl.PITCH_Y * row - t.y) <= 3
            seen.add(row)
    assert seen == set(range(rows))


def rows_seen(phone, layout):
    seen = set()
    for page in list_scroll.ListScroller(phone, layout, sleep=lambda s: None).pages():
        for t in page.tiles:
            row = page.first_row + t.row
            assert abs((phone.first - phone.offset) / layout.zoom + sl.PITCH_Y * row - t.y) <= 3
            seen.add(row)
    return seen


@pytest.mark.parametrize("rows", [1, 4, 5, 6, 8, 11])
@pytest.mark.parametrize("phone", [{}, {"short": 25}, {"has_bar": False}], ids=["usual", "short bar", "no bar"])
def test_the_end_is_found_on_every_phone(rows, phone):
    """The scroll bar of a real phone ended higher, and the scan never came to an end there."""
    phone = ListPhone(SPIRIT_LIST, rows, **phone)
    assert rows_seen(phone, SPIRIT_LIST) == set(range(rows))
    assert phone.swipes.count(0) == 0 and len(phone.swipes) < 3 * rows + 6


@pytest.mark.parametrize("phone", [{"short": 25}, {"has_bar": False}], ids=["short bar", "no bar"])
def test_an_ignored_swipe_is_not_the_end_without_the_scroll_bar(phone):
    for ignored in ({2}, {2, 3}, {3, 4, 5}):
        assert rows_seen(ListPhone(SPIRIT_LIST, 11, ignored=ignored, **phone), SPIRIT_LIST) == set(range(11))
    with pytest.raises(ScreenLost, match="not its end"):
        rows_seen(ListPhone(SPIRIT_LIST, 11, ignored=range(3, 99), **phone), SPIRIT_LIST)


def test_rows_that_look_the_same_are_counted_by_the_scroll_bar():
    embers = range(3, 9)
    for short in 0, 25:
        assert rows_seen(ListPhone(SPIRIT_LIST, 11, same=embers, short=short), SPIRIT_LIST) == set(range(11))
    # Without it nobody can tell
    with pytest.raises(ScreenLost, match="not clear"):
        rows_seen(ListPhone(SPIRIT_LIST, 11, same=embers, has_bar=False), SPIRIT_LIST)


@pytest.mark.parametrize("scrolled, ignored", [(0, {4, 5, 6}), (700, {0, 1, 5}), (0, {1, 2})])
def test_ignored_swipes_are_not_the_end_of_the_list(scrolled, ignored):
    phone = ListPhone(SPIRIT_LIST, 14, scrolled, ignored=ignored)
    pages = list(list_scroll.ListScroller(phone, SPIRIT_LIST, sleep=lambda s: None).pages())
    assert {p.first_row + t.row for p in pages for t in p.tiles} == set(range(14)) and 0 in phone.swipes


def test_a_list_that_stops_moving_is_not_taken_for_complete():
    phone = ListPhone(SPIRIT_LIST, 14, ignored=range(4, 99))
    with pytest.raises(ScreenLost, match="not its end"):
        list(list_scroll.ListScroller(phone, SPIRIT_LIST, sleep=lambda s: None).pages())


def test_nothing_is_swiped_where_there_is_no_list():
    phone = ListPhone(SPIRIT_LIST, 10)
    with pytest.raises(ScreenLost):
        next(list_scroll.ListScroller(phone, SKILL_LIST, sleep=lambda s: None).pages())
    assert phone.swipes == []


# -- the cards of a scan ------------------------------------------------------------------------
def card(number, level=1, most=90, **more):
    face = Face(number, f"S{number}", "saber", 5, "") if number is not None else None
    return Tile(0, 0, 0, 0, "gold", level=level, max_level=most, face=face, **more)


EMBER = card(0, 1, 1, material="ember", class_name="ALL")
UNCLEAR = card(None, None, None, runner_up="Somebody")


def pages(cards, columns=8, rows=3, step=2):
    """As the scroller would see them: some rows are on two pages."""
    grid = [cards[i : i + columns] for i in range(0, len(cards), columns)]
    for first in range(0, len(grid), step):
        yield first, [replace(t, row=r, column=c) for r, row in enumerate(grid[first : first + rows])
                      for c, t in enumerate(row)]


CARDS = [card(2, 90), card(37, 80), card(2, 1), card(77, 1), *[EMBER] * 17, card(37, 1, 1, material="np_up")]


def test_cards_are_put_together_in_order():
    cards = scan.collect(pages(CARDS), total=22)
    assert [(t.face.collection_no, t.level) for t in cards.values()] == [(t.face.collection_no, t.level) for t in CARDS]
    assert {n: len(c) for n, c in scan.servants_of(cards).items()} == {2: 2, 37: 1, 77: 1}
    assert scan.count_materials(cards) == {"embers": {"5*/ALL": 17}, "fous": {}, "np_up": {"37": 1}}


def test_an_incomplete_or_contradicting_scan_is_refused():
    with pytest.raises(scan.ScanError, match="the game says 23"):
        scan.collect(pages(CARDS), total=23)
    with pytest.raises(scan.ScanError, match="not seen, the first in row 2"):
        scan.collect([p for p in pages(CARDS, rows=1, step=1) if p[0] != 1])
    other = [*CARDS[:16], card(5), *CARDS[17:]]
    with pytest.raises(scan.ScanError, match="read in two ways, e.g. row 3, column 1"):
        scan.collect([*pages(CARDS), *pages(other)])
    with pytest.raises(scan.ScanError, match="1 cards are not certain, e.g. row 1, column 1: not certain .Somebody"):
        scan.collect(pages([UNCLEAR, *CARDS]))
    with pytest.raises(scan.ScanError, match="empty"):
        scan.collect([])


def test_what_one_page_left_open_comes_from_another():
    half = replace(EMBER, class_name="")
    cards = scan.collect([(0, [replace(half, column=0), replace(card(5, None, None), column=1)]),
                          (0, [replace(EMBER, column=0), replace(card(5, 60, 80), column=1)]),
                          (0, [replace(half, column=0), replace(UNCLEAR, column=1)])])
    assert cards[0].class_name == "ALL" and (cards[1].face.collection_no, cards[1].level, cards[1].max_level) == (5, 60, 80)
    with pytest.raises(scan.ScanError, match="not certain"):
        scan.collect([(0, [half]), (0, [half])])
    with pytest.raises(scan.ScanError, match="two ways"):
        scan.collect([(0, [EMBER]), (0, [replace(EMBER, class_name="saber")])])


def test_materials_may_be_unclear_if_only_servants_matter():
    cards = scan.collect(pages([*CARDS[:4], UNCLEAR]), servants_only=True)
    assert len(cards) == 4


def test_unread_skill_levels_are_refused():
    row = [card(n, skill_levels=(1, 0, 0)) for n in (2, 37, 77, 5)]
    assert len(scan.collect(pages([*row, card(6, skill_levels=(1, 1, 1))], 5), layout=SKILL_LIST)) == 5
    with pytest.raises(scan.ScanError, match="not certain, e.g. row 1, column 5"):
        scan.collect(pages([*row, card(6)], 5), layout=SKILL_LIST)


# -- into the roster ----------------------------------------------------------------------------
def scans(level, np_level, skills):
    return [scan.collect(pages(c)) for c in (level, np_level)] + [scan.collect(pages(skills, 5), layout=SKILL_LIST)]


def test_the_best_card_of_a_servant_counts(tmp_path):
    from trismegistus import orchestrator

    path = tmp_path / "roster.json"
    save_roster(path, {**load_roster(path), "servants": [{"name": "Mash Kyrielight", "level": 80, "append2": 10}]})
    level = [card(37, 90), card(37, 1), card(434, 1), EMBER]
    np_level = [card(37, 2, 5), card(434, 1, 5), card(37, 1, 5)]
    skills = [card(37, 1, skill_levels=(1, 0, 0)), card(37, 90, skill_levels=(10, 4, 0)), card(434, skill_levels=(1, 0, 0))]
    append = scan.collect(pages([card(37, 90, skill_levels=(0, 7, 0, 0, 1)), card(37, 1, skill_levels=(0,) * 5),
                                 card(434, skill_levels=(0,) * 5)], 6), layout=APPEND_LIST)
    roster = scan.merge_into_roster(load_roster(path), *scans(level, np_level, skills), append)
    kept, new = roster["servants"]
    assert kept["append2"] == 10 and roster["_not_in_last_scan"] == ["Mash Kyrielight"]
    assert (new["level"], new["np_level"], new["skill_levels"], new["_locked_skills"], new["_cards"]) == (90, 2, [10, 4, 1], [3], 2)
    assert (new["append2"], new["append5"], new["_append_skills"]) == (7, 1, [0, 7, 0, 0, 1])
    assert [(s["collection_no"], s["level"]) for s in roster["_unsupported_servants"]] == [(434, 1)]
    assert roster["_materials"]["embers"] == {"5*/ALL": 1}
    save_roster(path, roster)
    assert len(orchestrator.load_account(str(path))[0]) == 2


def test_scans_of_different_lists_are_not_mixed():
    with pytest.raises(scan.ScanError, match="same cards of 1 servants, e.g. No.77"):
        scan.merge_into_roster({"servants": []}, *scans([card(37), card(77)], [card(37)], [card(37, skill_levels=(1, 1, 1))])[:2])


# -- the way through the menus ------------------------------------------------------------------
class MenuPhone:
    """The menus as far as the scan goes: titles, buttons and lists are where the game has them."""

    ENTRIES = {"enhance": {"entry_skill": 455, "entry_append": 1400}, "my_room": {"entry_items": 935}}  # height, not scrolled
    NEXT = (1539, 794), 0.82
    WAYS = {"map": "to_terminal", "quests": "close_list"}  # screens of the story, without a title that is known
    ICONS = {"formation": walk.FORMATION, "enhance": walk.ENHANCE, "my_room": walk.MY_ROOM}

    def __init__(self, screen="formation", dead=()):
        self.screen, self.order, self.picked, self.menu_y, self.dead, self.taps = screen, "sort_level", None, 0, dead, []
        self.notices, self.helps, self.news = 0, 0, 0  # login bonuses, and explanations and news with an X, in front of all
        self.tab, self.sizes = walk.CE_TAB, {walk.SERVANT_TAB: 8, walk.CE_TAB: 6}  # icons in a row
        self.sizes |= {"skill_list": 5, "append_list": 6}  # of the lists to choose a servant from, which have three sizes
        self.chosen = False  # whether a servant is on the screen that raises one
        self.windows = {}  # screen -> where its first visit opens a window: the middle of its X, and how large that is
        self.pages = 0  # of these windows before the one with the X. They have a button for the next page

    def _put(self, image, name, y=None):
        sample = walk._sample(name)
        x0, y0 = walk.PLACES[name] or (min(1510 - sample.shape[1] // 2, 1715 - sample.shape[1]), y - sample.shape[0] // 2)
        if y0 >= 0 and y0 + sample.shape[0] <= 1080:
            image[y0 : y0 + sample.shape[0], x0 : x0 + sample.shape[1]] = sample[:, :, None]

    def screenshot(self):
        image = np.full((1080, 1920, 3), 90, np.uint8)
        if self.screen == "sort":
            self._put(image, "sort_dialog")
            return image
        if self.screen in self.WAYS:
            self._put(image, self.WAYS[self.screen])
            return image
        self._put(image, "title_" + {"skill_list": "skill", "append_list": "append"}.get(self.screen, self.screen).removesuffix("_bar"))
        if self.screen == "card":
            self._put(image, self.order)
            for x, y in walk.SERVANT_TAB, walk.CE_TAB:
                image[y - 45 : y + 45, x - 124 : x + 124] = (40, 90, 220) if (x, y) == self.tab else (200, 90, 20)
        if self.screen.endswith("_bar"):
            self._put(image, "menu_close")
        for name, y in self.ENTRIES.get(self.screen, {}).items():
            self._put(image, name, y - self.menu_y)
        if self.notices:
            self._put(image, "notice_close")
        if self.news:
            self._put(image, "news_close")
        if self.helps:
            self._put(image, "help_close")
        if self.screen in ("skill", "append") and not self.chosen:
            sample = walk._sample("no_servant")
            (x, y), (h, w) = walk.NO_SERVANT, sample.shape
            image[y - h // 2 : y - h // 2 + h, x - w // 2 : x - w // 2 + w] = sample[..., None]
        if self.screen in self.windows:
            image[:] = image // 4  # what is under a window is dark
            if self.pages:
                put_cross(image, *self.NEXT, "help_next")
            else:
                put_cross(image, *self.windows[self.screen])
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        assert self.screen in self.ENTRIES
        self.menu_y = min(900, max(0, self.menu_y + y1 - y2))

    def tap(self, x, y):
        self.taps.append((self.screen, x, y))
        near = lambda p: abs(x - p[0]) < 60 and abs(y - p[1]) < 30
        if self.screen in self.dead:
            return
        if self.screen in self.windows and self.pages:
            self.pages -= near(self.NEXT[0])
            return
        if self.screen in self.windows:  # a tap beside its X does nothing
            if near(self.windows[self.screen][0]):
                del self.windows[self.screen]
            return
        if self.helps:
            assert near((1869, 51))
            self.helps -= 1
            return
        if self.news:
            assert near((1726, 72))
            self.news -= 1
            return
        if self.notices:
            assert near(walk.NOTICE_CLOSE)
            self.notices -= 1
            return
        if self.screen in ("terminal", *self.ICONS) and near(walk.MENU):
            self.screen += "_bar"
        elif self.screen.endswith("_bar"):
            self.screen, self.menu_y = next((s for s, at in self.ICONS.items() if near(at)), "lost"), 0
        elif self.screen == "formation" and near(walk.SPIRIT_ORIGINS):
            self.screen = "card"
        elif self.screen in self.ENTRIES:
            hit = [n for n, at in self.ENTRIES[self.screen].items() if near((1510, at - self.menu_y))]
            self.screen = hit[0].removeprefix("entry_") if hit else "lost"
        elif self.screen == "card" and near(walk.SORT):
            self.screen = "sort"
        elif self.screen == "sort":
            self.picked = next((n for n, p in walk.SORT_BY.items() if near(p)), self.picked)
            if near(walk.SORT_OK):
                self.screen, self.order = "card", self.picked
        elif self.screen in ("skill", "append") and near(walk.CHOOSE_SERVANT):
            self.screen += "_list"
        elif near(walk.CLOSE):
            self.screen = {"card": "formation", "party": "formation", "skill": "enhance", "append": "enhance", "items": "my_room",
                           "map": "terminal", "quests": "map"}.get(
                self.screen, self.screen.removesuffix("_list"))
        elif self.screen in self.sizes and near(walk.GRID):
            most = 5 if self.screen == "skill_list" else 6
            self.sizes[self.screen] = most + (self.sizes[self.screen] - most + 1) % 3
        elif self.screen == "card" and near(walk.GRID):
            self.sizes[self.tab] = {5: 6, 6: 7, 7: 8, 8: 5}[self.sizes[self.tab]]
        else:
            assert self.screen == "card"
            self.tab = next(t for t in (walk.SERVANT_TAB, walk.CE_TAB) if near(t))


def put_cross(image, middle, size=1.0, name="help_close"):
    """The X of a window, with a light frame below it"""
    sample = cv2.resize(walk._sample(name), None, fx=size, fy=size, interpolation=cv2.INTER_CUBIC)
    (x, y), (h, w) = middle, sample.shape
    image[y + 60 : 1000, 300 : x] = 225
    image[y - h // 2 : y - h // 2 + h, x - w // 2 : x - w // 2 + w] = sample[..., None]


TITLES = [n for n in walk.PLACES if n.startswith("title_")]


def titles_on(image):
    return [n for n in TITLES if walk.find(image, n)]


@pytest.mark.parametrize("title", ["terminal", "formation", "items"])
def test_titles_of_the_first_part_of_the_story(title):
    image = np.full((1080, 1920, 3), 90, np.uint8)
    image[0:110, 1100:1920] = sample_picture(f"part1_{title}.png")
    assert titles_on(image) == [f"title_{title}"]


@pytest.mark.parametrize("title", TITLES)
def test_only_the_title_that_is_there_is_found(title):
    """Some end with the same word, e.g. those of Formation and Party Setup."""
    image = np.full((1080, 1920, 3), 90, np.uint8)
    sample, (x, y) = walk._sample(title), walk.PLACES[title]
    image[y : y + sample.shape[0], x : x + sample.shape[1]] = sample[:, :, None]
    assert titles_on(image) == [title]
    cv2.putText(image, "small text beside it", (x + walk.LETTERS[title][0][0] - 420, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255,) * 3, 3)
    assert titles_on(image) == [title]


@pytest.fixture
def menu_phone(monkeypatch):
    def make(*args):
        phone = MenuPhone(*args)
        monkeypatch.setattr(walk, "find_tiles", lambda image, layout: (
            phone.screen not in phone.windows and (
                phone.screen.endswith("_list") and phone.sizes[phone.screen] == layout.columns if layout.skills else
                phone.sizes[phone.tab] == layout.columns)))
        return phone
    return make


@pytest.mark.parametrize("notices", [1, 5])
def test_login_bonuses_are_closed_first(monkeypatch, menu_phone, notices):
    phone = menu_phone("terminal")
    phone.notices = notices
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert phone.screen == "formation" and not phone.notices


def test_the_news_are_closed_first(menu_phone):
    phone = menu_phone("terminal")
    phone.news, phone.notices = 1, 2
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert phone.screen == "formation" and not phone.news and not phone.notices


def test_a_notice_that_does_not_close_ends_the_walk(menu_phone):
    phone = menu_phone("terminal")
    phone.notices = 999
    with pytest.raises(ScreenLost):
        walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert len(phone.taps) <= walk.MAX_NOTICES + 1


@pytest.mark.parametrize("start", ["formation", "card", "enhance", "append_list", "map", "quests"])
def test_the_walk_opens_every_list_once(monkeypatch, menu_phone, start):
    phone, seen = menu_phone(start), []

    def read(self, name, layout=SPIRIT_LIST, servants_only=False):
        assert phone.tab == walk.SERVANT_TAB
        seen.append((phone.screen, phone.order, layout.columns, servants_only))
        return name

    monkeypatch.setattr(walk.AccountWalk, "_scan", read)
    monkeypatch.setattr(walk.AccountWalk, "_check_account", lambda self, cards: seen.append(cards))
    monkeypatch.setattr(walk.AccountWalk, "_scan_newest", lambda self, known, cards: (
        seen.append((phone.screen, cards)), ("newest", ("sorted", ())))[1])
    monkeypatch.setattr(walk.AccountWalk, "_set_sorting", lambda self, title, *before: seen.append((title, *before)))
    cards = walk.AccountWalk(phone, sleep=lambda s: None).servants()
    assert seen == [("card", "sort_level", 8, False), "by_level", ("card", "sort_np", 8, True),
                    ("skill_list", scan.NEWEST), ("title_skill", "sorted", ()),
                    ("skill_list", "sort_level", 5, False), ("append_list", "sort_level", 6, False)]
    assert cards == {k: k for k in ("by_level", "by_np", "newest", "by_skill", "by_append")}
    assert phone.screen == "enhance" and phone.order == "sort_level"


@pytest.mark.parametrize("start", ["card", "enhance"])
def test_craft_essences_are_read_from_their_tab_with_eight_in_a_row(monkeypatch, menu_phone, start):
    phone = menu_phone(start)
    phone.tab = walk.SERVANT_TAB
    monkeypatch.setattr(walk, "ce_matcher", lambda: "faces of craft essences")
    monkeypatch.setattr(walk.AccountWalk, "_scan", lambda self, name, matcher: (phone.tab, phone.sizes[phone.tab], matcher))
    assert walk.AccountWalk(phone, sleep=lambda s: None).ces() == (walk.CE_TAB, 8, "faces of craft essences")
    phone = menu_phone(start)
    monkeypatch.setattr(walk, "find_tiles", lambda image, layout: False)  # e.g. a filter that leaves nothing
    with pytest.raises(ScreenLost, match="eight icons"):
        walk.AccountWalk(phone, sleep=lambda s: None).ces()


def test_only_the_tops_of_the_lists_are_read(monkeypatch, menu_phone):
    phone, done = menu_phone("terminal"), []
    sorting = {"skill_list": "smart", "append_list": "smart", "card": "sort_level"}

    def set_sorting(self, title, key, on=(), switches=walk.ENHANCE_SWITCHES):
        before, sorting[phone.screen] = sorting[phone.screen], key
        return before, on

    def top(self, name, title, key, layout=SPIRIT_LIST, switches=walk.ENHANCE_SWITCHES):
        done.append((phone.screen, key, layout.columns))
        return {0: card(2, 90)}, set_sorting(self, title, key)

    monkeypatch.setattr(walk.AccountWalk, "_set_sorting", set_sorting)
    monkeypatch.setattr(walk.AccountWalk, "_scan_top", top)
    monkeypatch.setattr(walk.AccountWalk, "_scan_newest", lambda self, known: (
        done.append((phone.screen, known)), (known, None))[1])
    reader = walk.AccountWalk(phone, sleep=lambda s: None)
    reader.saved = {"servants": [], "_newest": [7, 8]}
    assert set(reader.changes()) == {"newest", "by_skill", "by_append", "by_np"}
    assert done == [("skill_list", walk.BY_LEVEL, 5), ("skill_list", [7, 8]), ("append_list", walk.BY_LEVEL, 6), ("card", walk.BY_NP, 8)]
    assert sorting == {"skill_list": "smart", "append_list": "smart", "card": "sort_level"}
    done.clear()
    reader.saved = {"servants": [{"name": "Arash", "level": 60, "_cards": 1}]}
    with pytest.raises(walk.OtherAccount):
        reader.changes()
    assert len(done) == 1 and sorting["skill_list"] == "smart"


def test_an_explanation_is_closed_by_its_x(menu_phone):
    phone = menu_phone("terminal")
    phone.helps = 2
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert phone.screen == "formation" and not phone.helps
    phone.helps = 999
    with pytest.raises(ScreenLost, match="does not close"):
        walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_enhance", walk.ENHANCE)
    assert phone.helps >= 999 - walk.MAX_PAGES - 1


def test_a_window_that_does_not_close_ends_it():
    phone = MenuPhone("formation")
    phone.windows = {"formation": ((1698, 43), 0.88)}
    phone.tap = lambda x, y: phone.taps.append((x, y))
    with pytest.raises(ScreenLost, match="does not close"):
        walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_enhance", walk.ENHANCE)
    assert len(phone.taps) == walk.MAX_PAGES


class SortPhone:
    """A list and its sort dialog. An explanation with two pages comes up right before one of the taps, and takes it."""

    def __init__(self, before_tap):
        self.is_open, self.key, self.on, self.pages, self.before_tap, self.taps = False, walk.BY_LEVEL, {walk.SMART_SORTING}, 0, before_tap, 0
        self.saved = self.key, self.on

    def screenshot(self):
        image = np.full((1080, 1920, 3), 60, np.uint8)
        if self.pages:
            put_cross(image, *((1698, 43), 0.88) if self.pages == 1 else (*MenuPhone.NEXT, "help_next"))
            return image
        name = "sort_dialog" if self.is_open else "title_skill"
        sample, (x, y) = walk._sample(name), walk.PLACES[name]
        image[y : y + sample.shape[0], x : x + sample.shape[1]] = sample[..., None]
        if self.is_open:
            image[self.key[1] - 40 : self.key[1] + 40, self.key[0] - 120 : self.key[0] + 120] = 240
            for x, y in self.on:
                image[y - 30 : y + 30, x - 42 : x + 42] = 250, 160, 20
        return image

    def tap(self, x, y):
        near = lambda p: abs(x - p[0]) < 30 and abs(y - p[1]) < 30
        if self.pages:
            self.pages -= near(MenuPhone.NEXT[0] if self.pages == 2 else (1698, 43))
            return
        self.taps += 1
        if self.taps == self.before_tap:
            self.pages = 2
        elif not self.is_open:
            assert near(walk.SORT)
            self.is_open, (self.key, self.on) = True, self.saved
        elif near(walk.SORT_OK):
            self.is_open, self.saved = False, (self.key, self.on)
        elif near(walk.SMART_SORTING):
            self.on = self.on ^ {walk.SMART_SORTING}
        else:
            self.key = next(k for k in walk.SORT_KEYS if near(k))


@pytest.mark.parametrize("before_tap", range(6))
def test_the_list_is_sorted_whenever_a_window_comes_up(before_tap):
    phone = SortPhone(before_tap)
    before = walk.AccountWalk(phone, sleep=lambda s: None)._set_sorting("title_skill", walk.BY_DATE)
    assert before == (walk.BY_LEVEL, {walk.SMART_SORTING})
    assert not phone.is_open and phone.saved == (walk.BY_DATE, set())


@pytest.mark.parametrize("pages", [1, 2, 7])
def test_an_explanation_of_several_pages_is_read_to_its_end(menu_phone, pages):
    phone = menu_phone("terminal")
    phone.windows, phone.pages = {"enhance": ((1698, 43), 0.88)}, pages
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_enhance", walk.ENHANCE)
    assert phone.screen == "enhance" and not phone.windows and not phone.pages


@pytest.mark.parametrize("middle, size", [((1539, 794), 0.82), ((1748, 968), 1.0), ((1700, 900), 0.92)])
def test_the_button_for_the_next_page_is_found_at_any_size(middle, size):
    image = np.random.default_rng(1).integers(20, 90, (1080, 1920, 3)).astype(np.uint8)
    assert walk.find_close(image) is None
    put_cross(image, middle, size, "help_next")
    x, y = walk.find_close(image)
    assert abs(x - middle[0]) <= 3 and abs(y - middle[1]) <= 3


@pytest.mark.parametrize("name", ["help_close", "news_close"])
@pytest.mark.parametrize("middle, size", [((1698, 43), 0.88), ((1910, 49), 1.0), ((1500, 300), 1.25), ((1100, 520), 0.7), ((1647, 227), 1.4)])
def test_the_x_of_a_window_is_found_anywhere(name, middle, size):
    image = np.random.default_rng(1).integers(40, 120, (1080, 2100, 3), np.uint8)
    assert walk.find_close(image, with_button=True) is None
    put_cross(image, middle, size, name)
    x, y = walk.find_close(image)
    assert abs(x - middle[0]) <= 4 and abs(y - middle[1]) <= 4
    assert walk.find_close(image // 4) is None  # it is under another window


def test_a_button_closes_a_window_only_where_nothing_can_be_lost(menu_phone):
    image = np.full((1080, 1920, 3), 60, np.uint8)
    sample = walk._sample("notice_close")
    h, w = sample.shape
    image[20 : 20 + h, 40 : 40 + w] = sample[..., None]  # it leaves a menu
    assert walk.find_close(image, with_button=True) is None
    image[862 - h // 2 : 862 - h // 2 + h, 960 - w // 2 : 960 - w // 2 + w] = sample[..., None]
    assert walk.find_close(image) is None and walk.find_close(image, with_button=True) == (960, 862)
    assert walk.AccountWalk.closes_dialogs and not raising.RaiseWalk.closes_dialogs and not walk.MenuWalk.closes_dialogs


@pytest.mark.parametrize("screen", ["enhance", "skill", "skill_list", "append", "formation", "card", "items", "my_room"])
def test_a_new_account_sees_an_explanation_on_every_screen(monkeypatch, menu_phone, screen):
    """The one of the Enhance menu has its X where nobody looked for it, and the scan ended there."""
    phone = menu_phone("terminal")
    phone.windows = {screen: ((1698, 43), 0.88)}
    monkeypatch.setattr(walk.AccountWalk, "_scan", lambda self, name, *a, **k: phone.screen)
    monkeypatch.setattr(walk.AccountWalk, "_check_account", lambda self, cards: None)
    monkeypatch.setattr(walk.AccountWalk, "_scan_newest", lambda self, known, cards: ("newest", ("sorted", ())))
    monkeypatch.setattr(walk.AccountWalk, "_set_sorting", lambda self, *a, **k: None)
    monkeypatch.setattr(walk.AccountWalk, "_read_qp", lambda self: 5)
    monkeypatch.setattr(walk, "scan_items", lambda *a, **k: phone.screen)
    reader = walk.AccountWalk(phone, sleep=lambda s: None)
    assert reader.servants() == {"by_level": "card", "by_np": "card", "newest": "newest", "by_skill": "skill_list",
                                 "by_append": "append_list"}
    assert reader.resources() == {"qp": 5, "items": "items"}
    assert not phone.windows


@pytest.mark.parametrize("skills, appends", [(5, 6), (6, 7), (7, 8)])
def test_the_lists_of_the_enhance_menu_get_their_size_too(monkeypatch, menu_phone, skills, appends):
    phone, seen = menu_phone("enhance"), []
    phone.sizes |= {"skill_list": skills, "append_list": appends}
    for entry, title, layout in (("entry_skill", "title_skill", SKILL_LIST), ("entry_append", "title_append", APPEND_LIST)):
        reader = walk.AccountWalk(phone, sleep=lambda s: None)
        reader._to_menu("title_enhance", walk.ENHANCE)
        reader._enter(entry, title)
        reader._open_servants(title, layout)
        seen.append((phone.screen, phone.sizes[phone.screen]))
    assert seen == [("skill_list", 5), ("append_list", 6)]


@pytest.mark.parametrize("after", [0, 1, 3])
@pytest.mark.parametrize("name, middle, size", [("help_close", (1698, 43), 0.88), ("news_close", (1500, 200), 1.2)])
def test_a_window_that_opens_while_a_list_is_read_is_closed(after, name, middle, size):
    phone = ListPhone(SPIRIT_LIST, 14)
    screenshot = phone.screenshot

    def covered():
        image = screenshot()
        if len(phone.swipes) == after and not phone.taps:
            image[:] = image // 4
            put_cross(image, middle, size, name)
        return image

    def tap(x, y):
        assert abs(x - middle[0]) < 20 and abs(y - middle[1]) < 20
        phone.taps.append((x, y))

    phone.taps, phone.tap, phone.screenshot = [], tap, covered
    reader = walk.MenuWalk(phone, sleep=lambda s: None)
    scroller = list_scroll.ListScroller(phone, SPIRIT_LIST, sleep=lambda s: None, uncover=reader._uncover)
    rows = {page.first_row + t.row for page in scroller.pages() for t in page.tiles}
    assert rows == set(range(14)) and len(phone.taps) == 1


@pytest.mark.parametrize("start", ["terminal", "my_room", "items", "skill_list"])
def test_resources_are_read_from_two_menus(monkeypatch, menu_phone, start):
    phone, looks = menu_phone(start), []

    def number(image, x, y):
        looks.append(phone.screen)
        return {1: None, 2: 14, 3: 149}.get(len(looks), 149872840)  # still fading in

    monkeypatch.setattr(walk, "read_count", number)
    monkeypatch.setattr(walk, "scan_items", lambda *a, **k: phone.screen)
    assert walk.AccountWalk(phone, sleep=lambda s: None).resources() == {"qp": 149872840, "items": "items"}
    assert set(looks) == {"skill"} and phone.screen == "my_room"
    monkeypatch.setattr(walk, "read_count", lambda *a: None)
    with pytest.raises(scan.ScanError, match="QP"):
        walk.AccountWalk(phone, sleep=lambda s: None).resources()


def ce(number, name, rarity, level, most):
    return Tile(0, 0, 0, 0, "gold", level, most, face=Face(number, name, "", rarity, "f.png"), score=1)


def test_craft_essences_in_the_roster():
    roster = {"servants": [], "ces": ["golden_sumo"], "_ces": [1]}
    scan.merge_ces(roster, dict(enumerate([
        ce(34, "컬라이더스코프", 5, 1, 20), ce(34, "컬라이더스코프", 5, 100, 100), ce(34, "컬라이더스코프", 5, 60, 60),
        ce(261, "골든 스모", 5, 80, 80), ce(48, "검은 성배", 5, 30, 40), ce(9, "이름 없음", 4, 1, 80), ce(8, "셋", 3, 1, 20),
        ce(2159, "EXP 카드", 4, 1, 1)])))
    assert roster["_ce_exp"] == {"4*": 1}
    assert roster["ces"] == ["kaleidoscope", "kaleidoscope_mlb", "kaleidoscope", "black_grail"]  # Golden Sumo is not MLB
    first, *others = roster["_ces"]
    assert first == {"collection_no": 34, "name": "컬라이더스코프", "rarity": 5, "copies": 3, "limit_breaks": 4, "level": 100,
                     "mlb_copies": 1}
    assert [(c["collection_no"], c["limit_breaks"]) for c in others] == [(261, 3), (48, 1), (9, 4), (8, 0)]
    with pytest.raises(scan.ScanError, match="does not exist"):
        scan.merge_ces({}, {0: ce(34, "컬라이더스코프", 5, 1, 50)})


def test_the_simulator_knows_the_keys_of_the_craft_essences():
    from simulator import CRAFT_ESSENCES

    assert {k for keys in scan.SIMULATED_CES.values() for k in keys if k} == set(CRAFT_ESSENCES)


def test_the_walk_can_start_on_the_party_screen():
    phone = MenuPhone("party")
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_enhance", walk.ENHANCE)
    assert phone.screen == "enhance" and phone.taps[0] == ("party", *walk.CLOSE)


@pytest.mark.parametrize("start, dead", [("lost", ()), ("card", ("card",)), ("formation", ("formation",))])
def test_the_walk_stops_where_it_does_not_know_the_screen(monkeypatch, start, dead):
    monkeypatch.setattr(walk.AccountWalk, "_scan", lambda self, *a, **k: None)
    if start == "lost":
        monkeypatch.setattr(MenuPhone, "_put", lambda *a: None)
    phone = MenuPhone(start, dead)
    phone.order = "sort_np"
    with pytest.raises(ScreenLost):
        walk.AccountWalk(phone, sleep=lambda s: None).servants()
    assert len(phone.taps) <= 2


def test_reading_stops_behind_the_last_servant(monkeypatch):
    read = {0: [card(2, 5, 5)] * 8, 1: [EMBER] * 8, 2: [EMBER] * 8, 3: [EMBER] * 8}
    given = []

    class Scroller:
        def __init__(self, *a, **k): pass

        def pages(self):
            for n in range(20):
                given.append(n)
                yield list_scroll.Page(n, n, [])

    monkeypatch.setattr(walk, "ListScroller", Scroller)
    monkeypatch.setattr(walk, "read_page", lambda image, matcher, layout: [
        Tile(0, c, 0, 0, "gold", **{k: getattr(t, k) for k in ("level", "max_level", "face", "material", "class_name")})
        for c, t in enumerate(read.get(image, read[3]))])
    assert len(walk.AccountWalk(None)._scan("by_np", servants_only=True)) == 8 and len(given) <= 4


def test_new_cards_end_where_the_known_ones_begin():
    known = list(range(100, 130))
    assert scan.newer_than([7, 5, *known[:10]], known) == (2, 0)
    assert scan.newer_than(known[:10], known) == (0, 0)
    assert scan.newer_than([7, 5, *known[:7]], known) is None  # too few to be sure
    assert scan.newer_than([7, *known[1:12]], known) == (1, 1)  # the newest of the known ones was sold
    assert scan.newer_than([7, *known[:4], *known[5:20]], known) == (5, 5)
    assert scan.newer_than([7, 5], []) is None


def in_list(*tiles, layout=SKILL_LIST):
    return [(row, [replace(t, row=0, column=c) for c, t in enumerate(tiles[row * layout.columns : (row + 1) * layout.columns])])
            for row in range(-(-len(tiles) // layout.columns))]


def test_a_list_is_read_down_to_level_1():
    top = [card(2, 90, skill_levels=(4, 4, 4)), card(3, 60, skill_levels=(1, 1, 0))]
    low = [card(4, 1, skill_levels=(1, 0, 0)), card(5, 1)]
    cards = scan.collect_top(in_list(*top, *low), SKILL_LIST)
    assert [t.level for t in cards.values()] == [90, 60]
    assert scan.collect_top(in_list(*low), SKILL_LIST) == {}
    for wrong in ([low[0], *top], [top[1], top[0]]):  # smart sorting, or the lowest first
        with pytest.raises(scan.ScanError):
            assert not scan.collect_top(in_list(*wrong), SKILL_LIST)
            raise scan.ScanError("begins with level 1")


def placed(*tiles):
    return dict(enumerate(tiles))


def test_only_what_changed_is_put_into_the_roster():
    whole = placed(card(2, 50, skill_levels=(1, 1, 1)), card(5, 1), card(5, 1), card(11, 1))
    skills = placed(*(replace(t, skill_levels=(1, 1, 1)) for t in whole.values()))
    appends = placed(*(replace(t, skill_levels=(0,) * 5) for t in whole.values()))
    roster = scan.merge_into_roster({"servants": [], "ces": []}, whole, placed(*(replace(t, level=1) for t in whole.values())),
                                    skills, appends, newest=placed(*[card(n, None) for n in (5, 11, 2, 5)]))
    assert roster["_newest"] == [5, 11, 2, 5] and scan.is_scanned(roster)
    materials = roster["_materials"]
    grown = card(2, 80, skill_levels=(6, 1, 1))
    new = scan.merge_changes(roster, newest=placed(*[card(n, None, None, skill_levels=(1, 0, 0)) for n in (16, 5, 11, 2, 5)]),
                             by_skill=placed(grown), by_append=placed(replace(grown, skill_levels=(0, 3, 0, 0, 0))),
                             by_np=placed(card(5, 2, 5)))
    by_number = {scan_number(e): e for e in new["servants"]}
    assert set(by_number) == {2, 5, 11, 16} and new["_materials"] == materials and not new["_not_in_last_scan"]
    assert (by_number[2]["level"], by_number[2]["skill_levels"], by_number[2]["append2"]) == (80, [6, 1, 1], 3)
    assert (by_number[5]["level"], by_number[5]["np_level"], by_number[5]["_cards"]) == (1, 2, 2)
    assert (by_number[16]["level"], by_number[16]["np_level"], by_number[16]["_locked_skills"]) == (1, 1, [2, 3])
    assert new["_newest"] == [16, 5, 11, 2, 5]
    gone = scan.merge_changes(new, newest=placed(card(16, None, None, skill_levels=(1, 0, 0))), by_skill={}, by_append={}, by_np={})
    assert [scan_number(e) for e in gone["servants"] if e["name"] in gone["_not_in_last_scan"]] == [2]  # it had level 80
    with pytest.raises(scan.ScanError, match="newest"):
        scan.merge_changes(new, newest={}, by_skill={}, by_append={}, by_np=placed(card(17, 2, 5)))


def test_two_accounts_are_not_mixed():
    def roster(**levels):
        return {"servants": [{"name": n, "level": v, "_cards": 1} for n, v in (("Altria Pendragon", levels["a"]), ("Mash Kyrielight", 70),
                                                                              ("Arash", 60), ("Boudica", 50))]}

    cards = placed(card(2, 90), card(1, 80), card(16, 60))
    assert not scan.is_other_account(roster(a=80), cards)  # one was sold
    assert scan.is_other_account(roster(a=100), cards)  # and one has a lower level
    assert scan.is_other_account(roster(a=80), {})
    assert not scan.is_other_account({"servants": []}, cards)
    assert not scan.is_other_account({"servants": [{"name": "Arash", "level": 60}]}, {})  # entered by hand, perhaps wrong


def scan_number(entry):
    from harness.roster_scanner import _collection_no

    return _collection_no(entry["name"])


def test_changes_need_a_whole_scan_first(tmp_path):
    save_roster(tmp_path / "roster.json", {"servants": [{"name": "Arash", "level": 60}], "ces": []})
    with pytest.raises(scan.ScanError, match="once"):
        next(walk.scan_into_roster(tmp_path / "roster.json", None, (walk.UPDATE,)))


def test_what_changed_is_told():
    old = {"servants": [{"name": "Mash Kyrielight", "level": 70}, {"name": "Arash", "level": 60}]}
    new = {"servants": [{"name": "Mash Kyrielight", "level": 80, "_name_kr": "마슈"}, {"name": "Arash", "level": 60}, {"name": "Iyo"}]}
    assert scan.changes(old, new) == ["  마슈: level 70 -> 80", "+ Iyo"]


def test_a_scan_needs_execute(tmp_path, capsys, monkeypatch):
    from harness import __main__ as cli

    monkeypatch.setattr(cli, "_device", lambda *a: pytest.fail("no device without --execute"))
    config = tmp_path / "config.json"
    config.write_text((Path(cli.__file__).parent / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert cli.main(["--config", str(config), "roster", "--scan"]) == 0
    assert "드라이런" in capsys.readouterr().out and not (tmp_path / "roster.json").exists()


def test_each_part_is_saved_as_soon_as_it_is_complete(tmp_path, monkeypatch):
    def broken(self):
        raise scan.ScanError("one card is missing")

    monkeypatch.setattr(walk.AccountWalk, "ces", lambda self: {0: ce(34, "컬라이더스코프", 5, 1, 20)})
    monkeypatch.setattr(walk.AccountWalk, "servants", broken)
    path = tmp_path / "roster.json"
    save_roster(path, {"servants": [], "ces": []})
    parts = walk.scan_into_roster(path, None, ("ces", "servants"))
    part, old, new = next(parts)
    assert (part, old["ces"], new["ces"], load_roster(path)["ces"]) == ("ces", [], ["kaleidoscope"], ["kaleidoscope"])
    with pytest.raises(scan.ScanError):
        next(parts)
    assert load_roster(path) == new
    with pytest.raises(ValueError, match="quartz"):
        next(walk.scan_into_roster(path, None, ("quartz",)))


# -- a second look at what could not be read -----------------------------------------------------
class Looks:
    """A device whose screenshots are the numbers of the looks."""

    def __init__(self): self.count = 0

    def screenshot(self):
        self.count += 1
        return self.count


@pytest.fixture
def page_reader(monkeypatch):
    """Makes a reader of a list whose looks show these cards. "?" = one that cannot be read, "e" = an ember in a list without
    levels"""
    more = {"?": {"face": None}, "e": {"material": "ember", "class_name": "ALL", "level": None, "max_level": None}}

    def make(*looks, tops=(300,), **options):
        monkeypatch.setattr(walk, "normalized", lambda image: image)
        monkeypatch.setattr(walk, "read_page", lambda image, matcher, layout: [
            replace(card(2, 90, 90), row=i // 8, column=i % 8, y=tops[min(image, len(tops) - 1)] + i // 8 * 224,
                    **more.get(c, {})) for i, c in enumerate(looks[image])])
        return walk.PageReader(Looks(), SPIRIT_LIST, sleep=lambda s: None, **options)
    return make


def test_what_is_clear_is_looked_at_once(page_reader):
    reader = page_reader("x" * 24)
    reader.add(list_scroll.Page(0, 0, []))
    assert reader.device.count == 0 and len(reader.pages) == 1 and not reader.unclear


def test_a_card_that_light_covers_is_read_a_moment_later(page_reader):
    reader = page_reader("x?xxxxxx", "xx?xxxxx")
    reader.add(list_scroll.Page(3, 0, []))
    assert reader.device.count == 1 and not reader.unclear
    assert len(scan.collect([(0, tiles) for _, tiles in reader.pages])) == 8
    reader.check_above(9)


def test_the_scan_stops_as_soon_as_nobody_will_see_the_card_again(page_reader):
    reader = page_reader(*["x?xxxxxx"] * 9)
    reader.add(list_scroll.Page(3, 0, []))
    assert reader.device.count == 3 and reader.unclear == [25]
    reader.check_above(3)  # the next page may still show it
    with pytest.raises(scan.ScanError, match="not certain: row 4, column 2"):
        reader.check_above(4)


def test_materials_do_not_matter_behind_the_servants(page_reader):
    reader = page_reader("xxxxxeee", "xxxxxeee", "x?xxxeee", servants_only=True)
    reader.add(list_scroll.Page(0, 0, []))
    assert reader.device.count == 0
    reader.add(list_scroll.Page(1, 2, []))
    assert reader.device.count == 1 and not reader.unclear


def test_a_list_that_has_moved_meanwhile_is_not_mixed_up(page_reader):
    reader = page_reader("x?xxxxxx", "x" * 8, tops=(300, 320))
    reader.add(list_scroll.Page(0, 0, []))
    assert len(reader.pages) == 1 and reader.unclear == [1]
