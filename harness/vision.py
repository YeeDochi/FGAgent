"""Template matching (same method as FGA: grayscale, 720p, TM_CCOEFF_NORMED) and digit reading."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Iterable, NamedTuple

import cv2
import numpy as np

from .geometry import SCRIPT_TO_IMAGE, Geometry, Point, Region
from .locations import Locations

ASSETS = Path(__file__).parent / "assets"
SERVERS = ("En", "Jp", "Kr", "Cn", "Tw")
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
    def hsv(self) -> np.ndarray:
        """Colour version of `gray` (H 0-179), for gauges whose state is a colour."""
        return cv2.cvtColor(self._to_image_space(self._area), cv2.COLOR_BGR2HSV)

    @staticmethod
    def _crop(img: np.ndarray, r: Region, scale: float) -> np.ndarray:
        x0, y0 = round(r.x * scale), round(r.y * scale)
        x1, y1 = x0 + round(r.w * scale), y0 + round(r.h * scale)
        return img[max(y0, 0) : max(y1, 0), max(x0, 0) : max(x1, 0)]

    def crop(self, r: Region) -> np.ndarray:
        return self._crop(self.gray, r, SCRIPT_TO_IMAGE).copy()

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


# -- screens outside battle --------------------------------------------------------------------
def screen_name(frame: Frame, loc: Locations) -> str | None:
    """Which known screen this is, or None. Popups come before the screens that stay visible behind them."""
    screens = (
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
        ("menu", "menu", loc.menu, MIN_SIMILARITY),
        ("party", "start_quest", loc.start_quest_search, MIN_SIMILARITY),
        ("story", "storyskip", loc.story_skip_search, 0.70),
    )
    return next((name for name, template, region, least in screens if frame.has(template, region, least)), None)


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


# -- overlays ----------------------------------------------------------------------------------
class Box(NamedTuple):
    region: Region
    label: str
    color: tuple[int, int, int]  # BGR


def draw_boxes(img: np.ndarray, geo: Geometry, boxes: Iterable[Box]) -> None:
    """Draw labelled regions onto a screenshot, in place."""
    for r, label, color in boxes:
        a = geo.to_screen(Point(r.x, r.y))
        b = geo.to_screen(Point(r.x + r.w, r.y + r.h))
        text = label.encode("ascii", "replace").decode()  # OpenCV fonts are ASCII only
        cv2.rectangle(img, a, b, color, 2)
        org = (a[0], max(a[1] - 4, 12))
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)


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
