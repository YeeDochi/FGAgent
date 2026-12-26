"""Sheba's part of a story battle: the friend, the own party, and putting it into the game before the sortie."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from harness import navigator, story_party as sp
from harness.face_cache import Face
from harness.geometry import Point
from harness.party_cards import PartyMember
from harness.party_setup import Member, PartyError, total_cost
from harness.quest_row import NextQuest
from harness.story_battles import load_battles
from test_harness import FakeWorld, navigate, needs_faces
from test_support_pick import Lists, servant

BATTLE = "1000008/1"
FAR = ((37,), .9)  # the model would like somebody better than all who are there, on the tab "caster"
OWN = [(1, 40), (12, 80), (15, 60), (17, 50), (26, 60), (35, 30), (38, 70), (47, 60), (64, 60)]


@pytest.fixture
def roster(tmp_path):
    path = tmp_path / "roster.json"
    path.write_text(json.dumps({"servants": [{"name": str(n), "level": level} for n, level in OWN],
                                "ces": ["kaleidoscope", "black_grail"], "_party_limit": 60}), encoding="utf-8")
    return path


# -- the choice ----------------------------------------------------------------------------------
def test_skills_of_a_friend_are_guessed_from_the_level():
    assert [sp.Friend(1, level).skills[0] for level in (1, 20, 90, 100, 120)] == [1, 2, 9, 10, 10]


def test_the_hardest_battle_has_the_most_hp():
    battles = {b.key: b for b in load_battles() if b.key.startswith("1000008/")}
    assert len(battles) > 1

    def hp(b):
        return sum(e.max_hp + sum(e.break_bars) for w in b.waves for e in (*w.front.values(), *w.reserve))

    assert hp(sp.hardest(list(battles.values()))) == max(map(hp, battles.values()))


@needs_faces
def test_a_plan_has_one_of_the_friends_and_keeps_to_the_cost(roster):
    friends = [sp.Friend(37, 80), sp.Friend(2, 90), sp.Friend(11, 30)]
    plan = sp.plan(roster, BATTLE, friends)
    assert plan.friend in friends and plan.battle == BATTLE and 0 <= plan.win <= 1
    assert 2 <= len(plan.members) <= 5 and total_cost(plan.members) <= 60
    assert len({m.servant for m in plan.members}) == len(plan.members)
    assert all((m.servant, m.level) in OWN for m in plan.members)
    assert total_cost(sp.plan(roster, BATTLE, friends[:1], 30).members) <= 30  # the game's own limit counts more
    assert plan == sp.plan(roster, BATTLE, friends)


@needs_faces
def test_what_cannot_be_planned(roster, tmp_path):
    friend = [sp.Friend(2, 90)]
    for args in ((roster, BATTLE, []), (roster, "1/1", friend), (roster, BATTLE, friend, 1)):
        with pytest.raises(ValueError):
            sp.plan(*args)
    alone = tmp_path / "alone.json"
    alone.write_text(json.dumps({"servants": [{"name": "1", "level": 1}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="too few"):
        sp.plan(alone, BATTLE, friend)


@needs_faces
@pytest.mark.parametrize("count", [2, 3, 4, 5])
def test_a_small_account_takes_everybody(tmp_path, count):
    few = tmp_path / "few.json"
    numbers = [1, 12, 351, 15, 64][:count]
    few.write_text(json.dumps({"servants": [{"name": str(n), "level": 50} for n in numbers]}), encoding="utf-8")
    plan = sp.plan(few, BATTLE, [sp.Friend(2, 90)])
    assert sorted(m.servant for m in plan.members) == sorted(numbers)


@needs_faces
def test_friends_whom_the_simulator_does_not_know(roster):
    known = sp.Friend(2, 90)
    assert sp.plan(roster, BATTLE, [sp.Friend(99999, 120), known]).friend == known
    with pytest.raises(ValueError, match="nobody"):
        sp.plan(roster, BATTLE, [sp.Friend(99999, 120)])


@needs_faces
def test_the_party_of_the_last_battle_stays_if_it_is_about_as_good(roster, monkeypatch):
    friends = [sp.Friend(37, 80), sp.Friend(2, 90)]
    best = sp.plan(roster, BATTLE, friends)
    assert best.before is None and not best.kept and {f for f, _ in best.friends} == set(friends)
    other = [Member(35, 1), Member(26), Member(17)]  # the levels are those of today

    monkeypatch.setattr(sp, "KEEP_WITHIN", 1.0)
    kept = sp.plan(roster, BATTLE, friends, current=other)
    assert kept.kept and kept.before == kept.win and kept.after == best.win and [(m.servant, m.level) for m in kept.members] == [(35, 30), (26, 60), (17, 50)]
    monkeypatch.setattr(sp, "KEEP_WITHIN", -1.0)
    new = sp.plan(roster, BATTLE, friends, current=other)
    assert not new.kept and new.before == kept.win and (new.members, new.friend) == (best.members, best.friend)


@needs_faces
def test_a_party_that_the_account_does_not_have_any_more(roster, monkeypatch):
    monkeypatch.setattr(sp, "KEEP_WITHIN", 1.0)
    friend = [sp.Friend(2, 90)]
    for gone in ([Member(35), Member(2)], [Member(35)], [Member(35, ce=1), Member(26)], [Member(12), Member(35, ce=34), Member(26, ce=34)]):
        assert sp.plan(roster, BATTLE, friend, current=gone).before is None
    worn = [Member(12, ce=34, ce_mlb=False), Member(35)]
    assert sp.plan(roster, BATTLE, friend, current=worn).members[0].ce == 34
    assert sp.plan(roster, BATTLE, friend, 30, worn).before is None  # it costs too much now


def test_the_last_party_is_in_the_roster(roster):
    before, party = json.loads(roster.read_text(encoding="utf-8")), (Member(12, 80, 34, True), Member(15, 60))
    assert sp.last_party(roster) == ()
    sp.remember_party(roster, party)
    assert sp.last_party(roster) == (Member(12, None, 34, True), Member(15))
    assert json.loads(roster.read_text(encoding="utf-8")).items() >= before.items()


@needs_faces
def test_servants_are_called_as_in_the_game():
    assert [sp.servant_name(n) for n in (1, 2, 99999)] == ["마슈 키리에라이트", "알트리아 펜드래곤", "No.99999"]


def test_the_reasons_for_the_player():
    friends = tuple((sp.Friend(n, 90), strength) for n, strength in ((2, .8), (37, .791), (11, .5), (8, .4)))
    plan = sp.StoryParty(BATTLE, friends[0][0], (), .93, .8, friends)
    friend, party = plan.reasons(str)
    assert friend == "프렌드: 2 Lv.90. 예상 승률 93%, 점수 80.0점(승률, 턴 수, 생존)으로 4명 중 가장 높음. 다음 후보: 37 79.1점, 11 50.0점"
    assert "새로 짬" in party
    plan = replace(plan, before=.6, after=.93)
    assert plan.reasons(str)[1] == "파티: 바꿈. 예상 승률이 지금 파티로는 60%, 새로 짜면 93%"
    assert "그대로" in replace(plan, kept=True).reasons(str)[1]
    assert "후보" not in replace(plan, friends=friends[:1]).reasons(str)[0]


def on_screen(*cards):
    return [PartyMember(slot, Face(n, str(n), "saber", 5, "") if n else None, ce) for slot, n, ce in cards]


def test_a_party_that_is_there_already():
    plan = sp.StoryParty(BATTLE, sp.Friend(2, 90), (Member(12, 80, 34), Member(15), Member(17), Member(1)), 1.0, 1.0)
    ce = "kaleidoscope"
    there = on_screen((0, 15, None), (1, 12, ce), (2, 2, None), (3, 1, None), (4, 17, None))
    assert plan.is_in(there, 2)
    assert not plan.is_in(there, None)
    assert not plan.is_in(on_screen((0, 15, None), (1, 12, None), (2, 2, None), (3, 1, None), (4, 17, None)), 2)  # no CE
    assert not plan.is_in(on_screen((0, 1, None), (1, 12, ce), (2, 2, None), (3, 15, None), (4, 17, None)), 2)  # another front
    assert not plan.is_in(on_screen((0, 15, None), (1, None, None), (2, 2, None), (3, 1, None), (4, 17, None)), 2)
    assert not plan.is_in(there[:-1], 2)
    full = replace(plan, members=(Member(12, 80, 34, True), *plan.members[1:]))
    assert full.is_in(there, 2) and full.is_in(there, 2, full.members)
    assert not full.is_in(there, 2, [Member(12, None, 34, False)])  # the one of the last battle has no limit breaks


# -- in the game ---------------------------------------------------------------------------------
class Walk:
    """Stands for PartyWalk. `limits`: the highest cost that the game shows at each look, `error`: why nothing is put in."""

    def __init__(self, limits=(60,), error=None):
        self.limits, self.error, self.done, self.seen_limit = list(limits), error, [], None

    def __call__(self, device, **kw):
        self.device = device
        return self

    def show(self, party):
        self.done.append(f"show {party + 1}")

    def limit(self):
        self.done.append("limit")
        self.seen_limit = self.limits[0]
        return self.seen_limit

    def set_party(self, members, party, *, overwrite=False, known=()):
        assert overwrite
        self.known = known
        self.seen_limit = self.limits[0]
        if self.error:
            raise PartyError(self.error)
        if sum(m.level for m in members) > self.seen_limit:  # in these tests, the level is the cost
            raise PartyError("too expensive")
        self.done.append((party + 1, [m.servant for m in members]))


class Game:
    """A story quest whose name is readable, with two supports, and a planner that wants the weaker one."""

    def __init__(self, monkeypatch, roster, walk=None, wanted=(15, 20), battles=None, there=(), size=(1920, 1080), wishes=((15,), .805),
                 lists=None, good=(), **over):
        self.world = FakeWorld(size, "menu", lists=[(0, 1, 2)], after=["withdraw"], ap=1)
        self.walk, self.plans, self.current, self.there = walk or Walk(), [], [], there
        first = [(0, 90, False, servant()), (1, 20, False, servant(3, 15)), (2, 95, False, None)]
        Lists(monkeypatch, self.world, lists or {"all": [first]}, good)
        battles = [b for b in load_battles() if b.key == BATTLE] if battles is None else battles
        monkeypatch.setattr(navigator, "way_back", lambda frame: navigator.CLOSE_LIST)
        monkeypatch.setattr(navigator, "read_quest", lambda frame, at: NextQuest("마슈의 특훈", tuple(battles), 1))
        monkeypatch.setattr(navigator, "PartyWalk", self.walk)
        monkeypatch.setattr(navigator, "read_members", lambda frame, loc: list(self.there))
        monkeypatch.setattr(navigator, "party_support_slot", lambda frame, loc: 2)
        monkeypatch.setattr(sp, "plan", self.plan)
        monkeypatch.setattr(sp, "wishes", lambda roster, battle, limit=None, current=(): sp.Wishes(*wishes))
        monkeypatch.setattr(sp, "_tab", {15: "archer", 37: "caster"}.get)
        monkeypatch.setattr(sp, "servant_name", "No.{}".format)  # the names come with the pictures of the game
        self.wanted = sp.Friend(*wanted)
        self.nav = navigate(self.world, "story", **over)
        self.nav.roster = roster

    def plan(self, roster, battle, friends, limit=None, current=()):
        self.plans.append((battle, [f.servant for f in friends], limit))
        self.current.append(current)
        limit = limit or json.loads(roster.read_text(encoding="utf-8")).get("_party_limit", 99)
        return sp.StoryParty(battle, self.wanted, (Member(12, limit - 2), Member(17, 1), Member(1, 1)), .9, .8)

    def run(self, scrolls=False):
        assert self.nav.run().outcome == "defeated"
        if scrolls:
            return [entry for entry in self.world.log if entry != "battle"]
        return [entry for entry in self.world.log if entry not in ("battle", "scroll")]


def test_the_model_chooses_the_friend_and_the_party_is_put_in(monkeypatch, roster):
    sp.remember_party(roster, [Member(26), Member(35)])
    game = Game(monkeypatch, roster)
    assert game.run() == ["all:1"]  # not the strongest one
    assert game.current == [(Member(26), Member(35))] and [m.servant for m in sp.last_party(roster)] == [12, 17, 1]
    assert game.plans == [(BATTLE, [1, 15], None)]  # nobody asks about the unknown one
    assert game.walk.done == ["show 15", (15, [12, 17, 1])] and game.walk.device is game.world
    assert [m.servant for m in game.walk.known] == [26, 35]
    assert "battle" in game.world.log and game.nav._plan is None and game.nav._quest is None


@pytest.mark.parametrize("lost, current", [(BATTLE, ()), ("1000001/1", (Member(26), Member(35)))])
def test_the_party_that_lost_this_battle_does_not_stay(monkeypatch, roster, lost, current):
    """Somebody may have been raised for it, who has to get in even if that is not much better."""
    sp.remember_party(roster, [Member(26), Member(35)])
    game = Game(monkeypatch, roster, Walk([50]))
    game.nav.lost = {lost: 1}
    game.run()
    assert game.current == [current] * 2  # also when the limit has changed
    assert [m.servant for m in game.walk.known] == [26, 35]  # who is there already does not have to be put in again


@pytest.mark.parametrize("unread, chosen", [(3, True), (4, False)])
def test_the_name_of_the_quest_gets_some_looks_while_the_list_is_opening(monkeypatch, roster, caplog, unread, chosen):
    game = Game(monkeypatch, roster)
    read, looks = navigator.read_quest, []
    monkeypatch.setattr(navigator, "read_quest", lambda frame, at: looks.append(at) or (read(frame, at) if len(looks) > unread else None))
    game.run()
    assert (len(looks), bool(game.plans)) == (4, chosen)
    assert ("no party is chosen" in caplog.text) != chosen


def test_the_chosen_slot_is_the_one_of_the_settings(monkeypatch, roster):
    game = Game(monkeypatch, roster, recommended_party=3)
    game.run()
    assert game.walk.done == ["show 3", (3, [12, 17, 1])]


def test_the_same_party_is_not_put_in_again(monkeypatch, roster):
    game = Game(monkeypatch, roster, there=on_screen((0, 12, None), (1, 17, None), (2, 15, None), (3, 1, None)))
    game.run()
    assert game.walk.done == ["show 15"] and [m.servant for m in sp.last_party(roster)] == [12, 17, 1]


def test_a_second_look_before_the_same_party_is_put_in_again(monkeypatch, roster):
    game = Game(monkeypatch, roster)
    looks = [on_screen((0, None, None), (2, 15, None)), on_screen((0, 12, None), (1, 17, None), (2, 15, None), (3, 1, None))]
    monkeypatch.setattr(navigator, "read_members", lambda frame, loc: looks.pop(0) if len(looks) > 1 else looks[0])
    game.run()
    assert game.walk.done == ["show 15"]


def test_an_unknown_cost_limit_is_read_first(monkeypatch, roster):
    data = json.loads(roster.read_text(encoding="utf-8"))
    del data["_party_limit"]
    roster.write_text(json.dumps(data), encoding="utf-8")
    game = Game(monkeypatch, roster, Walk([40]))
    game.run()
    assert game.walk.done == ["show 15", "limit", (15, [12, 17, 1])] and game.plans[1:] == [(BATTLE, [15], 40)]
    assert json.loads(roster.read_text(encoding="utf-8"))["_party_limit"] == 40


def test_it_plans_again_if_the_limit_is_another_one(monkeypatch, roster):
    game = Game(monkeypatch, roster, Walk([50]))
    game.run()
    assert game.plans[1:] == [(BATTLE, [15], 50)] and game.walk.done == ["show 15", (15, [12, 17, 1])]
    assert json.loads(roster.read_text(encoding="utf-8"))["_party_limit"] == 50


def test_if_it_cannot_be_put_in_the_party_of_before_goes(monkeypatch, roster, caplog):
    game = Game(monkeypatch, roster, Walk(error="The servant No.12 is not in the list."))
    assert game.run() == ["all:1"] and "battle" in game.world.log
    assert game.walk.done == ["show 15", "show 9"] and "not in the list" in caplog.text
    assert sp.last_party(roster) == ()


LIMITED = next(b for b in load_battles() if b.limited)


@pytest.mark.parametrize("change", ["off", "limited", "no battle", "no account", "wide"])
def test_without_a_plan_the_strongest_support_and_the_party_of_the_game_go(monkeypatch, roster, change):
    over = {"off": {"story": {"auto_party": False}}, "limited": {"battles": [LIMITED]}, "no battle": {"battles": []},
            "wide": {"size": (2340, 1080)}}.get(change, {})
    game = Game(monkeypatch, roster, **over)
    if change == "no account":
        game.nav.roster = roster.with_name("none.json")
    assert game.run() == ["all:0"] and game.walk.done == game.plans == []


def test_a_failing_plan_does_not_stop_the_story(monkeypatch, roster):
    for name in ("wishes", "plan"):
        game = Game(monkeypatch, roster)
        monkeypatch.setattr(sp, name, lambda *a, **k: (_ for _ in ()).throw(ValueError("too few servants")))
        assert game.run() == ["all:0"] and game.walk.done == []


def test_the_party_stays_if_the_friend_has_gone(monkeypatch, roster):
    game = Game(monkeypatch, roster, wanted=(999, 1), wishes=FAR)
    assert game.run() == ["all:0"] and game.walk.done == []


def test_the_friend_is_found_again_although_the_list_stops_elsewhere(monkeypatch, roster):
    game = Game(monkeypatch, roster, wishes=FAR)
    game.world.lists = [(0, 1, 2, *[1] * 9)]  # long enough to scroll
    read, looks = navigator.read_supports, []

    def look(frame, loc):
        looks.append(read(frame, loc))
        if len(game.plans) < 2:  # one for those in the first view, one for all
            return looks[-1]
        # Now the friend only comes into view after the list has moved once, not at once as before
        [friend] = [s for s in looks[0] if s.level == 20]
        place = next(Point(friend.point.x, y + 70) for i, y in game.world._rows() if i == 1 and y >= 340)
        return [replace(friend, point=place)] if game.world.scroll else [s for s in looks[0] if s.level == 90]

    monkeypatch.setattr(navigator, "read_supports", look)
    log = game.run(scrolls=True)
    assert log[-2:] == ["scroll", "all:1"]
    assert game.walk.done == ["show 15", (15, [12, 17, 1])]


# -- how far it looks for the friend -----------------------------------------------------------
@needs_faces
def test_wishes_are_the_best_of_everybody(roster, monkeypatch):
    all_faces = sp.default_matcher().faces
    some = {2, 8, 37, 59, 70, 76, 77, 98, 106, 150, 196, 278, 312, 390}  # so that the test is quick
    monkeypatch.setattr(sp, "default_matcher", lambda: SimpleNamespace(faces=[f for f in all_faces if f.collection_no in some]))
    monkeypatch.setattr(sp, "WISHES", 5)
    wishes = sp.wishes(roster, BATTLE)
    stars = sorted({f.collection_no for f in all_faces if f.collection_no in some and f.rarity == 5})
    best = sp.plan(roster, BATTLE, [sp.Friend(n, 90) for n in stars])
    assert (wishes.servants[0], wishes.strength) == (best.friend.servant, best.strength) and len(wishes.servants) == 5
    assert wishes.is_near(best) and not wishes.is_near(replace(best, strength=best.strength - .02))
    assert wishes.text(str).startswith(f"찾는 프렌드: {best.friend.servant}, ")
    with pytest.raises(ValueError):
        sp.wishes(roster, "1/1")


@needs_faces
@pytest.mark.parametrize("servants, good, expected", [
    ((2, 8, 11, 59), (), ["saber", "archer"]),  # Artoria, Altera, Emiya, and Jeanne, who is on the "extra" tab
    ((2, 8, 11, 59), ("rider", "lancer"), ["saber", "lancer"]),  # a good class of which nobody is wanted, too
    ((2, 11, 12), ("archer", "saber"), ["archer", "saber"]),
    ((59, 106), ("assassin",), ["extra", "assassin"]),
    ((), ("caster",), ["saber", "caster"]),
])
def test_which_tabs_are_looked_at(servants, good, expected):
    assert sp.Wishes(servants, 1.0).tabs(good) == expected


def test_it_stops_at_the_first_friend_who_is_about_as_good_as_the_wishes(monkeypatch, roster):
    game = Game(monkeypatch, roster)
    assert game.run(scrolls=True) == ["all:1"] and len(game.plans) == 1


def test_it_looks_through_the_tabs_of_the_wishes(monkeypatch, roster):
    """The friend is on the tab of a class that is marked as good, further down."""
    weak, wanted = (0, 90, False, servant()), (2, 20, True, servant(3, 15))
    game = Game(monkeypatch, roster, wishes=FAR, good=("lancer", "archer"),
                lists={"all": [[weak]], "caster": [[weak]], "archer": [[weak], [wanted]], "lancer": [[wanted]]})
    assert game.run() == ["archer:2"]
    assert game.plans == [(BATTLE, who, None) for who in ([1], [15], [1, 15])]  # everybody once, and then all together


def test_somebody_who_is_still_in_view_is_picked_at_once(monkeypatch, roster):
    weak, wanted = (0, 90, False, servant()), (2, 20, True, servant(3, 15))
    game = Game(monkeypatch, roster, wishes=FAR, good=("archer",),
                lists={"all": [[weak]], "caster": [[weak]], "archer": [[weak], *[[wanted]] * 4]})
    log = game.run(scrolls=True)
    assert log == ["scroll"] * (2 + 2 + 3) + ["archer:2"]  # to the end of each list, and not once more
    # But not if the last tab is empty
    game = Game(monkeypatch, roster, wishes=FAR, good=("archer",), lists={"all": [[weak]], "caster": [[weak], *[[wanted]] * 4]})
    assert game.run(scrolls=True) == ["scroll"] * (2 + 3 + 1) + ["caster:2"]


def test_farming_never_touches_the_party(monkeypatch, roster):
    game = Game(monkeypatch, roster)
    game.nav.mode = "farm"
    game.nav.run()
    assert game.walk.done == game.plans == []


def test_limited_battles():
    battles = {b.key: b for b in load_battles()}
    assert battles["3000403/1"].limited  # only Mash and one more
    assert not battles[BATTLE].limited and not battles["2000303/4"].limited  # the support has to be at the front, as always
    assert sum(b.limited for b in battles.values()) == 310
