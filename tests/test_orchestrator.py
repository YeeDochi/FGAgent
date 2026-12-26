import json

import pytest

from sheba import deck_builder as db
from trismegistus import orchestrator as orc
from server.advisor import DEFAULT_MODEL
from sheba.servant_lookup import find_servant
from simulator import Enemy
from simulator import story_db
from simulator.quests import load_quest, load_quest_rules

QUEST = "camelot_gawain"  # a Saber, so Archers have the advantage
needs_model = pytest.mark.skipif(not (db.DATA_PATH.parents[1] / DEFAULT_MODEL).exists(), reason="no ONNX model")

STRONG = {
    "servants": [{"name": n, "append2": 10, "fou_atk": 1000, "fou_hp": 1000}
                 for n in ("Gilgamesh", "Tristan", "castoria", "merlin", "koyan", "waver", "Euryale")],
    "ces": ["kaleidoscope_mlb", "golden_sumo", "black_grail_mlb"],
}
WEAK = {
    "servants": [{"name": n, "level": level, "skill_levels": [1, 1, 1]} for n, level in (
        ("Euryale", 20), ("mash", 10), ("cu_chulainn", 15), ("Medea", 1), ("ushiwakamaru", 10), ("Hans Christian Andersen", 5))],
    "ces": ["golden_sumo"],
}


@pytest.fixture(scope="module")
def weak_plan():
    return orc.plan_quest_attempt(WEAK, QUEST)


# --- Account ----------------------------------------------------------------------------------------------------

def test_account_takes_levels_and_short_names(tmp_path):
    data = {"_note": "mine", "servants": [
        {"name": "Euryale", "level": 70, "append2": 10, "append5": 3},
        {"name": "Euryale", "level": 1},
        {"name": "waver", "level_scale": 0.9},
        {"name": "arash"},
    ], "ces": ["golden_sumo"]}
    before = json.dumps(data)
    path = tmp_path / "roster.json"
    path.write_text(before, encoding="utf-8-sig")
    account, ces = orc.load_account(path)
    assert (account, ces) == orc.load_account(data) and json.dumps(data) == before
    assert ces == ["golden_sumo"]

    grown, fresh, waver, arash = account
    full = find_servant("Euryale")
    assert (grown.servant.atk, grown.servant.max_hp) == (full.atk, full.max_hp)  # 70 is the natural maximum of a 3-star
    assert (grown.servant.append2_level, grown.servant.append5_level) == (10, 3)
    assert 0.17 < fresh.servant.atk / full.atk < 0.2
    assert (waver.level, arash.level) == (80, 60)  # estimated


def test_raising_a_servant_unlocks_the_skills():
    [owned], _ = orc.load_account({"servants": [{"name": "Gilgamesh", "level": 50, "skill_levels": [1, 1, 1],
                                                 "_locked_skills": [2, 3]}]})
    assert [sk.min_stars for sk in owned.servant.skills] == [0, db.NEVER_STARS, db.NEVER_STARS]  # also after the level is set
    raised = orc._upgrade(owned, Enemy(name="e", class_name="saber", max_hp=10_000, atk=1_000)).after
    assert [sk.min_stars for sk in raised.servant.skills] == [0, 0, 0]


def test_native_deck_builder_rosters_give_the_same_servants():
    for data in (db.ROSTER_TEMPLATE, db.random_roster_json(12, seed=4)):
        account, ces = orc.load_account(data)
        assert ([o.entry for o in account], ces) == db.load_roster(data)


@pytest.mark.parametrize("rarity", range(6))
def test_level_scale_round_trip(rarity):
    levels = range(1, 81)
    scales = [orc.level_to_scale(level, rarity) for level in levels]
    assert scales == sorted(scales) and max(scales) <= orc.MAX_SCALE
    assert orc.level_to_scale(orc.NATURAL_LEVEL[rarity], rarity) == pytest.approx(1)
    assert all(orc.scale_to_level(s, rarity) == level for level, s in zip(levels, scales) if s < orc.MAX_SCALE)


@pytest.mark.parametrize("servant, message", [
    ({"level": 0}, "level must"), ({"level": "80"}, "level must"), ({"level": 80, "level_scale": 1.0}, "either"),
    ({"append2": 1, "append2_level": 1}, "either"), ({"append2": 11}, "append"), ({"lvl": 3}, "unknown key"),
])
def test_account_rejects_mistakes(servant, message):
    with pytest.raises(ValueError, match=message):
        orc.load_account({"servants": [{"name": "waver"} | servant]})


# --- Upgrades ---------------------------------------------------------------------------------------------------

def _upgrade_of(spec, boss_class="saber"):
    [owned], _ = orc.load_account({"servants": [spec]})
    return orc._upgrade(owned, Enemy(name="Boss", class_name=boss_class, max_hp=1, atk=1))


