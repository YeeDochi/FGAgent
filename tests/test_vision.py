"""What is seen on the screens of the game: skills, enemies, small cards, tabs, windows, and which screen it is.

Drawn screens, and crops of real ones where they are on this PC.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from fake_screens import Canvas, battle_screen, card_screen, draw_enemy, party_screen
from harness.battle_ocr import BattleHud, read_apples_left, read_battle_hud
from harness.geometry import SCRIPT_TO_IMAGE, Geometry, Point
from harness.locations import STORY_TABS, Locations
from harness.vision import (
    ASSETS, MIN_SIMILARITY, MIN_START_QUESTION, DigitReader, Frame, dialog_kind, fp_summon_screen,
    has_recommended_support_tab, is_apple, is_loading, load_template, mini_card_owner, party_dot, read_enemy_gauge,
    read_mini_hand_colors, screen_name, skill_look, support_tabs_shown,
)
from samples import sample_picture

MINI_FACE_SIMILARITY = 0.60  # with a clear lead. The owner's face scores at least 0.94 there, others at most 0.67


# -- places ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "size,wide,offset,right",
    [
        ((1280, 720), False, (0, 0), 2560),
        ((1920, 1080), False, (0, 0), 2560),
        ((2560, 1600), False, (0, 80), 2560),
        ((2160, 1080), False, (120, 0), 2560),
        ((2400, 1080), True, (0, 0), 3200),
        ((2640, 1080), True, (60, 0), 3360),
    ],
)
def test_geometry_matches_fga_scaling(size, wide, offset, right):
    g = Geometry(*size)
    assert g.is_wide is wide and (g.offset_x, g.offset_y) == offset
    assert g.right == pytest.approx(right, abs=1)


def test_portrait_screen_is_rejected():
    with pytest.raises(ValueError):
        Geometry(1080, 1920)


# -- digits and skills -------------------------------------------------------------------------
def test_digit_reader_learns_and_never_guesses(tmp_path):
    def draw(text):
        img = np.full((60, 40 * len(text) + 20), 30, np.uint8)
        cv2.putText(img, text, (5, 48), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 255, 4)
        return img

    reader = DigitReader(tmp_path)
    assert reader.read("hp", draw("123")) is None  # untaught
    reader.teach("hp", draw("0123456789"), "0123456789")
    assert reader.read("hp", draw("90817")) == 90817
    assert reader.read("hp", draw("12,345")) == 12345
    assert reader.read("hp", np.full((60, 200), 30, np.uint8)) is None
    with pytest.raises(ValueError):
        reader.teach("hp", draw("12"), "123")


def test_skill_icons_on_real_screens():
    """Two rows of a Korean 1920x1080 battle: Mash without her third skill, all others lighting up, and Gilgamesh with only his
    first, next to one on cooldown."""
    rows = np.vsplit(sample_picture("skill_icons.png"), 2)
    looks = [["ready", "ready", None, *["ready"] * 6], ["ready", None, None, "ready", "cooldown", *["ready"] * 4]]
    for row, expected in zip(rows, looks, strict=True):
        img = np.zeros((1080, 1920, 3), np.uint8)
        img[800:930, 20:1420] = row
        frame = Frame(img, "Kr")
        loc = Locations(frame.geo, "Kr")
        assert [skill_look(frame, loc, s, k) for s in range(3) for k in range(3)] == expected


@pytest.mark.parametrize("size", [(1280, 720), (2400, 1080)])
def test_dialog_kinds_are_told_apart(size):
    game = battle_screen(size)  # it stays visible behind the dialog
    assert dialog_kind(game.frame, game.loc) is None
    for kind, (x, y) in (("portraits", (916, 302)), ("buttons", (938, 360))):
        game = battle_screen(size)
        game.center("dialog_close", Point(game.geo.center_x + x, y))
        assert dialog_kind(game.frame, game.loc) == kind


# -- enemy gauges ------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2560, 1600)])
def test_break_bars_and_charge_are_read_from_the_screen(size):
    img = battle_screen(size).image
    draw_enemy(img, 0, breaks=2, charge=1, pips=3)
    draw_enemy(img, 1, breaks=0, charge=0, pips=5)
    draw_enemy(img, 2, breaks=1, charge=4, pips=4, targeted=True)
    frame = Frame(img, "Kr")
    gauges = [read_enemy_gauge(frame, Locations(frame.geo, "Kr"), s) for s in range(3)]
    assert [(g.breaks, g.charge, g.charge_max) for g in gauges] == [(2, 1, 3), (0, 0, 5), (1, 4, 4)]
    assert [g.targeted for g in gauges] == [False, False, True] and all(g.present for g in gauges)


@pytest.mark.parametrize(
    "sample,size,expected",
    [
        ("break1_charge0of4_wide", (1521, 720), [None, (1, 0, 4, True), None]),
        ("break0_charge1of5_16x9", (1280, 720), [(0, 1, 5, True), (0, 1, 5, False)]),  # 3rd is behind an effect
    ],
)
def test_gauges_on_real_screenshots(sample, size, expected):
    crop = sample_picture(f"{sample}.png")
    img = np.zeros((size[1], size[0], 3), np.uint8)
    img[: crop.shape[0], : crop.shape[1]] = crop
    frame = Frame(img, "Jp")
    for slot, want in enumerate(expected):
        g = read_enemy_gauge(frame, Locations(frame.geo, "Jp"), slot)
        assert ((g.breaks, g.charge, g.charge_max, g.targeted) if g.present else None) == want


def test_unclear_gauges_read_as_unknown():
    loc = Locations(Geometry(1280, 720))
    rng = np.random.default_rng(3)
    for img in (battle_screen((1280, 720)).image, np.full((720, 1280, 3), (20, 20, 220), np.uint8),
                np.full((720, 1280, 3), 100, np.uint8), rng.integers(0, 256, (720, 1280, 3), np.uint8)):
        for slot in range(3):
            g = read_enemy_gauge(Frame(img, "Kr"), loc, slot)
            assert (g.present, g.breaks, g.charge) == (False, None, None)
    img = battle_screen((1280, 720)).image
    draw_enemy(img, 0, breaks=2)
    img[62:72, 94:112] = 0  # half of one diamond is hidden: do not report a smaller count
    assert read_enemy_gauge(Frame(img, "Kr"), loc, 0).breaks is None
    img = battle_screen((1280, 720)).image
    draw_enemy(img, 0, breaks=1, charge=1)
    img[55:90, 60:225] = 255  # a skill effect covers the diamonds and the arrows
    g = read_enemy_gauge(Frame(img, "Kr"), loc, 0)
    assert g.present and g.breaks is None and g.charge is None


# -- which screen ------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2340, 1080)])
@pytest.mark.parametrize("left, right", [
    ((255, 255, 255), (255, 255, 255)), ((90, 190, 60), (245, 250, 255)), ((250, 245, 240), (30, 25, 30))])
@pytest.mark.parametrize("top", [615, 632, 657])
def test_words_that_ask_for_a_tap_are_read_over_a_bright_picture(size, left, right, top):
    """What a servant got at the end of a chapter comes with a picture. The words are white, with a blue light around them."""
    geo, words = Geometry(*size), load_template("touch_screen", "Kr").astype(np.float32)
    width = round(geo.right / 2)
    picture = np.empty((720, width, 3), np.float32)
    picture[:, : width // 2 + 40], picture[:, width // 2 + 40 :] = left, right
    picture += np.random.default_rng(1).integers(-6, 7, picture.shape)
    ink = np.zeros((720, width), np.float32)
    ink[top : top + words.shape[0], width // 2 - 49 : width // 2 - 49 + words.shape[1]] = np.clip((words - 60) / 160, 0, 1)
    light = np.clip(.6 - .1 * cv2.distanceTransform((ink < .5).astype(np.uint8), cv2.DIST_L2, 5), 0, 1)

    def screen(image):
        return Frame(cv2.resize(np.clip(image, 0, 255).astype(np.uint8), size, interpolation=cv2.INTER_CUBIC), "Kr")

    lit = picture * (1 - light[..., None]) + np.float32((255, 190, 90)) * light[..., None]
    lit = lit * (1 - ink[..., None]) + 255 * ink[..., None]
    assert screen_name(screen(picture), Locations(geo)) is None
    assert screen_name(screen(lit), Locations(geo)) == "touch"


@pytest.mark.parametrize("question", ["start_question", "start_scene_question"])
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2340, 1080)])
def test_the_question_before_a_quest_is_known(size, question):
    """The menu stays visible behind the window."""
    canvas = Canvas(size)
    canvas.center("menu", canvas.loc.menu)
    assert screen_name(canvas.frame, canvas.loc) == "menu"
    canvas.center(question, canvas.loc.start_question)
    assert screen_name(canvas.frame, canvas.loc) == "start_question"


@pytest.mark.parametrize("question", ["start_question", "start_scene_question"])
def test_the_question_is_known_when_a_bright_picture_shines_through_its_window(question):
    canvas = Canvas((2340, 1080))
    img, loc = canvas.center("menu", canvas.loc.menu).center(question, canvas.loc.start_question).image, canvas.loc
    words, area = load_template(question, "Kr"), loc.start_question
    # Letters keep their brightness, and what is around them gets that of the picture behind the window, which has edges
    x, y = (round(v * SCRIPT_TO_IMAGE) for v in (area.center.x - words.shape[1], area.center.y - words.shape[0]))
    behind = np.where(np.arange(words.shape[1]) // 60 % 2, 185, 105).astype(np.uint8)
    scale = img.shape[0] / 720
    letters = cv2.resize(np.maximum(words, behind), None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    top, left = round(y * scale), round(x * scale)
    img[top : top + letters.shape[0], left : left + letters.shape[1]] = letters[..., None]
    frame = Frame(img, "Kr")
    score = frame.score(words, area)[0]
    assert MIN_START_QUESTION < score < MIN_SIMILARITY
    assert screen_name(frame, loc) == "start_question"


@pytest.mark.parametrize("server, name", [("Kr", "notice"), ("En", None)])
def test_only_the_korean_notice_is_known(server, name):
    loc = Locations(Geometry(1280, 720), server)
    img = np.full((720, 1280, 3), 60, np.uint8)
    button = cv2.cvtColor(load_template("notice_close", "Kr"), cv2.COLOR_GRAY2BGR)
    at = loc.notice_close.center
    x, y = round(at.x / 2 - button.shape[1] / 2), round(at.y / 2 - button.shape[0] / 2)
    img[y : y + button.shape[0], x : x + button.shape[1]] = button
    assert screen_name(Frame(img, server), loc) == name


@pytest.mark.parametrize("template", ["start_quest", "start_quest_small", "start_battle"])
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1440)])
def test_the_party_screen_is_known_by_each_of_its_buttons(size, template):
    canvas = Canvas(size)
    canvas.center(template, canvas.loc.start_quest_search)
    assert screen_name(canvas.frame, canvas.loc) == "party"


def test_an_almost_black_screen_is_waited_for():
    loc = Locations(Geometry(1920, 1080), "Kr")
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[450:620, 650:1270] = 170  # "BATTLE 1/3"
    assert is_loading(Frame(img, "Kr"), loc)
    img[:300] = 90
    assert not is_loading(Frame(img, "Kr"), loc)


@pytest.mark.parametrize("server", ["En", "Kr"])
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080)])
def test_popups_are_recognised_on_every_server(server, size):
    for template, name in {"support_extra": "friend_request", "repeat": "repeat", "retry": "retry"}.items():
        canvas = Canvas(size, server)
        canvas.center(template, getattr(canvas.loc, name))
        assert screen_name(canvas.frame, canvas.loc) == name


def test_battle_screens_are_not_mistaken_for_the_party_screen():
    loc = Locations(Geometry(1280, 720))
    for shown in range(15):
        frame = Frame(party_screen((1280, 720), shown), "Kr")
        assert party_dot(frame, loc) == shown and screen_name(frame, loc) is None
    ended = Canvas()
    for game in (battle_screen(), card_screen(), ended.center("result", ended.loc.result), Canvas()):
        assert party_dot(game.frame, game.loc) is None


def korean_ap_list(part, size=(1920, 1080)):
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[160:860, 440:1480] = sample_picture(f"ap_list_{part}_kr.jpg")
    return cv2.resize(img, size, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (2560, 1440)])
def test_apples_left_are_read_from_the_korean_ap_list(size):
    top, bottom = (Frame(korean_ap_list(part, size), "Kr") for part in ("top", "bottom"))
    loc = Locations(top.geo, "Kr")
    assert [read_apples_left(top, loc, k) for k in ("gold", "silver")] == [165, 46]
    assert [k for k in ("gold", "silver") if is_apple(top, loc, k)] == ["gold", "silver"]
    assert read_apples_left(bottom, loc, "cobalt") == 0 and not is_apple(bottom, loc, "cobalt")


def test_apples_are_told_apart_on_real_screenshots():
    loc = Locations(Geometry(1584, 720))
    r = loc.stamina_list
    seen = {}
    for name in ("top", "bottom"):
        crop = sample_picture(f"ap_list_{name}_wide.png")
        img = np.zeros((720, 1584, 3), np.uint8)
        x, y = round(r.x / 2), round(r.y / 2)
        img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
        frame = Frame(img, "En")
        seen[name] = {k for k in ("gold", "silver", "cobalt", "bronze") if is_apple(frame, loc, k)}
        assert screen_name(frame, loc) == ("stamina" if name == "top" else None)
    assert seen == {"top": {"gold", "silver"}, "bottom": {"cobalt", "bronze"}}


# -- summons -----------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (2400, 1080), (2160, 1080), (2640, 1080), (2560, 1600)])
@pytest.mark.parametrize("screen,seen", [("fp", "banner"), ("result", "result"), ("dialog", "dialog"), ("quartz", None), ("other", None)])
def test_summon_screens_are_told_apart(size, screen, seen):
    canvas = Canvas(size)
    img, loc, geo = canvas.image, canvas.loc, canvas.geo

    def box(r, colour):
        (x0, y0), (x1, y1) = geo.to_screen(Point(r.x, r.y)), geo.to_screen(Point(r.x + r.w, r.y + r.h))
        img[y0:y1, x0:x1] = colour

    if screen in ("fp", "result", "quartz"):
        box(loc.summon_fp_counter, (25, 60, 50) if screen == "quartz" else (60, 220, 190))  # dark for another currency
    if screen == "fp":
        icon = cv2.imread(str(ASSETS / "En" / "friend_summon.png"))
        icon = cv2.resize(icon, None, fx=2 * geo.scale, fy=2 * geo.scale, interpolation=cv2.INTER_AREA if geo.scale < 0.5 else cv2.INTER_CUBIC)
        x, y = geo.to_screen(Point(loc.summon_fp_icon.x + 105, loc.summon_fp_icon.y + 19))
        img[y : y + icon.shape[0], x : x + icon.shape[1]] = icon
    if screen == "dialog":
        for r in loc.summon_ok_face:
            box(r, (235, 235, 235))
    assert fp_summon_screen(Frame(img, "Kr"), loc) == seen


def test_opencv_and_libpng_are_quiet():
    code = ("import harness.vision as v; import cv2; v.load_template('buster', 'Kr'); v.load_template('buster', 'En'); "
            "print(cv2.utils.logging.getLogLevel() == cv2.utils.logging.LOG_LEVEL_ERROR)")
    env = {k: v for k, v in os.environ.items() if k != "OPENCV_LOG_LEVEL"}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=ASSETS.parents[1])
    assert (done.stdout.strip(), done.stderr) == ("True", "")


# -- story quests: eleven support tabs ---------------------------------------------------------
def real_screen(sample, x, y, size=(1920, 1080)):
    """A crop of a real 1920x1080 screenshot at its place on an otherwise black screen."""
    crop = sample_picture(f"{sample}.png")
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return img if size == (1920, 1080) else cv2.resize(img, size, interpolation=cv2.INTER_AREA)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize("bar,story", [("story", True), ("usual", False)])
def test_recommended_tab_on_real_support_screens(size, bar, story):
    img = real_screen(f"support_tabs_{bar}", 0, 130, size)
    loc = Locations(Geometry(*size))
    assert has_recommended_support_tab(img, loc) is story and has_recommended_support_tab(Frame(img, "Kr"), loc) is story
    assert support_tabs_shown(Frame(img, "Kr"), loc)
    img[:, : size[0] * 2 // 3] //= 3  # dimmed behind a dialog, which covers the right end of the tabs
    img[:, size[0] * 47 // 100 :] = 200
    assert not support_tabs_shown(Frame(img, "Kr"), loc)


@pytest.mark.parametrize("tab", [t for t in STORY_TABS if t not in ("recommended", "assassin")])  # not the lit one
def test_story_tab_positions_on_a_real_screen(tab):
    loc = Locations(Geometry(1920, 1080))
    usual, story = (Frame(real_screen(f"support_tabs_{bar}", 0, 130), "Kr") for bar in ("usual", "story"))
    p, want = loc.support_class(tab), loc.support_class(tab, recommended=True)
    icon = usual.crop(loc.support_all_search()._replace(x=p.x - 34, y=p.y - 26, w=68, h=68))
    icon = cv2.resize(icon, None, fx=0.9, fy=0.9, interpolation=cv2.INTER_AREA)
    score, at = story.score(icon, loc.support_all_search()._replace(x=want.x - 60, y=want.y - 60, w=120, h=120))
    assert score > 0.7 and abs(at.x - want.x) <= 12


def test_no_recommended_tab_on_other_screens():
    for game in (battle_screen((1280, 720)), card_screen((1280, 720))):
        assert not has_recommended_support_tab(game.image, game.loc)
    assert not has_recommended_support_tab(np.zeros((720, 1280, 3), np.uint8), Locations(Geometry(1280, 720)))


# -- small cards over the Attack button --------------------------------------------------------
MINI_HANDS = ("AAAQB", "QBQBQ", "BQABA")


def mini_screen(sample, size=(1920, 1080)):
    return real_screen(f"mini_hand_{sample}", 1440, 600, size)


def on_wide_screen(img, size, x, y):
    """What a 1920x1080 screenshot shows would be at another place on a wide screen: (x, y) in pixels at height 1080."""
    width = round(size[0] * 1080 / size[1])
    out = np.zeros((1080, width, 3), np.uint8)
    part = img[max(-y, 0) : 1080 - max(y, 0), : min(1920, width - x)]
    out[max(y, 0) : max(y, 0) + part.shape[0], x : x + part.shape[1]] = part
    return out if size[1] == 1080 else cv2.resize(out, size, interpolation=cv2.INTER_AREA)


def real_faces():
    """Artoria's slot gets Arcueid's face, the next Waver's, the third Koyanskaya's."""
    faces = sample_picture("mini_hand_faces.png", cv2.IMREAD_GRAYSCALE)
    return [faces[30 * i : 30 * i + 30] for i in range(3)]


@pytest.mark.parametrize("size", [(1280, 720), (1600, 900), (1920, 1080), (2560, 1440)])
def test_mini_card_colours_on_real_screens(size):
    loc = Locations(Geometry(*size))
    for hand in MINI_HANDS:
        img = mini_screen(hand, size)
        assert read_mini_hand_colors(img, loc) == list(hand) == read_mini_hand_colors(Frame(img, "Kr"), loc)
    assert read_mini_hand_colors(mini_screen("dealing", size), loc) is None  # the last card is still on its way


def test_mini_cards_of_two_copies_are_told_apart_by_the_ribbon():
    """Slots 2 and 3 hold the same servant; the one in slot 3 is the support."""
    arcueid, _, koyan = real_faces()
    frame, loc = Frame(mini_screen("QBQBQ"), "Kr"), Locations(Geometry(1920, 1080))

    def owners(faces, support):
        return [mini_card_owner(frame, loc, i, faces, support, MINI_FACE_SIMILARITY) for i in range(5)]

    faces = {0: arcueid, 1: koyan, 2: koyan}
    assert owners(faces, 2) == [0, 1, 2, 0, 1]
    assert owners(faces, None) == [0, None, None, 0, None]  # nothing tells them apart, so nothing is guessed
    assert owners({1: koyan, 2: koyan}, 2) == [None, 1, 2, None, 1]  # the owner is not known


WIDE_SIZES = [(1544, 720), (2220, 1080), (2340, 1080), (2400, 1080), (3088, 1440)]


@pytest.mark.parametrize("size", WIDE_SIZES)
def test_mini_cards_on_wide_screens(size):
    """Measured on phones: the Attack button is 128 pixels further from the right edge than on 16:9, and as high."""
    def owners(img, loc):
        return [mini_card_owner(Frame(img, "Kr"), loc, i, dict(enumerate(real_faces())), 2, MINI_FACE_SIMILARITY) for i in range(5)]

    loc = Locations(Geometry(*size))
    assert loc.wide
    x = round(size[0] * 1080 / size[1]) - 1920 - 128
    for hand in MINI_HANDS:
        img = on_wide_screen(mini_screen(hand), size, x, 0)
        assert read_mini_hand_colors(img, loc) == list(hand)
        assert owners(img, loc) == owners(mini_screen(hand), Locations(Geometry(1920, 1080)))


@pytest.mark.parametrize("size", WIDE_SIZES)
def test_skill_icons_on_wide_screens(size):
    """Measured on phones: they are 75 pixels further from the left edge than on 16:9, and 33 higher."""
    img = np.zeros((1080, 1920, 3), np.uint8)
    img[800:930, 20:1420] = np.vsplit(sample_picture("skill_icons.png"), 2)[1]
    frame, loc = Frame(on_wide_screen(img, size, 75, -33), "Kr"), Locations(Geometry(*size))
    assert ([skill_look(frame, loc, s, k) for s in range(3) for k in range(3)]
            == ["ready", None, None, "ready", "cooldown", *["ready"] * 4])


@pytest.mark.parametrize("name,hand,looks,hud", [
    ("forest", "BAAQQ", [["ready"] * 3, ["ready", "ready", None], ["ready", "ready", "cooldown"]],
     ([14175, 7575, 19382], [80, 0, 20], [1672, 2225, 1672], 9, (2, 3))),
    ("fuyuki", "ABQQB", [["ready", None, None], ["ready"] * 3, ["ready"] * 3],
     ([7575, 14175, 19382], [80, 0, 70], [2207, 1004, 1807], 0, (1, 1))),
])
def test_battle_screens_of_a_phone(name, hand, looks, hud):
    """Real screenshots of 2340x1080, where the app opened the card screen every turn because it looked beside the cards."""
    frame = Frame(sample_picture(f"battle_phone_{name}.png"), "Kr")
    loc = Locations(frame.geo, "Kr")
    assert loc.wide
    assert read_mini_hand_colors(frame, loc) == list(hand)
    assert [[skill_look(frame, loc, s, k) for k in range(3)] for s in range(3)] == looks
    assert read_battle_hud(frame, loc) == BattleHud(*hud)


def test_unclear_mini_cards_read_as_none():
    loc = Locations(Geometry(1920, 1080))
    assert read_mini_hand_colors(np.zeros((1080, 1920, 3), np.uint8), loc) is None
    assert read_mini_hand_colors(battle_screen().image, loc) is None
    img = mini_screen("AAAQB")
    x, y = loc.geo.to_screen(loc.mini_card(1)[0])
    img[y - 10 : y + 110, x - 60 : x + 60] = 128  # an effect covers one of them
    assert read_mini_hand_colors(img, loc) is None


@pytest.mark.parametrize("turn", range(1, 7))
def test_mini_cards_match_the_card_screen_of_a_recorded_battle(turn):
    root = Path(__file__).parents[1] / "debug_run2"
    paths = [root / f"turn_{turn:02d}_{name}.png" for name in ("battle", "peek")]
    if not all(p.exists() for p in paths):
        pytest.skip("The recording is personal and not in the repository")
    age = [p.stat().st_mtime for p in paths]
    if time.time() - max(age) < 600 or not 0 <= age[1] - age[0] < 120:
        pytest.skip("A battle is being recorded, or the files are from different ones")
    battle, cards = (Frame(cv2.imread(str(p)), "Kr") for p in paths)
    loc = Locations(battle.geo)
    seen = read_mini_hand_colors(battle, loc)
    if screen_name(battle, loc) != "battle":
        assert seen is None
        return
    assert seen == [next((c for t, c in (("buster", "B"), ("art", "A"), ("quick", "Q")) if cards.has(t, loc.card_type(i))), None) for i in range(5)]
