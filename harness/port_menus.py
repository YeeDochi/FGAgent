"""The pictures that the app needs to read the menus of the game.

    python -m harness.port_menus faces OUT.bin
    python -m harness.port_menus letters OUT.bin
    python -m harness.port_menus pictures ASSETS/Kr

`faces` packs the portraits of `face_cache` at the size at which they are compared, so the app can tell who a support is.
With new servants, make a new file and put it into the folder of the app.

`letters` packs those of the names of story quests, which `quest_row` needs to tell which one comes.

`pictures` writes the templates that FGA does not have, and the portraits of the craft essences that the simulator knows.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

import cv2
import numpy as np

from . import quest_row
from . import spirit_list as sl
from .party_cards import ce_portraits
from .vision import ASSETS

MAGIC, LETTER_MAGIC = b"FACE", b"LTRS"
FIRST_FORM = 0x8000


def pack_faces(matcher: sl.FaceMatcher) -> bytes:
    """MAGIC, count, width, height, then for each face the collection number and its pixels (BGR), all big-endian. The highest
    bit of the number marks a servant who fights with other skills than with their other faces (`Face.spec`)."""
    width, height = sl.COMPARE
    parts = [MAGIC, struct.pack(">HBB", len(matcher.faces), width, height)]
    for face, picture in zip(matcher.faces, matcher._parts):
        number = face.collection_no | (FIRST_FORM if face.spec != str(face.collection_no) else 0)
        parts += [struct.pack(">H", number), picture.tobytes()]
    return b"".join(parts)


def pack_letters(folder: Path = quest_row.FOLDER) -> bytes:
    """LETTER_MAGIC, count, height, then for each letter: itself (UTF-16), `left`, `ink` and `advance` of `quest_row.Letter`,
    width, and its pixels. All big-endian."""
    letters = quest_row.letters(folder)
    parts = [LETTER_MAGIC, struct.pack(">HB", len(letters), quest_row.CELL_H)]
    for char, letter in letters.items():
        parts += [struct.pack(">HfffB", ord(char), letter.left, letter.ink, letter.advance, letter.picture.shape[1]),
                  letter.picture.astype(np.uint8).tobytes()]
    return b"".join(parts)


def write_pictures(out: Path) -> int:
    """Into the folder of the app for the Korean server. Returns how many."""
    files = {file.relative_to(ASSETS / "Kr"): file.read_bytes()
             for file in (*(ASSETS / "Kr").glob("*_close.png"),
                          *(ASSETS / "Kr" / f"{name}.png" for name in ("start_battle", "start_question", "start_scene_question", "start_yes", "touch_screen")),
                          *(ASSETS / "Kr" / "marks").glob("*.png"), *(ASSETS / "Kr" / "mystic_codes").glob("*.png"))}
    # The name says what it is before and after all limit breaks. The simulator does not know all of them before.
    files |= {Path("ces") / f"{before or ''}+{after}.png": cv2.imencode(".png", portrait)[1].tobytes()
              for (before, after), portrait in ce_portraits().items()}
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    return len(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_menus", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    faces = commands.add_parser("faces", help="pack the portraits for the app")
    faces.add_argument("out", type=Path)
    letters = commands.add_parser("letters", help="pack the letters of quest names for the app")
    letters.add_argument("out", type=Path)
    pictures = commands.add_parser("pictures", help="write the templates and craft essences for the app")
    pictures.add_argument("out", type=Path, help="the folder `Kr` in the assets of the app")
    args = parser.parse_args(argv)
    if args.command == "faces":
        data = pack_faces(sl.default_matcher())
        args.out.write_bytes(data)
        print(f"{struct.unpack('>H', data[4:6])[0]} faces, {len(data) / 1e6:.1f} MB: {args.out}")
    elif args.command == "letters":
        data = pack_letters()
        args.out.write_bytes(data)
        print(f"{struct.unpack('>H', data[4:6])[0]} letters, {len(data) / 1e3:.0f} kB: {args.out}")
    else:
        print(f"{write_pictures(args.out)} pictures: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