def test_upgrade_targets():
    up = _upgrade_of({"name": "Euryale", "level": 40, "skill_levels": [4, 2, 2], "fou_atk": 500})
    assert (up.action, up.after.level, up.after.servant.skill_levels) == ("level_and_skills", 80, (10, 10, 10))
    assert up.counters_boss and up.grails == 2  # 70 -> 75 -> 80
    assert up.after.servant.atk > up.before.servant.atk and up.after.spec["fou_atk"] == 500
    assert not _upgrade_of({"name": "Euryale", "level": 40}, "lancer").counters_boss

    # Nobody loses levels, and those of 80 and more only train skills
    skills = _upgrade_of({"name": "waver", "level": 90, "skill_levels": [10, 9, 10]})
    assert (skills.after.level, skills.after.servant.atk, skills.grails) == (90, skills.before.servant.atk, 0)
    append = _upgrade_of({"name": "waver", "level": 90})
    assert append.action == "append2" and append.after.servant.append2_level == 10
    assert _upgrade_of({"name": "waver", "level": 90, "append2": 10}) is None


@pytest.mark.parametrize("name, level, grails", [
    ("arash", 60, 3), ("arash", 72, 1), ("mash", 50, 0), ("Euryale", 80, 0), ("waver", 1, 0)])
def test_grails(name, level, grails):
    assert _upgrade_of({"name": name, "level": level, "skill_levels": [1, 1, 1]}).grails == grails


def test_candidates_put_counters_and_big_gains_first():
    account, _ = orc.load_account({"servants": [*WEAK["servants"], {"name": "Euryale", "level": 5}]})
    ups = orc._candidates(account, load_quest(QUEST), 10)
    assert ups[0].before.servant.name == "Euryale" and ups[0].before.level == 20  # the better one of two copies
    assert len(ups) == 6 and len(orc._candidates(account, load_quest(QUEST), 2)) == 2


def test_upgraded_decks_stay_legal():
    account, _ = orc.load_account(orc.SAMPLE_ROSTER)
    ces = ["golden_sumo", None, "kaleidoscope", None, "black_grail", None]
    deck = db.DeckCandidate([o.servant for o in account[:6]], ces, [o.entry.key for o in account[:6]])
    boss = load_quest(QUEST)[0][0]
    for i, count in ((0, 3), (4, 4), (7, 3)):  # in front, in reserve, not in the party
        after = orc._upgrade(account[i], boss).after
        decks = orc._with_upgrade(deck, after, None)
        assert len(decks) == count
        for d in decks:
            assert d.ce_keys == ces and len(set(d.keys)) == 6
            assert d.party[d.keys.index(after.entry.key)] == after.servant
    # A friend keeps the slot, even one who is a second copy of the raised servant
    friend = db.DeckCandidate(deck.party, ces, ["x", "y", account[7].entry.key, *deck.keys[3:]])
    assert all(d.party[2] == deck.party[2] for d in orc._with_upgrade(friend, orc._upgrade(account[7], boss).after, 2))


# --- Decision ---------------------------------------------------------------------------------------------------

@needs_model
def test_strong_roster_fights():
    result = orc.plan_quest_attempt(STRONG, QUEST)
    assert result["decision"] == "FIGHT" and result["quest"] == QUEST and result["upgrade_plan"] == []
    assert result["win_rate"] >= 0.8 and result["avg_turns"] >= 1
    assert len({m["name"] for m in result["best_party"]}) == 6
    json.dumps(result, allow_nan=False)


@needs_model
def test_weak_roster_farms(weak_plan):
    assert weak_plan["decision"] == "FARM_AND_LEVEL" and weak_plan["current_win_rate"] < 0.8
    assert len(weak_plan["best_party"]) == 6
    json.dumps(weak_plan, allow_nan=False)
    plan = weak_plan["upgrade_plan"]
    assert plan and plan == sorted(plan, key=lambda p: (-p["delta_win_rate"], -p["delta_progress"]))
    for p in plan:
        assert p["action"] == "level_and_skills" and p["from_level"] < p["to_level"] == 80 and p["reason"]
        assert p["projected_win_rate"] - weak_plan["current_win_rate"] == pytest.approx(p["delta_win_rate"], abs=1e-3)
        assert p["delta_win_rate"] > 0 or p["delta_progress"] >= orc.MIN_PROGRESS_GAIN

    archer = next(p for p in plan if p["servant"] == "Euryale")
    assert archer["class_advantage"] and archer["projected_progress"] > weak_plan["current_progress"] + 0.05
    assert plan[0] is archer


@needs_model
@pytest.mark.parametrize("must_borrow", [True, False])
def test_a_party_within_the_cost(must_borrow):
    """Everybody costs 10. A friend is free, so with one there is room for five of the own."""
    limit = db.CostLimit(50, lambda key, ce: 10)
    plan = orc.plan_quest_attempt(STRONG, QUEST, friends=["Arash"], budget=6, n_eval=1, max_candidates=2, cost_limit=limit,
                                  must_borrow=must_borrow)
    party = plan["best_party"]
    assert [m["name"] for m in party if m["friend"]] == ["Arash"] and any(m["friend"] for m in party[:3])
    with pytest.raises(ValueError, match="cost of 50"):
        orc.plan_quest_attempt(STRONG, QUEST, cost_limit=limit)


