"""Samples for checking the Kotlin port in FGA against this harness."""
from __future__ import annotations

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from harness.port_samples import main, masked, small
from harness.vision import ASSETS, Frame, locations_for
from samples import needs_samples
from test_battle_ocr import HUD, background, draw_hud
from test_harness import save_png


@needs_samples  # the portraits that the servants on the cards are compared with
def test_sample_has_the_reading_and_nothing_else_of_the_screen(tmp_path):
    screen = draw_hud(background(), HUD)
    save_png(tmp_path / "turn.png", screen)
    out = tmp_path / "samples"
    assert main([str(out), str(tmp_path / "turn.png")]) == 0

    columns = (out / "expected.tsv").read_text(encoding="utf-8").rstrip("\n").split("\t")
    name, layout, reading, skills, cards, owners, counter, battle = columns
    assert name == "turn.png"
    assert layout == "0 148 1158 784 1158 1418 1158 2300 1200 1624"
    empty = "EnemyGauge(present=false, targeted=false, breaks=null, charge=null, maxCharge=null)"
    assert reading == (f"BattleHud(allyHp=[15175, 987, 12340], allyNp=[0, 68, 300], enemyHp=[null, 1234567, 890], "
                       f"enemies=[{empty}, {empty}, {empty}], stars=47, wave=null)")  # the battle menu is not drawn

    picture = cv2.imdecode(np.fromfile(out / name, np.uint8), cv2.IMREAD_COLOR)
    assert picture.shape == (720, 1280, 3)
    assert not picture[180:370].any()  # names of supports and servants, and everything that moves
    assert not picture[370:530, :900].any()

    assert (skills, cards) == (" ".join(["none"] * 9), "null")  # none are drawn
    assert len(owners.split()) == 5  # says nothing without cards
    assert counter == "new" and battle.startswith("turn 1 wave 1/1 target 0 stars 47 | 15175 0% [99, 99, 99] | 987 68% ")
    assert (out / "battle.json").read_bytes() == (ASSETS.parent / "config.example.json").read_bytes()


@needs_samples
def test_battle_goes_on_from_picture_to_picture(tmp_path):
    for i, hp in enumerate((9000, 8000)):
        save_png(tmp_path / f"{i}.png", draw_hud(background(), replace(HUD, ally_hp=[hp, 987, 12340])))
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"party": ["arcueid"], "waves": [[{"name": "A", "class_name": "saber", "max_hp": 5000}]] * 2}))
    assert main([str(tmp_path / "out"), "--config", str(config), str(tmp_path / "0.png"), str(tmp_path / "1.png")]) == 0
    lines = (tmp_path / "out/expected.tsv").read_text(encoding="utf-8").splitlines()
    assert [line.split("\t")[6] for line in lines] == ["new", "same"]  # the counter can't be read, but it did not change
    assert [line.split("\t")[7].split(" | ")[:2] for line in lines] == [
        ["turn 1 wave 1/2 target 0 stars 47", "9000 0% [99, 99, 99]"], ["turn 2 wave 1/2 target 0 stars 47", "8000 0% [99, 99, 99]"]]


def test_picture_of_fgas_size_is_not_scaled_again():
    screen = background()[:720, :1280]
    assert small(screen) is not None and np.array_equal(small(screen), screen)


def test_mask_keeps_what_is_read():
    picture = small(draw_hud(background(), HUD))
    loc = locations_for(Frame(picture, "Kr"))
    for area in (loc.ally_hp(0), loc.ally_np(2), loc.enemy_hp(1), loc.star_total, loc.enemy_icon(2)):
        assert np.array_equal(Frame(masked(picture, loc), "Kr").crop_bgr(area), Frame(picture, "Kr").crop_bgr(area))


def test_two_pictures_of_one_name_are_refused(tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        save_png(tmp_path / folder / "turn.png", background())
    with pytest.raises(SystemExit):
        main([str(tmp_path / "out"), str(tmp_path / "a/turn.png"), str(tmp_path / "b/turn.png")])
