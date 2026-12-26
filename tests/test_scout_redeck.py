import json
import sys
from pathlib import Path

import numpy as np
import pytest

from sheba import deck_builder as db
from sheba import scout_redeck as sr
from laplace import train
from server.advisor import DEFAULT_MODEL, PolicyRunner
from server.bridge_server import DEFAULT_ENEMY_HP, BridgeContext, decide
from env.fgo_sim_env import META_ARCHETYPES, OBS_DIM, PARTY_ARCHETYPES, FGOSimEnv, _ally_effects, get_servant_pool
from sheba.servant_lookup import find_servant
from simulator import CRAFT_ESSENCES, EffectType as E, Enemy
from simulator import formulas as F

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / DEFAULT_MODEL if (ROOT / DEFAULT_MODEL).exists() else None
needs_model = pytest.mark.skipif(MODEL is None, reason="no ONNX model")


@pytest.fixture(scope="module")
def runner():
    return PolicyRunner(MODEL)


class AttackOnly:
    """A policy without a model: NPs and cards, never a skill."""
    rich_obs = False

    def action_probs(self, obs, mask):
        return mask * np.arange(1, len(mask) + 1)


# ---------- meta archetypes ----------

def _is(servant, group):
    return any(servant is s for s in group)


def test_meta_parties_are_systems_from_the_training_split_only():
    train_split, unseen = get_servant_pool("atlas_na_train"), get_servant_pool("atlas_na_unseen")
    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=1.0)
    archetypes, supports_seen, doubles = set(), set(), 0
    for seed in range(300):
        env.reset(seed=seed)
        party = env._sample_party()
        assert len(party) == 6
        assert all(_is(s, train_split) and not _is(s, unseen) for s in party)

        assert env.meta_archetype in PARTY_ARCHETYPES
        if env.meta_archetype != "1dps_system":  # the others are in test_phase4.py
            assert env.meta_system is None and len({id(s) for s in party}) == 6
            continue
        archetypes.add(env.meta_system)
        card, known, buffs = META_ARCHETYPES[env.meta_system]
        dealers = [s for s in party[:3] if s.noble_phantasm.is_aoe and s.noble_phantasm.damage_mult > 0
                   and s.noble_phantasm.card_type is card]
        supports = [s for s in party[:3] if (s.name, s.class_name) in known
                    or E.NP_CHARGE in _ally_effects(s) and _ally_effects(s) & buffs]
        assert any(d is not s for d in dealers for s in supports), [s.name for s in party]
        # Only a support can come twice (own and friend's), and both copies are in the front line
        copies = [s for i, s in enumerate(party) if _is(s, party[:i])]
        assert len(copies) <= 1 and all(_is(s, supports) and sum(s is x for x in party[:3]) == 2 for s in copies)
        doubles += len(copies)
        supports_seen |= {s.name for s in supports}
    assert archetypes == {"buster", "arts", "quick"} and doubles > 0
    assert {"Koyanskaya of Light", "Merlin", "Altria Caster", "Tamamo-no-Mae", "Scáthach-Skadi",
            "Zhuge Liang (Lord El-Melloi II)"} <= supports_seen
    # Real supports of these systems, but in the unseen split
    assert {"Oberon", "Xu Fu", "Lady Avalon"} <= {s.name for s in unseen}
    assert not {"Oberon", "Xu Fu", "Lady Avalon"} & supports_seen


def test_meta_supports_must_help_others():
    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=1.0)
    for key, (dealers, supports) in env.meta_rosters.items():
        found = [env.servant_pool[i] for i in supports]
        assert len(dealers) >= 40 and 8 <= len(found) <= 20, key  # NP charge for oneself is common, for others it is not
        assert ("Altria Caster", "berserker") not in {(s.name, s.class_name) for s in found}


def test_meta_episodes_step_cleanly():
    rng = np.random.default_rng(0)
    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=1.0, ce_prob=1.0, append_prob=1.0, farming_prob=1.0, speed_clear_mode=True)
    for seed in range(12):
        obs, info = env.reset(seed=seed)
        assert env.meta_archetype and all(s.ce and s.append2_level for s in (*env.eng.party, *env.eng.reserve))
        done = False
        while not done:
            assert obs.shape == (OBS_DIM,) and env.observation_space.contains(obs)
            obs, reward, terminated, truncated, info = env.step(int(rng.choice(np.flatnonzero(info["action_mask"]))))
            assert np.isfinite(reward)
            done = terminated or truncated


