"""Tap points and search regions in script coordinates, ported from FGA `scripts/locations`."""
from __future__ import annotations

from .geometry import Geometry, Point, Region

# Tabs of the support screen in a story quest, from the left. Other quests do not have the first one.
STORY_TABS = ("recommended", "all", "saber", "archer", "lancer", "rider", "caster", "assassin", "berserker", "extra",
              "mix")
STORY_TAB_SCALE = 0.9  # size of their icons compared to the usual ten
# The five cards that are fanned out over the Attack button, from the left: middle of the card relative to `attack`,
# and its angle in degrees, clockwise. Not in FGA; measured on Korean 1920x1080 screenshots.
MINI_CARDS = ((-289, -110, -64.8), (-213, -215, -41.1), (-113, -267, -18.2), (7, -275, 7.6), (127, -241, 28.3))
MINI_CARD_SCALE = 0.5  # compared to the card screen

# Menus outside battle, measured on Korean 1920x1080 screenshots. x of the icons relative to the middle; the bar is the
# same on every screen.
MENU_ICON_X = {"terminal": -1005, "formation": -669, "enhance": -336, "summon": 8, "shop": 336, "friend": 667,
               "my_room": 1003}
# y of the first four entries of the Formation and Enhance lists; the others need scrolling
FORMATION_CARD_Y = {"party_setup": 345, "support_setup": 645, "spirit_origin_list": 945, "second_archive": 1245}
ENHANCE_CARD_Y = {"servant_level": 345, "servant_skill": 645, "ce_enhance": 945, "servant_ascension": 1245}
PARTY_COUNT = 15  # dots on the party screen


