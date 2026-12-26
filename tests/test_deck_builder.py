import json
import math
import time
from collections import Counter

import numpy as np
import pytest

from sheba import deck_builder as db
from sheba import deck_net as dn
from trismegistus import orchestrator as orc
from server.advisor import DEFAULT_MODEL, PolicyRunner
from harness.config import parse_config
from sheba.servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, BattleEngine, Enemy
from simulator.servant_pool import parse_servant

MODEL = DEFAULT_MODEL if (db.DATA_PATH.parents[1] / DEFAULT_MODEL).exists() else None
PARTY_NET = db.DATA_PATH.parents[1] / "models/deck_net.onnx"
BEFORE_RANKUPS = {"strengthened_skills": [True, False, False], "strengthened_np": False}  # Altria's, whose skill 1 has no quest
CES = ["kaleidoscope_mlb", "golden_sumo", "black_grail_mlb", "prisma_cosmos_mlb"]
needs_model = pytest.mark.skipif(MODEL is None, reason="no ONNX model")


def _enemy(class_name, hp, **kwargs):
    return Enemy(name=class_name, class_name=class_name, max_hp=hp, atk=9000, **kwargs)


def _waves():
    return [[_enemy("lancer", 40_000) for _ in range(3)], [_enemy("lancer", 200_000, np_aoe=True)]]


@pytest.fixture(scope="module")
def runner():
    return PolicyRunner(db.DATA_PATH.parents[1] / MODEL)


@pytest.fixture(scope="module")
def roster():
    return db.sample_random_roster(10, seed=1)


def test_random_roster_has_mixed_growth():
    roster = db.sample_random_roster(40, seed=3)
    servants = [r.servant for r in roster]
    assert len({r.key for r in roster}) == 40
    assert {s.np_level for s in servants} == {1, 2, 3, 4, 5}
    levels = {lv for s in servants for lv in s.skill_levels}
    assert levels == set(range(1, 11))
    # Fous add at most 1000, so ATK lies between 60% of the natural maximum and the maximum + 1000
    ratios = []
    for r in roster:
        grown = find_servant(r.key)
        assert grown.name == r.servant.name and grown.class_name == r.servant.class_name
        assert round(grown.atk * 0.6) <= r.servant.atk <= grown.atk + 1000
        ratios.append(r.servant.atk / grown.atk)
    assert max(ratios) - min(ratios) > 0.2


def test_random_roster_is_reproducible():
    assert db.sample_random_roster(8, seed=5) == db.sample_random_roster(8, seed=5)
    assert db.sample_random_roster(8, seed=5) != db.sample_random_roster(8, seed=6)
    with pytest.raises(ValueError):
        db.sample_random_roster(10_000)