def test_meta_prob_is_off_by_default_and_a_probability():
    pool = get_servant_pool("atlas_na_train")
    env = FGOSimEnv(pool_mode="atlas_na_train")
    for seed in range(5):
        env.reset(seed=seed)
        # The party is still the very first thing drawn from the seed
        expected = np.random.default_rng(seed).choice(len(pool), size=6, replace=False)
        assert env.party_names == [pool[i].name for i in expected] and env.meta_archetype is None

    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=0.3)
    env.reset(seed=0)
    rolls = [bool(env._sample_party() and env.meta_archetype) for _ in range(1000)]
    assert 0.24 < np.mean(rolls) < 0.36


def test_meta_prob_with_small_pools_and_given_parties():
    env = FGOSimEnv(pool_mode="preset", meta_prob=1.0)
    assert env.party_archetypes == ("1dps_system",)  # not enough dealers and supports for the others
    for seed in range(20):
        env.reset(seed=seed)  # and no AoE Arts or Quick damage dealer
        assert env.meta_system == "buster" and len(env.party_names) == 6 and "Zhuge Liang" in env.party_names[:3]
    env = FGOSimEnv(fixed_party_keys=("artoria", "mash", "emiya"), meta_prob=1.0)
    env.reset(seed=0)
    assert env.meta_archetype is None and len(env.party_names) == 3
    env = FGOSimEnv(pool_mode="atlas_na_train", meta_prob=1.0, party_size=3)
    env.reset(seed=0)
    assert env.meta_archetype and len(env.party_names) == 3


def test_train_passes_meta_prob_on(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["train.py"])
    assert train.parse_args().meta_prob == 0.0
    monkeypatch.setattr(sys, "argv", ["train.py", "--meta-prob", "0.4"])
    assert train.parse_args().meta_prob == 0.4
    assert train.make_env(0, "sim", "atlas_na_train")().unwrapped.meta_prob == 0.0
    assert train.make_env(0, "sim", "atlas_na_train", meta_prob=0.4)().unwrapped.meta_prob == 0.4


# ---------- traces ----------

def _sighting(name, class_name, hp, max_hp=None, **kwargs):
    return {"name": name, "class_name": class_name, "alive": hp > 0, "hp": hp, "max_hp": max_hp or hp, "charge": 0,
            "charge_max": 3, "break_bars": [], "np_aoe": False} | kwargs


def _write_trace(path, requests):
    lines = [json.dumps({"ts": 0.0, "model": "m", "request": r, "response": {"actions": []}}, ensure_ascii=False) for r in requests]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _summary(waves):
    return [[(e.name, e.class_name, e.max_hp, e.charge_max, e.break_bars) for e in wave] for wave in waves]


def test_trace_gives_waves_at_full_health(tmp_path):
    boss = {"charge_max": 5, "np_aoe": True}
    path = _write_trace(tmp_path / "battle.jsonl", [
        {"turn": 1, "wave": 1, "total_waves": 4, "enemies": [_sighting("스켈레톤", "saber", 20_000), _sighting("스켈레톤", "saber", 22_000)],
         "remaining_waves": [[{"name": "guess", "class_name": "rider", "max_hp": 1}]]},
        # The same turn again after an Order Change, then one enemy dies and the other is hurt
        {"turn": 1, "wave": 1, "enemies": [_sighting("스켈레톤", "saber", 20_000), _sighting("스켈레톤", "saber", 22_000)]},
        {"turn": 2, "wave": 1, "enemies": [_sighting("스켈레톤", "saber", 0, 20_000), _sighting("스켈레톤", "saber", 4_000, 22_000)]},
        {"turn": 3, "wave": 2, "enemies": [_sighting("Dragon", "rider", 90_000)]},
        # A boss loses two bars, and with them the entries in break_bars
        {"turn": 4, "wave": 3, "enemies": [_sighting("Boss", "archer", 200_000, break_bars=[150_000, 300_000], **boss), _sighting("Mob", "caster", 9_000)]},
        {"turn": 5, "wave": 3, "enemies": [_sighting("Boss", "archer", 70_000, 150_000, break_bars=[300_000], **boss), _sighting("Mob", "caster", 0, 9_000)]},
        {"turn": 6, "wave": 3, "enemies": [_sighting("Boss", "archer", 280_000, 300_000, **boss), _sighting("Mob", "caster", 0, 9_000)]},
    ])
    with path.open("a", encoding="utf-8") as f:
        f.write('\n{"ts": 1.0, "request": {"turn": 7, "wa')  # the bridge died while writing
    waves = sr.extract_waves_from_trace(path)
    assert _summary(waves) == [
        [("스켈레톤", "saber", 20_000, 3, ()), ("스켈레톤", "saber", 22_000, 3, ())],
        [("Dragon", "rider", 90_000, 3, ())],
        [("Boss", "archer", 200_000, 5, (150_000, 300_000)), ("Mob", "caster", 9_000, 3, ())],
    ]
    assert [[e.np_aoe for e in w] for w in waves] == [[False, False], [False], [True, False]]
    sr.play_quest([r.servant for r in db.sample_random_roster(6)], waves, AttackOnly())  # playable as they are


