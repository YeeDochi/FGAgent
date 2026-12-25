"""The mark of the next story quest on the Terminal, a map and a quest list."""
from __future__ import annotations

import numpy as np
import pytest

from harness import story_menu
from harness.vision import Frame, load_template

SHAPE = 720, 1280


def screen(*marks, label: str = "") -> Frame:
    """`marks`: x and y of the upper left corner, and how bright it is."""
    picture = np.random.default_rng(1).integers(30, 60, SHAPE, np.uint8)
    sample = load_template("marks/next", "Kr")
    for x, y, brightness in marks:
        part = picture[y : y + sample.shape[0], x : x + sample.shape[1]]
        part[:] = np.where(sample > 0, sample * brightness, part)
    if label:
        name = load_template(f"marks/{label}", "Kr")
        picture[20 : 20 + name.shape[0], 40 : 40 + name.shape[1]] = name
    return Frame(np.repeat(picture[:, :, None], 3, axis=2), "Kr")


def test_the_next_quest_is_below_its_mark():
    height, width = load_template("marks/next", "Kr").shape
    point = story_menu.next_quest(screen((900, 200, 1.0)))
    assert (point.x, point.y) == (1800 + width, 400 + height + story_menu.BELOW)


def test_the_mark_of_the_map_behind_a_list_does_not_count():
    assert story_menu.next_quest(screen((300, 100, 0.4))) is None
    behind = story_menu.next_quest(screen((300, 100, 0.4), (900, 200, 1.0)))
    assert behind == story_menu.next_quest(screen((900, 200, 1.0)))


def test_nothing_is_marked():
    assert story_menu.next_quest(screen()) is None


@pytest.mark.parametrize("label", [story_menu.CLOSE_LIST, story_menu.TO_TERMINAL])
def test_the_button_at_the_top_left(label):
    assert story_menu.way_back(screen(label=label)) == label


def test_on_the_terminal_that_button_is_not_used():
    assert story_menu.way_back(screen()) is None
