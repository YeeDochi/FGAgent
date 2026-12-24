"""Template matching (same method as FGA: grayscale, 720p, TM_CCOEFF_NORMED) and digit reading."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np

from .geometry import SCRIPT_TO_IMAGE, Geometry, Point, Region
from .locations import Locations

ASSETS = Path(__file__).parent / "assets"
SERVERS = ("En", "Jp", "Kr", "Cn", "Tw")
MIN_SIMILARITY = 0.80


@lru_cache(maxsize=None)
def load_template(name: str, server: str) -> np.ndarray:
    """Server-specific template, falling back to En exactly like FGA's ImageLoader."""
    path = ASSETS / server / f"{name}.png"
    if not path.exists():
        path = ASSETS / "En" / f"{name}.png"
    img = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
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
        area = bgr[g.offset_y : g.offset_y + g.area_h, g.offset_x : g.offset_x + g.area_w]
        self.full = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
        size = (round(g.right * SCRIPT_TO_IMAGE), round(g.bottom * SCRIPT_TO_IMAGE))
        interp = cv2.INTER_AREA if size[0] <= self.full.shape[1] else cv2.INTER_CUBIC
        self.gray = cv2.resize(self.full, size, interpolation=interp)

    @staticmethod
    def _crop(img: np.ndarray, r: Region, scale: float) -> np.ndarray:
        x0, y0 = round(r.x * scale), round(r.y * scale)
        x1, y1 = x0 + round(r.w * scale), y0 + round(r.h * scale)
        return img[max(y0, 0) : max(y1, 0), max(x0, 0) : max(x1, 0)]

    def crop(self, r: Region) -> np.ndarray:
        return self._crop(self.gray, r, SCRIPT_TO_IMAGE).copy()

    def crop_full(self, r: Region) -> np.ndarray:
        """Crop at native resolution, for reading small digits."""
        return self._crop(self.full, r, self.geo.scale).copy()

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
