"""Recognises the craft essences in the support list, for `support.ces` of the config.

FGA compares the strip under a support's portrait with crops that the player makes. The strip shows the same art as the
square icon of the craft essence, only larger or smaller, so the icons of `face_cache` are enough and nothing has to be
cropped.
"""
from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .face_cache import DEFAULT_DIR, load_faces
from .locations import Locations
from .vision import ASSETS, Frame, load_template

# On 17 different strips of a Korean support list, compared with all 2237 icons: the right one was always the best, with
# 0.946 or more for 16 of them and 0.79 for the last. Wrong ones reach 0.871, so a doubtful support is passed over.
MIN_CE = 0.90
SCALES = np.arange(0.85, 1.80, 0.05)  # 0.95 to 1.65 seen
PARTS = slice(15, 105), slice(38, 90)  # of the strip's width: the art may be wider than the icon
# FGA's sample of the star has 7x7 pixels, and strips without a star score up to 0.78 with it, more than FGA asks for.
# With this one they reach 0.30, and those with a star 0.93 or more.
MIN_STAR = 0.70
MIN_CONTRAST = 12.0  # an empty slot has 7, craft essences have 25 or more
MIN_BUTTON, ROW_GAP = 0.75, 60  # "Confirm Support Setup", one for each support


@lru_cache(maxsize=None)
def _star() -> tuple[np.ndarray, np.ndarray]:
    raw = (ASSETS / "Kr" / "support_mlb.png").read_bytes()
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
    return image[:, :, :3], cv2.merge([image[:, :, 3]] * 3)


def _score(image: np.ndarray, template: np.ndarray, mask: np.ndarray | None = None) -> float:
    if image.shape[0] < template.shape[0] or image.shape[1] < template.shape[1]:
        return 0.0
    scores = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED, mask=mask)
    return float(np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0).max())


def support_rows(frame: Frame, loc: Locations) -> list[float]:
    """Height (script coordinates) of the button of every support whose craft essence is in view, from the top. Guests of
    a story have no button."""
    column = frame.crop(loc.support_setup_button)
    scores = cv2.matchTemplate(column, load_template("support_region_tool", frame.server), cv2.TM_CCOEFF_NORMED).max(axis=1)
    out = []
    while scores.max() >= MIN_BUTTON:
        y = int(scores.argmax())
        out.append(2.0 * y)
        scores[max(0, y - ROW_GAP) : y + ROW_GAP] = -1
    bottom = loc.support_list.y + loc.support_list.h
    return [y for y in sorted(out) if loc.support_row(y).center.y > loc.support_list.y
            and (star := loc.support_ce_star(y)).y + star.h <= bottom]


def is_mlb(frame: Frame, loc: Locations, row: float) -> bool:
    """Whether the craft essence of this support has the star of the last limit break."""
    return _score(frame.crop_colour(loc.support_ce_star(row)), *_star()) >= MIN_STAR


class CeFilter:
    def __init__(self, numbers: Sequence[int], mlb: bool = False, folder: str | Path = DEFAULT_DIR) -> None:
        """`numbers`: collection numbers, one of which is wanted. Raises FileNotFoundError without their icons."""
        self.mlb = mlb
        files = {face.collection_no: path for face, path in load_faces(folder, kind="ces")}
        if missing := [n for n in numbers if n not in files]:
            raise FileNotFoundError(f"There is no picture of the craft essence No. {', '.join(map(str, missing))}")
        self._icons: dict[int, list[np.ndarray]] = {}
        for number in numbers:
            icon = cv2.imdecode(np.frombuffer(files[number].read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            self._icons[number] = [cv2.resize(icon, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
                                   for s in SCALES]

    def which(self, strip: np.ndarray) -> int | None:
        """The wanted craft essence that this strip shows, or None."""
        if min(strip[:, part].std() for part in PARTS) < MIN_CONTRAST:
            return None
        scores = {n: max(_score(icon, strip[:, part]) for icon in icons for part in PARTS) for n, icons in self._icons.items()}
        best = max(scores, key=scores.__getitem__)
        return best if scores[best] >= MIN_CE else None

    def rows(self, frame: Frame, loc: Locations) -> list[float]:
        """The supports in view that have one of the wanted craft essences, from the top."""
        return [row for row in support_rows(frame, loc) if self.which(frame.crop(loc.support_ce(row))) is not None
                and (not self.mlb or is_mlb(frame, loc, row))]
