import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from sheba import deck_builder as db
from trismegistus import orchestrator as orc
from server.advisor import DEFAULT_MODEL
from harness import roster_scanner as rs
from harness.__main__ import main
from harness.party_reader import PartySlotRead
from simulator import SERVANT_POOL

QUEST = "camelot_gawain"
KOYAN = "Koyanskaya of Light"
needs_model = pytest.mark.skipif(not (db.DATA_PATH.parents[1] / DEFAULT_MODEL).exists(), reason="no ONNX model")


def empty(*servants, ces=()):
    return {"version": 1, "updated_at": "", "servants": list(servants), "ces": list(ces)}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


# -- the file ----------------------------------------------------------------------------------
def test_save_and_load(tmp_path):
    path = tmp_path / "a" / "b" / "roster.json"
    roster = empty({"name": "Mélusine", "level": 90}, ces=["black_grail"])
    rs.save_roster(path, roster)
    assert rs.load_roster(path) == roster and roster["version"] == 1
    assert datetime.fromisoformat(roster["updated_at"]).microsecond == 0
    assert "Mélusine" in path.read_text(encoding="utf-8") and list(path.parent.iterdir()) == [path]


def test_a_failed_save_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "roster.json"
    rs.save_roster(path, empty({"name": "waver"}))
    before = path.read_bytes()

    def fail(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(rs.os, "replace", fail)
    with pytest.raises(PermissionError):
        rs.save_roster(path, empty())
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]


def test_a_missing_file_is_an_empty_roster_but_a_damaged_one_is_an_error(tmp_path):
    path = tmp_path / "roster.json"
    assert rs.load_roster(path) == empty() and not path.exists()
    for text in ("", "{", "[]", '{"servants": {}}', '{"servants": ["waver"]}', '{"servants": [{"level": 3}]}',
                 '{"ces": [1]}', '{"version": 2}', '{"ces": [], "ce_pool": []}',
                 '{"servants": [{"name": "waver", "append2": 1, "append2_level": 1}]}'):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            rs.load_roster(path)


def test_deck_builder_rosters_can_be_updated(tmp_path):
    path = tmp_path / "roster.json"
    path.write_text(json.dumps({"_note": "mine"} | db.ROSTER_TEMPLATE), encoding="utf-8-sig")
    roster = rs.load_roster(path)
    rs.upsert_servant(roster, "koyan", level=80, append2=3)
    rs.save_roster(path, roster)
    koyan = next(s for s in read_json(path)["servants"] if s["name"] == KOYAN)
    assert koyan == {"name": KOYAN, "np_level": 1, "skill_levels": [10, 8, 10], "level": 80, "append2": 3}
    assert len(orc.load_account(path)[0]) == 7 and read_json(path)["_note"] == "mine"
    assert read_json(path)["servants"][0]["fou_atk"] == 1000


# -- servants ----------------------------------------------------------------------------------
def test_upsert_merges():
    roster = empty()
    assert rs.upsert_servant(roster, "koyan", level=80, np_level=2, skill_levels=(10, 9, 8), append2=0) is roster
    first = {"name": KOYAN, "level": 80, "np_level": 2, "skill_levels": [10, 9, 8], "append2": 0}
    assert roster["servants"] == [first]
    rs.upsert_servant(roster, " koyanskaya of light ", np_level=3, append5=0)  # None keeps what is known
    assert roster["servants"] == [first | {"np_level": 3, "append5": 0}]
    for i, name in enumerate(("waver", "37", "zhuge_liang", "Zhuge Liang (Lord El-Melloi II)")):
        rs.upsert_servant(roster, name, append2=i)
    assert roster["servants"][1:] == [{"name": "Zhuge Liang (Lord El-Melloi II)", "append2": 3}]


def test_unknown_servants_keep_their_name(caplog):
    roster = empty()
    rs.upsert_servant(roster, " Nobody ", level=5)
    rs.upsert_servant(roster, "Nobody", np_level=2)
    assert roster["servants"] == [{"name": "Nobody", "level": 5, "np_level": 2}] and "Nobody" in caplog.text


@pytest.mark.parametrize("growth", [
    {"level": 0}, {"level": 121}, {"level": True}, {"level": "90"}, {"np_level": 0}, {"np_level": 6}, {"append2": 11},
    {"append5": -1}, {"skill_levels": [10, 10]}, {"skill_levels": [0, 1, 1]}, {"skill_levels": 10}])
def test_impossible_levels_change_nothing(growth):
    roster = empty({"name": KOYAN, "level": 1})
    with pytest.raises(ValueError):
        rs.upsert_servant(roster, "koyan", **growth)
    assert roster == empty({"name": KOYAN, "level": 1})


def test_names_that_several_servants_share():
    assert [rs.canonical_name(n) for n in ("Medusa", "384", "23", "146")] == ["Medusa", "Medusa", "23", "146"]
    assert rs.canonical_name("cu") == rs.canonical_name("17") == "Cú Chulainn"  # the preset is called "Cu Chulainn"
    roster = empty()
    for number in ("384", "23", "146", "166", "220"):
        rs.upsert_servant(roster, number, level=50)
    assert len(roster["servants"]) == 5
    assert "Medusa (No.23)" in rs.format_roster(roster)


