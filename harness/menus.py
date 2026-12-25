"""One-line helpers for the menus outside battle: fixed taps in a fixed order.

Every helper returns the steps it took, with points in script coordinates (`geometry`). With `dry_run=True` it returns the
steps it would take and never touches the device, which may then be None.

Nothing here looks at the screen, except what summons or enhances: start on the screen that the docstring names.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from typing import NamedTuple

import numpy as np

from .account_walk import WIDTH, find
from .device import Device
from .executor import ScreenLost
from .geometry import Point
from .locations import ENHANCE_CARD_Y, FORMATION_CARD_Y, MENU_ICON_X, Locations
from .spirit_list import normalized
from .vision import Frame, fp_summon_screen, screen_name

log = logging.getLogger("harness")

# Section of the menu bar -> its entries that can be opened directly
SECTIONS: dict[str, tuple[str, ...]] = {name: () for name in MENU_ICON_X} | {
    "formation": tuple(FORMATION_CARD_Y), "enhance": tuple(ENHANCE_CARD_Y)}

SWIPE_MS = 300
RESULT_LOOKS, RESULT_WAIT_S = 80, 0.5  # at the animation of an enhancement and its result, which waits for a tap
START_LOOKS, STEADY_LOOKS = 14, 3  # the game may wait for its server before the animation, and there is none without embers
SUMMON_LOOKS = 4  # screenshots before giving up on a summon screen that does not appear
SKIP_DELAY_S = 0.3
MAX_BANNERS = 40  # to look at for the one with Friend Points
MIN_SUMMON_SKIPS, MAX_SUMMON_SKIPS = 10, 120  # the old result stays visible for a moment after OK


class MenuStep(NamedTuple):
    action: str  # "tap" or "swipe"
    point: Point  # where it starts, in script coordinates
    label: str  # name of the button, as in `Locations`
    end: Point | None = None  # of a swipe


def run_steps(device: Device | None, loc: Locations, steps: Iterable[MenuStep], *, dry_run: bool,
              delay_s: float, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Perform the steps in order, waiting after each one, and return them."""
    steps = list(steps)
    if dry_run:
        return steps
    for step in steps:
        if step.end is None:
            device.tap(*loc.geo.to_screen(step.point))
        else:
            device.swipe(*loc.geo.to_screen(step.point), *loc.geo.to_screen(step.end), SWIPE_MS)
        (sleep or time.sleep)(delay_s)
    return steps


def tap(loc: Locations, label: str) -> MenuStep:
    """Tap on the property of `Locations` with this name."""
    return MenuStep("tap", getattr(loc, label), label)


def check_count(name: str, value: int) -> None:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a whole number from 1, got {value!r}")