def test_load_roster_applies_growth_and_nicknames(tmp_path):
    data = {"_comment": "main account", "servants": [
        {"name": "arcueid", "np_level": 2, "skill_levels": [10, 9, 1], "level_scale": 1.0, "fou_atk": 1000, "fou_hp": 990,
         "append2_level": 10, "append5_level": 1},
        {"name": "koyan", "np_level": 1, "skill_levels": [10, 8, 10], "level_scale": 0.9},
        {"name": "waver", "np_level": 5, "skill_levels": [1, 10, 6], "level_scale": 0.8, "fou_atk": 500},  # a preset
        {"name": 316},
    ], "ce_pool": ["golden_sumo", "golden_sumo", "kaleidoscope_mlb"]}
    path = tmp_path / "roster.json"
    path.write_text(json.dumps(data), encoding="utf-8-sig")  # Windows editors add a BOM
    roster, ce_pool = db.load_roster(path)
    assert (roster, ce_pool) == db.load_roster(data)
    assert ce_pool == data["ce_pool"]
    assert [r.key for r in roster] == ["arcueid", "koyan", "waver", "316"]

    arc, koyan, waver, oberon = (r.servant for r in roster)
    full = {r.key: find_servant(r.key) for r in roster}
    assert [s.name for s in (arc, koyan, waver, oberon)] == [s.name for s in full.values()]
    assert [s.np_level for s in (arc, koyan, waver)] == [2, 1, 5]
    assert [s.skill_levels for s in (arc, koyan, waver)] == [(10, 9, 1), (10, 8, 10), (1, 10, 6)]
    assert [(s.append2_level, s.append5_level) for s in (arc, koyan, waver)] == [(10, 1), (0, 0), (0, 0)]
    assert (arc.atk, arc.max_hp) == (full["arcueid"].atk + 1000, full["arcueid"].max_hp + 990)
    assert (koyan.atk, koyan.max_hp) == (round(full["koyan"].atk * 0.9), round(full["koyan"].max_hp * 0.9))
    assert waver.atk == round(full["waver"].atk * 0.8) + 500
    # The levels change the numbers, not just the labels
    assert arc.noble_phantasm.damage_mult > full["arcueid"].noble_phantasm.damage_mult
    assert waver.skills[0].cooldown == full["waver"].skills[0].cooldown + 2 and waver.skills[1] == full["waver"].skills[1]
    assert oberon == full["316"]  # nothing given: NP1, 10/10/10, max level, no Fous


def test_skills_that_are_not_unlocked_cannot_be_used():
    def usable(**extra):
        [entry], _ = db.load_roster({"servants": [{"name": "Gilgamesh", "skill_levels": [1, 1, 1], **extra}]})
        engine = BattleEngine()
        engine.reset([entry.servant], [[Enemy(name="e", class_name="saber", max_hp=10_000, atk=1_000)]], seed=0)
        return [k for i, k in engine.get_valid_skills() if i == 0], entry.servant

    everything, plain = usable()
    first, locked = usable(_locked_skills=[2, 3])
    assert (everything, first) == ([0, 1, 2], [0])
    assert locked.skills[0] == plain.skills[0] and len(locked.skills) == 3 and locked.atk == plain.atk
    assert usable(_locked_skills=[])[1] == plain
    with pytest.raises(ValueError, match="_locked_skills"):
        usable(_locked_skills="3")


def test_what_is_locked_does_not_count_for_choosing_a_party():
    def servant(**extra):
        [entry], _ = db.load_roster({"servants": [{"name": "Zhuge Liang", **extra}]})
        return entry.servant

    plain, locked = servant(), servant(_locked_skills=[2, 3])
    assert db.rated(plain) is plain
    assert [bool(sk.effects) for sk in db.rated(locked).skills] == [True, False, False]
    assert all(sk.effects for sk in locked.skills)  # the battle model learned to see them
    assert db._support_score(locked) == db._support_score(db.rated(locked)) < db._support_score(plain)
    assert db._own_total(locked, db.E.DEF_UP) == 0 < db._own_total(plain, db.E.DEF_UP)


def _altria(**extra):
    [entry], _ = db.load_roster({"servants": [{"name": "2", "np_level": 2, "skill_levels": [10, 6, 10], **extra}]})
    return entry


@pytest.mark.parametrize("given", [
    {"strengthened_skills": None, "strengthened_np": None}, {"strengthened_skills": [True] * 3, "strengthened_np": True}])
def test_rosters_without_rank_ups_mean_what_they_did(given):
    plain, explicit = _altria(), _altria(**given)
    [record] = [r for r in db._records() if r["collectionNo"] == 2]
    assert plain == db.RosterEntry(parse_servant(record, np_level=2, skill_levels=(10, 6, 10)), "2")
    assert (plain.strengthened_skills, plain.strengthened_np) == (None, None)
    assert explicit.servant == plain.servant
    assert db._dps_score(explicit.servant, _waves()) == db._dps_score(plain.servant, _waves())
    assert db._support_score(explicit.servant) == db._support_score(plain.servant)
    np.testing.assert_array_equal(*(dn.encode_deck_quest([e.servant], [None], _waves()) for e in (plain, explicit)))


