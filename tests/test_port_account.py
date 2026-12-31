"""The files with which the app reads an account by itself."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import cv2
import numpy as np
import pytest

from harness import port_account as pa
from harness.face_cache import Face


@pytest.fixture
def faces(tmp_path, monkeypatch):
    """Two servants, one of them with two portraits, a craft essence with a large number, and an ember."""
    of = {"servants": [Face(2, "알트리아", "Saber", 5, "f_2.png"), Face(2, "알트리아", "Saber", 5, "f_2b.png"), Face(1, "마슈", "Shielder", 4, "f_1.png")],
          "ces": [Face(34, "컬라이더스코프", "", 5, "f_ce34.png"), Face(70001, "콜라보", "", 4, "f_ce70001.png", is_bond=True)],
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
    assert names["ces"] == [[34, "컬라이더스코프", 5, "f_ce34", 0], [70001, "콜라보", 4, "f_ce70001", 1]]
    assert [kind for _, kind, _ in names["materials"]] == ["ember", "fou"]
    assert {p.name for p in (out / "account" / "pictures").iterdir()} == {"f_1.webp", "f_2.webp", "f_ce34.webp", "f_ce70001.webp"}
    # The numbers are places in the catalog, because they are too large themselves
    data = (out / "faces" / "ces.bin").read_bytes()
    width, height = pa.CE_SIZE
    assert data[:4] == b"FACE" and struct.unpack_from(">HBB", data, 4) == (2, width, height)
    assert [struct.unpack_from(">H", data, 8 + i * (2 + width * height * 3))[0] for i in range(2)] == [1, 2]
    assert not (out / "Kr" / "items" / "old.png").exists() and set(size) >= {"Kr/items", "Kr/account", "faces"}
    assert {key for key, _ in names["items"]} == {p.stem for p in (out / "Kr" / "items").glob("*.png")}


def test_no_picture_of_the_app_gets_lost():
    """`write_assets` empties these folders of the app first, so whatever is only there would be gone."""
    app = Path(__file__).parents[1] / "android" / "app" / "src" / "main" / "assets" / "Kr"
    for folder in pa.FOLDERS:
        assert {p.name for p in (app / folder).iterdir()} <= {p.name for p in (pa.ASSETS / folder).glob("*.png")}, folder
