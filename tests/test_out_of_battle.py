"""Menus, formation and Friend Point summon: tap points, exact tap order, and the guard against spending Saint Quartz."""
from __future__ import annotations

import json
import logging

import cv2
import numpy as np
import pytest

from harness import account_walk, menus
from harness.__main__ import main
from harness.executor import ScreenLost
from harness.formation import (
    FormationAction, apply_formation_preset, open_party_slot, plan_from_orchestrator, select_mystic_code,
    switch_party_preset,
)
from harness.geometry import Geometry, Point
from harness.locations import ENHANCE_CARD_Y, FORMATION_CARD_Y, MENU_ICON_X, Locations
from harness.menus import SECTIONS, enhance_servant_auto_embers, go_to_menu, leave_summon, open_fp_summon, roll_fp_summon
from harness.vision import ASSETS, Frame, fp_summon_screen, load_template

SIZES = [(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (2400, 1080),
         (2160, 1080), (2640, 1080), (2560, 1600)]  # the last three have borders around the game
EMBERS = ["enhance_auto_select", "enhance_ok_button", "enhance_execute_button", "enhance_confirm_modal_ok"]
SINGLE = [
    "menu_button", "back_button", "party_left_arrow", "party_right_arrow", "master_equip_button", "party_confirm_button",
    "party_clear_button", "smart_sort_button", "enhance_target_slot", "enhance_material_select",
    "enhance_skip", *EMBERS, "summon_prev_banner", "summon_next_banner", "summon_fp_10_roll", "summon_confirm_ok",
    "summon_continue", "summon_skip",
]


class Recorder:
    """A device that only takes notes. It has no screenshot, so helpers that look at the screen fail on it."""

    def __init__(self):
        self.calls = []

    def tap(self, x, y):
        self.calls.append(("tap", x, y))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self.calls.append(("swipe", x1, y1, x2, y2))


def locations(size=(1920, 1080)) -> Locations:
    return Locations(Geometry(*size), "Kr")


def points(loc: Locations) -> dict[str, Point]:
    found = {name: getattr(loc, name) for name in SINGLE}
    found |= {name: loc.menu_icon(name) for name in MENU_ICON_X}
    found |= {name: loc.formation_card(name) for name in FORMATION_CARD_Y}
    found |= {name: loc.enhance_card(name) for name in ENHANCE_CARD_Y}
    found |= {f"party_slot_{i}": loc.party_slot(i) for i in range(6)}
    found |= {f"ce_slot_{i}": loc.ce_slot(i) for i in range(6)}
    found |= {f"party_dot_{i}": loc.party_dot(i) for i in range(10)}
    for forward in (True, False):
        for end, p in zip(("start", "end"), loc.mystic_code_swipe(forward)):
            found[f"swipe_{forward}_{end}"] = p
    return found


def labels(steps) -> list[str]:
    return [s.label for s in steps]


def expected_calls(loc, steps) -> list[tuple]:
    return [(s.action, *loc.geo.to_screen(s.point), *(loc.geo.to_screen(s.end) if s.end else ())) for s in steps]


# -- tap points --------------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
def test_every_point_is_strictly_inside_the_game_area(size):
    loc = locations(size)
    geo = loc.geo
    for name, p in points(loc).items():
        assert 0 < p.x < geo.right and 0 < p.y < geo.bottom, name
        x, y = geo.to_screen(p)
        assert geo.offset_x < x < geo.offset_x + geo.area_w - 1, name
        assert geo.offset_y < y < geo.offset_y + geo.area_h - 1, name


def test_points_match_real_1080p_screenshots():
    """Middle of the buttons in pixels, read off Korean screenshots, and half the size that still hits them."""
    loc = locations()
    seen = {
        "menu_button": (1777, 977, 100, 30), "back_button": (137, 64, 100, 40),
        "party_dot_0": (697, 75, 12, 12), "party_dot_2": (772, 75, 12, 12), "party_dot_9": (1035, 75, 12, 12),
        "party_slot_0": (200, 440, 130, 150), "party_slot_3": (1123, 440, 130, 150), "party_slot_5": (1722, 440, 130, 150),
        "ce_slot_0": (200, 717, 130, 55), "ce_slot_5": (1722, 717, 130, 55),
        "party_left_arrow": (42, 540, 20, 40), "party_right_arrow": (1880, 540, 20, 40),
        "master_equip_button": (150, 1018, 115, 35), "smart_sort_button": (447, 1018, 50, 35),
        "party_clear_button": (562, 1018, 50, 35), "party_confirm_button": (1750, 1005, 120, 55),
        "enhance_target_slot": (294, 600, 250, 400), "enhance_material_select": (650, 352, 55, 60),
        "enhance_auto_select": (1635, 252, 80, 22), "enhance_ok_button": (1260, 948, 180, 40),
        "enhance_execute_button": (1710, 1005, 150, 45), "enhance_confirm_modal_ok": (1260, 884, 180, 40),
        "summon_fp_10_roll": (960, 780, 150, 55), "summon_prev_banner": (470, 984, 35, 30),
        "summon_next_banner": (1450, 984, 35, 30),
        "terminal": (206, 880, 60, 60), "formation": (458, 880, 60, 60), "enhance": (708, 880, 60, 60),
        "summon": (966, 880, 60, 60), "shop": (1212, 880, 60, 60), "friend": (1460, 880, 60, 60), "my_room": (1712, 880, 60, 60),
        "party_setup": (1430, 260, 380, 60), "spirit_origin_list": (1430, 710, 380, 60),
        "servant_level": (1430, 260, 380, 60), "servant_skill": (1430, 485, 380, 60), "ce_enhance": (1430, 710, 380, 60),
        "servant_ascension": (1330, 935, 280, 60),
    }
    found = points(loc)
    for name, (x, y, dx, dy) in seen.items():
        px, py = loc.geo.to_screen(found[name])
        assert abs(px - x) <= dx and abs(py - y) <= dy, name


def test_buttons_do_not_share_a_place():
    loc = locations()
    for group in ([loc.menu_icon(n) for n in MENU_ICON_X], [loc.formation_card(n) for n in FORMATION_CARD_Y],
                  [loc.enhance_card(n) for n in ENHANCE_CARD_Y], [loc.party_dot(i) for i in range(10)],
                  [f(i) for f in (loc.party_slot, loc.ce_slot) for i in range(6)]):
        assert len({loc.geo.to_screen(p) for p in group}) == len(group)


# -- menus -------------------------------------------------------------------------------------
@pytest.mark.parametrize("section,sub", [(s, None) for s in SECTIONS] + [(s, i) for s in SECTIONS for i in SECTIONS[s]])
def test_go_to_menu(section, sub):
    loc, dev = locations(), Recorder()
    steps = go_to_menu(dev, loc, section, sub, dry_run=True)
    assert labels(steps) == ["menu_button", section, *([sub] if sub else [])] and not dev.calls
    assert steps[1].point == loc.menu_icon(section)
    assert go_to_menu(None, loc, section, sub, dry_run=True) == steps  # needs no device at all
    assert go_to_menu(dev, loc, section, sub, delay_s=0) == steps
    assert dev.calls == expected_calls(loc, steps) and len(dev.calls) == len(steps)


def test_menus_cover_what_was_asked_for():
    assert set(SECTIONS) == {"formation", "enhance", "summon", "shop", "my_room", "friend", "terminal"}
    assert set(SECTIONS["formation"]) == {"party_setup", "support_setup", "spirit_origin_list", "second_archive"}
    assert set(SECTIONS["enhance"]) == {"servant_level", "servant_skill", "servant_ascension", "ce_enhance"}


@pytest.mark.parametrize("args", [("nope",), ("",), ("Formation",), ("formation", "servant_level"), ("shop", "party_setup"),
                                  ("enhance", "")])
def test_unknown_menus_are_refused(args):
    dev = Recorder()
    with pytest.raises(ValueError, match="Unknown"):
        go_to_menu(dev, locations(), *args, delay_s=0)
    assert not dev.calls


def test_waits_after_every_tap(monkeypatch):
    waits = []
    monkeypatch.setattr(menus.time, "sleep", waits.append)
    go_to_menu(Recorder(), locations(), "formation", "party_setup", dry_run=True)
    assert not waits
    go_to_menu(Recorder(), locations(), "formation", "party_setup")
    go_to_menu(Recorder(), locations(), "shop", delay_s=2)
    assert waits == [1.2] * 3 + [2] * 2


# -- enhancement -------------------------------------------------------------------------------
class Enhancing(Recorder):
    """Servant enhancement. The last button starts an animation that ends after so many taps, if there are embers."""

    def __init__(self, taps=1, waits=0, embers=True, size=(1920, 1080)):
        super().__init__()
        self.size, loc = size, locations(size)
        self.taps, self.waits, self.embers, self.left, self.waiting = taps, waits, embers, 0, 0
        self.ok, self.skip = (loc.geo.to_screen(getattr(loc, n)) for n in ("enhance_confirm_modal_ok", "enhance_skip"))

    def tap(self, x, y):
        super().tap(x, y)
        if self.left and not self.waiting:
            assert (x, y) == self.skip, "a button was tapped during the animation"
            self.left -= 1
        elif (x, y) == self.ok and self.embers:
            self.left, self.waiting = self.taps, self.waits

    def screenshot(self):
        width, height = self.size
        image = np.full((height, width, 3), 60, np.uint8)
        if not self.left or self.waiting:
            self.waiting = max(self.waiting - 1, 0)
            sample, (x, y) = account_walk._sample("title_level"), account_walk.PLACES["title_level"]
            x += width - 1920
            image[y : y + sample.shape[0], x : x + sample.shape[1]] = sample[:, :, None]
        return image


def enhance(dev, **options):
    return enhance_servant_auto_embers(dev, locations(), delay_s=0, sleep=lambda s: None, **options)


@pytest.mark.parametrize("rounds", [1, 3])
def test_enhance_with_recommended_embers(rounds):
    dev = Enhancing()
    steps = enhance(dev, rounds=rounds, dry_run=True)
    assert labels(steps) == (EMBERS + ["enhance_skip"]) * rounds and not dev.calls
    assert enhance(dev, rounds=rounds) == steps
    assert dev.calls == expected_calls(locations(), steps)


@pytest.mark.parametrize("taps,waits", [(20, 0), (20, 10), (3, 5)])
def test_the_next_round_waits_for_the_end_of_the_animation(taps, waits):
    assert labels(enhance(Enhancing(taps, waits), rounds=2)) == (EMBERS + ["enhance_skip"] * taps) * 2


def test_an_enhancement_without_embers_has_no_result():
    assert labels(enhance(Enhancing(embers=False), rounds=2)) == EMBERS * 2


def test_a_result_that_does_not_end():
    with pytest.raises(ScreenLost, match="did not end"):
        enhance(Enhancing(taps=1000))


@pytest.mark.parametrize("n", [0, -1, 1.5, True, "2"])
def test_invalid_counts_are_refused(n):
    dev = Recorder()
    with pytest.raises(ValueError, match="rounds"):
        enhance_servant_auto_embers(dev, locations(), rounds=n, delay_s=0)
    with pytest.raises(ValueError, match="multis"):
        roll_fp_summon(dev, locations(), multis=n, delay_s=0)
    assert not dev.calls


# -- Friend Point summon -----------------------------------------------------------------------
GREEN, WHITE = (60, 220, 190), (235, 235, 235)  # BGR


class SummonGame:
    """Summon screens that react to taps. Only what the harness looks at is drawn."""

    def __init__(self, size=(1920, 1080), screen="fp", full_after=None, animation=15, linger=0):
        self.size, self.loc = size, locations(size)
        self.screen, self.full_after, self.animation = screen, full_after, animation
        self.fp_rolls, self.quartz_rolls, self.calls = 0, 0, []
        self.frames_left = 0
        self.linger, self.old = linger, None  # taps for which the old screen is still shown after OK

    def screenshot(self):
        geo, loc = self.loc.geo, self.loc
        img = np.full((1440, round(geo.right), 3), (70, 40, 20), np.uint8)

        def box(r, colour):
            img[round(r.y):round(r.y + r.h), round(r.x):round(r.x + r.w)] = colour

        lingers = self.screen == "animation" and self.animation - self.frames_left < self.linger
        screen = self.old if lingers else self.screen
        if screen in ("fp", "result"):
            box(loc.summon_fp_counter, GREEN)
        if screen == "fp":
            icon = cv2.imread(str(ASSETS / "En" / "friend_summon.png"))
            icon = cv2.resize(icon, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            r = loc.summon_fp_icon
            x, y = round(r.x + 105), round(r.y + 19)
            img[y:y + icon.shape[0], x:x + icon.shape[1]] = icon
        if screen in ("fp_dialog", "quartz_dialog"):
            for r in loc.summon_ok_face:
                box(r, WHITE)
        game = cv2.resize(img, (geo.area_w, geo.area_h), interpolation=cv2.INTER_AREA)
        out = np.zeros((self.size[1], self.size[0], 3), np.uint8)
        out[geo.offset_y:geo.offset_y + geo.area_h, geo.offset_x:geo.offset_x + geo.area_w] = game
        return out

    def tap(self, x, y):
        self.calls.append(("tap", x, y))
        hit = {name for name in ("summon_fp_10_roll", "summon_continue", "summon_confirm_ok")
               if self.loc.geo.to_screen(getattr(self.loc, name)) == (x, y)}
        full = self.full_after is not None and self.fp_rolls >= self.full_after
        if self.screen in ("fp", "quartz") and "summon_fp_10_roll" in hit or self.screen == "result" and "summon_continue" in hit:
            self.old = self.screen
            self.screen = "inventory_full" if full else "quartz_dialog" if self.screen == "quartz" else "fp_dialog"
        elif self.screen == "fp_dialog" and "summon_confirm_ok" in hit:
            self.fp_rolls += 1
            self.screen, self.frames_left = "animation", self.animation
        elif self.screen == "quartz_dialog" and "summon_confirm_ok" in hit:
            self.quartz_rolls += 1
        elif self.screen == "animation":
            self.frames_left -= 1
            if self.frames_left <= 0:
                self.screen = "result"


class BannerGame(SummonGame):
    """The way to the Friend Point banner, the last one of `banners`, and back to the Terminal."""

    def __init__(self, banners=5, **kw):
        super().__init__(screen="terminal", **kw)
        self.banners, self.at, self.bar = banners, 0, False

    def screenshot(self):
        image = super().screenshot()
        if self.screen in ("terminal", "quartz", "fp") and not self.bar:
            geo, r = self.loc.geo, self.loc.menu
            mark = cv2.cvtColor(load_template("menu", "Kr"), cv2.COLOR_GRAY2BGR)
            mark = cv2.resize(mark, None, fx=2 * geo.scale, fy=2 * geo.scale, interpolation=cv2.INTER_AREA)
            x, y = geo.to_screen(r.center)
            x, y = x - mark.shape[1] // 2, y - mark.shape[0] // 2
            image[y:y + mark.shape[0], x:x + mark.shape[1]] = mark
        return image

    def tap(self, x, y):
        at = lambda p: self.loc.geo.to_screen(p) == (x, y)  # noqa: E731
        if self.bar:
            self.bar = False
            self.calls.append(("tap", x, y))
            self.screen = "quartz" if at(self.loc.menu_icon("summon")) else "terminal" if at(self.loc.menu_icon("terminal")) else "lost"
        elif self.screen in ("terminal", "quartz", "fp") and at(self.loc.menu_button):
            self.bar = True
        elif self.screen in ("quartz", "fp") and at(self.loc.summon_prev_banner):
            self.at = (self.at - 1) % self.banners
            self.screen = "fp" if self.at == self.banners - 1 else "quartz"
        elif self.screen == "result" and at(self.loc.summon_to_banner):
            self.screen = "fp"
        else:
            super().tap(x, y)


def test_the_friend_point_banner_is_found_and_left_again():
    game, wait = BannerGame(), {"delay_s": 0, "sleep": lambda s: None}
    steps = open_fp_summon(game, game.loc, **wait)
    assert labels(steps) == ["menu_button", "summon", "summon_prev_banner"] and game.screen == "fp"
    roll_fp_summon(game, game.loc, **wait)
    assert labels(leave_summon(game, game.loc, **wait)) == ["summon_to_banner", "menu_button", "terminal"]
    assert (game.screen, game.fp_rolls, game.quartz_rolls) == ("terminal", 1, 0)
    dev = Recorder()
    assert labels(open_fp_summon(dev, locations(), dry_run=True)) == ["menu_button", "summon", "summon_prev_banner"] and not dev.calls


def test_a_friend_point_banner_that_is_not_there():
    game = BannerGame()
    game.banners = 10 ** 6
    game.at = 500
    with pytest.raises(ScreenLost, match="not found"):
        open_fp_summon(game, game.loc, delay_s=0, sleep=lambda s: None)
    assert game.quartz_rolls == 0
    game.screen = "animation"
    with pytest.raises(ScreenLost, match="not left"):
        leave_summon(game, game.loc, delay_s=0, sleep=lambda s: None)


def test_summon_dry_run_lists_the_taps():
    dev = Recorder()
    steps = roll_fp_summon(dev, locations(), multis=3, dry_run=True)
    first, more = ["summon_fp_10_roll", "summon_confirm_ok", "summon_skip"], ["summon_continue", "summon_confirm_ok", "summon_skip"]
    assert labels(steps) == first + more + more and not dev.calls


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("screen,seen", [("fp", "banner"), ("result", "result"), ("fp_dialog", "dialog"), ("quartz", None),
                                         ("inventory_full", None), ("animation", None)])
def test_summon_screens_are_told_apart(size, screen, seen):
    game = SummonGame(size, screen)
    assert fp_summon_screen(Frame(game.screenshot(), "Kr"), game.loc) == seen


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2640, 1080)])
def test_summon_with_friend_points(size):
    game = SummonGame(size)
    steps = roll_fp_summon(game, game.loc, multis=3, delay_s=0)
    assert (game.fp_rolls, game.quartz_rolls, game.screen) == (3, 0, "result")
    assert game.calls == expected_calls(game.loc, steps)
    once = [label for label in labels(steps) if label != "summon_skip"]
    assert once == ["summon_fp_10_roll", "summon_confirm_ok"] + ["summon_continue", "summon_confirm_ok"] * 2


