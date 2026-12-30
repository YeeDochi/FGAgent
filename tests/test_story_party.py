"""Sheba's part of a story battle: the friend, the own party, and whether the one of before stays."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from harness import party_plan, story_party as sp
from harness.face_cache import Face
from harness.party_cards import PartyMember
from harness.party_plan import Member, total_cost
from harness.roster_scanner import load_roster, save_roster
from harness.story_battles import load_battles
from sheba import deck_net
from trismegistus.orchestrator import load_account
from fake_screens import needs_faces

BATTLE = "1000008/1"
OWN = [(1, 40), (12, 80), (15, 60), (17, 50), (26, 60), (35, 30), (38, 70), (47, 60), (64, 60)]
IN_GAME = [Member(35, 1), Member(26), Member(17)]  # the levels are those of today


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


@pytest.fixture
def rated(monkeypatch):
    """Takes the place of Sheba, so that a new model does not change what is checked here. The function gets the chance to win
    and the strength of the party in the game. All others win 90% with a strength of 0.8, and 0.02 more with Artoria."""
    in_game = {o.servant.name for o in load_account({"servants": [{"name": str(m.servant)} for m in IN_GAME]})[0]}
    [artoria] = load_account({"servants": [{"name": "2"}]})[0]

    def ratings(in_the_game):
        def rate(parties):
            out = []
            for who, _ in parties:
                own = {s.name for i, s in enumerate(who) if i != sp.FRIEND_PLACE}
                win, strength = in_the_game if own == in_game else (.9, .8)
                out.append((win, strength + .02 * (who[sp.FRIEND_PLACE].name == artoria.servant.name)))
            return np.array(out)

        monkeypatch.setattr(deck_net.DeckEncoder, "encode", lambda self, parties: parties)
        monkeypatch.setattr(sp, "rate", rate)

    return ratings


@needs_faces
@pytest.mark.parametrize("less_win, less_strength, stays", [
    (0, 0, True),
    (sp.KEEP_WITHIN - .01, sp.KEEP_WITHIN_STRENGTH - .01, True),
    (0, sp.KEEP_WITHIN_STRENGTH + .01, False),  # it wins as often, but that says little in an easy battle
    (sp.KEEP_WITHIN + .01, 0, False),
])
def test_the_party_of_the_last_battle_stays_if_it_is_about_as_good(roster, rated, less_win, less_strength, stays):
    rated((.9 - less_win, .8 - less_strength))
    friends = [sp.Friend(37, 80), sp.Friend(2, 90)]
    best = sp.plan(roster, BATTLE, friends)
    assert best.before is None and not best.kept and [f for f, _ in best.friends] == friends[::-1]
    plan = sp.plan(roster, BATTLE, friends, current=IN_GAME)
    assert plan.kept is stays and plan.friend == best.friend == friends[1]
    assert plan.before == pytest.approx((.9 - less_win, .82 - less_strength)) and plan.after == (best.win, best.strength)
    if stays:
        assert (plan.win, plan.strength) == plan.before
        assert [(m.servant, m.level) for m in plan.members] == [(35, 30), (26, 60), (17, 50)]
    else:
        assert (plan.win, plan.strength, plan.members) == (*plan.after, best.members)


@needs_faces
def test_a_party_that_the_account_does_not_have_any_more(roster, monkeypatch):
    monkeypatch.setattr(sp, "KEEP_WITHIN", 1.0)
    monkeypatch.setattr(sp, "KEEP_WITHIN_STRENGTH", 1.0)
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


def test_a_stronger_servant_makes_the_party_outdated(roster):
    def save(**change):
        data = load_roster(roster)
        data["servants"][0] |= change
        save_roster(roster, data)
        return sp.is_outdated(roster)

    sp.remember_party(roster, [Member(12), Member(15)])
    assert not save() and not save(level=39)
    assert not save(skill_levels=[4, 4, 4])  # nobody knew them, so that is no news
    assert save(skill_levels=[4, 5, 4])
    assert save()  # until a party is put in
    sp.remember_party(roster, [Member(12), Member(15)])
    assert not sp.is_outdated(roster) and save(level=40)
    sp.remember_party(roster, [])
    data = load_roster(roster)
    data["servants"].append({"name": "2"})
    save_roster(roster, data)
    assert sp.is_outdated(roster)


@needs_faces
def test_servants_are_called_as_in_the_game():
    assert [sp.servant_name(n) for n in (1, 2, 99999)] == ["마슈 키리에라이트", "알트리아 펜드래곤", "No.99999"]


def test_the_reasons_for_the_player():
    friends = tuple((sp.Friend(n, 90), strength) for n, strength in ((2, .8), (37, .791), (11, .5), (8, .4)))
    plan = sp.StoryParty(BATTLE, friends[0][0], (), .93, .8, friends)
    friend, party = plan.reasons(str)
    assert friend == "프렌드: 2 Lv.90. 예상 승률 93%, 점수 80.0점(승률, 턴 수, 생존)으로 4명 중 가장 높음. 다음 후보: 37 79.1점, 11 50.0점"
    assert "새로 짬" in party
    plan = replace(plan, before=(.6, .55), after=(.93, .8))
    assert plan.reasons(str)[1] == "파티: 바꿈. 지금 파티는 60%에 55.0점, 새로 짜면 93%에 80.0점"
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


def test_somebody_who_is_not_recognised_is_the_one_from_before_if_the_others_are_still_there():
    """Same cases as in ShownPartyTest: some have a picture on the card that is too different from their portrait."""
    plan = sp.StoryParty(BATTLE, sp.Friend(2, 90), (Member(12, 50, 34, False), Member(35), Member(15), Member(64)), 1.0, 1.0)
    ce = "kaleidoscope"
    there = {0: (35, None), 1: (12, ce), 2: (2, None), 3: (64, None), 5: (15, None)}

    def is_in(changes, support=2, known=plan.members):
        cards = on_screen(*((slot, *card) for slot, card in sorted((there | changes).items()) if card))
        return plan.is_in(party_plan.filled(cards, support, known), support, known)

    assert is_in({5: (None, None)}) and is_in({1: (None, ce)})
    assert not is_in({1: (None, None)})  # another craft essence
    assert not is_in({3: (17, None), 5: (None, None)}) and not is_in({5: (None, None), 4: (None, None)})
    assert not is_in({3: (None, None), 5: None}) and not is_in({4: (None, None)})
    assert not is_in({1: (15, None), 5: (None, None)})  # in the other group
    assert not is_in({5: (None, None)}, known=()) and not is_in({5: (None, None)}, support=None)
    assert not is_in({0: (None, None), 1: (None, ce)})  # too few others to tell


def test_the_log_says_what_is_different():
    party = (Member(12, 50, 34, False), Member(35), Member(15), Member(64))
    cards = {0: (35, None), 1: (12, "kaleidoscope"), 2: (2, None), 3: (64, None), 5: (15, None)}

    def difference(changes, support=2):
        there = on_screen(*((slot, *card) for slot, card in (cards | changes).items() if card))
        return party_plan.difference(party, there, support, party)

    assert difference({}, None) == "the place of the support is not clear"
    assert difference({5: (None, None)}) == "place 6 has somebody who is not recognised; missing: No.15"
    assert difference({1: (12, "black_grail")}) == "place 2 has No.12 + CE 48; missing: No.12 + CE 34"
    assert difference({5: None}) == "missing: No.15"


def test_a_party_that_the_player_has_changed(roster):
    """Same cases as in ShownPartyTest."""
    sp.remember_party(roster, (Member(12, 80, 34, False), Member(35), Member(15), Member(64)))
    front, reserve = [(0, 35, None), (1, 12, "kaleidoscope"), (2, 2, None)], [(3, 64, None), (5, 15, None)]

    def changed(*cards, support=2):
        return sp.changed_party(roster, on_screen(*cards), support)

    assert changed(*front, *reserve) is None and changed(*front, *reserve, support=None) is None
    # Somebody who is not recognised is no sign of a change, unless another one is
    assert changed(front[0], (1, None, None), front[2], *reserve) is None
    assert changed(front[0], (1, None, None), front[2], (3, 17, None), (5, 15, None)) == ()
    # The front line first, with what is known of their craft essences
    assert changed((0, 17, "black_grail"), *front[1:], *reserve) == (Member(17, None, 48, False), Member(12, None, 34, False),
                                                                             Member(64), Member(15))
    assert [m.servant for m in changed(*front, reserve[0])] == [35, 12, 64]
    assert changed(front[2]) == ()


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


def test_limited_battles():
    battles = {b.key: b for b in load_battles()}
    assert battles["3000403/1"].limited  # only Mash and one more
    assert not battles[BATTLE].limited and not battles["2000303/4"].limited  # the support has to be at the front, as always
    assert sum(b.limited for b in battles.values()) == 389
