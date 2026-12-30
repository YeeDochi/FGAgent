"""Who fights in a party, what that costs, and choosing one within the cost."""
from dataclasses import replace

import pytest

from sheba import deck_builder as db
from harness import party_plan as plan_of
from harness.party_plan import Member
from test_deck_builder import _enemy
from fake_screens import needs_faces


@needs_faces
def test_costs():
    assert plan_of.total_cost([Member(351), Member(47, ce=34), Member(64), Member(1, ce=48)]) == 16 + 12 + 12 + 7 + 12
    limit = plan_of.cost_limit(61)
    assert (limit.cost("Gilgamesh", "kaleidoscope"), limit.cost("mash", None), limit.cost("Hektor", None)) == (28, 0, 7)
    assert plan_of.member("Gilgamesh", 50, "black_grail_mlb") == Member(12, 50, 48, True)
    assert plan_of.member("12", ce="poster_girl").ce_mlb is None  # the simulator does not tell its limit breaks apart
    with pytest.raises(ValueError, match="nobody"):
        plan_of.member("nobody")
    with pytest.raises(ValueError, match="excalibur"):
        plan_of.member("Gilgamesh", ce="excalibur")


def test_the_plan_becomes_the_members_without_the_friend():
    plan = [{"key": "Gilgamesh", "level": 50, "ce": "kaleidoscope", "friend": False}, {"key": "waver", "level": None, "ce": None,
            "friend": True}, {"key": "mash", "level": 1, "ce": None, "friend": False}]
    assert plan_of.planned_members(plan) == [Member(12, 50, 34, False), Member(1, 1)]
    with pytest.raises(ValueError, match="no support"):
        plan_of.planned_members([plan[0], plan[2]])
    with pytest.raises(ValueError, match="no support"):
        plan_of.planned_members([plan[0]] * 4 + [plan[1]])


def _roster():
    names = ["Gilgamesh", "Archetype: EARTH", "waver", "Heracles", "Euryale", "Hektor", "mash", "arash", "cu_chulainn"]
    return db.load_roster({"servants": [{"name": n} for n in names]})[0]


@needs_faces
@pytest.mark.parametrize("limit, kind", [(61, ""), (61, "support"), (61, "without_last"), (40, ""), (200, "")])
def test_only_decks_within_the_cost_are_tried(monkeypatch, limit, kind):
    tried = []
    monkeypatch.setattr(db, "evaluate_deck", lambda deck, *a, **k: tried.append(deck) or db.DeckEval(deck, 0.0, 1.0, 1.0, 0.0, 1))
    ces = ["kaleidoscope", "black_grail", "golden_sumo"]
    cost = replace(plan_of.cost_limit(limit), **({kind: True} if kind else {}))
    db.search_best_deck(_roster(), ces, [[_enemy("saber", 5_000)]], None, budget=25, cost_limit=cost)
    assert len(tried) >= 25
    for deck in tried:
        costs = [cost.cost(k, ce) for k, ce in zip(deck.keys, deck.ce_keys)]
        assert sum(costs) - (min(costs[:3]) if kind == "support" else costs[-1] if kind else 0) <= limit


@needs_faces
def test_a_roster_that_costs_too_much_is_refused():
    with pytest.raises(ValueError, match="fits the cost of 30"):
        db.search_best_deck(_roster(), [], [[_enemy("saber", 5_000)]], None, cost_limit=plan_of.cost_limit(30))


@needs_faces
@pytest.mark.parametrize("name, number", [
    ("헤라클레스", 47), ("Heracles", 47), ("길가메시 캐스터", 145), ("캐스터 길가메시", 145), ("길가메시(아처)", 12),
    ("알트리아 펜드래곤(얼터) 랜서", 78), ("알트리아 펜드래곤 얼터 랜서", 78), ("마슈 키리에라이트", 1), (12, 12)])
def test_servants_are_known_by_their_names_in_the_game(name, number):
    assert plan_of.servant_number(name) == number


@needs_faces
@pytest.mark.parametrize("name, problem", [("길가메시", "archer = 12, caster = 145"), ("없는 사람", "no servant"), ("메두사 아처", "no servant"),
                                           ("캐스터", "no servant")])
def test_a_name_that_is_not_clear_is_refused(name, problem):
    with pytest.raises(ValueError, match=problem):
        plan_of.servant_number(name)
