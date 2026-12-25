"""Reads the numbers of the battle screen: ally HP and NP, enemy HP, critical stars and the wave counter.

All of them use one font in four sizes: light digits of equal width with a dark outline. The outline is part of the
templates (`assets/battle_digits`), because it is what sets a digit apart from the art and the gauges behind it. Each
number also has a fixed place, so digits are only looked for where the layout puts them. That is fast, and it shows when
one is missing.

Measured on Korean 1920x1080 screenshots. Other servers use other fonts, and there the numbers read as None. As
everywhere in the harness, None means "could not tell" and is never replaced by a guess.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .geometry import Region
from .locations import Locations
from .vision import ASSETS, Frame, locations_for

SLOTS = 3
MAX_NP = 300
MAX_STARS = 99

# Lengths below are in template pixels: those of a 1920x1080 screenshot for ally HP and NP (font size 1).
TEMPLATE_PX = 0.75  # per script unit
CELL_H = 27  # height of the templates
MIDDLE = 16  # height of the middle of the digits below the top of a region, which leaves 3 px to spare
PITCH = 15.2  # from one digit to the next
COMMA = 7.3  # extra gap after every third digit
COMMA_AT = (-11.5, 11.5)  # from the middle of the digit to its right
RIGHT = 16.0  # from the centre of the last digit to the right end of an HP region
PERCENT_RIGHT = 19.0  # the same for the "%" of an NP region
PERCENT = 15.7  # from the last digit to the "%"
BRACKET = 12.9  # from the centre of a one-digit star count to its brackets
WAVE_GAP = 18.5  # from the "/" of the wave counter to the digits
SLACK, SLACK_Y = 2, 3  # how far off a character may be

ENEMY_FONT, STAR_FONT, WAVE_FONT = 1.1, 0.8, 1.2

# On the calibration screenshots, at 720p to 4K, digits score at least 0.74 and lead the next best by 0.04. Places
# without one reach 0.45. For half a digit the art behind a number reaches 0.61 (the armor of Gilgamesh, turn after turn), and
# of 1574 leading digits with one half covered all score at least 0.74.
# Commas score at least 0.9.
PRESENT = 0.7
ABSENT = 0.55
HALF_ABSENT = 0.67
MARGIN = 0.03  # lead over the second best digit
ALLY_HP_DIGITS = 5  # no servant has more

DIGITS = "0123456789"
FILES = {",": "comma", "%": "percent", "/": "slash", "(": "open", ")": "close", "-": "dash"}


@dataclass(frozen=True)
class BattleHud:
    """Everything that was read from one battle screen. Lists are by screen slot, from the left."""

    ally_hp: list[int | None]
    ally_np: list[int | None]
    enemy_hp: list[int | None]
    stars: int | None
    wave: tuple[int, int] | None  # (current, total), 1-based


# -- matching ----------------------------------------------------------------------------------
class _Glyphs:
    """Templates of one width, prepared for masked, normalised cross-correlation. Black pixels are "do not care"."""

    def __init__(self, chars: str, rows: slice, font: str) -> None:
        images = [cv2.imdecode(np.frombuffer((ASSETS / font / f"{FILES.get(c, c)}.png").read_bytes(),
                                             np.uint8), cv2.IMREAD_GRAYSCALE) for c in chars]
        t = np.array([img[rows].ravel() for img in images], np.float32)
        mask = (t > 0).astype(np.float32)
        (self.height, self.width), self.rows = images[0].shape, rows
        self.size = mask.sum(1)
        t = (t - (t.sum(1) / self.size)[:, None]) * mask
        self.kernel = (t / np.linalg.norm(t, axis=1)[:, None]).T
        self.mean = (mask / self.size[:, None]).T

    def scores(self, strip: np.ndarray, x: float, y: float = MIDDLE) -> tuple[np.ndarray, np.ndarray]:
        """(best score, its x) for every template with its centre near `x`, `y`."""
        half, half_y = self.width // 2, self.height // 2
        first, top = max(round(x) - SLACK - half, 0), max(round(y) - SLACK_Y - half_y, 0)
        area = strip[top : round(y) + SLACK_Y + half_y + 1, first : max(round(x) + SLACK + half + 1, 0)]
        if area.shape[0] < self.height or area.shape[1] < self.width:
            return np.zeros(len(self.size)), np.full(len(self.size), x)
        windows = np.lib.stride_tricks.sliding_window_view(area, (self.height, self.width))
        columns = windows.shape[1]
        windows = windows[:, :, self.rows].reshape(-1, len(self.kernel))
        variance = (windows * windows) @ self.mean - (windows @ self.mean) ** 2
        # The floor keeps noise on an even background from looking like a faint character.
        score = (windows @ self.kernel) / np.sqrt(np.maximum(variance, 100) * self.size)
        best = score.argmax(0)
        return score[best, np.arange(score.shape[1])], first + half + best % columns


PARTS = {"whole": slice(None), "upper": slice(0, CELL_H // 2 + 1), "lower": slice(CELL_H // 2, CELL_H)}


@lru_cache(maxsize=None)
def _glyphs(chars: str, part: str = "whole", font: str = "battle_digits") -> _Glyphs:
    return _Glyphs(chars, PARTS[part], font)


def _digit(strip: np.ndarray, x: float) -> tuple[str | None, float]:
    """(digit at `x`, its exact place). "" = there is none, None = could not tell."""
    scores, xs = _glyphs(DIGITS).scores(strip, x)
    second, first = np.argsort(scores)[-2:]
    if scores[first] < ABSENT:
        return "", x
    if scores[first] < PRESENT or scores[first] - scores[second] < MARGIN:
        return None, x
    return DIGITS[first], float(xs[first])


def char_scores(chars: str, strip: np.ndarray, x: float, y: float, font: str) -> np.ndarray:
    """For other screens: how well each character fits near `x`, `y`, up to 1. `font` is a folder of templates in
    `assets`, and `strip` is grey, float32 and as big as they are."""
    return _glyphs(chars, font=font).scores(strip, x, y)[0]


COUNT_PITCH, COUNT_COMMA = 20.25, 11.0
COUNT_PRESENT, COUNT_LEAD, COUNT_ABSENT = 0.80, 0.08, 0.60  # right ones scored 0.90 or more, and where there is none up to 0.5
COUNT_SHIFTS = 0.0, 0.5  # a narrow digit between two pixels scored only 0.79 in the app, and 0.89 half a pixel further
APPLES_LEFT_AT = 1022, -64  # last digit of "165개 보유" in the AP list, from the middle of the apple, in script units


def read_count(gray: np.ndarray, x: float, y: float) -> int | None:
    """For menus: the number like "1,316" in the font of item counts, on a screen 1080 high, whose last digit has its middle at `x`, `y`. 
    None if it is not certain."""
    text = ""
    for place in range(10):
        middle = x - COUNT_PITCH * place - COUNT_COMMA * (place // 3)
        scores = np.zeros(10)
        for shift in COUNT_SHIFTS:
            look = cv2.getRectSubPix(gray, (31, 45), (middle + shift, y)).astype(np.float32)
            scores = np.maximum(scores, char_scores("0123456789", look, 15, 22, "item_digits"))
            second, first = np.argsort(scores)[-2:]
            certain = scores[first] >= COUNT_PRESENT and scores[first] - scores[second] >= COUNT_LEAD
            if certain or scores[first] < COUNT_ABSENT:
                break
        if scores[first] < COUNT_ABSENT:
            break
        if not certain:
            return None
        text = str(first) + text
    return int(text) if text and (text[0] != "0" or text == "0") else None


def read_apples_left(frame: Frame, loc: Locations, kind: str) -> int | None:
    """How many of these apples there are, from the AP list scrolled so that `loc.apple(kind)` shows them.

    None if it is not certain, which is always so on servers that write it in another way than the Korean one."""
    p, (dx, dy) = loc.apple(kind), APPLES_LEFT_AT
    look = frame.crop_full(Region(p.x + dx - 400, p.y + dy - 50, 460, 100))
    if not look.size:
        return None
    size = 0.75 / frame.geo.scale  # to a screen 1080 high
    look = cv2.resize(look, None, fx=size, fy=size, interpolation=cv2.INTER_AREA if size < 1 else cv2.INTER_CUBIC)
    return read_count(look, 300, 37.5)


def _hidden_digit(strip: np.ndarray, x: float) -> bool:
    """Whether half of a digit is visible around `x`; an effect may cover the rest."""
    return any(_glyphs(DIGITS, part).scores(strip, x)[0].max() >= HALF_ABSENT for part in ("upper", "lower"))


def _has(char: str, strip: np.ndarray, x: float, y: float = MIDDLE) -> bool:
    return bool(_glyphs(char).scores(strip, x, y)[0][0] >= PRESENT)


# -- strips ------------------------------------------------------------------------------------
def _strip(img: Frame | np.ndarray, loc: Locations, region: Region, font: float = 1.0) -> np.ndarray:
    """The region in grey, scaled so that its characters are as big as the templates."""
    if isinstance(img, np.ndarray):
        geo = loc.geo
        if img.shape[:2] != (geo.screen_h, geo.screen_w):
            raise ValueError(f"The screenshot is {img.shape[1]}x{img.shape[0]} but the locations are for "
                             f"{geo.screen_w}x{geo.screen_h}")
        area = img[geo.offset_y : geo.offset_y + geo.area_h, geo.offset_x : geo.offset_x + geo.area_w]
        crop = Frame._crop(area, region, geo.scale)
        if crop.ndim == 3 and crop.size:
            crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    else:
        crop = img.crop_full(region)
    if min(crop.shape) < 8:
        return np.zeros((0, 0), np.float32)
    size = round(region.w * TEMPLATE_PX / font), round(region.h * TEMPLATE_PX / font)
    if crop.shape[::-1] != size:
        crop = cv2.resize(crop, size, interpolation=cv2.INTER_AREA if size[0] < crop.shape[1] else cv2.INTER_CUBIC)
    return crop.astype(np.float32)


def _number(strip: np.ndarray, x: float, commas: bool, most: int = 99) -> int | None:
    """The number whose last digit is at `x`, read from right to left.

    Effects can cover a part of it, and then "12,565" must not become a believable "5". So a number only ends where not
    even half a digit is visible further left, and it goes on after three digits if, and only if, there is a comma.
    Stripes in the art behind it can look like half a digit. They don't matter once there are as many digits as can be
    (`most`).
    """
    left = _glyphs(DIGITS).width // 2
    text = ""
    ended = False
    while x >= left:
        digit, x = _digit(strip, x)
        if digit is None or (digit and ended) or (not digit and len(text) < most and _hidden_digit(strip, x)):
            return None
        if digit:
            text = digit + text
        elif not text:
            return None
        else:
            ended = True
        x -= PITCH
        if commas and not ended and len(text) % 3 == 0:
            comma = _has(",", strip, x + PITCH + COMMA_AT[0], MIDDLE + COMMA_AT[1])
            x -= COMMA
            if comma != bool(_digit(strip, x)[0]):
                return None
    # A number never starts with a zero, and one that does not end within the region is not one of ours.
    return int(text) if ended and (text[0] != "0" or text == "0") else None


# -- readers -----------------------------------------------------------------------------------
# `img` is a Frame or a whole BGR screenshot; `loc` belongs to a screen of that size.
def read_ally_hp(img: Frame | np.ndarray, loc: Locations) -> list[int | None]:
    strips = (_strip(img, loc, loc.ally_hp(slot)) for slot in range(SLOTS))
    return [_number(s, s.shape[1] - RIGHT, commas=True, most=ALLY_HP_DIGITS) for s in strips]


def read_ally_np(img: Frame | np.ndarray, loc: Locations) -> list[int | None]:
    """NP in percent, 0 to 300."""
    out = []
    for slot in range(SLOTS):
        strip = _strip(img, loc, loc.ally_np(slot))
        x = strip.shape[1] - PERCENT_RIGHT
        value = _number(strip, x - PERCENT, commas=False) if _has("%", strip, x) else None
        out.append(value if value is not None and value <= MAX_NP else None)
    return out


def read_enemy_hp(img: Frame | np.ndarray, loc: Locations) -> list[int | None]:
    """HP by screen slot. An empty slot and an enemy whose HP is hidden both read as None."""
    strips = (_strip(img, loc, loc.enemy_hp(slot), ENEMY_FONT) for slot in range(SLOTS))
    return [_number(s, s.shape[1] - RIGHT, commas=True) for s in strips]


def read_crit_stars(img: Frame | np.ndarray, loc: Locations) -> int | None:
    """The stars that can be used this turn: the "TOTAL" in brackets.

    The big number to its left is not that. It was 0 on every calibration screenshot, while the critical chances of the
    five cards added up to ten times the number in brackets.
    """
    strip = _strip(img, loc, loc.star_total, STAR_FONT)
    centre = strip.shape[1] / 2
    found = []
    for count in (1, 2):  # the text is centred
        side = BRACKET + (count - 1) * PITCH / 2
        if _has("(", strip, centre - side) and _has(")", strip, centre + side):
            digits = [_digit(strip, centre + (i - (count - 1) / 2) * PITCH)[0] for i in range(count)]
            if all(digits) and (count == 1 or digits[0] != "0"):
                found.append(int("".join(digits)))
    return found[0] if len(found) == 1 and found[0] <= MAX_STARS else None


def read_wave_counter(img: Frame | np.ndarray, loc: Locations) -> tuple[int, int] | None:
    """(current wave, number of waves), 1-based."""
    wave = _read_wave(img, loc)
    if wave is None and loc.master_x == Locations(loc.geo).master_x:
        # The counter moves with the battle menu, and `loc` does not know yet where that is.
        wave = _read_wave(img, locations_for(Frame(img, "Kr") if isinstance(img, np.ndarray) else img))
    return wave


def _read_wave(img: Frame | np.ndarray, loc: Locations) -> tuple[int, int] | None:
    strip = _strip(img, loc, loc.wave_counter, WAVE_FONT)
    slash = strip.shape[1] / 2
    if not _has("/", strip, slash):
        return None
    current, total = (_digit(strip, slash + side)[0] for side in (-WAVE_GAP, WAVE_GAP))
    return (int(current), int(total)) if current and total and 1 <= int(current) <= int(total) else None


def read_battle_hud(img: Frame | np.ndarray, loc: Locations) -> BattleHud:
    return BattleHud(read_ally_hp(img, loc), read_ally_np(img, loc), read_enemy_hp(img, loc), read_crit_stars(img, loc),
                     read_wave_counter(img, loc))
