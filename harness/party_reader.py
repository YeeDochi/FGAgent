"""Reads the party confirm screen: skill, NP and append levels, whose support is borrowed, and which support fits.

A status bar on every servant card alternates about every 2 seconds between two views, told apart by the icon colour:
  - yellow icon: "7/10/1  2", the active skill levels and the NP level
  - cyan or blue icon: "-/-/-/-/1", the append skill levels, "-" = locked

As everywhere in the harness, None means "could not tell" and is never replaced by a guess.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Mapping, Sequence

import cv2
import numpy as np

from .choices import BUILTIN
from .config import ChoiceSkill
from .locations import Locations
from .vision import ASSETS, DigitReader, Frame

log = logging.getLogger("harness")

PARTY_SLOTS = 6
UNREADABLE = "\ufffd"  # stands for something in the bar that is not a known character

TextReader = Callable[[np.ndarray], str]  # BGR crop of a status bar without its icon -> text


@dataclass(frozen=True)
class PartySlotRead:
    slot: int  # 0-based, front line first
    skill_levels: tuple[int, int, int] | None = None  # 1 for a skill that is still locked, as in the config
    np_level: int | None = None
    append2: int | None = None  # 0 = locked
    append5: int | None = None


# -- which view --------------------------------------------------------------------------------
def classify_party_badge(crop: np.ndarray) -> str:
    """"skills" (yellow icon), "append" (cyan or blue icon) or "unknown", from a BGR crop of the icon."""
    if crop.size == 0:
        return "unknown"
    h, s, v = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    vivid = (s > 90) & (v > 120)
    masks = [vivid & (h >= 18) & (h <= 36), vivid & (h >= 82) & (h <= 125)]
    # The card art shows through around the icon and can have either colour, but it runs on past the crop. If this is
    # still wrong, the text does not have the format of that view and reads as None.
    for counts in ([_inner_area(m) for m in masks], [int(m.sum()) for m in masks]):
        if max(counts) >= 0.04 * h.size:
            yellow, cyan = counts
            return "skills" if yellow > cyan else "append" if cyan > yellow else "unknown"
    return "unknown"


def _inner_area(mask: np.ndarray) -> int:
    """Pixels in blobs that do not touch the border."""
    height, width = mask.shape
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    return sum(int(a) for x, y, w, h, a in stats[1:n] if x > 0 and y > 0 and x + w < width and y + h < height)


# -- text --------------------------------------------------------------------------------------
_LOOKALIKES = str.maketrans({**dict.fromkeys("\\|／⁄∕", "/"), **dict.fromkeys("‐‑‒–—―−_~ー一", "-"),
                             **dict.fromkeys("OoQ", "0"), **dict.fromkeys("lI", "1")})


def _clean(text: str) -> str:
    text = text.translate(_LOOKALIKES)
    text = re.sub(rf"[^0-9/\-{UNREADABLE}]+", " ", text)  # icons that were read as something else
    return re.sub(r"\s*(/)\s*", r"\1", text).strip()


def _level(text: str, top: int, least: int = 1) -> int | None:
    return int(text) if re.fullmatch(r"[0-9]{1,2}", text) and least <= int(text) <= top else None


def parse_skill_bar_text(text: str) -> tuple[tuple[int, int, int] | None, int | None]:
    """"7/10/1 2" -> ((7, 10, 1), 2), and "4/-/- 2" -> ((4, 1, 1), 2). Either part is None if it cannot be read."""
    text = _clean(text)
    if locked := re.fullmatch(r"(10|[1-9])/(10|[1-9]|-)/- ([1-5])", text):  # only in this order do they unlock
        first, second, np_text = locked.groups()
        return (int(first), 1 if second == "-" else int(second), 1), int(np_text)
    text = text.replace("-", " ").strip()
    fields = text.split("/")
    if len(fields) != 3:
        fields = text.replace("/", " ").split()  # a slash was lost, but the numbers may still be apart
        if len(fields) != 4:
            return None, None
        fields[2:] = [" ".join(fields[2:])]
    *front, last = fields
    third, _, np_text = last.rpartition(" ")
    if not third:  # no gap before the NP level: "10/10/105", or there is none: "10/10/10"
        third, np_text = (last[:-1], last[-1]) if last.isdigit() and int(last) > 10 else (last, "")
    levels = [_level(f.replace(" ", ""), 10) for f in (*front, third)]
    return None if None in levels else tuple(levels), _level(np_text, 5)


def parse_append_bar_text(text: str) -> tuple[int, int] | None:
    """"-/10/-/-/6" -> (10, 6), the levels of append skills 2 and 5, 0 = locked. None if it cannot be read."""
    text = _clean(text)
    fields = [f.replace(" ", "") for f in text.split("/")]
    if len(fields) != 5:
        fields = re.findall(rf"[0-9]+|-|{UNREADABLE}", text)  # a slash was lost
    if len(fields) != 5:
        return None
    levels = [0 if f and set(f) == {"-"} else _level(f, 10) for f in fields]
    return None if None in levels else (levels[1], levels[4])


class BarReader:
    """Reads a status bar with digit samples from a real screenshot (`assets/party_digits`).

    White or yellow characters have a black outline, which keeps each apart from the card art behind it.
    """

    HEIGHT = 40  # of the bar at 1920x1080, where the sizes below were measured

    def __init__(self) -> None:
        self.digits = DigitReader(ASSETS)

    def __call__(self, crop: np.ndarray) -> str:
        if crop.size == 0:
            return ""
        if crop.shape[0] != self.HEIGHT:
            f = self.HEIGHT / crop.shape[0]
            crop = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
        text, end = "", 0
        for x, w, char in self._characters(crop):
            gap = x - end
            if text and 42 <= gap <= 64:
                text += " "  # the NP icon
            elif gap > 15:
                text += UNREADABLE  # characters are at most 12 apart, so one is missing here
            text += char
            end = x + w
        return text

    def _characters(self, crop: np.ndarray) -> list[tuple[int, int, str]]:
        """(left edge, width, character), from left to right."""
        h, s, v = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
        ink = ((s < 60) & (v > 170)) | ((h >= 20) & (h <= 34) & (s > 90) & (v > 200))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=4)
        out = []
        for i in range(1, n):
            x, y, w, height, area = (int(a) for a in stats[i])
            if height >= 21:
                fits = height <= 26 and 6 <= w <= 20 and 8 <= y <= 15
            elif height >= 15:
                fits = 7 <= w <= 14 and 10 <= y <= 17 and area < 0.42 * w * height
            else:
                fits = 2 <= height <= 6 and 5 <= w <= 15 and 17 <= y + height / 2 <= 28
            if not fits:
                continue
            glyph = np.pad((labels == i).astype(np.uint8), 3)
            near = cv2.dilate(glyph, np.ones((3, 3), np.uint8))
            outline = (cv2.dilate(glyph, np.ones((5, 5), np.uint8)) > near)[3:-3, 3:-3]
            if np.median(v[outline]) > 90:
                continue
            if height < 21:
                out.append((x, w, "/" if height >= 15 else "-"))
                continue
            digit = self.digits.read("party_digits", glyph[y : y + height + 6, x : x + w + 6] * 255)
            out.append((x, w, UNREADABLE if digit is None else str(digit)))
        return sorted(out)


@lru_cache(maxsize=None)
def _default_reader() -> BarReader:
    return BarReader()


# -- the screen --------------------------------------------------------------------------------
def read_party_from_frames(frames: Sequence[Frame], loc: Locations, reader: TextReader | None = None
                           ) -> list[PartySlotRead]:
    """Merge frames taken about 2 seconds apart, so that both views were on screen. Always returns six slots.

    `reader` replaces the built-in digit reader, e.g. with an OCR engine. It gets the bar without its icon, in BGR.
    """
    reader = reader or _default_reader()
    out = []
    for slot in range(PARTY_SLOTS):
        seen: dict[str, set] = {"skill_levels": set(), "np_level": set(), "append2": set(), "append5": set()}
        for frame in frames:
            view = classify_party_badge(frame.crop_bgr(loc.party_status_icon(slot)))
            if view == "unknown":
                continue
            text = reader(frame.crop_bgr(loc.party_status_text(slot)))
            if view == "skills":
                values = dict(zip(("skill_levels", "np_level"), parse_skill_bar_text(text)))
            else:
                values = dict(zip(("append2", "append5"), parse_append_bar_text(text) or (None, None)))
            for name, value in values.items():
                if value is not None:
                    seen[name].add(value)
        for name, values in seen.items():
            if len(values) > 1:
                log.warning("Party slot %d: %s was read as %s; ignoring it", slot + 1, name, sorted(values))
        out.append(PartySlotRead(slot, **{k: next(iter(v)) if len(v) == 1 else None for k, v in seen.items()}))
    return out


def party_places(frame: Frame, loc: Locations) -> list[int]:
    """The slots (0-5) with a servant, in order. A party may leave some empty, while the config lists it without gaps."""
    def empty(slot: int) -> bool:  # a grey card with "SELECT": no colour at all, where servants have a mean of 28 or more
        parts = [cv2.cvtColor(frame.crop_bgr(area), cv2.COLOR_BGR2HSV)
                 for area in (loc.party_support_ribbon(slot), loc.party_status_text(slot))]
        return all(p.size and p[:, :, 1].mean() < 8 and 60 < p[:, :, 2].mean() < 235 for p in parts)

    return [slot for slot in range(PARTY_SLOTS) if not empty(slot)]


def party_support_slot(frame: Frame, loc: Locations) -> int | None:
    """The slot (0-5) with the red and white SUPPORT ribbon, or None."""
    found = []
    for slot in range(PARTY_SLOTS):
        h, s, v = cv2.split(cv2.cvtColor(frame.crop_bgr(loc.party_support_ribbon(slot)), cv2.COLOR_BGR2HSV))
        white, red = (s < 40) & (v > 215), ((h < 8) | (h > 170)) & (s > 110)
        if white.mean() > 0.45 and red.mean() > 0.06:
            found.append(slot)
    return found[0] if len(found) == 1 else None


# -- which support -----------------------------------------------------------------------------
STANDARD_CLASSES = {"saber", "archer", "lancer", "rider", "caster", "assassin", "berserker"}
EXTRA_CLASSES = {"ruler", "avenger", "mooncancer", "alterego", "foreigner", "pretender", "beast", "shielder"}
# Koyanskaya of Light, Castoria, Scáthach-Skadi. Skadi's Ruler form is under "extra", among many other classes.
SUPPORT_CLASS = {"B": "assassin", "A": "caster", "Q": "caster"}
# Their NPs do damage, but they are in a party for their skills.
BOOSTERS = {"Koyanskaya of Light", "Oberon", "Scáthach-Skadi (Ruler)"}


def support_tab(class_name: object) -> str | None:
    """The support tab that lists a class, spelled like Atlas ("moonCancer") or not ("moon_cancer"). None if unknown."""
    name = re.sub(r"[^a-z]", "", class_name.lower()) if isinstance(class_name, str) else ""
    return name if name in STANDARD_CLASSES else "extra" if name in EXTRA_CLASSES else None


def _np_card(servant, member: int, choices: Mapping[tuple[int, int], ChoiceSkill] | None) -> str:
    """The NP's card type, after the skill that lets the player choose it."""
    for skill in range(3):
        if choices is None:
            choice = BUILTIN.get((servant.name, servant.class_name, skill))
        else:
            choice = choices.get((member, skill))
        if choice and choice.kind in ("np2", "np3"):
            return {"np2": "AB", "np3": "QAB"}[choice.kind][choice.option]
    return servant.noble_phantasm.card_type.value


