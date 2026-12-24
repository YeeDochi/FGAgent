"""Scrolling through a drawn list, turning what was read into a roster, and the way through the menus."""
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness import account_scan as scan, account_walk as walk
from harness import list_scroll, spirit_list as sl
from harness.executor import ScreenLost
from harness.face_cache import Face
from harness.roster_scanner import load_roster, save_roster
from harness.spirit_list import APPEND_LIST, SKILL_LIST, SPIRIT_LIST, Tile


# -- scrolling ----------------------------------------------------------------------------------
class ListPhone:
    """A phone that shows a list of plain tiles and scrolls like the game."""

    def __init__(self, layout, rows, scrolled=0.0, slide=list_scroll.SLIDE):
        self.layout, self.rows, self.offset, self.slide = layout, rows, scrolled, slide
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
                view[max(y + 181, 0) : max(y + 198, 0), x + 4 : x + 180] = sl.METALS["gold"]
        image = cv2.resize(view, (1920, 1080), interpolation=cv2.INTER_NEAREST)
        image[:start] = image[end:] = (120, 90, 40)
        bar = self.layout.bar_x
        image[start:end, 960 + bar.start - 6 : 960 + bar.stop + 6] = 30
        self.bar_top = top = round(start + 5 + (end - start - 90) * (offset / self.longest if self.longest else 0))
        image[top : top + 75, 960 + bar.start - 3 : 960 + bar.stop + 3] = 230
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        bar = self.layout.bar_x
        if x1 == x2 == 960 + (bar.start + bar.stop) / 2:  # on the scroll bar
            assert abs(y1 - self.bar_top - 35) <= 5
            self.offset = max(0.0, self.offset - (y1 - y2) * self.longest / (self.layout.view[1] - self.layout.view[0] - 90))
            return
        assert x1 == x2 == 960 + self.layout.swipe_x and self.layout.view[0] < min(y1, y2) and max(y1, y2) < 1080
        by = y1 - y2
        self.offset = float(np.clip(self.offset + by + np.sign(by) * self.slide, 0, self.longest))
        self.moving = 1
        self.swipes.append(by)


@pytest.mark.parametrize("slide", [0, list_scroll.SLIDE, 45])
@pytest.mark.parametrize("layout, rows, scrolled", [
    (SPIRIT_LIST, 14, 1200), (SPIRIT_LIST, 3, 0), (SKILL_LIST, 11, 900), (SKILL_LIST, 2, 0),
    (APPEND_LIST, 5, 0)])
