"""Battle HUD numbers: synthetic screens at several sizes, and the real captures in `debug_run2/` if they are there."""
from __future__ import annotations

import hashlib
import time
from functools import partial
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness.battle_ocr import (
    BattleHud, read_ally_hp, read_ally_np, read_battle_hud, read_crit_stars, read_enemy_hp, read_wave_counter,
)
from harness.geometry import Geometry
from harness.locations import Locations
from harness.vision import ASSETS, Frame, load_template, locations_for
from fake_screens import battle_screen
from samples import sample_picture

SIZES = [(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (2560, 1600)]  # the last one has black bars
CAPTURES = Path(__file__).parent.parent / "debug_run2"
FILES = {",": "comma", "%": "percent", "/": "slash", "(": "open", ")": "close"}
MENU_X = 2392  # script x of the battle menu on the captures; `Locations` alone assumes 2262

HUD = BattleHud([15175, 987, 12340], [0, 68, 300], [None, 1234567, 890], 47, (2, 3))


# -- drawing -----------------------------------------------------------------------------------
# Positions are pixels of the real 1920x1080 captures, not those of `Locations`, so that a wrong region shows up.
def put(img, char, x, y, font=1.0):
    """Draw a character with its centre at `x`, `y`."""
    path = ASSETS / "battle_digits" / f"{FILES.get(char, char)}.png"
    glyph = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE).astype(np.float32)
    h, w = glyph.shape
    left, top = int(x - font * w / 2) - 2, int(y - font * h / 2) - 2
    size = int(font * w) + 5, int(font * h) + 5
    move = np.array([[font, 0, x - font * (w - 1) / 2 - left], [0, font, y - font * (h - 1) / 2 - top]], np.float32)
    alpha, ink = (cv2.warpAffine(a, move, size)[..., None] for a in ((glyph > 0).astype(np.float32), glyph))
    area = img[top : top + size[1], left : left + size[0]]
    area[:] = np.clip(area * (1 - alpha) + ink, 0, 255).round()


def put_number(img, text, x, y, font=1.0, comma=","):
    """Right-aligned: the last digit has its centre at `x`."""
    digits = str(text)
    for i, char in enumerate(reversed(digits)):
        if comma is not None and i and i % 3 == 0:
            if comma:
                put(img, comma, x + 3.7 * font, y + 11.5 * font, font)
            x -= 7.3 * font
        put(img, char, x, y, font)
        x -= 15.2 * font


def put_hp(img, slot, value, **kw):
    put_number(img, value, 428.1 + 476.2 * slot, 947, **kw)


def put_np(img, slot, value, percent=True):
    put_number(img, value, 402.3 + 476.2 * slot, 1001, comma=None)
    if percent:
        put(img, "%", 418 + 476.2 * slot, 1001)


def put_enemy(img, slot, value, **kw):
    put_number(img, value, 317.5 + 375 * slot, 77.1, 1.1, **kw)


def put_stars(img, value, brackets="()"):
    side = 6.1 * (len(str(value)) - 1)
    put_number(img, value, 1625.8 + side, 1031, 0.8, comma=None)
    for char, x in zip(brackets, (1615.5 - side, 1636.1 + side)):
        if char != " ":
            put(img, char, x, 1031, 0.8)


def put_wave(img, current, total, dx=0.0):
    for char, x in ((current, 1337.8), ("/", 1360), (total, 1382.2)):
        put(img, str(char), x + dx, 36.7, 1.2)


def background(seed=0):
    """Blurred colours, as bright and as dark as the scenery gets."""
    small = np.random.default_rng(seed).integers(0, 256, (18, 32, 3), np.uint8)
    return cv2.resize(small, (1920, 1080), interpolation=cv2.INTER_CUBIC)


