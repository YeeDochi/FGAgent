"""The files with which the Kotlin port of the support list and the party screen is checked and recognises servants."""
from __future__ import annotations

import struct
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from harness import port_menus, quest_row
from harness import spirit_list as sl
from harness.face_cache import Face
from harness.locations import Locations
from harness.vision import Frame, load_template
from samples import needs_samples, sample_picture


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


@needs_samples
def test_both_bars_of_class_tabs_are_among_the_samples(tmp_path, capsys):
    other = tmp_path / "other.png"
    other.write_bytes(cv2.imencode(".png", np.zeros((1080, 1920, 3), np.uint8))[1].tobytes())

    assert port_menus.write_samples(tmp_path, [other]) == {"support": 2, "party": 0, "menu": 0, "battle": 0}
    assert "none of support" in capsys.readouterr().out  # another screen is left out, and said so
    rows = [line.split("\t") for line in (tmp_path / "support.tsv").read_text(encoding="utf-8").splitlines()]
    assert [(row[0], row[2], row[3]) for row in rows] == [
        ("support-tabs-story.png", "story", "caster"), ("support-tabs-covered.png", "covered", "")]
    assert all(cv2.imread(str(tmp_path / row[0])).shape == (720, 1280, 3) for row in rows)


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


def test_what_the_app_has_to_read_from_a_quest_list():
    image = np.zeros((1080, 1920, 3), np.uint8)
    part = sample_picture("quest_list_up.png")
    image[130 : 130 + part.shape[0], 880 : 880 + part.shape[1]] = part
    label = load_template("marks/close_list", "Kr")
    label = cv2.resize(np.repeat(label[:, :, None], 3, axis=2), None, fx=1.5, fy=1.5)
    image[30 : 30 + label.shape[0], 60 : 60 + label.shape[1]] = label
    frame = Frame(image, "Kr")
    at, back, quest = port_menus._menu_text(frame, Locations(frame.geo)).split("\t")
    assert at.split()[0] == "1392" and (back, quest) == ("close_list", "마슈의 특훈 1: 1000008/1")

    empty = Frame(np.zeros_like(image), "Kr")
    assert port_menus._menu_text(empty, Locations(empty.geo)) == "none\tnone\tnone"


def test_only_what_is_read_stays_on_the_picture():
    picture = np.full((720, 1280, 3), 255, np.uint8)
    kept = port_menus._keep(picture, [port_menus.Region(200, 100, 40, 20)])  # script coordinates are twice as large
    ys, xs = np.nonzero(kept[:, :, 0])
    assert (ys.min(), ys.max(), xs.min(), xs.max()) == (48, 62, 98, 122)