def test_every_row_is_seen_and_known_by_its_number(layout, rows, scrolled, slide):
    phone, seen = ListPhone(layout, rows, scrolled, slide), set()
    for page in list_scroll.ListScroller(phone, layout, sleep=lambda s: None).pages():
        for t in page.tiles:
            row = page.first_row + t.row
            assert abs((phone.first - phone.offset) / layout.zoom + sl.PITCH_Y * row - t.y) <= 3
            seen.add(row)
    assert seen == set(range(rows))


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
    import orchestrator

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
    ICONS = {"formation": walk.FORMATION, "enhance": walk.ENHANCE, "my_room": walk.MY_ROOM}

    def __init__(self, screen="formation", dead=()):
        self.screen, self.order, self.picked, self.menu_y, self.dead, self.taps = screen, "sort_level", None, 0, dead, []
        self.notices = 0  # login bonuses in front of everything
        self.tab, self.sizes = walk.CE_TAB, {walk.SERVANT_TAB: 8, walk.CE_TAB: 6}  # icons in a row

    def _put(self, image, name, y=None):
        sample = walk._sample(name)
        x0, y0 = walk.PLACES[name] or (min(1330, 1715 - sample.shape[1]), y - sample.shape[0] // 2)
        if y0 >= 0 and y0 + sample.shape[0] <= 1080:
            image[y0 : y0 + sample.shape[0], x0 : x0 + sample.shape[1]] = sample[:, :, None]

    def screenshot(self):
        image = np.full((1080, 1920, 3), 90, np.uint8)
        if self.screen == "sort":
            self._put(image, "sort_dialog")
            return image
        self._put(image, "title_" + {"skill_list": "skill", "append_list": "append"}.get(self.screen, self.screen).removesuffix("_bar"))
        if self.screen == "card":
            self._put(image, self.order)
            for x, y in self.sizes:
                image[y - 45 : y + 45, x - 124 : x + 124] = (40, 90, 220) if (x, y) == self.tab else (200, 90, 20)
        if self.screen.endswith("_bar"):
            self._put(image, "menu_close")
        for name, y in self.ENTRIES.get(self.screen, {}).items():
            self._put(image, name, y - self.menu_y)
        if self.notices:
            self._put(image, "notice_close")
        return image

    def swipe(self, x1, y1, x2, y2, ms):
        assert self.screen in self.ENTRIES
        self.menu_y = min(900, max(0, self.menu_y + y1 - y2))

    def tap(self, x, y):
        self.taps.append((self.screen, x, y))
        near = lambda p: abs(x - p[0]) < 60 and abs(y - p[1]) < 30
        if self.screen in self.dead:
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
            self.screen = {"card": "formation", "party": "formation", "skill": "enhance", "append": "enhance", "items": "my_room"}.get(
                self.screen, self.screen.removesuffix("_list"))
        elif self.screen == "card" and near(walk.GRID):
            self.sizes[self.tab] = {5: 6, 6: 7, 7: 8, 8: 5}[self.sizes[self.tab]]
        else:
            assert self.screen == "card"
            self.tab = next(t for t in self.sizes if near(t))


@pytest.fixture
def menu_phone(monkeypatch):
    def make(*args):
        phone = MenuPhone(*args)
        monkeypatch.setattr(walk, "find_tiles", lambda image, layout: phone.sizes[phone.tab] == layout.columns)
        return phone
    return make


@pytest.mark.parametrize("notices", [1, 5])
def test_login_bonuses_are_closed_first(monkeypatch, menu_phone, notices):
    phone = menu_phone("terminal")
    phone.notices = notices
    walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert phone.screen == "formation" and not phone.notices


def test_a_notice_that_does_not_close_ends_the_walk(menu_phone):
    phone = menu_phone("terminal")
    phone.notices = 999
    with pytest.raises(ScreenLost):
        walk.MenuWalk(phone, sleep=lambda s: None)._to_menu("title_formation", walk.FORMATION)
    assert len(phone.taps) <= walk.MAX_NOTICES + 1


@pytest.mark.parametrize("start", ["formation", "card", "enhance", "append_list"])
def test_the_walk_opens_every_list_once(monkeypatch, menu_phone, start):
    phone, seen = menu_phone(start), []

    def read(self, name, layout=SPIRIT_LIST, servants_only=False):
        assert phone.tab == walk.SERVANT_TAB
        seen.append((phone.screen, phone.order, layout.columns, servants_only))
        return name

    monkeypatch.setattr(walk.AccountWalk, "_scan", read)
    cards = walk.AccountWalk(phone, sleep=lambda s: None).servants()
    assert seen == [("card", "sort_level", 8, False), ("card", "sort_np", 8, True),
                    ("skill_list", "sort_level", 5, False), ("append_list", "sort_level", 6, False)]
    assert cards == {k: k for k in ("by_level", "by_np", "by_skill", "by_append")}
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


@pytest.mark.parametrize("start", ["terminal", "my_room", "items", "skill_list"])
def test_resources_are_read_from_two_menus(monkeypatch, menu_phone, start):
    phone, looks = menu_phone(start), []

    def number(image, x, y):
        looks.append(phone.screen)
        return {1: None, 2: 14, 3: 149}.get(len(looks), 149872840)  # still fading in

    monkeypatch.setattr(walk, "read_count", number)
    monkeypatch.setattr(walk, "scan_items", lambda *a: phone.screen)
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
