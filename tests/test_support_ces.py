"""Finding the supports with a craft essence, on a drawn support list."""
import json

import cv2
import numpy as np
import pytest

from fake_screens import Canvas
from harness import support_ces
from harness.geometry import Point
from harness.support_ces import CeFilter, is_mlb, support_rows
from harness.vision import Frame, load_template, locations_for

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


class SupportList:
    """Supports with a craft essence: (number, limit broken) for each of them from the top, or None."""

    def __init__(self, art, ces, size=(1920, 1080), scale=1.2, scroll=0):
        canvas = Canvas(size)
        loc, geo = canvas.loc, canvas.geo
        self.rows = [460 + 400 * i - scroll for i in range(len(ces))]
        shown = [(y, ce) for y, ce in zip(self.rows, ces) if 340 <= y <= 1200]
        for y, ce in shown:
            canvas.paste(load_template("support_region_tool", "Kr"), loc.support_setup_button.x + 60, y)
            strip = np.full((42, 156), 70, np.uint8)
            if ce:
                big = cv2.resize(art[ce[0]], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                part = big[40:82, max(0, big.shape[1] // 2 - 78) :][:, :156]
                strip[:, : part.shape[1]] = part
            area = loc.support_ce(y)
            canvas.paste(strip, area.x, area.y)
        image, width = canvas.image, round(22 * 2 * geo.scale)
        star, mask = (cv2.resize(i, (width, width), interpolation=cv2.INTER_LINEAR) for i in support_ces._star())
        for y, ce in shown:
            if ce and ce[1] and y <= 1090:
                area = loc.support_ce_star(y)
                left, top = geo.to_screen(Point(area.x + 18, area.y + 16))
                spot = image[top : top + width, left : left + width]
                spot[mask > 127] = star[mask > 127]
        self.frame = Frame(image, "Kr")
        self.loc = locations_for(self.frame)

    def with_ce(self, numbers, mlb=False):
        """Which supports have one of these"""
        found = CeFilter(numbers, mlb).rows(self.frame, self.loc)
        return [min(range(len(self.rows)), key=lambda i: abs(self.rows[i] - y)) for y in found]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("scale", [0.95, 1.2, 1.65])
def test_finds_the_supports_with_the_craft_essence(pictures, size, scale):
    ces = [(1, True), None, (2, False), (3, True), (2, True)]
    top, bottom = (SupportList(pictures, ces, size, scale, scroll) for scroll in (0, 1200))
    assert (top.with_ce([2, 6]), bottom.with_ce([2, 6])) == ([], [4])
    middle = SupportList(pictures, ces, size, scale, 800)
    assert (middle.with_ce([2, 6]), middle.with_ce([2, 6], mlb=True), middle.with_ce([3])) == ([2], [], [3])
    assert bottom.with_ce([2, 6], mlb=True) == [4]


def test_nobody_has_it(pictures):
    assert SupportList(pictures, [(1, True), None]).with_ce([4]) == []


def test_rows_and_stars(pictures):
    seen = SupportList(pictures, [(1, True), (2, False)])
    frame, loc = seen.frame, seen.loc
    rows = support_rows(frame, loc)
    assert rows == pytest.approx([460, 860], abs=4) and [is_mlb(frame, loc, y) for y in rows] == [True, False]
    found = [CeFilter([1, 2, 3]).which(frame.crop(loc.support_ce(y))) for y in rows]
    assert found == [1, 2]


def test_a_craft_essence_without_a_picture(pictures):
    with pytest.raises(FileNotFoundError, match="No. 77"):
        CeFilter([1, 77])
