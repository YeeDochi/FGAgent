"""Putting the cards of all pages together, and into a roster."""
from dataclasses import replace

import pytest

from harness import account_scan as scan
from harness.face_cache import Face
from harness.roster_scanner import load_roster, save_roster
from harness.spirit_list import APPEND_LIST, SKILL_LIST, Tile


# -- the cards of a scan ------------------------------------------------------------------------
def card(number, level=1, most=90, **more):
    face = Face(number, f"S{number}", "saber", 5, "") if number is not None else None
    return Tile(0, 0, 0, 0, "gold", level=level, max_level=most, face=face, **more)


EMBER = card(0, 1, 1, material="ember", class_name="ALL")
UNCLEAR = card(None, None, None, runner_up="Somebody")


def pages(cards, columns=8, rows=3, step=2):
    """As the scroller would see them: some rows are on two pages."""
    grid = [cards[i : i + columns] for i in range(0, len(cards), columns)]
    for first in range(0, len(grid), step):
        yield first, [replace(t, row=r, column=c) for r, row in enumerate(grid[first : first + rows])
                      for c, t in enumerate(row)]


FOU = Tile(0, 0, 0, 0, "silver", 1, 1, face=Face(0, "포우", "", 3, ""), material="fou", class_name="ALL")
CARDS = [card(2, 90), card(37, 80), card(2, 1), card(77, 1), *[EMBER] * 17, card(37, 1, 1, material="np_up")]


def test_cards_are_put_together_in_order():
    cards = scan.collect(pages(CARDS), total=22)
    assert [(t.face.collection_no, t.level) for t in cards.values()] == [(t.face.collection_no, t.level) for t in CARDS]
    assert {n: len(c) for n, c in scan.servants_of(cards).items()} == {2: 2, 37: 1, 77: 1}
    assert scan.count_materials(cards) == {"embers": {"5*/ALL": 17}, "fous": {}, "np_up": {"37": 1}}


def test_fous_are_counted_by_name_and_class():
    assert scan.count_materials(placed(FOU, FOU, replace(FOU, class_name="saber")))["fous"] == {"포우/ALL": 2, "포우/saber": 1}


def test_an_incomplete_or_contradicting_scan_is_refused():
    with pytest.raises(scan.ScanError, match="the game says 23"):
        scan.collect(pages(CARDS), total=23)
    with pytest.raises(scan.ScanError, match="not seen, the first in row 2"):
        scan.collect([p for p in pages(CARDS, rows=1, step=1) if p[0] != 1])
    other = [*CARDS[:16], card(5), *CARDS[17:]]
    with pytest.raises(scan.ScanError, match="read in two ways, e.g. row 3, column 1"):
        scan.collect([*pages(CARDS), *pages(other)])
    with pytest.raises(scan.ScanError, match="1 cards are not certain, e.g. row 1, column 1: not certain .Somebody"):
        scan.collect(pages([UNCLEAR, *CARDS]))
    with pytest.raises(scan.ScanError, match="empty"):
        scan.collect([])


def test_what_one_page_left_open_comes_from_another():
    half = replace(EMBER, class_name="")
    cards = scan.collect([(0, [replace(half, column=0), replace(card(5, None, None), column=1)]),
                          (0, [replace(EMBER, column=0), replace(card(5, 60, 80), column=1)]),
                          (0, [replace(half, column=0), replace(UNCLEAR, column=1)])])
    assert cards[0].class_name == "ALL" and (cards[1].face.collection_no, cards[1].level, cards[1].max_level) == (5, 60, 80)
    with pytest.raises(scan.ScanError, match="not certain"):
        scan.collect([(0, [half]), (0, [half])])
    with pytest.raises(scan.ScanError, match="two ways"):
        scan.collect([(0, [EMBER]), (0, [replace(EMBER, class_name="saber")])])


def test_materials_may_be_unclear_if_only_servants_matter():
    cards = scan.collect(pages([*CARDS[:4], UNCLEAR]), servants_only=True)
    assert len(cards) == 4


def test_unread_skill_levels_are_refused():
    row = [card(n, skill_levels=(1, 0, 0)) for n in (2, 37, 77, 5)]
    assert len(scan.collect(pages([*row, card(6, skill_levels=(1, 1, 1))], 5), layout=SKILL_LIST)) == 5
    with pytest.raises(scan.ScanError, match="not certain, e.g. row 1, column 5"):
        scan.collect(pages([*row, card(6)], 5), layout=SKILL_LIST)


# -- into the roster ----------------------------------------------------------------------------
def scans(level, np_level, skills):
    return [scan.collect(pages(c)) for c in (level, np_level)] + [scan.collect(pages(skills, 5), layout=SKILL_LIST)]


