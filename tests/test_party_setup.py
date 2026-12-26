"""Putting servants into a party of a drawn game, and choosing a party within the cost."""
import copy
import json
import os
from dataclasses import replace
from functools import partial
from pathlib import Path

import cv2
import numpy as np
import pytest

from sheba import deck_builder as db
from harness import __main__ as cli, account_walk as walk, party_setup as ps, spirit_list as sl
from harness.account_scan import SIMULATED_CES
from harness.executor import ScreenLost
from harness.face_cache import Face
from harness.geometry import SCRIPT_TO_IMAGE
from harness.party_cards import PartyMember
from harness.party_setup import CES, SERVANTS, Member, PartyError
from harness.vision import Frame, load_template, locations_for
from test_account_scan import ListPhone
from test_deck_builder import _enemy
from samples import sample_picture
from test_harness import needs_faces

EMPTY = 14
# (collection number, level, maximum level, rarity) in the order of the lists. Two cards of No. 15, and two of CE 34
SERVANT_CARDS = [(351, 90, 90, 5), (12, 50, 50, 5), (47, 15, 40, 4), (15, 5, 30, 3), (15, 1, 30, 3),
                 *((n, 1, 30, 3) for n in (17, 20, 23, 26, 29, 31, 32, 35, 36, 38, 44, 48, 49, 53, 55, 56, 57, 63)),
                 (64, 1, 30, 3), (1, 1, 30, 3)]
CE_CARDS = [(34, 20, 20, 5), (34, 1, 100, 5), (48, 1, 20, 5), (28, 1, 20, 4)]
FIVE = [Member(12, 50, 34, True), Member(351, 90), Member(15, 1), Member(64), Member(1)]