def go_to_menu(device: Device | None, loc: Locations, section: str, sub: str | None = None, *, dry_run: bool = False,
               delay_s: float = 1.2, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Open a section of the menu bar, and optionally one of its entries (see SECTIONS).

    Start on a screen with the MENU button, with the bar closed.
    Raises ValueError for unknown names.
    """
    if section not in SECTIONS:
        raise ValueError(f"Unknown menu {section!r}, expected one of: {', '.join(SECTIONS)}")
    if sub is not None and sub not in SECTIONS[section]:
        known = ", ".join(SECTIONS[section]) or "none"
        raise ValueError(f"Unknown entry {sub!r} of the menu {section!r}, expected one of: {known}")
    steps = [tap(loc, "menu_button"), MenuStep("tap", loc.menu_icon(section), section)]
    if sub is not None:
        card = loc.formation_card if section == "formation" else loc.enhance_card
        steps.append(MenuStep("tap", card(sub), sub))
    return run_steps(device, loc, steps, dry_run=dry_run, delay_s=delay_s, sleep=sleep)


def enhance_servant_auto_embers(device: Device | None, loc: Locations, *, rounds: int = 1, dry_run: bool = False,
                                delay_s: float = 1.2, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Level a servant with the embers the game recommends. This uses up embers and QP.

    Start on the servant enhancement screen with the servant already chosen. Which embers may be used is what was last set
    in the game's dialog (class, rarity). A dry run lists one tap on the result of each round. `enhance_material_select` is not tapped: it opens the list for picking cards by
    hand, which covers the recommendation button and would let the next taps choose any unlocked card as material.
    """
    check_count("rounds", rounds)
    once = [tap(loc, label) for label in ("enhance_auto_select", "enhance_ok_button", "enhance_execute_button",
                                          "enhance_confirm_modal_ok")]
    if dry_run:
        return (once + [tap(loc, "enhance_skip")]) * rounds
    done: list[MenuStep] = []
    for _ in range(rounds):
        done += run_steps(device, loc, once, dry_run=False, delay_s=delay_s, sleep=sleep)
        done += leave_enhancement(device, loc, sleep=sleep)
    return done


def is_level_screen(image: np.ndarray) -> bool:
    """Servant enhancement, without a dialog, the animation or a notice of a mission over its title."""
    return find(normalized(image)[:, -WIDTH:], "title_level") is not None


def leave_enhancement(device: Device, loc: Locations, *, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Through the animation and the result, which waits for a tap, back to the servant. Without embers there is none of that,
    and the screen just stays."""
    done: list[MenuStep] = []
    gone = back = 0
    for _ in range(RESULT_LOOKS):
        if is_level_screen(device.screenshot()):
            back += 1
            if back >= (STEADY_LOOKS if gone >= STEADY_LOOKS else START_LOOKS):
                return done
            (sleep or time.sleep)(RESULT_WAIT_S)
        else:
            gone, back = gone + 1, 0
            done += run_steps(device, loc, [tap(loc, "enhance_skip")], dry_run=False, delay_s=RESULT_WAIT_S, sleep=sleep)
    raise ScreenLost("The result of the enhancement did not end.")


def open_fp_summon(device: Device | None, loc: Locations, *, dry_run: bool = False, delay_s: float = 1.5,
                   sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Go to the Friend Point banner. Start on a screen with the MENU button, with the bar closed.

    It is the last banner, so the way there is backwards from the first. Only arrows are tapped, and ScreenLost is raised
    if none of the banners is it. A dry run lists one tap on the arrow.
    """
    done = go_to_menu(device, loc, "summon", dry_run=dry_run, delay_s=delay_s, sleep=sleep)
    arrow = [tap(loc, "summon_prev_banner")]
    if dry_run:
        return done + arrow
    for look in range(SUMMON_LOOKS + MAX_BANNERS):
        frame = Frame(device.screenshot(), loc.server)
        if fp_summon_screen(frame, loc) == "banner":
            return done
        if look >= SUMMON_LOOKS - 1 and screen_name(frame, loc) == "menu":  # before that, it may still be opening
            done += run_steps(device, loc, arrow, dry_run=False, delay_s=delay_s, sleep=sleep)
        else:
            (sleep or time.sleep)(delay_s)
    raise ScreenLost("The Friend Point banner was not found.")


def leave_summon(device: Device, loc: Locations, *, delay_s: float = 1.5, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """From the banner or the result of a Friend Point summon to the Terminal."""
    done: list[MenuStep] = []
    for _ in range(SUMMON_LOOKS * 3):
        frame = Frame(device.screenshot(), loc.server)
        if screen_name(frame, loc) == "menu":
            return done + go_to_menu(device, loc, "terminal", delay_s=delay_s, sleep=sleep)
        if fp_summon_screen(frame, loc) == "result":
            done += run_steps(device, loc, [tap(loc, "summon_to_banner")], dry_run=False, delay_s=delay_s, sleep=sleep)
        else:
            (sleep or time.sleep)(delay_s)
    raise ScreenLost("The summon screen was not left.")


def roll_fp_summon(device: Device | None, loc: Locations, *, multis: int = 1, fp_only: bool = True,
                   dry_run: bool = False, delay_s: float = 1.5, sleep: Callable[[float], None] | None = None) -> list[MenuStep]:
    """Summon `multis` times ten with Friend Points. Start on the Friend Point banner.

    Saint Quartz is never spent: the banner is checked on a screenshot before the first tap, and the result screen before
    each further one. ScreenLost is raised instead of tapping if it is not the Friend Point summon, if no confirmation
    opens or if the inventory is full. `fp_only` only exists to say so; False raises ValueError.

    The number of taps that skip the animation depends on the game, so a dry run lists one for each summon.
    """
    if not fp_only:
        raise ValueError("Only Friend Point summons are supported. Saint Quartz is never spent.")
    check_count("multis", multis)
    done: list[MenuStep] = []

    def act(label: str, wait: float = delay_s) -> None:
        done.extend(run_steps(device, loc, [tap(loc, label)], dry_run=dry_run, delay_s=wait, sleep=sleep))

    def shown() -> str | None:
        return fp_summon_screen(Frame(device.screenshot(), loc.server), loc)

    def expect(screen: str, problem: str) -> None:
        if dry_run:
            return
        for look in range(SUMMON_LOOKS):
            if look:
                (sleep or time.sleep)(delay_s)
            if shown() == screen:
                return
        raise ScreenLost(f"{problem} Stopped after {len(done)} taps.")

    for n in range(multis):
        if n == 0:
            expect("banner", "This is not the Friend Point banner.")
            act("summon_fp_10_roll")
        else:
            expect("result", "This is not the result of a Friend Point summon.")
            act("summon_continue")
        expect("dialog", "The summon was not offered: too few Friend Points or a full inventory?")
        act("summon_confirm_ok")
        act("summon_skip", min(delay_s, SKIP_DELAY_S))
        if dry_run:
            continue
        for skips in range(1, MAX_SUMMON_SKIPS):
            if skips >= MIN_SUMMON_SKIPS and shown() == "result":
                break
            act("summon_skip", min(delay_s, SKIP_DELAY_S))
        else:
            raise ScreenLost("The result of the summon did not appear.")
    return done
