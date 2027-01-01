"""Reads which story quest is the next one: its name in the quest list, and how many of its battles are won already.

The game marks that quest with NEXT, and `StoryMenuReader.kt` finds the mark. There are only as many names as the story has, so this
does not read letters: it asks for each name how well it fits, letter by letter. The letters are small pictures of a free
font (Noto Sans KR) that looks almost like that of the game. The FGAgent app has the same in `QuestRowReader.kt`.

    python -m harness.quest_row        # draws assets/story/letters.png again, after the names have changed
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .geometry import SCRIPT_TO_IMAGE, Point, Region
from .story_battles import FOLDER, StoryBattle, load_battles
from .vision import Frame

# Script units from where to tap for the quest, as `steady` gives it. The mark itself swings up and down by 22
NAME = Region(155, -157, 706, 56)
PROGRESS = Region(436, 10, 372, 10)  # through the points of the arrows, one for each battle of the quest
AROUND = Region(155, -175, 706, 85)  # has all of the name wherever the mark is, and the end of a label above it

LETTERS = "letters"  # .png and .json in FOLDER
FREE_QUESTS = "free_quests.json"  # from `missions`, only for the letters in the names of its quests and places
SIDE_QUESTS = "side_quests.json"  # from the script of the same name, for the letters too
FONT, WEIGHT = "C:/Windows/Fonts/NotoSansKR-VF.ttf", 420
JAPANESE_FONT = "harness_cache/fonts/NotoSansCJK-Regular.ttc"  # of Android (/system/fonts), under the Open Font License
EM, TOP, SOFT = 112, -10, 0.75  # pixels of a letter while drawing, where it starts, and how blurred the game shows it
CELL_W, CELL_H, COLUMNS = 24, 22, 32  # pixels at height 720 of a letter in the picture
# Pixels at height 720, measured on 13 names. Longer names are squeezed to MAX_W.
SIZE, SPACE, MAX_W = 28 * 2 / 3, 0.36, 312.0

FLOOR = 50  # the letters are white and the row has a strong colour, so its darkest channel is below this
MIN_INK, GAP = 50, 27  # a column with a letter in it, and the widest space inside a usual name
BESIDE = 10  # pixels that a gap may be wider than its spaces
ROWS, ROW_GAP = (10, 25), 3  # pixels at height 720 of a line of letters, and of a gap inside of it
WIDTH_OFF = 5, 0.03  # pixels, or a share of the width, that a name may differ
SLACK = 3  # pixels that a letter may be off, one more or less than the letter before
SQUEEZE_STEP = 0.04
# The right name scored 0.84 or more on 11 usual names and 0.72 on two that were squeezed a lot, any other at most 0.66. Two that
# differ in one letter are only 0.02 apart.
MIN_SCORE, MIN_LEAD = 0.70, 0.008

MIN_ARROW, ROOM = 6, 7  # pixels at height 720, and how many arrows are in PROGRESS. A chest covers those after them
DONE_HUE, DONE_SATURATION = (95, 115), 110  # an arrow of a battle that is won is blue, and the others are dark grey
DARK = 150


@dataclass(frozen=True)
class NextQuest:
    """What the row of the next quest says."""
    name: str
    battles: tuple[StoryBattle, ...]  # that can come now, usually one. Empty: the story goes on without a battle
    phase: int | None  # from 1. None if the arrows are not clear

    def __str__(self) -> str:
        return self.name + (f" {self.phase}" if self.phase else "")


@dataclass(frozen=True)
class Letter:
    picture: np.ndarray
    left: float  # from the start of the letter to that of its ink, in parts of its size
    ink: float  # width of the ink
    advance: float


# -- the name --------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def letters(folder: Path = FOLDER) -> dict[str, Letter]:
    data = json.loads((folder / f"{LETTERS}.json").read_text(encoding="utf-8"))
    sheet = cv2.imdecode(np.frombuffer((folder / f"{LETTERS}.png").read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE).astype(np.float32)
    out = {}
    for i, (char, left, ink, advance) in enumerate(data):
        y, x = i // COLUMNS * CELL_H, i % COLUMNS * CELL_W
        out[char] = Letter(sheet[y : y + CELL_H, x : x + _picture_width(ink)], left, ink, advance)
    return out


EDGE = 2  # pixels around the ink of a letter


def _picture_width(ink: float) -> int:
    return min(round(ink * SIZE) + 2 * EDGE, CELL_W)


def _natural_width(name: str, known: dict[str, Letter]) -> float:
    """Of the ink, if nothing is squeezed."""
    first, last = known[name[0]], known[name[-1]]
    advance = sum(SPACE if c == " " else known[c].advance for c in name)
    return (advance - first.left - (last.advance - last.left - last.ink)) * SIZE


class _Line:
    """The name on the screen."""

    def __init__(self, ink: np.ndarray, left: int, width: int) -> None:
        self.ink, self.left, self.width = ink, left, width
        self._scores: dict[tuple[str, int], np.ndarray] = {}

    def fits(self, char: str, letter: Letter, squeeze: float, x: float) -> np.ndarray:
        """How well a letter fits around `x`, at any height."""
        step = round(squeeze / SQUEEZE_STEP)
        if (scores := self._scores.get((char, step))) is None:
            picture = letter.picture
            if (width := max(round(picture.shape[1] * step * SQUEEZE_STEP), 3)) != picture.shape[1]:
                picture = cv2.resize(picture, (width, CELL_H), interpolation=cv2.INTER_AREA)
            scores = cv2.matchTemplate(self.ink, picture, cv2.TM_CCOEFF_NORMED).max(axis=0)
            scores[~np.isfinite(scores)] = 0  # an area of one colour
            self._scores[char, step] = scores
        at = round(x) + np.arange(-SLACK, SLACK + 1)
        return np.where((at >= 0) & (at < len(scores)), scores[at.clip(0, len(scores) - 1)], -1.0)

    def score(self, name: str, known: dict[str, Letter]) -> float:
        natural = _natural_width(name, known)
        if abs(min(natural, MAX_W) - self.width) > max(WIDTH_OFF[0], WIDTH_OFF[1] * self.width):
            return 0.0
        squeeze = min(self.width / natural, 1.0) if natural > MAX_W else 1.0
        x = self.left - known[name[0]].left * SIZE * squeeze
        best, total = np.zeros(2 * SLACK + 1), 0.0
        for char in name:
            if char == " ":
                x += SPACE * SIZE * squeeze
                continue
            letter = known[char]
            fits = self.fits(char, letter, squeeze, x + (letter.left * SIZE - EDGE) * squeeze)
            padded = np.pad(best, 1, constant_values=-np.inf)
            best = np.maximum(np.maximum(padded[:-2], padded[1:-1]), padded[2:]) + fits * letter.ink
            total += letter.ink
            x += letter.advance * SIZE * squeeze
        return float(best.max() / total)


def _ink(area: np.ndarray) -> np.ndarray:
    return np.clip(area.min(axis=2).astype(np.float32) - FLOOR, 0, None) if area.size else np.zeros((1, 1), np.float32)


def steady(frame: Frame, at: Point) -> Point | None:
    """Where the mark says to tap when it is in the middle of its way, by the line with the name. None if there is no line."""
    rows = np.flatnonzero(_ink(frame.crop_colour(AROUND.shift(*at))).max(axis=1) >= MIN_INK)
    for line in np.split(rows, np.flatnonzero(np.diff(rows) > ROW_GAP) + 1):
        if len(line) and line[0] > 0 and ROWS[0] <= line[-1] - line[0] + 1 <= ROWS[1]:
            middle = at.y + AROUND.y + (line[0] + line[-1] + 1) / 2 / SCRIPT_TO_IMAGE
            return Point(at.x, middle - NAME.y - NAME.h / 2)
    return None


def _gap(name: str) -> int:
    """The widest space inside this name. One has a blank in place of a word: "설령, 그것이       라고 해도"."""
    return max(GAP, round(max(map(len, re.findall(" +", name)), default=0) * SPACE * SIZE) + BESIDE)


def _line(frame: Frame, at: Point, gap: int = GAP) -> _Line | None:
    """What comes after more than `gap` pixels without a letter is something else."""
    ink = _ink(frame.crop_colour(NAME.shift(*at)))
    columns = np.flatnonzero(ink.max(axis=0) >= MIN_INK)
    if not len(columns):
        return None
    ends = np.flatnonzero(np.diff(columns) > gap)
    end = columns[ends[0]] if len(ends) else columns[-1]
    side = 12
    ink = cv2.copyMakeBorder(ink, 2, 2, side, side, cv2.BORDER_CONSTANT)
    return _Line(ink, int(columns[0]) + side, int(end - columns[0]) + 1)


def scores(frame: Frame, at: Point, names: Sequence[str]) -> list[tuple[float, str]]:
    """How well each name fits the row, the best first. `at` is from `steady`."""
    known = letters()
    lines = {gap: _line(frame, at, gap) for gap in {_gap(name) for name in names}}
    if any(line is None for line in lines.values()):
        return []
    return sorted(((lines[_gap(name)].score(name, known), name) for name in names if all(c == " " or c in known for c in name)),
                  reverse=True)


def read_names(frame: Frame, at: Point, names: Sequence[str]) -> list[str]:
    """The name in this row. More than one if they look too much alike, none if it is not one of `names`."""
    found = scores(frame, at, names)
    return [name for score, name in found if score >= max(MIN_SCORE, found[0][0] - MIN_LEAD)]


# -- the progress ----------------------------------------------------------------------------------
def read_done(frame: Frame, at: Point, total: int) -> int | None:
    """How many of the `total` battles are won, or None if there are not as many arrows as that."""
    area = frame.crop_colour(PROGRESS.shift(*at))
    if not area.size:
        return None
    hue, saturation, _ = cv2.split(cv2.cvtColor(area, cv2.COLOR_BGR2HSV))
    blue = (hue >= DONE_HUE[0]) & (hue <= DONE_HUE[1]) & (saturation >= DONE_SATURATION)
    grey = (area.max(axis=2) < DARK) & ~blue
    done, left = _runs(blue.all(axis=0)), _runs(grey.all(axis=0))
    if done and left and done[-1] > left[0] or len(done) + len(left) != min(total, ROOM):
        return None
    return len(done)


def _runs(used: np.ndarray) -> list[int]:
    """Where the parts of a row start that are used and wide enough."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], used.astype(np.int8), [0]))))
    return [int(start) for start, end in zip(edges[::2], edges[1::2]) if end - start >= MIN_ARROW]


