"""Party formation by fixed taps: choose a saved party, open a slot, change the Mystic Code.

All helpers start on a party screen, either Party Setup (`menus.go_to_menu(..., "formation", "party_setup")`) or the one
before a quest. They return their steps and support `dry_run` like those of `menus`. All numbers count from 0.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from .device import Device
from .locations import Locations
from .menus import MenuStep, run_steps, tap

log = logging.getLogger("harness")

PARTIES = 10  # that can be chosen here; the Korean server has 15
PARTY_SIZE = 6


@dataclass
class FormationAction:
    """What a formation should look like. None leaves a setting as it is."""
    party_index: int | None = None
    mystic_code_index: int | None = None  # place in the game's list, from the left
    clear_party: bool = False
    # In slot order. Information for a person or a vision model: fixed taps cannot find a servant or craft essence in the
    # game's lists, so `apply_formation_preset` does not place them.
    target_party: list[str] = field(default_factory=list)
    target_ces: list[str] = field(default_factory=list)  # "" = none


def _check_index(name: str, value: int, limit: int | None = None) -> None:
    if type(value) is not int or value < 0 or limit is not None and value >= limit:
        raise ValueError(f"{name} must be a whole number from 0{f' to {limit - 1}' if limit else ''}, got {value!r}")


def plan_from_orchestrator(orch_result: dict[str, Any], *, party_index: int = 0) -> FormationAction:
    """The party of a result of `orchestrator.plan_quest_attempt` or `deck_builder.to_harness_config`.

    A borrowed servant keeps its place in the list, which is the Support slot in the game. The Mystic Code stays as it is,
    because its place in the game's list depends on the account. Raises ValueError if there is no party.
    """
    _check_index("party_index", party_index, PARTIES)
    if members := orch_result.get("best_party"):
        party = [m.get("key") or m["name"] for m in members]
        ces = [m.get("ce") for m in members]
    elif party := orch_result.get("party"):
        details = orch_result.get("_deck_builder", {}).get("party")
        ces = [m.get("craft_essence") for m in details] if details else orch_result.get("ces", [])
    else:
        raise ValueError('The result has neither "best_party" nor "party"')
    return FormationAction(party_index, target_party=list(party), target_ces=[ce or "" for ce in ces])


def switch_party_preset(device: Device | None, loc: Locations, party_index: int, *, dry_run: bool = False,
                        delay_s: float = 0.8) -> list[MenuStep]:
    """Switch to a saved party by its dot. 0 is party 1."""
    _check_index("party_index", party_index, PARTIES)
    step = MenuStep("tap", loc.party_dot(party_index), f"party_dot_{party_index}")
    return run_steps(device, loc, [step], dry_run=dry_run, delay_s=delay_s)


def open_party_slot(device: Device | None, loc: Locations, slot_idx: int, *, ce: bool = False, dry_run: bool = False,
                    delay_s: float = 0.8) -> list[MenuStep]:
    """Open the list of servants, or of craft essences, for one slot. 0 to 2 are the front line."""
    _check_index("slot_idx", slot_idx, PARTY_SIZE)
    point = loc.ce_slot(slot_idx) if ce else loc.party_slot(slot_idx)
    step = MenuStep("tap", point, f"{'ce' if ce else 'party'}_slot_{slot_idx}")
    return run_steps(device, loc, [step], dry_run=dry_run, delay_s=delay_s)


def select_mystic_code(device: Device | None, loc: Locations, current_idx: int, target_idx: int, *,
                       dry_run: bool = False, delay_s: float = 0.6) -> list[MenuStep]:
    """Open Master Equipment, swipe from the equipped Mystic Code to another one, equip it and go back.

    The game has no arrows there, it says "Swipe to change Mystic Code". Does nothing if both numbers are the same.
    """
    _check_index("current_idx", current_idx)
    _check_index("target_idx", target_idx)
    if current_idx == target_idx:
        return []
    forward = target_idx > current_idx
    start, end = loc.mystic_code_swipe(forward)
    swipe = MenuStep("swipe", start, "mystic_code_next" if forward else "mystic_code_prev", end)
    steps = [tap(loc, "master_equip_button"), *[swipe] * abs(target_idx - current_idx), tap(loc, "mystic_code_equip"),
             tap(loc, "back_button")]
    return run_steps(device, loc, steps, dry_run=dry_run, delay_s=delay_s)


def apply_formation_preset(device: Device | None, loc: Locations, action: FormationAction, *,
                           current_mystic_code: int = 0, confirm: bool = False, dry_run: bool = False,
                           delay_s: float = 0.8) -> list[MenuStep]:
    """Switch the party, change the Mystic Code from `current_mystic_code`, and open Edit Party for `clear_party`.

    `confirm` taps OK at the end. It is off by default, because the party screen before a quest has Start Quest at the same
    place, and that spends AP. Clearing has to be finished by hand, so it cannot be combined with `confirm`.
    """
    if action.clear_party and confirm:
        raise ValueError("clear_party opens a dialog that has to be finished by hand, so confirm cannot follow it")
    # Everything is planned first, so that a wrong number stops the call before the first tap.
    steps: list[MenuStep] = []
    if action.party_index is not None:
        steps += switch_party_preset(None, loc, action.party_index, dry_run=True)
    if action.mystic_code_index is not None:
        steps += select_mystic_code(None, loc, current_mystic_code, action.mystic_code_index, dry_run=True)
    if action.clear_party:
        steps.append(tap(loc, "party_clear_button"))
    if confirm:
        steps.append(tap(loc, "party_confirm_button"))
    if not dry_run and (action.target_party or action.target_ces):
        log.warning("Servants and craft essences are not placed automatically. Wanted: %s",
                    ", ".join(action.target_party) or ", ".join(action.target_ces))
    return run_steps(device, loc, steps, dry_run=dry_run, delay_s=delay_s)