def test_canonical_names_still_mean_the_same_servant():
    from sheba.servant_lookup import ALIASES

    for spec in (*SERVANT_POOL, *ALIASES, *(str(r["collectionNo"]) for r in db._records() if r["collectionNo"])):
        name = rs.canonical_name(spec)
        number = db._source(spec)[1]
        assert db._source(name)[1] == number and rs.canonical_name(name) == rs.canonical_name(str(number)) == name, spec


# -- shorthand ---------------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("arcueid:lv90:np2:s7/10/1:a2=0:a5=1",
     {"name": "arcueid", "level": 90, "np_level": 2, "skill_levels": [7, 10, 1], "append2": 0, "append5": 1}),
    ("koyan:lv80:s10/10/10", {"name": "koyan", "level": 80, "skill_levels": [10, 10, 10]}),
    (" Euryale : NP5 : Lv.70 ", {"name": "Euryale", "np_level": 5, "level": 70}),
    ("Archetype: Earth:a5=10", {"name": "Archetype: Earth", "append5": 10}),
    ("Archetype: Earth", {"name": "Archetype: Earth"}),
    ("23:np5", {"name": "23", "np_level": 5}), ("waver", {"name": "waver"}),
])
def test_servant_spec(text, expected):
    assert rs.parse_servant_spec(text) == expected


@pytest.mark.parametrize("text, message", [
    ("", "no servant name"), (":lv90", "no servant name"), ("lv90:np2", "no servant name"), ("koyan:", "cannot read ''"),
    ("koyan:lvl80", "'lvl80'"), ("koyan:lvl80:np2", "'lvl80'"), ("koyan:np2:foo", "'foo'"), ("koyan:s10/10", "'s10/10'"),
    ("koyan:a3=1", "'a3=1'"), ("koyan:lv-1", "'lv-1'"), ("koyan:lv80:lv90", "level is given twice"),
    ("koyan:lv0", "level must"), ("koyan:lv121", "level must"), ("koyan:np6", "np_level must"),
    ("koyan:s10/10/11", "skill_levels must"), ("koyan:a2=11", "append2 must"),
])
def test_bad_servant_spec(text, message):
    with pytest.raises(ValueError, match=message):
        rs.parse_servant_spec(text)


# -- party screen and config -------------------------------------------------------------------
PARTY = ["arcueid", "koyan", "koyan", "mash", "arash", "waver"]


def test_sync_skips_the_support_and_what_was_not_read(tmp_path):
    path = tmp_path / "roster.json"
    rs.save_roster(path, empty({"name": KOYAN, "level": 80, "np_level": 1, "append2": 10}, ces=["golden_sumo"]))
    reads = [PartySlotRead(0, (7, 10, 1), 2, 0, 1), PartySlotRead(1, (10, 1, 6), 2), PartySlotRead(2, (10, 10, 10), 5, 10, 10),
             PartySlotRead(3), PartySlotRead(4, None, 5), PartySlotRead(5, (1, 1, 1), 1)]
    ces = ["black_grail", "black_grail", "kaleidoscope", "aerial_drive", "golden_sumo", ""]
    roster = rs.sync_from_party_read(path, PARTY[:5], reads, ces, support_slot=2)
    assert roster == rs.load_roster(path)
    assert roster["servants"] == [
        {"name": KOYAN, "level": 80, "np_level": 2, "append2": 10, "skill_levels": [10, 1, 6]},
        {"name": "Archetype: EARTH", "np_level": 2, "skill_levels": [7, 10, 1], "append2": 0, "append5": 1},
        {"name": "Arash", "np_level": 5}]
    assert roster["ces"] == ["golden_sumo", "black_grail", "black_grail"]  # one entry per copy

    again = rs.sync_from_party_read(path, PARTY[:5], reads, ces, support_slot=2)
    assert (again["servants"], again["ces"]) == (roster["servants"], roster["ces"])


def test_sync_ignores_craft_essences_that_the_simulator_lacks(tmp_path, caplog):
    roster = rs.sync_from_party_read(tmp_path / "r.json", ["waver"], [PartySlotRead(0, None, 1)], ["excalibur"])
    assert roster["ces"] == [] and "excalibur" in caplog.text


def test_bootstrap_fills_gaps_and_counts_a_servant_once(tmp_path):
    path = tmp_path / "roster.json"
    config = SimpleNamespace(party=PARTY, np_levels=[2, 1, 5, 1, 1, 1], append2=[], append5=[1, 0, 10, 0, 0, 0],
                             ces=["black_grail", "", "kaleidoscope", "", "", ""])
    rs.save_roster(path, empty({"name": "waver", "np_level": 4, "skill_levels": [1, 2, 3]}))
    roster = rs.bootstrap_from_config(config, path)
    by_name = {s["name"]: s for s in roster["servants"]}
    assert roster == rs.load_roster(path) and len(roster["servants"]) == len(by_name) == 5
    assert by_name[KOYAN] == {"name": KOYAN, "np_level": 1, "append5": 0} and roster["ces"] == ["black_grail"]
    assert by_name[rs.canonical_name("waver")] == {
        "name": rs.canonical_name("waver"), "np_level": 4, "skill_levels": [1, 2, 3], "append5": 0}