# -- the quest -------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _by_name() -> dict[str, tuple[StoryBattle, ...]]:
    out: dict[str, list[StoryBattle]] = {}
    for battle in load_battles():
        out.setdefault(battle.name, []).append(battle)
    return {name: tuple(battles) for name, battles in out.items()}


def read_quest(frame: Frame, at: Point) -> NextQuest | None:
    """The quest in this row of the quest list, or None if it is not one that the story database has."""
    quests = _by_name()
    if (at := steady(frame, at)) is None:
        return None
    names = read_names(frame, at, list(quests))
    if not names:
        return None
    battles = tuple(b for name in names for b in quests[name])
    totals = {b.phases for b in battles}
    done = read_done(frame, at, totals.pop()) if len(totals) == 1 else None
    if done is not None and done < battles[0].phases:
        return NextQuest(" / ".join(names), tuple(b for b in battles if b.phase == done + 1), done + 1)
    return NextQuest(" / ".join(names), battles, None)


# -- drawing the letters ---------------------------------------------------------------------------
def open_font(size: int, weight: int, *, is_japanese: bool = False) -> Any:
    """The free font that looks like that of the game on this server"""
    from PIL import ImageFont

    font = ImageFont.truetype(str(FOLDER.parents[2] / JAPANESE_FONT) if is_japanese else FONT, size)
    font.set_variation_by_axes([weight])
    return font


