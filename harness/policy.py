"""What may be tapped at all, checked right before every tap.

Two kinds of rules:

- `NEVER`: Saint Quartz for anything but summons, purchases, selling, Holy Grails, Crystallized Lore and continues. No
  setting turns these on.
- The section "policy" of the config: what the player allows to be spent. Summons with Saint Quartz are off until
  "saint_quartz_summons" is added to its `spend`.

`GuardedDevice` stands between the harness and the phone, so farming, story, menu helpers, tool calls and freeform taps
all obey the same rules. On the two screens where a wrong tap costs Saint Quartz, the defeat screen and the AP list, only
the places named here may be tapped; anything else raises `Forbidden` and is not tapped. Other screens are not restricted,
so this is a second line of defence: whoever taps still has to know what is on the screen.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np

from .battle_ocr import read_apples_left
from .config import APPLES, Config, FarmConfig, PolicyConfig
from .device import Device
from .executor import ScreenLost
from .geometry import SCRIPT_TO_IMAGE, Point, Region
from .locations import Locations
from .vision import Frame, is_apple, load_template, screen_name

log = logging.getLogger("harness")

NEVER = {
    "saint_quartz": "Saint Quartz is never spent on anything but summons",
    "purchase": "money is never spent",
    "sell": "servants and craft essences are never sold",
    "holy_grail": "Holy Grails are never used",
    "crystallized_lore": "Crystallized Lore is never used",
    "continue": "a lost battle is never continued",
}
MIN_IN_FRONT = 0.7  # of the brightness of the Withdraw button. What lies under a dialog has 0.4
STALE_S = 1.0  # a screenshot older than this no longer shows what is tapped
ROW = 140  # half the height of a row of the AP list, in script units


class Forbidden(ScreenLost):
    """This tap would break a rule. Nothing was tapped."""


class Fence(NamedTuple):
    """Only these parts of the screen may be tapped."""
    why: str
    gates: tuple[Region, ...]

    def stops(self, p: Point) -> bool:
        return not any(r.x <= p.x < r.x + r.w and r.y <= p.y < r.y + r.h for r in self.gates)


def allowed_apples(policy: PolicyConfig, farm: FarmConfig) -> tuple[str, ...]:
    """The kinds that may be eaten. None unless farm.max_refills is raised."""
    return tuple(a for a in APPLES if a != "none" and a in policy.apples and farm.max_refills > 0)


def may_eat(frame: Frame, loc: Locations, kind: str, policy: PolicyConfig) -> bool:
    """Whether more of these apples are left than policy.keep_apples wants to keep. False if their number is not certain."""
    keep = policy.keep_apples.get(kind, 0)
    return not keep or (read_apples_left(frame, loc, kind) or 0) > keep


def _around(p: Point, w: float, h: float) -> Region:
    return Region(p.x - w / 2, p.y - h / 2, w, h)


def defeat_fence(withdraw: Point) -> Fence:
    """Every other button of this dialog continues the battle for Saint Quartz or Command Spells."""
    return Fence(NEVER["continue"], (_around(withdraw, 400, 120),))


def leaving_fence(loc: Locations) -> Fence:
    """After Withdraw was tapped, up to the next screen that is known."""
    return Fence(NEVER["continue"], (_around(loc.withdraw_yes, 300, 100), _around(loc.withdraw_close, 300, 120)))


def withdraw_button(frame: Frame, loc: Locations) -> Point | None:
    """The Withdraw button of the defeat screen, unless it lies under another dialog."""
    if (at := frame.find("withdraw", loc.withdraw)) is None:
        return None
    sample = load_template("withdraw", frame.server)
    h, w = sample.shape[0] / SCRIPT_TO_IMAGE, sample.shape[1] / SCRIPT_TO_IMAGE
    return at if frame.crop(_around(at, w, h)).mean() >= MIN_IN_FRONT * sample.mean() else None


def ap_list_close(loc: Locations) -> Region:
    """The strip below the list, with its Close button."""
    return Region(loc.stamina_list.x, 1190, 1400, 250)


def ap_list_fence(frame: Frame, loc: Locations, apples: tuple[str, ...], picked: bool, policy: PolicyConfig) -> Fence:
    """`picked`: an apple has been tapped, so OK in the dialog that opened is for that apple."""
    gates = [ap_list_close(loc), _around(loc.back, 300, 130)]
    gates += [_around(loc.stamina_scroll(bottom), 120, 200) for bottom in (False, True)]
    gates += [_around(loc.apple(kind), 300, 2 * ROW) for kind in apples
              if is_apple(frame, loc, kind) and may_eat(frame, loc, kind, policy)]
    if picked:
        gates.append(_around(loc.stamina_ok, 400, 120))
    kept = "".join(f", but keeps {policy.keep_apples[k]} {k}" for k in apples if policy.keep_apples.get(k))
    return Fence(f"{NEVER['saint_quartz']}, and the config allows these apples: {', '.join(apples) or 'none'}{kept}", tuple(gates))


class GuardedDevice:
    """A device that refuses to tap what the rules forbid. Everything else goes through unchanged."""

    def __init__(self, device: Device, cfg: Config, clock: Callable[[], float] = time.monotonic) -> None:
        self._device, self._cfg, self._clock = device, cfg, clock
        self._shot: np.ndarray | None = None
        self._at = 0.0
        self._judged = False  # whether _fence belongs to the last screenshot
        self._fence: Fence | None = None
        self._loc: Locations | None = None
        # The Saint Quartz row, by which the AP list is known, is gone after scrolling down or behind a dialog.
        self._ap_list = self._picked = False
        self._withdrawing = False  # Withdraw was tapped, so the dialog that lies over it only asks whether to do that

    def __getattr__(self, name: str) -> Any:  # serial and what only AdbDevice has
        return getattr(self._device, name)

    def screenshot(self) -> np.ndarray:
        self._shot, self._judged, self._at = self._device.screenshot(), False, self._clock()
        return self._shot

    def _judge(self) -> None:
        """Which rule holds on the last screenshot."""
        self._judged, self._fence = True, None
        frame = Frame(self._shot, self._cfg.server)
        loc = self._loc = Locations(frame.geo, frame.server)
        if (withdraw := frame.find("withdraw", loc.withdraw)) is None:
            self._withdrawing = self._withdrawing and screen_name(frame, loc) is None
        elif not self._withdrawing or withdraw_button(frame, loc) is not None:
            self._fence, self._withdrawing = defeat_fence(withdraw), False
        if self._withdrawing:
            self._fence = leaving_fence(loc)
        if frame.has("stamina", loc.stamina_list, 0.70):
            self._ap_list = True
        elif self._ap_list and screen_name(frame, loc) is not None:
            self._ap_list = self._picked = False
        if self._ap_list:
            apples = allowed_apples(self._cfg.policy, self._cfg.farm)
            self._fence = ap_list_fence(frame, loc, apples, self._picked, self._cfg.policy)

    def _check(self, *points: tuple[int, int]) -> None:
        if self._shot is None or self._clock() - self._at > STALE_S:
            self.screenshot()
        h, w = self._shot.shape[:2]
        if w <= h:
            return  # the game is not in front
        if not self._judged:
            self._judge()
        geo = self._loc.geo
        for x, y in points:
            p = Point((x - geo.offset_x) / geo.scale, (y - geo.offset_y) / geo.scale)
            if self._fence is not None and self._fence.stops(p):
                log.warning("Refused to tap (%d, %d): %s", x, y, self._fence.why)
                raise Forbidden(f"Refused to tap ({x}, {y}): {self._fence.why}")
            if self._ap_list:
                self._remember(p)
            elif self._fence is not None:  # and that was the only button that it leaves open
                self._withdrawing = True

    def _remember(self, p: Point) -> None:
        if not Fence("", (ap_list_close(self._loc),)).stops(p):
            self._ap_list = self._picked = False  # closed, unless the next look shows it again
        elif not Fence("", tuple(_around(self._loc.apple(kind), 300, 2 * ROW) for kind in APPLES[1:])).stops(p):
            self._picked = True

    def tap(self, x: int, y: int) -> None:
        self._check((x, y))
        self._device.tap(x, y)

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300) -> None:
        if abs(x1 - x2) + abs(y1 - y2) < 40:  # the game takes it for a tap
            self._check((x1, y1), (x2, y2))
        self._device.swipe(x1, y1, x2, y2, duration_ms)

    def back(self) -> None:
        self._ap_list = self._picked = False
        self._device.back()


def guarded(device: Device, cfg: Config) -> GuardedDevice:
    return device if isinstance(device, GuardedDevice) else GuardedDevice(device, cfg)


def check_spending(policy: PolicyConfig, what: str) -> None:
    """Raise ValueError unless the config allows to spend this, before the first tap of a tool that does."""
    if what in NEVER:
        raise ValueError(NEVER[what])
    if what not in policy.spend:
        raise ValueError(f'The config does not allow to spend {what}. Add "{what}" to policy.spend to allow it')
