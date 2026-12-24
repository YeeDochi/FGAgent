"""Tap points and search regions in script coordinates, ported from FGA `scripts/locations`."""
from __future__ import annotations

from .geometry import Geometry, Point, Region


class Locations:
    def __init__(self, geo: Geometry, server: str = "Kr") -> None:
        self.geo = geo
        self.wide = geo.is_wide
        self._card_dy = -42 if (server == "Cn" and self.wide) else 0
        # Centre x of the battle menu button; Vision refines it because the UI is right-aligned per device.
        self.master_x = geo.right - 298

    # -- anchors -------------------------------------------------------------------------------
    def _pc(self, x: float, y: float) -> Point:
        return Point(self.geo.center_x + x, y)

    def _pr(self, x: float, y: float) -> Point:
        return Point(self.geo.right + x, y)

    def _rc(self, x: float, y: float, w: float, h: float) -> Region:
        return Region(self.geo.center_x + x, y, w, h)

    def _rr(self, x: float, y: float, w: float, h: float) -> Region:
        return Region(self.geo.right + x, y, w, h)

    # -- battle screen -------------------------------------------------------------------------
    @property
    def screen_check(self) -> Region:
        b = self.geo.bottom
        return self._rr(-660, b - 210, 400, 175) if self.wide else self._rr(-455, b - 181, 336, 116)

    @property
    def attack(self) -> Point:
        b = self.geo.bottom
        return self._pr(-460, b - 230) if self.wide else self._pr(-260, b - 240)

    @property
    def attack_back(self) -> Point:
        return self._pr(-325, 1310) if self.wide else self._pr(-160, 1370)

    def skill(self, servant: int, skill: int) -> Point:
        x = (148, 784, 1418)[servant] + 176 * skill
        return Point(x + (108 if self.wide else 0), 1117 if self.wide else 1158)

    def skill_icon(self, servant: int, skill: int) -> Region:
        p = self.skill(servant, skill)
        return Region(p.x + 22, p.y + 28, 30, 30)

    def servant_present(self, slot: int) -> Region:
        p = self.skill(slot, 2)
        return Region(p.x + 35, p.y + 67, 120, 120)

    def servant_change_check(self, slot: int) -> Region:
        return Region(self.skill(slot, 1).x + 20, 865, 40, 80)

    def servant_support_check(self, slot: int) -> Region:
        return Region(self.skill(slot, 1).x + 25, 710, 300, 170)

    def servant_details(self, slot: int) -> Point:
        return Point(self.skill(slot, 1).x, 810)

    @property
    def details_info_tab(self) -> Point:
        return self._pc(-660, 110)

    @property
    def details_face(self) -> Region:
        return self._rc(-685, 410, 110, 60)

    def enemy(self, idx: int) -> Point:
        return Point((90, 570, 1050)[idx] + (183 if self.wide else 0), 80)

    # Enemy gauges are not in FGA; measured on its reference screenshots (`docs/reference-images`).
    def _enemy_region(self, slot: int, x: float, y: float, w: float, h: float) -> Region:
        return Region(500 * slot + (156 if self.wide else 0) + x, y, w, h)

    def enemy_icon(self, slot: int) -> Region:
        """Square around the class icon; its diamond-shaped outline glows on the targeted enemy."""
        return self._enemy_region(slot, 8, 6, 160, 160)

    def enemy_hp_bar(self, slot: int) -> Region:
        """Left end of the HP bar, the last part to empty."""
        return self._enemy_region(slot, 174, 78, 20, 8)

    def enemy_breaks(self, slot: int) -> Region:
        """Strip under the HP bar that holds one diamond per remaining break."""
        return self._enemy_region(slot, 150, 106, 170, 38)

    def enemy_charge_pip(self, slot: int, pip: int) -> Region:
        """Inside of one arrow of the charge gauge; the gauge grows to the right."""
        return self._enemy_region(slot, 342 + 33.2 * pip, 148, 12, 16)

    def skill_target(self, slot: int, alive: list[bool]) -> Point:
        """Target portrait position; the dialog re-centres when fewer than three servants are up."""
        n = sum(alive)
        if n <= 1:
            x = 0
        elif n == 2:
            left = slot == 0 or (slot == 1 and not alive[0])
            x = -290 if left else 330
        else:
            x = (-580, 0, 660)[slot]
        return self._pc(x, 880)

    # -- dialogs opened by a skill --
    @property
    def dialog_close_search(self) -> Region:
        return self._rc(820, 200, 220, 260)

    def dialog_close(self, buttons: bool) -> Point:
        return self._pc(938, 360) if buttons else self._pc(916, 302)

    def skill_choice(self, kind: str, option: int) -> Point:
        x = {"np2": (-290, 330), "np3": (-580, 0, 660), "choice2": (0, 470), "choice3": (-200, 300, 670)}[kind]
        return self._pc(x[option], 880)

    @property
    def first_button(self) -> Point:
        """Lies on the first option of both the 2-button and the 3-button dialog."""
        return self._pc(-150, 880)

    def order_change_member(self, idx: int, reserve: bool) -> Point:
        return self._pc((200 if reserve else -1000) + 400 * idx, 700)

    @property
    def skill_ok(self) -> Point:
        return self._pc(400, 850)

    @property
    def skill_use(self) -> Region:
        return self._rc(-210, 320, 420, 85)

    @property
    def order_change_ok(self) -> Point:
        return self._pc(0, 1260)

    @property
    def close_info(self) -> Point:
        return self._pr(-300, 940)

    @property
    def close_np_warning(self) -> Point:
        return self._pr(-300, 540)

    # -- master / stage ------------------------------------------------------------------------
    @property
    def battle_menu_search(self) -> Region:
        return self._rr(-400, 360, 400, 80)

    @property
    def master_open(self) -> Point:
        return Point(self.master_x, 640)

    def master_skill(self, idx: int) -> Point:
        return Point((-562, -382, -222)[idx] + self.master_x, 620)

    @property
    def stage_count(self) -> Region:
        return Region((-571 if self.wide else -638) + self.master_x, 23, 33, 53)

    # -- attack screen -------------------------------------------------------------------------
    def card(self, idx: int) -> Point:
        return self._pc((-980, -530, 20, 520, 1070)[idx], 1000)

    def np(self, slot: int) -> Point:
        return self._pc(*((-280, 220), (20, 400), (460, 400))[slot])

    def card_type(self, idx: int) -> Region:
        return self._rc(-1280 + 512 * idx, 1060 + self._card_dy, 512, 200)

    def card_stun(self, idx: int) -> Region:
        return self._rc(-1280 + 512 * idx, 930, 248, 188)

    def card_affinity(self, idx: int) -> Region:
        return self._rc((-985, -470, 41, 554, 1068)[idx], 590 + self._card_dy, 250, 260)

    def card_support(self, idx: int) -> Region:
        return self.card_affinity(idx).shift(-50, 100)

    def card_face(self, idx: int) -> Region:
        return self._rc((-1274, -760, -250, 264, 780)[idx], 700 + self._card_dy, 500, 400)

    def np_face(self, slot: int) -> Region:
        return self._rc((-670, -200, 274)[slot], 100 + self._card_dy, 400, 400)

    # -- end of battle -------------------------------------------------------------------------
    @property
    def result(self) -> Region:
        return self._rc(-1180, 300, 700, 200)

    @property
    def master_exp(self) -> Region:
        return self._rc(0, 350, 400, 110)

    @property
    def bond(self) -> Region:
        return self._rc(720, 600, 120, 400)

    @property
    def retry(self) -> Region:
        return self._rc(20, 1000, 700, 300)

    @property
    def withdraw(self) -> Region:
        return self._rc(-880, 540, 1800, 333)
