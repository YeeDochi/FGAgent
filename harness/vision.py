"""Template matching (same method as FGA: grayscale, 720p, TM_CCOEFF_NORMED) and digit reading."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Iterable, Mapping

import cv2
import numpy as np

from .geometry import SCRIPT_TO_IMAGE, Geometry, Point, Region
from .locations import MINI_CARD_SCALE, STORY_TAB_SCALE, Locations

ASSETS = Path(__file__).parent / "assets"
MIN_SIMILARITY = 0.80


def _without_sbit(png: bytes) -> bytes:
    """Drop the "sBIT" note that is malformed in some of FGA's templates. libpng prints a warning for each of them,
    which OpenCV's log level does not stop. The pixels do not depend on it."""
    at = png.find(b"sBIT", 0, png.find(b"IDAT")) - 4  # a chunk is: length, name, data, checksum
    return png if at < 0 else png[:at] + png[at + 12 + int.from_bytes(png[at : at + 4], "big"):]


@lru_cache(maxsize=None)
def load_template(name: str, server: str) -> np.ndarray:
    """Server-specific template, falling back to En exactly like FGA's ImageLoader."""
    path = ASSETS / server / f"{name}.png"
    if not path.exists():
        path = ASSETS / "En" / f"{name}.png"
    img = cv2.imdecode(np.frombuffer(_without_sbit(path.read_bytes()), np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f"Unreadable template: {path}")
    return img


class Frame:
    """One screenshot, addressable in script coordinates."""

    def __init__(self, bgr: np.ndarray, server: str) -> None:
        h, w = bgr.shape[:2]
        self.geo = Geometry(w, h)
        self.server = server
        g = self.geo
        self.bgr = bgr
        self._area = bgr[g.offset_y : g.offset_y + g.area_h, g.offset_x : g.offset_x + g.area_w]
        self.full = cv2.cvtColor(self._area, cv2.COLOR_BGR2GRAY)
        self.gray = self._to_image_space(self.full)

    def _to_image_space(self, img: np.ndarray) -> np.ndarray:
        size = (round(self.geo.right * SCRIPT_TO_IMAGE), round(self.geo.bottom * SCRIPT_TO_IMAGE))
        interp = cv2.INTER_AREA if size[0] <= img.shape[1] else cv2.INTER_CUBIC
        return cv2.resize(img, size, interpolation=interp)

    @cached_property
    def colour(self) -> np.ndarray:
        """`gray` in colour (BGR)."""
        return self._to_image_space(self._area)

    @cached_property
    def hsv(self) -> np.ndarray:
        """`gray` in colour (H 0-179), for gauges whose state is a colour."""
        return cv2.cvtColor(self.colour, cv2.COLOR_BGR2HSV)

    @staticmethod
    def _crop(img: np.ndarray, r: Region, scale: float) -> np.ndarray:
        x0, y0 = round(r.x * scale), round(r.y * scale)
        x1, y1 = x0 + round(r.w * scale), y0 + round(r.h * scale)
        return img[max(y0, 0) : max(y1, 0), max(x0, 0) : max(x1, 0)]

    @property
    def area(self) -> np.ndarray:
        """The game area in colour, at native resolution."""
        return self._area

    def crop(self, r: Region) -> np.ndarray:
        return self._crop(self.gray, r, SCRIPT_TO_IMAGE).copy()

    def crop_colour(self, r: Region) -> np.ndarray:
        return self._crop(self.colour, r, SCRIPT_TO_IMAGE)

    def crop_hsv(self, r: Region) -> np.ndarray:
        return self._crop(self.hsv, r, SCRIPT_TO_IMAGE)

    def crop_full(self, r: Region) -> np.ndarray:
        """Crop at native resolution, for reading small digits."""
        return self._crop(self.full, r, self.geo.scale).copy()

    def crop_bgr(self, r: Region) -> np.ndarray:
        """Like `crop_full`, in colour."""
        return self._crop(self._area, r, self.geo.scale).copy()

    def score(self, template: np.ndarray, r: Region) -> tuple[float, Point]:
        area = self._crop(self.gray, r, SCRIPT_TO_IMAGE)
        th, tw = template.shape[:2]
        if area.shape[0] < th or area.shape[1] < tw:
            return 0.0, r.center
        _, best, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
        if not np.isfinite(best):
            best = 0.0
        center = Point(max(r.x, 0) + (loc[0] + tw / 2) * 2, max(r.y, 0) + (loc[1] + th / 2) * 2)
        return float(best), center

    def find(self, name: str, r: Region, similarity: float = MIN_SIMILARITY) -> Point | None:
        score, center = self.score(load_template(name, self.server), r)
        return center if score >= similarity else None

    def has(self, names: str | Iterable[str], r: Region, similarity: float = MIN_SIMILARITY) -> bool:
        names = (names,) if isinstance(names, str) else names
        return any(self.find(n, r, similarity) is not None for n in names)


def locations_for(frame: Frame) -> Locations:
    loc = Locations(frame.geo, frame.server)
    menu = frame.find("battle_menu", loc.battle_menu_search)
    if menu is not None:
        loc.master_x = menu.x
    return loc


# -- skills ------------------------------------------------------------------------------------
# On 190 icons of Korean 1920x1080 battles the score was at least 0.64, on 26 empty places at most 0.31, and elsewhere on the
# battle screen at most 0.48.
MIN_SKILL_FRAME = 0.55
FRAME_WIDTH = 6  # px of the samples
# The inside of an icon is half as bright on cooldown. Its brightest parts were at most 124 then, and at least 168 when ready.
MIN_READY_BRIGHT = 145


@lru_cache(maxsize=None)
def _skill_frames() -> tuple[list[np.ndarray], np.ndarray]:
    """The frame of a skill icon as usual and while it lights up, and which pixels belong to it."""
    samples = [cv2.imdecode(np.frombuffer((ASSETS / "skills" / f"{name}.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
               .astype(np.float32) for name in ("frame", "frame_lit")]
    mask = np.ones_like(samples[0])
    mask[FRAME_WIDTH:-FRAME_WIDTH, FRAME_WIDTH:-FRAME_WIDTH] = 0
    return samples, mask


def skill_look(frame: Frame, loc: Locations, servant: int, skill: int) -> str | None:
    """'ready' or 'cooldown'. None if there is no icon: the game shows none for a skill that is not unlocked, and a tap there
    opens the servant's status instead."""
    area = frame.crop(loc.skill_frame(servant, skill)).astype(np.float32)
    samples, mask = _skill_frames()
    if area.shape[0] < mask.shape[0] or area.shape[1] < mask.shape[1]:
        return None
    scores = [np.nan_to_num(cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED, mask=mask), posinf=0, neginf=0)
              for sample in samples]
    best = max(scores, key=np.max)
    if best.max() < MIN_SKILL_FRAME:
        return None
    y, x = np.unravel_index(best.argmax(), best.shape)
    h, w = mask.shape
    # Without the lower third, where the number of turns is written
    inside = area[y + FRAME_WIDTH + 1 : y + h * 3 // 5, x + FRAME_WIDTH + 1 : x + w - FRAME_WIDTH - 1]
    return "ready" if np.quantile(inside, 0.98) >= MIN_READY_BRIGHT else "cooldown"


# -- dialogs -----------------------------------------------------------------------------------
def dialog_kind(frame: Frame, loc: Locations) -> str | None:
    """'portraits' (allies or NP cards), 'buttons' (text options) or None.

    The Attack button can stay visible behind these dialogs, so it does not prove that a skill has finished.
    """
    close = frame.find("dialog_close", loc.dialog_close_search)
    if close is None:
        return None
    return "portraits" if close.y < 331 else "buttons"  # the close button sits at y=302 or y=360


# -- enemy gauges ------------------------------------------------------------------------------
MAX_PIPS = 6
MAX_BREAKS = 4


@dataclass(frozen=True)
class EnemyGauge:
    """What one enemy slot shows. None means "could not tell" and must not be read as zero."""

    present: bool = False
    targeted: bool = False
    breaks: int | None = None
    charge: int | None = None
    charge_max: int | None = None


def _is_purple(h):
    return (h >= 122) & (h <= 160)


def _is_red(h):
    return (h >= 165) | (h <= 6)


def _bar_colour(frame: Frame, r: Region) -> str | None:
    h, s, v = np.median(frame.crop_hsv(r).reshape(-1, 3), axis=0)
    if s < 150 or v < 110:
        return None
    # The bar has a dark frame; without this check, a red or purple background would look like an enemy.
    for y in (68, 100):
        edge = np.median(frame.crop_hsv(Region(r.x, y, r.w, 12))[..., 2], axis=1)
        if edge.min() > 0.5 * v:
            return None
    return "purple" if _is_purple(h) else "red" if _is_red(h) else None


def _count_breaks(frame: Frame, r: Region) -> int | None:
    """Count lit diamonds. They must start at the left and be evenly spaced; dark ones are already broken."""
    h, s, v = cv2.split(frame.crop_hsv(r))
    lit = ((_is_purple(h) | _is_red(h)) & (s > 140) & (v > 80)).astype(np.uint8)
    n, _, stats, centres = cv2.connectedComponentsWithStats(lit, connectivity=4)
    xs = []
    for i in range(1, n):
        _, _, w, h_, area = stats[i]
        if area < 15:
            continue
        diamond = 8 <= w <= 18 and 8 <= h_ <= 17 and 0.35 <= area / (w * h_) <= 0.8
        if not diamond or abs(centres[i][1] - 9) > 3:
            return None  # something covers the row; a wrong count is worse than none
        xs.append(centres[i][0])
    xs.sort()
    if not xs or len(xs) > MAX_BREAKS or abs(xs[0] - 10.5) > 3:
        return None
    gaps = np.diff(xs)
    if len(gaps) and (gaps.max() - gaps.min() > 3 or gaps.max() > 26):
        return None
    return len(xs)


def _pip_state(frame: Frame, r: Region) -> str | None:
    """'empty' (grey), 'filled' (yellow/orange), 'full' (red, the whole gauge is charged) or None."""
    # Every arrow has a black outline: to its right, above and below. Grey scenery does not.
    right = frame.crop_hsv(Region(r.x + 17, r.y + 6, 10, 4))[..., 2].min(axis=1)
    above = frame.crop_hsv(Region(r.x + 2, r.y - 12, 8, 8))[..., 2].min(axis=0)
    below = frame.crop_hsv(Region(r.x + 2, r.y + 18, 8, 8))[..., 2].min(axis=0)
    if max(right.max(), above.max(), below.max()) > 60:
        return None
    h, s, v = np.median(frame.crop_hsv(r).reshape(-1, 3), axis=0)
    if s < 70:
        return "empty" if 70 <= v <= 135 else None
    if s < 110 or v < 150:
        return None
    return "filled" if 8 <= h <= 38 else "full" if _is_red(h) else None


def _read_charge(frame: Frame, loc: Locations, slot: int) -> tuple[int | None, int | None]:
    pips = []
    for i in range(MAX_PIPS):
        pip = _pip_state(frame, loc.enemy_charge_pip(slot, i))
        if pip is None:
            break
        pips.append(pip)
    if len(pips) < 2:
        return None, None  # a single match may be background
    if set(pips) == {"full"}:
        return len(pips), len(pips)
    filled = pips.count("filled")
    if pips != ["filled"] * filled + ["empty"] * (len(pips) - filled):
        return None, None
    return filled, len(pips)


def _is_targeted(frame: Frame, r: Region) -> bool:
    """The class icon of the current target has a bright blue outline."""
    c = r.center
    cx, cy, radius = c.x * SCRIPT_TO_IMAGE, c.y * SCRIPT_TO_IMAGE, 40
    ring = [
        frame.hsv[round(cy + sy * radius * (1 - u)), round(cx + sx * radius * u)]
        for u in np.linspace(0.15, 0.85, 9)
        for sx in (-1, 1)
        for sy in (-1, 1)
    ]
    h, s, v = np.array(ring).T
    return bool(np.mean((h > 92) & (h < 115) & (s > 120) & (v > 170)) > 0.4)


def read_enemy_gauge(frame: Frame, loc: Locations, slot: int) -> EnemyGauge:
    bar = _bar_colour(frame, loc.enemy_hp_bar(slot))
    charge, charge_max = _read_charge(frame, loc, slot)
    breaks = None
    if bar is not None:
        diamonds = _count_breaks(frame, loc.enemy_breaks(slot))
        # The bar is purple while breaks remain and red on the last bar, so both signs have to agree.
        if bar == "purple":
            breaks = diamonds
        elif diamonds is None:
            breaks = 0
    return EnemyGauge(
        bar is not None or charge is not None, _is_targeted(frame, loc.enemy_icon(slot)), breaks, charge, charge_max
    )


# -- cards over the Attack button --------------------------------------------------------------
# A small card looks like the one on the card screen, but turned and half as big. `mini_card` undoes that, so what is
# known about the card screen holds here too. All sizes below are in its pixels: 256 per card, in image space.
MINI_TOP = 690  # script height on the card screen of the first row of the picture
MINI_SIZE = (256, 280)
MINI_MIDDLE = (256, 1013)  # the point of a card on the card screen that `Locations.mini_card` locates
MINI_LETTER = (slice(222, 262), slice(74, 126))  # around the first letter of "Buster", "Arts" or "Quick"
# On 19 screenshots the right colour covers at least 0.12 of that area, and any other at most a third as much.
MINI_MIN_SHARE = 0.08
MINI_MAX_OTHER = 0.5
MINI_FACE = (slice(10, 200), slice(40, 200))  # without the faces of the neighbours
MINI_SUPPORT = (slice(56, 108), slice(130, 216))
MINI_SUPPORT_SIMILARITY = 0.70  # cards with the ribbon score at least 0.87, others at most 0.49


def mini_card(frame: Frame, loc: Locations, idx: int) -> np.ndarray:
    """A card of the fan in BGR, upright and as big as on the card screen. Parts of its neighbours are visible too."""
    middle, angle = loc.mini_card(idx)
    turn = np.radians(angle)
    m = MINI_CARD_SCALE * np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
    # Pixel of the picture -> script position on the card screen -> script position in the fan -> screenshot
    start = np.array(middle) + m @ (np.array([0, MINI_TOP]) - MINI_MIDDLE)
    matrix = np.column_stack([m / SCRIPT_TO_IMAGE, start]) * loc.geo.scale
    return cv2.warpAffine(frame.area, matrix, MINI_SIZE, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def _cards_dealt(frame: Frame, loc: Locations) -> bool:
    """The Attack button is dimmed while the cards still fly to their places, and covered on other screens."""
    crop = frame.crop_bgr(loc.attack_face)
    if crop.size == 0:
        return False
    h, s, v = np.median(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV).reshape(-1, 3), axis=0)
    return bool(85 <= h <= 100 and s >= 200 and v >= 225)


def _mini_card_colour(card: np.ndarray) -> str | None:
    """"B", "A" or "Q", from the colours of the emblem behind the first letter."""
    h, s, v = cv2.split(cv2.cvtColor(card[MINI_LETTER], cv2.COLOR_BGR2HSV))
    vivid = (s > 150) & (v > 90)
    share = {"B": float((vivid & ((h >= 172) | (h <= 13))).mean()),
             "A": float((vivid & (h >= 96) & (h <= 122)).mean()),
             "Q": float((vivid & (h >= 36) & (h <= 72)).mean())}
    _, second, first = sorted(share, key=share.get)
    clear = share[first] >= MINI_MIN_SHARE and share[second] <= MINI_MAX_OTHER * share[first]
    return first if clear else None


def read_mini_hand_colors(img: Frame | np.ndarray, loc: Locations) -> list[str] | None:
    """The five cards over the Attack button of the battle screen as "B", "A" or "Q", from the left.

    None if any of them is unclear, e.g. while they are being dealt. `img` is a Frame or a whole BGR screenshot.
    """
    frame = img if isinstance(img, Frame) else Frame(img, "Kr")
    if not _cards_dealt(frame, loc):
        return None
    colours = [_mini_card_colour(mini_card(frame, loc, i)) for i in range(5)]
    return None if None in colours else colours


def mini_card_owner(frame: Frame, loc: Locations, idx: int, faces: Mapping[int, np.ndarray], support: int | None,
                    similarity: float, lead: float = 0.1) -> int | None:
    """Whose card it is: a key of `faces`, or `support` for a card with the ribbon.

    None if no face is similar enough, or if two of them are about equally similar.
    """
    card = cv2.cvtColor(mini_card(frame, loc, idx), cv2.COLOR_BGR2GRAY)

    def score(part: tuple[slice, slice], template: np.ndarray) -> float:
        best = cv2.minMaxLoc(cv2.matchTemplate(card[part], template, cv2.TM_CCOEFF_NORMED))[1]
        return best if np.isfinite(best) else 0.0

    # Only the first half of the ribbon is looked for, because the next card covers the rest.
    if support is not None and score(MINI_SUPPORT, load_template("support_mini", frame.server)) >= MINI_SUPPORT_SIMILARITY:
        return support
    scores = {key: score(MINI_FACE, face) for key, face in faces.items()}
    # Without the ribbon it is not the support's, unless nobody else looks like that: an effect may hide the ribbon.
    borrowed = scores.pop(support, 0.0)
    best = max(scores, key=scores.get, default=None)
    top, second = sorted([0.0, 0.0, *scores.values()], reverse=True)[:2]
    if borrowed >= similarity and borrowed - top >= lead:
        return support
    return best if top >= similarity and top - second >= lead else None


# FGA's Korean sample is 5% larger than the button on a 1920x1080 screen of December 2026, where it scores 0.62. After a scene
# that comes before the party is chosen, the button only starts the battle and says so: the others score 0.43 there.
START_QUEST = {"Kr": ("start_quest", "start_quest_small", "start_battle")}


START_QUESTION = ("start_question", "start_scene_question")  # the second one if the quest has no battle
# What is behind the window shines through it. Over a bright servant the words have 0.75, and other screens reach 0.22.
MIN_START_QUESTION = 0.5

ONLY_KOREAN = {"notice", "news", "help", "start_question", "touch"}  # there are no samples of the others


# -- screens outside battle --------------------------------------------------------------------
def screen_name(frame: Frame, loc: Locations) -> str | None:
    """Which known screen this is, or None. Popups come before the screens that stay visible behind them."""
    screens = (
        ("help", "help_close", loc.help_close, 0.85),  # the marks of the others can be seen next to it. They reach 0.43
        ("battle", "battle", loc.screen_check, MIN_SIMILARITY),
        ("defeated", "withdraw", loc.withdraw, MIN_SIMILARITY),
        ("retry", "retry", loc.retry, MIN_SIMILARITY),
        ("stamina", "stamina", loc.stamina, MIN_SIMILARITY),
        ("inventory_full", "inven_full", loc.inventory_full, MIN_SIMILARITY),
        ("repeat", "repeat", loc.repeat, MIN_SIMILARITY),
        ("friend_request", "support_extra", loc.friend_request, MIN_SIMILARITY),
        ("results", "result", loc.result, MIN_SIMILARITY),
        ("results", "master_exp", loc.master_exp, MIN_SIMILARITY),
        ("results", "bond", loc.bond, MIN_SIMILARITY),
        ("results", "master_lvl_up", loc.master_level_up, MIN_SIMILARITY),
        ("results", "questreward", loc.quest_reward, MIN_SIMILARITY),
        ("drops", "mat_rewards", loc.drops_next, MIN_SIMILARITY),
        ("rank_up", "rank_up", loc.rank_up, MIN_SIMILARITY),
        ("support", "support_screen", loc.support_screen, 0.85),  # other screens reach 0.80
        ("interlude", "close", loc.interlude_close, MIN_SIMILARITY),
        ("notice", "notice_close", loc.notice_close, MIN_SIMILARITY),
        ("news", "news_close", loc.news_close, 0.85),  # other screens reach 0.66
        ("start_question", START_QUESTION, loc.start_question, MIN_START_QUESTION),
        ("touch", "touch_screen", loc.touch_screen, 0.70),  # what is there reaches 0.87, other screens 0.50
        ("menu", "menu", loc.menu, MIN_SIMILARITY),
        ("party", START_QUEST.get(frame.server, "start_quest"), loc.start_quest_search, MIN_SIMILARITY),
        ("story", "storyskip", loc.story_skip_search, 0.70),
    )
    known = next((name for name, template, region, least in screens
                  if (name not in ONLY_KOREAN or frame.server == "Kr") and frame.has(template, region, least)), None)
    return "touch" if known is None and frame.server == "Kr" and asks_for_tap(frame, loc) else known


def asks_for_tap(frame: Frame, loc: Locations) -> bool:
    """Like "touch" above, but over a picture that can be as bright as the words, which have a blue light around them. So only
    red counts, and how much brighter it is than what is around it. The words reach 0.68, 2,330 other screens 0.35.
    Where there is almost nothing, the little that is there can have any shape: the words have 0.24 or more of their
    contrast, an empty screen up to 0.01."""
    area = _relief(frame.crop_colour(loc.touch_words)[..., 2])
    words = _relief(load_template("touch_screen", frame.server))
    if any(a < b for a, b in zip(area.shape, words.shape)):
        return False
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, words, cv2.TM_CCOEFF_NORMED))
    seen = area[y : y + words.shape[0], x : x + words.shape[1]]
    return score >= 0.5 and float(seen.std()) >= 0.1 * float(words.std())


def _relief(gray: np.ndarray) -> np.ndarray:
    gray = gray.astype(np.float32)
    return np.clip(gray - cv2.blur(gray, (15, 15), borderType=cv2.BORDER_REPLICATE), -60, 60)


def is_loading(frame: Frame, loc: Locations) -> bool:
    """Whether to wait for what comes next: the "TIPS" screen, which scores 1.00 and others up to 0.26, or an almost
    black one like "BATTLE 1/3" before a battle. 97% of that one is black, of 730 others at most 71%."""
    return frame.has("loading_tips", loc.loading_tips) or float((frame.gray < 24).mean()) > 0.9


def _tab_score(frame: Frame, name: str, r: Region, recommended: bool) -> float:
    """How well the icon of a support class tab matches, at the size it has on this kind of bar."""
    icon = load_template(name, frame.server)
    if recommended:
        icon = cv2.resize(icon, None, fx=STORY_TAB_SCALE, fy=STORY_TAB_SCALE, interpolation=cv2.INTER_AREA)
    return frame.score(icon, r)[0]


def has_recommended_support_tab(img: Frame | np.ndarray, loc: Locations) -> bool:
    """Whether the class bar of the support screen starts with the extra "recommended" tab of story quests.

    `img` is a Frame or a whole BGR screenshot. The blue arrow at the left end is no sign of that tab, because every bar
    has it. Its Korean label is not looked for either: the "all" icon moves one place to the right on every server.
    """
    frame = img if isinstance(img, Frame) else Frame(img, "Kr")
    usual, moved = (_tab_score(frame, "support_all", loc.support_all_search(r), r) for r in (False, True))
    return moved >= MIN_SIMILARITY and moved > usual


def support_tabs_shown(frame: Frame, loc: Locations) -> bool:
    """Whether the class tabs can be used. The Extra tab is covered while a dialog is open."""
    return any(_tab_score(frame, "support_extra", loc.support_extra, r) >= MIN_SIMILARITY for r in (False, True))


def party_dot(frame: Frame, loc: Locations) -> int | None:
    """Index (0-14) of the selected party on the party screen, from the row of dots above the party name.

    FGA's template for the dot also matches many battle screens in greyscale, so use its colour and position.
    """
    r = loc.party_dots
    h, s, v = cv2.split(frame.crop_hsv(r))
    yellow = ((h >= 18) & (h <= 32) & (s > 150) & (v > 140)).astype(np.uint8)
    n, _, stats, centres = cv2.connectedComponentsWithStats(yellow, connectivity=8)
    blobs = [i for i in range(1, n) if stats[i][4] >= 12]
    if len(blobs) != 1:
        return None
    _, _, w, h_, area = stats[blobs[0]]
    if not (7 <= w <= 16 and 7 <= h_ <= 16 and area >= 0.5 * w * h_):
        return None
    x, y = centres[blobs[0]] / SCRIPT_TO_IMAGE + (r.x - loc.geo.center_x, r.y)
    index = round(x / 50)
    return index + 7 if abs(index) <= 7 and abs(x - 50 * index) <= 12 and abs(y - 100) <= 14 else None


def fp_summon_screen(frame: Frame, loc: Locations) -> str | None:
    """'banner' or 'result' of the Friend Point summon, 'dialog' for its confirmation, or None.

    'banner' and 'result' are never returned for a summon that takes Saint Quartz: they need the lit Friend Point
    counter, and 'banner' also the Friend Point icon in the price. A 'dialog' looks the same for every currency, so it
    only means something right after tapping a button of one of the other two.
    """
    h, s, v = cv2.split(frame.crop_hsv(loc.summon_fp_counter))
    if ((h >= 28) & (h <= 50) & (s > 120) & (v > 150)).mean() >= 0.15:  # 0.28 to 0.34 on screenshots, 0 if dark
        # The template reaches 0.82 to 0.88, and other icons 0.52
        return "banner" if frame.has("friend_summon", loc.summon_fp_icon, 0.70) else "result"
    faces = [np.median(frame.crop_hsv(r).reshape(-1, 3), axis=0) for r in loc.summon_ok_face]
    return "dialog" if all(sat < 40 and val > 190 for _, sat, val in faces) else None


def is_apple(frame: Frame, loc: Locations, kind: str) -> bool:
    """Whether the AP list shows this apple at its usual place. Never true for Saint Quartz."""
    p = loc.apple(kind)
    quartz = frame.find("stamina", loc.stamina_list, 0.70)
    if quartz is not None and abs(quartz.y - p.y) < 150:
        return False
    h, s, v = np.median(frame.crop_hsv(Region(p.x - 50, p.y - 50, 100, 100)).reshape(-1, 3), axis=0)
    if v < 150:
        return False  # greyed out: none left
    return bool({
        "gold": 18 <= h <= 34 and s > 200,
        "silver": s < 60,
        "cobalt": 88 <= h <= 110 and s > 150,
        "bronze": 8 <= h <= 24 and 60 <= s <= 170,
    }[kind])


# -- digits ------------------------------------------------------------------------------------
class DigitReader:
    """Reads numbers by comparing glyphs with samples taught from the user's own screenshots.

    FGA has no HP/NP/crit reader, so nothing ships pre-taught: an untaught font reads as None
    and callers must treat that as "unknown", never as zero.
    """

    SIZE = (16, 24)
    MIN_SCORE = 0.75

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._cache: dict[str, list[tuple[str, np.ndarray]]] = {}

    @classmethod
    def glyphs(cls, crop: np.ndarray) -> list[np.ndarray]:
        if crop.size == 0 or int(crop.max()) - int(crop.min()) < 40:
            return []
        _, binary = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        n, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
        boxes = [tuple(int(v) for v in stats[i]) + (i,) for i in range(1, n)]
        if not boxes:
            return []
        tallest = max(b[3] for b in boxes)
        # Separators such as the comma in "12,800" are much shorter than digits.
        boxes = sorted(b for b in boxes if b[3] >= 0.6 * tallest)
        out = []
        for x, y, w, h, _, i in boxes:
            glyph = (labels[y : y + h, x : x + w] == i).astype(np.uint8) * 255
            # Keep the aspect ratio so that "1" is not stretched into a solid block.
            side = max(w, round(h * cls.SIZE[0] / cls.SIZE[1]))
            pad = side - w
            glyph = cv2.copyMakeBorder(glyph, 0, 0, pad // 2, pad - pad // 2, cv2.BORDER_CONSTANT)
            out.append(cv2.resize(glyph, cls.SIZE, interpolation=cv2.INTER_AREA))
        return out

    def _samples(self, font: str) -> list[tuple[str, np.ndarray]]:
        if font not in self._cache:
            files = sorted((self.root / font).glob("[0-9]_*.png"))
            self._cache[font] = [
                (f.name[0], cv2.imdecode(np.frombuffer(f.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)) for f in files
            ]
        return self._cache[font]

    def teach(self, font: str, crop: np.ndarray, text: str) -> int:
        digits = [c for c in text if c.isdigit()]
        glyphs = self.glyphs(crop)
        if not digits or len(glyphs) != len(digits):
            raise ValueError(f"Found {len(glyphs)} glyphs but '{text}' has {len(digits)} digits; adjust the region")
        folder = self.root / font
        folder.mkdir(parents=True, exist_ok=True)
        for d, g in zip(digits, glyphs):
            n = len(list(folder.glob(f"{d}_*.png")))
            (folder / f"{d}_{n}.png").write_bytes(cv2.imencode(".png", g)[1].tobytes())
        self._cache.pop(font, None)
        return len(digits)

    def read(self, font: str, crop: np.ndarray) -> int | None:
        samples = self._samples(font)
        glyphs = self.glyphs(crop)
        if not samples or not glyphs or len(glyphs) > 8:
            return None
        text = ""
        for g in glyphs:
            score, digit = max(
                (float(cv2.matchTemplate(g, s, cv2.TM_CCOEFF_NORMED)[0, 0]), d) for d, s in samples
            )
            if score < self.MIN_SCORE:
                return None
            text += digit
        return int(text)
