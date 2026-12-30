"""The accounts with which the app checks that it decides like the PC."""
from __future__ import annotations

import numpy as np
import pytest

from trismegistus import trismegistus_v2 as tm
from harness import port_growth as pg
from harness.growth import decide
from fake_screens import needs_faces


@pytest.fixture(scope="module")
def few():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pg, "QUESTS", 0)  # only the bosses
        return pg.samples()


@needs_faces
def test_accounts_are_possible(few):
    assert len(few) >= 10 and len({row["quest"] for row in few}) == len(few)
    for row in few:
        assert all(1 <= s["level"] <= s["maxLevel"] and all(s["skills"][k - 1] == 1 for k in s["locked"]) for s in row["servants"])
        assert set(row["candidates"]) <= {s["number"] for s in row["servants"]} and len(row["candidates"]) <= tm.CANDIDATE_SLOTS


@needs_faces
def test_the_answer_is_that_of_the_model(few):
    for row in few:
        obs, mask = np.array(row["obs"], np.float32), np.array(row["mask"], np.float32)
        assert (len(obs), len(mask)) == (242, 42) and mask[row["action"]] == 1
        assert decide(obs, mask) == row["action"]  # also after rounding
        assert (row["servant"] is not None) == (row["name"] in ("LEVEL_UP", "SKILL_UP"))


def test_locked_skills_and_items_get_into_the_file_of_the_harness():
    roster = pg._roster({"servants": [{"number": 1, "level": 5, "maxLevel": 40, "np": 1, "skills": [2, 1, 1], "locked": [3]}],
                         "items": {"proof": 7}, "ces": [], "embers": 0, "qp": 1, "limit": None})
    [servant] = roster["servants"]
    assert servant["_locked_skills"] == [3] and servant["_max_level"] == 40 and roster["_items"] == [{"key": "proof", "count": 7}]


@needs_faces
def test_there_are_samples_with_materials(few):
    for row in few:
        assert len(row["bestSkills"]) == len(row["candidates"]) and len(row["rated"]) == len(row["pickups"])
        assert (row["skill"] is not None) == (row["name"] == "SKILL_UP") and (row["materials"] or not row["classes"])
    assert any(any(row["bestSkills"]) for row in few) and any(row["classes"] for row in few)