def test_rank_ups_that_are_not_done():
    best, before = _altria(), _altria(**BEFORE_RANKUPS)
    assert (before.strengthened_skills, before.strengthened_np, before.key) == ((True, False, False), False, best.key)
    assert [s.name for s in before.servant.skills] == ["Charisma B", "Mana Burst A", "Intuition A"]
    assert (db._own_total(best.servant, db.E.NP_CHARGE) > 0) and db._own_total(before.servant, db.E.NP_CHARGE) == 0
    assert before.servant.noble_phantasm.damage_mult < best.servant.noble_phantasm.damage_mult
    assert (before.servant.np_level, before.servant.skill_levels, before.servant.atk) == (2, (10, 6, 10), best.servant.atk)
    assert db._dps_score(before.servant, _waves()) < db._dps_score(best.servant, _waves())
    # Each flag works alone
    assert _altria(strengthened_np=False).servant.skills == best.servant.skills
    assert _altria(strengthened_skills=[True, True, False]).servant.noble_phantasm == best.servant.noble_phantasm


@pytest.mark.skipif(not PARTY_NET.exists(), reason="no party model")
def test_the_party_model_sees_rank_ups():
    from onnxruntime import InferenceSession

    others = [find_servant(n) for n in ("waver", "arash", "mash", "koyan", "castoria")]
    decks = [([_altria(**extra).servant, *others], [None] * 6) for extra in ({}, BEFORE_RANKUPS)]
    best, before = x = dn.DeckEncoder(_waves()).encode(decks)
    charge, share = (dn.FEATURE_NAMES.index(f"slot0.{name}") for name in ("self_charge", "np_share"))
    assert best[charge] > before[charge] and best[share] > before[share]
    net = InferenceSession(str(PARTY_NET), providers=["CPUExecutionProvider"])
    first, second = net.run(None, {net.get_inputs()[0].name: x})[0]
    assert np.abs(first - second).max() > 1e-4


def test_rank_ups_with_locked_skills():
    entry = _altria(**BEFORE_RANKUPS, _locked_skills=[3])
    seen = db.rated(entry.servant)
    assert (entry.strengthened_skills, entry.strengthened_np) == ((True, False, False), False)
    assert [s.name for s in seen.skills] == ["Charisma B", "Mana Burst A", "Intuition A"]
    assert [bool(s.effects) for s in seen.skills] == [True, True, False]
    assert seen.skills[:2] == entry.servant.skills[:2] and seen.noble_phantasm == entry.servant.noble_phantasm


def test_raising_a_servant_on_paper_does_not_do_its_rank_ups():
    [owned], _ = orc.load_account({"servants": [{"name": "2", "level": 50, "skill_levels": [1, 1, 1], **BEFORE_RANKUPS}]})
    after = orc._upgrade(owned, _enemy("lancer", 100_000)).after
    assert after.servant.skill_levels == (10, 10, 10) and after.servant.atk > owned.servant.atk
    for entry in (owned.entry, after.entry):
        assert (entry.strengthened_skills, entry.strengthened_np) == ((True, False, False), False)
        assert [s.name for s in entry.servant.skills] == ["Charisma B", "Mana Burst A", "Intuition A"]
    assert after.servant.noble_phantasm == owned.servant.noble_phantasm


def test_friends_can_have_rank_ups_left():
    friend, _ = db._support_member({"name": "2", "np_level": 2, "skill_levels": [10, 6, 10], **BEFORE_RANKUPS}, "friend")
    assert friend == _altria(**BEFORE_RANKUPS).servant
    with pytest.raises(ValueError, match="strengthened_np"):
        db._support_member({"name": "2", "strengthened_np": 0}, "friend")


