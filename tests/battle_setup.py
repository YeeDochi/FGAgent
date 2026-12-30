"""Checks a deck of the web advisor as the app reads it (`BattleSetup.kt` and its `BattlePlan`)."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from sheba.servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, MYSTIC_CODES


def read_setup(data: dict[str, Any]) -> SimpleNamespace:
    """What the app takes from it. It ignores names that it does not know, and so does this."""
    party = data["party"]
    setup = SimpleNamespace(party=party, **{key: data.get(key, []) for key in ("np_levels", "skill_levels", "append2", "append5", "ces")},
                            mystic_code=data.get("mystic_code", ""), waves=data["waves"], choice_skills=data.get("choice_skills", {}))
    assert 1 <= len(party) <= 6 and all(find_servant(name) for name in party)
    for levels, least, most in ((setup.np_levels, 1, 5), (setup.append2, 0, 10), (setup.append5, 0, 10)):
        assert len(levels) in (0, len(party)) and all(type(n) is int and least <= n <= most for n in levels)
    assert len(setup.skill_levels) in (0, len(party))
    assert all(len(levels) == 3 and all(type(n) is int and 1 <= n <= 10 for n in levels) for levels in setup.skill_levels)
    assert len(setup.ces) in (0, len(party)) and all(not key or key in CRAFT_ESSENCES for key in setup.ces)
    assert not setup.mystic_code or setup.mystic_code in MYSTIC_CODES
    assert set(setup.choice_skills) <= set(party)
    for wave in setup.waves:
        assert 1 <= len(wave) <= 3
        for enemy in wave:
            assert type(enemy["max_hp"]) is int and type(enemy.get("charge_max", 3)) is int
            assert all(type(hp) is int for hp in enemy.get("break_bars", [])) and type(enemy.get("np_aoe", False)) is bool
            assert isinstance(enemy.get("name", ""), str) and isinstance(enemy.get("class_name", ""), str)
    return setup