def draw_hud(img, hud: BattleHud):
    for slot in range(3):
        if hud.ally_hp[slot] is not None:
            put_hp(img, slot, hud.ally_hp[slot])
        if hud.ally_np[slot] is not None:
            put_np(img, slot, hud.ally_np[slot])
        if hud.enemy_hp[slot] is not None:
            put_enemy(img, slot, hud.enemy_hp[slot])
    if hud.stars is not None:
        put_stars(img, hud.stars)
    if hud.wave is not None:
        put_wave(img, *hud.wave)
    return img


def resized(img, size):
    """The screenshot on another 16:9 or taller screen, with black bars if it is taller."""
    w, h = size
    inner = w * 9 // 16
    if w != 1920:
        img = cv2.resize(img, (w, inner), interpolation=cv2.INTER_AREA if w < 1920 else cv2.INTER_CUBIC)
    top = (h - inner) // 2
    return cv2.copyMakeBorder(img, top, h - inner - top, 0, 0, cv2.BORDER_CONSTANT)


def locations(size=(1920, 1080)):
    loc = Locations(Geometry(*size))
    loc.master_x = MENU_X
    return loc


# -- reading -----------------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
def test_hud_at_every_resolution(size):
    img, loc = resized(draw_hud(background(), HUD), size), locations(size)
    assert read_battle_hud(img, loc) == HUD
    assert read_battle_hud(Frame(img, "Kr"), loc) == HUD
    assert read_battle_hud(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), loc) == HUD
    assert (read_ally_hp(img, loc), read_ally_np(img, loc), read_enemy_hp(img, loc), read_crit_stars(img, loc),
            read_wave_counter(img, loc)) == (HUD.ally_hp, HUD.ally_np, HUD.enemy_hp, HUD.stars, HUD.wave)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (3840, 2160)])
