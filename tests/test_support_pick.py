"""Picking the support of a story quest: reading the list, the choice, and planning the battle with that servant."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from harness import navigator, support_pick
from harness.face_cache import Face
from harness.geometry import Point
from harness.locations import Locations
from harness.party_reader import (
    PartySlotRead, parse_skill_bar_text, party_places, party_support_slot, read_party_from_frames,
)
from harness.support_pick import ENOUGH, Support, good_tabs, read_supports
from harness.vision import Frame
from samples import sample_picture
from test_harness import FakeWorld, PartyWorld, navigate, needs_faces, party_nav

SIZES = [(1280, 720), (1920, 1080)]
ROWS = {"good": 280, "bad": 580, "both": 580}  # height on the screen that each sample was cut from


def sample(name):
    return sample_picture(f"{name}.png")


def screen(size, parts):
    """Crops of real 1920x1080 screenshots, [(picture, x, y)], on an otherwise black screen."""
    img = np.zeros((1080, 1920, 3), np.uint8)
    for crop, x, y in parts:
        img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    frame = Frame(cv2.resize(img, size, interpolation=cv2.INTER_AREA), "Kr")
    return frame, Locations(frame.geo)


def support_screen(size, name):
    rows = sample(f"support_rows_{name}")  # the portraits, and beside them the buttons
    return screen(size, [(rows[:, :270], 60, ROWS[name]), (rows[:, 270:], 1625, ROWS[name])])


def servant(rarity=5, number=1, name="A"):
    return Face(number, name, "saber", rarity, "")


# -- reading -----------------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
def test_the_game_marks_the_good_classes(size):
    frame, loc = screen(size, [(sample("support_arrows_story"), 40, 140)])
    # Orange on Archer, blue on Lancer, both on Berserker. Archer is the chosen tab, so there is blue light around it.
    assert good_tabs(frame, loc) == ["archer"]
    assert good_tabs(*screen(size, [])) == []


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name,expected", [
    ("good", [(18, False, False, True), (120, True, False, False)]),  # a guest of the story has no maximum level
    ("bad", [(120, False, True, False)]), ("both", [(90, True, True, False)]),
])
def test_levels_and_arrows_need_no_pictures_of_servants(size, name, expected, monkeypatch):
    monkeypatch.setattr(support_pick, "_matcher", lambda: None)
    frame, loc = support_screen(size, name)
    found = read_supports(frame, loc)
    assert [(s.level, s.up, s.down, s.guest) for s in found] == expected
    assert all(s.face is None for s in found)
    for s, top in zip(found, (293, 596) if name == "good" else (596,)):
        x, y = loc.geo.to_screen(s.point)
        assert top < y * 1080 / size[1] < top + 270 and 0.2 < x / size[0] < 0.6  # inside its own row


@needs_faces
@pytest.mark.parametrize("size", SIZES)
def test_who_the_supports_are(size):
    numbers = [s.face and s.face.collection_no for name in ROWS for s in read_supports(*support_screen(size, name))]
    assert numbers == [38, 15, 70, 47]  # Cú Chulainn (Caster), Euryale, Scáthach, Heracles


@pytest.mark.parametrize("guest,text,expected", [
    (True, "18", 18), (True, "60/60", 60), (False, "106/106", 106), (False, "90/90", 90),
    (False, "18", None), (False, "0/106", None),  # half of a level that was not readable is not the level of a guest
])
def test_only_guests_have_no_maximum_level(monkeypatch, guest, text, expected):
    monkeypatch.setattr(support_pick.sl, "_read_text", lambda gray, tile, place, chars, most: text[-most:])
    assert support_pick._level(np.zeros((9, 9), np.float32), support_pick.sl.Tile(0, 0, 0, 0, ""), guest) == expected


@needs_faces
def test_a_servant_without_data_is_not_known(monkeypatch):
    monkeypatch.setattr(support_pick, "_has_data", lambda number: number != 70)
    assert [s.face for s in read_supports(*support_screen((1920, 1080), "bad"))] == [None]
    monkeypatch.undo()
    assert support_pick._has_data(70) and not support_pick._has_data(9999)


def test_nothing_is_read_from_another_screen():
    assert read_supports(*screen((1280, 720), [])) == []


# -- which one ---------------------------------------------------------------------------------
def test_strength_puts_level_first_then_stars_then_class():
    def strength(level, rarity=5, up=False, down=False):
        return Support(Point(0, 0), level, up, down, servant(rarity)).strength

    assert strength(120, 3) > strength(18, 5, up=True)
    assert strength(90, 5) > strength(90, 4) > strength(90, 3)
    assert strength(90, up=True) > strength(90) == strength(90, up=True, down=True) > strength(90, down=True)
    assert strength(80, 4, up=True) >= ENOUGH and strength(90, 5) >= ENOUGH > strength(80, 4)
    # Without knowing who it is, the battle cannot be planned. Among each other, the level still counts.
    unknown = [Support(Point(0, 0), level, True, False).strength for level in (120, 90)]
    assert strength(100, 3) > unknown[0] > unknown[1] > strength(18, 5, up=True)


class Lists:
    """What `read_supports` would see in a FakeWorld: {tab: [supports in the first view, after scrolling once, ...]}."""

    def __init__(self, monkeypatch, world, lists, good=("archer",)):
        self.world, self.lists = world, lists
        monkeypatch.setattr(navigator, "read_supports", self.read)
        monkeypatch.setattr(navigator, "good_tabs", lambda frame, loc: list(good))

    def read(self, frame, loc):
        views = self.lists.get(self.world.tab, [])
        depth = (self.world.scroll + 30) // 530  # how far a swipe goes
        rows = views[depth] if depth < len(views) else []
        # The world takes a tap at this place of its row as a choice.
        places = {i: Point(loc.support_list.x + 130, y + 70) for i, y in self.world._rows()}
        return [Support(places[i], level, up, False, face, *guest) for i, level, up, face, *guest in rows]


def story(monkeypatch, lists, good=("archer",), rows=(0, 1, 2), **over):
    world = FakeWorld(lists=[rows], after=["withdraw"])
    Lists(monkeypatch, world, lists, good)
    nav = navigate(world, "story", **over)
    assert nav.run().outcome == "defeated"
    return [entry for entry in world.log if entry != "battle"]


def test_a_strong_support_is_better_than_the_guest_on_top(monkeypatch):
    guest = (0, 18, False, servant(3))
    assert story(monkeypatch, {"all": [[guest, (1, 90, False, servant())]]}, good=()) == ["all:1"]
    # A good class is looked at first, also further down
    lists = {"all": [[guest, (1, 60, False, servant())]], "archer": [[(1, 60, True, servant(3))], [(2, 100, True, servant())]]}
    assert story(monkeypatch, lists) == ["scroll", "archer:2"]


def test_it_goes_back_to_the_best_one_if_nobody_is_strong(monkeypatch):
    lists = {"all": [[(0, 18, False, servant(3))], [(1, 30, False, servant(3))]],
             "archer": [[(1, 40, True, servant(4))], [(2, 20, True, servant(3))]]}
    # The third time the list has not moved, so that was the end
    assert story(monkeypatch, lists) == ["scroll"] * 3 * 2 + ["archer:1"]
    lists["archer"][1] = [(2, 50, True, servant(4))]
    assert story(monkeypatch, lists) == ["scroll"] * (3 * 2 + 1) + ["archer:2"]


def test_it_scrolls_down_four_times(monkeypatch):
    weak = [[(n, 40, True, servant(4))] for n in range(9)]
    strong = {n: [*weak[:n], [(n + 2, 90, True, servant())]] for n in (4, 5)}
    assert story(monkeypatch, {"all": weak[:1], "archer": strong[4]}, rows=range(12)) == ["scroll"] * 4 + ["archer:6"]
    assert "archer:7" not in story(monkeypatch, {"all": weak[:1], "archer": strong[5]}, rows=range(12))


def test_views_with_only_guests_of_the_story_do_not_count(monkeypatch):
    guest, strong = [(n, 20, True, servant(3), True) for n in range(9)], (8, 90, True, servant())
    assert story(monkeypatch, {"all": [guest[:1]], "archer": [guest[:2], guest[2:3], *[[(4, 40, True, servant())]] * 4, [strong]]},
                 rows=range(12)) == ["scroll"] * 6 + ["archer:8"]
    # If there is nobody else, it does not go on for ever
    only = [[g] for g in guest]
    assert story(monkeypatch, {"all": only, "archer": only}, rows=range(12)).count("scroll") == 7 * 2


def test_the_first_support_is_taken_if_nothing_is_readable(monkeypatch):
    assert story(monkeypatch, {}) == ["all:0"]


def test_farming_and_wanted_supports_are_as_before(monkeypatch, tmp_path):
    monkeypatch.setattr(navigator, "read_supports", lambda *a: pytest.fail("only for story quests without a wish"))
    world = FakeWorld(lists=[(0, 1, 2)])
    navigate(world).run()
    assert world.log[0] == "all:0"


# -- the battle is planned with this servant ---------------------------------------------------
@pytest.mark.parametrize("face,party,ces", [(servant(number=15), "15", ""), (None, "koyan", "kaleidoscope")])
def test_the_picked_support_replaces_the_configured_one(monkeypatch, face, party, ces):
    world = PartyWorld(lists=[(0, 1, 2)], after=["withdraw"])  # the ribbon is on slot 3
    Lists(monkeypatch, world, {"all": [[(1, 100, True, face)]]}, good=())
    nav = party_nav(world, "story", ces=["", "", "kaleidoscope", "", "", ""])
    assert nav.run().outcome == "defeated"
    assert next(entry for entry in world.log if entry != "scroll") == "all:1"
    assert nav.cfg.party == ["arcueid", "koyan", party, "mash", "arash", "waver"] and nav.cfg.ces[2] == ces
    if face:  # its levels come from the party screen, although reading the party is off
        assert nav.cfg.np_levels[2] == 2 and nav.cfg.skill_levels[2] == [10, 10, 10] and nav.cfg.append2[2] == 0


@pytest.mark.parametrize("text,expected", [
    ("1/1/- 1", ((1, 1, 1), 1)), ("4/-/- 2", ((4, 1, 1), 2)), ("10/10/- 5", ((10, 10, 1), 5)),
    ("-/1/1 1", (None, None)), ("1/-/1 1", (None, None)), ("11/1/- 1", (None, None)), ("0/-/- 1", (None, None)),
])
def test_locked_skills(text, expected):
    levels, _ = parse_skill_bar_text(text)
    assert levels == expected[0]
    assert expected[0] is None or parse_skill_bar_text(text) == expected


@pytest.mark.parametrize("size", SIZES)
def test_a_party_with_empty_places(size):
    frame, loc = screen(size, [(sample("party_ribbon_gaps"), 0, 272), (sample("party_status_gaps"), 0, 606)])
    assert party_places(frame, loc) == [0, 1, 2, 5] and party_support_slot(frame, loc) == 2
    reads = read_party_from_frames([frame], loc)
    assert reads[0] == PartySlotRead(0, (1, 1, 1), 1) and reads[2] == PartySlotRead(2, (10, 10, 10), 5)
    assert reads[3:] == [PartySlotRead(3), PartySlotRead(4), PartySlotRead(5, (1, 1, 1), 1)]


def test_the_cards_stand_higher_on_a_long_screen():
    image = np.zeros((1080, 2340, 3), np.uint8)
    for name, y in (("ribbon", 234), ("status", 570)):
        part = sample(f"party_{name}_wide")
        image[y : y + part.shape[0]] = part
    frame = Frame(image, "Kr")
    loc = Locations(frame.geo)
    assert party_places(frame, loc) == [0, 1, 2, 5] and party_support_slot(frame, loc) == 2


def test_levels_after_an_empty_place_belong_to_the_next_servant(monkeypatch):
    world = PartyWorld(after=["withdraw"], support=5)
    monkeypatch.setattr(navigator, "party_places", lambda frame, loc: [0, 1, 2, 5])
    nav = party_nav(world, "farm", party=["arcueid", "koyan", "mash", "arash"], read_party_on_confirm=True)
    nav.run()
    assert nav.cfg.np_levels[:4] == [2, 1, 2, 1] and nav.cfg.skill_levels[3] == [1, 1, 3]
    assert nav._support_slot(Frame(PartyWorld(mode="party", support=5).screenshot(), "Kr")) == 3
    monkeypatch.setattr(navigator, "party_places", lambda frame, loc: list(range(6)))
    assert nav._support_slot(Frame(PartyWorld(mode="party", support=1).screenshot(), "Kr")) == 1
