"""Reading which story quest is the next one from its row in the quest list."""
from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from harness import quest_row as q
from harness.geometry import SCRIPT_TO_IMAGE, Point
from harness.story_battles import load_battles
from harness.vision import Frame
from samples import sample_picture

ROW = 1040, 160  # where the samples were cut from, on a screen of 1920x1080
AT = Point(1392, 418)  # under the mark of the next quest, where the app taps for that row
SIZES = [(1280, 720), (1920, 1080), (2560, 1440)]


def real_row(name, size=(1920, 1080)):
    image = np.zeros((1080, 1920, 3), np.uint8)
    sample = sample_picture(f"{name}.png")
    image[ROW[1] : ROW[1] + sample.shape[0], ROW[0] : ROW[0] + sample.shape[1]] = sample
    return Frame(cv2.resize(image, size, interpolation=cv2.INTER_AREA), "Kr")


def drawn_row(name, done=0, left=1, off=(0, 0)):
    """A row with any name, made of the letters that the reader looks for."""
    known, image = q.letters(), np.full((720, 1280, 3), (90, 30, 30), np.uint8)
    natural = q._natural_width(name, known)
    squeeze = min(q.MAX_W / natural, 1.0)
    line = np.zeros((q.CELL_H, round(natural) + 60), np.float32)
    x = 20 - known[name[0]].left * q.SIZE
    for char in name:
        if char != " ":
            letter = known[char]
            at = round(x + letter.left * q.SIZE) - q.EDGE
            part = line[:, at : at + letter.picture.shape[1]]
            np.maximum(part, letter.picture, out=part)
        x += (q.SPACE if char == " " else known[char].advance) * q.SIZE
    line = cv2.resize(line, (round(line.shape[1] * squeeze), q.CELL_H), interpolation=cv2.INTER_AREA)[:, :, None] / 255
    area = q.NAME.shift(*AT)
    x, y = round(area.x * SCRIPT_TO_IMAGE) + off[0], round(area.y * SCRIPT_TO_IMAGE) + 3 + off[1]
    part = image[y : y + line.shape[0], x : x + line.shape[1]]
    part[:] = part * (1 - line) + 255 * line
    x, y = (round(v * SCRIPT_TO_IMAGE) for v in q.PROGRESS.shift(*AT)[:2])
    for i in range(done + left):
        image[y - 15 : y + 25, x + 5 + 26 * i : x + 23 + 26 * i] = (200, 120, 20) if i < done else (60, 60, 60)
    image[y - 15 : y + 25][(image[y - 15 : y + 25] == (90, 30, 30)).all(axis=2)] = (220, 220, 220)
    return Frame(image, "Kr")


@pytest.mark.parametrize("size", SIZES)
def test_a_real_row(size):
    quest = q.read_quest(real_row("quest_row_new", size), AT)
    assert (quest.name, quest.phase, [b.key for b in quest.battles]) == ("마슈의 특훈", 1, ["1000008/1"])


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("off", [-14, -8, 0, 4, 8])
def test_the_mark_swings_and_the_name_does_not(size, off):
    frame = real_row("quest_row_new", size)
    assert abs(q.steady(frame, Point(AT.x, AT.y + off)).y - q.steady(frame, AT).y) <= 2
    assert q.read_quest(frame, Point(AT.x, AT.y + off)).name == "마슈의 특훈"


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("mark", ["up", "down"])
def test_the_mark_and_the_row_at_both_ends_of_the_swing(size, mark):
    image = np.zeros((1080, 1920, 3), np.uint8)
    sample = sample_picture(f"quest_list_{mark}.png")
    image[130 : 130 + sample.shape[0], 880 : 880 + sample.shape[1]] = sample
    frame = Frame(cv2.resize(image, size, interpolation=cv2.INTER_AREA), "Kr")
    at = Point(AT.x, 406 if mark == "up" else 426)  # under the mark, as it was seen on these two
    quest = q.read_quest(frame, at)  # the label above the name is not taken for it
    assert (quest.name, quest.phase) == ("마슈의 특훈", 1)