def test_load_roster_knows_two_names_of_one_servant():
    roster, ce_pool = db.load_roster({"servants": [{"name": n} for n in ("waver", "37", "zhuge_liang", "arcueid", "Archetype: Earth")]})
    assert [r.key for r in roster] == ["waver"] * 3 + ["arcueid"] * 2 and ce_pool == []


@pytest.mark.parametrize("name", ["mash_base", "part1_mash"])
def test_load_roster_knows_mash_as_she_is_in_part_1(name):
    [early], _ = db.load_roster({"servants": [{"name": name, "skill_levels": [4, 2, 1], "level_scale": 0.3}]})
    [final], _ = db.load_roster({"servants": [{"name": "mash"}]})
    full = find_servant("mash_base")
    assert early.key == name and early.servant.name == full.name != final.servant.name
    assert early.servant.skill_levels == (4, 2, 1) and early.servant.max_hp < full.max_hp < final.servant.max_hp
    # Two forms of one servant, so a deck may hold only one of them
    both, _ = db.load_roster({"servants": [{"name": name}, {"name": "mash"}]})
    assert len({entry.key for entry in both}) == 1


@pytest.mark.parametrize("change, message", [
    ({"servants": []}, "at least one"),
    ({"servants": ["waver"]}, "servant 1 must be"),
    ({"servants": [{"np_level": 1}]}, '"name"'),
    ({"servants": [{"name": "waver"}, {"name": "nobody"}]}, r"servant 2 \(nobody\)"),
    ({"servants": [{"name": "waver", "skill_level": [1, 1, 1]}]}, "unknown key.*skill_level;"),
    ({"servants": [{"name": "waver", "skill_levels": [10, 10]}]}, "skill_levels"),
    ({"servants": [{"name": "waver", "skill_levels": [10, 10, 11]}]}, "skill_levels"),
    ({"servants": [{"name": "waver", "np_level": 6}]}, "np_level"),
    ({"servants": [{"name": "waver", "append2_level": 11}]}, "append"),
    ({"servants": [{"name": "waver", "append5_level": 1.0}]}, "whole numbers"),
    ({"servants": [{"name": "waver", "np_level": "5"}]}, "whole numbers"),
    ({"servants": [{"name": "waver", "level_scale": 90}]}, "level_scale"),
    ({"servants": [{"name": "waver", "strengthened_skills": [True, False]}]}, "strengthened_skills"),
    ({"servants": [{"name": "waver", "strengthened_skills": [1, 0, 0]}]}, "strengthened_skills"),
    ({"servants": [{"name": "waver", "strengthened_skills": True}]}, "strengthened_skills"),
    ({"servants": [{"name": "waver", "strengthened_np": "no"}]}, "strengthened_np"),
    ({"servants": [{"name": "600710"}]}, "cannot be owned"),  # Hyde
    ({"ce_pool": ["excalibur"]}, "excalibur"),
    ({"ces": []}, "unknown key"),
])
def test_load_roster_rejects_mistakes(change, message):
    with pytest.raises(ValueError, match=message):
        db.load_roster({"servants": [{"name": "waver"}]} | change)


def test_random_roster_json_is_the_random_roster():
    data = json.loads(json.dumps(db.random_roster_json(12, seed=4)))
    assert db.load_roster(data) == (db.sample_random_roster(12, seed=4), list(CRAFT_ESSENCES))


def test_default_model_prefers_the_shipped_one(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "models").mkdir()
    with pytest.raises(FileNotFoundError):
        db.default_model()
    for name in ("models/fgo_sim_ppo_best.onnx", DEFAULT_MODEL):
        (tmp_path / name).touch()
        assert db.default_model() == name


