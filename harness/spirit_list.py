"""Reads the Spirit Origin List (영기일람), with eight icons in a row: which servant or craft essence, and the level.

The screen is only looked at here, never touched. All sizes are pixels of a 1920x1080 screen, measured on the Korean
server; the columns stand symmetrically around the middle of the screen.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache, wraps
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import battle_ocr
from .face_cache import DEFAULT_DIR, Face, load_faces
from .vision import ASSETS

HEIGHT = 1080
PITCH_X, PITCH_Y = 209.6, 223.6
TILE_W, TILE_H = 184, 201
ABOVE = 6  # a tile may start this much above the view: only its frame is cut off


@dataclass(frozen=True)
class Layout:
    """Where a list is on a screen of height 1080. x counts from the middle of the screen."""
    columns: int
    zoom: float  # size of the icons compared to the Spirit Origin List with eight in a row, where all else was measured
    left: int  # of the first tile
    view: tuple[int, int]  # rows of the screen that show the list
    covered: tuple[int, int] | None = None  # rows of the tile with text on the portrait
    skills: int = 0  # how many skill levels the tiles show
    party: bool = False  # to choose for a party: tiles that cannot be chosen have no metal


SPIRIT_LIST = Layout(8, 1.0, 125 - 960, (262, 1062))
# To choose a servant for skill enhancement, with the largest icons. Shows the skill levels.
SKILL_LIST = Layout(5, 1.3418, 113 - 960, (292, 1080), covered=(82, 114), skills=3)
# The same for append skills
APPEND_LIST = Layout(6, 1.3418, 141 - 960, (292, 1080), covered=(82, 114), skills=5)

# The strip under the portrait, left of its longest text "Noble Phantasm UP" and of the PARTY mark: one flat colour (BGR)
# for each metal
BAND = slice(182, 197), slice(6, 21)
GAP = slice(-14, -4)
METALS = {"gold": (44, 178, 219), "silver": (175, 175, 175), "bronze": (99, 127, 142)}
METAL_OF = {0: "bronze", 1: "bronze", 2: "bronze", 3: "silver", 4: "gold", 5: "gold"}
# Two strips have a pattern: above level 100, and of a Grand Servant. Colour and how much it varies
PATTERNS = {"goldred": ((43, 186, 230), 30), "grand": ((237, 116, 12), 20)}
COLORS = METALS | {name: color for name, (color, _) in PATTERNS.items()}
# Grails change the metal of one to three stars: from which highest level on (`NiceSvtGrailCost.json` of Atlas Academy)
SILVER_FROM, GOLD_FROM, GOLDRED_FROM = 70, 80, 101
LOWEST_TOP = 20  # of a servant. Lists in the order of the Noble Phantasms show the level of that instead
MASH = 1  # her rarity rises with the story, so her metal says nothing
METAL_TOLERANCE, BAND_NOISE = 16, 12
# The game shows a card darker if it cannot be chosen, e.g. as all of its skills are at the highest level: what is left of its
# colours, and the rows with text over the portrait: why it is dark, in two lines, and the skill levels, which are too bright now
DARK_LIGHT, DARK_TOLERANCE, DARK_TEXT = 0.41, 8, (71, 132)
PATTERN_EDGE = 40  # how different the gap is beside a strip with a pattern. The blue light of the background is like one
MIN_COLUMN_SHARE = 0.75  # of the bands in a row that must be found, except in the last row of the list

# Portraits of Atlas Academy, 128x128, and the part of them that no badge, number or star covers
FACE_SCALE, FACE_AT = 1.38, (3.9, 4.5)
FACE_PART = slice(34, 92), slice(24, 104)
COMPARE = 40, 29  # size (w, h) at which portraits are compared
SHIFTS = (-1, 0, 1)
MIN_SCORE, MIN_LEAD = 0.80, 0.08  # the right portrait scored 0.97, another servant at most 0.53

# The class of embers and Fou, whose pictures are the same for every class. Samples: `assets/list_badges`, in grey.
BADGE = slice(2, 50), slice(4, 48)
MIN_BADGE, MIN_BADGE_LEAD = 0.55, 0.15  # the right one scored 0.63 or more, others at most 0.35

LEVEL_FONT = "list_digits"  # folder in assets
# Centre of the last character on the tile, x and y, and the distance to the next one
LEVEL_PLACE, MAX_LEVEL_TEXT = (165.0, 22.8, 13.95), 7  # "100/120"
SKILL_PLACE = (166.4, 136.6, 14.2)
MIN_CHAR, MIN_CHAR_LEAD = 0.88, 0.08  # right ones scored 0.94 or more; an 8 on a 3 that was drawn differently 0.83


@dataclass(frozen=True)
class Tile:
    row: int
    column: int
    x: int
    y: int  # top left corner on a screen of height 1080
    metal: str  # "" = none of those that are known
    level: int | None = None
    max_level: int | None = None
    skill_levels: tuple[int, ...] | None = None  # of three skills or five append skills; 0 = not unlocked yet
    face: Face | None = None  # None: not certain
    score: float = 0.0
    runner_up: str = ""  # best other servant, to judge a doubtful result
    material: str = ""  # "ember", "fou" or "np_up" (a card that only raises the NP of the servant in `face`)
    class_name: str = ""  # of an ember or Fou, "ALL" = for every class
    in_party: bool = False  # or it is another card of a servant in the party. Neither can be chosen
    dark: bool = False  # see DARK_LIGHT


# -- where the tiles are -----------------------------------------------------------------------
def normalized(image: np.ndarray) -> np.ndarray:
    h, w = image.shape[:2]
    return image if h == HEIGHT else cv2.resize(image, (round(w * HEIGHT / h), HEIGHT), interpolation=cv2.INTER_AREA)


def tile_view(image: np.ndarray, layout: Layout) -> np.ndarray:
    """The screen, at the size where a tile measures TILE_W x TILE_H. Tiles have their place on this picture."""
    image = normalized(image)
    if layout.zoom == 1:
        return image
    h, w = image.shape[:2]
    return cv2.resize(image, (round(w / layout.zoom), round(h / layout.zoom)), interpolation=cv2.INTER_AREA)


def _column_x(image: np.ndarray, column: int, layout: Layout) -> int:
    return round(image.shape[1] / 2 + layout.left / layout.zoom + PITCH_X * column)


def _nearest(mean: np.ndarray, dark: bool) -> list[tuple[float, str, bool]]:
    """How far a colour is from each metal, if tiles may be dark also from those"""
    lights = [(False, 1.0, METAL_TOLERANCE)] + ([(True, DARK_LIGHT, DARK_TOLERANCE)] if dark else [])
    return [(float(np.abs(mean - np.multiply(c, light)).max()), n, d) for d, light, most in lights for n, c in COLORS.items()
            if np.abs(mean - np.multiply(c, light)).max() <= most]


def _metal(image: np.ndarray, x: int, y: int, dark: bool = False) -> tuple[str, bool] | None:
    """Its name, and whether the tile is dark"""
    part = image[y + BAND[0].start : y + BAND[0].stop, x + BAND[1].start : x + BAND[1].stop].reshape(-1, 3)
    if len(part) == 0 or (noise := part.std(axis=0).max()) > BAND_NOISE:
        return None
    found = [m for m in _nearest(part.mean(axis=0), dark) if m[1] in METALS and noise <= BAND_NOISE * _light(m[2])]
    return min(found)[1:] if found else None


def _light(dark: bool) -> float:
    return DARK_LIGHT if dark else 1.0


def _pattern(image: np.ndarray, x: int, y: int, dark: bool = False) -> tuple[str, bool] | None:
    part = image[y + BAND[0].start : y + BAND[0].stop, x + BAND[1].start : x + BAND[1].stop].reshape(-1, 3)
    noise = part.std(axis=0).max()
    return next(((name, d) for _, name, d in _nearest(part.mean(axis=0), dark)
                 if name in PATTERNS and noise <= PATTERNS[name][1] * _light(d)), None)


def _starts(image: np.ndarray, x: int, y: int, metal: tuple[str, bool], edge: float = METAL_TOLERANCE) -> bool:
    """A tile starts here, rather than going on from the left as in a list with fewer columns. The moving light of the
    background can have the colour of the metal, so this says something about a row and not about one tile."""
    gap = image[y + BAND[0].start : y + BAND[0].stop, x + GAP.start : x + GAP.stop].reshape(-1, 3).mean(axis=0)
    light = _light(metal[1])
    return bool(np.abs(gap - np.multiply(COLORS[metal[0]], light)).max() > edge * light)


def find_tiles(image: np.ndarray, layout: Layout = SPIRIT_LIST) -> list[Tile]:
    """The tiles whose level, portrait and lower edge are all in view, by row. Empty if this is not the list, or not with
    the right number in a row. `image` comes from `tile_view`."""
    xs = [_column_x(image, c, layout) for c in range(layout.columns)]
    start, end = (round(y / layout.zoom) for y in layout.view)
    tops_of, found_at = {}, {}
    dark = not layout.party  # there dark tiles are the members, which are told by having no metal
    for phase in range(-ABOVE, round(PITCH_Y) - ABOVE):
        tops = [t for r in range(4) if (t := round(start + phase + PITCH_Y * r)) + TILE_H <= end]
        tops_of[phase] = tops
        found_at[phase] = [(r, c, m) for r, top in enumerate(tops) for c, x in enumerate(xs)
                           if (m := _metal(image, x, top, dark))]
    count = max(map(len, found_at.values()))
    if not count:
        return []
    phases = [p for p, found in found_at.items() if len(found) == count]
    phase = phases[len(phases) // 2]  # the strip is a little higher than the window
    tops, found = tops_of[phase], found_at[phase]
    # Those with a pattern say too little to find the rows, so they are looked for when the rows are known
    plain = {(r, c) for r, c, _ in found}
    found += [(r, c, m) for r, top in enumerate(tops) for c, x in enumerate(xs)
              if (r, c) not in plain and (m := _pattern(image, x, top, dark)) and _starts(image, x, top, m, PATTERN_EDGE)]
    if layout.party:
        return _with_members(image, layout, xs, tops, found)
    metals = {(r, c): m for r, c, m in found}
    starts = {(r, c) for (r, c), m in metals.items() if _starts(image, xs[c], tops[r], m)}
    starting = sorted(c for r, c in starts if r == 0)
    # The rows below tell it of columns whose first tile has no metal that is known
    whole = {c for r, c in starts if r == 0 or (0, c) not in metals}
    if len(whole) >= layout.columns * MIN_COLUMN_SHARE:
        starting = sorted(whole)
    first_row = len(starting)
    short = starting == list(range(first_row))  # the whole list may be one short row
    if first_row < layout.columns * MIN_COLUMN_SHARE and (count > first_row or not short):
        return []
    # There is a tile in every place before the last one, whatever its metal
    return [Tile(r, c, xs[c], tops[r], (m := metals.get((r, c), ("", False)))[0], dark=m[1])
            for r in range(len(tops)) for c in range(layout.columns) if (r, c) <= max(metals)]


def _with_members(image: np.ndarray, layout: Layout, xs: list[int], tops: list[int], found: list[tuple[int, int, tuple[str, bool]]]
                  ) -> list[Tile]:
    """The same for a list where the members of the party have no metal, nor have other cards of the same servants. Every
    place without metal before the last tile is one of these. How many are in a row cannot be told from so few bands; the
    button below the list shows that."""
    metals = {(r, c): m for r, c, m in found if _starts(image, xs[c], tops[r], m)}
    if len({c for _, c in metals}) < layout.columns / 2 and len({r for r, _ in metals}) > 1 or not metals:
        return []
    last = max(metals)
    return [Tile(r, c, xs[c], tops[r], metals.get((r, c), ("", False))[0], in_party=(r, c) not in metals)
            for r in range(len(tops)) for c in range(layout.columns) if (r, c) <= last]


# -- who it is ---------------------------------------------------------------------------------
def _signature(part: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """For a product that is the correlation of two pictures. `rows`: which of the rows count."""
    v = cv2.resize(part, COMPARE, interpolation=cv2.INTER_AREA)[rows].astype(np.float32).reshape(-1)
    v -= v.mean()
    return v / (np.linalg.norm(v) + 1e-6)


def _open_rows(covered: tuple[int, int] | None) -> np.ndarray:
    """Which rows of a compared picture have no text on them."""
    edges = (np.arange(COMPARE[1] + 1) * (FACE_PART[0].stop - FACE_PART[0].start) / COMPARE[1] + FACE_PART[0].start)
    edges = edges * FACE_SCALE + FACE_AT[1]
    return np.ones(COMPARE[1], bool) if covered is None else (edges[1:] <= covered[0]) | (edges[:-1] >= covered[1])


class FaceMatcher:
    def __init__(self, faces: list[tuple[Face, Path]]) -> None:
        if not faces:
            raise ValueError("There are no portraits. Download them with: python -m harness.face_cache")
        self.faces = [f for f, _ in faces]
        parts = [cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)[FACE_PART] for _, p in faces]
        self._parts = [cv2.resize(p, COMPARE, interpolation=cv2.INTER_AREA) for p in parts]
        self._matrices: dict[tuple[int, int] | None, np.ndarray] = {}
        self.numbers = np.array([f.collection_no for f in self.faces])

    def pixels(self) -> np.ndarray:
        """The compared part of every portrait as one row, for `figures`."""
        return np.stack([p.reshape(-1) for p in self._parts])

    def _matrix(self, covered: tuple[int, int] | None) -> np.ndarray:
        if covered not in self._matrices:
            rows = _open_rows(covered)
            self._matrices[covered] = np.stack([_signature(p, rows) for p in self._parts])
        return self._matrices[covered]

    def match(self, image: np.ndarray, tile: Tile, covered: tuple[int, int] | None = None) -> tuple[Face, float, float, str]:
        """(best face, its score, score of the best other servant, name of that one). The metal does not decide."""
        rows, cols = FACE_PART
        x, y = tile.x + FACE_AT[0] + cols.start * FACE_SCALE, tile.y + FACE_AT[1] + rows.start * FACE_SCALE
        w, h = (cols.stop - cols.start) * FACE_SCALE, (rows.stop - rows.start) * FACE_SCALE
        open_rows = _open_rows(covered)
        looks = [_signature(image[round(y + dy) : round(y + dy + h), round(x + dx) : round(x + dx + w)], open_rows)
                 for dy in SHIFTS for dx in SHIFTS]
        scores = (self._matrix(covered) @ np.stack(looks, axis=1)).max(axis=1)
        top = int(scores.argmax())
        others = np.where(self.numbers == self.numbers[top], -1, scores)
        second = int(others.argmax())
        return self.faces[top], float(scores[top]), float(others[second]), self.faces[second].name


@lru_cache(maxsize=2)
def default_matcher(folder: str = str(DEFAULT_DIR)) -> FaceMatcher:
    return FaceMatcher(load_faces(folder))


@lru_cache(maxsize=2)
def material_matcher(folder: str = str(DEFAULT_DIR)) -> FaceMatcher:
    return FaceMatcher(load_faces(folder, kind="materials"))


@lru_cache(maxsize=2)
def ce_matcher(folder: str = str(DEFAULT_DIR)) -> FaceMatcher:
    return FaceMatcher(load_faces(folder, kind="ces"))


# -- the class ---------------------------------------------------------------------------------
def badge_signature(gray: np.ndarray, x: float, y: float) -> np.ndarray:
    """The diamond with the class icon, without the picture around it. The place may be between two pixels."""
    h, w = BADGE[0].stop - BADGE[0].start, BADGE[1].stop - BADGE[1].start
    centre = x + BADGE[1].start + (w - 1) / 2, y + BADGE[0].start + (h - 1) / 2
    part = cv2.getRectSubPix(gray.astype(np.float32), (w, h), centre)
    rows, cols = np.mgrid[:h, :w]
    v = part[np.abs(rows - (h - 1) / 2) / (h / 2 - 3) + np.abs(cols - (w - 1) / 2) / (w / 2 - 1) < 0.95]
    v = v - v.mean()
    return v / (np.linalg.norm(v) + 1e-6)


@lru_cache(maxsize=1)
def _badges() -> dict[str, np.ndarray]:
    out = {}
    for path in sorted((ASSETS / "list_badges").glob("*.png")):
        sample = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
        out[path.stem] = badge_signature(sample, -BADGE[1].start, -BADGE[0].start)
    return out


def read_class(gray: np.ndarray, tile: Tile) -> str:
    """"saber", ..., "ALL", or "" if it is not certain."""
    area = gray[max(tile.y - 4, 0) : tile.y + 60, tile.x - 4 : tile.x + 60]
    looks = [badge_signature(area, 4 + dx, min(tile.y, 4) + dy) for dx in (-0.5, 0, 0.5) for dy in (-1, -0.5, 0, 0.5, 1)]
    scores = sorted(((max(float(look @ sample) for look in looks), name) for name, sample in _badges().items()), reverse=True)
    if not scores or scores[0][0] < MIN_BADGE or len(scores) > 1 and scores[0][0] - scores[1][0] < MIN_BADGE_LEAD:
        return ""
    return scores[0][1]


# -- the level ---------------------------------------------------------------------------------
def _characters(gray: np.ndarray, tile: Tile, place: tuple[float, float, float], chars: str,
                most: int) -> list[tuple[str | None, float, float]]:
    """(character, score, lead over the second best) at every place of a text, from the right. None = none there.
    `place`: centre of the last character on the tile, and the distance to the next."""
    last_x, text_y, pitch = place
    out = []
    for i in range(most):
        x = tile.x + last_x - pitch * i
        # The list stops scrolling anywhere, also between two pixels.
        looks = [cv2.getRectSubPix(gray, (33, 35), (x + dx, tile.y + text_y + dy)) for dx in (0, 0.5) for dy in (0, 0.5)]
        scores = np.max([battle_ocr.char_scores(chars, look, 16, 17, LEVEL_FONT) for look in looks], axis=0)
        second, first = np.argsort(scores)[-2:]
        score, lead = float(scores[first]), float(scores[first] - scores[second])
        out.append((chars[first] if score >= MIN_CHAR else None, score, lead))
    return out


def _read_text(*args: Any) -> str | None:
    """The text, or None if a character could be two."""
    text = ""
    for char, _, lead in _characters(*args):
        if char is None:
            break
        if lead < MIN_CHAR_LEAD:
            return None
        text = char + text
    return text


def _at_any_height(read: Callable[..., tuple[int, ...] | None]) -> Callable[..., tuple[int, ...] | None]:
    """The place of a tile can be one pixel off, which is too much for the small characters."""
    @wraps(read)
    def look(gray: np.ndarray, tile: Tile, *args: Any) -> tuple[int, ...] | None:
        return next((found for dy in (0, -1, 1) if (found := read(gray, replace(tile, y=tile.y + dy), *args))), None)
    return look


@_at_any_height
def read_level(gray: np.ndarray, tile: Tile) -> tuple[int, int] | None:
    """(level, maximum) of "90/90", or None if any character is doubtful. `gray` is float32."""
    level, slash, most = (_read_text(gray, tile, LEVEL_PLACE, "0123456789/", MAX_LEVEL_TEXT) or "").partition("/")
    if not (slash and level.isdigit() and most.isdigit()) or level[0] == "0" or most[0] == "0":
        return None
    level, most = int(level), int(most)
    # Grails raise the highest level by 5, and by 2 above 90
    possible = most == 1 or most % 5 == 0 or most > 90 and most % 2 == 0
    return (level, most) if level <= most <= 120 and possible else None


@_at_any_height
def read_skills(gray: np.ndarray, tile: Tile, count: int = 3) -> tuple[int, ...] | None:
    """The levels of "10/1/-", where "-" = 0 is not unlocked yet. None if any character is doubtful."""
    fields = (_read_text(gray, tile, SKILL_PLACE, "0123456789/-", 3 * count - 1) or "").split("/")
    levels = [0 if f == "-" else int(f) if f.isdigit() and f[0] != "0" and int(f) <= 10 else None for f in fields]
    return None if len(levels) != count or None in levels else tuple(levels)


# -- all together ------------------------------------------------------------------------------
def has_right_metal(rarity: int, tile: Tile) -> bool:
    """Whether a servant of this rarity may have the metal of the tile. One that is not known says nothing."""
    usual, top = METAL_OF[rarity], tile.max_level
    if tile.metal in ("", "grand"):
        return True
    if rarity == 0:
        return tile.metal == usual
    if top is None or top < LOWEST_TOP or top >= GOLDRED_FROM:
        return tile.metal in (usual, "gold", "goldred") or rarity < 3 and tile.metal == "silver"
    return tile.metal == ("gold" if top >= GOLD_FROM else "silver" if top >= SILVER_FROM and rarity < 3 else usual)


def read_page(image: np.ndarray, matcher: FaceMatcher | None = None, materials: FaceMatcher | None = None,
              layout: Layout = SPIRIT_LIST) -> list[Tile]:
    """What the screen shows. A servant that is not certain has no `face`, but its score and `runner_up` say why."""
    image = tile_view(image, layout)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    out = []
    for tile in find_tiles(image, layout):
        level = read_level(gray, tile)
        values = dict(row=tile.row, column=tile.column, x=tile.x, y=tile.y, metal=tile.metal,
                      level=level and level[0], max_level=level and level[1],
                      skill_levels=read_skills(gray, tile, layout.skills) if layout.skills else None,
                      in_party=tile.in_party, dark=tile.dark)
        covered = DARK_TEXT if tile.dark else layout.covered
        face, score, second, name = (matcher or default_matcher()).match(image, tile, covered)
        sure = (score >= MIN_SCORE and score - second >= MIN_LEAD
                and (has_right_metal(face.rarity, Tile(**values)) or face.collection_no == MASH or tile.in_party))
        if level and level[1] == 1:
            values["material"] = "np_up" if sure else ""
            card, card_score, *_ = (materials or material_matcher()).match(image, tile)
            if card_score >= MIN_SCORE and card_score > score and METAL_OF[card.rarity] == tile.metal:
                kind = "fou" if "포우" in card.name or "Fou" in card.name else "ember"
                out.append(Tile(**values | {"material": kind}, face=card, score=card_score, class_name=read_class(gray, tile)))
                continue
        out.append(Tile(**values, face=face if sure else None, score=score, runner_up=name if sure else f"{face.name}?"))
    return out


def format_page(tiles: list[Tile]) -> str:
    lines = []
    for t in tiles:
        level = f"{t.level}/{t.max_level}" if t.level else "?"
        if t.skill_levels:
            level += "  " + "/".join(str(n or "-") for n in t.skill_levels)
        who = (f"not certain: {t.runner_up}" if t.face is None else
               f"{t.face.name} {'*' * t.face.rarity} ({t.class_name or 'class?'})" if t.material in ("ember", "fou") else
               f"No.{t.face.collection_no} {t.face.name} ({t.face.class_name}){' NP UP' if t.material else ''}")
        lines.append(f"{t.row + 1}-{t.column + 1}  Lv {level:>7}  {t.metal:<6}  {who}  {t.score:.2f}")
    return "\n".join(lines) or "This is not the Spirit Origin List with eight icons in a row."


def main() -> None:
    parser = argparse.ArgumentParser(description="Show what is read from a screenshot of a list")
    parser.add_argument("image", type=Path)
    image = cv2.imdecode(np.frombuffer(parser.parse_args().image.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    print(format_page(read_page(image)))


if __name__ == "__main__":
    main()