class Locations:
    def __init__(self, geo: Geometry, server: str = "Kr") -> None:
        self.geo = geo
        self.server = server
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

    def skill_frame(self, servant: int, skill: int) -> Region:
        """The whole icon with its frame, and a little more on each side."""
        p = self.skill(servant, skill)
        return Region(p.x - 73, p.y - 72, 146, 146)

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

    # Numbers for `battle_ocr`, which expects exactly these sizes. Not in FGA; measured on Korean 1920x1080 screenshots.
    # Each is placed next to something FGA locates on wide screens too. What differs there comes from FGA's only wide
    # Korean picture (1544x720, `docs/reference-images/Kr/battle`).
    def _status(self, slot: int, x: float, y: float, w: float, h: float) -> Region:
        p = self.skill(slot, 0)
        return Region(p.x + x - (8 if self.wide else 0), p.y + y - (2.5 if self.wide else 0), w, h)

    def ally_hp(self, slot: int) -> Region:
        """Six digits, right-aligned."""
        return self._status(slot, 263.6, 82.7, 180, 52)

    def ally_np(self, slot: int) -> Region:
        """Three digits and the "%", right-aligned."""
        return self._status(slot, 308.3, 154.7, 126, 44)

    def enemy_hp(self, slot: int) -> Region:
        """Eight digits, right-aligned over the end of the HP bar."""
        return self._enemy_region(slot, 204.8, 78.6, 242, 57.2)

    @property
    def star_total(self) -> Region:
        """The number in brackets above "TOTAL", centred."""
        p = self.attack
        return Region(p.x - (139.7 if self.wide else 169.7), p.y + (107.1 if self.wide else 157.1), 74.7, 35.2)

    @property
    def wave_counter(self) -> Region:
        """The "1/3" next to "BATTLE", centred on the slash."""
        r = self.stage_count
        return Region(r.x + (1.1 if self.wide else 8.1), 22.5, 102.4, 52.8)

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

    # -- cards over the Attack button ----------------------------------------------------------
    def mini_card(self, idx: int) -> tuple[Point, float]:
        """(middle, angle in degrees). They sway by about 5 units. Not checked on a wide screen."""
        x, y, angle = MINI_CARDS[idx]
        p = self.attack
        return Point(p.x + x, p.y + y), angle

    @property
    def attack_face(self) -> Region:
        """An even part of the Attack button above its text."""
        p = self.attack
        return Region(p.x - 100, p.y - 104, 147, 67)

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

    @property
    def withdraw_yes(self) -> Point:
        """In the dialog that asks whether to withdraw; from FGA, like the next one."""
        return self._pc(485, 720)

    @property
    def withdraw_close(self) -> Point:
        """In the message that comes after it."""
        return self._pc(-10, 1140)

    # -- quest list, AP, party -----------------------------------------------------------------
    @property
    def menu(self) -> Region:
        w = 600 if self.wide else 460
        return self._rr(-w, 1200, w, 240)

    @property
    def top_quest(self) -> Point:
        return self._pr(-460 if self.wide else -270, 440)

    def terminal_list(self, y: float) -> Point:
        """In the list of banners on the Terminal."""
        return Point(self.top_quest.x, y)

    @property
    def inventory_full(self) -> Region:
        return self._rc(-280, 860, 560, 190)

    @property
    def stamina(self) -> Region:
        """Holds the Saint Quartz icon while the AP list is scrolled to the top."""
        return self._rc(-680, 200, 300, 300)

    @property
    def stamina_list(self) -> Region:
        return self._rc(-680, 200, 300, 950)

    def stamina_scroll(self, bottom: bool) -> Point:
        return self._pc(750, 1040 if bottom else 300)

    def apple(self, kind: str) -> Point:
        """Item icon, with the list scrolled to the top (gold, silver) or to the bottom (cobalt, bronze)."""
        return self._pc(-534, {"gold": 650, "silver": 945, "cobalt": 704, "bronze": 1000}[kind])

    @property
    def stamina_ok(self) -> Point:
        return self._pc(370, 1120)

    @property
    def party_dots(self) -> Region:
        return self._rc(-370, 62, 740, 72)

    @property
    def start_quest(self) -> Point:
        b = self.geo.bottom
        return self._pr(-350, b - 160) if self.wide else self._pr(-160, b - 90)

    @property
    def start_quest_search(self) -> Region:
        return self._rr(-900, 1140, 900, 300)

    # The servant cards are not in FGA; measured on Korean screenshots of 1920x1080 and 2340x1080.
    def _party_card(self, slot: int, x: float, y: float, w: float, h: float) -> Region:
        return self._rc((-1200, -800, -400, 29, 430, 829)[slot] + x, y - (49 if self.wide else 0), w, h)

    @property
    def party_mystic_code(self) -> Region:
        """Portrait at the bottom left of the party screen."""
        return Region(211, 1228, 140, 140) if self.wide else Region(40, 1288, 140, 140)

    def party_status_icon(self, slot: int) -> Region:
        """Icon of the blinking bar above the craft essence: yellow = skills and NP, cyan = append skills."""
        return self._party_card(slot, 4, 814, 50, 54)

    def party_status_text(self, slot: int) -> Region:
        return self._party_card(slot, 55, 814, 312, 54)

    def party_support_ribbon(self, slot: int) -> Region:
        return self._party_card(slot, 147, 367, 220, 49)

    @property
    def back(self) -> Point:
        """The Back button at the top left of the support and party screens."""
        return Point(184 + self._header_x, 87)

    # -- support screen ------------------------------------------------------------------------
    @property
    def _header_x(self) -> float:
        return 171 if self.wide else 0

    @property
    def _support_x(self) -> float:
        """Left edge of the support rows, which are centred between the wide-screen margins."""
        return 305 + round((self.geo.right - 575 - 2321) / 2) if self.wide else 94

    @property
    def support_screen(self) -> Region:
        return Region(self._header_x, 0, 200, 400)

    @property
    def support_extra(self) -> Region:
        """The Extra class tab; it is covered or dimmed while a dialog is open."""
        return Region(1200 + self._header_x, 200, 130, 130)

    def support_class(self, name: str, recommended: bool = False) -> Point:
        """A class tab. `recommended`: the bar starts with the extra tab of story quests, see
        `vision.has_recommended_support_tab`. The bar is not longer then; eleven smaller tabs share the same space.
        """
        if recommended:  # not in FGA; measured on a Korean story quest, registered to a 1920x1080 screenshot
            x = 180 + 121.5 * STORY_TABS.index(name)
        else:  # there is no "recommended" tab here, and "all" also shows everyone
            x = {"recommended": 184, "all": 184, "saber": 320, "archer": 454, "lancer": 588, "rider": 724,
                 "caster": 858, "assassin": 994, "berserker": 1130, "extra": 1264, "mix": 1402}[name]
        return Point(x + self._header_x, 256)

    def support_all_search(self, recommended: bool = False) -> Region:
        """Around the icon of the "all" tab. Its two possible places do not overlap."""
        p = self.support_class("all", recommended)
        return Region(p.x - 45, p.y - 45, 90, 90)

    @property
    def first_support(self) -> Point:
        return self._pc(0, 500)

    @property
    def support_list(self) -> Region:
        """The rows without their right end, where the "Confirm Support Setup" buttons are."""
        return Region(self._support_x - 24, 332, 2030, 1091)

    @property
    def support_setup_button(self) -> Region:
        return Region(self._support_x + 2006, 0, 370, 1440)

    # One support, by the height of its "Confirm Support Setup" button; measured on a Korean support list
    def support_row(self, button_y: float) -> Region:
        return Region(self._support_x, button_y - 33, 2030, 354)

    def support_ce(self, button_y: float) -> Region:
        """The strip with the craft essence under the portrait, without the star at its right end."""
        return Region(self._support_x + 26, button_y + 232, 240, 78)

    def support_ce_star(self, button_y: float) -> Region:
        return Region(self._support_x + 250, button_y + 254, 80, 68)

    @property
    def support_guest(self) -> Region:
        return Region(self._support_x + 2140, 332, 120, 1091)

    @property
    def support_not_found(self) -> Region:
        return self._rc(-180, 810, 360, 166)

    @property
    def support_list_top(self) -> Point:
        """The upper end of the scroll bar."""
        return Point(self.geo.right - (218 if self.wide else 80), 360)

    @property
    def support_swipe(self) -> tuple[Point, Point]:
        """Moves the list by about one and a third rows, so no row is skipped."""
        return Point(self._support_x - 59, 1190), Point(self._support_x - 89, 660)

    @property
    def support_refresh_icon(self) -> Region:
        return Region(1770 + self._header_x, 195, 175, 165)

    @property
    def support_refresh(self) -> Point:
        return Point(1865 + self._header_x, 260)

    @property
    def support_refresh_yes(self) -> Point:
        return self._pc(200, 1110)

    # -- after the battle ----------------------------------------------------------------------
    @property
    def result_next(self) -> Point:
        return self._pc(320, 1350)

    @property
    def middle(self) -> Point:
        return self._pc(0, 720)

    @property
    def master_level_up(self) -> Region:
        return self._rc(710, 160, 250, 270)

    @property
    def quest_reward(self) -> Region:
        return self._rc(350, 140, 370, 250)

    @property
    def drops_next(self) -> Region:
        return self._rc(800, 1220, 280, 130)

    @property
    def rank_up(self) -> Region:
        return self._rc(270, 730, 220, 340)

    @property
    def ce_reward(self) -> Region:
        return self._rc(-230, 1216, 33, 28)

    @property
    def ce_details(self) -> Region:
        return Region(193 if self.wide else 0, 512, 135, 115)

    @property
    def ce_details_close(self) -> Point:
        return Point(265 if self.wide else 80, 60)

    @property
    def friend_request(self) -> Region:
        return self._rc(600, 150, 100, 94)

    @property
    def friend_request_reject(self) -> Point:
        return self._pc(-680, 1200)

    @property
    def repeat(self) -> Region:
        return self._rc(120, 1000, 800, 300)

    def repeat_close(self, repeat: Point) -> Point:
        """The Close button is on the same line as the Repeat button."""
        return self._pc(-394, repeat.y)

    @property
    def interlude_close(self) -> Region:
        return self._rc(-515, 1080, 230, 90)

    @property
    def notice_close(self) -> Region:
        """The only button of a notice over the Terminal, e.g. for a login bonus. Measured on the Korean server."""
        return self._rc(-270, 1050, 540, 190)

    @property
    def news_close(self) -> Region:
        """The black X of the news, which open by themselves once a day. Measured on the Korean server."""
        return self._rr(-520, 0, 500, 200)

    @property
    def help_close(self) -> Region:
        """The X of an explanation, which most screens show the first time they are opened."""
        return self._rr(-400, 20, 390, 95)

    @property
    def start_question(self) -> Region:
        """Where the game asks whether to start a quest whose party is only chosen right before its battle. What it says about
        that is above, so the question can be higher or lower. Measured on the Korean server, like its button."""
        return self._rc(-460, 600, 920, 320)

    @property
    def start_yes(self) -> Region:
        return self._rc(130, 1050, 540, 160)

    @property
    def touch_screen(self) -> Region:
        """Where the game asks for a tap anywhere: on its title, and when a servant got something new in the story."""
        return self._rc(-200, 1270, 640, 150)

    # -- loading -------------------------------------------------------------------------------
    @property
    def loading_tips(self) -> Region:
        return self._rc(-200, 300, 416, 172)

    # -- story ---------------------------------------------------------------------------------
    @property
    def story_skip_search(self) -> Region:
        return self._rc(960, 20, 300, 120)

    @property
    def story_skip(self) -> Point:
        return self._pc(1080, 80)

    @property
    def story_skip_yes(self) -> Point:
        return self._pc(320, 1100)

    @property
    def dialogue(self) -> Point:
        return self._pc(0, 1200)

    @property
    def dialogue_choices(self) -> tuple[Point, ...]:
        """Heights where answer buttons may be; not in FGA. A miss only advances the text."""
        return tuple(self._pc(0, y) for y in (440, 540, 650))

    # -- menus outside battle ------------------------------------------------------------------
    # Not in FGA unless noted. Measured on Korean 16:9 screenshots; "wide" values on English ones where they exist.
    @property
    def menu_button(self) -> Point:
        """MENU at the bottom right. It opens the icon bar and is replaced by CLOSE while the bar is open."""
        return self._pr(-360 if self.wide else -191, 1303)

    @property
    def back_button(self) -> Point:
        """Close / Back at the top left of every menu screen."""
        return self.back

    def menu_icon(self, name: str) -> Point:
        """An icon of the bar that MENU opens. Not checked on a wide screen."""
        return self._pc(MENU_ICON_X[name], 1187)

    def _menu_row(self, y: float) -> Point:
        return self._pr(-851 if self.wide else -661, y)

    def formation_card(self, name: str) -> Point:
        return self._menu_row(FORMATION_CARD_Y[name])

    def enhance_card(self, name: str) -> Point:
        return self._menu_row(ENHANCE_CARD_Y[name])

    # Party Setup, and the party screen before a quest, which has the same layout.
    def party_slot(self, slot: int) -> Point:
        """Portrait of a servant."""
        return self._party_card(slot, 4, 490, 372, 240).center

    def ce_slot(self, slot: int) -> Point:
        return self._party_card(slot, 4, 880, 372, 150).center

    def party_dot(self, idx: int) -> Point:
        """Dot that switches to a party; from FGA. The eighth of the fifteen is in the middle."""
        return self._pc(50 * (idx - PARTY_COUNT // 2), 100)

    @property
    def party_left_arrow(self) -> Point:
        return self._pc(-1224, 720)

    @property
    def party_right_arrow(self) -> Point:
        return self._pc(1227, 720)

    def _party_tool(self, x: float) -> Point:
        """A button of the row at the bottom left. The wide-screen place is a guess from the Start Quest button."""
        return Point(x + self._header_x, 1287 if self.wide else 1357)

    @property
    def master_equip_button(self) -> Point:
        return self._party_tool(200)

    @property
    def smart_sort_button(self) -> Point:
        """Auto Formation, which fills the party by itself."""
        return self._party_tool(596)

    @property
    def party_clear_button(self) -> Point:
        """Edit Party, the red button that leads to clearing the party."""
        return self._party_tool(749)

    @property
    def party_confirm_button(self) -> Point:
        """OK of Party Setup. Before a quest the same place holds Start Quest, which spends AP!"""
        return self.start_quest

    # Master Equipment; tried on a Korean account with three Mystic Codes
    def mystic_code_swipe(self, forward: bool) -> tuple[Point, Point]:
        """Swipe over the description, to the next or the previous Mystic Code. That equips it at once."""
        right, left = self._pc(800, 600), self._pc(170, 600)
        return (right, left) if forward else (left, right)

    # Servant enhancement; the buttons are from FGA and agree with the screenshots
    @property
    def enhance_target_slot(self) -> Point:
        return self._pc(-888, 800)

    @property
    def enhance_material_select(self) -> Point:
        """First material slot. It opens the list for picking cards by hand."""
        return self._pc(-414, 430 if self.wide else 470)

    @property
    def enhance_auto_select(self) -> Point:
        """Opens the dialog that picks the recommended embers."""
        return self._pc(898, 300 if self.wide else 340)

    @property
    def enhance_ok_button(self) -> Point:
        """Execute / OK of that dialog."""
        return self._pc(400, 1262)

    @property
    def enhance_execute_button(self) -> Point:
        """The Enhance button."""
        return self._pr(-396, 1284) if self.wide else self._pr(-281, 1343)

    @property
    def enhance_confirm_modal_ok(self) -> Point:
        return self._pc(406, 1175)

    @property
    def enhance_skip(self) -> Point:
        """Speeds up the level-up animation; nothing reacts here on the enhancement screen."""
        return self._pc(0, 1400)

    # Summons. Banners of every currency have their buttons at almost the same height, so check `vision.fp_summon_screen` or
    # `summons.quartz_screen` before tapping anything here.
    @property
    def summon_prev_banner(self) -> Point:
        return self._pc(-655, 1305)

    @property
    def summon_next_banner(self) -> Point:
        return self._pc(655, 1305)

    @property
    def summon_fp_10_roll(self) -> Point:
        """The 10x button between 1x and 100x, or the free daily one, which stands alone at the same place."""
        return self._pc(0, 1040)

    @property
    def summon_confirm_ok(self) -> Point:
        """In the part of OK that is below the 100x button, in case the dialog has not opened."""
        return self._pc(390, 1150)

    @property
    def summon_cancel(self) -> Point:
        return self._pc(-390, 1150)

    # "Summon again" on the result is left out: see `summons`. The one to the right of it sells what came.
    @property
    def summon_quartz_11_roll(self) -> Point:
        """Eleven for 30 Saint Quartz. To the left of it are one for paid quartz and one for a ticket."""
        return self._pc(477, 1104)

    @property
    def summon_pickup_page(self) -> Point:
        """Which of the servants who are picked up the account has. The wide-screen place is a guess from `back_button`."""
        return Point(200 + self._header_x, 1391)

    @property
    def summon_pickup_close(self) -> Point:
        return self._pc(0, 1143)

    @property
    def summon_skip(self) -> Point:
        """From FGA."""
        return self._pc(1240, 1400)

    @property
    def summon_fp_icon(self) -> Region:
        """Around the Friend Point icon in the price under `summon_fp_10_roll`; from FGA."""
        return self._rc(-305, 1121, 240, 183)

    @property
    def summon_fp_counter(self) -> Region:
        """Friend Point icon at the top. It is dark while the banner takes another currency."""
        return self._rc(250, 45, 80, 80)

    @property
    def summon_ok_face(self) -> tuple[Region, Region]:
        """White parts of the OK button left and right of its text."""
        return self._rc(200, 1130, 60, 40), self._rc(530, 1130, 60, 40)
