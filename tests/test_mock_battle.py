"""The mock battle in the simulator."""
import io
import json
import sys


def test_a_mock_battle_keeps_to_the_known_cost_limit(monkeypatch, tmp_path, capsys):
    """And the servant who gives way to the support does not count."""
    from harness import mock_battle

    asked = []
    monkeypatch.setattr("trismegistus.orchestrator.plan_quest_attempt", lambda *a, cost_limit, **kw: asked.append(cost_limit) or {"decision": "FIGHT"})
    roster = tmp_path / "roster.json"
    for known in (None, 64):
        roster.write_text(json.dumps({"servants": [], "_party_limit": known}), encoding="utf-8")
        monkeypatch.setattr("sys.argv", ["mock", "camelot_gawain", "--roster", str(roster)])
        monkeypatch.setattr("sys.stdout", type("Out", (io.StringIO,), {"reconfigure": lambda self, **kw: None})())
        assert mock_battle.main() == 0
        assert json.loads(sys.stdout.getvalue())["max_cost"] == known
    assert asked[0] is None and (asked[1].limit, asked[1].without_last) == (64, True)


def test_a_mock_battle_comes_with_the_advice_of_trismegistus(tmp_path):
    from harness.mock_battle import advice

    roster = tmp_path / "roster.json"
    weak = {"name": "mash", "level": 1, "np_level": 1, "skill_levels": [1, 1, 1]}
    roster.write_text(json.dumps({"servants": [weak]}), encoding="utf-8")
    told = advice(str(roster), "camelot_gawain")
    assert set(told) == {"action", "servant", "level", "ascend", "gain"} and told["gain"] >= 0
    assert (told["servant"], told["level"]) in ((None, None), ("mash", 1))
    assert advice(str(roster), "nowhere") is None
    roster.write_text(json.dumps({"servants": []}), encoding="utf-8")
    assert advice(str(roster), "camelot_gawain") is None



def test_every_boss_has_a_korean_name():
    from harness.mock_battle import KOREAN, quests

    assert {q["key"] for q in quests()} == set(KOREAN)

