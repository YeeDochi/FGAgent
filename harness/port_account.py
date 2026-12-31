"""The pictures and names that the app needs for its account scan.

    python -m harness.port_account assets OUT            (OUT: android/app/src/main/assets)

It writes
    account/catalog.json    names, classes and rarities of servants, craft essences, embers and items
    account/costs.json      what each ascension and each level of a skill takes
    account/pictures/       small portraits, one for each servant and craft essence, for the page of the account
    faces/ces.bin, faces/materials.bin      portraits to recognise them, as `port_menus faces` packs those of the servants
    Kr/account, Kr/list_badges, Kr/item_digits, Kr/card_digits, Kr/detail_digits, Kr/items, Kr/daily     templates of the menus and lists
With new servants or craft essences, download them with `harness.face_cache` and run this again.
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import sys
from collections.abc import Iterable
from pathlib import Path

import cv2
import numpy as np

from . import spirit_list as sl
from .face_cache import Face, load_faces
from .item_list import item_names
from .materials import _costs
from .port_menus import MAGIC
from .vision import ASSETS

CE_SIZE = 27, 20  # of the 2,200 craft essences. No two are as much alike as the faces of servants are
SERVANT_PICTURE, CE_PICTURE = 128, 96
QUALITY = 70
FOLDERS = "account", "list_badges", "list_digits", "item_digits", "card_digits", "detail_digits", "items", "daily"


def _read(path: Path, flag: int = cv2.IMREAD_COLOR) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), flag)


def pack(faces: list[tuple[int, Path]], size: tuple[int, int]) -> bytes:
    """In the form of `port_menus.pack_faces`, with any number for each picture."""
    parts = [MAGIC, struct.pack(">HBB", len(faces), *size)]
    for number, path in faces:
        parts += [struct.pack(">H", number), cv2.resize(_read(path)[sl.FACE_PART], size, interpolation=cv2.INTER_AREA).tobytes()]
    return b"".join(parts)


def _first_faces(kind: str) -> dict[int, tuple[Face, Path]]:
    """Collection number -> its first portrait, which the page shows"""
    out: dict[int, tuple[Face, Path]] = {}
    for face, path in load_faces(kind=kind):
        out.setdefault(face.collection_no, (face, path))
    return dict(sorted(out.items()))


def catalog(servants: dict[int, tuple[Face, Path]], ces: dict[int, tuple[Face, Path]], materials: list[tuple[Face, Path]]) -> str:
    """One line for each, so that changes can be read."""
    def rows(name: str, values: list[list]) -> str:
        return f'"{name}":[\n' + ",\n".join(json.dumps(v, ensure_ascii=False, separators=(",", ":")) for v in values) + "\n]"

    return "{" + ",\n".join([
        rows("servants", [[n, f.name, f.class_name.lower(), f.rarity, f.file.removesuffix(".png")] for n, (f, _) in servants.items()]),
        rows("ces", [[n, f.name, f.rarity, f.file.removesuffix(".png"), int(f.is_bond)] for n, (f, _) in ces.items()]),
        rows("materials", [[f.name, "fou" if "포우" in f.name else "ember", f.rarity] for f, _ in materials]),
        rows("items", [[key, name] for key, name in item_names().items()]),
    ]) + "}\n"


def costs(numbers: Iterable[int]) -> str:
    """One line for each servant: its ascensions, then the levels of a skill. A cost is QP, then the place of an item in "items" and
    how many of it, and so on. The first item stands for all that have no picture."""
    items: dict[str, int] = {"": 0}
    rows = []
    for number in numbers:
        steps = [[[cost.qp, *(v for key, n in cost.items for v in (items.setdefault(key, len(items)), n))] for cost in kind] for kind in _costs(number)]
        rows.append(f'"{number}":{json.dumps(steps, separators=(",", ":"))}')
    return f'{{"items":{json.dumps(list(items), separators=(",", ":"))},\n"servants":{{\n' + ",\n".join(rows) + "\n}}\n"


def write_assets(out: Path) -> dict[str, float]:
    """Returns the size of what was written, in MB."""
    servants, ces, materials = _first_faces("servants"), _first_faces("ces"), load_faces(kind="materials")
    files = {
        "account/catalog.json": catalog(servants, ces, materials).encode(),
        "account/costs.json": costs(servants).encode(),
        # The number is the place in the catalog: craft essences of collaborations have too large ones, and materials none
        "faces/ces.bin": pack([(n, path) for n, (_, path) in enumerate(ces.values(), start=1)], CE_SIZE),
        "faces/materials.bin": pack([(n, path) for n, (_, path) in enumerate(materials, start=1)], sl.COMPARE)}
    for faces, side in ((servants, SERVANT_PICTURE), (ces, CE_PICTURE)):
        for face, path in faces.values():
            picture = cv2.resize(_read(path), (side, side), interpolation=cv2.INTER_AREA)
            files[f"account/pictures/{Path(face.file).stem}.webp"] = cv2.imencode(
                ".webp", picture, [cv2.IMWRITE_WEBP_QUALITY, QUALITY])[1].tobytes()
    for folder in FOLDERS:
        shutil.rmtree(out / "Kr" / folder, ignore_errors=True)
        files |= {f"Kr/{folder}/{p.name}": p.read_bytes() for p in (ASSETS / folder).glob("*.png")}
    shutil.rmtree(out / "account" / "pictures", ignore_errors=True)
    size: dict[str, float] = {}
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
        folder = Path(name).parent.as_posix()
        size[folder] = size.get(folder, 0) + len(data) / 1e6
    return size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m harness.port_account", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    assets = commands.add_parser("assets", help="pictures and names for the app")
    assets.add_argument("out", type=Path, help="app/src/main/assets of the app")
    for folder, size in write_assets(parser.parse_args(argv).out).items():
        print(f"{size:6.2f} MB  {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
