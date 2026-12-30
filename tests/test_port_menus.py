"""The files with which the app recognises servants and reads the names of quests."""
from __future__ import annotations

import struct
from types import SimpleNamespace

import numpy as np
import pytest

from harness import port_menus, quest_row
from harness import spirit_list as sl
from harness.face_cache import Face


def test_the_faces_are_packed_as_the_app_reads_them():
    width, height = sl.COMPARE
    pictures = [np.full((height, width, 3), shade, np.uint8) for shade in (7, 200)]
    pictures[1][0, 0] = (1, 2, 3)
    faces = [Face(number, "A", "saber", 5, "") for number in (15, 377)]

    data = port_menus.pack_faces(SimpleNamespace(faces=faces, _parts=pictures))

    assert data[:4] == b"FACE" and struct.unpack_from(">HBB", data, 4) == (2, width, height)
    size = 2 + width * height * 3
    first, second = data[8 : 8 + size], data[8 + size :]
    assert struct.unpack_from(">H", first) == (15,) and set(first[2:]) == {7}
    assert struct.unpack_from(">H", second) == (377,) and second[2:5] == bytes((1, 2, 3)) and len(second) == size


def test_letters_are_packed_as_the_app_reads_them():
    known, data = quest_row.letters(), port_menus.pack_letters()
    magic = len(port_menus.LETTER_MAGIC)
    assert data[:magic] == port_menus.LETTER_MAGIC and struct.unpack_from(">HB", data, magic) == (len(known), quest_row.CELL_H)
    at = magic + 3
    for char, letter in known.items():
        code, left, ink, advance, width = struct.unpack_from(">HfffB", data, at)
        assert chr(code) == char and (left, ink, advance) == pytest.approx((letter.left, letter.ink, letter.advance))
        at += 15 + width * quest_row.CELL_H
    assert at == len(data)
