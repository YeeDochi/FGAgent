"""The short names that stand below the servants in a battle, so that the app knows who it is when the face doesn't tell.

Some costumes look different in a battle than in all pictures of the servant, but their name is written there. As for the quests,
the app doesn't read letters: it asks for each name how well it fits (`BattleNameReader.kt`).

    python -m harness.battle_names android/app/src/main/assets     # after `harness.game_data update` has got the servants

    account/battle_names.json    every name with the collection numbers of those who have it
    faces/name_letters.bin       small pictures of their letters
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from . import quest_row
from .port_menus import LETTER_MAGIC

NAMES, LETTERS = "account/battle_names.json", "faces/name_letters.bin"
OWNED = ("normal", "heroine")  # not the bosses in the collection

# The letters have a dark edge, and the battlefield shines through behind them. These fit best on 60 names in 20 screenshots at
# 1920x1080, with grounds from black to a bright beach. The size is the same as in the quest list
SIZE, WEIGHT, STROKE, SOFT = 28, 350, 2.5, 0.8
FILL, LINE = 200, 20
TO_720, EDGE, CELL_H = 2 / 3, 3, 24  # pixels at height 720: around the ink, and of a letter with some room above and below
# A pixel at 1920x1080 is 2/3 of one at height 720, so a name begins at one of three places in a pixel. A letter that is a third off
# fits clearly less (0.56 instead of 0.64), so the pictures have every third of a row, and the app takes those that it needs
THIRDS = 3
ZOOM = 8


def names(servants: Iterable[dict[str, Any]]) -> dict[str, list[int]]:
    """Also those of single ascensions and costumes"""
    found: dict[str, set[int]] = {}
    for servant in servants:
        if servant["type"] not in OWNED or servant["collectionNo"] <= 0:
            continue
        others = servant.get("ascensionAdd", {}).get("overWriteServantBattleName") or {}
        for name in (servant["battleName"], *(name for forms in others.values() for name in forms.values())):
            found.setdefault(name.strip(), set()).add(servant["collectionNo"])
    return {name: sorted(numbers) for name, numbers in sorted(found.items()) if name}


def pack_letters(chars: Iterable[str], *, is_japanese: bool = False) -> bytes:
    """The same format as `port_menus.pack_letters`, but each picture has the letter twice: on black, and below that on white. What
    is between them is how it looks on any other ground. Each pixel of the screen has `THIRDS` rows."""
    from PIL import Image, ImageDraw

    font = quest_row.open_font(SIZE * ZOOM, WEIGHT, is_japanese=is_japanese)
    scale, side = TO_720 / ZOOM, SIZE * ZOOM // 2
    height, edge, em = round(CELL_H / scale), round(EDGE / scale), SIZE * ZOOM
    chars = sorted(set(chars) - {" "})
    parts = [LETTER_MAGIC, struct.pack(">HB", len(chars), 2 * CELL_H * THIRDS)]
    for char in chars:
        at = side, 0
        plain = Image.new("L", (4 * side, height))
        ImageDraw.Draw(plain).text(at, char, font=font, fill=255)
        columns = np.flatnonzero(np.array(plain).max(axis=0) > 90)
        left, right = int(columns[0]), int(columns[-1]) + 1
        width = round((right - left) * scale) + 2 * EDGE
        parts.append(struct.pack(">HfffB", ord(char), (left - side) / em, (right - left) / em, font.getlength(char) / em, width))
        for ground in (0, 255):
            image = Image.new("L", (4 * side, height), ground)
            ImageDraw.Draw(image).text(at, char, font=font, fill=FILL, stroke_width=round(STROKE * ZOOM), stroke_fill=LINE)
            soft = cv2.GaussianBlur(np.array(image), (0, 0), SOFT / scale)[:, left - edge : right + edge]
            parts.append(cv2.resize(soft, (width, CELL_H * THIRDS), interpolation=cv2.INTER_AREA).tobytes())
    return b"".join(parts)


def write(assets: Path, servants: list[dict[str, Any]], *, is_japanese: bool = False) -> dict[str, list[int]]:
    found = names(servants)
    rows = ",\n".join(f"{json.dumps(name, ensure_ascii=False)}:{json.dumps(numbers, separators=(',', ':'))}" for name, numbers in found.items())
    (assets / NAMES).write_text(f"{{\n{rows}\n}}\n", encoding="utf-8", newline="\n")
    (assets / LETTERS).write_bytes(pack_letters((char for name in found for char in name), is_japanese=is_japanese))
    return found


def main(argv: list[str] | None = None) -> int:
    from .game_data import servants_of

    parser = argparse.ArgumentParser(prog="python -m harness.battle_names", description=__doc__.splitlines()[0])
    parser.add_argument("assets", type=Path, help="app/src/main/assets of the app")
    found = write(parser.parse_args(argv).assets, json.loads(servants_of("KR").read_text(encoding="utf-8")))
    print(f"{len(found)} names in battles, {sum(len(numbers) > 1 for numbers in found.values())} of them of several servants")
    return 0


if __name__ == "__main__":
    sys.exit(main())