@pytest.mark.parametrize("screen", ["quartz", "quartz_dialog", "result", "inventory_full", "animation"])
def test_summon_never_taps_unless_the_friend_point_banner_is_shown(screen):
    game = SummonGame(screen=screen)
    with pytest.raises(ScreenLost, match="not the Friend Point banner"):
        roll_fp_summon(game, game.loc, delay_s=0)
    assert not game.calls and game.quartz_rolls == 0


def test_lit_friend_point_counter_alone_is_not_enough():
    """A quartz banner that kept the counter lit would still lack the icon in the price."""
    game = SummonGame(screen="result")
    assert fp_summon_screen(Frame(game.screenshot(), "Kr"), game.loc) != "banner"


def test_summon_stops_when_the_inventory_is_full():
    game = SummonGame(full_after=2)
    with pytest.raises(ScreenLost, match="full inventory"):
        roll_fp_summon(game, game.loc, multis=5, delay_s=0)
    assert game.fp_rolls == 2
    assert game.calls[-1] == ("tap", *game.loc.geo.to_screen(game.loc.summon_continue))  # OK was not tapped


def test_old_result_that_is_still_visible_is_not_taken_for_the_new_one():
    game = SummonGame(animation=20, linger=6)
    roll_fp_summon(game, game.loc, multis=3, delay_s=0)
    assert game.fp_rolls == 3 and game.screen == "result"