class PartyPhone:
    """The party screen before a battle and its lists, as far as `PartyWalk` looks at them. Or, with `start`, a screen of the
    menus and the party screen that they lead to."""

    def __init__(self, party=None, *, support=2, shown=0, limit=75, grid=6, start=None):
        self.parties = [{} for _ in range(ps.PARTY_COUNT)]  # slot -> [index of the servant's card, index of the CE or None]
        self.parties[0], self.parties[EMPTY] = {0: [0, None], 1: [1, None], 3: [2, None]}, party or {}
        self.support, self.shown, self.limit, self.grid = support, shown, limit, grid
        self.screen, self.edit, self.slot, self.picked, self.list = start or "party", None, None, None, None
        self.in_menu = start is not None
        self.saved, self.taps, self.dead = 0, 0, None  # dead: from this tap on, nothing happens any more
        self.stranger = None  # the slot of somebody whom nobody recognises
        self.emptied = []  # slots that somebody was taken out of

    @property
    def members(self):
        return self.parties[self.shown] if self.edit is None else self.edit

    @property
    def cards(self):
        return SERVANT_CARDS if self.screen == "servants" else CE_CARDS

    def cost(self):
        return sum((0 if SERVANT_CARDS[s][0] == ps.MASH else ps.SERVANT_COST[SERVANT_CARDS[s][3]])
                   + (0 if ce is None else ps.CE_COST[CE_CARDS[ce][3]]) for s, ce in self.members.values())

    def taken(self, i):
        """Members, and other cards of the same servants."""
        if self.screen == "ces":
            return i in [ce for _, ce in self.members.values()]
        return SERVANT_CARDS[i][0] in [SERVANT_CARDS[s][0] for s, _ in self.members.values()]

    # -- drawing --------------------------------------------------------------------------------
    @staticmethod
    def _put(image, name, middle=None):
        sample = walk._sample(name)
        h, w = sample.shape
        x, y = (middle[0] - w // 2, middle[1] - h // 2) if middle else walk.PLACES[name]
        image[y : y + h, x : x + w] = sample[:, :, None]

    def screenshot(self):
        if self.list:
            return self._draw_list()
        image = np.full((1080, 1920, 3), (120, 90, 40), np.uint8)
        if self.screen in ("terminal", "menu", "formation"):
            self._put(image, "title_formation" if self.screen == "formation" else "title_terminal")
            if self.screen == "menu":
                self._put(image, "menu_close")
            return image
        for slot in range(ps.SLOTS):
            if slot not in self.members and slot != self.support:
                self._put(image, "slot_select", (ps.CARD_X[slot], ps.SELECT_Y))
            elif slot == self.support and self.in_menu:
                self._put(image, "slot_support", (ps.CARD_X[slot], ps.SELECT_Y))
        if self.edit is not None:
            self._put(image, "party_cancel")
            if self.screen == "cancel":
                self._put(image, "cancel_party")
            return image
        loc = locations_for(Frame(image, "Kr"))
        cv2.circle(image, loc.geo.to_screen(loc.party_dot(self.shown)), 6, (0, 200, 250), -1)
        if self.in_menu:
            self._put(image, "title_party")
            return image
        ribbon = loc.party_support_ribbon(self.support)
        x, y, w, h = (round(v * loc.geo.scale) for v in ribbon)
        x += loc.geo.offset_x
        image[y : y + h, x : x + w], image[y : y + h, x : x + w // 5] = 255, (0, 0, 220)
        start = load_template("start_quest", "Kr")
        start = cv2.resize(start, None, fx=loc.geo.scale / SCRIPT_TO_IMAGE, fy=loc.geo.scale / SCRIPT_TO_IMAGE)
        x, y = ps.OK[0] - start.shape[1] // 2, 1070 - start.shape[0]
        image[y : y + start.shape[0], x : x + start.shape[1]] = start[:, :, None]
        return image

    def places(self):
        """(index, x, y) of the upper left corners on the screen."""
        layout, offset = self.list.layout, self.list.offset + 7 * self.list.moving
        for i in range(self.list.rows * 6):
            yield i, round(960 + layout.left + i % 6 * sl.PITCH_X * layout.zoom), round(self.list.first - offset + i // 6 * self.list.row)

    def _draw_list(self):
        layout, places = self.list.layout, list(self.places())
        view, size = slice(*layout.view), lambda v: round(v * layout.zoom)
        image = self.list.screenshot()
        area = image[view]
        for i, x, y in places:
            y -= layout.view[0]
            if i >= len(self.cards):
                area[max(y - 2, 0) : max(y + size(sl.TILE_H) + 2, 0), x - 2 : x + size(sl.TILE_W) + 2] = (120, 90, 40)
            elif self.taken(i):
                area[max(y + size(176), 0) : max(y + size(200), 0), x : x + size(sl.TILE_W)] = 60
        for i, x, y in places:
            if self.screen == "servants" and self.slot in self.members and i == self.members[self.slot][0] and layout.view[0] < y < 800:
                self._put(image, "take_out", (x + size(sl.TILE_W / 2), y + size(sl.TILE_H / 2) + ps.TAKE_OUT[1]))
        self._put(image, "title_choose_servant" if self.screen == "servants" else "title_choose_ce")
        if self.grid == 6:
            self._put(image, "grid_six", ps.GRID)
        return image

    # -- what the reading functions would say -----------------------------------------------------
    def read_page(self, image, matcher=None, layout=None):
        assert (layout is SERVANTS) == (self.screen == "servants") and (matcher is None) == (layout is SERVANTS)
        out = []
        for t in sl.find_tiles(sl.tile_view(image, layout), layout):
            x, y = ps.PartyWalk._middle(t, layout)
            i = next(i for i, x0, y0 in self.places() if 0 < x - x0 < 250 and 0 < y - y0 < 275)
            number, level, top, rarity = self.cards[i]
            out.append(sl.Tile(t.row, t.column, t.x, t.y, t.metal, level=level, max_level=top, in_party=t.in_party,
                               face=Face(number, f"No.{number}", "archer", rarity, "")))
        return out

    def read_members(self, frame, loc):
        """What the party screen shows. Only the craft essences that the simulator has are known there, by their key."""
        out = [PartyMember(self.support, Face(2, "a friend", "saber", 5, ""), None)]
        for slot, (s, ce) in self.members.items():
            number, *_, rarity = SERVANT_CARDS[s]
            key = SIMULATED_CES.get(CE_CARDS[ce][0], (None,))[0] if ce is not None else None
            out.append(PartyMember(slot, None if slot == self.stranger else Face(number, f"No.{number}", "archer", rarity, ""), key))
        return sorted(out, key=lambda m: m.slot)

    # -- touching ---------------------------------------------------------------------------------
    def swipe(self, *args):
        self.list.swipe(*args)

    def _open(self, screen):
        self.screen = screen
        self.list = ListPhone(SERVANTS if screen == "servants" else CES, -(-len(self.cards) // 6), slide=0)

    def _close(self):
        self.screen, self.list = "party", None

    def tap(self, x, y):
        self.taps += 1
        if self.dead is not None and self.taps > self.dead:
            return
        near = lambda p, dx=60, dy=30: abs(x - p[0]) < dx and abs(y - p[1]) < dy
        slot = next((s for s, at in enumerate(ps.CARD_X) if abs(x - at) < 120), None)
        if self.list:
            if near(walk.CLOSE):
                self._close()
            elif near(ps.GRID):
                self.grid = self.grid % 8 + 1 if self.grid < 8 else 6
            elif self.picked is not None and near(ps.CE_OK):
                self._change(self.members | {self.slot: [self.members[self.slot][0], self.picked]})
            else:
                assert self.grid == 6
                i = next(i for i, x0, y0 in self.places() if 0 < x - x0 < 250 and 0 < y - y0 < 275)
                self._pick(i)
        elif self.screen in ("terminal", "menu", "formation"):
            button, then = {"terminal": (walk.MENU, "menu"), "menu": (walk.FORMATION, "formation"),
                            "formation": (ps.PARTY_ENTRY, "party")}[self.screen]
            assert near(button)
            self.screen = then
        elif self.screen == "cancel":
            assert near(ps.CANCEL_OK)
            self.screen, self.edit = "party", None
        elif self.edit is not None and near(ps.CANCEL):
            self.screen = "cancel"
        elif self.edit is not None and near(ps.MENU_OK if self.in_menu else ps.OK):
            self.parties[self.shown], self.edit, self.saved = self.edit, None, self.saved + 1
        elif y < 100:
            assert self.edit is None
            loc = locations_for(Frame(np.zeros((1080, 1920, 3), np.uint8), "Kr"))
            self.shown = next(i for i in range(ps.PARTY_COUNT) if near(loc.geo.to_screen(loc.party_dot(i)), 15))
        else:
            assert not near(ps.OK, 200, 60), "this would start the quest"
            assert slot != self.support
            self.slot, self.picked = slot, None
            self._open("servants" if y < 600 else "ces")

    def _pick(self, i):
        if self.screen == "ces":
            assert not self.taken(i)
            self.picked = i
            return
        if self.members.get(self.slot, [None])[0] == i:
            self.emptied.append(self.slot)
            return self._change({s: m for s, m in self.members.items() if s != self.slot})
        assert not self.taken(i)
        self._change(self.members | {self.slot: [i, None]})

    def _change(self, new):
        """What is as it was needs no OK."""
        self.edit = None if new == self.parties[self.shown] else new
        self._close()


@pytest.fixture
def phone(monkeypatch):
    def make(*args, **kwargs):
        phone = PartyPhone(*args, **kwargs)
        monkeypatch.setattr(ps, "read_page", phone.read_page)
        monkeypatch.setattr(ps, "read_members", phone.read_members)
        monkeypatch.setattr(ps, "read_total_cost", lambda image: (phone.cost(), phone.limit))
        return phone
    return make


def walker(phone):
    return ps.PartyWalk(phone, say=lambda text: None, sleep=lambda s: None)


def numbers(phone, party=EMPTY):
    return {slot: (*SERVANT_CARDS[s][:2], ce if ce is None else CE_CARDS[ce][::2])
            for slot, (s, ce) in sorted(phone.parties[party].items())}


# -- the walk ------------------------------------------------------------------------------------
@needs_faces
def test_five_servants_fill_the_slots_around_the_support(phone):
    game = phone(grid=8)
    done = walker(game).set_party(FIVE, EMPTY)
    assert numbers(game) == {0: (12, 50, (34, 100)), 1: (351, 90, None), 3: (15, 1, None), 4: (64, 1, None), 5: (1, 1, None)}
    assert (done["cost"], done["limit"], done["support_slot"]) == (58, 75, 2)
    assert done["slots"] == dict(zip((0, 1, 3, 4, 5), FIVE))
    assert (game.saved, game.shown, game.screen) == (1, EMPTY, "party")
    assert numbers(game, 0) == {0: (351, 90, None), 1: (12, 50, None), 3: (47, 15, None)}  # the player's party


@needs_faces
@pytest.mark.parametrize("start", ["terminal", "formation", "party"])
def test_the_party_screen_is_opened_from_the_menus(phone, start):
    game = phone({0: [4, None], 3: [1, 1], 4: [0, None]}, start=start, support=1)
    walk_ = walker(game)
    done = walk_.set_party(FIVE, EMPTY, overwrite=True)
    assert list(numbers(game)) == [0, 2, 3, 4, 5] and (done["cost"], done["support_slot"]) == (58, 1)
    assert (walk_.seen_limit, game.saved, game.screen) == (75, 1, "party")


@needs_faces
@pytest.mark.parametrize("start", [None, "party"])
def test_a_party_that_is_there_already_stays_as_it_is(phone, start):
    """The game shows no Cancel then, and before a battle OK would be Start Quest."""
    game = phone(start=start)
    for _ in range(2):
        assert walker(game).set_party(FIVE[:3], EMPTY, overwrite=True)["cost"] == 51
    assert list(numbers(game)) == [0, 1, 3] and game.saved == 1


# Mostly the first three of FIVE and No. 47 behind them
@needs_faces
@pytest.mark.parametrize("party, members, emptied, wanted", [
    ({0: [1, 1], 1: [0, None], 3: [4, None], 4: [23, None], 5: [2, None]}, FIVE, [5], {5: 1}),  # one servant is another one
    ({0: [0, None], 1: [1, 1], 3: [24, None], 4: [4, None], 5: [23, None]}, FIVE, [], {0: 351, 1: 12, 3: 1, 4: 15, 5: 64}),  # their order
    ({0: [1, 1], 1: [4, None], 3: [0, None], 4: [23, None]}, FIVE, [1, 3], {0: 12, 1: 351, 3: 15, 4: 64, 5: 1}),  # front and back
    ({0: [1, None], 1: [0, None], 3: [4, None]}, FIVE[:3], [0], {0: 12, 1: 351, 3: 15}),  # only a craft essence is missing
    ({0: [1, 1], 1: [0, None], 3: [4, None], 5: [23, None]}, FIVE[:3], [5], {0: 12, 1: 351, 3: 15}),  # one too many
    ({0: [1, 2], 1: [0, None], 3: [4, None]}, [Member(12, 50), *FIVE[1:3]], [0], {0: 12, 1: 351, 3: 15}),  # a craft essence that nobody wants
])
def test_only_what_is_different_is_changed(phone, party, members, emptied, wanted):
    game = phone(party)
    done = walker(game).set_party(members, EMPTY, overwrite=True)
    there = numbers(game)
    assert game.emptied == emptied and {s: there[s][0] for s in wanted} == wanted and len(there) == len(members)
    assert {slot: m.servant for slot, m in done["slots"].items()} == {slot: card[0] for slot, card in there.items()}
    assert list(done["slots"].values()) == members  # in their order
    assert next(card for card in there.values() if card[0] == 12)[2] == ((34, 100) if members[0].ce else None)


@needs_faces
def test_everybody_is_put_in_again_if_somebody_is_not_known(phone):
    game = phone({0: [1, 1], 1: [0, None], 3: [4, None], 4: [2, None]})
    game.stranger = 4
    walker(game).set_party(FIVE[:3], EMPTY, overwrite=True)
    assert game.emptied == [0, 1, 3, 4] and list(numbers(game)) == [0, 1, 3]


@needs_faces
def test_limit_breaks_are_those_of_the_last_party(phone):
    """The screen does not tell them for certain."""
    party = {0: [1, 0], 1: [0, None], 3: [4, None]}
    for known, emptied in (((), []), ([Member(12, None, 34, False)], [0]), ([Member(12, None, 34, True)], [])):
        game = phone(copy.deepcopy(party))
        walker(game).set_party(FIVE[:3], EMPTY, overwrite=True, known=known)
        assert game.emptied == emptied and numbers(game)[0][2] == ((34, 100) if emptied else (34, 20))


@needs_faces
def test_if_the_short_way_fails_everybody_is_put_in_again(phone, monkeypatch):
    game, said = phone({0: [1, 1], 1: [0, None], 3: [2, None]}), []
    walk_, place = walker(game), ps.PartyWalk._place
    walk_.say = said.append
    fail = [True]

    def once(self, slot, member):
        if fail and fail.pop():
            raise ScreenLost("something else")
        place(self, slot, member)

    monkeypatch.setattr(ps.PartyWalk, "_place", once)
    walk_.set_party(FIVE[:3], EMPTY, overwrite=True)
    assert game.emptied == [3, 0, 1, 3] and [card[0] for card in numbers(game).values()] == [12, 351, 15] and game.saved == 1
    assert any("처음부터" in text for text in said)


def test_a_party_without_a_clear_place_for_the_support_is_refused(phone):
    game = phone(start="party", support=None)
    with pytest.raises(PartyError, match="slot of the support"):
        walker(game).set_party(FIVE, EMPTY)
    assert game.saved == 0 and game.edit is None


@needs_faces
def test_a_party_with_servants_is_only_replaced_if_asked(phone):
    game = phone({0: [0, 0], 1: [1, None], 3: [2, None], 4: [23, None]})
    before = numbers(game)
    with pytest.raises(PartyError, match="already has servants"):
        walker(game).set_party(FIVE[:3], EMPTY)
    assert numbers(game) == before and game.saved == 0
    walker(game).set_party(FIVE[:3], EMPTY, overwrite=True)
    assert numbers(game) == {0: (12, 50, (34, 100)), 1: (351, 90, None), 3: (15, 1, None)}


@needs_faces
@pytest.mark.parametrize("members, limit, why", [
    (FIVE, 57, "costs 58, but the limit is 57"),
    ([*FIVE[:3], Member(99)], 75, "No.99"),
    ([Member(12, 49), *FIVE[1:3]], 75, "No.12 with level 49"),
    ([Member(12, 50, 48, True), *FIVE[1:3]], 75, "No.48 with all limit breaks"),
])
def test_what_cannot_be_done_is_taken_back(phone, members, limit, why):
    game = phone({0: [0, 0], 1: [24, None], 3: [2, None]}, limit=limit)
    before = numbers(game)
    with pytest.raises(PartyError, match=why):
        walker(game).set_party(members, EMPTY, overwrite=True)
    assert numbers(game) == before and (game.saved, game.edit, game.screen) == (0, None, "party")


@needs_faces
def test_a_wrong_cost_in_the_game_is_taken_back(phone, monkeypatch):
    """E.g. because a servant or a craft essence was not put in."""
    game = phone()
    monkeypatch.setattr(ps, "read_total_cost", lambda image: (min(game.cost(), 30), game.limit))
    with pytest.raises(PartyError, match="shows a cost of 30 instead of 44"):
        walker(game).set_party(FIVE, EMPTY)
    assert not game.parties[EMPTY] and game.saved == 0


@pytest.mark.parametrize("members, party, why", [
    ([], EMPTY, "one to five"), ([*FIVE, Member(17)], EMPTY, "one to five"), (FIVE, 15, "only 15"), (FIVE, -1, "only 15"),
    ([Member(12), Member(351), Member(12)], EMPTY, "same servant"), ([Member(12)], EMPTY, "three servants"),
])
def test_impossible_parties_are_refused_before_anything_is_opened(phone, members, party, why):
    game = phone(shown=EMPTY)
    with pytest.raises((ValueError, PartyError), match=why):
        walker(game).set_party(members, party)
    assert game.taps == 0


@needs_faces
@pytest.mark.parametrize("dead, start", [*((n, None) for n in range(0, 16)), *((n, "terminal") for n in range(0, 20, 3))])
def test_a_game_that_stops_reacting_is_never_given_ok(phone, dead, start):
    """The fake game fails the test if OK is tapped where it is Start Quest."""
    game = phone(start=start)
    game.dead = dead
    with pytest.raises(ScreenLost):
        walker(game).set_party(FIVE, EMPTY)
    assert game.saved == 0


def test_the_limit_is_read_without_a_change(phone):
    game = phone(shown=0, grid=7)
    before = copy.deepcopy(game.parties)
    assert walker(game).limit() == 75
    assert (game.parties, game.edit, game.screen) == (before, None, "party")


@needs_faces
def test_the_command_plans_within_the_limit_and_places_the_party(phone, monkeypatch, tmp_path, capsys):
    game, asked = phone(), []
    config = tmp_path / "config.json"
    config.write_text((Path(cli.__file__).parent / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    front = [("Archetype: EARTH", 90, None), ("Gilgamesh", 50, "kaleidoscope_mlb"), ("mash", 1, None)]
    party = [dict(name=n, key=n, level=v, ce=ce, friend=False, position="front") for n, v, ce in front]
    party.insert(1, dict(name="Oda Nobunaga", key="Oda Nobunaga", level=None, ce=None, friend=True, position="front"))

    def plan(*args, **kwargs):
        asked.append((args, kwargs))
        return {"win_rate": 0.8, "best_party": party}

    monkeypatch.setattr("trismegistus.orchestrator.plan_quest_attempt", plan)
    monkeypatch.setattr(cli, "_device", lambda *a: game)
    monkeypatch.setattr(cli, "PartyWalk", partial(ps.PartyWalk, sleep=lambda s: None))
    command = ["--config", str(config), "party", "--quest", "camelot_gawain", "--friend", "Oda Nobunaga", "--party-index", "14"]
    assert cli.main(command) != 0 and not asked  # without the game somebody has to say what the limit is
    assert cli.main([*command, "--max-cost", "61"]) == 0 and game.taps == 0
    assert cli.main([*command, "--execute"]) == 0
    assert [(k["friends"], k["must_borrow"], k["cost_limit"].limit) for _, k in asked] == [(["Oda Nobunaga"], True, n) for n in (61, 75)]
    assert numbers(game) == {0: (351, 90, None), 1: (12, 50, (34, 100)), 3: (1, 1, None)}
    assert "44/75" in capsys.readouterr().out


@needs_faces
def test_a_recommended_party_goes_into_the_party_for_it(phone, monkeypatch, tmp_path, capsys):
    """That one is replaced without asking, and no other. The limit of the game is kept for the next recommendation."""
    game, roster = phone({0: [2, None]}, start="terminal"), tmp_path / "roster.json"
    roster.write_text('{"servants": [], "ces": [], "updated_at": "2026-01-01T00:00:00"}', encoding="utf-8")
    os.utime(roster, (1_700_000_000, 1_700_000_000))
    config = tmp_path / "config.json"
    config.write_text((Path(cli.__file__).parent / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(cli, "_device", lambda *a: game)
    monkeypatch.setattr(cli, "PartyWalk", partial(ps.PartyWalk, sleep=lambda s: None))
    party = [dict(key=k, level=v, ce=None, friend=False) for k, v in
             [("Gilgamesh", 50), ("Archetype: EARTH", 90), ("mash", 1), ("15", 1), ("64", 1), ("17", 1)]]
    command = ["--config", str(config), "party", "--roster", str(roster), "--members", json.dumps(party)]
    assert cli.main(command) == 0 and game.taps == 0
    assert cli.main([*command, "--execute", "--party-index", "0"]) != 0 and game.saved == 0
    assert cli.main([*command, "--execute"]) == 0
    assert [m[0] for m in numbers(game).values()] == [12, 351, 1, 15, 64]  # the support comes in place of the last one
    out = capsys.readouterr().out
    assert "[저장] 파티 15, 코스트 46/75" in out and "[편성] 편성 5/5" in out
    saved = json.loads(roster.read_text(encoding="utf-8"))
    assert (saved["_party_limit"], saved["updated_at"], roster.stat().st_mtime) == (75, "2026-01-01T00:00:00", 1_700_000_000)


# -- reading ---------------------------------------------------------------------------------------
def test_total_cost_of_real_screens():
    rows = sample_picture("party_cost.png")
    for i, cost in enumerate([(44, 58), (16, 61), (32, 61), (56, 61)]):
        image = np.zeros((1080, 1920, 3), np.uint8)
        image[ps.COST_AT] = rows[60 * i : 60 * i + 60]
        assert ps.read_total_cost(image) == cost
        image[165:225, 470:500] = 0  # the slash and what is next to it
        assert ps.read_total_cost(image) != cost
    assert ps.read_total_cost(np.zeros((1080, 1920, 3), np.uint8)) is None


def test_cards_that_cannot_be_chosen_are_found_in_every_row(phone):
    """Members, and grey cards of the same servant, in both rows."""
    game = phone({0: [0, None], 1: [1, None], 3: [4, None], 4: [7, None]})
    game.shown, game.slot = EMPTY, 5
    game._open("servants")
    tiles = game.read_page(game.screenshot(), layout=SERVANTS)
    assert len(tiles) >= 11
    assert [t.row * 6 + t.column for t in tiles if t.in_party] == [0, 1, 3, 4, 7]


# -- the choice --------------------------------------------------------------------------------------
@needs_faces
def test_costs():
    assert ps.total_cost([Member(351), Member(47, ce=34), Member(64), Member(1, ce=48)]) == 16 + 12 + 12 + 7 + 12
    limit = ps.cost_limit(61)
    assert (limit.cost("Gilgamesh", "kaleidoscope"), limit.cost("mash", None), limit.cost("Hektor", None)) == (28, 0, 7)
    assert ps.member("Gilgamesh", 50, "black_grail_mlb") == Member(12, 50, 48, True)
    assert ps.member("12", ce="poster_girl").ce_mlb is None  # the simulator does not tell its limit breaks apart
    with pytest.raises(ValueError, match="nobody"):
        ps.member("nobody")
    with pytest.raises(ValueError, match="excalibur"):
        ps.member("Gilgamesh", ce="excalibur")


def test_the_plan_becomes_the_members_without_the_friend():
    plan = [{"key": "Gilgamesh", "level": 50, "ce": "kaleidoscope", "friend": False}, {"key": "waver", "level": None, "ce": None,
            "friend": True}, {"key": "mash", "level": 1, "ce": None, "friend": False}]
    assert ps.planned_members(plan) == [Member(12, 50, 34, False), Member(1, 1)]
    with pytest.raises(ValueError, match="no support"):
        ps.planned_members([plan[0], plan[2]])
    with pytest.raises(ValueError, match="no support"):
        ps.planned_members([plan[0]] * 4 + [plan[1]])


def _roster():
    names = ["Gilgamesh", "Archetype: EARTH", "waver", "Heracles", "Euryale", "Hektor", "mash", "arash", "cu_chulainn"]
    return db.load_roster({"servants": [{"name": n} for n in names]})[0]


@needs_faces
@pytest.mark.parametrize("limit, kind", [(61, ""), (61, "support"), (61, "without_last"), (40, ""), (200, "")])
def test_only_decks_within_the_cost_are_tried(monkeypatch, limit, kind):
    tried = []
    monkeypatch.setattr(db, "evaluate_deck", lambda deck, *a, **k: tried.append(deck) or db.DeckEval(deck, 0.0, 1.0, 1.0, 0.0, 1))
    ces = ["kaleidoscope", "black_grail", "golden_sumo"]
    cost = replace(ps.cost_limit(limit), **({kind: True} if kind else {}))
    db.search_best_deck(_roster(), ces, [[_enemy("saber", 5_000)]], None, budget=25, cost_limit=cost)
    assert len(tried) >= 25
    for deck in tried:
        costs = [cost.cost(k, ce) for k, ce in zip(deck.keys, deck.ce_keys)]
        assert sum(costs) - (min(costs[:3]) if kind == "support" else costs[-1] if kind else 0) <= limit


@needs_faces
def test_a_roster_that_costs_too_much_is_refused():
    with pytest.raises(ValueError, match="fits the cost of 30"):
        db.search_best_deck(_roster(), [], [[_enemy("saber", 5_000)]], None, cost_limit=ps.cost_limit(30))


@needs_faces
@pytest.mark.parametrize("name, number", [
    ("헤라클레스", 47), ("Heracles", 47), ("길가메시 캐스터", 145), ("캐스터 길가메시", 145), ("길가메시(아처)", 12),
    ("알트리아 펜드래곤(얼터) 랜서", 78), ("알트리아 펜드래곤 얼터 랜서", 78), ("마슈 키리에라이트", 1), (12, 12)])
def test_servants_are_known_by_their_names_in_the_game(name, number):
    assert ps.servant_number(name) == number


@needs_faces
@pytest.mark.parametrize("name, problem", [("길가메시", "archer = 12, caster = 145"), ("없는 사람", "no servant"), ("메두사 아처", "no servant"),
                                           ("캐스터", "no servant")])
def test_a_name_that_is_not_clear_is_refused(name, problem):
    with pytest.raises(ValueError, match=problem):
        ps.servant_number(name)
