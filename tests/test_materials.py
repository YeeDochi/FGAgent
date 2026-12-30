"""What it takes to ascend a servant and to raise a skill, and whether it is there."""
from __future__ import annotations

from harness.materials import (
    ITEM_KEYS, LORE, Cost, Stock, ascension_cost, ascensions_done, farm_classes, locked_after, open_skills, skill_cost,
)

EURYALE, MASH = 15, 1


def test_what_it_takes():
    cost = ascension_cost(EURYALE, 0)
    assert cost.qp > 0 and cost.items and all(key in ITEM_KEYS.values() for key, _ in cost.items)
    assert ascension_cost(EURYALE, 4) is None and skill_cost(EURYALE, 10) is None
    assert ascension_cost(MASH, 0) is None  # with the story
    assert LORE in dict(skill_cost(EURYALE, 9).items) and LORE not in dict(skill_cost(EURYALE, 8).items)


def roster(items=(), qp=10 ** 9, **card):
    return {"version": 1, "updated_at": "", "ces": [], "_items": [{"key": k, "name": k, "count": n} for k, n in dict(items).items()],
            "_resources": {"qp": qp, "apples": {"gold": 3}},
            "servants": [{"name": "Euryale", "level": 30, "skill_levels": [1, 1, 1], "_max_level": 30, "_locked_skills": [2, 3], **card}]}


def test_whether_it_is_there():
    cost = ascension_cost(EURYALE, 0)
    stock = Stock(roster(cost.items, cost.qp))
    assert stock.has(cost) and not stock.without(cost).has(cost) and stock.without(cost).qp == 0
    key, need = cost.items[0]
    assert Stock(roster(dict(cost.items) | {key: need - 1})).lacks(cost) == {key: 1}
    assert not Stock(roster(cost.items, cost.qp - 1)).has(cost) and not Stock({}).has(cost) and not stock.has(None)
    assert not Stock(roster({LORE: 9})).has(Cost(1, ((LORE, 1),)))  # whatever there is
    assert Stock(roster()).lacks(Cost(1, (("", 2),))) == {"": 2}  # an item that no scan can recognise


def test_how_far_it_went():
    assert [ascensions_done(70, n) for n in (30, 40, 50, 60, 70, 90)] == [0, 1, 2, 3, 4, 4]
    assert [locked_after(n, [2, 3]) for n in range(5)] == [[2, 3], [3], [3], [], []]
    assert open_skills([1, 9, 10]) == [1] and open_skills([1, 1, 8], [2]) == [1, 3]


def test_where_the_missing_things_are():
    costs = [None, Cost(1, (("bone", 5), ("piece_archer", 2))), Cost(1, (("skill_blue_saber", 3), ("monument_archer", 1)))]
    assert farm_classes(costs, Stock({})) == ("archer", "saber")
    assert farm_classes(costs, Stock(roster({"piece_archer": 2, "monument_archer": 1}))) == ("saber",)