def test_summon_stops_if_the_result_never_appears():
    game = SummonGame(animation=10_000)
    with pytest.raises(ScreenLost, match="did not appear"):
        roll_fp_summon(game, game.loc, delay_s=0)
    assert game.fp_rolls == 1


def test_quartz_summons_are_not_offered():
    with pytest.raises(ValueError, match="Saint Quartz"):
        roll_fp_summon(None, locations(), fp_only=False, dry_run=True)
    names = [n for n in dir(Locations) if "quartz" in n.lower() or "sq" in n.lower()]
    assert not names and not any("quartz" in label for label in points(locations()))


# -- formation ---------------------------------------------------------------------------------
@pytest.mark.parametrize("idx", range(10))
def test_switch_party_preset(idx):
    loc, dev = locations(), Recorder()
    steps = switch_party_preset(dev, loc, idx, dry_run=True)
    assert labels(steps) == [f"party_dot_{idx}"] and not dev.calls
    switch_party_preset(dev, loc, idx, delay_s=0)
    [(_, x, y)] = dev.calls
    assert abs(x - (697.5 + 37.5 * idx)) <= 1 and y == 75  # the dots of a Korean screenshot


@pytest.mark.parametrize("ce", [False, True])
@pytest.mark.parametrize("slot", range(6))
def test_open_party_slot(slot, ce):
    loc, dev = locations(), Recorder()
    steps = open_party_slot(dev, loc, slot, ce=ce, dry_run=True)
    assert labels(steps) == [f"{'ce' if ce else 'party'}_slot_{slot}"] and not dev.calls
    open_party_slot(dev, loc, slot, ce=ce, delay_s=0)
    assert dev.calls == [("tap", *loc.geo.to_screen(loc.ce_slot(slot) if ce else loc.party_slot(slot)))]


