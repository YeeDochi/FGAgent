"""Where things are on the screens of the game, in script coordinates, ported from FGA `scripts/locations`. The app has its own."""
from __future__ import annotations

from copy import copy

from .geometry import Geometry, Point, Region

# Tabs of the support screen in a story quest, from the left. Other quests do not have the first one.
STORY_TABS = ("recommended", "all", "saber", "archer", "lancer", "rider", "caster", "assassin", "berserker", "extra",
              "mix")
STORY_TAB_SCALE = 0.9  # size of their icons compared to the usual ten
# The five cards that are fanned out over the Attack button, from the left: middle of the card relative to `attack_button`,
# and its angle in degrees, clockwise. Not in FGA; measured on Korean 1920x1080 screenshots.
MINI_CARDS = ((-289, -110, -64.8), (-213, -215, -41.1), (-113, -267, -18.2), (7, -275, 7.6), (127, -241, 28.3))
MINI_CARD_SCALE = 0.5  # compared to the card screen


class Locations:
    def __init__(self, geo: Geometry, server: str = "Kr") -> None:
        self.geo = geo
        self.server = server
        self.wide = geo.is_wide
        self._card_dy = -42 if (server == "Cn" and self.wide) else 0
        # Centre x of the battle menu button; Vision refines it because the UI is right-aligned per device.
        self.master_x = geo.right - 298
        # How much higher the cards of the party screen are than at 16:9. `party_reader.on_screen` measures it. This one is from
        # 2340x1080.
        self.party_up = 49 if self.wide else 0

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

    # FGA's points, `attack` and `skill`, are there to be tapped. On wide screens they are not on the same part of a button or icon as on 16:9 ones, so
    # what is measured from them needs these two. Measured on Korean screenshots of 2340x1080 and 1544x720.
    @property
    def attack_button(self) -> Point:
        """The part of the button that `attack` taps on a 16:9 screen."""
        p = self.attack
        return Point(p.x + 30, p.y - 10) if self.wide else p

    def skill_place(self, servant: int, skill: int) -> Point:
        """The part of the icon that `skill` taps on a 16:9 screen."""
        p = self.skill(servant, skill)
        return Point(p.x - 8, p.y - 2.5) if self.wide else p

    def skill(self, servant: int, skill: int) -> Point:
        x = (148, 784, 1418)[servant] + 176 * skill
        return Point(x + (108 if self.wide else 0), 1117 if self.wide else 1158)

    def skill_frame(self, servant: int, skill: int) -> Region:
        """The whole icon with its frame, and a little more on each side."""
        p = self.skill_place(servant, skill)
        return Region(p.x - 73, p.y - 72, 146, 146)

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
    # Korean picture (1544x720, `docs/reference-images/Kr/battle`), and reads the same at 2340x1080.
    def _status(self, slot: int, x: float, y: float, w: float, h: float) -> Region:
        p = self.skill_place(slot, 0)
        return Region(p.x + x, p.y + y, w, h)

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

    # -- dialogs opened by a skill --
    @property
    def dialog_close_search(self) -> Region:
        return self._rc(820, 200, 220, 260)

    # -- master / stage ------------------------------------------------------------------------
    @property
    def battle_menu_search(self) -> Region:
        return self._rr(-400, 360, 400, 80)

    @property
    def stage_count(self) -> Region:
        return Region((-571 if self.wide else -638) + self.master_x, 23, 33, 53)

    # -- cards over the Attack button ----------------------------------------------------------
    def mini_card(self, idx: int) -> tuple[Point, float]:
        """(middle, angle in degrees). They sway by about 5 units."""
        x, y, angle = MINI_CARDS[idx]
        p = self.attack_button
        return Point(p.x + x, p.y + y), angle

    @property
    def attack_face(self) -> Region:
        """An even part of the Attack button above its text."""
        p = self.attack_button
        return Region(p.x - 100, p.y - 104, 147, 67)

    # -- attack screen -------------------------------------------------------------------------
    def card_type(self, idx: int) -> Region:
        return self._rc(-1280 + 512 * idx, 1060 + self._card_dy, 512, 200)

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

    # -- quest list, AP, party -----------------------------------------------------------------
    @property
    def menu(self) -> Region:
        w = 600 if self.wide else 460
        return self._rr(-w, 1200, w, 240)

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

    def apple(self, kind: str) -> Point:
        """Item icon, with the list scrolled to the top (gold, silver) or to the bottom (cobalt, bronze)."""
        return self._pc(-534, {"gold": 650, "silver": 945, "cobalt": 704, "bronze": 1000}[kind])

    @property
    def party_dots(self) -> Region:
        return self._rc(-370, 62, 740, 72)

    @property
    def start_quest_search(self) -> Region:
        return self._rr(-900, 1140, 900, 300)

    # The servant cards are not in FGA; measured on Korean screenshots of 1920x1080 and 2340x1080.
    def _party_card(self, slot: int, x: float, y: float, w: float, h: float) -> Region:
        return self._rc((-1200, -800, -400, 29, 430, 829)[slot] + x, y - self.party_up, w, h)

    def with_party_up(self, up: float) -> Locations:
        """The same, with the cards of the party screen this much higher than at 16:9."""
        out = copy(self)
        out.party_up = up
        return out

    def party_status_icon(self, slot: int) -> Region:
        """Icon of the blinking bar above the craft essence: yellow = skills and NP, cyan = append skills."""
        return self._party_card(slot, 4, 814, 50, 54)

    def party_status_text(self, slot: int) -> Region:
        return self._party_card(slot, 55, 814, 312, 54)

    def party_support_ribbon(self, slot: int) -> Region:
        return self._party_card(slot, 147, 367, 220, 49)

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

    # -- after the battle ----------------------------------------------------------------------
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
    def friend_request(self) -> Region:
        return self._rc(600, 150, 100, 94)

    @property
    def repeat(self) -> Region:
        return self._rc(120, 1000, 800, 300)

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
        """The X of an explanation, which most screens show the first time they are opened. Wide ones have it further inside."""
        return self._rr(-460, 20, 450, 95)

    @property
    def start_question(self) -> Region:
        """Where the game asks whether to start a quest whose party is only chosen right before its battle, or one without a
        battle. What it says about that is above, so the question can be higher or lower. Measured on the Korean server, like its
        button."""
        return self._rc(-460, 600, 920, 460)

    @property
    def start_yes(self) -> Region:
        return self._rc(130, 1050, 540, 160)

    @property
    def touch_screen(self) -> Region:
        """Where the game asks for a tap anywhere: on its title, and when a servant got something new in the story."""
        return self._rc(-200, 1270, 640, 150)

    @property
    def touch_words(self) -> Region:
        """The same words, and where they are higher: on the screens for what the player got."""
        return self._rc(-200, 1210, 640, 210)

    # -- loading -------------------------------------------------------------------------------
    @property
    def loading_tips(self) -> Region:
        return self._rc(-200, 300, 416, 172)

    # -- story ---------------------------------------------------------------------------------
    @property
    def story_skip_search(self) -> Region:
        return self._rc(960, 20, 300, 120)

    # -- summons -------------------------------------------------------------------------------
    @property
    def summon_fp_icon(self) -> Region:
        """Around the Friend Point icon in the price of ten summons; from FGA."""
        return self._rc(-305, 1121, 240, 183)

    @property
    def summon_fp_counter(self) -> Region:
        """Friend Point icon at the top. It is dark while the banner takes another currency."""
        return self._rc(250, 45, 80, 80)

    @property
    def summon_ok_face(self) -> tuple[Region, Region]:
        """White parts of the OK button left and right of its text."""
        return self._rc(200, 1130, 60, 40), self._rc(530, 1130, 60, 40)
