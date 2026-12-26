"""Trismegistus in the harness: what it sees of an account and a battle, and which tools do what it says."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

import numpy as np
import pytest

from trismegistus import trismegistus as tm
from harness import growth, tools
from harness.materials import ITEM_KEYS, LORE, ascension_cost, skill_cost
from test_harness import needs_faces
from test_harness_tools import box, data, error

HARD, EASY = "camelot_gawain", "1000001/1"
EURYALE, MEDEA = 15, 31


def servant(name, level, cap, skills=(1, 1, 1), **more):
    return {"name": name, "level": level, "np_level": 1, "skill_levels": list(skills), "_max_level": cap, **more}


BEGINNER = [servant("mash", 20, 40), servant("Euryale", 30, 30), servant("arash", 12, 20), servant("cu_chulainn", 25, 30),
            servant("Medea", 10, 30), servant("Hans Christian Andersen", 5, 25), servant("ushiwakamaru", 8, 30)]


@pytest.fixture
def account(tmp_path):
    def write(servants=BEGINNER, embers=40, qp=5_000_000, **more):
        path = tmp_path / "roster.json"
        path.write_text(json.dumps({"servants": servants, "ces": [], "_materials": {"embers": {"3*/ALL": embers}},
                                    "_resources": {"qp": qp, "apples": {"gold": 12}}, **more}), encoding="utf-8")
        return path

    return write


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
    obs, mask = tm.encode_growth_state(state)
    assert obs.shape == (212,) and 0 <= obs.min() and obs.max() <= 1 and mask.sum() > 1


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


def test_what_is_missing_for_the_party(account):
    look = growth.outlook(account(), HARD)
    assert look.state.has_mat_shortage and "archer" in look.classes  # Euryale cannot go on without them
    look = growth.outlook(account(_items=EVERYTHING), HARD)
    assert not look.state.has_mat_shortage and not look.classes
    # In its lessons embers and QP came first
    assert not seen(account(embers=0)).has_mat_shortage and not seen(account(qp=1000)).has_mat_shortage


def test_without_embers(account):
    state = seen(account(embers=9), HARD)
    assert state.has_ember_shortage and not any(c.can_level_now for c in state.candidates)


def test_a_grailed_servant_has_no_levels_left(account):
    state = seen(account([*BEGINNER, servant("23", 75, 80, (10, 10, 10))]), HARD)
    medusa = next(c for c in state.candidates if c.servant_id == "23")
    assert not medusa.can_level_now and medusa.ascension == 4 and medusa.delta_win_level == medusa.delta_win_skill == 0


def test_the_smallest_account(account):
    state = seen(account([servant("mash", 1, 40)]), EASY)
    assert len(state.candidates) == 1 and np.isfinite(tm.encode_growth_state(state)[0]).all()
    with pytest.raises(ValueError, match="at least one servant"):
        seen(account([]), EASY)
    with pytest.raises(ValueError, match="does not know"):
        seen(account(), "999/1")


@needs_faces
def test_the_cost_of_a_party_counts(account):
    free = seen(account())
    tight = seen(account(_party_limit=30), HARD)
    assert tight.current_strength <= free.current_strength + 1e-6
    with pytest.raises(ValueError, match="cost"):
        seen(account([s for s in BEGINNER if s["name"] != "mash"], _party_limit=3), HARD)


# -- what it says ------------------------------------------------------------------------------------
def test_an_easy_battle_is_fought(account):
    strong = [servant(name, 90, 90, (10, 10, 10)) for name in ("Gilgamesh", "Jeanne d'Arc", "Nikola Tesla")]
    step = growth.next_step(account([*strong, *BEGINNER]), EASY)
    assert (step.action, step.calls, step.spends) == ("FIGHT", (("advance_story", {}),), ("ap",)) and step.win > 0.9


EVERYTHING = [{"key": key, "count": 99} for key in ITEM_KEYS.values() if key != LORE]


def step_for(account, action, items=EVERYTHING, **known):
    return growth.as_step(growth.outlook(account(_items=items), HARD, **known), action)


def test_every_action_has_its_tools(account):
    level = step_for(account, tm.ACTION_LEVEL_BASE + [c.can_level_now for c in seen(account()).candidates].index(True))
    assert [name for name, _ in level.calls] == ["open_screen", "enhance_servant_embers"]
    assert level.calls[0][1]["screen"] == "servant_level" and level.spends == ("embers", "qp")
    slot = [c.servant_id for c in seen(account()).candidates].index("Euryale")
    ascend = step_for(account, tm.ACTION_LEVEL_BASE + slot)
    card = {"servant": "Euryale", "level": 30}
    assert ascend.ascend and ascend.calls == (("ascend_servant", card),) and ascend.spends == ("materials", "qp")
    skill = step_for(account, tm.ACTION_SKILL_BASE + slot)
    assert skill.skill == 1 and skill.calls == (("raise_skill", card | {"skill": 1}),) and skill.spends == ("materials", "qp")
    for action, kind in ((tm.ACTION_FARM_EMBER, "embers"), (tm.ACTION_FARM_QP, "qp"), (tm.ACTION_FARM_MAT, "training")):
        farm = step_for(account, action, ())
        assert [name for name, _ in farm.calls] == ["open_daily_quest", "run_farm"] and farm.calls[0][1]["kind"] == kind
        assert farm.spends == ("ap",) and bool(farm.classes) == (kind == "training")
    assert json.loads(json.dumps(skill.to_json()))["calls"][0]["tool"] == "raise_skill"


def test_every_call_is_a_tool_with_these_arguments(account):
    schemas = {t["name"]: t["inputSchema"] for t in tools.TOOL_SCHEMAS}
    for action in range(tm.NUM_ACTIONS):
        if 0 < action < tm.ACTION_FARM_EMBER and (action - 1) % 12 >= len(BEGINNER):
            continue
        for name, arguments in step_for(account, action, () if action == tm.ACTION_FARM_MAT else EVERYTHING).calls:
            assert tools._problem(schemas[name], arguments, name) is None


# -- the tool ----------------------------------------------------------------------------------------
@pytest.fixture
def told(monkeypatch):
    """Makes the tool say this, and notes the tools that it uses."""
    def tell(account, action, answers=(), **over):
        t, calls, left = box(**over), [], list(answers)
        real = t.call
        step = step_for(account, action, () if action == tm.ACTION_FARM_MAT else EVERYTHING)
        monkeypatch.setattr(tools, "next_step", lambda *args, **known: step)
        monkeypatch.setattr(t, "_roster_file", lambda path=None: account())

        def call(name, arguments=None):
            if name == "next_growth_step":
                return real(name, arguments)
            calls.append((name, arguments))
            return left.pop(0) if left else {"ok": True}

        monkeypatch.setattr(t, "call", call)
        return t, calls, step

    return tell


def test_the_tool_only_acts_when_asked(account, told):
    t, calls, step = told(account, tm.ACTION_FARM_EMBER)
    assert data(t.next_growth_step(HARD))["action"] == "FARM_EMBER" and not calls
    assert len(data(t.next_growth_step(HARD, run=True))["results"]) == 2
    assert calls == [("open_daily_quest", {"kind": "embers", "level": 10, "or_easier": True}), ("run_farm", {"runs": 1})]
    t.dry_run = True
    assert "results" not in data(t.next_growth_step(HARD, run=True)) and len(calls) == 2


def test_nothing_is_spent_that_the_config_does_not_allow(account, told):
    slot = [c.can_level_now for c in seen(account()).candidates].index(True)
    t, calls, _ = told(account, tm.ACTION_LEVEL_BASE + slot, policy={"spend": ["ap"]})
    assert "embers" in error(t.next_growth_step(HARD, run=True)) and not calls


def test_a_servant_who_changes_nothing_is_not_raised(account, told, monkeypatch):
    slot = [c.can_level_now for c in seen(account()).candidates].index(True)
    t, calls, step = told(account, tm.ACTION_LEVEL_BASE + slot)
    assert step.helps and data(t.next_growth_step(HARD, run=True)) and len(calls) == 2
    monkeypatch.setattr(growth, "MIN_GAIN", step.gain + 0.01)
    t, calls, step = told(account, tm.ACTION_LEVEL_BASE + slot)
    assert not step.helps and "hardly" in error(t.next_growth_step(HARD, run=True)) and not calls


def test_farming_helps_only_what_is_missing(account):
    look = growth.outlook(account(), HARD)
    for action, name in ((tm.ACTION_FARM_EMBER, "has_ember_shortage"), (tm.ACTION_FARM_QP, "has_qp_shortage"),
                         (tm.ACTION_FARM_MAT, "has_mat_shortage")):
        for short in (True, False):
            assert growth.as_step(replace(look, state=replace(look.state, **{name: short})), action).helps is short


def test_daily_quests_are_as_hard_as_the_party_is_strong(account):
    state = seen(account())
    for level, quest in ((1, 5), (9, 5), (10, 10), (59, 40), (60, 60), (79, 60), (120, 80)):
        party = tuple(replace(c, level=level, in_current_party=i < 3) for i, c in enumerate(state.candidates))
        assert growth.farm_level(replace(state, candidates=party)) == quest
        bench = tuple(replace(c, level=1 if i < 3 else 90, in_current_party=i < 3) for i, c in enumerate(state.candidates))
        assert growth.farm_level(replace(state, candidates=bench)) == 5


def test_summons_are_offered_but_not_told(account, told):
    t, _, _ = told(account, tm.ACTION_FIGHT)
    (offer,) = data(t.next_growth_step(HARD))["summons"]  # without quartz, which is off by default
    assert offer["action"] == "SUMMON_FP" and [c["tool"] for c in offer["calls"]] == ["open_summon", "roll_fp_summon"]
    assert [s.action for s in growth.summons(["friend_points", "saint_quartz_summons"])] == ["SUMMON_FP", "SUMMON_SQ"]
    assert {tool for s in growth.SUMMONS for tool, _ in s.calls} <= {tool["name"] for tool in tools.tool_definitions()}
    t, _, _ = told(account, tm.ACTION_FIGHT, policy={"spend": ["ap"]})
    assert data(t.next_growth_step(HARD))["summons"] == []


def test_another_training_ground_if_one_is_closed(account, told):
    closed = {"ok": False, "error": "There is no such daily quest today: training saber"}
    t, calls, step = told(account, tm.ACTION_FARM_MAT, [closed])
    assert len(step.classes) > 1 and len(data(t.next_growth_step(HARD, run=True))["results"]) == 2
    assert [a.get("class_name") for _, a in calls] == [*step.classes[:2], None]
    t, calls, _ = told(account, tm.ACTION_FARM_MAT, [{"ok": False, "error": "The game is gone"}])
    assert len(data(t.next_growth_step(HARD, run=True))["results"]) == 1 and len(calls) == 1


def test_apples_that_a_run_may_eat(account):
    path = account()
    def apples(**farm):
        return box(farm=farm, policy={"spend": ["ap"], "keep_apples": {"gold": 10}})._usable_apples(path)

    assert apples() == apples(refill_apple="gold") == 0  # farm.max_refills is 0
    assert apples(refill_apple="gold", max_refills=1) == 1 and apples(refill_apple="gold", max_refills=9) == 2
    assert apples(refill_apple="silver", max_refills=9) == 0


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