@pytest.mark.parametrize("now,want,swipes", [(0, 2, ["mystic_code_next"] * 2), (3, 0, ["mystic_code_prev"] * 3)])
def test_select_mystic_code(now, want, swipes):
    loc, dev = locations(), Recorder()
    steps = select_mystic_code(dev, loc, now, want, dry_run=True)
    assert labels(steps) == ["master_equip_button", *swipes, "back_button"] and not dev.calls
    select_mystic_code(dev, loc, now, want, delay_s=0)
    assert dev.calls == expected_calls(loc, steps)
    moved = {np.sign(c[3] - c[1]) for c in dev.calls if c[0] == "swipe"}
    assert moved == {-1 if want > now else 1}


def test_equipped_mystic_code_needs_no_taps():
    dev = Recorder()
    assert select_mystic_code(dev, locations(), 1, 1, delay_s=0) == [] and not dev.calls


@pytest.mark.parametrize("bad", [-1, 10, 99, 1.0, "1", None, True])
def test_invalid_numbers_are_refused(bad):
    loc, dev = locations(), Recorder()
    with pytest.raises(ValueError):
        switch_party_preset(dev, loc, bad, delay_s=0)
    with pytest.raises(ValueError):
        open_party_slot(dev, loc, bad, delay_s=0)
    with pytest.raises(ValueError):
        plan_from_orchestrator({"party": ["mash"]}, party_index=bad)
    if type(bad) is not int or bad < 0:
        for pair in ((bad, 0), (0, bad)):
            with pytest.raises(ValueError):
                select_mystic_code(dev, loc, *pair, delay_s=0)
    assert not dev.calls