@pytest.mark.parametrize("size", SIZES)
def test_a_quest_that_is_not_of_the_story(size):
    frame = real_row("quest_row_done", size)
    assert q.read_quest(frame, AT) is None
    # Two blue arrows. The sign for endless after them is as dark as three open ones
    assert q.read_done(frame, AT, 5) == 2 and q.read_done(frame, AT, 2) is None


@pytest.mark.parametrize("off", [(0, 0), (4, 0), (-3, 1)])
def test_a_row_that_stands_a_bit_elsewhere(off):
    frame, moved = real_row("quest_row_new"), Point(AT.x + off[0] / 0.75, AT.y + off[1] / 0.75)
    assert q.read_quest(frame, moved).name == "마슈의 특훈"


def test_nothing_is_read_where_there_is_no_row():
    assert q.read_quest(Frame(np.zeros((1080, 1920, 3), np.uint8), "Kr"), AT) is None
    assert q.read_quest(Frame(np.full((1080, 1920, 3), 200, np.uint8), "Kr"), AT) is None
    assert q.read_quest(real_row("quest_row_new"), Point(2500, 1400)) is None  # outside the screen


NAMES = sorted({b.name for b in load_battles()})


@pytest.mark.parametrize("part", range(4))
def test_every_name_of_the_story_is_read(part):
    """Names that only differ in "(Ⅰ)" and "(Ⅳ)" may both be possible, but the right one always is."""
    several = 0
    for name in NAMES[part::4]:
        read = q.read_names(drawn_row(name), AT, NAMES)
        assert name in read, name
        assert all(len(other) == len(name) and sum(a != b for a, b in zip(name, other)) == 1 for other in read if other != name)
        several += len(read) > 1
    assert several <= 3


def test_a_name_with_a_blank_in_it():
    name = "설령, 그것이       라고 해도"
    assert name in NAMES and q._gap(name) > q.GAP
    assert {q._gap(other) for other in NAMES if other != name} == {q.GAP}
    assert q.read_quest(drawn_row(name), AT).name == name


def test_the_battle_follows_from_the_arrows():
    quests = q._by_name()
    name = next(n for n, bs in quests.items() if len({b.key.split("/")[0] for b in bs}) == 1 and len(bs) == bs[0].phases == 4)
    for done in range(4):
        quest = q.read_quest(drawn_row(name, done, 4 - done), AT)
        assert (quest.name, quest.phase, quest.battles) == (name, done + 1, (quests[name][done],))
    quest = q.read_quest(drawn_row(name, 1, 1), AT)  # not as many as the quest has: any of them can come
    assert (quest.phase, quest.battles) == (None, quests[name])


def test_a_part_without_a_battle_has_none():
    quests = q._by_name()
    name, gap = next((n, set(range(1, bs[0].phases + 1)) - {b.phase for b in bs}) for n, bs in quests.items()
                     if len({b.key.split("/")[0] for b in bs}) == 1 and 1 < bs[0].phases < 7 and len(bs) == bs[0].phases - 1)
    phase = gap.pop()
    quest = q.read_quest(drawn_row(name, phase - 1, quests[name][0].phases - phase + 1), AT)
    assert (quest.phase, quest.battles) == (phase, ())


def test_the_letters_are_those_of_the_names():
    free = json.loads((q.FOLDER / q.FREE_QUESTS).read_text(encoding="utf-8"))
    places = [place for war in free for place in war["places"]]
    side = json.loads((q.FOLDER / q.SIDE_QUESTS).read_text(encoding="utf-8"))
    names = [*NAMES, *(s["name"] for s in side), *(p["name"] for p in places), *(quest["name"] for p in places for quest in p["quests"])]
    assert set(q.letters()) == {c for name in names for c in name} - {" "}
