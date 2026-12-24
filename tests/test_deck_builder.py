import json
import math
import time
from collections import Counter

import numpy as np
import pytest

import deck_builder as db
from advisor import PolicyRunner
from harness.config import parse_config
from servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, Enemy

MODEL = next((m for m in (db.V2_MODEL, "models/fgo_sim_ppo_best.onnx") if (db.DATA_PATH.parents[1] / m).exists()), None)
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
