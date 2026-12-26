"""harness/port_story.py: what the app is compared with."""
import json

import pytest

from harness import port_story
from harness.config import parse_config
from harness.story_battles import load_battles
from simulator.quests import load_quest

BATTLES = {b.key: b for b in load_battles()}


def test_what_the_model_sees_of_a_boss():
    """Break bars and ATK are what no model input had before `token_v1`."""
    key = next(k for k, b in BATTLES.items() if any(len(e.break_bars) == 2 for e in b.waves[0].front.values()))
    first, second = port_story.cases(BATTLES[key], parse_config(port_story.CONFIG))[:2]
    place, boss = next((i, e) for i, e in enumerate(BATTLES[key].waves[0].front.values()) if len(e.break_bars) == 2)
    real = next(e for e in load_quest(key)[0] if e.break_bars == tuple(boss.break_bars))
    left, sum_left, _, atk = first["expected"][4 + 17 * place :][:4]
    assert left == pytest.approx(2 / 3, abs=1e-4) and sum_left == pytest.approx(min(sum(boss.break_bars) / 1e6, 1), abs=1e-4)
    assert atk == pytest.approx(min(real.atk / 20000, 1), abs=1e-4)
    assert second["expected"][4 + 17 * place] == pytest.approx(1 / 3, abs=1e-4)


def test_file(tmp_path):
    assert port_story.main([str(tmp_path), "--every", "600"]) == 0
    data = json.loads((tmp_path / "story_enemies.json").read_text(encoding="utf-8"))
    assert [b["key"] for b in data["battles"]][-1] == "config" and len(data["battles"]) == 3
    assert all(len(look["expected"]) == 4 + 3 * 17 for b in data["battles"] for look in b["looks"])
