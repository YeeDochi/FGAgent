"""Reads who is in the party from the party screen: the servants, their craft essences and the Mystic Code.

Nobody has to say which party is going to fight. `party_reader` reads the levels from the same screen. As there, what cannot
be told is None and never a guess.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from . import figures, mystic_codes
from . import spirit_list as sl
from .account_scan import SIMULATED_CES
from .face_cache import DEFAULT_DIR, Face, load_faces
from .geometry import SCRIPT_TO_IMAGE, Region
from .locations import Locations
from .party_reader import on_screen, party_places
from .vision import Frame, load_template

log = logging.getLogger("harness")

CARD_TOP = 290  # script units, where the picture of the servant starts
# The card shows a strip of the picture that is also the craft essence's portrait, 1.2 to 1.9 times as large. A quarter of the
# size is enough: the right one of 2,000 scored 0.94 or more, and any that the simulator knows at most 0.75 when it was not.
CE_STRIP = Region(82, 888, 208, 128)
CE_SIZE = 26, 16
CE_SCALES = [s / 100 for s in range(120, 195, 5)]
MIN_CE = 0.88
CE_PORTRAIT = 128  # pixels on a side, like the faces
STAR, MIN_STAR = Region(318, 976, 60, 64), 0.75  # all limit breaks: 0.91 or more, others at most 0.52
# The portrait of the Mystic Code, from the upper left corner of the text on its button, and the rows where that can be
MYSTIC_CODE, MYSTIC_CODE_ROWS, MIN_TEXT = Region(-170, -16, 140, 140), (1160, 1440), 0.8  # the text scores 0.92 or more, others 0.40


@dataclass(frozen=True)
class PartyMember:
    slot: int  # of the six cards, 0-based
    face: Face | None  # None = not certain who it is
    ce: str | None  # key of simulator.CRAFT_ESSENCES, None = none, or one that is not listed there


def _masked(area: np.ndarray, sample: np.ndarray) -> tuple[float, tuple[int, int]]:
    """How well a sample fits, where its black pixels do not count, and where."""
    if area.shape[0] < sample.shape[0] or area.shape[1] < sample.shape[1]:
        return 0.0, (0, 0)
    scores = cv2.matchTemplate(area, sample, cv2.TM_CCOEFF_NORMED, mask=(sample > 0).astype(np.uint8))
    scores[~np.isfinite(scores)] = 0  # an area of one colour
    _, best, _, place = cv2.minMaxLoc(scores)
    return float(best), place


@lru_cache(maxsize=1)
def ce_portraits() -> dict[tuple[str | None, str], np.ndarray]:
    """By the keys in the simulator, before and after all limit breaks. Empty if they were not downloaded."""
    try:
        files = {face.collection_no: path for face, path in load_faces(DEFAULT_DIR, kind="ces")}
    except FileNotFoundError as exc:
        log.warning("Craft essences cannot be recognised: %s", exc)
        return {}
    return {keys: cv2.imdecode(np.frombuffer(files[number].read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
            for number, keys in SIMULATED_CES.items() if number in files}


def read_ce(frame: Frame, loc: Locations, slot: int) -> str | None:
    """`loc` must be that of `on_screen`."""
    strip = cv2.resize(frame.crop(loc._party_card(slot, *CE_STRIP)), CE_SIZE, interpolation=cv2.INTER_AREA)
    best, keys = 0.0, (None, None)
    for names, portrait in ce_portraits().items():
        for scale in CE_SCALES:
            side = round(CE_PORTRAIT * scale * CE_SIZE[0] / (CE_STRIP.w * SCRIPT_TO_IMAGE))
            small = cv2.resize(portrait, (side, side), interpolation=cv2.INTER_AREA)
            score = float(cv2.matchTemplate(small, strip, cv2.TM_CCOEFF_NORMED).max())
            if score > best:
                best, keys = score, names
    if best < MIN_CE:
        return None
    star, _ = _masked(frame.crop(loc._party_card(slot, *STAR)), load_template("marks/limit_break", "Kr"))
    return keys[star >= MIN_STAR]


def mystic_code_place(frame: Frame, loc: Locations) -> Region | None:
    text, (top, bottom) = load_template("marks/party_mystic_code", "Kr"), MYSTIC_CODE_ROWS
    score, at = frame.score(text, Region(0, top, loc.geo.right, bottom - top))
    if score < MIN_TEXT:
        return None
    return MYSTIC_CODE.shift(at.x - text.shape[1], at.y - text.shape[0])


def read_mystic_code(frame: Frame, loc: Locations) -> str | None:
    """Key of simulator.MYSTIC_CODES. None if it is another one, or its button is not there, as in a party with changes."""
    place = mystic_code_place(frame, loc)
    key = mystic_codes.which(frame.crop(place)) if place else None
    return key if mystic_codes.is_known(key) else None


def read_members(frame: Frame, loc: Locations, matcher: sl.FaceMatcher | None = None) -> list[PartyMember]:
    """Everybody in the party, front line first and without the empty cards."""
    if matcher is None:
        matcher = sl.default_matcher()
    there = on_screen(frame, loc)
    if there is None:
        return []
    out = []
    for slot in party_places(frame, loc):
        card = there._party_card(slot, 0, CARD_TOP, 0, 0)
        seen = figures.find(matcher, frame.colour, card.x * SCRIPT_TO_IMAGE, card.y * SCRIPT_TO_IMAGE, figures.CARD)
        if not (sure := seen.sure(figures.CARD)):
            log.warning("Party slot %d is nobody who is known. The most similar is %s with %.2f", slot + 1, seen.face.name, seen.score)
        out.append(PartyMember(slot, seen.face if sure else None, read_ce(frame, there, slot)))
    return out
