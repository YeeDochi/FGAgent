"""Turns actions into taps. Sequences and waits follow FGA's Caster."""
from __future__ import annotations

import logging
import time
from typing import Callable

from .client import CardChain, MasterSkill, OrderChange, ServantSkill, SetTarget
from .config import Config
from .device import Device
from .geometry import Point
from .locations import Locations
from .state import BattleState
from .vision import Frame, locations_for

log = logging.getLogger("harness")


class ScreenLost(RuntimeError):
    """The expected screen did not come back; continuing would mean tapping blindly."""


class Executor:
    def __init__(
        self,
        device: Device,
        cfg: Config,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device, self.cfg, self.sleep, self.clock = device, cfg, sleep, clock
        self.loc: Locations | None = None
        self._confirm: bool | None = None

    # -- primitives ----------------------------------------------------------------------------
    def frame(self) -> Frame:
        f = Frame(self.device.screenshot(), self.cfg.server)
        if self.loc is None or (self.loc.geo.screen_w, self.loc.geo.screen_h) != (f.geo.screen_w, f.geo.screen_h):
            self.loc = Locations(f.geo, self.cfg.server)
        return f

    def calibrate(self, frame: Frame) -> None:
        """Re-anchor the right-aligned master UI. Only valid on the battle screen."""
        self.loc = locations_for(frame)

    def tap(self, p: Point) -> None:
        self.device.tap(*self.loc.geo.to_screen(p))

    def is_idle(self, frame: Frame) -> bool:
        return frame.has("battle", self.loc.screen_check)

    def wait_idle(self, want: bool, timeout: float) -> bool:
        end = self.clock() + timeout
        while True:
            if self.is_idle(self.frame()) == want:
                return True
            if self.clock() >= end:
                return False
            self.sleep(self.cfg.delays.poll)

    def _finish_animation(self, timeout: float) -> bool:
        self.wait_idle(False, 2.0)  # short animations may never be seen, so the result is ignored
        return self.wait_idle(True, timeout)

    # -- card screen ---------------------------------------------------------------------------
    def open_cards(self) -> Frame:
        self.tap(self.loc.attack)
        if not self.wait_idle(False, 5.0):
            raise ScreenLost("The Attack button did not open the card screen")
        self.sleep(self.cfg.delays.before_cards)
        return self.frame()

    def close_cards(self) -> None:
        self.tap(self.loc.attack_back)
        if not self.wait_idle(True, 5.0):
            raise ScreenLost("Could not return from the card screen")
        self.sleep(self.cfg.delays.poll)

    def play_cards(self, chain: CardChain) -> None:
        for pick in chain.cards:
            if pick.kind == "np":
                self.tap(self.loc.np(pick.index))
                self.tap(self.loc.close_np_warning)  # closes a "cannot use NP" notice
            else:
                self.tap(self.loc.card(pick.index))
        # If the game refused an NP, fewer than 3 cards are selected. Offer the rest as FGA does;
        # these taps do nothing once 3 cards are in.
        used = {p.index for p in chain.cards if p.kind == "card"}
        spare = [i for i in range(5) if i not in used]
        for i in spare[: sum(p.kind == "np" for p in chain.cards)]:
            self.tap(self.loc.card(i))

    # -- servant details -----------------------------------------------------------------------
    def capture_face(self, slot: int):
        self.tap(self.loc.servant_details(slot))
        self.tap(self.loc.details_info_tab)
        self.sleep(self.cfg.delays.servant_details)
        face = self.frame().crop(self.loc.details_face)
        self.tap(self.loc.close_info)
        if not self.wait_idle(True, 5.0):
            raise ScreenLost("Servant details did not close")
        self.sleep(0.25)
        return face

    # -- skills --------------------------------------------------------------------------------
    def _confirm_use(self) -> None:
        """Some players enable a confirmation dialog for skills; detect it once."""
        if self._confirm is None:
            self.sleep(0.5)
            self._confirm = self.frame().has("skill_use", self.loc.skill_use)
        if self._confirm:
            self.tap(self.loc.skill_ok)

    def _cast(self, button: Point, target: int | None, alive: list[bool]) -> bool:
        self.tap(button)
        self._confirm_use()
        if target is not None:
            self.sleep(self.cfg.delays.skill_target)
            self.tap(self.loc.skill_target(target, alive))
        self.tap(self.loc.close_info)  # closes the cooldown notice, and speeds up the animation
        return self._finish_animation(5.0)

    def perform(self, action, state: BattleState) -> None:
        """Run one skill-phase action and record it in `state`. Raises ScreenLost if the UI is stuck."""
        d, ok = self.cfg.delays, True
        if isinstance(action, ServantSkill):
            ok = self._cast(self.loc.skill(action.servant, action.skill), action.target, state.alive)
            state.skill_used(action.servant, action.skill)
        elif isinstance(action, MasterSkill):
            self.tap(self.loc.master_open)
            self.sleep(d.master_menu)
            ok = self._cast(self.loc.master_skill(action.skill), action.target, state.alive)
            state.master_skill_used(action.skill)
        elif isinstance(action, OrderChange):
            self.tap(self.loc.master_open)
            self.sleep(d.master_menu)
            self.tap(self.loc.master_skill(2))
            self._confirm_use()
            self.sleep(0.3)
            self.tap(self.loc.order_change_member(action.front, reserve=False))
            self.tap(self.loc.order_change_member(action.back, reserve=True))
            self.sleep(0.3)
            self.tap(self.loc.order_change_ok)
            self.sleep(0.3)
            self.tap(self.loc.close_info)
            ok = self._finish_animation(15.0)
            self.sleep(d.after_order_change)
            state.master_skill_used(2)
            state.order_changed(action.front, action.back)
        elif isinstance(action, SetTarget):
            self.tap(self.loc.enemy(action.enemy))
            self.sleep(0.5)
            self.tap(self.loc.close_info)
            ok = self.wait_idle(True, 5.0)
            state.target = action.enemy
        else:
            raise TypeError(f"Not a skill-phase action: {action}")
        if not ok:
            raise ScreenLost(f"The battle screen did not return after {action}")