def test_borrowing_needs_a_friend():
    with pytest.raises(ValueError, match="must_borrow"):
        orc.plan_quest_attempt(STRONG, QUEST, must_borrow=True)


@needs_model
def test_plan_is_reproducible(weak_plan):
    assert orc.plan_quest_attempt(WEAK, QUEST) == weak_plan


@needs_model
def test_threshold_decides():
    assert orc.plan_quest_attempt(WEAK, QUEST, win_threshold=0.01, budget=1, max_candidates=1)["decision"] == "FARM_AND_LEVEL"
    lenient = orc.plan_quest_attempt(STRONG, QUEST, win_threshold=1.0, budget=2, n_eval=1)
    assert (lenient["decision"] == "FIGHT") == (lenient.get("win_rate") == 1.0)


@needs_model
def test_friend_takes_a_front_slot(weak_plan):
    friends = [{"name": "castoria", "ce": "kaleidoscope_mlb"}, {"name": "Gilgamesh", "ce": "black_grail_mlb", "append2": 10}]
    result = orc.plan_quest_attempt(WEAK, QUEST, friends=friends, budget=4, max_candidates=2)
    [friend] = [m for m in result["best_party"] if m["friend"]]
    assert friend["position"] == "front" and friend["level"] is None and friend["ce"] in {f["ce"] for f in friends}
    assert result.get("current_progress", 1.0) > weak_plan["current_progress"]


@needs_model
def test_every_battle_follows_the_quest_rules(monkeypatch):
    calls = []
    evaluate = db.evaluate_deck

    def spy(deck, waves, runner, episodes, seed, use_lookahead=False, **rules):
        calls.append((seed, use_lookahead, rules))
        return evaluate(deck, waves, runner, 1, seed, **rules)

    monkeypatch.setattr(db, "evaluate_deck", spy)
    orc.plan_quest_attempt(WEAK, "lb1_ivan", budget=2, max_candidates=2, use_lookahead=True)
    assert all(rules == load_quest_rules("lb1_ivan") and rules["disable_order_change"] for *_, rules in calls)
    # Before and after are measured on the same battles, and only those use the planner
    assert [seed for seed, lookahead, _ in calls if lookahead] == [orc.READINESS_SEED_OFFSET] * 3
    assert orc.READINESS_SEED_OFFSET not in [seed for seed, lookahead, _ in calls if not lookahead]


@needs_model
@pytest.mark.skipif(not story_db.list_wars(), reason="no story battles")
def test_battle_of_the_story_database():
    key = story_db.find_by_korean_name("그랜드 오더", war_id=100)[0]["key"]
    result = orc.plan_quest_attempt(STRONG, key, n_eval=1, budget=1, max_candidates=1)
    assert result["quest"] == key == "1000011/1" and result["decision"] in ("FIGHT", "FARM_AND_LEVEL")


@pytest.mark.parametrize("args, message", [
    ({"quest_key": "camelot"}, "unknown quest"), ({"quest_key": "1/1"}, "unknown quest"),
    ({"win_threshold": 0}, "win_threshold"), ({"win_threshold": 80}, "win_threshold"),
    ({"n_eval": 0}, "n_eval"), ({"friends": ["nobody"]}, "nobody"), ({"roster_path_or_dict": {"servants": []}}, "at least one"),
])
def test_rejects_bad_input(args, message):
    with pytest.raises(ValueError, match=message):
        orc.plan_quest_attempt(**{"roster_path_or_dict": WEAK, "quest_key": QUEST} | args)


# --- CLI --------------------------------------------------------------------------------------------------------

@needs_model
def test_cli_sample_roster(capsys):
    orc.main(["--sample-roster"])
    out = capsys.readouterr().out
    assert "[판정] FARM_AND_LEVEL" in out and "[현재 최적 파티]" in out and "[육성 추천]" in out
    assert "Euryale (archer) Lv.40 → 80, 스킬 4/2/2 → 10/10/10" in out


@needs_model
def test_cli_with_own_roster(tmp_path, capsys):
    path = tmp_path / "roster.json"
    path.write_text(json.dumps(STRONG), encoding="utf-8")
    orc.main(["--roster", str(path), "--quest", QUEST, "--win-threshold", "0.8"])
    out = capsys.readouterr().out
    assert "[판정] FIGHT" in out and "[육성 추천]" not in out
    with pytest.raises(SystemExit, match="unknown quest"):
        orc.main(["--roster", str(path), "--quest", "nope"])
    with pytest.raises(SystemExit, match="missing.json"):
        orc.main(["--roster", str(tmp_path / "missing.json")])