def test_party_slot_6_is_refused():
    with pytest.raises(ValueError, match="slot_idx"):
        open_party_slot(None, locations(), 6, dry_run=True)


def test_apply_formation_preset(caplog):
    loc, dev = locations(), Recorder()
    action = FormationAction(party_index=3, mystic_code_index=1, target_party=["mash"])
    mystic = ["master_equip_button", "mystic_code_next", "back_button"]
    assert labels(apply_formation_preset(dev, loc, action, dry_run=True)) == ["party_dot_3", *mystic]
    assert not dev.calls and not caplog.records
    with caplog.at_level(logging.WARNING, "harness"):
        steps = apply_formation_preset(dev, loc, action, delay_s=0)
    assert dev.calls == expected_calls(loc, steps)
    assert "mash" in caplog.text  # says that the servants were not placed
    assert labels(apply_formation_preset(None, loc, action, current_mystic_code=1, dry_run=True)) == ["party_dot_3"]
    assert apply_formation_preset(dev, loc, FormationAction(), delay_s=0) == []


def test_start_quest_is_only_tapped_on_request():
    """OK of Party Setup is Start Quest on the other party screen."""
    loc = locations()
    assert loc.party_confirm_button == loc.start_quest
    action = FormationAction(party_index=0, mystic_code_index=2, clear_party=True)
    steps = apply_formation_preset(None, loc, action, dry_run=True)
    assert loc.start_quest not in [s.point for s in steps] and steps[-1].label == "party_clear_button"
    steps = apply_formation_preset(None, loc, FormationAction(0), confirm=True, dry_run=True)
    assert labels(steps) == ["party_dot_0", "party_confirm_button"]
    with pytest.raises(ValueError, match="by hand"):
        apply_formation_preset(None, loc, action, confirm=True, dry_run=True)