def test_trace_with_missing_enemies_and_replacements(tmp_path):
    a, b, c = (_sighting(n, cls, hp) for n, cls, hp in (("A", "saber", 10_000), ("B", "lancer", 20_000), ("C", "archer", 30_000)))
    waves = sr.extract_waves_from_trace(_write_trace(tmp_path / "t.jsonl", [
        {"turn": 1, "wave": 1, "enemies": [a, b, c]},
        {"turn": 2, "wave": 1, "enemies": [b | {"hp": 5_000}, c]},  # A is dead and left out
        {"turn": 3, "wave": 1, "enemies": [_sighting("D", "caster", 40_000), c]},  # D takes the place of B
    ]))
    assert [[e.name for e in w] for w in waves] == [["A", "B", "C"], ["D"]]
    assert [e.max_hp for w in waves for e in w] == [10_000, 20_000, 30_000, 40_000]


def test_trace_with_unread_fields(tmp_path):
    waves = sr.extract_waves_from_trace(_write_trace(tmp_path / "t.jsonl", [
        {"turn": 1, "enemies": [{"class_name": "unknown"}, {"class_name": "rider"}, {"name": "X", "class_name": "saber", "hp": 7_000}]},
        # OCR found more HP than the config had, and max_hp follows it down again
        {"turn": 2, "enemies": [{"name": "Late", "class_name": "lancer", "hp": 50_000, "max_hp": 50_000}, {"class_name": "rider"},
                                {"name": "X", "class_name": "saber", "hp": 1_000}]},
        {"turn": 3, "enemies": [{"name": "Late", "class_name": "lancer", "hp": 30_000, "max_hp": 30_000}]},
    ]))
    assert _summary(waves) == [[("Late", "lancer", 50_000, 3, ()), ("Enemy1", "rider", DEFAULT_ENEMY_HP, 3, ()), ("X", "saber", 7_000, 3, ())]]


def test_trace_with_several_battles_gives_the_last(tmp_path):
    def battle(name, waves):
        return [{"turn": w, "wave": w, "enemies": [_sighting(f"{name}{w}", "saber", 1_000 * w)]} for w in range(1, waves + 1)]
    path = _write_trace(tmp_path / "default.jsonl", battle("old", 3) + battle("new", 2))
    assert [[e.name for e in w] for w in sr.extract_waves_from_trace(path)] == [["new1"], ["new2"]]


def test_trace_without_enemies_is_an_error(tmp_path):
    (tmp_path / "empty.jsonl").write_text("not json\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no enemies"):
        sr.extract_waves_from_trace(tmp_path / "empty.jsonl")
    with pytest.raises(FileNotFoundError):
        sr.extract_waves_from_trace(tmp_path / "missing.jsonl")


@needs_model
def test_trace_written_by_the_bridge(tmp_path, runner):
    ctx = BridgeContext(runner, record_dir=tmp_path)
    party = [{"name": n} for n in ("arcueid", "koyan", "castoria")]
    for turn, wave, enemies in ((1, 1, [_sighting("Wolf", "lancer", 14_515)]),
                                (2, 2, [_sighting("Boss", "ruler", 60_000, break_bars=[80_000], charge_max=4)])):
        request = {"battle_id": "b1", "turn": turn, "wave": wave, "total_waves": 2, "party": party, "enemies": enemies}
        ctx.record(request, decide(request, runner))
    assert _summary(sr.extract_waves_from_trace(tmp_path / "b1.jsonl")) == [
        [("Wolf", "lancer", 14_515, 3, ())], [("Boss", "ruler", 60_000, 4, (80_000,))]]


# ---------- scout, re-deck, retry ----------

