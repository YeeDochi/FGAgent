"""The support list of a story quest: who is in it, and who is better."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from harness import support_pick
from harness.face_cache import Face
from harness.geometry import Point
from harness.geometry import Geometry
from harness.locations import Locations
from harness.party_reader import (
    PartySlotRead, parse_skill_bar_text, party_places, party_support_slot, read_party_from_frames,
)
from harness.support_pick import ENOUGH, Support, good_tabs, read_supports
from harness.vision import Frame
from samples import draw_costs, sample_picture
from fake_screens import needs_faces

SIZES = [(1280, 720), (1920, 1080)]
ROWS = {"good": 280, "bad": 580, "both": 580}  # height on the screen that each sample was cut from


def sample(name):
    return sample_picture(f"{name}.png")


def screen(size, parts, costs=()):
    """Crops of real 1920x1080 screenshots, [(picture, x, y)], on an otherwise black screen."""
    img = np.zeros((1080, 1920, 3), np.uint8)
    for crop, x, y in parts:
        img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    draw_costs(img, Locations(Geometry(*size)), costs)
    frame = Frame(img, "Kr")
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


def test_a_support_with_an_unreadable_level_is_left_out(monkeypatch):
    monkeypatch.setattr(support_pick, "_matcher", lambda: None)
    read = support_pick._level
    monkeypatch.setattr(support_pick, "_level", lambda gray, tile, guest: None if guest else read(gray, tile, guest))
    assert [s.level for s in read_supports(*support_screen((1920, 1080), "good"))] == [120]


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
    frame, loc = screen(size, [(sample("party_ribbon_gaps"), 0, 272), (sample("party_status_gaps"), 0, 606)], costs=[0, 1, 2, 5])
    assert party_places(frame, loc) == [0, 1, 2, 5] and party_support_slot(frame, loc) == 2
    reads = read_party_from_frames([frame], loc)
    assert reads[0] == PartySlotRead(0, (1, 1, 1), 1) and reads[2] == PartySlotRead(2, (10, 10, 10), 5)
    assert reads[3:] == [PartySlotRead(3), PartySlotRead(4), PartySlotRead(5, (1, 1, 1), 1)]


def test_the_cards_stand_higher_on_a_long_screen():
    image = np.zeros((1080, 2340, 3), np.uint8)
    for name, y in (("ribbon", 234), ("status", 570)):
        part = sample(f"party_{name}_wide")
        image[y : y + part.shape[0]] = part
    loc = Locations(Geometry(2340, 1080))
    draw_costs(image, loc, [0, 1, 2, 5])
    frame = Frame(image, "Kr")
    assert party_places(frame, loc) == [0, 1, 2, 5] and party_support_slot(frame, loc) == 2
