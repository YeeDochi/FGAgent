"""Ascending servants and raising skills: what it costs, whether it is there, and which buttons are tapped for it."""
from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from harness import account_walk, raising, tools
from harness.executor import ScreenLost
from harness.materials import (
    ITEM_KEYS, LORE, Cost, Stock, ascension_cost, ascensions_done, farm_classes, locked_after, open_skills, skill_cost,
)
from harness.policy import Forbidden
from harness.tools import FGOToolbox
from harness.vision import load_template
from test_harness import make_config

EURYALE, MASH = 15, 1


# -- the table ---------------------------------------------------------------------------------------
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


# -- the screen --------------------------------------------------------------------------------------
class Enhancing:
    """One of the screens, with a servant on it. `cost` is what the game wants, and None if something is missing."""

    def __init__(self, monkeypatch, qp=1_000_000, cost=100, offers=True, news=0, animation=5, takes=None, never=False):
        self.qp, self.cost, self.offers, self.news, self.animation = qp, cost, offers, news, animation
        self.takes = cost if takes is None else takes
        self.never, self.mode, self.left, self.taps, self.opened, self.title = never, "servant", 0, [], None, "title_skill"
        self.chosen, self.deaf = 1, 0  # the skill that shines, and taps on OK that are not felt
        monkeypatch.setattr(raising.RaiseWalk, "open", self.open)
        monkeypatch.setattr(raising.RaiseWalk, "_read_number", self.read)

    def open(self, name, servant, level):
        self.opened, self.title = (name, servant, level), raising.SCREENS[name].title

    def read(self, at, expected=None):
        return self.qp if at == account_walk.QP_AT else self.cost

    def screenshot(self):
        image = np.full((1080, 1920, 3), 90, np.uint8)
        if self.mode in ("servant", "asks"):
            sample, (x, y) = account_walk._sample(self.title), account_walk.PLACES[self.title]
            image[y : y + sample.shape[0], x : x + sample.shape[1]] = sample[:, :, None]  # also with the dialog in front
            if self.title == "title_skill":
                x, y = raising.SKILLS[self.chosen - 1]
                cv2.rectangle(image, (x - 92, y - 92), (x + 92, y + 92), (255, 220, 110), 8)
        if button := {"asks": ("ok-kr", raising.OK), "news": ("close", raising.CLOSE_NEWS)}.get(self.mode):
            sample = cv2.resize(load_template(button[0], "Kr"), None, fx=1.5, fy=1.5)
            h, w = sample.shape
            x, y = button[1][0] - w // 2, button[1][1] - h // 2
            image[y : y + h, x : x + w] = sample[:, :, None]
        return image

    def tap(self, x, y):
        self.taps.append((x, y))
        if self.mode == "servant" and (x, y) == raising.ENHANCE_BUTTON:
            self.mode = "asks" if self.offers else "servant"
        elif self.mode == "servant" and (x, y) in raising.SKILLS and not self.never:
            self.chosen = raising.SKILLS.index((x, y)) + 1
        elif self.mode == "asks" and (x, y) == raising.CANCEL:
            self.mode = "servant"
        elif self.mode == "asks" and self.deaf:
            self.deaf -= 1
        elif self.mode == "asks":
            assert (x, y) == raising.OK
            self.qp -= self.takes
            self.mode, self.left = "animation", self.animation
        elif self.mode == "animation" and not self.never:
            assert (x, y) == raising.NEXT, "a button was tapped during the animation"
            self.left -= 1
            if self.left <= 0:
                self.mode = "news" if self.news else "servant"
        elif self.mode == "news":
            if (x, y) == raising.CLOSE_NEWS:
                self.news -= 1
                self.mode = "news" if self.news else "servant"


@pytest.fixture
def file(tmp_path):
    def write(**more):
        path = tmp_path / "roster.json"
        path.write_text(json.dumps(roster(**more)), encoding="utf-8")
        return path

    return write


def quiet(s):
    pass


def test_a_skill_is_raised(monkeypatch, file):
    cost = skill_cost(EURYALE, 1)
    path = file(items=dict(cost.items) | {"bone": 7}, qp=cost.qp + 5)
    game = Enhancing(monkeypatch, cost.qp + 5, cost.qp)
    assert raising.raise_skill(path, game, "Euryale", 30, 1, sleep=quiet)
    assert game.opened == ("servant_skill", "Euryale", 30) and game.mode == "servant"
    assert game.taps[:2] == [raising.ENHANCE_BUTTON, raising.OK]  # the first skill is chosen already
    now = json.loads(path.read_text(encoding="utf-8"))
    assert now["servants"][0]["skill_levels"] == [2, 1, 1] and now["_resources"] == {"qp": 5, "apples": {"gold": 3}}
    assert now["_items"] == [{"key": "bone", "name": "bone", "count": 7}]


def test_the_right_skill_is_raised(monkeypatch, file):
    cost = skill_cost(EURYALE, 1)
    game = Enhancing(monkeypatch, cost=cost.qp)
    assert raising.raise_skill(path := file(items=cost.items, _locked_skills=[]), game, "Euryale", 30, 3, sleep=quiet)
    assert game.taps[:3] == [raising.SKILLS[2], raising.ENHANCE_BUTTON, raising.OK] and game.chosen == 3
    assert json.loads(path.read_text(encoding="utf-8"))["servants"][0]["skill_levels"] == [1, 1, 2]
    game = Enhancing(monkeypatch, cost=cost.qp, never=True)  # it stays with the first one, at the same price
    with pytest.raises(ScreenLost, match="not chosen"):
        raising.raise_skill(file(items=cost.items, _locked_skills=[]), game, "Euryale", 30, 3, sleep=quiet)
    assert raising.ENHANCE_BUTTON not in game.taps