CES = ["kaleidoscope_mlb", "golden_sumo", "black_grail_mlb", "aerial_drive"]
WEAK = {"skill_levels": [1, 1, 1], "level_scale": 0.5}
LANCERS = ["cu_chulainn", "Romulus", "Leonidas I", "Hektor", "Vlad III (EXTRA)", "Li Shuwen"]
ARCHERS = ["Gilgamesh", "Napoleon", "Ishtar", "emiya", "Arash", "Tristan"]


def _saber(hp, **kwargs):
    return Enemy(name="Saber", class_name="saber", max_hp=hp, atk=9000, **kwargs)


@pytest.fixture(scope="module")
def roster():
    """Six weak lancers, then six strong archers and two supports."""
    return db.load_roster({"servants": [{"name": n, **WEAK} for n in LANCERS]
                           + [{"name": n, "np_level": 5, "append2_level": 10} for n in ARCHERS] + [{"name": "waver"}, {"name": "castoria"}]})[0]


@needs_model
def test_losing_scouts_lead_to_a_counter_deck_that_wins(roster, runner):
    waves = [[_saber(30_000) for _ in range(3)], [_saber(90_000, np_aoe=True, break_bars=(90_000,))]]
    scouts = [r.servant for r in roster[:6]]
    assert {s.class_name for s in scouts} == {"lancer"}
    report = sr.run_scout_and_redeck(waves, roster, CES, runner, scout_party=scouts, deck_budget=8)

    assert report["status"] == "won_on_retry"
    scout, retry, deck = report["scout_result"], report["retry_result"], report["recommended_deck"]
    assert not scout.win and scout.survivors == 0 and scout.party == scouts and scout.progress < 0.5
    assert report["observed_waves_count"] == scout.waves_seen == len(report["observed_waves"])

    party = deck.candidate.party
    assert retry.win and retry.party == deck.candidate.equipped() and retry.waves_seen == 2 and retry.progress == 1.0
    assert all(any(s is r.servant for r in roster) for s in party) and deck.win_rate > 0.5
    assert party[0].class_name == "archer" and sum(s.class_name == "archer" for s in party) >= 2
    advantage = [np.mean([F.class_advantage(s.class_name, "saber") for s in team]) for team in (scouts, party)]
    assert advantage[0] == 0.5 and advantage[1] > 1


def test_the_new_deck_only_knows_the_waves_the_scouts_reached(roster, monkeypatch):
    waves = [[_saber(1)], [_saber(5_000_000, np_aoe=True)], [_saber(777)]]
    searches = []

    def search(roster_, ces, observed, runner_, budget, seed):
        searches.append((ces, observed, budget, seed))
        deck = db.DeckCandidate([r.servant for r in roster[6:12]], [*CES, None, None], [r.key for r in roster[6:12]])
        return [db.DeckEval(deck, 0.0, float("inf"), 0.0, 1.0, 6)]

    monkeypatch.setattr(db, "search_best_deck", search)
    report = sr.run_scout_and_redeck(waves, roster, CES, AttackOnly(), deck_budget=9, seed=4)
    assert searches == [(CES, waves[:2], 9, 4)]
    assert report["status"] == "lost_on_retry" and report["observed_waves_count"] == 2
    assert not report["scout_result"].win and not report["retry_result"].win
    assert [s.ce and s.ce.name for s in report["retry_result"].party] == [*(CRAFT_ESSENCES[c].name for c in CES), None, None]


def test_winning_scouts_need_no_new_deck(roster, monkeypatch):
    monkeypatch.setattr(db, "search_best_deck", lambda *a, **k: pytest.fail("searched after a win"))
    report = sr.run_scout_and_redeck([[_saber(100)], [_saber(100)]], roster, CES, AttackOnly())
    assert report["status"] == "won_on_scout" and report["scout_result"].win and report["scout_result"].turns == 2
    assert report["observed_waves_count"] == 2
    assert report["recommended_deck"] is None and report["retry_result"] is None


def test_default_scouts_are_balanced():
    box = db.sample_random_roster(20, seed=2)
    deck = sr.balanced_scout_deck([*box, *box[:5]], CES)  # with second copies
    assert len(set(deck.keys)) == 6 and sorted(c for c in deck.ce_keys if c) == sorted(CES)
    dealers = [deck.party[i] for i in (0, 1, 3)]
    assert len({s.class_name for s in dealers}) == 3
    support = [db._support_score(r.servant) for r in box]
    assert db._support_score(deck.party[2]) >= np.median(support)
    with pytest.raises(ValueError, match="6 different"):
        sr.run_scout_and_redeck([[_saber(1)]], box[:5], CES, AttackOnly(), scout_party=[r.servant for r in box[:5]])