def test_the_best_card_of_a_servant_counts(tmp_path):
    from trismegistus import orchestrator

    path = tmp_path / "roster.json"
    save_roster(path, {**load_roster(path), "servants": [{"name": "Mash Kyrielight", "level": 80, "append2": 10}]})
    level = [card(37, 90), card(37, 1), card(434, 1), EMBER]
    np_level = [card(37, 2, 5), card(434, 1, 5), card(37, 1, 5)]
    skills = [card(37, 1, skill_levels=(1, 0, 0)), card(37, 90, skill_levels=(10, 4, 0)), card(434, skill_levels=(1, 0, 0))]
    append = scan.collect(pages([card(37, 90, skill_levels=(0, 7, 0, 0, 1)), card(37, 1, skill_levels=(0,) * 5),
                                 card(434, skill_levels=(0,) * 5)], 6), layout=APPEND_LIST)
    roster = scan.merge_into_roster(load_roster(path), *scans(level, np_level, skills), append)
    kept, new = roster["servants"]
    assert kept["append2"] == 10 and roster["_not_in_last_scan"] == ["Mash Kyrielight"]
    assert (new["level"], new["np_level"], new["skill_levels"], new["_locked_skills"], new["_cards"]) == (90, 2, [10, 4, 1], [3], 2)
    assert (new["append2"], new["append5"], new["_append_skills"]) == (7, 1, [0, 7, 0, 0, 1])
    assert [(s["collection_no"], s["level"]) for s in roster["_unsupported_servants"]] == [(434, 1)]
    assert roster["_materials"]["embers"] == {"5*/ALL": 1}
    save_roster(path, roster)
    assert len(orchestrator.load_account(str(path))[0]) == 2


def test_scans_of_different_lists_are_not_mixed():
    with pytest.raises(scan.ScanError, match="same cards of 1 servants, e.g. No.77"):
        scan.merge_into_roster({"servants": []}, *scans([card(37), card(77)], [card(37)], [card(37, skill_levels=(1, 1, 1))])[:2])


def ce(number, name, rarity, level, most):
    return Tile(0, 0, 0, 0, "gold", level, most, face=Face(number, name, "", rarity, "f.png"), score=1)


def test_craft_essences_in_the_roster():
    roster = {"servants": [], "ces": ["golden_sumo"], "_ces": [1]}
    scan.merge_ces(roster, dict(enumerate([
        ce(34, "컬라이더스코프", 5, 1, 20), ce(34, "컬라이더스코프", 5, 100, 100), ce(34, "컬라이더스코프", 5, 60, 60),
        ce(261, "골든 스모", 5, 80, 80), ce(48, "검은 성배", 5, 30, 40), ce(9, "이름 없음", 4, 1, 80), ce(8, "셋", 3, 1, 20),
        ce(2159, "EXP 카드", 4, 1, 1)])))
    assert roster["_ce_exp"] == {"4*": 1}
    assert roster["ces"] == ["kaleidoscope", "kaleidoscope_mlb", "kaleidoscope", "black_grail"]  # Golden Sumo is not MLB
    first, *others = roster["_ces"]
    assert first == {"collection_no": 34, "name": "컬라이더스코프", "rarity": 5, "copies": 3, "limit_breaks": 4, "level": 100,
                     "mlb_copies": 1}
    assert [(c["collection_no"], c["limit_breaks"]) for c in others] == [(261, 3), (48, 1), (9, 4), (8, 0)]
    with pytest.raises(scan.ScanError, match="does not exist"):
        scan.merge_ces({}, {0: ce(34, "컬라이더스코프", 5, 1, 50)})


def test_the_simulator_knows_the_keys_of_the_craft_essences():
    from simulator import CRAFT_ESSENCES

    assert {k for keys in scan.SIMULATED_CES.values() for k in keys if k} == set(CRAFT_ESSENCES)


def test_new_cards_end_where_the_known_ones_begin():
    known = list(range(100, 130))
    assert scan.newer_than([7, 5, *known[:10]], known) == (2, 0)
    assert scan.newer_than(known[:10], known) == (0, 0)
    assert scan.newer_than([7, 5, *known[:7]], known) is None  # too few to be sure
    assert scan.newer_than([7, *known[1:12]], known) == (1, 1)  # the newest of the known ones was sold
    assert scan.newer_than([7, *known[:4], *known[5:20]], known) == (5, 5)
    assert scan.newer_than([7, 5], []) is None


def test_the_order_of_the_newest_cards_goes_on_from_the_last_time():
    known = list(range(100, 130))
    roster = {"_newest": known}
    scan.remember_newest(roster, placed(*[card(n) for n in (7, 5, *known[:10])]))
    assert roster["_newest"] == [7, 5, *known][: scan.NEWEST]
    scan.remember_newest(roster, placed(card(9)))  # nothing shows how the two hang together
    assert roster["_newest"] == [9]