def test_a_bad_preset_taps_nothing():
    dev = Recorder()
    with pytest.raises(ValueError):
        apply_formation_preset(dev, locations(), FormationAction(party_index=0, mystic_code_index=-1), delay_s=0)
    assert not dev.calls


def test_plan_from_orchestrator():
    member = {"class_name": "caster", "level": 80, "position": "front"}
    result = {"decision": "FIGHT", "best_party": [
        {"name": "Medusa", "key": "23", "ce": "golden_sumo", "friend": False, **member},
        {"name": "Zhuge Liang", "key": "Zhuge Liang", "ce": None, "friend": True, **member}]}
    assert plan_from_orchestrator(result, party_index=4) == FormationAction(
        party_index=4, target_party=["23", "Zhuge Liang"], target_ces=["golden_sumo", ""])
    assert plan_from_orchestrator({"best_party": [{"name": "Mash"}]}) == FormationAction(0, None, False, ["Mash"], [""])


def test_plan_from_deck_builder():
    config = {"party": ["mash", "23"], "mystic_code": "combat_uniform", "waves": [],
              "_deck_builder": {"party": [{"name": "Mash", "craft_essence": None},
                                          {"name": "Medusa", "craft_essence": "golden_sumo"}]}}
    assert plan_from_orchestrator(config) == FormationAction(0, target_party=["mash", "23"], target_ces=["", "golden_sumo"])
    assert plan_from_orchestrator({"party": ["mash"], "ces": ["golden_sumo"]}).target_ces == ["golden_sumo"]
    for empty in ({}, {"best_party": []}, {"party": []}):
        with pytest.raises(ValueError, match="party"):
            plan_from_orchestrator(empty)


