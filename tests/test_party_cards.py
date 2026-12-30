"""Who fights, read from the party screen and from a battle, with portraits that nobody has to download."""
from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from harness import figures, mystic_codes, party_cards
from harness import spirit_list as sl
from harness.face_cache import ORTENAUS, Face
from harness.geometry import SCRIPT_TO_IMAGE, Geometry, Region
from harness.locations import Locations
from harness.party_reader import on_screen, party_places
from harness.vision import Frame, load_template
from samples import draw_costs

LOC = Locations(Geometry(1280, 720))
SIDE = party_cards.CE_PORTRAIT


def art(seed: int, channels: int = 3) -> np.ndarray:
    """A picture with large shapes, like a portrait."""
    small = np.random.default_rng(seed).integers(1, 256, (9, 9, channels), np.uint8)
    return cv2.resize(small, (SIDE, SIDE), interpolation=cv2.INTER_CUBIC)


@pytest.fixture(scope="module")
def matcher(tmp_path_factory):
    folder, faces = tmp_path_factory.mktemp("faces"), []
    for number in range(1, 9):
        path = folder / f"{number}.png"
        path.write_bytes(cv2.imencode(".png", art(number))[1].tobytes())
        faces.append((Face(number, f"No. {number}", "saber", 5, ""), path))
    return sl.FaceMatcher(faces)


def paste(screen: np.ndarray, picture: np.ndarray, scale: float, x: float, y: float) -> None:
    picture = cv2.resize(picture, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    x, y = round(x), round(y)
    screen[y : y + picture.shape[0], x : x + picture.shape[1]] = picture


@pytest.mark.parametrize("window, scale, dx, dy", [
    (figures.CARD, 1.4, -17, 20), (figures.CARD, 1.6, 11, 45), (figures.BATTLE, 1.15, 20, -170),
    (figures.CARD, 2.0, -24, 44)])  # Asterios
def test_a_servant_is_found_wherever_the_picture_is(matcher, window, scale, dx, dy):
    screen = np.full((720, 1280, 3), 40, np.uint8)
    paste(screen, art(5), scale, 400 + dx, 300 + dy)
    seen = figures.find(matcher, screen, 400, 300, window)
    assert seen.face.collection_no == 5 and seen.sure(window)


def test_somebody_without_a_portrait_is_nobody(matcher):
    screen = np.full((720, 1280, 3), 40, np.uint8)
    paste(screen, art(77), 1.5, 400, 330)
    assert not figures.find(matcher, screen, 400, 300, figures.CARD).sure(figures.CARD)


def party_screen(servants: dict[int, int], ces: dict[int, int], limit_broken=(), mystic_code: str = "", code_up: int = 0) -> Frame:
    screen = np.full((720, 1280, 3), 40, np.uint8)

    def put(picture: np.ndarray, area: Region) -> None:
        x, y = round(area.x * SCRIPT_TO_IMAGE), round(area.y * SCRIPT_TO_IMAGE)
        part = screen[y : y + picture.shape[0], x : x + picture.shape[1]]
        part[:] = np.where(picture[:, :, None] > 0, picture[:, :, None], part) if picture.ndim == 2 else picture

    for slot, number in servants.items():
        card = LOC._party_card(slot, 0, party_cards.CARD_TOP, 0, 0)
        paste(screen, art(number), 1.5, card.x * SCRIPT_TO_IMAGE - 10, card.y * SCRIPT_TO_IMAGE + 25)
    for slot, number in ces.items():
        area = LOC._party_card(slot, *party_cards.CE_STRIP)
        w, h = (round(v * SCRIPT_TO_IMAGE) for v in area[2:])
        portrait = cv2.resize(art(number, 1), None, fx=1.5, fy=1.5)
        put(np.maximum(portrait[60 : 60 + h, 40 : 40 + w], 1), area)
    star = load_template("marks/limit_break", "Kr")
    for slot in limit_broken:
        put(star, LOC._party_card(slot, *party_cards.STAR))
    if mystic_code:
        code = Region(40, 1288, 140, 140).shift(0, -code_up)
        put(mystic_codes.samples()[f"{mystic_code}+female"], code)
        put(load_template("marks/party_mystic_code", "Kr"), code.shift(170, 16))
    draw_costs(screen, LOC, servants)
    return Frame(screen, "Kr")


def test_the_whole_party_is_read(matcher, monkeypatch):
    monkeypatch.setattr(party_cards, "party_places", lambda frame, loc: [0, 1, 2, 5])
    monkeypatch.setattr(party_cards, "ce_portraits", lambda: {
        ("kaleidoscope", "kaleidoscope_mlb"): art(101, 1), (None, "golden_sumo"): art(102, 1)})
    frame = party_screen({0: 3, 1: 1, 2: 77, 5: 8}, {0: 101, 1: 101, 2: 102, 5: 103}, limit_broken=(1,), mystic_code="chaldea")

    seen = party_cards.read_members(frame, LOC, matcher)

    assert [(m.slot, m.face and m.face.collection_no) for m in seen] == [(0, 3), (1, 1), (2, None), (5, 8)]
    # The simulator does not know the third one before all limit breaks, and the last one not at all
    assert [m.ce for m in seen] == ["kaleidoscope", "kaleidoscope_mlb", None, None]
    assert party_cards.read_mystic_code(frame, LOC) == "chaldea"
    assert party_cards.read_mystic_code(party_screen({}, {}), LOC) is None


@pytest.mark.parametrize("up", [0, 24, 50])
def test_places_are_measured_from_what_is_on_the_screen(up):
    frame = party_screen({1: 1}, {}, mystic_code="combat_uniform", code_up=up)
    assert party_cards.read_mystic_code(frame, LOC) == "combat_uniform"
    screen = np.full((720, 1280, 3), 40, np.uint8)
    draw_costs(screen, LOC.with_party_up(up), [4])
    assert on_screen(Frame(screen, "Kr"), LOC).party_up == up and on_screen(party_screen({}, {}), LOC) is None
    assert party_places(party_screen({}, {}), LOC) == []


NEW_MASH = min(ORTENAUS)


def test_the_pictures_for_the_app(monkeypatch, tmp_path):
    from harness import port_menus

    monkeypatch.setattr(port_menus, "ce_portraits", lambda: {
        ("kaleidoscope", "kaleidoscope_mlb"): art(101, 1), (None, "golden_sumo"): art(102, 1)})
    assert port_menus.write_pictures(tmp_path) == len(list(tmp_path.rglob("*.png")))
    assert {p.name for p in (tmp_path / "ces").iterdir()} == {"kaleidoscope+kaleidoscope_mlb.png", "+golden_sumo.png"}
    assert (tmp_path / "marks" / "next.png").is_file() and (tmp_path / "mystic_codes" / "chaldea+female.png").is_file()


def test_the_faces_of_mash_are_told_apart_for_the_app():
    from harness import port_menus

    faces = [Face(1, "Mash", "shielder", 3, name) for name in ("f_8001000.png", NEW_MASH)]
    data = port_menus.pack_faces(SimpleNamespace(faces=faces, _parts=[np.zeros((29, 40, 3), np.uint8)] * 2))
    size = 2 + 40 * 29 * 3
    assert [int.from_bytes(data[8 + i * size : 10 + i * size], "big") for i in range(2)] == [port_menus.FIRST_FORM | 1, 1]