def choose_best_support_class(party_names: Sequence[str], support_slot: int | None = None,
                              choices: Mapping[tuple[int, int], ChoiceSkill] | None = None) -> str:
    """The support tab for the main damage dealer's NP card type; "all" if the party has none that is known.

    `support_slot` (0-based) is left out, because that servant is going to be replaced. `choices` comes from
    `resolve_choices`; without it, NP type changes use their defaults.
    """
    from sheba.servant_lookup import find_servant
    from simulator import EffectType, TargetType

    ranked = []
    for member, name in enumerate(party_names):
        if member == support_slot:
            continue
        try:
            servant = find_servant(name)
        except ValueError:
            continue
        np_ = servant.noble_phantasm
        if not np_.damage_mult:
            continue
        # Arash only opens for the others. Chen Gong sacrifices somebody else and stays.
        dies = any(e.effect_type in (EffectType.FORCE_DEATH, EffectType.INSTANT_DEATH) and e.target is TargetType.SELF
                   for e in np_.effects)
        ranked.append(((servant.name in BOOSTERS, dies, member >= 3, member), servant))
    if not ranked:
        return "all"
    (*_, member), servant = min(ranked, key=lambda r: r[0])
    card = _np_card(servant, member, choices)
    log.info("Main damage dealer: %s (%s NP)", servant.name, {"B": "Buster", "A": "Arts", "Q": "Quick"}.get(card, card))
    return SUPPORT_CLASS.get(card, "all")