def test_plan_reads_a_real_deck_builder_config():
    import deck_builder as db
    from simulator import load_preset

    party = [load_preset("mash"), load_preset("heracles")]
    result = db.DeckEval(db.DeckCandidate(party, [None, "golden_sumo"], ["mash", "heracles"]), 1.0, 3.0, 1.0, 1.0, 1)
    action = plan_from_orchestrator(db.to_harness_config(result, []))
    assert (action.target_party, action.target_ces) == (["mash", "heracles"], ["", "golden_sumo"])


# -- command line ------------------------------------------------------------------------------
class Screen(Recorder):
    def __init__(self, size=(1920, 1080)):
        super().__init__()
        self.size = size

    def screenshot(self):
        return np.zeros((self.size[1], self.size[0], 3), np.uint8)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Runs a command with a fake device. Without one, opening a device is an error."""
    cfg = tmp_path / "cfg.json"
    enemy = {"name": "X", "class_name": "saber", "max_hp": 1000, "charge_max": 3}
    cfg.write_text(json.dumps({"party": ["mash"], "waves": [[enemy]], "bridge": {"enabled": False}}), encoding="utf-8")
    monkeypatch.setattr(menus.time, "sleep", lambda s: None)

    def run(*args, dev=None):
        def open_device(*a):
            assert dev is not None, "a dry run must not open the device"
            return dev

        monkeypatch.setattr("harness.__main__.open_device", open_device)
        return main(["--config", str(cfg), *args])

    return run


MENU = ("menu", "formation", "--sub", "party_setup")
FORMATION = ("formation", "--party-index", "2", "--mc-from", "0", "--mc-to", "2")


@pytest.mark.parametrize("flag", [(), ("--dry-run",)])
def test_cli_is_a_dry_run_by_default(cli, capsys, flag):
    assert cli(*MENU, *flag) == 0
    out = capsys.readouterr().out
    assert "(1777, 977) menu_button" in out and "party_setup" in out and "nothing was tapped" in out
    assert cli(*FORMATION, *flag) == 0
    out = capsys.readouterr().out
    assert "(772, 75) party_dot_2" in out and out.count("mystic_code_next") == 2 and "nothing was tapped" in out
    assert "party_confirm_button" not in out
    dev = Screen()
    assert cli(*MENU, *flag, dev=dev) == cli(*FORMATION, *flag, dev=dev) == 0 and not dev.calls


@pytest.mark.parametrize("size", [(1920, 1080), (2400, 1080)])
def test_cli_execute(cli, capsys, size):
    loc, dev = locations(size), Screen(size)
    assert cli(*MENU, "--execute", dev=dev) == 0
    assert dev.calls == expected_calls(loc, go_to_menu(None, loc, "formation", "party_setup", dry_run=True))
    assert "nothing was tapped" not in capsys.readouterr().out
    dev = Screen(size)
    assert cli(*FORMATION, "--execute", dev=dev) == 0
    steps = apply_formation_preset(None, loc, FormationAction(2, 2), dry_run=True)
    assert dev.calls == expected_calls(loc, steps) and len(steps) == 5
    dev = Screen(size)
    assert cli("formation", "--party-index", "0", "--confirm", "--execute", dev=dev) == 0
    assert dev.calls[-1] == ("tap", *loc.geo.to_screen(loc.party_confirm_button))


def test_cli_shows_the_points_for_a_screenshot(cli, capsys, tmp_path):
    shot = tmp_path / "s.png"
    shot.write_bytes(cv2.imencode(".png", np.zeros((720, 1280, 3), np.uint8))[1].tobytes())
    assert cli("menu", "shop", "--screenshot", str(shot)) == 0
    out = capsys.readouterr().out
    assert "1280x720" in out and "(1184, 652) menu_button" in out


@pytest.mark.parametrize("args,message", [
    (("menu", "nope"), "Unknown menu"), (("menu", "shop", "--sub", "party_setup"), "Unknown entry"),
    (("formation", "--party-index", "10"), "party_index"), (("formation", "--party-index", "-1"), "party_index"),
    (("formation", "--party-index", "1", "--mc-to", "2"), "together"),
    (("formation", "--party-index", "1", "--mc-from", "0", "--mc-to", "-2"), "target_idx"),
])
def test_cli_refuses_bad_values(cli, capsys, args, message):
    dev = Screen()
    assert cli(*args, "--execute", dev=dev) == 2 and not dev.calls
    assert message in capsys.readouterr().err


@pytest.mark.parametrize("args", [("menu",), ("formation",), (*MENU, "--execute", "--dry-run")])
def test_cli_usage_errors(cli, args):
    with pytest.raises(SystemExit):
        cli(*args)


def test_cli_json_log(cli, capsys):
    assert cli("--json-log", *MENU) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert any("menu_button" in line.get("message", "") for line in lines)