def draw(folder: Path = FOLDER) -> int:
    """Draw all letters that the names of the story and of all other quests have, and return how many."""
    free = json.loads((folder / FREE_QUESTS).read_text(encoding="utf-8")) if (folder / FREE_QUESTS).exists() else []
    side = json.loads((folder / SIDE_QUESTS).read_text(encoding="utf-8")) if (folder / SIDE_QUESTS).exists() else []
    names = [*_by_name(), *(q["name"] for q in side), *(n for war in free for place in war["places"] for n in (place["name"], *(q["name"] for q in place["quests"])))]
    return write_letters(folder, names, open_font(EM, WEIGHT))


def write_letters(folder: Path, names: Iterable[str], font: Any) -> int:
    """The letters of these names, as `letters` reads them from the folder"""
    from PIL import Image, ImageDraw

    chars = sorted({c for name in names for c in name} - {" "})
    scale, side = SIZE / EM, 40
    sheet, data = np.zeros((-(-len(chars) // COLUMNS) * CELL_H, COLUMNS * CELL_W), np.uint8), []
    for i, char in enumerate(chars):
        image = Image.new("L", (EM + 2 * side + 16, round(CELL_H / scale)))
        ImageDraw.Draw(image).text((side, TOP), char, font=font, fill=255)
        big = np.array(image)
        columns = np.flatnonzero(big.max(axis=0) > 90)
        left, right = int(columns[0]), int(columns[-1]) + 1
        ink, advance = (right - left) / EM, font.getlength(char) / EM
        soft = cv2.GaussianBlur(big, (0, 0), SOFT / scale)
        edge = round(EDGE / scale)
        small = cv2.resize(soft[:, left - edge : right + edge], (_picture_width(ink), CELL_H), interpolation=cv2.INTER_AREA)
        y, x = i // COLUMNS * CELL_H, i % COLUMNS * CELL_W
        sheet[y : y + CELL_H, x : x + small.shape[1]] = small
        data.append([char, round((left - side) / EM, 4), round(ink, 4), round(advance, 4)])
    (folder / f"{LETTERS}.png").write_bytes(cv2.imencode(".png", sheet)[1].tobytes())
    (folder / f"{LETTERS}.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")
    letters.cache_clear()
    return len(chars)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="python -m harness.quest_row", description=__doc__.splitlines()[0]).parse_args(argv)
    print(f"{draw()} letters in {FOLDER}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