# -- the programs that read the roster ---------------------------------------------------------
BOX = ("euryale:lv20:s1/1/1", "mash:lv10:s1/1/1", "cu:lv15:s1/1/1", "Medea:lv1:s1/1/1", "ushi:lv10:s1/1/1", "23:lv5:s1/1/1:a2=1")


def saved_box(path):
    roster = empty(ces=["golden_sumo"])
    for text in BOX:
        rs.upsert_servant(roster, **rs.parse_servant_spec(text))
    rs.save_roster(path, roster)
    return path


def test_the_documented_example_is_accepted(tmp_path):
    path = tmp_path / "roster.json"
    path.write_text(json.dumps({"version": 1, "updated_at": "2026-12-25T01:25:00", "servants": [
        {"name": "Arcueid Brunestud", "level": 90, "np_level": 2, "skill_levels": [7, 10, 1], "append2": 0, "append5": 1}],
        "ces": ["black_grail", "kaleidoscope"]}), encoding="utf-8")
    [owned], ces = orc.load_account(path)
    assert owned.servant.name == "Archetype: EARTH" and (owned.level, owned.servant.append5_level) == (90, 1)
    assert ces == ["black_grail", "kaleidoscope"]


@needs_model
def test_orchestrator_plans_with_a_saved_roster(tmp_path):
    result = orc.plan_quest_attempt(saved_box(tmp_path / "roster.json"), QUEST, budget=1, max_candidates=1, n_eval=1)
    assert result["decision"] == "FARM_AND_LEVEL" and len(result["best_party"]) == 6
    assert "medusa" in {m["name"].lower() for m in result["best_party"] if m["class_name"] == "rider"}


@needs_model
def test_deck_builder_cli_takes_a_saved_roster(tmp_path, capsys):
    db.main(["--roster", str(saved_box(tmp_path / "roster.json")), "--quest", QUEST, "--budget", "1", "--eval-episodes", "1",
             "--final-episodes", "1"])
    assert "#1" in capsys.readouterr().out


# -- harness roster ----------------------------------------------------------------------------
def test_cli_add_and_show_need_no_config(tmp_path, capsys):
    path, base = tmp_path / "roster.json", ["--config", str(tmp_path / "none.json"), "roster", "--file"]
    assert main([*base, str(path), "--show"]) == 2 and "no roster" in capsys.readouterr().err
    assert main([*base, str(path), "--add", "euryale:lv70:np5:s10/10/10", "--add", "koyan:a2=0"]) == 0
    assert main([*base, str(path), "--add", "euryale:np4", "--add", "koyan:oops"]) == 2  # nothing of it is saved
    assert read_json(path)["servants"] == [
        {"name": "Euryale", "level": 70, "np_level": 5, "skill_levels": [10, 10, 10]}, {"name": KOYAN, "append2": 0}]
    capsys.readouterr()
    assert main([*base, str(path), "--show"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[2].split() == ["Euryale", "archer", "70", "5", "10/10/10", "-", "-"]
    assert lines[3].split() == [*KOYAN.split(), "assassin", "-", "-", "-", "0", "-"]
    assert main([*base, str(path)]) == 2 and "--init" in capsys.readouterr().err


def test_cli_init(tmp_path, capsys):
    config = tmp_path / "config.json"
    data = {"party": PARTY, "waves": [[{"name": "Boss", "class_name": "saber", "max_hp": 1}]]}
    config.write_text(json.dumps(data), encoding="utf-8")
    assert main(["--config", str(config), "roster", "--init"]) == 0
    assert len(read_json(tmp_path / "roster.json")["servants"]) == 5  # next to the config
    config.write_text(json.dumps(data | {"roster_path": "mine.json"}), encoding="utf-8")
    assert main(["--config", str(config), "roster", "--init", "--show"]) == 0
    assert (tmp_path / "mine.json").exists() and KOYAN in capsys.readouterr().out
    assert main(["--config", str(tmp_path / "none.json"), "roster", "--file", str(tmp_path / "x.json"), "--init"]) == 2


@pytest.mark.parametrize("decision", ["FIGHT", "FARM_AND_LEVEL"])
def test_cli_check_quest(tmp_path, capsys, monkeypatch, decision):
    path, calls = saved_box(tmp_path / "roster.json"), []
    rates = {"win_rate": 1.0, "avg_turns": 5.0} if decision == "FIGHT" else {"current_win_rate": 0.0, "current_progress": 0.1}

    def plan(roster, quest, **kw):
        calls.append((roster, quest, kw))
        return {"decision": decision, "best_party": [], "upgrade_plan": []} | rates

    monkeypatch.setattr(orc, "plan_quest_attempt", plan)
    assert main(["roster", "--file", str(path), "--check-quest", QUEST]) == 0
    assert calls == [(path, QUEST, {"win_threshold": 0.8})] and decision in capsys.readouterr().out
