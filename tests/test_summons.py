"""Summons: what they cost is checked before every one, on a game that draws the numbers the real one shows."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from harness import summons as u
from harness.executor import ScreenLost
from harness.vision import ASSETS, Frame, fp_summon_screen, load_template
from samples import sample_picture
from test_item_list import asset, write_number
from test_out_of_battle import SIZES, Recorder, expected_calls, labels, locations

GREEN, WHITE, RAINBOW = (60, 220, 190), (235, 235, 235), (250, 120, 60)  # BGR
PICKUPS = ((316, 335), (281, 176, 80), (415,))
LABELS = ("summon_fp_10_roll", "summon_quartz_11_roll", "summon_confirm_ok", "summon_cancel", "summon_pickup_page", "summon_pickup_close",
          "summon_prev_banner", "summon_next_banner", "back_button", "menu_button")
WAIT = {"delay_s": 0, "sleep": lambda s: None}


class SummonGame:
    """Summon screens that react to taps. Only what the harness looks at is drawn.

    `banners`: who is picked up on each one for quartz. That of the Friend Points comes after them.
    `offers`: what the dialog asks for, if it is something else than what the banner says.
    """

    def __init__(self, size=(1920, 1080), screen="fp", banners=PICKUPS, points=44_210, quartz=93, free=False, offers=None, takes=None,
                 full_after=None, animation=15, linger=0):
        self.size, self.loc, self.banners = size, locations(size), banners
        self.points, self.quartz, self.free, self.offers, self.takes = points, quartz, free, offers, takes
        self.full_after, self.animation, self.linger = full_after, animation, linger
        self.at = 0 if screen == "quartz" else len(banners)
        self.screen, self.old, self.bar = "banner" if screen in ("fp", "quartz") else screen, None, False
        self.rolls, self.calls, self.frames_left, self.has_fp, self.deaf = [], [], 0, True, 0

    @property
    def fp(self):
        return self.at == len(self.banners)

    @property
    def cost(self):
        return 30 if not self.fp else 0 if self.free else 2000

    # -- drawing
    def screenshot(self):
        geo, loc = self.loc.geo, self.loc
        middle = round(geo.right * 0.75 / 2)
        img = np.full((1080, 2 * middle, 3), (70, 40, 20), np.uint8)
        lingers = self.screen == "animation" and self.animation - self.frames_left < self.linger
        screen = self.old if lingers else self.screen

        def box(r, colour):
            img[round(r.y * 0.75) : round((r.y + r.h) * 0.75), round(r.x * 0.75) : round((r.x + r.w) * 0.75)] = colour

        def number(value, x, y, scale):
            """In the size that `scale` turns into that of the templates."""
            h, w = round(60 * scale), round(300 * scale)
            text = np.full((h, w, 3), (70, 40, 20), np.uint8)
            write_number(text, str(value), round(w - 50 * scale), h // 2)
            text = cv2.resize(text, (300, 60), interpolation=cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC)
            left, top = round(middle + x) - 170, round(y) - 30
            img[top : top + 60, left : left + 190] = text[:, 80:270]  # beside the icon

        if screen in ("banner", "result", "page"):
            box(loc.summon_fp_counter, GREEN if self.fp else (25, 60, 50))
            r = u.QUARTZ_ICON
            img[r.y : r.y + r.h, middle + r.x : middle + r.x + r.w] = (25, 60, 50) if self.fp else RAINBOW
            for value, currency in ((self.points, u.FRIEND_POINTS), (self.quartz, u.QUARTZ)):
                number(value, *currency.counter, u.COUNTER_SCALE)
        if screen == "banner" and self.fp:
            icon = cv2.resize(cv2.imread(str(ASSETS / "En" / "friend_summon.png")), None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            r = loc.summon_fp_icon
            x, y = round((r.x + 105) * 0.75), round((r.y + 19) * 0.75)
            img[y : y + icon.shape[0], x : x + icon.shape[1]] = icon
            number(self.cost, *u.FRIEND_POINTS.price, 0.8 if self.cost else u.PRICE_SCALE)
        elif screen == "banner" and self.banners[self.at]:  # elsewhere without a pickup
            number(30, *u.QUARTZ.price, u.PRICE_SCALE)
        if screen in ("banner", "terminal") and not self.bar:
            mark = cv2.resize(cv2.cvtColor(load_template("menu", "Kr"), cv2.COLOR_GRAY2BGR), None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            x, y = round(loc.menu.center.x * 0.75) - mark.shape[1] // 2, round(loc.menu.center.y * 0.75) - mark.shape[0] // 2
            img[y : y + mark.shape[0], x : x + mark.shape[1]] = mark
        if screen == "dialog":
            for r in loc.summon_ok_face:
                box(r, WHITE)
            cost = self.cost if self.offers is None else self.offers
            if cost:
                had = self.points if self.fp else self.quartz
                for value, y in ((had, 450), (had - cost, 499)):
                    number(value, 200, y, u.DIALOG_SCALE)
                    img[y - 14 : y + 14, middle + 220 : middle + 258] = WHITE  # "pt"
        if screen == "page":
            for r in u.PAGE_CLOSE:
                img[r[1] : r[1] + r[3], middle + r[0] : middle + r[0] + r[2]] = (214, 214, 214)
            who = () if self.fp else self.banners[self.at]
            for i, servant in enumerate(who):
                for place, digit in enumerate(reversed(str(servant))):
                    picture = asset(f"card_digits/{digit}.png", 0)
                    x = round(middle + (i - (len(who) - 1) / 2) * u.CARD_PITCH + u.CARD_DIGIT[0] - place * u.CARD_DIGIT_PITCH)
                    img[347 : 347 + 25, x - 8 : x + 9] = picture[:, :, None]
        out = np.zeros((self.size[1], self.size[0], 3), np.uint8)
        out[geo.offset_y : geo.offset_y + geo.area_h, geo.offset_x : geo.offset_x + geo.area_w] = cv2.resize(
            img, (geo.area_w, geo.area_h), interpolation=cv2.INTER_AREA if geo.area_h < 1080 else cv2.INTER_LINEAR)
        return out

    def screenshot_of(self, at):
        self.at = at
        return self.screenshot()

    # -- reacting
    def tap(self, x, y):
        self.calls.append(("tap", x, y))
        at = lambda p: self.loc.geo.to_screen(p) == (x, y)  # noqa: E731
        hit = {name for name in LABELS if at(getattr(self.loc, name))}
        if self.bar:
            self.bar = False
            self.screen = "banner" if at(self.loc.menu_icon("summon")) else "terminal" if at(self.loc.menu_icon("terminal")) else "lost"
            self.at = 0
        elif self.screen in ("terminal", "banner") and "menu_button" in hit:
            self.bar = self.deaf == 0  # a screen that is still coming in takes no taps
            self.deaf = max(self.deaf - 1, 0)
        elif self.screen == "banner" and hit & {"summon_prev_banner", "summon_next_banner"}:
            self.at = (self.at + (1 if "summon_next_banner" in hit else -1)) % (len(self.banners) + self.has_fp)
        elif self.screen == "banner" and "summon_pickup_page" in hit and not self.fp and self.banners[self.at]:
            self.screen = "page"
        elif self.screen == "page" and "summon_pickup_close" in hit:
            self.screen = "banner"
        elif self.screen == "banner" and ("summon_fp_10_roll" if self.fp else "summon_quartz_11_roll") in hit:
            self.old = "banner"
            self.screen = "inventory_full" if self.full_after is not None and len(self.rolls) >= self.full_after else "dialog"
        elif self.screen == "dialog" and "summon_cancel" in hit:
            self.screen = "banner"
        elif self.screen == "dialog" and "summon_confirm_ok" in hit:
            cost = self.cost if self.takes is None else self.takes
            self.rolls.append(("fp", cost) if self.fp else (self.banners[self.at], cost))
            if self.fp:
                self.points, self.free = self.points - cost, False
            else:
                self.quartz -= cost
            self.screen, self.frames_left = "animation", self.animation
        elif self.screen == "animation":
            self.frames_left -= 1
            if self.frames_left <= 0:
                self.screen = "result"
        elif self.screen == "result" and "back_button" in hit:
            self.screen = "banner"


def once(steps):
    return [label for label in labels(steps) if label != "summon_skip"]


# -- the screens -------------------------------------------------------------------------------------
@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("screen,seen,quartz", [("fp", "banner", None), ("result", "result", None), ("dialog", "dialog", None), ("quartz", None, "banner"),
                                                ("inventory_full", None, None), ("animation", None, None)])
def test_summon_screens_are_told_apart(size, screen, seen, quartz):
    game = SummonGame(size, screen)
    image = game.screenshot()
    assert fp_summon_screen(Frame(image, "Kr"), game.loc) == seen and u.quartz_screen(image) == quartz


@pytest.mark.parametrize("size", SIZES)
def test_numbers_are_read(size):
    image = SummonGame(size, points=1_234_560, quartz=1307).screenshot()
    assert (u.read_counter(image, u.FRIEND_POINTS), u.read_counter(image, u.QUARTZ)) == (1_234_560, 1307)
    assert u.read_price(image, u.FRIEND_POINTS) is None and u.read_price(SummonGame(size, free=True).screenshot(), u.FRIEND_POINTS) == 0
    dialog = SummonGame(size, "dialog").screenshot()
    assert u.says(dialog, 44_210, 42_210) and u.says(dialog, 44_210)
    assert not u.says(dialog, 44_210, 24_210) and not u.says(dialog, 42_210, 44_210) and not u.says(SummonGame(size, "dialog", free=True).screenshot(), 44_210)
    for who in ((316, 335), (281, 176, 80), (9,), (4, 27, 350, 1, 80)):
        assert u.read_pickup(SummonGame(size, "page", banners=(who,), points=0).screenshot_of(0)) == who
    assert u.read_pickup(image) is None


def test_a_number_that_is_not_certain_is_not_told():
    game = SummonGame(screen="page")
    image = game.screenshot_of(1)
    image[340:375, 960 + 60 : 960 + 100] = 128  # the one in the middle
    assert u.read_pickup(image) is None


# -- Friend Points -----------------------------------------------------------------------------------
def test_summon_dry_run_lists_the_taps():
    dev = Recorder()
    steps = u.roll_fp_summon(dev, locations(), multis=3, dry_run=True)
    roll = ["summon_fp_10_roll", "summon_confirm_ok", "summon_skip"]
    assert labels(steps) == roll + (["back_button"] + roll) * 2 and not dev.calls
    assert labels(u.open_fp_summon(dev, locations(), dry_run=True)) == ["menu_button", "summon", "summon_prev_banner"] and not dev.calls


@pytest.mark.parametrize("n", [0, -1, 1.5, True, "2"])
def test_invalid_counts_are_refused(n):
    dev = Recorder()
    with pytest.raises(ValueError, match="multis"):
        u.roll_fp_summon(dev, locations(), multis=n, delay_s=0)
    assert not dev.calls


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2400, 1080), (2640, 1080)])
def test_summon_with_friend_points(size):
    game = SummonGame(size, free=True)
    assert u.fp_tens(game, game.loc, sleep=lambda s: None) == 23
    steps = u.roll_fp_summon(game, game.loc, multis=3, **WAIT)
    assert (game.rolls, game.points, game.quartz, game.screen) == ([("fp", 0), ("fp", 2000), ("fp", 2000)], 40_210, 93, "result")
    assert game.calls == expected_calls(game.loc, steps)
    assert once(steps) == ["summon_fp_10_roll", "summon_confirm_ok"] + ["back_button", "summon_fp_10_roll", "summon_confirm_ok"] * 2


@pytest.mark.parametrize("game", [SummonGame(offers=20_000), SummonGame(free=True, offers=20_000), SummonGame(offers=0)])
def test_nothing_is_summoned_at_another_price(game):
    """As after the free summon of the day, where the game goes on with a hundred for 20,000 points."""
    with pytest.raises(ScreenLost, match="does not say that this costs"):
        u.roll_fp_summon(game, game.loc, **WAIT)
    assert not game.rolls and game.screen == "banner" and game.points == 44_210


def test_it_stops_if_more_is_gone_than_the_game_said():
    game = SummonGame(takes=20_000)
    with pytest.raises(ScreenLost, match="now 24210, not 42210"):
        u.roll_fp_summon(game, game.loc, multis=2, **WAIT)
    assert game.rolls == [("fp", 20_000)]


def test_too_few_points():
    game = SummonGame(points=1_999)
    assert u.fp_tens(game, game.loc, sleep=lambda s: None) == 0
    with pytest.raises(ScreenLost, match="2000 Friend Points are needed, and there are 1999"):
        u.roll_fp_summon(game, game.loc, **WAIT)
    assert not game.calls


@pytest.mark.parametrize("screen", ["quartz", "dialog", "result", "inventory_full", "animation", "page"])
def test_summon_never_taps_unless_the_friend_point_banner_is_shown(screen):
    game = SummonGame(screen=screen)
    with pytest.raises(ScreenLost, match="not the Friend Point banner"):
        u.roll_fp_summon(game, game.loc, **WAIT)
    assert not game.calls and not game.rolls


def test_summon_stops_when_the_inventory_is_full():
    game = SummonGame(full_after=2)
    with pytest.raises(ScreenLost, match="full inventory"):
        u.roll_fp_summon(game, game.loc, multis=5, **WAIT)
    assert len(game.rolls) == 2
    assert game.calls[-1] == ("tap", *game.loc.geo.to_screen(game.loc.summon_fp_10_roll))  # OK was not tapped


def test_an_old_screen_that_is_still_visible_is_not_taken_for_the_result():
    game = SummonGame(animation=20, linger=6)
    u.roll_fp_summon(game, game.loc, multis=3, **WAIT)
    assert len(game.rolls) == 3 and game.screen == "result"


def test_summon_stops_if_the_result_never_appears():
    game = SummonGame(animation=10_000)
    with pytest.raises(ScreenLost, match="did not appear"):
        u.roll_fp_summon(game, game.loc, **WAIT)
    assert len(game.rolls) == 1


def test_the_friend_point_banner_is_found_and_left_again():
    game = SummonGame(screen="terminal")
    assert labels(u.open_fp_summon(game, game.loc, **WAIT)) == ["menu_button", "summon", "summon_prev_banner"] and game.fp
    u.roll_fp_summon(game, game.loc, **WAIT)
    assert labels(u.leave_summon(game, game.loc, **WAIT)) == ["back_button", "menu_button", "terminal"]
    assert (game.screen, game.rolls) == ("terminal", [("fp", 2000)])


def test_nothing_else_is_tapped_until_the_menu_opens():
    game = SummonGame(screen="terminal")
    game.deaf = 1
    assert labels(u.open_fp_summon(game, game.loc, **WAIT)) == ["menu_button", "menu_button", "summon", "summon_prev_banner"] and game.fp
    game.deaf = 9
    with pytest.raises(ScreenLost, match="menu did not open"):
        u.leave_summon(game, game.loc, **WAIT)
    assert game.screen == "banner" and len({call[1:] for call in game.calls[-3:]}) == 1


def test_the_arrows_are_only_tapped_on_a_summon_banner():
    game = SummonGame(screen="terminal")
    with pytest.raises(ScreenLost, match="not found"):
        u._Summoner(game, game.loc, **WAIT).find_fp()
    assert not game.calls


def test_a_friend_point_banner_that_is_not_there():
    game = SummonGame(screen="terminal", banners=((),) * 3)
    game.has_fp = False
    with pytest.raises(ScreenLost, match="not found"):
        u.open_fp_summon(game, game.loc, **WAIT)
    assert not game.rolls


def test_a_summon_that_cannot_be_left():
    game = SummonGame(screen="animation", animation=10_000)
    with pytest.raises(ScreenLost, match="not left"):
        u.leave_summon(game, game.loc, **WAIT)


# -- Saint Quartz ------------------------------------------------------------------------------------
STORY = PICKUPS + ((),)  # the last one before the Friend Points picks nobody up


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1440)])
def test_pickups_are_read_without_summoning(size):
    game = SummonGame(size, banners=STORY)
    assert u.quartz(game, game.loc, sleep=lambda s: None) == 93
    assert u.read_pickups(game, game.loc, **WAIT) == [*PICKUPS, ()] and game.fp
    assert not game.rolls and game.quartz == 93


def test_eleven_with_quartz():
    game = SummonGame(banners=STORY)
    assert u.roll_quartz_summon(game, game.loc, PICKUPS[1], **WAIT) == 63
    assert game.rolls == [(PICKUPS[1], 30)] and game.points == 44_210 and game.screen == "result"
    assert labels(u.leave_summon(game, game.loc, **WAIT)) == ["back_button", "menu_button", "terminal"]


@pytest.mark.parametrize("game,pickup,why", [
    (SummonGame(offers=3), PICKUPS[0], "does not say that this costs 30"), (SummonGame(offers=0), PICKUPS[0], "does not say"),
    (SummonGame(quartz=29), PICKUPS[0], "30 Saint Quartz are needed, and there are 29"), (SummonGame(), (335, 316), "No banner picks up 335, 316"),
    (SummonGame(screen="quartz"), PICKUPS[0], "not the Friend Point banner"), (SummonGame(full_after=0), PICKUPS[0], "full inventory"),
])
def test_quartz_is_not_spent_unless_everything_is_as_expected(game, pickup, why):
    with pytest.raises(ScreenLost, match=why):
        u.roll_quartz_summon(game, game.loc, pickup, **WAIT)
    assert not game.rolls
    with pytest.raises(ValueError):
        u.roll_quartz_summon(game, game.loc, (), **WAIT)


# -- the real game -----------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [None, (1280, 720), (2560, 1440)])
def test_real_screens(size):
    """The rest of every picture is black: a sheet with what is read, at its place."""
    def look(name):
        image = sample_picture(name)
        return image if size is None else cv2.resize(image, size, interpolation=cv2.INTER_AREA if size[1] < 1080 else cv2.INTER_CUBIC)

    dialog = look("summon_dialog.png")
    assert u.says(dialog, 24_210, 22_210) and not u.says(dialog, 24_210, 4_210)
    free, paid, quartz = look("summon_free.png"), look("summon_paid.png"), look("summon_quartz.png")
    assert [u.read_price(i, u.FRIEND_POINTS) for i in (free, paid)] == [0, None]
    assert [u.read_counter(i, u.FRIEND_POINTS) for i in (free, paid, quartz)] == [44_210, 24_210, 24_210]
    assert u.read_counter(quartz, u.QUARTZ) == 13 and [u.quartz_screen(i) for i in (free, paid, quartz)] == [None, None, "banner"]
    assert u.read_pickup(look("pickup_two.png")) == (316, 335) and u.read_pickup(look("pickup_three.png")) == (380, 188, 80)
    assert u._page_is_open(look("pickup_three.png")) and not u._page_is_open(quartz)