def test_score_prefers_wins_then_speed_then_survivors():
    perfect, slow = db.battle_score(True, 3, 6, 3, 1.0), db.battle_score(True, 20, 1, 3, 1.0)
    assert perfect > db.battle_score(True, 4, 6, 3, 1.0) > slow
    assert db.battle_score(True, 3, 6, 3, 1.0) > db.battle_score(True, 3, 5, 3, 1.0)
    assert db.battle_score(False, 5, 0, 3, 0.9) > db.battle_score(False, 5, 0, 3, 0.2)
    # Over the 3 battles of the search, winning all of them slowly beats two perfect wins and a near miss
    assert 3 * slow > 2 * perfect + db.battle_score(False, 9, 0, 3, 0.99)


def test_dps_heuristic_knows_class_advantage(roster):
    servant = next(r.servant for r in roster if r.servant.class_name in ("saber", "archer", "lancer", "rider"))
    strong, weak = {"saber": ("lancer", "archer"), "archer": ("saber", "lancer"),
                    "lancer": ("archer", "saber"), "rider": ("caster", "assassin")}[servant.class_name]
    assert db._dps_score(servant, [[_enemy(strong, 200_000)]]) > db._dps_score(servant, [[_enemy(weak, 200_000)]])


def test_seeds_and_mutations_stay_legal(roster):
    # Second copies of three servants and a CE inventory with a duplicate
    box = [*roster, *roster[:3]]
    pool = ["golden_sumo", "golden_sumo", "kaleidoscope"]
    rng = np.random.default_rng(0)
    genomes = db._seed_genomes(box, pool, [db._dps_score(r.servant, _waves()) for r in box],
                               [db._support_score(r.servant) for r in box])
    assert len(genomes) > 3
    genome = genomes[0]
    for _ in range(500):
        genomes.append(genome := db._mutate(genome, box, pool, np.ones(len(box)), rng))
    for members, ces in genomes:
        assert len(members) == len(ces) == 6
        assert len({box[i].key for i in members}) == 6
        assert not Counter(c for c in ces if c) - Counter(pool)


@needs_model
def test_search_beats_random_decks_quickly(runner, roster):
    waves = _waves()
    start = time.perf_counter()
    results = db.search_best_deck(roster, CES, waves, runner, budget=12, eval_episodes=2, seed=0, final_episodes=4)
    assert time.perf_counter() - start < 10

    assert len(results) == 3
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)
    for r in results:
        assert r.episodes == 4 and 0 <= r.win_rate <= 1 and 0 <= r.avg_survivors <= 6
        assert (r.avg_turns >= len(waves)) if r.win_rate else r.avg_turns == math.inf
        assert len(set(r.candidate.keys)) == 6
        assert not Counter(c for c in r.candidate.ce_keys if c) - Counter(CES)

    # The same battles as the finals
    rng = np.random.default_rng(0)
    random_scores = [db.evaluate_deck(db.random_deck(roster, CES, rng), waves, runner, 4, db.FINAL_SEED_OFFSET).score
                     for _ in range(6)]
    assert results[0].score >= np.mean(random_scores)


@needs_model
def test_search_is_reproducible_and_counts_its_budget(runner, roster, monkeypatch):
    calls = []
    evaluate = db.evaluate_deck
    monkeypatch.setattr(db, "evaluate_deck", lambda c, w, r, episodes, seed: calls.append((episodes, seed))
                        or evaluate(c, w, r, episodes, seed))
    waves = [[_enemy("saber", 20_000)]]
    first = db.search_best_deck(roster, CES, waves, runner, budget=5, eval_episodes=1, seed=7, final_episodes=2)
    assert calls == [(1, 7)] * 5 + [(2, 7 + db.FINAL_SEED_OFFSET)] * 3
    assert first == db.search_best_deck(roster, CES, waves, runner, budget=5, eval_episodes=1, seed=7, final_episodes=2)


@needs_model
def test_search_ends_when_there_is_nothing_new_to_try(runner, roster, monkeypatch):
    # Six servants without CEs have 720 orders; pretend that mutation finds none of them
    monkeypatch.setattr(db, "_mutate", lambda genome, *_: genome)
    results = db.search_best_deck(roster[:6], [], [[_enemy("saber", 5_000)]], runner, budget=50, eval_episodes=1,
                                  final_episodes=1)
    assert results and results[0].candidate.ce_keys == [None] * 6


