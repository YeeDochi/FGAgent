"""Turns actions into taps. Sequences and waits follow FGA's Caster."""
from __future__ import annotations

import logging
import time
from typing import Callable

from .client import CardChain, MasterSkill, OrderChange, ServantSkill, SetTarget
from .config import ChoiceSkill, Config
from .device import Device
from .geometry import Point
from .locations import Locations
from .state import BattleState
from .vision import Frame, dialog_kind, locations_for

log = logging.getLogger("harness")

ANIMATION_TIMEOUT = 20.0  # transformations and slow emulators need far longer than a normal skill
SETTLE_LOOKS = 10


class ScreenLost(RuntimeError):
    """The expected screen did not come back; continuing would mean tapping blindly."""


class MasterSkillFailed(RuntimeError):
    """A master skill did not do what it should, but the battle screen is back and the battle can go on."""


class Executor:
    def __init__(
        self,
        device: Device,
        cfg: Config,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.device, self.cfg, self.clock = device, cfg, clock
        self.sleep, self.sleep_exactly = cfg.delays.stretch(sleep), sleep
        self.loc: Locations | None = None
        self._confirm: bool | None = None
        self.last_frame: Frame | None = None

    # -- primitives ----------------------------------------------------------------------------
    def frame(self) -> Frame:
        f = Frame(self.device.screenshot(), self.cfg.server)
        if self.loc is None or (self.loc.geo.screen_w, self.loc.geo.screen_h) != (f.geo.screen_w, f.geo.screen_h):
            self.loc = Locations(f.geo, self.cfg.server)
        self.last_frame = f
        return f

    def calibrate(self, frame: Frame) -> None:
        """Re-anchor the right-aligned master UI. Only valid on the battle screen."""
        self.loc = locations_for(frame)

    def tap(self, p: Point) -> None:
        self.device.tap(*self.loc.geo.to_screen(p))

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        self.device.swipe(*self.loc.geo.to_screen(start), *self.loc.geo.to_screen(end), duration_ms)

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
        return self.wait_idle(True, timeout) and self._settle()

    def _settle(self) -> bool:
        """The buttons fade in after an animation. Until that is over, skills that are ready look as dark as used ones."""
        before = float(self.last_frame.crop(self.loc.attack_face).mean())
        for _ in range(SETTLE_LOOKS):
            self.sleep(0.1)
            now = float(self.frame().crop(self.loc.attack_face).mean())
            if abs(now - before) <= 1.0:
                break
            before = now
        return True

    # -- card screen ---------------------------------------------------------------------------
    def open_cards(self) -> Frame:
        self.tap(self.loc.attack)
        if not self.wait_idle(False, 5.0):
            self.tap(self.loc.attack)  # the first tap may only have closed a menu, e.g. after a failed master skill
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
                self.sleep(0.25)
                self.tap(self.loc.close_np_warning)  # closes a "cannot use NP" notice
            else:
                self.tap(self.loc.card(pick.index))
            self.sleep(0.35)
        # If the game refused an NP, fewer than 3 cards are selected. Offer the rest as FGA does;
        # these taps do nothing once 3 cards are in.
        used = {p.index for p in chain.cards if p.kind == "card"}
        spare = [i for i in range(5) if i not in used]
        for i in spare[: sum(p.kind == "np" for p in chain.cards)]:
            self.tap(self.loc.card(i))
            self.sleep(0.35)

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

    def _wait_dialog(self, kind: str, timeout: float = 2.0) -> bool:
        end = self.clock() + timeout
        while dialog_kind(self.frame(), self.loc) != kind:
            if self.clock() >= end:
                return False
            self.sleep(self.cfg.delays.poll)
        return True

    def _choose(self, choice: ChoiceSkill) -> Point | None:
        """Answer a choice dialog. Returns the tapped option, or None if no dialog opened."""
        # The dialog is optional: Emiya's, for example, needs the fully upgraded skill.
        if not self._wait_dialog("portraits" if choice.kind.startswith("np") else "buttons"):
            log.info("No choice dialog appeared; the skill has no options here")
            return None
        self.sleep(self.cfg.delays.poll)  # let the dialog finish opening
        option = self.loc.skill_choice(choice.kind, choice.option)
        self.tap(option)
        return option

    def _await_cast(self) -> str:
        """Wait after a cast: 'idle', the kind of a dialog that stays open, or 'lost'."""
        self.wait_idle(False, 2.0)
        end, seen, since = self.clock() + ANIMATION_TIMEOUT, None, 0.0
        while True:
            frame = self.frame()
            kind = dialog_kind(frame, self.loc)
            if kind is None and self.is_idle(frame):
                self._settle()
                return "idle"
            if kind != seen:
                seen, since = kind, self.clock()
            elif kind is not None and self.clock() - since >= 0.7:  # not just fading out
                return kind
            if self.clock() >= end:
                return "lost"
            self.sleep(self.cfg.delays.poll)

    def _cast(self, button: Point, target: int | None, alive: list[bool], choice: ChoiceSkill | None = None) -> bool:
        """Tap a skill and answer its dialogs. False means that it was cancelled."""
        self.tap(button)
        self._confirm_use()
        answer = None  # what to tap if a portrait dialog stays open
        chosen = self._choose(choice) if choice and choice.kind != "transform" else None
        if chosen is not None and choice.kind.startswith("np"):
            answer = chosen
        if target is not None:
            answer = self.loc.skill_target(target, alive)
            # After a choice the target dialog follows, unless the option was greyed out (handled below).
            if chosen is None or self._wait_dialog("portraits"):
                self.sleep(self.cfg.delays.skill_target)
                self.tap(answer)
        self.tap(self.loc.close_info)  # closes the cooldown notice, and speeds up the animation

        retried = set()
        while True:
            state = self._await_cast()
            if state == "idle":
                return True
            if state == "lost":
                raise ScreenLost("The battle screen did not return after a skill")
            if state in retried or (state == "portraits" and answer is None):
                break
            retried.add(state)
            if state == "buttons":
                log.warning("Choice dialog still open; taking the first option")
                self.tap(self.loc.first_button)
            else:
                self.tap(answer)
        log.warning("Cancelling a skill whose dialog is unknown. If it offers a choice, add it to choice_skills")
        self.tap(self.loc.dialog_close(buttons=state == "buttons"))
        if self._await_cast() != "idle":
            raise ScreenLost("A skill dialog could not be closed")
        return False

    # -- master skills -------------------------------------------------------------------------
    def _back_to_battle(self) -> None:
        """Close what a failed master skill has left open."""
        kind = dialog_kind(self.frame(), self.loc)
        if kind:
            self.tap(self.loc.dialog_close(buttons=kind == "buttons"))
        self.tap(self.loc.close_info)
        if self._await_cast() != "idle":
            raise ScreenLost("The battle screen did not return after a master skill")

    def _master_skill(self, action: MasterSkill, state: BattleState) -> None:
        try:
            cast = self._cast(self.loc.master_skill(action.skill), action.target, state.alive)
        except ScreenLost:
            cast = False
        if not cast:
            self._back_to_battle()
            raise MasterSkillFailed(f"Master skill {action.skill + 1} could not be used")

    def _order_change(self, action: OrderChange, state: BattleState) -> None:
        self.tap(self.loc.master_skill(2))
        self._confirm_use()
        self.sleep(0.3)
        # The dialogs of skills have a Close button where the swap window, which is wider, has its contents.
        if dialog_kind(self.frame(), self.loc) is None:
            self.tap(self.loc.order_change_member(action.front, reserve=False))
            self.tap(self.loc.order_change_member(action.back, reserve=True))
            self.sleep(0.3)
            self.tap(self.loc.order_change_ok)
            self.sleep(0.3)
            self.tap(self.loc.close_info)
            if not self._finish_animation(ANIMATION_TIMEOUT):
                self._back_to_battle()
            self.sleep(self.cfg.delays.after_order_change)
            if self._swapped(action, state):
                return
        self._back_to_battle()  # a dialog may still be open, with the Attack button visible behind it
        raise MasterSkillFailed("Order Change did not swap the servants")

    def _swapped(self, action: OrderChange, state: BattleState) -> bool:
        """Whether someone else stands in the front slot now. Nothing on the way there shows that a swap has worked."""
        out, into = state.field[action.front], state.queue[action.back]
        if state.cfg.party[out] == state.cfg.party[into]:
            return True  # they look the same
        for _ in range(3):
            if not state.looks_unchanged(action.front, self.frame(), self.loc):
                return True
            self.sleep(0.5)  # the screen may be slow to show the new one
        return False

    def perform(self, action, state: BattleState) -> None:
        """Run one skill-phase action and record it in `state`.

        Raises MasterSkillFailed if a master skill had no effect, and ScreenLost if the UI is stuck.
        """
        d, ok = self.cfg.delays, True
        if isinstance(action, ServantSkill):
            choice = state.choices.get((state.field[action.servant], action.skill))
            cast = self._cast(self.loc.skill(action.servant, action.skill), action.target, state.alive, choice)
            state.skill_used(action.servant, action.skill)
            if not cast:
                state.skill_refused(action.servant, action.skill)
            elif choice and choice.kind == "transform":
                state.transformed(action.servant)
        elif isinstance(action, MasterSkill):
            self.tap(self.loc.master_open)
            self.sleep(d.master_menu)
            self._master_skill(action, state)
            state.master_skill_used(action.skill)
        elif isinstance(action, OrderChange):
            self.tap(self.loc.master_open)
            self.sleep(d.master_menu)
            self._order_change(action, state)
            state.master_skill_used(2)
            state.order_changed(action.front, action.back)
        elif isinstance(action, SetTarget):
            self.tap(self.loc.enemy(state.enemy_slots[action.enemy]))
            self.sleep(0.5)
            self.tap(self.loc.close_info)
            ok = self.wait_idle(True, 5.0)
            state.target = action.enemy
        else:
            raise TypeError(f"Not a skill-phase action: {action}")
        if not ok:
            raise ScreenLost(f"The battle screen did not return after {action}")