def test_every_digit_in_every_place(size):
    loc = locations(size)
    for d in range(10):
        other = (d + 3) % 10
        hud = BattleHud([int(f"1{d}{other}{d}{other}"), int(f"1{other}{d}"), d],
                        [d, int(f"1{d}{other}"), int(f"2{other}{d}")],
                        [int(f"9{other}{d}{other}{d}{other}{d}"), int(f"4{d}{other}{d}"), int(f"7{d}{other}{d}{other}{d}")],
                        d if d % 2 else 10 + d, (min(d, 1) + d // 2, 9) if d else (1, 1))
        assert read_battle_hud(resized(draw_hud(background(d), hud), size), loc) == hud


def test_wide_screen():
    """The only wide Korean picture that FGA has, without the parts that are not read."""
    img = sample_picture("battle_hud_wide_kr.png")
    loc = Locations(Geometry(img.shape[1], img.shape[0]))
    assert loc.wide
    assert read_battle_hud(img, loc) == BattleHud([16743, 16118, 20709], [50, 0, 0], [27220, 29589, 30188], 0, (1, 3))


def test_regions_follow_the_wide_layout():
    geo = Geometry(2400, 1080)
    wide, flat = Locations(geo), Locations(Geometry(1920, 1080))
    assert wide.wide and not flat.wide
    for slot in range(3):
        for area in (Locations.ally_hp, Locations.ally_np, *(partial(Locations.skill_frame, skill=k) for k in range(3))):
            a, b = area(wide, slot), area(flat, slot)
            assert (a.x - b.x, a.y - b.y) == pytest.approx((100, -43.5))
        assert wide.enemy_hp(slot).x - flat.enemy_hp(slot).x == 156
    for r in (*map(wide.ally_hp, range(3)), wide.star_total, wide.wave_counter):
        assert r.x >= 0 and r.y >= 0 and r.x + r.w <= geo.right and r.y + r.h <= geo.bottom


def test_wave_counter_finds_the_menu_it_moves_with():
    img = background()
    put_wave(img, 2, 3)
    loc = Locations(Geometry(1920, 1080))
    assert read_wave_counter(img, loc) is None  # neither the counter nor the menu is where `loc` assumes them
    menu = load_template("battle_menu", "Kr")
    h, w = menu.shape
    x, y = round(MENU_X * 0.75 - w * 0.75), 285
    img[y : y + round(h * 1.5), x : x + round(w * 1.5)] = cv2.cvtColor(
        cv2.resize(menu, (round(w * 1.5), round(h * 1.5)), interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
    assert read_wave_counter(img, loc) == read_wave_counter(Frame(img, "Kr"), loc) == (2, 3)
    assert loc.master_x != MENU_X  # the caller's object is left alone


def test_screenshot_of_another_size_is_refused():
    with pytest.raises(ValueError, match="1920x1080"):
        read_ally_hp(background(), Locations(Geometry(1280, 720)))


# -- not guessing ------------------------------------------------------------------------------
NOTHING = BattleHud([None] * 3, [None] * 3, [None] * 3, None, None)


def test_empty_slots_and_other_screens_read_as_none():
    img = background(1)
    put_enemy(img, 1, 14515)
    assert read_enemy_hp(img, locations()) == [None, 14515, None]
    rng = np.random.default_rng(5)
    for screen in (background(2), np.zeros((1080, 1920, 3), np.uint8), np.full((1080, 1920, 3), 255, np.uint8),
                   rng.integers(0, 256, (1080, 1920, 3), np.uint8), battle_screen().image):
        assert read_battle_hud(screen, locations()) == NOTHING


@pytest.mark.parametrize("sample,size", [("break1_charge0of4_wide", (1521, 720)), ("break0_charge1of5_16x9", (1280, 720))])
def test_the_japanese_font_is_not_guessed(sample, size):
    crop = sample_picture(f"{sample}.png")
    img = np.zeros((size[1], size[0], 3), np.uint8)
    img[: crop.shape[0], : crop.shape[1]] = crop
    assert read_enemy_hp(img, Locations(Geometry(*size), "Jp")) == [None] * 3


@pytest.mark.parametrize("cover", [(376, 405, 930, 950), (376, 405, 946, 965), (362, 382, 930, 965)])
def test_partly_covered_number_is_not_cut_short(cover):
    """An effect over the middle of "12,565" once turned it into a believable "5"."""
    img = background(3)
    for slot in range(3):
        put_hp(img, slot, 12565)
    assert read_ally_hp(img, locations()) == [12565] * 3
    x0, x1, y0, y1 = cover
    img[y0:y1, x0:x1] = (40, 60, 240)
    assert read_ally_hp(img, locations()) == [None, 12565, 12565]


@pytest.mark.parametrize("rows", [(985, 1001), (1002, 1020)])
def test_half_covered_leading_digit_is_noticed(rows):
    img = background(3)
    for slot in range(3):
        put_np(img, slot, 96)
    assert read_ally_np(img, locations()) == [96] * 3
    img[rows[0] : rows[1], 370:387], img[rows[0] : rows[1], 387:395] = 255, 0
    assert read_ally_np(img, locations()) == [None, 96, 96]  # not 6


@pytest.mark.parametrize("first, rows", [("1", (930, 947)), ("8", (944, 965))])
def test_art_that_looks_like_half_a_digit_does_not_hide_five_digits(first, rows):
    """The dress and the belt of a servant did, turn after turn."""
    plain = background(3)
    img = plain.copy()
    for slot, value in enumerate((f"{first}14175", f"{first}7575", f"{first}14175")):
        put_hp(img, slot, value)
    for x in (345, 836):  # the first digit of two of them, but only one half of it
        part = slice(*rows), slice(x - 9, x + 10)
        img[part] = plain[part]
    assert read_ally_hp(img, locations()) == [14175, None, int(f"{first}14175")]


def test_armor_that_looks_like_half_a_digit_does_not_hide_four_digits():
    """That of Gilgamesh did in the light battles of Orleans, so the model took him for a servant of the highest level."""
    img, sample = np.zeros((720, 1280, 3), np.uint8), sample_picture("ally_hp_armor.png")
    img[618 : 618 + sample.shape[0], 204 : 204 + sample.shape[1]] = sample
    assert read_ally_hp(img, Locations(Geometry(1280, 720))) == [7575, None, None]


def test_numbers_of_the_wrong_form_read_as_none():
    img = background(4)
    put_hp(img, 0, 12565, comma="")  # no comma: the leading digits may be scenery
    put_hp(img, 1, "05")
    put(img, ",", 1380.5 - 2 * 15.2 - 11.5, 958.5)  # a comma, but nothing before it
    put_hp(img, 2, 565)
    put_np(img, 0, 50, percent=False)
    put_np(img, 1, 301)
    put_np(img, 2, "00")
    put_stars(img, 12, brackets="( ")
    put_wave(img, 3, 2)
    assert read_battle_hud(img, locations()) == NOTHING


def test_stars_are_the_total_in_brackets():
    img = background(6)
    put(img, "9", 1570, 1023, 1.9)  # the big number shows something else
    for stars in (0, 7, 10, 99):
        shown = img.copy()
        put_stars(shown, stars)
        assert read_crit_stars(shown, locations()) == stars


# -- real captures -----------------------------------------------------------------------------
# Read by eye.
REAL = {
    "turn_01_battle": BattleHud([15175, 13190, 15148], [0, 0, 10], [None, 14515, 14515], 0, (1, 3)),
    "turn_01_battle2": BattleHud([15175, 14259, 15148], [0, 0, 10], [None, 14515, 14515], 10, (1, 3)),
    "turn_02_battle": BattleHud([13675, 13259, 14148], [0, 40, 30], [13233, 35834, 13233], 3, (2, 3)),
    "turn_03_battle": BattleHud([13175, 13259, 14148], [0, 60, 30], [None, 38915, 47231], 7, (3, 3)),
    "turn_04_battle": BattleHud([12675, 13259, 14148], [15, 60, 56], [None, None, 47231], 6, (3, 3)),
    "turn_05_battle": BattleHud([10829, 11559, 14148], [18, 71, 96], [None, None, 26029], 2, (3, 3)),
    "turn_06_battle": BattleHud([10329, 11559, 12565], [20, 78, 100], [None, None, 12331], 2, (3, 3)),
}
# Recording another battle overwrites the files, so make sure that they are still the ones above.
MD5 = {
    "turn_01_battle": "d56385bb",
    "turn_01_battle2": "aa17bcaf",
    "turn_02_battle": "1490198b",
    "turn_03_battle": "c4db72f1",
    "turn_04_battle": "a452bb6a",
    "turn_05_battle": "cfe4ae96",
    "turn_06_battle": "a2d145a0",
    "turn_05_cards": "1532d41d",
    "turn_06_cards": "1fec278a",
}


def capture(name):
    path = CAPTURES / f"{name}.png"
    raw = path.read_bytes() if path.exists() else b""
    if hashlib.md5(raw).hexdigest()[:8] != MD5[name]:
        pytest.skip(f"The capture {path.name} is not here; it is personal and not in the repository")
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


@pytest.mark.parametrize("name", REAL)
def test_real_captures(name):
    img = capture(name)
    for size in SIZES:
        frame = Frame(resized(img, size), "Kr")
        assert read_battle_hud(frame, locations_for(frame)) == REAL[name], size
    assert read_battle_hud(img, Locations(Geometry(1920, 1080))) == REAL[name]


@pytest.mark.parametrize("name", ["turn_05_cards", "turn_06_cards"])
def test_real_number_behind_a_card_effect_is_not_guessed(name):
    assert read_ally_hp(capture(name), locations())[2] is None  # its last digit alone is clear


def test_reading_is_fast():
    img, loc = draw_hud(background(), HUD), locations()
    times = []
    for _ in range(15):
        start = time.perf_counter()
        read_battle_hud(img, loc)
        times.append(time.perf_counter() - start)
    assert min(times) < 0.025  # the best run, so that a busy machine does not fail it
