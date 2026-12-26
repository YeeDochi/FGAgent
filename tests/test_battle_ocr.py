"""Battle HUD numbers: synthetic screens at several sizes, and the real captures in `debug_run2/` if they are there."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness.__main__ import main
from harness.battle_ocr import (
    BattleHud, read_ally_hp, read_ally_np, read_battle_hud, read_crit_stars, read_enemy_hp, read_wave_counter,
)
from harness.geometry import Geometry
from harness.locations import Locations
from harness.state import BattleState
from harness.vision import ASSETS, DigitReader, Frame, load_template, locations_for
from samples import sample_picture
from test_harness import ENEMY, FakeGame, StubClient, draw_enemy, make_config, make_loop, save_png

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
        for name in ("ally_hp", "ally_np"):
            a, b = getattr(wide, name)(slot), getattr(flat, name)(slot)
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
                   rng.integers(0, 256, (1080, 1920, 3), np.uint8), FakeGame().screenshot()):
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


# -- battle state ------------------------------------------------------------------------------
def battle(hud, enemies=(), **over):
    """A state that has read one screen of the fake game with these numbers on it."""
    img = FakeGame().screenshot()
    for slot in enemies:
        draw_enemy(img, slot)
    draw_hud(img, hud)
    state = BattleState(make_config(**over))
    see(state, img, new_turn=True)
    return state


def see(state, img, new_turn=False):
    frame = Frame(img, "Kr")
    if new_turn:
        state.begin_turn(frame, locations())
    state.read_battle(frame, locations())


def screen(hud, enemies=()):
    img = FakeGame().screenshot()
    for slot in enemies:
        draw_enemy(img, slot)
    return draw_hud(img, hud)


TWO = [[{**ENEMY, "name": n, "break_bars": []} for n in ("left", "right")]] * 3


def test_request_carries_what_the_screen_shows():
    s = battle(BattleHud([15175, 13259, 14148], [15, 60, 100], [None, 38915, 47231], 7, (2, 3)), (1, 2), waves=TWO)
    req = s.request()
    assert [(p["hp"], p["np"]) for p in req["party"]] == [(15175, 15.0), (13259, 60.0), (14148, 100.0)]
    assert [(e["name"], e["hp"], e["alive"]) for e in req["enemies"]] == [("left", 38915, True), ("right", 47231, True)]
    assert (req["stars"], req["wave"], req["total_waves"]) == (7, 2, 3)
    assert s.snapshot()["ocr"] == {
        "wave": 2, "party_hp0": 15175, "party_hp1": 13259, "party_hp2": 14148, "party_np0": 15, "party_np1": 60,
        "party_np2": 100, "stars0": 7, "enemy_hp0": None, "enemy_hp1": 38915, "enemy_hp2": 47231}


def test_enemy_without_hp_is_dead_unless_its_bar_is_there():
    both = BattleHud([None] * 3, [None] * 3, [None, 38915, 47231], None, (1, 3))
    s = battle(both, (1, 2), waves=TWO)
    one = BattleHud([None] * 3, [None] * 3, [None, None, 26029], None, (1, 3))
    see(s, screen(one, (1, 2)))  # only the number is covered
    assert s.enemy_alive[:2] == [True, True] and s.enemy_hp[:2] == [38915, 26029]
    see(s, screen(one, (2,)))
    assert s.enemy_alive[:2] == [False, True] and s.request()["enemies"][0]["hp"] == 0 and s.target == 1
    see(s, screen(BattleHud([None] * 3, [None] * 3, [None] * 3, None, (1, 3)), (2,)))  # nothing readable: keep it all
    assert s.enemy_alive[:2] == [False, True] and s.enemy_hp[1] == 26029

    # An enemy that is only in the config is not there, unless nothing can be read at all
    three = [[{**ENEMY, "name": n, "break_bars": []} for n in "abc"]]
    assert battle(both, (1, 2), waves=three).enemy_alive == [False, True, True]
    assert battle(NOTHING, (1, 2), waves=three).enemy_alive == [True] * 3

    # Without the gauges, the numbers alone tell where the enemies are
    s = battle(both, waves=TWO, visual_gauges=False)
    assert s.enemy_slots[:2] == [1, 2] and s.enemy_hp[:2] == [38915, 47231]


def test_wave_comes_from_the_counter_or_else_from_a_change():
    def at(wave):
        return screen(BattleHud([None] * 3, [None] * 3, [None] * 3, None, wave))

    s = BattleState(make_config(waves=TWO))
    seen = []
    changed = at(None)
    changed[17:57, 1310:1345] = 255 - changed[17:57, 1310:1345]
    for img in (at((2, 3)), at((2, 3)), at((3, 3)), changed, changed):  # joined in wave 2; the last ones are unreadable
        see(s, img, new_turn=True)
        seen.append((s.wave, s.wave_turn))
    assert seen == [(1, 0), (1, 1), (2, 0), (3, 0), (3, 1)]


def test_unreadable_numbers_fall_back_to_taught_digits(tmp_path):
    def write(img, text, x, y):
        cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)

    ocr = {"stars": [[2000, 1300, 160, 80]]}
    sample = np.full((60, 300), 30, np.uint8)
    write(sample, "0123456789", 5, 45)
    DigitReader(tmp_path).teach("stars", sample, "0123456789")
    cfg = make_config(ocr=ocr)
    cfg.digits_dir = str(tmp_path)
    img = np.full((1080, 1920, 3), 30, np.uint8)
    write(img, "42", 1510, 1020)
    s = BattleState(cfg)
    see(s, img)
    assert s.stars == 42
    put_stars(img, 7)
    see(s, img)
    assert s.stars == 7  # the built-in digits come first
    s = BattleState(make_config())
    see(s, np.full((1080, 1920, 3), 30, np.uint8))
    req = s.request()
    assert req["stars"] == 0 and [p["np"] for p in req["party"]] == [0.0] * 3 and "hp" not in req["party"][0]
    assert req["enemies"][0]["hp"] == ENEMY["max_hp"]


def test_stale_np_is_dropped_but_hp_is_kept():
    s = battle(BattleHud([15175] * 3, [80] * 3, [None] * 3, 5, None))
    see(s, screen(NOTHING))
    assert s.np == {} and s.stars is None and s.hp == {0: 15175, 1: 15175, 2: 15175}


def test_check_shows_the_numbers(tmp_path, capsys):
    config = tmp_path / "c.json"
    config.write_text('{"party": ["artoria"], "waves": [[{"name": "x", "class_name": "saber", "max_hp": 1}]], '
                      '"bridge": {"url": "http://127.0.0.1:9", "timeout_s": 0.1}}', encoding="utf-8")
    path = save_png(tmp_path / "s.png", screen(BattleHud([15175, None, 987], [0, 68, 100], [None, 14515, None], 12, None)))
    main(["--config", str(config), "check", "--screenshot", path])
    out = capsys.readouterr().out
    assert "아군 HP 15,175, ?, 987 | NP% 0, 68, 100 | 적 HP ?, 14,515, ? | 스타 12 | 웨이브 ?" in out
    assert "기본값으로 전송: crit" in out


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


def test_real_battle_reaches_the_request():
    images = [capture(f"turn_0{turn}_battle") for turn in range(1, 7)]
    s = BattleState(make_config(waves=[TWO[0], [{**ENEMY, "break_bars": []}] * 3, TWO[0]]))
    for turn, img in enumerate(images, 1):
        want = REAL[f"turn_0{turn}_battle"]
        frame = Frame(img, "Kr")
        loc = locations_for(frame)
        s.begin_turn(frame, loc)
        s.read_battle(frame, loc)
        req = s.request()
        assert [p["hp"] for p in req["party"]] == want.ally_hp and [p["np"] for p in req["party"]] == want.ally_np
        shown = want.enemy_hp if turn == 2 else want.enemy_hp[1:]
        assert [e["hp"] if e["alive"] else None for e in req["enemies"]] == shown
        assert (req["stars"], req["wave"]) == (want.stars, want.wave[0])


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


def test_loop_plays_on_with_numbers_on_screen():
    game = FakeGame(turns=1)
    shot = game.screenshot
    game.screenshot = lambda: draw_hud(shot(), HUD) if game.mode == "battle" else shot()
    loop = make_loop(game, StubClient(), waves=TWO)
    loop.run()
    first = loop.client.requests[0]
    assert sum(c["crit_pct"] for c in first["hand"]) == HUD.stars * 10 and [p["np"] for p in first["party"]] == [0.0, 68.0, 300.0]
