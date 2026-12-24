"""One-line helpers for the menus outside battle: fixed taps in a fixed order.

Every helper returns the steps it took, with points in script coordinates (`geometry`). With `dry_run=True` it returns the
steps it would take and never touches the device, which may then be None.

Nothing here looks at the screen, except `roll_fp_summon`: start on the screen that the docstring names.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from typing import NamedTuple

from .device import Device
from .executor import ScreenLost
from .geometry import Point
from .locations import ENHANCE_CARD_Y, ESTIMATED, FORMATION_CARD_Y, MENU_ICON_X, Locations
from .vision import Frame, fp_summon_screen

log = logging.getLogger("harness")

# Section of the menu bar -> its entries that can be opened directly
SECTIONS: dict[str, tuple[str, ...]] = {name: () for name in MENU_ICON_X} | {
    "formation": tuple(FORMATION_CARD_Y), "enhance": tuple(ENHANCE_CARD_Y)}

SWIPE_MS = 300
ENHANCE_SKIPS = 5  # taps on the level-up animation before the next round
SUMMON_LOOKS = 4  # screenshots before giving up on a summon screen that does not appear
SKIP_DELAY_S = 0.3
MIN_SUMMON_SKIPS, MAX_SUMMON_SKIPS = 10, 120  # the old result stays visible for a moment after OK


class MenuStep(NamedTuple):
    action: str  # "tap" or "swipe"
    point: Point  # where it starts, in script coordinates
    label: str  # name of the button, as in `Locations`
    end: Point | None = None  # of a swipe


def run_steps(device: Device | None, loc: Locations, steps: Iterable[MenuStep], *, dry_run: bool,
              delay_s: float) -> list[MenuStep]:
    """Perform the steps in order, waiting after each one, and return them."""
    steps = list(steps)
    if dry_run:
        return steps
    if guessed := [s.label for s in steps if s.label in ESTIMATED]:
        log.warning("These positions were never checked on a real screen: %s", ", ".join(dict.fromkeys(guessed)))
    for step in steps:
        if step.end is None:
            device.tap(*loc.geo.to_screen(step.point))
        else:
            device.swipe(*loc.geo.to_screen(step.point), *loc.geo.to_screen(step.end), SWIPE_MS)
        time.sleep(delay_s)
    return steps


def tap(loc: Locations, label: str) -> MenuStep:
    """Tap on the property of `Locations` with this name."""
    return MenuStep("tap", getattr(loc, label), label)


def check_count(name: str, value: int) -> None:
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a whole number from 1, got {value!r}")


def go_to_menu(device: Device | None, loc: Locations, section: str, sub: str | None = None, *, dry_run: bool = False,
               delay_s: float = 1.2) -> list[MenuStep]:
    """Open a section of the menu bar, and optionally one of its entries (see SECTIONS).

    Start on the Terminal with the bar closed: the icons were measured there and may stand elsewhere on other screens.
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
    return run_steps(device, loc, steps, dry_run=dry_run, delay_s=delay_s)


def enhance_servant_auto_embers(device: Device | None, loc: Locations, *, rounds: int = 1, dry_run: bool = False,
                                delay_s: float = 1.2) -> list[MenuStep]:
    """Level a servant with the embers the game recommends. This uses up embers and QP.

    Start on the servant enhancement screen with the servant already chosen. Which embers may be used is what was last set
    in the game's dialog (class, rarity). `enhance_material_select` is not tapped: it opens the list for picking cards by
    hand, which covers the recommendation button and would let the next taps choose any unlocked card as material.
    """
    check_count("rounds", rounds)
    once = [tap(loc, label) for label in ("enhance_auto_select", "enhance_ok_button", "enhance_execute_button",
                                          "enhance_confirm_modal_ok")]
    skip = [tap(loc, "enhance_skip")] * ENHANCE_SKIPS
    return run_steps(device, loc, once + (skip + once) * (rounds - 1), dry_run=dry_run, delay_s=delay_s)


def roll_fp_summon(device: Device | None, loc: Locations, *, multis: int = 1, fp_only: bool = True,
                   dry_run: bool = False, delay_s: float = 1.5) -> list[MenuStep]:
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
        done.extend(run_steps(device, loc, [tap(loc, label)], dry_run=dry_run, delay_s=wait))

    def shown() -> str | None:
        return fp_summon_screen(Frame(device.screenshot(), loc.server), loc)

    def expect(screen: str, problem: str) -> None:
        if dry_run:
            return
        for look in range(SUMMON_LOOKS):
            if look:
                time.sleep(delay_s)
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
