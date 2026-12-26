"""One-line helpers for the menus outside battle: fixed taps in a fixed order.

Every helper returns the steps it took, with points in script coordinates (`geometry`). With `dry_run=True` it returns the
steps it would take and never touches the device, which may then be None.

Nothing here looks at the screen, except what enhances: start on the screen that the docstring names. Summons are in `summons`.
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

log = logging.getLogger("harness")

# Section of the menu bar -> its entries that can be opened directly
SECTIONS: dict[str, tuple[str, ...]] = {name: () for name in MENU_ICON_X} | {
    "formation": tuple(FORMATION_CARD_Y), "enhance": tuple(ENHANCE_CARD_Y)}

SWIPE_MS = 300
RESULT_LOOKS, RESULT_WAIT_S = 80, 0.5  # at the animation of an enhancement and its result, which waits for a tap
START_LOOKS, STEADY_LOOKS = 14, 3  # the game may wait for its server before the animation, and there is none without embers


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
