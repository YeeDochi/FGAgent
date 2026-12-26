"""Picking a support by its craft essence, on a drawn support list."""
import json

import cv2
import numpy as np
import pytest

from harness import support_ces
from harness.config import ConfigError
from harness.geometry import Point
from harness.support_ces import CeFilter, is_mlb, support_rows
from harness.vision import Frame, locations_for
from test_harness import FakeWorld, navigate, support_image

SIZES = [(1280, 720), (1920, 1080), (2400, 1080)]


@pytest.fixture
def pictures(tmp_path, monkeypatch):
    """Icons of the craft essences No. 1 to 6 in a cache of their own."""
    rng = np.random.default_rng(5)
    art = {n: cv2.resize(rng.integers(0, 256, (16, 16), np.uint8), (128, 128), interpolation=cv2.INTER_CUBIC) for n in range(1, 7)}
    (tmp_path / "kr" / "faces").mkdir(parents=True)
    rows = []
    for n, image in art.items():
        cv2.imwrite(str(tmp_path / "kr" / "faces" / f"f_{n}.png"), image)
        rows.append({"collectionNo": n, "name": f"CE {n}", "rarity": 5, "face": f"https://x/f_{n}.png", "type": "servantEquip"})
    (tmp_path / "kr" / "basic_equip.json").write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setattr(support_ces.CeFilter.__init__, "__defaults__", (False, tmp_path))
    return art


class CeWorld(FakeWorld):
    """Supports with a craft essence: `ces` has (number, limit broken) for each of them, or None."""

    def __init__(self, art, ces, size=(1920, 1080), scale=1.2, **kw):
        super().__init__(size, **kw)
        self.art, self.ces, self.zoom = art, ces, scale

    def _paste(self, img, icon, x, y):
        super()._paste(img, icon, x, y)
        if not any(icon is s for s in self.supports):
            return
        ce = self.ces[next(i for i, s in enumerate(self.supports) if icon is s)]
        area = self.loc.support_ce(y)
        strip = np.full((42, 156), 70, np.uint8)
        if ce:
            big = cv2.resize(self.art[ce[0]], None, fx=self.zoom, fy=self.zoom, interpolation=cv2.INTER_CUBIC)
            part = big[40:82, max(0, big.shape[1] // 2 - 78) :][:, :156]
            strip[:, : part.shape[1]] = part
        super()._paste(img, strip, area.x, area.y)

    def tap(self, x, y):
        """The game takes a tap anywhere on a support."""
        for _, row in self._rows() if self.mode == "support" else ():
            area = self.loc.support_row(row)
            if np.hypot(*np.subtract((x, y), self.geo.to_screen(area.center))) < 12:
                x, y = self.geo.to_screen(Point(self.loc.support_list.x + 130, row + 70))
                break
        super().tap(x, y)

    def screenshot(self):
        full = super().screenshot()
        size = round(22 * 2 * self.geo.scale)
        image, mask = (cv2.resize(i, (size, size), interpolation=cv2.INTER_LINEAR) for i in support_ces._star())
        for i, y in self._rows() if self.mode == "support" else ():
            if self.ces[i] and self.ces[i][1] and 340 <= y <= 1090:
                area = self.loc.support_ce_star(y)
                left, top = self.geo.to_screen(Point(area.x + 18, area.y + 16))
                spot = full[top : top + size, left : left + size]
                spot[mask > 127] = image[mask > 127]
        return full


def pick(world, **support):
    nav = navigate(world, support={"max_scrolls": 3, "max_refreshes": 0, **support})
    nav.ex.frame()
    return nav._select_support()


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("scale", [0.95, 1.2, 1.65])
def test_picks_the_support_with_the_craft_essence(pictures, size, scale):
    ces = {0: (1, True), 1: None, 2: (2, False), 3: (3, True), 4: (2, True)}
    world = CeWorld(pictures, ces, size, scale, lists=[(0, 1, 2, 3, 4)])
    assert pick(world, ces=[2, 6]) and world.log[-1] == "all:2"
    world = CeWorld(pictures, ces, size, scale, lists=[(0, 1, 2, 3, 4)])
    assert pick(world, ces=[2, 6], ces_mlb=True) and world.log[-1] == "all:4"


def test_nobody_has_it(pictures):
    world = CeWorld(pictures, {0: (1, True), 1: None}, lists=[(0, 1)])
    assert not pick(world, ces=[4]) and world.mode == "support"


def test_rows_and_stars(pictures):
    world = CeWorld(pictures, {0: (1, True), 1: (2, False)}, lists=[(0, 1)])
    frame = Frame(world.screenshot(), "Kr")
    loc = locations_for(frame)
    rows = support_rows(frame, loc)
    assert rows == pytest.approx([460, 860], abs=4) and [is_mlb(frame, loc, y) for y in rows] == [True, False]
    found = [CeFilter([1, 2, 3]).which(frame.crop(loc.support_ce(y))) for y in rows]
    assert found == [1, 2]


def test_together_with_a_picture_of_the_servant(pictures, tmp_path):
    ces = {i: (1, True) if i in (0, 2) else (2, True) for i in range(4)}
    world = CeWorld(pictures, ces, lists=[(0, 1, 2, 3)])
    path = support_image(world, 2, tmp_path / "s.png")
    assert pick(world, mode="template", template_path=path, ces=[1]) and world.log[-1] == "all:2"
    world = CeWorld(pictures, ces, lists=[(0, 1, 2, 3)])
    assert not pick(world, mode="template", template_path=path, ces=[2])


@pytest.mark.parametrize("wrong", [["1"], [0], [True], 5, [1.0]])
def test_wrong_numbers_in_the_config(wrong):
    with pytest.raises(ConfigError, match="support.ces"):
        navigate(FakeWorld(), support={"ces": wrong})


def test_a_craft_essence_without_a_picture(pictures):
    with pytest.raises(ConfigError, match="No. 77"):
        navigate(FakeWorld(), support={"ces": [1, 77]})