def test_a_dialog_that_stays_is_cancelled(monkeypatch, file):
    cost = skill_cost(EURYALE, 1)
    game = Enhancing(monkeypatch, cost=cost.qp)
    game.deaf = 99
    assert not raising.raise_skill(file(items=cost.items), game, "Euryale", 30, 1, sleep=quiet)
    assert game.taps[-1] == raising.CANCEL and game.mode == "servant" and game.qp == 1_000_000


@pytest.mark.parametrize("cap,locked", [(30, [3]), (50, [])])
def test_a_servant_ascends(monkeypatch, file, cap, locked):
    cost = ascension_cost(EURYALE, ascensions_done(70, cap))
    path = file(items=cost.items, qp=cost.qp, level=cap, _max_level=cap, _locked_skills=[2, 3] if cap == 30 else [3])
    game = Enhancing(monkeypatch, cost.qp, cost.qp, news=2)
    assert raising.ascend(path, game, "Euryale", None, sleep=quiet)
    assert game.opened == ("servant_ascension", "Euryale", None) and game.taps[0] == raising.ENHANCE_BUTTON
    card = json.loads(path.read_text(encoding="utf-8"))["servants"][0]
    assert (card["level"], card["_max_level"], card["_locked_skills"]) == (cap, cap + 10, locked)


@pytest.mark.parametrize("why", ["another price", "not offered", "nothing taken"])
def test_nothing_is_written_that_did_not_happen(monkeypatch, file, why):
    cost = skill_cost(EURYALE, 1)
    path = file(items=cost.items, qp=cost.qp)
    before = path.read_text(encoding="utf-8")
    more = {"another price": {"cost": cost.qp + 1}, "not offered": {"offers": False}, "nothing taken": {"takes": 0}}[why]
    game = Enhancing(monkeypatch, cost.qp, **{"cost": cost.qp, **more})
    assert not raising.raise_skill(path, game, "Euryale", 30, 1, sleep=quiet)
    assert path.read_text(encoding="utf-8") == before
    assert (raising.ENHANCE_BUTTON in game.taps) is (why != "another price") and (raising.OK in game.taps) is (why == "nothing taken")


def test_a_result_that_does_not_end(monkeypatch, file):
    cost = skill_cost(EURYALE, 1)
    with pytest.raises(ScreenLost, match="did not end"):
        raising.raise_skill(file(items=cost.items), Enhancing(monkeypatch, cost=cost.qp, never=True), "Euryale", 30, 1, sleep=quiet)


def test_what_cannot_be_raised(monkeypatch, file):
    game, everything = Enhancing(monkeypatch), {key: 999 for key in ITEM_KEYS.values()}
    refused = [(raising.raise_skill, {}, (30, 1), "more than the account has"), (raising.raise_skill, {"items": everything}, (30, 2), "not unlocked"),
               (raising.raise_skill, {"items": everything, "skill_levels": [9, 1, 1]}, (30, 1), "Crystallized Lore"),
               (raising.raise_skill, {"items": everything, "skill_levels": [10, 1, 1]}, (30, 1), "not possible"),
               (raising.raise_skill, {"items": everything}, (12, 1), "no Euryale with level 12"),
               (raising.ascend, {"items": everything, "level": 29}, (29,), "level 30 first"),
               (raising.ascend, {"items": everything, "level": 70, "_max_level": 70}, (70,), "not possible")]
    for act, more, where, why in refused:
        with pytest.raises(ValueError, match=why):
            act(file(**more), game, "Euryale", *where, sleep=quiet)
    with pytest.raises(Forbidden, match="Lore"):
        raising.RaiseWalk(game, sleep=quiet).raise_skill("Euryale", 30, 1, skill_cost(EURYALE, 9))
    assert not game.taps and game.opened is None


# -- the tools ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,where,screen", [("raise_skill", {"skill": 1}, "servant_skill"), ("ascend_servant", {}, "servant_ascension")])
def test_the_tools(monkeypatch, file, name, where, screen):
    cost = skill_cost(EURYALE, 1) if where else ascension_cost(EURYALE, 0)
    path, game = file(items=cost.items, qp=cost.qp), Enhancing(monkeypatch, cost.qp, cost.qp)
    monkeypatch.setattr(tools.FGOToolbox, "_start", lambda self, *screens: (game, None))

    def call(dry_run=False, spend=("materials", "qp"), **more):
        cfg = make_config(bridge={"enabled": False}, policy={"spend": list(spend)}, roster_path=str(path))
        return FGOToolbox(cfg, game, dry_run, sleep=quiet).call(name, {"servant": "Euryale", **where, **more})

    price = {"qp": cost.qp, "items": dict(cost.items)}
    assert call(dry_run=True)["data"] == {"dry_run": True, **price} and not game.taps
    assert "materials" in call(spend=("embers", "qp"))["error"] and "level 7" in call(level=7)["error"] and not game.taps
    game.offers = False
    assert "scan_account" in call()["error"]
    game.offers = True
    assert call()["data"] == {"dry_run": False, **price} and game.opened == (screen, "Euryale", None)
    assert "more than the account has" in call()["error"] or "level 40 first" in call()["error"]
