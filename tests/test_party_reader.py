"""The party screen: skill, NP and append levels of the bars that alternate, and whose place the support has."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from fake_screens import Canvas, bgr
from harness.geometry import Geometry, Point
from harness.locations import Locations
from harness.party_reader import (
    UNREADABLE, PartySlotRead, classify_party_badge, parse_append_bar_text, parse_skill_bar_text, party_support_slot,
    read_party_from_frames,
)
from harness.vision import ASSETS, Frame
from samples import draw_costs, sample_picture

YELLOW, CYAN, BLUE = (27, 200, 230), (95, 210, 240), (110, 200, 230)  # HSV


def status_bar(text, icon, background=(100, 60, 80)):
    """The bar of one card at 1920x1080: an icon made of dots, then white text with a black outline."""
    img = np.full((40, 272, 3), bgr(background), np.uint8)
    for a in np.arange(8) * np.pi / 4:
        centre = round(19 + 12 * np.cos(a)), round(20 + 12 * np.sin(a))
        cv2.circle(img, centre, 5, (0, 0, 0), -1)
    for a in np.arange(8) * np.pi / 4:
        centre = round(19 + 12 * np.cos(a)), round(20 + 12 * np.sin(a))
        cv2.circle(img, centre, 3, bgr(icon), -1)
    ink, x = np.zeros((40, 272), np.uint8), 41
    for char in text:
        if char == " ":
            x += 44
        elif char == "/":
            cv2.line(ink, (x + 2, 30), (x + 9, 14), 255, 2)
            x += 18
        elif char == "-":
            ink[22:26, x + 1 : x + 10] = 255
            x += 17
        else:
            glyph = cv2.imread(str(ASSETS / "party_digits" / f"{char}_0.png"), 0)
            columns = np.flatnonzero(glyph.max(axis=0) > 127)
            glyph = cv2.resize(glyph[:, columns[0] : columns[-1] + 1], None, fx=22 / 24, fy=22 / 24)
            ink[11:33, x : x + glyph.shape[1]] = glyph
            x += glyph.shape[1] + 7
    img[cv2.dilate(ink, np.ones((5, 5), np.uint8)) > 127] = 0
    img[ink > 127] = 255
    return img


BARS = [("7/10/1 2", "-/-/-/-/1"), ("10/1/6 1", "-/10/-/-/6"), ("10/10/10 2", "-/-/-/-/-"),
        ("10/9/9 3", "-/2/-/-/3"), ("1/1/5 5", "-/-/-/-/-"), ("1/1/3 1", "10/9/8/7/4")]


def party_frame(size, view, bars=BARS, support=2) -> Frame:
    """`view`: 0 = skills and NP, 1 = append skills. Without `support` there is no ribbon."""
    canvas = Canvas(size)
    full, loc, geo = canvas.image, canvas.loc, canvas.geo

    def put(img, r):
        (x0, y0), (x1, y1) = geo.to_screen(Point(r.x, r.y)), geo.to_screen(Point(r.x + r.w, r.y + r.h))
        full[y0:y1, x0:x1] = cv2.resize(img, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)

    for slot, texts in enumerate(bars):
        put(status_bar(texts[view], (YELLOW, CYAN)[view]), loc.party_status_icon(slot)._replace(w=363))
    if support is not None:
        ribbon = np.full((37, 165, 3), 250, np.uint8)
        ribbon[8:30, 20:150:4] = ribbon[8:30, 21:150:4] = bgr((178, 200, 200))
        put(ribbon, loc.party_support_ribbon(support))
    draw_costs(full, loc)
    return Frame(full, "Kr")


def test_party_badge_colours():
    crop = lambda icon, background=(0, 0, 80): status_bar("", icon, background)[:, :38]  # noqa: E731
    assert classify_party_badge(crop(YELLOW)) == "skills"
    assert classify_party_badge(crop(CYAN)) == classify_party_badge(crop(BLUE)) == "append"
    # Card art of the other colour behind the icon
    assert classify_party_badge(crop(YELLOW, CYAN)) == "skills" and classify_party_badge(crop(CYAN, YELLOW)) == "append"
    for other in ((0, 0, 80), (0, 0, 250), (60, 200, 200), (4, 200, 200)):
        assert classify_party_badge(crop(other)) == "unknown"
    assert classify_party_badge(np.zeros((0, 0, 3), np.uint8)) == "unknown"


@pytest.mark.parametrize(
    "text,expected",
    [("7/10/1 2", ((7, 10, 1), 2)), ("10/10/10 5", ((10, 10, 10), 5)), ("\u2738 7 / 1 0/ 1  \u271d 2", ((7, 10, 1), 2)),
     ("7|10\\1 2", ((7, 10, 1), 2)), ("7 10/1 2", ((7, 10, 1), 2)), ("lO/1/6 1", ((10, 1, 6), 1)),
     ("7/10/12", ((7, 10, 1), 2)), ("10/10/105", ((10, 10, 10), 5)), ("10/10/10", ((10, 10, 10), None)),
     ("10/10/10 9", ((10, 10, 10), None)), ("11/1/1 2", (None, 2)), ("0/1/1 2", (None, 2)),
     (f"1{UNREADABLE}/1/6 1", (None, 1)), (f"7/10/1{UNREADABLE}", (None, None)), ("-/-/-/-/1", (None, None)),
     ("7/10", (None, None)), ("", (None, None))],
)
def test_skill_bar_text(text, expected):
    assert parse_skill_bar_text(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [("-/-/-/-/1", (0, 1)), ("-/10/-/-/1", (10, 1)), ("-/-/-/-/-", (0, 0)), ("-/10/-/-/6", (10, 6)),
     ("10/9/8/7/4", (9, 4)), ("\u2756 - / 1 0 /\u2014|\u2013/ 6", (10, 6)), ("- 10 - - 6", (10, 6)), ("-/-/-/-1", (0, 1)),
     (f"-/1{UNREADABLE}/-/-/1", None), ("-/11/-/-/1", None), ("-//-/-/1", None), ("-/-/-/1", None),
     ("7/10/1 2", None), ("", None)],
)
def test_append_bar_text(text, expected):
    assert parse_append_bar_text(text) == expected


REAL_PARTY = [((7, 10, 1), 2), ((10, 1, 6), 1), ((10, 10, 10), 2), ((10, 9, 9), 3), ((1, 1, 5), 5), ((1, 1, 3), 1)]


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1600)])
def test_party_levels_on_a_real_screenshot(size):
    img = np.zeros((1080, 1920, 3), np.uint8)
    for name, y in (("ribbon", 272), ("status", 606)):
        crop = sample_picture(f"party_{name}_16x9.png")
        img[y : y + crop.shape[0]] = crop
    geo = Geometry(*size)
    full = np.zeros((size[1], size[0], 3), np.uint8)
    full[geo.offset_y : geo.offset_y + geo.area_h] = cv2.resize(img, (geo.area_w, geo.area_h), interpolation=cv2.INTER_AREA)
    draw_costs(full, Locations(geo))
    frame = Frame(full, "Kr")
    reads = read_party_from_frames([frame], Locations(geo))
    assert [(r.skill_levels, r.np_level) for r in reads] == REAL_PARTY
    assert all(r.append2 is None and r.append5 is None for r in reads)  # the other view was not on screen
    assert party_support_slot(frame, Locations(geo)) == 2

@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
def test_both_party_views_are_merged(size):
    loc = Locations(Geometry(*size))
    frames = [party_frame(size, view) for view in (0, 1)]
    levels = [(0, 1), (10, 6), (0, 0), (2, 3), (0, 0), (9, 4)]
    expected = [PartySlotRead(i, *skills, *append) for i, (skills, append) in enumerate(zip(REAL_PARTY, levels))]
    assert read_party_from_frames(frames, loc) == expected
    assert read_party_from_frames(frames[::-1], loc) == expected
    assert party_support_slot(frames[0], loc) == 2

    contradiction = party_frame(size, 0, [("7/10/1 3", ""), *BARS[1:]])
    reads = read_party_from_frames([*frames, contradiction], loc)
    assert reads[0] == PartySlotRead(0, (7, 10, 1), None, 0, 1) and reads[1:] == expected[1:]
    blank = Canvas(size).frame
    assert read_party_from_frames([blank], loc) == [PartySlotRead(i) for i in range(6)]
    assert party_support_slot(blank, loc) is None
    custom = read_party_from_frames(frames[:1], loc, reader=lambda crop: "1/2/3 4")
    assert custom == [PartySlotRead(i, (1, 2, 3), 4) for i in range(6)]
