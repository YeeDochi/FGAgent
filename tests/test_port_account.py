"""The files with which the app reads an account by itself."""
from __future__ import annotations

import json
import struct
from dataclasses import replace

import cv2
import numpy as np
import pytest

from harness import port_account as pa
from harness import spirit_list as sl
from harness.account_walk import _sample
from harness.face_cache import Face


@pytest.fixture
def faces(tmp_path, monkeypatch):
    """Two servants, one of them with two portraits, a craft essence with a large number, and an ember."""
    of = {"servants": [Face(2, "알트리아", "Saber", 5, "f_2.png"), Face(2, "알트리아", "Saber", 5, "f_2b.png"), Face(1, "마슈", "Shielder", 4, "f_1.png")],
          "ces": [Face(34, "컬라이더스코프", "", 5, "f_ce34.png"), Face(70001, "콜라보", "", 4, "f_ce70001.png")],
          "materials": [Face(0, "종화", "", 3, "f_m1.png"), Face(0, "별의 포우", "", 3, "f_m2.png")]}
    shade = 0
    for rows in of.values():
        for face in rows:
            shade += 20
            (tmp_path / face.file).write_bytes(cv2.imencode(".png", np.full((128, 128, 3), shade, np.uint8))[1].tobytes())
    monkeypatch.setattr(pa, "load_faces", lambda kind="servants": [(f, tmp_path / f.file) for f in of[kind]])
    return of


def test_what_the_app_gets(faces, tmp_path):
    out = tmp_path / "assets"
    (out / "Kr" / "items").mkdir(parents=True)
    (out / "Kr" / "items" / "old.png").write_bytes(b"")
    size = pa.write_assets(out)

    names = json.loads((out / "account" / "catalog.json").read_text(encoding="utf-8"))
    assert names["servants"] == [[1, "마슈", "shielder", 4, "f_1"], [2, "알트리아", "saber", 5, "f_2"]]
    assert names["ces"] == [[34, "컬라이더스코프", 5, "f_ce34"], [70001, "콜라보", 4, "f_ce70001"]]
    assert [kind for _, kind, _ in names["materials"]] == ["ember", "fou"]
    assert {p.name for p in (out / "account" / "pictures").iterdir()} == {"f_1.webp", "f_2.webp", "f_ce34.webp", "f_ce70001.webp"}
    # The numbers are places in the catalog, because they are too large themselves
    data = (out / "faces" / "ces.bin").read_bytes()
    width, height = pa.CE_SIZE
    assert data[:4] == b"FACE" and struct.unpack_from(">HBB", data, 4) == (2, width, height)
    assert [struct.unpack_from(">H", data, 8 + i * (2 + width * height * 3))[0] for i in range(2)] == [1, 2]
    assert not (out / "Kr" / "items" / "old.png").exists() and set(size) >= {"Kr/items", "Kr/account", "faces"}
    assert {key for key, _ in names["items"]} == {p.stem for p in (out / "Kr" / "items").glob("*.png")}


def test_a_page_as_text(faces):
    ember, fou = faces["materials"]
    tile = sl.Tile(0, 0, 10, 20, "gold", face=faces["servants"][0], level=80, max_level=90, skill_levels=[10, 1, 0])
    tiles = [tile, replace(tile, column=1, face=None, level=None, skill_levels=None),
             replace(tile, column=2, face=ember, material="ember", class_name="saber", level=1, max_level=1, skill_levels=None),
             replace(tile, column=3, material="np_up", skill_levels=None)]
    assert pa.tiles_text(tiles, [ember, fou], ces=False).split(" | ") == [
        "0 0 gold 80/90 10,1,0 2", "0 1 gold ?/90 - ?", "0 2 gold 1/1 - m1 ember saber", "0 3 gold 80/90 - 2 np_up"]


@pytest.mark.parametrize("width, side, left", [(1920, "right", 0), (2340, "left", 128), (2340, "middle", 210), (2340, "right", 292)])
def test_the_part_of_a_long_screen(width, side, left):
    picture = np.tile(np.arange(width, dtype=np.int32), (3, 1))
    part, at = pa._part(picture, side)
    assert at == left == part[0, 0] and part.shape[1] == 1920


def test_nothing_but_the_titles_is_kept_of_a_menu(monkeypatch):
    screen = np.full((720, 1280, 3), 77, np.uint8)
    monkeypatch.setattr(pa, "_marks", lambda picture: {"title_enhance": (1500, 60)})
    kept = pa._menu_only(screen)[:, :, 0] > 0
    h, w = _sample("title_enhance").shape
    rows, columns = np.nonzero(kept)
    assert rows.max() * 1.5 <= 60 + h // 2 + 13 and columns.min() * 1.5 >= 1500 - w // 2 - 152 and 0 < kept.mean() < 0.1
