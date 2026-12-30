"""Trismegistus in Python, which the app is compared with: what it sees of an account and a battle, and what its answer means."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest

from trismegistus import trismegistus_v2 as tm
from harness import growth
from harness.materials import ITEM_KEYS, LORE, ascension_cost, skill_cost
from harness.party_plan import member, total_cost
from fake_screens import needs_faces

HARD, EASY = "camelot_gawain", "1000001/1"
EURYALE, MEDEA = 15, 31


def servant(name, level, cap, skills=(1, 1, 1), **more):
    return {"name": name, "level": level, "np_level": 1, "skill_levels": list(skills), "_max_level": cap, **more}


# Before the first ascension only the first skill is open
BEGINNER = [servant("mash", 20, 40), servant("Euryale", 30, 30, _locked_skills=[2, 3]), servant("arash", 12, 20),
            servant("cu_chulainn", 25, 30), servant("Medea", 10, 30), servant("Hans Christian Andersen", 5, 25), servant("ushiwakamaru", 8, 30)]


@pytest.fixture
def account(tmp_path):
    def write(servants=BEGINNER, embers=40, qp=5_000_000, **more):
        path = tmp_path / "roster.json"
        path.write_text(json.dumps({"servants": servants, "ces": [], "_materials": {"embers": {"3*/ALL": embers}},
                                    "_resources": {"qp": qp, "apples": {"gold": 12}}, **more}), encoding="utf-8")
        return path

    return write


@pytest.fixture
def rated(monkeypatch):
    """Takes the place of Sheba where only what the harness does with its ratings is checked, so that a new model breaks none of
    these tests. Every level of somebody in the party helps a little, 40 of them by 4%, and those of the third skill the most."""
    def rate(encoder, parties):
        wins = [sum(o.level + sum(n * level for n, level in enumerate(o.servant.skill_levels, start=1)) for o in who) / 1000
                for who, _ in parties]
        return np.array([(win, win / 2) for win in wins])

    monkeypatch.setattr(growth, "_rate", rate)


def seen(roster, quest=HARD, **known):
    return growth.outlook(roster, quest, **known).state


# -- what it sees ------------------------------------------------------------------------------------
def test_the_state_of_an_account(account):
    state = seen(account(), HARD, losses=2, ap=33, apples=4)
    assert (state.qp, state.embers, state.ap, state.usable_apples, state.consecutive_losses) == (5_000_000, 40, 33, 4, 2)
    assert state.roster_size == len(BEGINNER) == len(state.candidates) and state.quest_is_boss
    assert 0 <= state.current_win_rate < 0.5 and not state.has_ember_shortage and not state.has_qp_shortage
    # The party first, then the others
    assert [c.in_current_party for c in state.candidates] == [True] * 6 + [False]
    obs, mask = tm.encode_growth_state_v2(state)
    assert obs.shape == (242,) and 0 <= obs.min() and obs.max() <= 1 and mask.sum() > 1


def test_how_far_a_servant_can_go(account):
    by_name = {c.servant_id: c for c in seen(account()).candidates}
    euryale, arash = by_name["Euryale"], by_name["arash"]
    assert (euryale.natural_max_level, euryale.ascension, arash.natural_max_level, arash.ascension) == (70, 0, 60, 0)
    # At the limit of its level only an ascension helps, and there are no materials for that
    assert not euryale.can_level_now and not euryale.can_ascend_now and arash.can_level_now
    assert not any(c.can_skill_now for c in by_name.values())


def stock(*costs):
    """Items for all of these."""
    total = Counter()
    for cost in costs:
        total.update(dict(cost.items))
    return [{"key": key, "count": n} for key, n in total.items()]


def test_materials_that_are_there(account):
    up, skill = ascension_cost(EURYALE, 0), skill_cost(EURYALE, 1)
    look = growth.outlook(account(_items=stock(up, skill)), HARD)
    slot = [c.servant_id for c in look.state.candidates].index("Euryale")
    euryale = look.state.candidates[slot]
    assert euryale.can_ascend_now and euryale.can_skill_now and look.skills[slot] == 1  # the others are locked
    poor = seen(account(qp=200_000, _items=stock(up, skill)))
    assert poor.has_qp_shortage and not any(c.can_ascend_now or c.can_skill_now for c in poor.candidates)
    # One item less
    short = stock(up)
    short[0]["count"] -= 1
    assert not any(c.can_ascend_now for c in seen(account(_items=short)).candidates)
    # They are there, but the player keeps them
    kept = growth.outlook(account(_items=stock(up, skill)), HARD, materials=False)
    assert not any(c.can_ascend_now or c.can_skill_now for c in kept.state.candidates) and not kept.classes


def test_the_skill_that_helps_most_is_raised(account):
    who = servant("Medea", 60, 60, (1, 9, 4))
    items = stock(*(skill_cost(MEDEA, n) for n in (1, 4, 9)))
    look = growth.outlook(account([who], _items=items), HARD)
    assert look.state.candidates[0].can_skill_now and look.skills[0] in (1, 3)  # the second one takes Crystallized Lore
    look = growth.outlook(account([who | {"skill_levels": [9, 9, 9]}], _items=items), HARD)
    assert not look.state.candidates[0].can_skill_now and look.skills == (None,)


def test_what_is_missing_for_the_party(account, rated, monkeypatch):
    look = growth.outlook(account(), HARD)
    assert look.state.has_mat_shortage and "archer" in look.classes  # Euryale cannot go on without them
    look = growth.outlook(account(_items=EVERYTHING), HARD)
    assert not look.state.has_mat_shortage and not look.classes
    # In its lessons embers and QP came first
    assert not seen(account(embers=0)).has_mat_shortage and not seen(account(qp=1000)).has_mat_shortage
    # Nobody needs materials who would change nothing with them
    monkeypatch.setattr(growth, "MIN_GAIN", 0.9)
    look = growth.outlook(account(), HARD)
    assert not look.state.has_mat_shortage and not look.classes


def test_without_embers(account):
    state = seen(account(embers=9), HARD)
    assert state.has_ember_shortage and not any(c.can_level_now for c in state.candidates)


def test_a_grailed_servant_has_no_levels_left(account):
    state = seen(account([*BEGINNER, servant("23", 75, 80, (10, 10, 10))]), HARD)
    medusa = next(c for c in state.candidates if c.servant_id == "23")
    assert not medusa.can_level_now and medusa.ascension == 4 and medusa.delta_win_level == medusa.delta_win_skill == 0


def test_the_smallest_account(account):
    state = seen(account([servant("mash", 1, 40)]), EASY)
    assert len(state.candidates) == 1 and np.isfinite(tm.encode_growth_state_v2(state)[0]).all()
    with pytest.raises(ValueError, match="at least one servant"):
        seen(account([]), EASY)
    with pytest.raises(ValueError, match="does not know"):
        seen(account(), "999/1")


@needs_faces
def test_the_cost_of_a_party_counts(account, rated):
    def cost(now):
        return total_cost([member(o.entry.key) for o in now.party[0]])

    free, tight = growth.standing(account(), HARD), growth.standing(account(_party_limit=30), HARD)
    assert cost(tight) <= 30 < cost(free) and tight.strength < free.strength  # Hans has to come instead of Medea
    with pytest.raises(ValueError, match="cost"):
        seen(account([s for s in BEGINNER if s["name"] != "mash"], _party_limit=3), HARD)


# -- what it says ------------------------------------------------------------------------------------
def test_an_easy_battle_is_fought(account):
    strong = [servant(name, 90, 90, (10, 10, 10)) for name in ("Gilgamesh", "Jeanne d'Arc", "Nikola Tesla")]
    step = growth.next_step(account([*strong, *BEGINNER]), EASY)
    assert step.action == "FIGHT" and step.servant is None and step.win > 0.9


EVERYTHING = [{"key": key, "count": 99} for key in ITEM_KEYS.values() if key != LORE]


def step_for(account, action, items=EVERYTHING, **known):
    return growth.as_step(growth.outlook(account(_items=items), HARD, **known), action)


def test_what_the_answer_means(account, rated):
    candidates = seen(account()).candidates
    first = [c.can_level_now for c in candidates].index(True)
    level = step_for(account, tm.ACTION_LEVEL_BASE + first)
    assert (level.action, level.servant, level.ascend) == ("LEVEL_UP", candidates[first].servant_id, False) and level.skill is None
    slot = [c.servant_id for c in candidates].index("Euryale")
    ascend, skill = (step_for(account, base + slot) for base in (tm.ACTION_LEVEL_BASE, tm.ACTION_SKILL_BASE))
    assert (ascend.action, ascend.servant, ascend.level, ascend.ascend) == ("LEVEL_UP", "Euryale", 30, True)
    assert (skill.action, skill.servant, skill.level, skill.skill) == ("SKILL_UP", "Euryale", 30, 1) and not skill.ascend
    for action, name in ((tm.ACTION_FARM_EMBER, "FARM_EMBER"), (tm.ACTION_FARM_QP, "FARM_QP"), (tm.ACTION_FARM_MAT, "FARM_MAT")):
        farm = step_for(account, action, ())
        assert (farm.action, farm.servant, farm.gain) == (name, None, 0) and bool(farm.classes) == (name == "FARM_MAT")


def test_farming_helps_only_what_is_missing(account, rated):
    look = growth.outlook(account(), HARD)
    for action, name in ((tm.ACTION_FARM_EMBER, "has_ember_shortage"), (tm.ACTION_FARM_QP, "has_qp_shortage"),
                         (tm.ACTION_FARM_MAT, "has_mat_shortage")):
        for short in (True, False):
            assert growth.as_step(replace(look, state=replace(look.state, **{name: short})), action).helps is short


@pytest.mark.parametrize("action, gain", [(tm.ACTION_LEVEL_BASE, "delta_win_level"), (tm.ACTION_SKILL_BASE, "delta_win_skill")])
def test_raising_somebody_helps_only_from_the_least_gain_on(account, action, gain):
    look = growth.outlook(account(), HARD)
    first, *others = look.state.candidates
    for value, helps in ((growth.MIN_GAIN, True), (np.nextafter(growth.MIN_GAIN, 0), False), (0.0, False)):
        # What the other way of raising would bring says nothing about this one
        who = replace(first, **{"delta_win_level": float(not helps), "delta_win_skill": float(not helps), gain: value})
        step = growth.as_step(replace(look, state=replace(look.state, candidates=(who, *others))), action)
        assert step.servant == first.servant_id and (step.gain, step.helps) == (value, helps)


def test_daily_quests_are_as_hard_as_the_party_is_strong(account):
    state = seen(account())
    for level, quest in ((1, 5), (9, 5), (10, 10), (59, 40), (60, 60), (79, 60), (120, 80)):
        party = tuple(replace(c, level=level, in_current_party=i < 3) for i, c in enumerate(state.candidates))
        assert growth.farm_level(replace(state, candidates=party)) == quest
        bench = tuple(replace(c, level=1 if i < 3 else 90, in_current_party=i < 3) for i, c in enumerate(state.candidates))
        assert growth.farm_level(replace(state, candidates=bench)) == 5


def test_banners_are_rated_by_who_would_help(account):
    """Those whom the account has, or whom the simulator does not know, do not count."""
    path = account()
    own = min(growth._collection_no(e["name"]) for e in json.loads(path.read_text(encoding="utf-8"))["servants"])
    merlin, castoria, unknown = 150, 284, 9998
    rated = growth.rate_pickups(path, HARD, [(own,), (unknown,), (merlin,), (merlin, castoria), (own, merlin)])
    assert (own,) not in rated and (unknown,) not in rated
    for banner, gain in rated.items():
        assert 0 < gain < 1 and set(banner) & {merlin, castoria}
    assert rated.get((merlin, castoria), 0) >= rated.get((merlin,), 0) == rated.get((own, merlin), 0)
    assert growth.rate_pickups(path, HARD, []) == {}