def test_search_rejects_bad_input(roster):
    with pytest.raises(ValueError, match="6 different"):
        db.search_best_deck([*roster[:5], *roster[:5]], CES, _waves(), None)
    with pytest.raises(ValueError, match="unknown craft"):
        db.search_best_deck(roster, ["excalibur"], _waves(), None)
    with pytest.raises(ValueError, match="budget"):
        db.search_best_deck(roster, CES, _waves(), None, budget=0)


def test_export_is_a_valid_harness_config(roster):
    deck = db.random_deck(roster, CES, np.random.default_rng(0))
    result = db.DeckEval(deck, 0.0, math.inf, 0.0, 5.0, 6)
    base = {"party": ["mash"], "adb_serial": "device", "choice_skills": {"emiya": {"s3": 1}}}
    data = json.loads(json.dumps(db.to_harness_config(result, _waves(), base), allow_nan=False))
    config = parse_config(data)
    assert [find_servant(k).name for k in config.party] == [s.name for s in deck.party]
    assert config.np_levels == [s.np_level for s in deck.party]
    assert config.skill_levels == [list(s.skill_levels) for s in deck.party]
    assert config.adb_serial == "device" and config.choice_skills == {}
    assert [[e.max_hp for e in w] for w in config.waves] == [[40_000] * 3, [200_000]]
    assert [m["craft_essence"] for m in data["_deck_builder"]["party"]] == deck.ce_keys


@needs_model
def test_cli_prints_and_exports(tmp_path, capsys):
    out = tmp_path / "deck.json"
    root = db.DATA_PATH.parents[1]
    db.main(["--quest", str(root / "data/quest_shinjuku_moriarty.json"), "--roster-size", "8", "--budget", "3",
             "--eval-episodes", "1", "--final-episodes", "1", "--model", str(root / MODEL), "--out", str(out)])
    printed = capsys.readouterr().out
    assert all(f"#{n} " in printed for n in (1, 2, 3))
    assert len(parse_config(json.loads(out.read_text(encoding="utf-8"))).party) == 6
    assert set(CRAFT_ESSENCES) >= {m["craft_essence"] for m in json.loads(out.read_text("utf-8"))["_deck_builder"]["party"]} - {None}


@needs_model
def test_cli_with_own_roster(tmp_path, capsys):
    roster = tmp_path / "roster.json"
    db.main(["--dump-roster-template", str(roster)])
    assert json.loads(roster.read_text(encoding="utf-8")) == db.ROSTER_TEMPLATE
    with pytest.raises(SystemExit):
        db.main(["--dump-roster-template", str(roster)])  # does not overwrite

    root = db.DATA_PATH.parents[1]
    args = ["--quest", str(root / "data/quest_shinjuku_moriarty.json"), "--model", str(root / MODEL), "--budget", "2",
            "--eval-episodes", "1", "--final-episodes", "1", "--out", str(tmp_path / "deck.json")]
    capsys.readouterr()
    db.main(["--roster", str(roster), *args])
    assert "보유 서번트 7기, 예장 5장" in capsys.readouterr().out
    deck = json.loads((tmp_path / "deck.json").read_text(encoding="utf-8"))
    assert set(deck["party"]) <= {s["name"] for s in db.ROSTER_TEMPLATE["servants"]}
    assert {m["craft_essence"] for m in deck["_deck_builder"]["party"]} - {None} <= set(db.ROSTER_TEMPLATE["ce_pool"])
    parse_config(deck)

    db.main(["--roster", str(roster), "--ces", "golden_sumo", *args])  # --ces wins over the file
    assert "예장 1장" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="missing.json"):
        db.main(["--roster", str(tmp_path / "missing.json"), *args])