def in_list(*tiles, layout=SKILL_LIST):
    return [(row, [replace(t, row=0, column=c) for c, t in enumerate(tiles[row * layout.columns : (row + 1) * layout.columns])])
            for row in range(-(-len(tiles) // layout.columns))]


def test_a_list_is_read_down_to_level_1():
    top = [card(2, 90, skill_levels=(4, 4, 4)), card(3, 60, skill_levels=(1, 1, 0))]
    low = [card(4, 1, skill_levels=(1, 0, 0)), card(5, 1)]
    cards = scan.collect_top(in_list(*top, *low), SKILL_LIST)
    assert [t.level for t in cards.values()] == [90, 60]
    assert scan.collect_top(in_list(*low), SKILL_LIST) == {}
    for wrong in ([low[0], *top], [top[1], top[0]]):  # smart sorting, or the lowest first
        with pytest.raises(scan.ScanError):
            assert not scan.collect_top(in_list(*wrong), SKILL_LIST)
            raise scan.ScanError("begins with level 1")


def placed(*tiles):
    return dict(enumerate(tiles))


def test_only_what_changed_is_put_into_the_roster():
    whole = placed(card(2, 50, skill_levels=(1, 1, 1)), card(5, 1), card(5, 1), card(11, 1))
    skills = placed(*(replace(t, skill_levels=(1, 1, 1)) for t in whole.values()))
    appends = placed(*(replace(t, skill_levels=(0,) * 5) for t in whole.values()))
    roster = scan.merge_into_roster({"servants": [], "ces": []}, whole, placed(*(replace(t, level=1) for t in whole.values())),
                                    skills, appends, newest=placed(*[card(n, None) for n in (5, 11, 2, 5)]))
    assert roster["_newest"] == [5, 11, 2, 5] and scan.is_scanned(roster)
    materials = roster["_materials"]
    grown = card(2, 80, skill_levels=(6, 1, 1))
    new = scan.merge_changes(roster, newest=placed(*[card(n, None, None, skill_levels=(1, 0, 0)) for n in (16, 5, 11, 2, 5)]),
                             by_skill=placed(grown), by_append=placed(replace(grown, skill_levels=(0, 3, 0, 0, 0))),
                             by_np=placed(card(5, 2, 5)))
    by_number = {scan_number(e): e for e in new["servants"]}
    assert set(by_number) == {2, 5, 11, 16} and new["_materials"] == materials and not new["_not_in_last_scan"]
    assert (by_number[2]["level"], by_number[2]["skill_levels"], by_number[2]["append2"]) == (80, [6, 1, 1], 3)
    assert (by_number[5]["level"], by_number[5]["np_level"], by_number[5]["_cards"]) == (1, 2, 2)
    assert (by_number[16]["level"], by_number[16]["np_level"], by_number[16]["_locked_skills"]) == (1, 1, [2, 3])
    assert new["_newest"] == [16, 5, 11, 2, 5]
    gone = scan.merge_changes(new, newest=placed(card(16, None, None, skill_levels=(1, 0, 0))), by_skill={}, by_append={}, by_np={})
    assert [scan_number(e) for e in gone["servants"] if e["name"] in gone["_not_in_last_scan"]] == [2]  # it had level 80
    with pytest.raises(scan.ScanError, match="same cards of 1 servants, e.g. No.2"):
        scan.merge_changes(new, newest={}, by_skill=placed(grown), by_append={}, by_np={})
    with pytest.raises(scan.ScanError, match="newest"):
        scan.merge_changes(new, newest={}, by_skill={}, by_append={}, by_np=placed(card(17, 2, 5)))


def test_two_accounts_are_not_mixed():
    def roster(**levels):
        return {"servants": [{"name": n, "level": v, "_cards": 1} for n, v in (("Altria Pendragon", levels["a"]), ("Mash Kyrielight", 70),
                                                                              ("Arash", 60), ("Boudica", 50))]}

    cards = placed(card(2, 90), card(1, 80), card(16, 60))
    assert not scan.is_other_account(roster(a=80), cards)  # one was sold
    assert scan.is_other_account(roster(a=100), cards)  # and one has a lower level
    assert scan.is_other_account(roster(a=80), {})
    assert not scan.is_other_account({"servants": []}, cards)
    assert not scan.is_other_account({"servants": [{"name": "Arash", "level": 60}]}, {})  # entered by hand, perhaps wrong


def scan_number(entry):
    from harness.roster_scanner import _collection_no

    return _collection_no(entry["name"])


def test_what_changed_is_told():
    old = {"servants": [{"name": "Mash Kyrielight", "level": 70}, {"name": "Arash", "level": 60}]}
    new = {"servants": [{"name": "Mash Kyrielight", "level": 80, "_name_kr": "마슈"}, {"name": "Arash", "level": 60}, {"name": "Iyo"}]}
    assert scan.changes(old, new) == ["  마슈: level 70 -> 80", "+ Iyo"]
