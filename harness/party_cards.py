"""Reads who is in the party from the party screen: the servants, their craft essences and the Mystic Code.

Nobody has to say which party is going to fight. `party_reader` reads the levels from the same screen. As there, what cannot
be told is None and never a guess.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import lru_cache

import cv2
import numpy as np

from . import figures
from . import spirit_list as sl
from .account_scan import SIMULATED_CES
from .config import Config
from .face_cache import DEFAULT_DIR, Face, load_faces
from .geometry import SCRIPT_TO_IMAGE, Region
from .locations import Locations
from .party_reader import party_places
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
MYSTIC_CODES = "chaldea", "combat_uniform"  # of a female master, the only ones that were seen
MIN_MYSTIC_CODE = 0.90  # the two are alike by 0.45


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


def read_mystic_code(frame: Frame, loc: Locations) -> str | None:
    """Key of simulator.MYSTIC_CODES, or None if it is another one."""
    area = frame.crop(loc.party_mystic_code)
    score, name = max((_masked(area, load_template(f"mystic_codes/{name}", "Kr"))[0], name) for name in MYSTIC_CODES)
    return name if score >= MIN_MYSTIC_CODE else None


def read_members(frame: Frame, loc: Locations, matcher: sl.FaceMatcher | None = None) -> list[PartyMember]:
    """Everybody in the party, front line first and without the empty cards."""
    if matcher is None:
        matcher = sl.default_matcher()
    out = []
    for slot in party_places(frame, loc):
        card = loc._party_card(slot, 0, CARD_TOP, 0, 0)
        seen = figures.find(matcher, frame.colour, card.x * SCRIPT_TO_IMAGE, card.y * SCRIPT_TO_IMAGE, figures.CARD)
        if not (sure := seen.sure(figures.CARD)):
            log.warning("Party slot %d is nobody who is known. The most similar is %s with %.2f", slot + 1, seen.face.name, seen.score)
        out.append(PartyMember(slot, seen.face if sure else None, read_ce(frame, loc, slot)))
    return out


def _identity(spec: str) -> object:
    """The same for "koyan" and "314"."""
    from sheba.servant_lookup import find_servant

    try:
        servant = find_servant(spec)
    except ValueError:
        return spec
    return servant.name, servant.class_name


UNKNOWN = "?"  # stands for a servant whose skills are not known
PER_MEMBER = {"np_levels": 1, "skill_levels": [10, 10, 10], "append2": 0, "append5": 0}  # and what counts if it is not known


def with_party(cfg: Config, members: Sequence[PartyMember], mystic_code: str | None = None) -> Config:
    """The config for the party that the screen shows. It is the same one if the config has this party already, or if nobody
    on the screen is known.

    Levels are only kept for the servants that were there before; `party_reader` reads them. The rest of the config is about
    the quest and stays.
    """
    if not any(m.face for m in members):
        return cfg
    old = [_identity(name) for name in cfg.party]
    fits = len(members) == len(old) and all(m.face is None or _identity(m.face.spec) == was for m, was in zip(members, old))
    ces = [m.ce or "" for m in members] if ce_portraits() else []
    update = {"mystic_code": mystic_code or cfg.mystic_code}
    if ces and (any(ces) or cfg.ces):
        update["ces"] = ces
    if not fits:
        party, places = [m.face.spec if m.face else UNKNOWN for m in members], []
        for m in members:
            free = [i for i, was in enumerate(old) if m.face and was == _identity(m.face.spec) and i not in places]
            places.append(free[0] if free else None)
        # The spelling of the config, because the choices of skills are listed by it
        party = [name if i is None else cfg.party[i] for name, i in zip(party, places)]
        update |= {"party": party, "ces": ces, "choice_skills": {k: v for k, v in cfg.choice_skills.items() if k in party}}
        for name, default in PER_MEMBER.items():
            if values := getattr(cfg, name):
                update[name] = [default if i is None else values[i] for i in places]
    return replace(cfg, **update)