# ---------- command line ----------

@needs_model
def test_cli_builds_a_deck_from_a_trace(tmp_path, capsys):
    trace = _write_trace(tmp_path / "t.jsonl", [{"turn": 1, "wave": 1, "total_waves": 3, "enemies": [_sighting("Wolf", "lancer", 14_515)]}])
    roster = tmp_path / "roster.json"
    roster.write_text(json.dumps(db.ROSTER_TEMPLATE), encoding="utf-8")
    sr.main(["--trace", str(trace), "--roster", str(roster), "--budget", "2", "--model", str(MODEL)])
    printed = capsys.readouterr().out
    assert "Wolf(lancer, HP 14,515" in printed and "3웨이브 중 1웨이브만" in printed and "보유 서번트 7기" in printed and "#1 " in printed
    with pytest.raises(SystemExit, match="missing.jsonl"):
        sr.main(["--trace", str(tmp_path / "missing.jsonl")])


RICH_ROSTER = {
    "version": 1, "updated_at": "2026-07-01T12:00:00",
    "servants": [
        {"name": "Euryale", "level": 70, "np_level": 5, "skill_levels": [10, 9, 10], "append2": 10, "append5": 3},
        {"name": "Koyanskaya of Light", "level": 90, "np_level": 1, "skill_levels": [10, 10, 10], "append2": 0, "append5": 0},
        {"name": "arash", "level": 1},
        *({"name": n} for n in ("waver", "castoria", "mash")),  # levels the scanner could not read are left out
    ],
    "ces": ["kaleidoscope_mlb", "golden_sumo", "golden_sumo"],
}


@pytest.mark.parametrize("data", [RICH_ROSTER, {
    "servants": [{"name": "Euryale", "np_level": 5, "skill_levels": [10, 9, 10], "level_scale": 1.0, "append2_level": 10, "append5_level": 3},
                 {"name": "Koyanskaya of Light"}, {"name": "arash", "level_scale": 0.19},
                 {"name": "waver"}, {"name": "castoria"}, {"name": "mash"}],
    "ce_pool": RICH_ROSTER["ces"],
}], ids=["roster.json", "deck_builder"])
def test_cli_takes_both_roster_formats(data, tmp_path, monkeypatch, capsys):
    searches = []
    monkeypatch.setattr(sr, "PolicyRunner", lambda model: AttackOnly())
    monkeypatch.setattr(db, "search_best_deck", lambda roster, ces, *a, **k: searches.append((roster, ces)) or [])
    trace = _write_trace(tmp_path / "t.jsonl", [{"turn": 1, "wave": 1, "enemies": [_sighting("Wolf", "lancer", 14_515)]}])
    path = tmp_path / "roster.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    sr.main(["--trace", str(trace), "--roster", str(path)])
    [(roster, ces)] = searches
    assert ces == ["kaleidoscope_mlb", "golden_sumo", "golden_sumo"] and "보유 서번트 6기, 예장 3장" in capsys.readouterr().out

    euryale, koyan, arash = (r.servant for r in roster[:3])
    assert (euryale.np_level, euryale.skill_levels, euryale.append2_level, euryale.append5_level) == (5, (10, 9, 10), 10, 3)
    assert (euryale.atk, koyan.atk) == (find_servant("Euryale").atk, find_servant("koyan").atk)  # natural maximum level
    assert arash.atk < 0.25 * find_servant("arash").atk


def test_cli_explains_a_bad_roster(tmp_path):
    trace = _write_trace(tmp_path / "t.jsonl", [{"turn": 1, "enemies": [_sighting("Wolf", "lancer", 14_515)]}])
    path = tmp_path / "roster.json"
    path.write_text(json.dumps(RICH_ROSTER | {"servants": [{"name": "waver", "level": 200}]}), encoding="utf-8")
    with pytest.raises(SystemExit, match="servant 1: level must"):
        sr.main(["--trace", str(trace), "--roster", str(path)])


@needs_model
def test_cli_simulates_a_quest(capsys):
    sr.main(["--quest", str(ROOT / "data/quest_shinjuku_moriarty.json"), "--roster-size", "8", "--budget", "2", "--model", str(MODEL)])
    printed = capsys.readouterr().out
    assert "[정찰]" in printed and "Moriarty" in printed
    assert any(status in printed for status in ("won_on_scout", "won_on_retry", "lost_on_retry"))
