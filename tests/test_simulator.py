import json
import math
import os
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from simulator import formulas as F
from simulator.engine import BattleEngine, CardChoice, TurnResult
from simulator.models import (
    Buff, CardType, Effect, EffectType as E, Enemy, NoblePhantasm, Servant, Skill, TargetType as T,
)
from simulator.mystic_codes import MYSTIC_CODES
from simulator.servant_pool import SERVANT_POOL, load_servants, parse_effects, parse_servant

B, A, Q, EX = CardType.BUSTER, CardType.ARTS, CardType.QUICK, CardType.EXTRA


# ---------- helpers ----------

def servant(name="s", deck=(B, B, A, A, Q), **kw):
    base = dict(
        name=name, class_name="shielder", max_hp=10000, atk=10000, deck=deck,
        hits={B: (100,), A: (50, 50), Q: (25, 25, 50), EX: (100,)},
        np_gain=0.5, np_gain_def=3.0, star_rate=0.1, star_weight=100,
        skills=(), noble_phantasm=NoblePhantasm("np", B, 4.0, True, (100,)),
    )
    return Servant(**(base | kw))


def enemy(hp=10**7, **kw):
    return Enemy(**(dict(name="e", class_name="shielder", max_hp=hp, atk=1000) | kw))


def engine(party=None, waves=None, seed=0):
    eng = BattleEngine()
    eng.reset(party or [servant("a"), servant("b"), servant("c")], waves or [[enemy()]], seed)
    return eng


def skill(*effects, cooldown=5):
    return Skill("skill", cooldown, effects)


def set_hand(eng, *cards):
    """Force the dealt hand to (servant_idx, CardType) pairs without crits."""
    eng.hand = [replace(eng.hand[0], servant_idx=s, card_type=c, stars=0) for s, c in cards]


def pick(*idx):
    return [CardChoice("card", i) for i in idx]


def np_choice(i):
    return CardChoice("np", i)


def random_battle(eng, rng, max_turns=300):
    results = []
    while eng.state == "ongoing" and len(results) < max_turns:
        for s, k in eng.get_valid_skills():
            if rng.random() < 0.4 and (s, k) in eng.get_valid_skills():
                allies = [i for i, x in enumerate(eng.party) if x.alive]
                eng.use_skill(s, k, int(rng.choice(allies)))
        for k in eng.get_valid_master_skills():
            if rng.random() < 0.2:
                eng.use_master_skill(k, next(i for i, x in enumerate(eng.party) if x.alive))
        swaps = eng.get_valid_order_changes()
        if swaps and rng.random() < 0.3:
            eng.order_change(*swaps[rng.integers(len(swaps))])
        valid = eng.get_valid_cards()
        results.append(eng.execute_cards([valid[i] for i in rng.permutation(len(valid))[:3]]))
    return results


# ---------- damage ----------

@pytest.mark.parametrize("card,pos,first,expected", [
    (B, 1, B, 10000 * 0.23 * 2.0), (B, 2, A, 10000 * 0.23 * 1.8), (B, 3, B, 10000 * 0.23 * 2.6),
    (A, 1, A, 10000 * 0.23 * 1.0), (A, 2, A, 10000 * 0.23 * 1.2), (A, 3, A, 10000 * 0.23 * 1.4),
    (Q, 1, Q, 10000 * 0.23 * 0.8), (Q, 2, Q, 10000 * 0.23 * 0.96), (Q, 3, Q, 10000 * 0.23 * 1.12),
])
def test_card_position_and_first_buster_damage(card, pos, first, expected):
    assert F.card_damage(10000, card, pos, first_card=first) == pytest.approx(expected)


def test_card_damage_modifiers():
    base = F.card_damage(10000, A, 1)
    assert F.card_damage(10000, A, 1, card_mod=0.5) == pytest.approx(base * 1.5)
    assert F.card_damage(10000, A, 1, atk_mod=0.3, def_mod=-0.2) == pytest.approx(base * 1.5)
    assert F.card_damage(10000, A, 1, def_mod=5) == 0
    assert F.card_damage(10000, A, 1, crit=True, crit_mod=0.5) == pytest.approx(base * 3)
    assert F.card_damage(10000, A, 1, crit=False, crit_mod=0.5) == pytest.approx(base)
    assert F.card_damage(10000, A, 1, rand=0.9) == pytest.approx(base * 0.9)
    # card_mod scales the card value only, never the first-card bonus
    assert F.card_damage(10000, B, 1, first_card=B, card_mod=1.0) == pytest.approx(2300 * 3.5)


def test_buster_chain_adds_flat_atk_only_to_buster_cards():
    assert F.card_damage(10000, B, 2, buster_chain=True) - F.card_damage(10000, B, 2) == pytest.approx(2000)
    assert F.card_damage(10000, EX, 4, buster_chain=True) == F.card_damage(10000, EX, 4)


def test_extra_attack_multiplier():
    assert F.card_damage(10000, EX, 4) == pytest.approx(2300 * 2.0)
    assert F.card_damage(10000, EX, 4, same_color=True) == pytest.approx(2300 * 3.5)


@pytest.mark.parametrize("atk,dfn,expected", [
    ("saber", "lancer", 2.0), ("saber", "archer", 0.5), ("saber", "saber", 1.0),
    ("rider", "caster", 2.0), ("rider", "assassin", 0.5), ("berserker", "saber", 1.5),
    ("saber", "berserker", 2.0), ("berserker", "shielder", 1.0), ("ruler", "avenger", 0.5),
    ("avenger", "ruler", 2.0), ("saber", "ruler", 0.5), ("shielder", "berserker", 1.0),
])
def test_class_affinity(atk, dfn, expected):
    assert F.class_advantage(atk, dfn) == expected


def test_class_attack_multiplier_applies():
    assert F.CLASS_ATK_MOD["lancer"] == 1.05
    assert F.card_damage(10000, A, 1, atk_class="lancer", def_class="archer") == pytest.approx(2300 * 1.05 * 2)


def test_np_damage():
    assert F.np_damage(10000, B, 4.0) == pytest.approx(2300 * 4 * 1.5)
    assert F.np_damage(10000, Q, 16.0, card_mod=0.2, np_dmg_mod=0.3, atk_mod=0.1) == pytest.approx(
        2300 * 16 * 0.8 * 1.2 * 1.3 * 1.1)


def test_split_damage_keeps_total():
    parts = F.split_damage(1001, (12, 25, 63))
    assert sum(parts) == 1001 and parts[:2] == [120, 250]


# ---------- NP / stars ----------

def test_np_gain_per_hit():
    assert F.np_gain_per_hit(0.86, A, 1, first_card=A) == pytest.approx(3.44)
    assert F.np_gain_per_hit(0.86, A, 1) == pytest.approx(2.58)
    assert F.np_gain_per_hit(1.0, A, 3, card_mod=0.5, np_gain_mod=0.2) == pytest.approx(10.8)
    assert F.np_gain_per_hit(1.0, B, 1) == 0
    assert F.np_gain_per_hit(1.0, B, 2, first_card=A) == pytest.approx(1.0)
    assert F.np_gain_per_hit(1.0, Q, 1, crit=True) == pytest.approx(2.0)
    assert F.np_gain_per_hit(1.0, A, 1, overkill=True) == pytest.approx(4.5)
    assert F.np_gain_per_hit(1.0, A, 1, enemy_server_mod=1.2) == pytest.approx(3.6)
    assert F.np_gain_per_hit(0.51, Q, 2) == pytest.approx(0.76)  # floored to 0.01%


def test_defensive_np_gain():
    assert F.defensive_np_gain(3.0, 2, np_gain_mod=0.5) == pytest.approx(9.0)


def test_star_rate_per_hit():
    assert F.star_rate_per_hit(0.1, Q, 1, first_card=Q) == pytest.approx(1.1)
    assert F.star_rate_per_hit(0.1, Q, 2, card_mod=0.5) == pytest.approx(2.05)
    assert F.star_rate_per_hit(0.1, B, 1, overkill=True) == pytest.approx(0.5)
    assert F.star_rate_per_hit(0.1, A, 1, crit=True) == pytest.approx(0.3)
    assert F.star_rate_per_hit(0.0, A, 1, enemy_star_mod=-0.1) == 0
    assert F.star_rate_per_hit(2.9, Q, 3) == 3.0


@pytest.mark.parametrize("stars", [0, 1, 7, 25, 49, 50, 80])
def test_star_distribution_total_and_bounds(stars):
    rng = np.random.default_rng(stars)
    weights = F.star_weights([10, 100, 150, 200, 50], rng)
    out = F.distribute_stars(stars, weights, rng)
    assert sum(out) == min(stars, 50)
    assert all(0 <= s <= 10 and 0 <= F.crit_chance(s) <= 1 for s in out)


def test_star_weights_use_50_20_20_0_0():
    w = F.star_weights([100] * 5, np.random.default_rng(1))
    assert sorted(w) == [100, 100, 120, 120, 150]


def test_star_distribution_prefers_heavy_weight():
    rng = np.random.default_rng(0)
    got = np.sum([F.distribute_stars(8, [10, 10, 10, 10, 1000], rng) for _ in range(50)], axis=0)
    assert got[4] > got[:4].sum()


# ---------- deck ----------

def test_deck_cycles_15_cards_over_3_turns():
    eng = engine()
    for _ in range(2):
        seen = Counter()
        for _ in range(3):
            assert len(eng.hand) == 5
            seen.update((c.servant_idx, c.card_type) for c in eng.hand)
            eng.execute_cards(pick(0, 1, 2))
        assert seen == Counter({(s, c): n for s in range(3) for c, n in ((B, 2), (A, 2), (Q, 1))})


def test_deck_rebuilt_without_dead_servant():
    eng = engine(party=[servant("a", max_hp=1), servant("b", max_hp=10**7)], waves=[[enemy(np_aoe=True)]])
    eng.enemies[0].charge = 3
    eng.execute_cards(pick(0, 1, 2))
    assert not eng.party[0].alive
    for _ in range(3):
        assert len(eng.hand) == 5 and {c.servant_idx for c in eng.hand} == {1}
        eng.execute_cards(pick(0, 1, 2))


# ---------- card execution ----------

def test_overkill_applies_from_the_killing_hit_onwards():
    # Arts first, 2 hits; the first hit takes 1 HP of 2-hit damage so only hit 2 kills.
    def np_after(hp):
        eng = engine(party=[servant("a"), servant("b")], waves=[[enemy(hp)], [enemy()]])
        set_hand(eng, (0, A), (1, A), (1, B), (0, B), (0, B))
        eng.execute_cards(pick(0, 1, 2))
        return eng.party[0].np
    assert np_after(1) == pytest.approx(2 * 3.0)        # both hits overkill: 0.5*4*1.5
    assert np_after(1500) == pytest.approx(2.0 + 3.0)   # second hit only


def test_arts_chain_gives_20_np_to_participants_only():
    eng = engine(waves=[[enemy(atk=0, charge_max=99)]])
    set_hand(eng, (0, A), (1, A), (0, A), (2, B), (2, B))
    before = eng.party[2].np
    r = eng.execute_cards(pick(0, 1, 2))
    # base .5, 2 hits: 1st 4.0, 2nd (4.5+1), 3rd (6+1)
    assert r.np_gained[0] == pytest.approx(4.0 + 7.0 + 20)
    assert r.np_gained[1] == pytest.approx(5.5 + 20)
    assert before == 0


def test_quick_chain_adds_20_stars():
    def stars(cards):
        eng = engine(party=[servant("a", star_rate=-9), servant("b", star_rate=-9)])
        set_hand(eng, *cards, (1, B), (1, B))
        return eng.execute_cards(pick(0, 1, 2)).stars_gained
    assert stars([(0, Q), (1, Q), (0, Q)]) == 20
    assert stars([(0, Q), (1, Q), (0, A)]) == 0


def test_brave_chain_triggers_extra_attack():
    eng = engine()
    set_hand(eng, (0, B), (0, A), (0, Q), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.card_type for a in r.attacks] == [B, A, Q, EX]


def test_target_switches_when_enemy_dies():
    eng = engine(waves=[[enemy(1), enemy()]])
    set_hand(eng, (0, B), (1, B), (0, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.target_idx for a in r.attacks] == [0, 1, 1]


def test_brave_chain_keeps_hitting_dead_target():
    eng = engine(waves=[[enemy(1), enemy()]])
    set_hand(eng, (0, B), (0, B), (0, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.target_idx for a in r.attacks] == [0, 0, 0, 0]
    assert eng.enemies[1].hp == eng.enemies[1].max_hp
    assert eng.target_idx == 1


def test_set_target():
    eng = engine(waves=[[enemy(), enemy()]])
    eng.set_target(1)
    assert {a.target_idx for a in eng.execute_cards(pick(0, 1, 2)).attacks} == {1}
    with pytest.raises(ValueError):
        eng.set_target(2)


def test_wave_clear_skips_enemy_turn_and_drops_remaining_cards():
    eng = engine(waves=[[enemy(1, atk=99999)], [enemy(atk=99999)]])
    set_hand(eng, (0, B), (1, B), (0, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert r.wave_cleared and len(r.attacks) == 1
    assert eng.wave_idx == 1 and eng.state == "ongoing"
    assert all(s.hp == s.max_hp for s in eng.party)


def test_win_and_lose_states():
    eng = engine(waves=[[enemy(1)]])
    assert eng.execute_cards(pick(0, 1, 2)).state == "win"
    assert eng.get_valid_cards() == [] and eng.get_valid_skills() == []
    with pytest.raises(ValueError):
        eng.execute_cards(pick(0, 1, 2))
    eng = engine(party=[servant(max_hp=1)], waves=[[enemy()]])
    assert eng.execute_cards(pick(0, 1, 2)).state == "lose"


def test_np_requires_full_gauge_and_resets_it():
    eng = engine(waves=[[enemy(), enemy()]])
    assert len(eng.get_valid_cards()) == 5
    with pytest.raises(ValueError):
        eng.execute_cards([np_choice(0), *pick(0, 1)])
    eng.party[0].np = 100
    assert np_choice(0) in eng.get_valid_cards()
    set_hand(eng, (1, B), (2, B), (1, B), (1, B), (1, B))
    r = eng.execute_cards([np_choice(0), *pick(0, 1)])
    assert r.attacks[0].is_np and [a.target_idx for a in r.attacks[:2]] == [0, 1]
    lo, hi = 2300 * 6 * 0.9 - 1, 2300 * 6 * 1.1
    assert all(lo <= a.damage <= hi for a in r.attacks[:2])  # no buster-chain flat bonus
    assert not any(a.crit for a in r.attacks[:2])


@pytest.mark.parametrize("bad", [pick(0, 1), pick(0, 0, 1), pick(0, 1, 5), [CardChoice("x", 0), *pick(0, 1)]])
def test_invalid_card_choices_are_rejected(bad):
    with pytest.raises(ValueError):
        engine().execute_cards(bad)


def test_ten_stars_always_crit():
    eng = engine()
    eng.hand = [replace(c, stars=10) for c in eng.hand]
    assert all(a.crit for a in eng.execute_cards(pick(0, 1, 2)).attacks if a.card_type != EX)


# ---------- skills & buffs ----------

def test_skill_cooldown_and_np_charge():
    sk = skill(Effect(E.NP_CHARGE, 30, 0, T.ONE_ALLY), cooldown=2)
    eng = engine(party=[servant("a", skills=(sk,)), servant("b")], waves=[[enemy(atk=0, charge_max=99)]])
    with pytest.raises(ValueError):
        eng.use_skill(0, 0)  # needs an ally target
    assert eng.get_valid_skills() == [(0, 0)]
    eng.use_skill(0, 0, 1)
    assert eng.party[1].np == 30
    for _ in range(2):
        assert eng.get_valid_skills() == []
        eng.execute_cards(pick(0, 1, 2))
    assert eng.get_valid_skills() == [(0, 0)]


def test_heal_and_np_are_capped():
    sk = skill(Effect(E.HEAL, 5000, 0, T.SELF), Effect(E.NP_CHARGE, 500, 0, T.SELF))
    eng = engine(party=[servant(skills=(sk,))])
    eng.party[0].hp = 9000
    eng.use_skill(0, 0)
    assert eng.party[0].hp == 10000 and eng.party[0].np == 100


def test_star_gain_skill_feeds_current_hand():
    sk = skill(Effect(E.STAR_GAIN, 20, 0, T.SELF))
    eng = engine(party=[servant(skills=(sk,))])
    eng.use_skill(0, 0)
    assert sum(c.stars for c in eng.hand) == 20


def test_buffs_expire_after_their_turns():
    sk = skill(Effect(E.ATK_UP, 0.3, 2, T.ALL_ALLIES))
    eng = engine(party=[servant("a", skills=(sk,)), servant("b")])
    eng.use_skill(0, 0)
    mods = []
    for _ in range(3):
        mods.append(eng.party[1].atk_mod)
        eng.execute_cards(pick(0, 1, 2))
    assert mods == [0.3, 0.3, 0]


def test_debuffs_and_probability():
    sk = skill(Effect(E.DEF_DOWN, 0.2, 3, T.ALL_ENEMIES), Effect(E.ATK_DOWN, 0.1, 3, T.ONE_ENEMY),
               Effect(E.STUN, 0, 1, T.ONE_ENEMY, probability=0.0))
    eng = engine(party=[servant(skills=(sk,))], waves=[[enemy(), enemy()]])
    eng.use_skill(0, 0)
    assert [e.def_mod for e in eng.enemies] == [-0.2, -0.2]
    assert [e.atk_mod for e in eng.enemies] == [-0.1, 0]
    assert not eng.enemies[0].stunned


def test_stunned_enemy_skips_its_action():
    sk = skill(Effect(E.STUN, 0, 1, T.ALL_ENEMIES))
    eng = engine(party=[servant(skills=(sk,))])
    eng.use_skill(0, 0)
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 10000 and eng.enemies[0].charge == 1
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp < 10000


def test_stunned_servant_cards_do_nothing():
    eng = engine()
    eng.party[0].buffs.append(Buff(E.STUN, 0, 1))
    eng.party[0].np = 100
    assert np_choice(0) not in eng.get_valid_cards()
    set_hand(eng, (0, B), (1, B), (0, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.actor_idx for a in r.attacks] == [1]


# ---------- enemy turn ----------

def test_enemy_charges_then_uses_np():
    eng = engine(party=[servant(max_hp=10**6)], waves=[[enemy(charge_max=2)]])
    charges, nps = [], []
    for _ in range(4):
        r = eng.execute_cards(pick(0, 1, 2))
        charges.append(eng.enemies[0].charge)
        nps.append(r.enemy_nps)
    assert charges == [1, 2, 0, 1] and nps == [0, 0, 1, 0]


def test_defensive_np_gain_in_battle():
    eng = engine(party=[servant(deck=(B,) * 5)], waves=[[enemy(hits=2)]])
    eng.execute_cards(pick(0, 1, 2))
    # Extra attack gives 0.5 * 1.0, then 3.0 * 2 hits taken
    assert eng.party[0].np == pytest.approx(6.5)


@pytest.mark.parametrize("kind", [E.EVADE, E.INVULN])
def test_evade_and_invuln_block_damage(kind):
    eng = engine(party=[servant(skills=(skill(Effect(kind, 0, 1, T.SELF)),))])
    eng.use_skill(0, 0)
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 10000
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp < 10000


def test_limited_evade_is_consumed_per_attack():
    sk = skill(Effect(E.EVADE, 0, -1, T.SELF, times=2))
    eng = engine(party=[servant(skills=(sk,))], waves=[[enemy(charge_max=99)]])
    eng.use_skill(0, 0)
    hp = []
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
        hp.append(eng.party[0].hp == 10000)
    assert hp == [True, True, False]


def test_taunt_draws_single_target_attacks():
    sk = skill(Effect(E.TAUNT, 0, 3, T.SELF))
    party = [servant("a"), servant("b", skills=(sk,), max_hp=10**6), servant("c")]
    eng = engine(party=party, waves=[[enemy(charge_max=99)] * 3])
    eng.use_skill(1, 0)
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == eng.party[2].hp == 10000 and eng.party[1].hp < 10**6


def test_guts_revives_once():
    sk = skill(Effect(E.GUTS, 2500, 5, T.SELF, times=1))
    eng = engine(party=[servant(skills=(sk,))], waves=[[enemy(atk=10**6)]])
    eng.use_skill(0, 0)
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 2500 and eng.state == "ongoing"
    assert eng.execute_cards(pick(0, 1, 2)).state == "lose"


# ---------- engine contract ----------

def test_reset_does_not_mutate_inputs_and_is_deterministic():
    party = list(SERVANT_POOL.values())[:3]
    waves = [[enemy(50000, class_name="lancer")] * 3, [enemy(200000, class_name="saber")]]
    before = deepcopy((party, waves))
    logs = []
    for _ in range(2):
        eng = engine(party, waves, seed=7)
        logs.append([r.log for r in random_battle(eng, np.random.default_rng(3))])
    assert logs[0] == logs[1]
    assert (party, waves) == before
    assert logs[0] != [r.log for r in random_battle(engine(party, waves, seed=8), np.random.default_rng(3))]


@pytest.mark.parametrize("party,waves", [([], [[enemy()]]), ([servant()] * 7, [[enemy()]]),
                                         ([servant()], []), ([servant()], [[]])])
def test_reset_rejects_bad_setup(party, waves):
    with pytest.raises(ValueError):
        BattleEngine().reset(party, waves, 0)


def test_100_random_battles_finish_cleanly():
    pool, classes = list(SERVANT_POOL.values()), list(F.CLASS_ATK_MOD)
    outcomes = Counter()
    for seed in range(100):
        rng = np.random.default_rng(seed)
        party = [pool[i] for i in rng.permutation(len(pool))[:3]]
        waves = [[enemy(int(rng.integers(10000, 90000)), class_name=str(rng.choice(classes)),
                        atk=int(rng.integers(3000, 9000)), charge_max=int(rng.integers(2, 6)),
                        np_aoe=bool(rng.integers(2)))
                  for _ in range(rng.integers(1, 4))] for _ in range(rng.integers(1, 4))]
        eng = engine(party, waves, seed)
        for r in random_battle(eng, rng):
            assert math.isfinite(r.total_damage) and r.total_damage >= 0
            assert 0 <= r.stars_gained <= 99
        for s in eng.party:
            assert math.isfinite(s.np) and 0 <= s.np <= 100 and 0 <= s.hp <= s.max_hp
        outcomes[eng.state] += 1
    assert outcomes["ongoing"] == 0
    assert outcomes["win"] and outcomes["lose"]


# ---------- servant pool ----------

def test_pool_is_well_formed():
    assert 8 <= len(SERVANT_POOL) <= 10
    for s in SERVANT_POOL.values():
        assert len(s.deck) == 5 and len(s.skills) == 3 and s.class_name in F.CLASS_ATK_MOD
        assert set(s.hits) == {B, A, Q, EX}


ATLAS_SAMPLE = {  # trimmed from /nice/KR/servant/2
    "name": "알트리아 펜드래곤", "className": "saber", "atkMax": 11221, "hpMax": 15150,
    "starAbsorb": 102, "starGen": 100, "cards": ["3", "1", "1", "2", "2"],
    "hitsDistribution": {"1": [33, 67], "2": [100], "3": [33, 67], "4": [12, 25, 63]},
    "skills": [], "classPassive": [],
    "noblePhantasms": [
        {"name": "old", "card": "2", "priority": 101, "npDistribution": [100],
         "npGain": {"np": [86], "defence": [300]},
         "functions": [{"funcType": "damageNp", "funcTargetType": "enemyAll", "funcTargetTeam": "playerAndEnemy", "functvals": [],
                        "funcquestTvals": [], "buffs": [], "svals": [{"Value": 3000}]}]},
        {"name": "엑스칼리버", "card": "2", "priority": 102, "npDistribution": [100],
         "npGain": {"np": [86], "defence": [300]},
         "functions": [{"funcType": "damageNp", "funcTargetType": "enemyAll", "funcTargetTeam": "playerAndEnemy", "functvals": [],
                        "funcquestTvals": [], "buffs": [], "svals": [{"Value": 4000}]}]},
    ],
}


def test_atlas_loader_matches_preset(tmp_path):
    preset = SERVANT_POOL["artoria"]
    path = tmp_path / "nice_servant.json"
    path.write_text(json.dumps([ATLAS_SAMPLE, ATLAS_SAMPLE | {"className": "beastI"}]), encoding="utf-8")
    loaded = load_servants(path)
    assert len(loaded) == 1  # unsupported classes are skipped
    s = loaded[0]
    for f in ("class_name", "max_hp", "atk", "hits", "np_gain", "np_gain_def", "star_rate", "star_weight"):
        assert getattr(s, f) == getattr(preset, f), f
    assert Counter(s.deck) == Counter(preset.deck)
    assert (s.noble_phantasm.damage_mult, s.noble_phantasm.is_aoe) == (4.0, True)
    assert parse_servant(ATLAS_SAMPLE).name == "알트리아 펜드래곤"


# ---------- replay ----------

def test_replay_records_every_attack_without_changing_the_battle(tmp_path):
    from simulator.replay import RecordingEngine, write_html
    party = list(SERVANT_POOL.values())[:3]
    waves = [[enemy(20000, name="</script>")], [enemy(60000), enemy(30000)]]
    plain, rec = BattleEngine(), RecordingEngine()
    results = []
    for eng in (plain, rec):
        eng.reset(party, waves, 5)
        results.append(random_battle(eng, np.random.default_rng(2)))
    assert [r.log for r in results[0]] == [r.log for r in results[1]]
    # every log line is shown exactly once, in order
    assert [x for f in rec.frames for x in f["lines"]] == [x for r in results[1] for x in r.log]
    shown = sum(h["damage"] for f in rec.frames for h in f["hits"] if h["side"] == "enemies")
    assert shown == sum(r.total_damage for r in results[1])
    assert rec.frames[-1]["state"] == rec.state
    assert [s["hp"] for s in rec.frames[-1]["party"]] == [s.hp for s in rec.party]

    path = tmp_path / "replay.html"
    write_html(rec.frames, path)
    html = path.read_text(encoding="utf-8")
    assert html.count("</script>") == 1
    data = html.split("const FRAMES = ", 1)[1].split(";\n", 1)[0]
    assert json.loads(data) == rec.frames


# ---------- 6-servant party & mystic codes ----------

UNIFORM = MYSTIC_CODES["combat_uniform"]


def six(**front):
    return [servant(n, **front) for n in "abc"] + [servant(n, deck=(Q, Q, Q, A, B)) for n in "def"]


def big_engine(party=None, waves=None, code=UNIFORM, seed=0):
    eng = BattleEngine()
    eng.reset(party or six(), waves or [[enemy(charge_max=99)]], seed, mystic_code=code)
    return eng


def names(units):
    return [u.name for u in units]


def test_party_of_six_splits_into_front_and_reserve():
    eng = big_engine()
    assert names(eng.party) == ["a", "b", "c"] and names(eng.reserve) == ["d", "e", "f"]
    assert {c.servant_idx for c in eng.hand + eng._deck} == {0, 1, 2}


def test_order_change_swaps_and_new_servant_can_use_skills_at_once():
    party = six()
    party[4] = servant("e", skills=(skill(Effect(E.NP_CHARGE, 50)),))
    eng = big_engine(party)
    eng.order_change(0, 1)
    assert names(eng.party) == ["e", "b", "c"] and names(eng.reserve) == ["d", "a", "f"]
    assert eng.get_valid_skills() == [(0, 0)]
    eng.use_skill(0, 0)
    assert eng.party[0].np == 50


def test_order_change_keeps_the_dealt_hand_by_slot():
    eng = big_engine()
    hand, deck = list(eng.hand), list(eng._deck)
    eng.order_change(1, 0)
    for before, after in zip(hand + deck, eng.hand + eng._deck, strict=True):
        assert (after.servant_idx, after.deck_idx) == (before.servant_idx, before.deck_idx)
        expected = eng.party[1].deck[before.deck_idx] if before.servant_idx == 1 else before.card_type
        assert after.card_type is expected


def test_order_change_keeps_the_3_turn_deck_cycle():
    eng = big_engine()
    eng.execute_cards(pick(0, 1, 2))
    eng.order_change(0, 0)
    seen = Counter()
    for _ in range(2):
        seen.update((c.servant_idx, c.deck_idx) for c in eng.hand)
        eng.execute_cards(pick(0, 1, 2))
    assert max(seen.values()) == 1 and sum(seen.values()) == 10


def test_order_change_reassigns_stars_by_the_new_weight():
    party = [servant(n, star_weight=1) for n in "abc"] + [servant("d", star_weight=100000)]
    eng = big_engine(party)
    eng._give_stars(12)
    slot = eng.hand[0].servant_idx
    own = sum(c.servant_idx == slot for c in eng.hand)
    eng.order_change(slot, 0)
    assert sum(c.stars for c in eng.hand) == 12
    assert sum(c.stars for c in eng.hand if c.servant_idx == slot) >= min(12, 10 * own) - 1


def test_reserve_keeps_state_and_does_not_tick():
    buff = skill(Effect(E.ATK_UP, 0.3, 3))
    eng = big_engine([servant("a", skills=(buff,)), *six()[1:]])
    eng.use_skill(0, 0)
    eng.party[0].np, eng.party[0].hp = 40, 7000
    eng.order_change(0, 0)
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
    a = eng.reserve[0]
    assert (a.name, a.np, a.hp, a.cooldowns, a.buffs[0].turns) == ("a", 40, 7000, [5], 2.5)


def test_order_change_cooldown_and_validation():
    eng = big_engine(waves=[[enemy(atk=0, charge_max=99)]])
    assert len(eng.get_valid_order_changes()) == 9 and eng.get_valid_master_skills() == [0, 1]
    for bad in ((3, 0), (0, 3), (-1, 0), (0, -1)):
        with pytest.raises(ValueError):
            eng.order_change(*bad)
    eng.order_change(0, 0)
    for _ in range(13):
        assert eng.get_valid_order_changes() == []
        with pytest.raises(ValueError):
            eng.order_change(0, 0)
        eng.execute_cards(pick(0, 1, 2))
    assert eng.get_valid_order_changes()


@pytest.mark.parametrize("party,code", [(None, None), (None, MYSTIC_CODES["chaldea"]), (six()[:3], UNIFORM)])
def test_order_change_needs_uniform_and_reserve(party, code):
    eng = big_engine(party, code=code)
    assert eng.get_valid_order_changes() == []
    with pytest.raises(ValueError):
        eng.order_change(0, 0)


def test_combat_uniform_attack_buff_and_gandr():
    eng = big_engine()
    eng.use_master_skill(0)
    assert [s.atk_mod for s in eng.party] == [0.3] * 3 and [s.atk_mod for s in eng.reserve] == [0] * 3
    eng.use_master_skill(1)
    assert eng.enemies[0].stunned and eng.get_valid_master_skills() == []
    with pytest.raises(ValueError):
        eng.use_master_skill(0)
    eng.execute_cards(pick(0, 1, 2))
    assert all(s.hp == s.max_hp for s in eng.party)


def test_master_skill_with_ally_target():
    eng = big_engine(code=MYSTIC_CODES["chaldea"])
    with pytest.raises(ValueError):
        eng.use_master_skill(2)
    eng.use_master_skill(2, 1)
    assert [s.has(E.EVADE) for s in eng.party] == [False, True, False]


def test_dead_front_servant_is_replaced_next_turn():
    party = [servant("a", max_hp=1, skills=(skill(Effect(E.TAUNT, 0, 1)),)), *six()[1:]]
    eng = big_engine(party)
    eng.use_skill(0, 0)
    deck = [(c.servant_idx, c.deck_idx) for c in eng._deck]
    r = eng.execute_cards(pick(0, 1, 2))
    assert names(eng.party) == ["d", "b", "c"] and names(eng.reserve) == ["e", "f"]
    assert eng.party[0].hp == eng.party[0].max_hp and any("d enters" in x for x in r.log)
    # the 3-turn cycle goes on and the slot's cards now belong to the newcomer
    assert [(c.servant_idx, c.deck_idx) for c in eng.hand + eng._deck] == deck
    assert all(c.card_type is eng.party[c.servant_idx].deck[c.deck_idx] for c in eng.hand + eng._deck)


def test_front_wipe_brings_in_reserve_and_loss_needs_everyone_dead():
    eng = big_engine([servant(n, max_hp=1) for n in "abcdef"], [[enemy(np_aoe=True)]])
    eng.enemies[0].charge = 3
    assert eng.execute_cards(pick(0, 1, 2)).state == "ongoing"
    assert names(eng.party) == ["d", "e", "f"] and eng.reserve == []
    eng.enemies[0].charge = 3
    assert eng.execute_cards(pick(0, 1, 2)).state == "lose"


def test_empty_slot_cannot_be_order_changed_when_reserve_is_short():
    eng = big_engine([servant(n, max_hp=1) for n in "abc"] + [servant("d", max_hp=10**6)],
                     [[enemy(np_aoe=True)]])
    eng.enemies[0].charge = 3
    eng.execute_cards(pick(0, 1, 2))
    assert [s.alive for s in eng.party] == [True, False, False] and eng.party[0].name == "d"
    assert len(eng.hand) == 5 and {c.servant_idx for c in eng.hand} == {0}


def test_100_random_six_servant_battles_are_clean_and_deterministic():
    pool, classes, swaps, outcomes = list(SERVANT_POOL.values()), list(F.CLASS_ATK_MOD), 0, Counter()
    for seed in range(100):
        runs = []
        for _ in range(2):
            rng = np.random.default_rng(seed)
            party = [pool[i] for i in rng.permutation(len(pool))[:6]]
            waves = [[enemy(int(rng.integers(30000, 200000)), class_name=str(rng.choice(classes)),
                            atk=int(rng.integers(4000, 14000)), np_aoe=bool(rng.integers(2)))
                      for _ in range(rng.integers(1, 4))] for _ in range(rng.integers(1, 4))]
            eng = big_engine(party, waves, seed=seed)
            results = random_battle(eng, rng)
            units = [(s.name, s.hp, s.np) for s in eng.party + eng.reserve]
            assert all(0 <= hp and 0 <= gauge <= 100 for _, hp, gauge in units)
            assert eng.state != "ongoing"
            runs.append(([r.log for r in results], units))
        assert runs[0] == runs[1]
        swaps += sum("Order Change" in line for log in runs[0][0] for line in log)
        outcomes[eng.state] += 1
    assert swaps > 20 and outcomes["win"] and outcomes["lose"]


def test_replay_shows_reserve_and_master_skills():
    from simulator.replay import RecordingEngine
    rec = RecordingEngine()
    rec.reset(six(), [[enemy()]], 0, mystic_code=UNIFORM)
    rec.use_master_skill(0)
    rec.order_change(0, 2)
    assert names_in(rec.frames[-1]["party"]) == ["f", "b", "c"]
    assert names_in(rec.frames[-1]["reserve"]) == ["d", "e", "a"]
    assert [m["cd"] for m in rec.frames[-1]["master"]] == [10, 0, 13]
    r = rec.execute_cards(pick(0, 1, 2))
    assert [x for f in rec.frames for x in f["lines"]] == r.log


def names_in(units):
    return [u["name"] for u in units]


def test_order_change_leaves_stars_alone_when_the_slot_has_no_dealt_card():
    eng = big_engine()
    set_hand(eng, (0, B), (0, A), (2, B), (2, A), (0, Q))
    eng._give_stars(23)
    hand = list(eng.hand)
    eng.order_change(1, 0)
    assert eng.hand == hand


# ========== Loop 1: formulas against hand calculations ==========

def test_hand_calculated_servant_numbers():
    # Excalibur (400%) vs Lancer, Buster +50%, ATK +30%, NP damage +30%:
    # 11221*0.23*4*1.5*1.5*2*1.3*1.3
    assert F.np_damage(11221, B, 4.0, atk_class="saber", def_class="lancer", card_mod=0.5, atk_mod=0.3,
                       np_dmg_mod=0.3) == pytest.approx(78508.8486)
    # Emiya 2nd Arts, critical, crit damage +100%, vs Saber: 9398*0.23*0.95*2*1.2*2*2
    assert F.card_damage(9398, A, 2, atk_class="archer", def_class="saber", crit=True,
                         crit_mod=1.0) == pytest.approx(19713.2448)
    # Emiya 3rd Arts after a first Arts vs Caster: 0.51*(6+1)*1.2 = 4.284; critical 8.568; overkill floor(8.56*1.5)
    gain = dict(first_card=A, enemy_server_mod=1.2)
    assert F.np_gain_per_hit(0.51, A, 3, **gain) == 4.28
    assert F.np_gain_per_hit(0.51, A, 3, crit=True, **gain) == 8.56
    assert F.np_gain_per_hit(0.51, A, 3, crit=True, overkill=True, **gain) == 12.84


def test_mighty_chain_gives_all_three_first_card_bonuses():
    m = dict(first_card=A, mighty=True)
    assert F.card_damage(10000, A, 1, **m) == pytest.approx(3450)  # 2300*(1.0+0.5)
    assert F.card_damage(10000, B, 2, **m) == pytest.approx(5290)  # 2300*(1.8+0.5)
    assert F.card_damage(10000, Q, 3, **m) == pytest.approx(3726)  # 2300*(1.12+0.5)
    assert F.np_gain_per_hit(1.0, Q, 3, first_card=B, mighty=True) == 3.0
    assert F.star_rate_per_hit(0.1, A, 1, first_card=B, mighty=True) == pytest.approx(0.3)


def test_mighty_chain_in_battle():
    eng = engine(waves=[[enemy(atk=0, charge_max=99)]])
    set_hand(eng, (0, Q), (1, B), (2, A), (0, B), (0, B))
    r = eng.execute_cards(pick(0, 1, 2))
    # 0.5 per hit: Quick 3 hits x (1+1), Buster 1 x (0+1), Arts 2 x (6+1)
    assert r.np_gained == pytest.approx([3.0, 0.5, 7.0])


def test_chain_bonus_is_paid_before_the_attacks():
    # The 20% goes in first, so a servant whose NP is in the Arts chain spends it with the NP.
    party = [servant("a", noble_phantasm=NoblePhantasm("np", A)), servant("b"), servant("c")]
    eng = engine(party, [[enemy(atk=0, charge_max=99, class_name="shielder")]])
    eng.party[0].np = 100
    set_hand(eng, (1, A), (2, A), (1, B), (1, B), (1, B))
    eng.execute_cards([np_choice(0), *pick(0, 1)])
    assert eng.party[0].np < 20
    assert eng.party[1].np >= 20 and eng.party[2].np >= 20


def test_stunned_first_card_still_gives_its_bonus_but_no_chain():
    eng = engine(waves=[[enemy(atk=0, charge_max=99)]])
    eng.party[0].buffs.append(Buff(E.STUN, 0, 1))
    set_hand(eng, (0, A), (1, A), (2, A), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert r.np_gained == pytest.approx([0, 2 * 0.5 * 5.5, 2 * 0.5 * 7])


def test_np_of_99_percent_rounds_up_to_ready():
    eng = engine()
    eng._add_np(eng.party[0], 98.99)
    assert eng.party[0].np == 98.99
    eng._add_np(eng.party[0], 0.01)
    assert eng.party[0].np == 100


def test_damage_roll_is_900_to_1099_permille():
    rolls = {F.damage_roll(np.random.default_rng(s)) for s in range(5000)}
    assert min(rolls) == 0.9 and max(rolls) == 1.099
    assert all(round(r * 1000, 6).is_integer() for r in rolls)


def test_stress_harness():
    from simulator.benchmark import stress
    stress(20)


# ========== Loop 2: chains, corpses and wave clears ==========

def test_two_cards_in_a_row_by_one_servant_stay_on_the_corpse():
    eng = engine(waves=[[enemy(1), enemy()]])
    set_hand(eng, (0, B), (0, B), (1, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [(a.actor_idx, a.target_idx) for a in r.attacks] == [(0, 0), (0, 0), (1, 1)]


def test_corpse_combo_continues_even_when_the_wave_is_already_dead():
    eng = engine(waves=[[enemy(1)], [enemy()]])
    set_hand(eng, (0, B), (0, B), (1, B), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.actor_idx for a in r.attacks] == [0, 0] and r.wave_cleared


def test_np_kill_clears_corpses_so_brave_chain_moves_on():
    party = [servant("a", noble_phantasm=NoblePhantasm("np", B, 50.0, False)), servant("b")]
    eng = engine(party, [[enemy(1000), enemy()]])
    eng.party[0].np = 100
    set_hand(eng, (0, B), (0, A), (1, B), (1, B), (1, B))
    r = eng.execute_cards([np_choice(0), *pick(0, 1)])
    assert [a.target_idx for a in r.attacks] == [0, 1, 1, 1]


def test_np_that_wipes_the_wave_ends_the_turn_at_once():
    eng = engine(waves=[[enemy(1), enemy(1)], [enemy()]])
    eng.party[0].np = 100
    set_hand(eng, (0, B), (0, A), (1, B), (1, B), (1, B))
    r = eng.execute_cards([np_choice(0), *pick(0, 1)])
    assert r.wave_cleared and all(a.is_np for a in r.attacks)


def test_np_after_the_last_kill_is_not_spent():
    eng = engine(waves=[[enemy(1)], [enemy()]])
    eng.party[0].np = 100
    set_hand(eng, (0, B), (0, B), (1, B), (1, B), (1, B))
    r = eng.execute_cards([*pick(0, 1), np_choice(0)])
    assert len(r.attacks) == 2 and eng.party[0].np == 100


def test_enemy_guts_triggers_after_the_combo():
    e = enemy(5000)
    e.buffs = [Buff(E.GUTS, 4000, -1, 1)]
    eng = engine(waves=[[e]])
    eng.enemies[0].hp = 1
    set_hand(eng, (0, Q), (0, Q), (1, A), (1, B), (1, B))
    r = eng.execute_cards(pick(0, 1, 2))
    assert [a.overkill_hits for a in r.attacks[:2]] == [3, 3]  # still a corpse for the 2nd card
    assert r.attacks[2].overkill_hits == 0  # then back with 4000 HP for the next servant
    assert eng.enemies[0].hp == 4000 - r.attacks[2].damage and not r.wave_cleared


def test_wave_clear_still_ticks_buffs_and_cooldowns_once():
    sk = skill(Effect(E.ATK_UP, 0.3, 2, T.ALL_ALLIES))
    eng = engine([servant("a", skills=(sk,)), servant("b")], [[enemy(1, atk=10**6)], [enemy(atk=0)]])
    eng.use_skill(0, 0)
    r = eng.execute_cards(pick(0, 1, 2))
    assert r.wave_cleared and r.np_gained_defending == [0, 0]
    assert eng.party[0].cooldowns == [4] and eng.party[1].buffs[0].turns == 0.5  # 2 - 0.5 (short) - 1
    assert eng.enemies[0].charge == 0 and eng.target_idx == 0


# ========== Loop 3: status effects ==========

def test_offensive_buffs_end_with_the_player_turn_defensive_ones_last_the_enemy_turn():
    sk = skill(Effect(E.NP_GAIN_UP, 1.0, 1), Effect(E.DEF_UP, 0.5, 1))
    # atk is large so that the 0.9-1.1 damage roll is the only difference besides the buff
    plain, buffed = (engine([servant(max_hp=10**6, skills=(sk,))], [[enemy(atk=10**5)]]) for _ in range(2))
    buffed.use_skill(0, 0)
    a, b = (e.execute_cards(pick(0, 1, 2)) for e in (plain, buffed))
    assert b.np_gained_defending == a.np_gained_defending  # NP gain up is already over
    full, halved = 10**6 - plain.party[0].hp, 10**6 - buffed.party[0].hp
    assert 0.9 / 1.1 / 2 < halved / full < 1.1 / 0.9 / 2
    assert buffed.party[0].buffs == []


def test_stun_put_on_a_servant_in_the_enemy_turn_costs_its_next_turn():
    eng = engine()
    eng.party[0].buffs.append(Buff(E.STUN, 0, 1))
    eng.party[0].tick_buffs()  # end of the enemy turn
    assert eng.party[0].stunned
    eng.execute_cards(pick(0, 1, 2))
    assert not eng.party[0].stunned


def test_cooldowns_stand_still_while_stunned():
    eng = engine([servant("a", skills=(skill(Effect(E.HEAL, 1)),)), servant("b", skills=(skill(Effect(E.HEAL, 1)),))])
    for i in (0, 1):
        eng.use_skill(i, 0)
    eng.party[0].buffs.append(Buff(E.STUN, 0, 2))
    eng.execute_cards(pick(0, 1, 2))
    assert [eng.party[i].cooldowns for i in (0, 1)] == [[5], [4]]


def debuff_hits(rate, resist=0.0, chance=0.0, n=400):
    sk = skill(Effect(E.STUN, 0, 1, T.ONE_ENEMY, probability=rate))
    hits = 0
    for seed in range(n):
        e = enemy()
        e.buffs = [Buff(E.DEBUFF_RESIST, resist, -1)]
        eng = engine([servant(skills=(sk,))], [[e]], seed)
        eng.party[0].buffs.append(Buff(E.DEBUFF_CHANCE, chance, -1))
        eng.use_skill(0, 0)
        hits += eng.enemies[0].stunned
    return hits / n


def test_debuff_chance_minus_resist():
    assert debuff_hits(1.0, resist=0.4) == pytest.approx(0.6, abs=0.08)
    assert debuff_hits(0.5, resist=0.4, chance=0.3) == pytest.approx(0.4, abs=0.08)
    assert debuff_hits(1.0, resist=0.2, chance=0.2) == 1.0
    assert debuff_hits(5.0, resist=0.9) == 1.0  # Gandr-type rates ignore ordinary resist


def test_debuff_immunity_blocks_and_is_used_up_only_by_debuffs():
    sk = skill(Effect(E.STUN, 0, 1, T.ONE_ENEMY, probability=5.0), cooldown=0)
    e = enemy()
    e.buffs = [Buff(E.DEBUFF_IMMUNE, 0, -1, 1)]
    eng = engine([servant(skills=(sk, skill(Effect(E.CHARGE_DOWN, 1, 0, T.ONE_ENEMY))))], [[e]])
    eng.use_skill(0, 1)
    assert eng.enemies[0].has(E.DEBUFF_IMMUNE)
    eng.use_skill(0, 0)
    assert not eng.enemies[0].stunned and not eng.enemies[0].has(E.DEBUFF_IMMUNE)
    eng.party[0].cooldowns[0] = 0  # a free skill without cooldown still works only once a turn
    eng.use_skill(0, 0)
    assert eng.enemies[0].stunned


def test_debuff_clear_removes_only_debuffs():
    eng = engine([servant(skills=(skill(Effect(E.DEBUFF_CLEAR)),))])
    eng.party[0].buffs = [Buff(E.ATK_DOWN, 0.2, 3), Buff(E.ATK_UP, 0.3, 3), Buff(E.DEF_DOWN, 0.1, 3)]
    eng.use_skill(0, 0)
    assert [b.effect_type for b in eng.party[0].buffs] == [E.ATK_UP]


def test_charge_down_delays_the_enemy_np_and_stops_at_zero():
    sk = skill(Effect(E.CHARGE_DOWN, 1, 0, T.ALL_ENEMIES))
    eng = engine([servant(max_hp=10**7, skills=(sk,))], [[enemy(), enemy()]])
    eng.enemies[0].charge = 3
    eng.use_skill(0, 0)
    assert [e.charge for e in eng.enemies] == [2, 0]
    assert eng.execute_cards(pick(0, 1, 2)).enemy_nps == 0
    assert eng.execute_cards(pick(0, 1, 2)).enemy_nps == 1


def test_enemy_without_charge_gauge_never_uses_np():
    eng = engine([servant(max_hp=10**7)], [[enemy(charge_max=0)]])
    assert sum(eng.execute_cards(pick(0, 1, 2)).enemy_nps for _ in range(5)) == 0
    assert eng.enemies[0].charge == 0


def test_invincible_is_used_before_evade():
    eng = engine([servant(max_hp=10**6)])
    eng.party[0].buffs = [Buff(E.EVADE, 0, -1), Buff(E.INVULN, 0, -1, 1)]
    eng.execute_cards(pick(0, 1, 2))
    assert [b.effect_type for b in eng.party[0].buffs] == [E.EVADE]


# ========== Loop 4: Atlas servant data, class passives, new effects ==========

def effects_of(key, skill_no):
    return [(e.effect_type, e.value, e.turns, e.target) for e in SERVANT_POOL[key].skills[skill_no - 1].effects]


def test_presets_come_from_atlas_data():
    a, z, m, j = (SERVANT_POOL[k] for k in ("artoria", "zhuge_liang", "mash", "jeanne_alter"))
    assert effects_of("artoria", 1) == [
        (E.ATK_UP, 0.3, 3, T.ALL_ALLIES), (E.ATK_UP, 0.2, 3, T.ALL_ALLIES), (E.EXTRA_UP, 2.0, 3, T.SELF)]
    assert effects_of("artoria", 3) == [(E.NP_CHARGE, 30, 0, T.SELF), (E.STAR_GAIN, 15, 0, T.SELF)]
    assert effects_of("zhuge_liang", 2) == [
        (E.DEF_UP, 0.3, 3, T.ALL_ALLIES), (E.DAMAGE_CUT, 500, 3, T.ALL_ALLIES), (E.NP_CHARGE, 10, 0, T.ALL_ALLIES)]
    assert effects_of("mash", 2) == [
        (E.SPECIAL_INVULN, 0, 1, T.ONE_ALLY), (E.NP_CHARGE, 30, 0, T.ONE_ALLY), (E.INVULN, 0, 1, T.NOT_ONE_ALLY)]
    assert [(p.effect_type, p.value) for p in a.passives] == [(E.DEBUFF_RESIST, 0.2), (E.QUICK_UP, 0.08)]
    assert [(p.effect_type, p.value, p.target) for p in j.passives] == [
        (E.DEBUFF_RESIST, -0.08, T.OTHER_ALLIES), (E.DEF_NP_GAIN_UP, 0.18, T.SELF),
        (E.CRIT_DMG_UP, 0.1, T.SELF), (E.NP_REGEN, 4, T.SELF)]
    # charge down, 50% stun, curse 1000 x 6 turns, defence down
    assert [(e.effect_type, e.value, e.turns, e.probability) for e in z.noble_phantasm.effects] == [
        (E.CHARGE_DOWN, 1, 0, 1), (E.STUN, 0, 1, 0.5), (E.CURSE, 1000, 6, 1.5), (E.DEF_DOWN, 0.3, 3, 1.5)]
    # Her NP strength up only reaches allies with one trait
    assert [e.needs for e in m.noble_phantasm.effects if e.effect_type is E.NP_DMG_UP] == [("threatToHumanity",)]
    assert SERVANT_POOL["emiya"].noble_phantasm.ignore_def
    cu = SERVANT_POOL["cu_chulainn"].noble_phantasm
    assert [e.effect_type for e in cu.pre_effects] == [E.SURE_HIT] and [e.effect_type for e in cu.effects] == [E.DEF_DOWN, E.INSTANT_DEATH]


def test_parser_reports_what_it_skips():
    skipped = []
    raw = {"funcType": "addState", "funcTargetType": "self", "funcTargetTeam": "playerAndEnemy", "functvals": [],
           "funcquestTvals": [], "svals": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 100}]}
    trait = raw | {"buffs": [{"type": "upAtk", "ckSelfIndv": [], "ckOpIndv": [{"name": "dragon"}]}]}
    enemy_only = raw | {"funcTargetTeam": "enemy", "buffs": [{"type": "upAtk", "ckSelfIndv": [], "ckOpIndv": []}]}
    unknown = raw | {"buffs": [{"type": "newBuff", "ckSelfIndv": [], "ckOpIndv": []}]}
    old, new = ({"num": 1, "priority": p, "name": n, "coolDown": [9, 5], "functions": f}
                for p, n, f in ((1, "old", []), (2, "new", [trait, enemy_only, unknown])))
    s = parse_servant(ATLAS_SAMPLE | {"skills": [new, old]}, skipped)
    assert [(k.name, k.cooldown, k.effects) for k in s.skills] == [
        ("new", 5, (Effect(E.ATK_UP, 0.1, 3, versus=("dragon",)),))]
    assert skipped == ["addState newBuff"]  # an enemy-side function is not a gap


def test_passives_are_applied_at_reset_and_never_removed():
    p = servant("p", passives=(Effect(E.ARTS_UP, 0.1, -1), Effect(E.DEBUFF_RESIST, -0.08, -1, T.OTHER_ALLIES)))
    eng = big_engine([p, *six()[1:]])
    assert eng.party[0].card_mod(A, eng.enemies[0]) == 0.1 and eng.party[0].total(E.DEBUFF_RESIST) == 0
    assert [s.total(E.DEBUFF_RESIST) for s in eng.party[1:] + eng.reserve] == [-0.08] * 5
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].card_mod(A, eng.enemies[0]) == 0.1 and p.buffs == []


def test_flat_damage_plus_and_cut():
    kw = dict(atk_class="shielder", def_class="shielder")
    assert F.card_damage(10000, B, 1, flat_damage=175, **kw) == pytest.approx(3450 + 175)
    assert F.card_damage(100, B, 1, flat_damage=-500, **kw) == 0
    assert F.np_damage(10000, B, 4.0, flat_damage=-1000, **kw) == pytest.approx(13800 - 1000)
    eng = engine([servant(max_hp=10**6)], [[enemy(atk=1000)]])
    eng.party[0].buffs = [Buff(E.DAMAGE_CUT, 500, 3)]
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 10**6  # about 230 damage, fully cut


def one_attack(attacker=(), defender=(), card=B, **kw):
    e = enemy(10**7, atk=0, charge_max=0)
    e.buffs = list(defender)
    eng = engine([servant("a", **kw), servant("b")], [[e]])
    eng.party[0].buffs = list(attacker)
    set_hand(eng, (0, card), (1, B), (1, B), (1, A), (1, A))
    return eng, eng.execute_cards(pick(0, 1, 2)).attacks[0]


def test_ignore_defence_keeps_the_defence_downs():
    guard = [Buff(E.DEF_UP, 0.5, 3), Buff(E.DEF_DOWN, 0.2, 3)]
    assert one_attack(defender=guard)[1].damage < 5600  # 4600 x 0.7 x 1.1 + Buster chain 2000 at most
    base = one_attack(defender=[Buff(E.DEF_DOWN, 0.2, 3)])[1].damage
    assert one_attack([Buff(E.IGNORE_DEF, 0, 3)], guard)[1].damage == base


@pytest.mark.parametrize("attacker,defender,hits", [
    (E.SURE_HIT, E.EVADE, True), (E.SURE_HIT, E.INVULN, False), (E.IGNORE_INVULN, E.INVULN, True),
    (E.IGNORE_INVULN, E.EVADE, True), (E.IGNORE_INVULN, E.SPECIAL_INVULN, False)])
def test_piercing_evade_and_invincible(attacker, defender, hits):
    eng, a = one_attack([Buff(attacker, 0, 3)], [Buff(defender, 0, 3, 1)])
    assert bool(a.damage) == hits
    assert not eng.enemies[0].has(defender)  # its one use is spent either way


def test_use_limited_buff_is_spent_by_the_matching_card_only():
    limited = lambda: [Buff(E.BUSTER_UP, 1.0, 3, 1)]
    assert one_attack(limited(), card=A)[0].party[0].has(E.BUSTER_UP)
    eng, a = one_attack(limited(), card=B)
    assert not eng.party[0].has(E.BUSTER_UP) and a.damage > 3450 * 1.4


def test_card_restricted_critical_strength():
    s = servant()
    s.buffs = [Buff(E.CRIT_DMG_UP, 0.5, -1), Buff(E.CRIT_DMG_UP, 0.1, -1, card=A)]
    assert s.total(E.CRIT_DMG_UP, A) == 0.6 and s.total(E.CRIT_DMG_UP, B) == 0.5


def test_star_weight_buff_moves_the_dealt_stars():
    party = [servant("a", skills=(skill(Effect(E.STAR_WEIGHT_UP, 1000, 3)),)), servant("b")]
    eng = engine(party)
    set_hand(eng, (0, B), (1, B), (1, A), (1, A), (1, Q))
    eng._give_stars(10)
    eng.use_skill(0, 0)
    assert eng.hand[0].stars >= 9 and sum(c.stars for c in eng.hand) == 10


def test_star_drop_buff_adds_one_star_per_hit():
    _, a = one_attack([Buff(E.STAR_DROP_UP, 1.0, 3)], card=Q)
    assert a.stars >= 3


def test_np_regen_and_defensive_np_gain():
    eng = engine([servant(max_hp=10**6), servant("b", max_hp=10**6)], [[enemy(np_aoe=True)]])
    eng.enemies[0].charge = 3
    eng.party[0].buffs = [Buff(E.NP_REGEN, 4, -1), Buff(E.DEF_NP_GAIN_UP, 0.5, -1)]
    set_hand(eng, (1, B), (1, B), (0, B), (0, A), (0, A))
    r = eng.execute_cards(pick(0, 1, 2))
    assert r.np_gained_defending == [4.5, 3.0]
    assert eng.party[0].np == 8.5


def test_curse_hits_at_the_end_of_the_enemy_turn_and_can_clear_the_wave():
    eng = engine(waves=[[enemy(10**7, atk=0)], [enemy()]])
    eng.enemies[0].buffs = [Buff(E.HP_DRAIN, 1000, 2)]
    dealt = 0
    for _ in range(3):
        dealt += eng.execute_cards(pick(0, 1, 2)).total_damage
    assert eng.enemies[0].hp == 10**7 - dealt - 2000  # two turns = two hits
    eng.enemies[0].buffs = [Buff(E.HP_DRAIN, 10**7, 2)]
    r = eng.execute_cards(pick(0, 1, 2))
    assert r.wave_cleared and eng.wave_idx == 1


def test_curse_can_defeat_a_servant_but_guts_catches_it():
    eng = engine()
    eng.party[0].buffs = [Buff(E.HP_DRAIN, 10**5, 3)]
    eng.party[1].buffs = [Buff(E.HP_DRAIN, 10**5, 3), Buff(E.GUTS, 2000, 3, 1)]
    eng.enemies[0].atk = 0
    eng.execute_cards(pick(0, 1, 2))
    assert not eng.party[0].alive and eng.party[1].hp == 2000


def test_demerit_hp_loss_never_kills():
    eng = engine([servant(max_hp=700, skills=(skill(Effect(E.HP_LOSS, 500), Effect(E.HP_LOSS, 500)),))])
    eng.use_skill(0, 0)
    assert eng.party[0].hp == 1


# ========== Loop 5: enemy actions, quest data, extra classes ==========

def enemy_turn(e, servants=1, seed=0, charge=0, buffs=()):
    """One enemy turn against untouched servants; returns the engine and the enemy's log lines."""
    eng = engine([servant(n, max_hp=10**6) for n in "abc"[:servants]], [[e] if isinstance(e, Enemy) else e], seed)
    eng.enemies[0].charge = charge
    eng.party[0].buffs = list(buffs)
    r = eng.execute_cards(pick(0, 1, 2))
    return eng, [x for x in r.log if x.startswith("[Enemy")]


def test_enemy_card_types_and_crits():
    # 10000*0.23*rate, +-10% roll; a critical doubles it
    for card, rate in ((B, 1.5), (A, 1.0), (Q, 0.8)):
        for crit in (0.0, 1.0):
            eng, log = enemy_turn(enemy(atk=10000, cards=(card,), crit_rate=crit))
            full = 2300 * rate * (1 + crit)
            assert full * 0.9 - 1 <= 10**6 - eng.party[0].hp <= full * 1.1
            assert ("CRIT" in log[0]) == bool(crit)


def test_enemy_crit_rate_follows_its_buffs():
    down = enemy(atk=10000, crit_rate=1.0)
    down.buffs = [Buff(E.CRIT_CHANCE_DOWN, 1.0, 3)]
    assert "CRIT" not in enemy_turn(down)[1][0]
    up = enemy(atk=10000)
    up.buffs = [Buff(E.CRIT_CHANCE_UP, 1.0, 3)]
    assert "CRIT" in enemy_turn(up)[1][0]


def test_three_actions_are_shared_and_capped_per_enemy():
    actors = lambda es: [x.split("#")[1][0] for x in enemy_turn(es)[1]]
    assert actors([enemy(max_actions=3)]) == ["0"] * 3
    assert actors([enemy(max_actions=2), enemy()]) == ["0", "1", "0"]
    assert actors([enemy(max_actions=3), enemy(max_actions=3), enemy(max_actions=3)]) == ["0", "1", "2"]


def test_enemy_charge_grows_once_per_turn_whatever_its_actions():
    eng, _ = enemy_turn(enemy(max_actions=3))
    assert eng.enemies[0].charge == 1


def test_enemy_np_card_and_effects():
    e = enemy(atk=1000, np_card=B, np_mult=3.0, np_effects=(
        Effect(E.DEF_DOWN, 0.2, 3, T.ONE_ENEMY), Effect(E.NP_LOSS, 20, 0, T.ONE_ENEMY),
        Effect(E.STUN, 0, 1, T.ONE_ENEMY), Effect(E.ATK_UP, 0.3, 3)))
    eng = engine([servant(max_hp=10**6)], [[e]])
    eng.enemies[0].charge, eng.party[0].np = 3, 50
    set_hand(eng, *[(0, B)] * 5)
    eng.execute_cards(pick(0, 1, 2))
    s = eng.party[0]
    assert 230 * 4.5 * 0.9 - 1 <= 10**6 - s.hp <= 230 * 4.5 * 1.1
    assert s.def_mod == -0.2 and s.np < 50 and s.stunned  # loses its next turn
    assert eng.enemies[0].atk_mod == 0.3 and eng.enemies[0].charge == 0


def test_np_loss_stops_at_zero():
    eng = engine([servant(skills=(skill(Effect(E.NP_LOSS, 30)),))])
    eng.party[0].np = 10
    eng.use_skill(0, 0)
    assert eng.party[0].np == 0


def test_skill_and_np_seal():
    eng = engine([servant(skills=(skill(Effect(E.HEAL, 1)),)), servant("b")])
    eng.party[0].np = 100
    eng.party[0].cooldowns = [2]
    eng.party[0].buffs = [Buff(E.SKILL_SEAL, 0, 1), Buff(E.NP_SEAL, 0, 1)]
    assert np_choice(0) not in eng.get_valid_cards()
    set_hand(eng, *[(1, B)] * 5)
    eng.execute_cards(pick(0, 1, 2))
    assert np_choice(0) in eng.get_valid_cards()
    eng.party[0].cooldowns, eng.party[0].buffs = [0], [Buff(E.SKILL_SEAL, 0, 1)]
    assert eng.get_valid_skills() == []
    sealed = enemy()
    sealed.buffs = [Buff(E.NP_SEAL, 0, 5)]
    eng, log = enemy_turn(sealed, charge=3)
    assert log[0].startswith("[Enemy]") and eng.enemies[0].charge == 3


def test_buff_clear_keeps_debuffs_and_passives():
    eng = engine([servant(skills=(skill(Effect(E.BUFF_CLEAR, target=T.ONE_ENEMY)),))])
    eng.enemies[0].buffs = [Buff(E.ATK_UP, 0.3, 3), Buff(E.DEF_DOWN, 0.1, 3), Buff(E.DEF_UP, 0.1, -1, passive=True)]
    eng.use_skill(0, 0)
    assert [b.effect_type for b in eng.enemies[0].buffs] == [E.DEF_DOWN, E.DEF_UP]


def test_hp_and_star_regen():
    eng = engine([servant(max_hp=10**6)], [[enemy(atk=0, class_name="berserker")]])
    eng.party[0].hp = 1000
    eng.party[0].buffs = [Buff(E.HP_REGEN, 500, 3), Buff(E.STAR_REGEN, 10, 3)]
    set_hand(eng, *[(0, A)] * 5)
    r = eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 1500 and r.stars_gained >= 10


def test_server_mods_can_be_set_per_enemy():
    def gains(**kw):
        eng = engine([servant(max_hp=10**6)], [[enemy(atk=0, charge_max=0, **kw)]])
        set_hand(eng, *[(0, A)] * 5)
        r = eng.execute_cards(pick(0, 1, 2))
        return r.attacks[0].np_gain, r.np_gained_defending[0]
    assert gains() == (4.0, 3.0)  # 0.5*(3+1)*2 hits, 3.0 defending
    assert gains(np_mod=1.2, def_np_mod=1.5) == pytest.approx((4.8, 4.5))


QUEST = {"stages": [{"wave": 1, "enemies": [
    {"deck": "enemy", "deckId": 2, "name": "B", "atk": 500, "hp": 800, "criticalRate": 300, "chargeTurn": 4,
     "svt": {"className": "lancer"}, "serverMod": {"tdRate": 1200, "tdAttackRate": 900, "starRate": -50},
     "ai": {"maxActNum": 2}, "noblePhantasm": {"noblePhantasm": {"card": "2", "functions": [
         {"funcType": "damageNp", "funcTargetType": "enemyAll", "funcTargetTeam": "playerAndEnemy", "functvals": [],
          "funcquestTvals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": 2500}]},
         {"funcType": "lossNp", "funcTargetType": "enemy", "funcTargetTeam": "player", "functvals": [],
          "funcquestTvals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": 1000}]}]}}},
    {"deck": "enemy", "deckId": 1, "name": "A", "atk": 400, "hp": 700, "criticalRate": 100, "chargeTurn": 0,
     "svt": {"className": "saber"}, "serverMod": {"tdRate": 1000, "tdAttackRate": 1000, "starRate": 0},
     "ai": {"maxActNum": 1}, "noblePhantasm": {}},
    {"deck": "shift", "deckId": 1, "name": "later form"}]}]}


def test_quest_loader(tmp_path):
    from simulator.quests import load_quest
    path = tmp_path / "quest.json"
    path.write_text(json.dumps(QUEST), encoding="utf-8")
    [[a, b]] = load_quest(path)
    assert (a.name, a.max_hp, a.atk, a.charge_max, a.max_actions, a.crit_rate) == ("A", 700, 400, 0, 1, 0.1)
    assert (b.class_name, b.np_mod, b.def_np_mod, b.star_mod) == ("lancer", 1.2, 0.9, -0.05)
    assert (b.np_card, b.np_mult, b.np_aoe) == (B, 2.5, True)
    assert b.np_effects == (Effect(E.NP_LOSS, 10, 0, T.ONE_ENEMY),)
    eng = engine([servant()], [[a, b]])
    assert random_battle(eng, np.random.default_rng(0))[-1].state in ("win", "lose")


def test_extra_classes():
    adv = F.class_advantage
    assert [adv("alterEgo", c) for c in ("saber", "rider", "berserker", "foreigner", "pretender")] == [.5, 1.5, 2, 2, .5]
    assert [adv("pretender", c) for c in ("saber", "caster", "alterEgo", "foreigner")] == [1.5, .5, 2, .5]
    assert (adv("berserker", "foreigner"), adv("foreigner", "foreigner"), adv("foreigner", "alterEgo")) == (.5, 2, .5)
    assert (adv("ruler", "moonCancer"), adv("moonCancer", "ruler"), adv("moonCancer", "avenger")) == (2, .5, 2)
    assert (adv("avenger", "moonCancer"), adv("saber", "alterEgo"), adv("alterEgo", "shielder")) == (.5, 1, 1)


# ========== Loop 6: speed and determinism ==========

def numbers_only(seed, **kw):
    from simulator.benchmark import fingerprint
    return [turn[:-1] for turn in fingerprint(seed, **kw)]


@pytest.mark.parametrize("seed", range(10))
def test_logging_switch_changes_nothing_but_the_log(seed):
    from simulator.benchmark import fingerprint
    assert numbers_only(seed, enable_logging=False) == numbers_only(seed)
    assert all(turn[-1] == [] for turn in fingerprint(seed, enable_logging=False))


def test_replay_engine_always_logs():
    from simulator.replay import RecordingEngine
    assert RecordingEngine().enable_logging


def test_result_does_not_depend_on_the_process():
    # String hashing is randomised per process; nothing in a battle may depend on it.
    code = "from simulator.benchmark import fingerprint; print([fingerprint(s) for s in range(5)])"
    root = Path(__file__).parents[1]
    outs = {subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=root, capture_output=True, check=True,
                           env=os.environ | {"PYTHONHASHSEED": h}).stdout for h in ("1", "2")}
    assert len(outs) == 1


def test_engine_can_be_reused():
    from simulator.benchmark import play_random, random_setup
    eng, fresh = BattleEngine(), BattleEngine()
    eng.reset(**random_setup(1))
    play_random(eng, 1)
    logs = []
    for e in (eng, fresh):
        e.reset(**random_setup(2))
        out = []
        play_random(e, 2, lambda r: out.append(r.log))
        logs.append(out)
    assert logs[0] == logs[1]


# ========== Loop 7: RL interface ==========

def do(eng, kind, action):
    """Run one entry of get_valid_actions() exactly as listed."""
    if kind == "cards":
        return eng.execute_cards([action, *[c for c in eng.get_valid_cards() if c != action][:2]])
    return {"skills": eng.use_skill, "master_skills": eng.use_master_skill,
            "order_changes": eng.order_change, "targets": lambda i: eng.set_target(i)}[kind](*action)


def test_every_valid_action_runs_as_listed():
    eng = big_engine([SERVANT_POOL[k] for k in ("mash", "zhuge_liang", "emiya", "altria_caster", "heracles")],
                     [[enemy(), enemy()]], MYSTIC_CODES["chaldea"])
    eng.party[0].np = 100
    actions = eng.get_valid_actions()
    assert (0, 1, 2) in actions["skills"] and (0, 0, None) in actions["skills"]  # ally target listed only when needed
    assert not any(s == 0 and k == 1 and ally is None for s, k, ally in actions["skills"])
    assert (0, 2) in actions["master_skills"] and actions["targets"] == [(0,), (1,)]
    assert np_choice(0) in actions["cards"] and actions["order_changes"] == []
    for kind, options in actions.items():
        for action in options:
            do(deepcopy(eng), kind, action)
    assert big_engine().get_valid_actions()["order_changes"] == [(f, b) for f in range(3) for b in range(3)]


def test_valid_actions_skip_dead_allies_and_end_with_the_battle():
    eng = engine([servant("a", skills=(skill(Effect(E.HEAL, 1, 0, T.ONE_ALLY)),)), servant("b"), servant("c")],
                 [[enemy(1), enemy()]])
    eng.party[1].hp = 0
    eng.enemies[0].hp = 0
    assert eng.get_valid_actions()["skills"] == [(0, 0, 0), (0, 0, 2)]
    assert eng.get_valid_actions()["targets"] == [(1,)]
    eng.state = "win"
    assert not any(eng.get_valid_actions().values())


def test_snapshot_is_plain_data_and_a_copy():
    eng = big_engine([SERVANT_POOL[k] for k in ("artoria", "emiya", "mash", "heracles")], [[enemy()], [enemy()]])
    eng.use_skill(0, 0)
    snap = eng.get_state_snapshot()
    frozen = json.dumps(snap)  # JSON-ready: no enums, NumPy numbers or objects
    a = snap["party"][0]
    assert (a["name"], a["class_name"], a["hp"], a["cooldowns"]) == ("Altria Pendragon", "saber", 15150, [5, 0, 0])
    assert {"type": "ATK_UP", "value": 0.3, "turns": 2.5, "times": None, "card": None, "passive": False,
            "versus": []} in a["buffs"]
    assert (snap["turn"], snap["wave"], snap["wave_count"], snap["state"]) == (1, 0, 2, "ongoing")
    assert len(snap["hand"]) == 5 and set(snap["hand"][0]) == {"servant_idx", "card_type", "stars"}
    assert len(snap["reserve"]) == 1 and snap["master_cooldowns"] == [0, 0, 0]
    eng.execute_cards(pick(0, 1, 2))
    assert json.dumps(snap) == frozen


def test_snapshot_counts_the_deck_without_leaking_its_order():
    eng = engine()
    left = eng.get_state_snapshot()["deck_left"]
    assert sum(left.values()) == 10 and all(isinstance(k, str) for k in left)
    eng._deck.reverse()
    assert eng.get_state_snapshot()["deck_left"] == left


def test_effect_features():
    from simulator.features import EFFECT_COLUMNS, EFFECT_ROWS, effect_features
    m = effect_features((Effect(E.ATK_UP, 0.3, 3, T.ALL_ALLIES), Effect(E.NP_CHARGE, 30, 0, T.ONE_ALLY),
                         Effect(E.STUN, 0, 1, T.ALL_ENEMIES, probability=0.5), Effect(E.HEAL, 3000)))
    assert m.shape == (len(EFFECT_ROWS), len(EFFECT_COLUMNS)) and np.isfinite(m).all()
    row = lambda t: m[EFFECT_ROWS.index(t)].tolist()
    assert row(E.ATK_UP) == pytest.approx([0.3, 3, 3, 0])
    assert row(E.NP_CHARGE) == pytest.approx([0.3, 0, 1, 0])
    assert row(E.STUN) == pytest.approx([0.5, 1, 0, 3])
    assert row(E.HEAL) == pytest.approx([0.3, 0, 1, 0])
    assert row(E.INVULN) == [0, 0, 0, 0]
    for s in SERVANT_POOL.values():
        for effects in (*(k.effects for k in s.skills), s.noble_phantasm.pre_effects + s.noble_phantasm.effects):
            assert effect_features(effects).any() == bool(effects)


def test_package_needs_only_numpy():
    code = ("import sys, simulator, simulator.features, simulator.replay, simulator.benchmark;"
            "print([m for m in ('torch', 'gymnasium', 'stable_baselines3', 'sb3_contrib') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], capture_output=True, text=True)
    assert out.stdout.strip() == "[]", out.stderr


# ========== Replay page ==========

def recorded(party, waves, *choices):
    from simulator.replay import RecordingEngine
    rec = RecordingEngine()
    rec.reset(party, waves, 0)
    for s in rec.party:
        s.np = 100
    r = rec.execute_cards(list(choices))
    return rec, r


def test_replay_shows_np_effects_in_their_own_step():
    support = servant("a", noble_phantasm=NoblePhantasm("np", A, effects=(Effect(E.ATK_UP, 0.3, 3, T.ALL_ALLIES),)))
    rec, r = recorded([support, servant("b")], [[enemy()]], np_choice(0), *pick(0, 1))
    i = next(i for i, f in enumerate(rec.frames) if any(x.startswith("[NP] a: np") for x in f["lines"]))
    assert rec.frames[i]["hits"] == [] and rec.frames[i]["actor"] == {"side": "party", "i": 0}
    assert any(b["type"] == "ATK_UP" for b in rec.frames[i]["party"][0]["buffs"])
    assert rec.frames[i]["enemies"][0]["hp"] == 10**7  # the next attack has not leaked into this step
    assert [x for f in rec.frames for x in f["lines"]] == r.log


def test_replay_shows_enemy_np_effects_after_the_hit():
    boss = enemy(np_effects=(Effect(E.DEF_DOWN, 0.2, 3, T.ONE_ENEMY),))
    from simulator.replay import RecordingEngine
    rec = RecordingEngine()
    rec.reset([servant(max_hp=10**6)], [[boss]], 0)
    rec.enemies[0].charge = 3
    r = rec.execute_cards(pick(0, 1, 2))
    f = next(f for f in rec.frames if any("DEF_DOWN" in x for x in f["lines"]))
    assert f["hits"] == [] and f["actor"] == {"side": "enemies", "i": 0}
    assert [x for f in rec.frames for x in f["lines"]] == r.log


def test_replay_page_is_self_contained_with_korean_names(tmp_path):
    from simulator.replay import write_html
    rec, _ = recorded([SERVANT_POOL["cu_chulainn"]], [[enemy()]], *pick(0, 1, 2))
    write_html(rec.frames, tmp_path / "r.html")
    page = (tmp_path / "r.html").read_text(encoding="utf-8")
    assert "쿠 훌린" in page and "__FRAMES__" not in page and "__NAMES__" not in page and "http" not in page


def test_every_preset_and_mystic_code_name_has_a_korean_label():
    ko = json.loads((Path(__file__).parents[1] / "simulator/data/ko.json").read_text(encoding="utf-8"))
    names = {n for s in SERVANT_POOL.values() for n in (s.name, s.noble_phantasm.name, *(k.name for k in s.skills))}
    names |= {k.name for m in MYSTIC_CODES.values() for k in m.skills}
    assert names <= ko.keys()


def test_replay_page_labels_every_buff_type():
    page = (Path(__file__).parents[1] / "simulator/data/replay_template.html").read_text(encoding="utf-8")
    assert [t.value for t in E if f"{t.value}:" not in page] == ["ORDER_CHANGE"]


def test_readme_examples_run(tmp_path):
    root = Path(__file__).parents[1]
    blocks = (root / "simulator/README.md").read_text(encoding="utf-8").split("```python\n")[1:]
    assert len(blocks) >= 3
    for block in blocks:
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", block.split("```")[0]], cwd=tmp_path,
                             env=os.environ | {"PYTHONPATH": str(root)}, capture_output=True, text=True)
        assert out.returncode == 0, out.stderr


# ========== Attributes, traits and special attacks ==========

def single_hit(actor=None, target=None, choice=None, buffs=(), foe_buffs=(), seed=0):
    """First attack of a turn against one enemy, with the same random rolls for the same seed."""
    eng = engine([servant(**(actor or {}))], [[enemy(**(target or {}))]], seed)
    set_hand(eng, *[(0, A)] * 5)
    eng.party[0].np = 100
    eng.party[0].buffs, eng.enemies[0].buffs = list(buffs), list(foe_buffs)
    r = eng.execute_cards([choice or pick(0)[0], *pick(1, 2)])
    return r.attacks[0], eng, r


def test_attribute_table_matches_the_game():
    order = ("human", "sky", "earth", "star", "beast")
    assert [[F.attribute_advantage(a, d) for d in order] for a in order] == [
        [1, 1.1, 0.9, 1, 1], [0.9, 1, 1.1, 1, 1], [1.1, 0.9, 1, 1, 1], [1, 1, 1, 1, 1.1], [1, 1, 1, 1.1, 1]]
    assert F.attribute_advantage(None, "sky") == F.attribute_advantage("sky", None) == 1
    with pytest.raises(KeyError):
        F.attribute_advantage("sky", "eart")


def test_attribute_changes_cards_nps_and_enemy_attacks():
    for choice in (pick(0)[0], np_choice(0)):
        plain = single_hit(choice=choice)[0].damage
        assert single_hit(dict(attribute="human"), dict(attribute="sky"), choice)[0].damage == pytest.approx(plain * 1.1, abs=1)
        assert single_hit(dict(attribute="human"), dict(attribute="earth"), choice)[0].damage == pytest.approx(plain * 0.9, abs=1)
    lost = [10**6 - single_hit(dict(max_hp=10**6, attribute=a), dict(attribute="earth", atk=50000))[1].party[0].hp
            for a in (None, "human", "sky")]
    assert lost[1] == pytest.approx(lost[0] * 1.1, abs=1) and lost[2] == pytest.approx(lost[0] * 0.9, abs=1)


def test_power_up_adds_to_crit_and_np_strength():
    # The game puts all three in one bracket: 1 + power + crit (or NP strength)
    base = F.card_damage(10000, A, 1)
    assert F.card_damage(10000, A, 1, power_mod=0.5) == pytest.approx(base * 1.5)
    assert F.card_damage(10000, A, 1, power_mod=0.5, crit=True, crit_mod=0.3) == pytest.approx(base * 2 * 1.8)
    np_base = F.np_damage(10000, A, 3.0)
    assert F.np_damage(10000, A, 3.0, power_mod=0.5, np_dmg_mod=0.3, special_mult=1.5) == pytest.approx(np_base * 1.8 * 1.5)


def test_special_attack_buff_needs_the_trait():
    plain = single_hit()[0]
    buff = lambda **kw: [Buff(E.POWER_UP, 0.5, 3, versus=("dragon", "divine"), **kw)]
    miss = single_hit(buffs=buff())[0]
    hit = single_hit(target=dict(traits=frozenset({"dragon"})), buffs=buff())[0]
    assert miss.damage == plain.damage and not miss.special
    assert hit.damage == pytest.approx(plain.damage * 1.5, abs=1) and hit.special
    # "all of these traits"
    assert not single_hit(target=dict(traits=frozenset({"dragon"})), buffs=buff(versus_all=True))[0].special
    assert single_hit(target=dict(traits=frozenset({"dragon", "divine"})), buffs=buff(versus_all=True))[0].special


def test_class_and_attribute_count_as_traits():
    e = enemy(class_name="moonCancer", attribute="sky", traits=frozenset({"divine"}))
    assert all(e.matches((t,)) for t in ("classMoonCancer", "attributeSky", "divine"))
    assert not e.matches(("classSaber",)) and not enemy().matches(("attributeSky",))


def test_trait_buffs_on_attack_crit_and_defence():
    dragon = dict(traits=frozenset({"dragon"}))
    plain = single_hit()[0].damage
    atk = [Buff(E.ATK_UP, 0.5, 3, versus=("dragon",))]
    assert single_hit(buffs=atk)[0].damage == plain
    assert single_hit(target=dragon, buffs=atk)[0].damage == pytest.approx(plain * 1.5, abs=1)
    guard = [Buff(E.DEF_UP, 0.5, 3, versus=("dragon",))]
    assert single_hit(foe_buffs=guard)[0].damage == plain
    assert single_hit(actor=dragon, foe_buffs=guard)[0].damage == pytest.approx(plain * 0.5, abs=1)


def test_use_limited_trait_buff_is_only_spent_on_its_target():
    buff = lambda: [Buff(E.POWER_UP, 0.5, 3, times=1, versus=("dragon",))]
    assert single_hit(buffs=buff())[1].party[0].has(E.POWER_UP)
    _, eng, r = single_hit(target=dict(traits=frozenset({"dragon"})), buffs=buff())
    assert not eng.party[0].has(E.POWER_UP) and [a.special for a in r.attacks] == [True, False, False, False]


def test_special_attack_np():
    np_ = NoblePhantasm("np", B, 4.0, True, special_mult=1.5, special_traits=("attributeEarth",))
    eng = engine([servant(noble_phantasm=np_)], [[enemy(attribute="earth"), enemy()]])
    eng.party[0].np = 100
    r = eng.execute_cards([np_choice(0), *pick(0, 1)])
    a, b = r.attacks[:2]
    assert (a.special, b.special) == (True, False) and a.damage / b.damage == pytest.approx(1.5, rel=0.25)  # 0.9..1.1 rolls
    assert any(" SPECIAL" in x for x in r.log if x.startswith("[NP]"))


def test_enemy_np_can_be_a_special_attack():
    e = dict(np_special_mult=2.0, np_special_traits=("king",), charge_max=1, np_mult=3.0)
    eng, log = enemy_turn(enemy(**e), charge=1)
    assert "SPECIAL" not in log[0]
    eng = engine([servant(max_hp=10**6, traits=frozenset({"king"}))], [[enemy(**e)]])
    eng.enemies[0].charge = 1
    lost = [x for x in eng.execute_cards(pick(0, 1, 2)).log if x.startswith("[Enemy NP]")][0]
    assert " SPECIAL" in lost


def test_star_weight_buff_for_one_card_color():
    s = servant(star_weight=100)
    s.buffs = [Buff(E.STAR_WEIGHT_UP, 5.0, 3, card=B), Buff(E.STAR_WEIGHT_UP, 0.5, 3)]
    assert (s.star_pull(B), s.star_pull(A)) == (650, 150)
    s.buffs = [Buff(E.STAR_WEIGHT_UP, -3.0, 3)]
    assert s.star_pull(A) == 0
    focus = servant(star_weight=100, skills=(skill(Effect(E.STAR_WEIGHT_UP, 1000.0, 3, card=B)),))
    eng = engine([focus])
    set_hand(eng, (0, B), (0, A), (0, A), (0, Q), (0, Q))
    eng.hand = [replace(c, stars=2) for c in eng.hand]
    eng.use_skill(0, 0)
    assert eng.hand[0].stars == 10 and sum(c.stars for c in eng.hand) == 10


def test_np_gain_can_differ_by_card():
    s = dict(np_gain=1.0, card_np_gain={Q: 0.5}, noble_phantasm=NoblePhantasm("np", A, 0.001, np_gain=0.25))
    eng = engine([servant(**s)])
    set_hand(eng, (0, Q), (0, A), (0, B), (0, B), (0, B))
    r = eng.execute_cards(pick(0, 1, 2))
    # Quick 3 hits x 0.5 x 1.0; Arts 2 hits x 1.0 x 4.5 (mighty chain adds 1.0 to both)
    assert [a.np_gain for a in r.attacks[:2]] == pytest.approx([3 * 0.5 * 2, 2 * 5.5])
    assert single_hit(s, choice=np_choice(0))[0].np_gain == pytest.approx(0.75)


ATLAS_NP = ATLAS_SAMPLE["noblePhantasms"][1]


def atlas_np(func_type, **vals):
    f = ATLAS_NP["functions"][0] | {"funcType": func_type, "svals": [{"Value": 3000} | vals]}
    return ATLAS_SAMPLE | {"noblePhantasms": [ATLAS_NP | {"functions": [f]}]}


def test_parser_reads_attribute_traits_and_np_gain():
    gain = {"np": [16], "defence": [300], "arts": [32], "buster": [32], "quick": [50], "extra": [32]}
    s = parse_servant(ATLAS_SAMPLE | {
        "attribute": "earth", "traits": [{"id": 2002, "name": "dragon"}, {"id": 99999, "name": "unknown"}],
        "noblePhantasms": [ATLAS_NP | {"npGain": gain}]})
    assert (s.attribute, s.traits) == ("earth", {"dragon", "99999"})
    assert (s.np_gain, s.card_np_gain, s.noble_phantasm.np_gain) == (0.32, {Q: 0.5}, 0.16)


def test_parser_reads_special_nps():
    np_ = lambda *a, skipped=None, **kw: parse_servant(atlas_np(*a, **kw), skipped).noble_phantasm
    n = np_("damageNpIndividual", Target=2002, Correction=1500)
    assert (n.damage_mult, n.special_mult, n.special_traits) == (3.0, 1.5, ("dragon",))
    n = np_("damageNpIndividualSum", Target=1, Value2=1500, Correction=0, TargetList=[109, 115])
    assert (n.special_mult, n.special_traits) == (1.5, ("classAlterEgo", "classMoonCancer"))
    n = np_("damageNpStateIndividualFix", Target=3011, Correction=2000)
    assert (n.special_mult, n.special_traits) == (2.0, ("buffPoison",))
    # Depends on an untracked state, on the user or on the number of matches: still only the base multiplier, and reported
    for bad in (("damageNpStateIndividualFix", dict(Target=3024, Correction=2000)),
                ("damageNpIndividualSum", dict(Target=1, Value2=1000, Correction=100, TargetList=[3015])),
                ("damageNpIndividualSum", dict(Target=0, Value2=1000, Correction=0, TargetList=[2002]))):
        skipped = []
        n = np_(bad[0], skipped=skipped, **bad[1])
        assert (n.damage_mult, n.special_mult) == (3.0, 1.0) and skipped == [bad[0]]


def test_parser_reads_trait_and_card_conditions():
    raw = {"funcType": "addStateShort", "funcTargetType": "self", "funcTargetTeam": "playerAndEnemy", "functvals": [],
           "funcquestTvals": [], "svals": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 500}]}
    dragon, divine = {"id": 2002, "name": "dragon"}, {"id": 2000, "name": "divine"}

    def parse(kind, own=(), op=(), **script):
        skipped = []
        f = raw | {"buffs": [{"type": kind, "ckSelfIndv": list(own), "ckOpIndv": list(op), "script": script}]}
        return parse_effects([f], {"self": T.SELF}, skipped), skipped

    assert parse("upDamage", op=[dragon, divine]) == ([Effect(E.POWER_UP, 0.5, 3, versus=("dragon", "divine"))], [])
    assert parse("upDamage", op=[dragon, divine], checkIndvType=1)[0][0].versus_all
    assert parse("upStarweight", own=[{"name": "cardBuster"}]) == ([Effect(E.STAR_WEIGHT_UP, 0.5, 3, card=B)], [])
    assert parse("downStarweight") == ([Effect(E.STAR_WEIGHT_UP, -0.5, 3)], [])
    assert parse("upAtk", ProgressSelfTurn=1)[0]
    for kind, kw in (("upDamage", dict(op=[dragon | {"negative": True}])), ("upDamage", dict(own=[{"name": "faceCard"}])),
                     ("upAtk", dict(HP_LOWER=500)), ("upAtk", dict(INDIVIDUALITIE=dragon)), ("upTolerance", dict(op=[dragon]))):
        assert parse(kind, **kw) == ([], [f"addStateShort {kind}"]), kind


def test_quest_enemies_have_attribute_and_traits():
    from simulator.quests import parse_enemy
    raw = QUEST["stages"][0]["enemies"][0]
    special = {"funcType": "damageNpIndividual", "funcTargetType": "enemy", "funcTargetTeam": "playerAndEnemy", "functvals": [],
               "funcquestTvals": [], "buffs": [], "svals": [{"Value": 2000, "Target": 1, "Correction": 1500}]}
    e = parse_enemy(raw | {"svt": raw["svt"] | {"attribute": "human"}, "traits": [{"id": 1002, "name": "undead"}],
                           "noblePhantasm": {"noblePhantasm": {"card": "2", "functions": [special]}}})
    assert (e.attribute, e.traits) == ("human", {"undead"})
    assert (e.np_mult, e.np_special_mult, e.np_special_traits) == (2.0, 1.5, ("genderMale",))


def test_presets_know_their_hidden_attribute():
    got = {k: s.attribute for k, s in SERVANT_POOL.items()}
    assert got == dict(artoria="earth", emiya="human", cu_chulainn="sky", zhuge_liang="human", altria_caster="star",
                       heracles="sky", mash="earth", ushiwakamaru="human", jeanne_alter="human")
    assert {"dragon", "arthur", "king"} <= SERVANT_POOL["artoria"].traits and "divine" in SERVANT_POOL["heracles"].traits


def test_snapshot_and_replay_show_attribute_and_special():
    e = enemy(attribute="earth", traits=frozenset({"dragon"}))
    support = servant("a", skills=(skill(Effect(E.POWER_UP, 0.5, 3, versus=("dragon",))),))
    snap = engine([support], [[e]]).get_state_snapshot()
    assert (snap["enemies"][0]["attribute"], snap["enemies"][0]["traits"]) == ("earth", ["dragon"]) and json.dumps(snap)
    from simulator.replay import RecordingEngine
    rec = RecordingEngine()
    rec.reset([support], [[e]], 0)
    rec.use_skill(0, 0)
    assert rec.frames[-1]["lines"][1] == "    POWER_UP(dragon) 0.5 -> a"
    assert rec.frames[-1]["party"][0]["buffs"][0]["versus"] == ["dragon"]
    rec.execute_cards(pick(0, 1, 2))
    assert rec.frames[-1]["enemies"][0]["attribute"] == "earth"
    assert [f["hits"][0]["special"] for f in rec.frames if f["hits"]][0] is True


def test_guts_block_script_does_not_disable_guts():
    f = {"funcType": "addState", "funcTargetType": "self", "funcTargetTeam": "playerAndEnemy", "functvals": [], "funcquestTvals": [],
         "svals": [{"Rate": 1000, "Turn": 5, "Count": 1, "Value": 2500}],
         "buffs": [{"type": "guts", "ckSelfIndv": [], "ckOpIndv": [],
                    "script": {"INDIVIDUALITIE": {"id": 3086, "name": "gutsBlock", "negative": True}}}]}
    assert parse_effects([f], {"self": T.SELF}, []) == [Effect(E.GUTS, 2500, 5, times=1)]
    for key in ("cu_chulainn", "heracles"):
        assert any(e.effect_type is E.GUTS for k in SERVANT_POOL[key].skills for e in k.effects), key


# ---------- trait-limited targets, enemy passives, instant death ----------

def func(kind="addStateShort", target="ptAll", team="playerAndEnemy", buff=None, needs=(), **vals):
    return {"funcType": kind, "funcTargetType": target, "funcTargetTeam": team, "funcquestTvals": [], "traitVals": [],
            "functvals": [{"name": n.lstrip("-"), "negative": n.startswith("-")} for n in needs],
            "buffs": [{"type": buff, "ckSelfIndv": [], "ckOpIndv": []}] if buff else [],
            "svals": [{"Rate": 1000, "Turn": 3, "Count": -1} | vals]}


def test_skill_only_reaches_units_with_the_trait():
    party = [servant("a", traits=frozenset({"genderMale"}), skills=(
        skill(Effect(E.ATK_UP, 0.2, 3, T.ALL_ALLIES, needs=("genderMale", "fae"))),
        skill(Effect(E.ATK_UP, 0.1, 3, T.ALL_ALLIES, forbids=("genderMale",))))),
        servant("b", traits=frozenset({"fae"})), servant("c", attribute="star")]
    eng = engine(party)
    eng.use_skill(0, 0)
    eng.use_skill(0, 1)
    assert [s.atk_mod for s in eng.party] == pytest.approx([0.2, 0.3, 0.1])


def test_trait_limited_star_gain_needs_someone_with_the_trait():
    stars = skill(Effect(E.STAR_GAIN, 10, target=T.ALL_ALLIES, needs=("attributeStar",)))
    for attribute, expected in ((None, 0), ("star", 10)):
        eng = engine([servant("a", skills=(stars,)), servant("b", attribute=attribute)])
        eng.use_skill(0, 0)
        assert sum(c.stars for c in eng.hand) == expected


def test_parser_reads_target_traits_and_reports_buff_states():
    skipped = []
    targets = {"ptAll": T.ALL_ALLIES}
    assert parse_effects([func(buff="upAtk", Value=200, needs=("genderMale", "-fae"))], targets, skipped) == [
        Effect(E.ATK_UP, 0.2, 3, T.ALL_ALLIES, needs=("genderMale",), forbids=("fae",))]
    assert not skipped
    assert parse_effects([func(buff="upAtk", Value=200, needs=("buffGuts",))], targets, skipped) == []
    either = func(buff="upAtk", Value=200) | {"overWriteTvalsList": [[{"name": "servant"}, {"name": "fae"}]]}
    assert parse_effects([either], targets, skipped) == []
    assert len(skipped) == 2


@pytest.mark.parametrize("condition", ["StarHigher", "TriggeredFuncPosition", "ActSet", "ActSelectIndex",
                                       "TriggeredTargetHpRateRange", "TriggeredFieldCountTarget"])
def test_parser_does_not_treat_conditional_effects_as_always_on(condition):
    skipped = []
    assert parse_effects([func(buff="upAtk", Value=200, **{condition: 1})], {"ptAll": T.ALL_ALLIES}, skipped) == []
    assert skipped == ["addStateShort upAtk"]


def test_preset_trait_limited_effects():
    eng = engine([SERVANT_POOL["artoria"], SERVANT_POOL["mash"], SERVANT_POOL["emiya"]])
    knights = [e for s in eng.party for k in s.skills for e in k.effects if e.needs == ("knightsOfTheRound",)]
    assert knights and [s.matches(("knightsOfTheRound",)) for s in eng.party] == [True, False, False]


def test_passive_keeps_its_versus_condition_and_use_count():
    king = servant("a", passives=(Effect(E.POWER_UP, 0.5, -1, versus=("king",)), Effect(E.GUTS, 100, -1, times=1)))
    eng = engine([king])
    assert eng.party[0].total(E.POWER_UP) == 0
    assert eng.party[0].total(E.POWER_UP, foe=enemy(traits=frozenset({"king"}))) == 0.5
    assert [b.times for b in eng.party[0].buffs] == [None, 1]


def test_enemy_passives_work_for_every_wave_and_battle():
    boss = enemy(100, passives=(Effect(E.DEBUFF_RESIST, 1.0, -1), Effect(E.DEF_UP, 0.2, -1, T.ALL_ALLIES)))
    eng = engine(waves=[[boss, enemy()], [boss]])
    for _ in range(2):
        assert eng.waves[0][0].total(E.DEBUFF_RESIST) == 1 and eng.waves[1][0].def_mod == 0.2
        assert eng.waves[0][1].total(E.DEBUFF_RESIST) == 0 and eng.waves[0][1].def_mod == 0.2
        eng.reset([servant("a")], [[boss, enemy()], [boss]], 0)


def test_quest_enemy_reads_passives_and_death_rate():
    from simulator.quests import parse_enemy
    data = {"name": "x", "hp": 100, "atk": 10, "chargeTurn": 3, "criticalRate": 0, "deathRate": 800,
            "svt": {"className": "saber", "attribute": "earth"}, "ai": {"maxActNum": 1}, "noblePhantasm": {},
            "serverMod": {"tdRate": 1000, "tdAttackRate": 1000, "starRate": 0},
            "classPassive": {"classPassive": [{"functions": [func("addState", "self", buff="upDefence", Value=100, Turn=-1)]}],
                             "addPassive": [{"functions": [func("addState", "self", buff="upAtk", Value=300, Turn=-1)]}]}}
    e = parse_enemy(data)
    assert e.death_rate == 0.8
    assert [(p.effect_type, p.value) for p in e.passives] == [(E.DEF_UP, 0.1), (E.ATK_UP, 0.3)]


def death_np(rate=0.6, effect=E.INSTANT_DEATH, target=T.ALL_ENEMIES):
    return NoblePhantasm("death", B, 0.0, effects=(Effect(effect, target=target, probability=rate),))


def use_np(eng):
    eng.party[0].np = 100
    set_hand(eng, *[(1, A)] * 5)
    return eng.execute_cards([np_choice(0), *pick(0, 1)])


@pytest.mark.parametrize("death_rate, own, foe, expected", [
    (0.5, (), (), 0.3), (0, (), (), 0), (1, (Effect(E.DEATH_CHANCE, 0.5, -1),), (), 0.9),
    (1, (), (Effect(E.DEATH_RESIST, 0.5, -1),), 0.3), (1, (), (Effect(E.DEATH_RESIST, -0.6, -1),), 0.96),
    (1, (Effect(E.DEATH_CHANCE, 9, -1, versus=("human",)),), (), 0.6), (1, (), (Effect(E.DEATH_IMMUNE, 0, -1),), 0),
])
def test_instant_death_rate(death_rate, own, foe, expected):
    eng, kills = engine(), 0
    for seed in range(400):
        eng.reset([servant("a", noble_phantasm=death_np(), passives=own), servant("b")],
                  [[enemy(death_rate=death_rate, passives=foe)]], seed)
        log = []
        eng._apply_effects(death_np().effects, eng.party[0], eng.party, eng.enemies, None, eng.enemies[0], log)
        kills += not eng.enemies[0].alive
    assert kills / 400 == pytest.approx(expected, abs=0.07) and (expected or not kills)


def test_instant_death_clears_the_wave_and_guts_survives_it():
    eng = engine([servant("a", noble_phantasm=death_np(9)), servant("b")], [[enemy(death_rate=1)] * 2])
    assert use_np(eng).state == "win"
    eng = engine([servant("a", noble_phantasm=death_np(9)), servant("b")],
                 [[enemy(death_rate=1, passives=(Effect(E.GUTS, 5 * 10**6, -1, times=1),))]])
    use_np(eng)
    assert 0 < eng.enemies[0].hp <= 5 * 10**6


def test_self_sacrifice_stops_the_servants_other_cards():
    sacrifice = servant("a", noble_phantasm=death_np(5, E.FORCE_DEATH, T.SELF))
    eng = engine([sacrifice, servant("b")], [[enemy()]])
    eng.party[0].np = 100
    set_hand(eng, *[(0, A)] * 5)
    result = eng.execute_cards([np_choice(0), *pick(0, 1)])
    assert not eng.party[0].alive and not result.attacks and eng.party[0].np == 0
    assert {c.servant_idx for c in eng.hand} == {1}
    eng = engine([replace(sacrifice, passives=(Effect(E.GUTS, 700, -1, times=1),)), servant("b")])
    use_np(eng)
    assert 0 < eng.party[0].hp <= 700


def test_sacrifice_that_ends_the_last_wave_still_wins():
    np_ = replace(death_np(5, E.FORCE_DEATH, T.SELF), damage_mult=50, is_aoe=True)
    for waves, state in (([[enemy(1)]], "win"), ([[enemy(1)], [enemy(1)]], "lose")):
        eng = engine([servant("a", noble_phantasm=np_)], waves)
        eng.party[0].np = 100
        assert eng.execute_cards([np_choice(0), *pick(0, 1)]).state == state


def test_enemy_np_can_kill_a_servant_instantly():
    boss = enemy(charge_max=1, charge=0, np_mult=0.0, np_effects=(Effect(E.INSTANT_DEATH, target=T.ALL_ENEMIES, probability=9),))
    eng = engine([servant("a", death_rate=1), servant("b")], [[boss]])
    eng.enemies[0].charge = 1
    eng.execute_cards(pick(0, 1, 2))
    assert [s.alive for s in eng.party] == [False, True]


def test_parser_reads_instant_death():
    fs = [func("instantDeath", "enemyAll", "enemy", Rate=600), func("forceInstantDeath", "self", Rate=5000),
          func("addState", "self", buff="upResistInstantdeath", Value=60),
          func("addState", "self", buff="upNonresistInstantdeath", Value=600),
          func(target="self", buff="upGrantInstantdeath", Value=500), func("addState", "self", buff="avoidInstantdeath")]
    got = parse_effects(fs, {"self": T.SELF, "enemyAll": T.ALL_ENEMIES}, [])
    assert [(e.effect_type, e.value, e.probability) for e in got] == [
        (E.INSTANT_DEATH, 0, 0.6), (E.FORCE_DEATH, 0, 5), (E.DEATH_RESIST, 0.06, 1), (E.DEATH_RESIST, -0.6, 1),
        (E.DEATH_CHANCE, 0.5, 1), (E.DEATH_IMMUNE, 0, 1)]
    assert SERVANT_POOL["jeanne_alter"].death_rate == 0.057


def test_replay_of_instant_death_and_sacrifice(tmp_path):
    from simulator.replay import RecordingEngine
    eng = RecordingEngine()
    np_ = NoblePhantasm("n", B, 1.0, effects=(Effect(E.INSTANT_DEATH, target=T.ONE_ENEMY, probability=9), Effect(E.FORCE_DEATH, probability=9)))
    eng.reset([servant("a", noble_phantasm=np_), servant("b")], [[enemy(death_rate=1), enemy()]], 0)
    use_np(eng)
    lines = [line for f in eng.frames for line in f["lines"]]
    assert any("INSTANT_DEATH" in line for line in lines) and any("FORCE_DEATH" in line for line in lines)


# ---------- overcharge and card resistance ----------

def charge_np(marks=(1, 2, 3, 4, 5), **kw):
    """An NP whose star gain shows the overcharge level it ran at."""
    levels = [NoblePhantasm("n", B, effects=(Effect(E.STAR_GAIN, m),), **kw) for m in marks]
    return replace(levels[0], overcharged=tuple(levels[1:]))


def oc_party(n=3, **kw):
    eng = engine([servant(str(i), noble_phantasm=charge_np(), star_rate=0.0, **kw) for i in range(n)])
    for s in eng.party:
        s.np = 100
    return eng


def test_nps_in_a_row_raise_the_overcharge_level():
    eng = oc_party()
    result = eng.execute_cards([np_choice(2), np_choice(0), np_choice(1)])
    assert result.stars_gained == 1 + 2 + 3
    assert [line for line in result.log if line.startswith("[NP]")] == ["[NP] 2: n", "[NP] 0: n (OC 2)", "[NP] 1: n (OC 3)"]


@pytest.mark.parametrize("stunned, second_level", [(False, 1), (True, 2)])
def test_a_played_card_between_nps_resets_the_overcharge(stunned, second_level):
    eng = oc_party()
    set_hand(eng, *[(2, B)] * 5)
    if stunned:
        eng.party[2].buffs.append(Buff(E.STUN, 0, 1))
    log = eng.execute_cards([np_choice(0), *pick(0), np_choice(1)]).log
    assert ("[NP] 1: n (OC 2)" in log) == (second_level == 2) and ("[NP] 1: n" in log) == (second_level == 1)


def test_overcharge_buff_is_used_up_by_one_np_and_capped_at_five():
    eng = oc_party(2)
    eng.party[0].buffs = [Buff(E.OVERCHARGE_UP, 2, 3, 1), Buff(E.OVERCHARGE_UP, 1, 3)]
    eng.party[1].buffs = [Buff(E.OVERCHARGE_UP, 9, 3, 1)]
    set_hand(eng, *[(0, A)] * 5)
    result = eng.execute_cards([np_choice(0), np_choice(1), *pick(0)])
    assert result.stars_gained == 4 + 5
    assert [b.value for b in eng.party[0].buffs] == [1] and not eng.party[1].buffs


def test_np_without_overcharge_data_is_the_same_at_every_level():
    np_ = NoblePhantasm("n", B, 4.0)
    assert np_.at_overcharge(5) is np_ and charge_np().at_overcharge(1).effects[0].value == 1


def test_parser_reads_every_overcharge_level():
    skipped = []
    f = func(buff="upAtk", Value=100) | {f"svals{n}": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 100 * n}] for n in (2, 3, 4, 5)}
    odd = func(buff="newBuff")
    np_data = {"name": "n", "priority": 1, "card": "1", "npDistribution": [100], "functions": [f, odd],
               "npGain": {k: [50] for k in ("buster", "arts", "quick", "extra", "np", "defence")}}
    np_ = parse_servant(ATLAS_SAMPLE | {"skills": [], "noblePhantasms": [np_data]}, skipped).noble_phantasm
    assert [np_.at_overcharge(n).effects[0].value for n in range(1, 6)] == [0.1, 0.2, 0.3, 0.4, 0.5]
    assert skipped == ["addStateShort newBuff"]


def test_preset_overcharge_values():
    levels = [SERVANT_POOL["mash"].noble_phantasm.at_overcharge(n) for n in range(1, 6)]
    values = [[e.value for e in n.effects + n.pre_effects if e.effect_type is E.DEF_UP] for n in levels]
    assert len(levels[0].overcharged) == 4 and all(a < b for a, b in zip(values, values[1:]))


def test_card_resistance_counts_like_the_attackers_card_buff():
    def play(own=(), foe=(), card=B):
        eng = engine([servant("a"), servant("b"), servant("c")])
        eng.party[0].buffs, eng.enemies[0].buffs = list(own), list(foe)
        set_hand(eng, (0, card), (1, Q), (2, A), (1, Q), (1, Q))
        a = eng.execute_cards(pick(0, 1, 2)).attacks[0]
        return a.damage, round(a.np_gain, 4), a.stars
    down = Buff(E.CARD_RES_DOWN, 0.5, 3, card=B)
    assert play(foe=[down]) == play(own=[Buff(E.BUSTER_UP, 0.5, 3)]) != play()
    assert play(foe=[down], card=A) == play(card=A)
    assert play(foe=[replace(down, card=A)], card=A) == play(own=[Buff(E.ARTS_UP, 0.5, 3)], card=A) != play(card=A)
    assert play(foe=[Buff(E.CARD_RES_UP, 0.5, 3, card=B), down]) == play()


def test_card_resistance_protects_servants_too_and_can_be_resisted():
    def taken(buffs):
        eng = engine([servant("a", max_hp=10**6)], [[enemy(cards=(B,))]])
        eng.party[0].buffs = buffs
        eng.execute_cards(pick(0, 1, 2))
        return 10**6 - eng.party[0].hp
    assert taken([Buff(E.CARD_RES_UP, 0.5, 3, card=B)]) == pytest.approx(taken([]) / 2, abs=1)
    down = Effect(E.CARD_RES_DOWN, 0.2, 3, T.ONE_ENEMY, card=B)
    eng = engine([servant("a", skills=(skill(down),))], [[enemy(passives=(Effect(E.DEBUFF_IMMUNE, 0, -1),))]])
    eng.use_skill(0, 0)
    assert not eng.enemies[0].has(E.CARD_RES_DOWN)


def test_parser_reads_card_resistance_and_overcharge_buffs():
    def f(kind, *foe, **vals):
        out = func(target="self", buff=kind, **vals)
        out["buffs"][0]["ckOpIndv"] = [{"name": n} for n in foe]
        return out
    skipped = []
    got = parse_effects([f("downDefencecommandall", "cardArts", Value=200), f("upDefencecommandall", "cardBuster", Value=80),
                         f("upChagetd", Value=2, Count=1), f("downDefencecommandall", "criticalHit", Value=200)],
                        {"self": T.SELF}, skipped)
    assert got == [Effect(E.CARD_RES_DOWN, 0.2, 3, card=A), Effect(E.CARD_RES_UP, 0.08, 3, card=B),
                   Effect(E.OVERCHARGE_UP, 2, 3, times=1)]
    assert skipped == ["addStateShort downDefencecommandall"]


def test_effect_log_names_the_card():
    eng = engine([servant("a", skills=(skill(Effect(E.CARD_RES_DOWN, 0.2, 3, T.ONE_ENEMY, card=B)),))])
    assert eng.use_skill(0, 0)[-1] == "    CARD_RES_DOWN[B] 0.2 -> e"


# ---------- NP level and gauge above 100% ----------

@pytest.mark.parametrize("level, cap", [(1, 100), (2, 200), (4, 200), (5, 300)])
def test_np_gauge_cap_depends_on_np_level(level, cap):
    eng = engine([servant("a", np_level=level, skills=(skill(Effect(E.NP_CHARGE, 999)),))])
    eng.use_skill(0, 0)
    assert eng.party[0].np == cap == eng.get_state_snapshot()["party"][0]["max_np"]


def test_99_percent_is_only_lifted_to_the_first_full_gauge():
    eng = engine([servant("a", np_level=5)])
    for charge, expected in ((99, 100), (99.5, 199.5), (100, 299.5), (5, 300)):
        eng._add_np(eng.party[0], charge)
        assert eng.party[0].np == expected


@pytest.mark.parametrize("gauge, stars", [(100, 1 + 2), (199, 1 + 2), (200, 2 + 2), (300, 3 + 2)])
def test_gauge_above_100_raises_the_overcharge_level(gauge, stars):
    eng = oc_party(2, np_level=5)
    eng.party[0].np = gauge
    set_hand(eng, *[(0, A)] * 5)
    result = eng.execute_cards([np_choice(0), np_choice(1), *pick(0)])
    assert result.stars_gained == stars


def leveled(kind, target, team, buff=None, **vals):
    f = func(kind, target, team, buff, **vals)
    return f | {"svals": [f["svals"][0] | {"Value": vals["Value"] * n} for n in range(1, 6)]}


def test_parser_uses_the_chosen_np_level():
    damage = leveled("damageNp", "enemyAll", "enemy", Value=1000)
    damage["svals2"] = [{"Value": 7000 + n} for n in range(1, 6)]
    np_data = {"name": "n", "priority": 1, "card": "1", "npDistribution": [100],
               "functions": [damage, leveled("addStateShort", "self", "player", "upAtk", Value=100)],
               "npGain": {k: [50, 60, 70, 80, 90] for k in ("np", "defence")}}
    data = ATLAS_SAMPLE | {"skills": [], "noblePhantasms": [np_data]}
    for level in (1, 3, 5):
        s = parse_servant(data, np_level=level)
        assert (s.np_level, s.noble_phantasm.damage_mult, s.noble_phantasm.effects[0].value) == (level, level, level / 10)
        assert s.noble_phantasm.at_overcharge(2).damage_mult == 7 + level / 1000
        assert s.np_gain == pytest.approx(0.4 + level / 10)
    for level in (0, 6):
        with pytest.raises(ValueError):
            parse_servant(data, np_level=level)


def test_presets_and_downloads_at_any_np_level(tmp_path):
    from simulator import load_preset
    mults = [load_preset("artoria", n).noble_phantasm.damage_mult for n in range(1, 6)]
    assert mults == sorted(set(mults)) and load_preset("artoria") == SERVANT_POOL["artoria"]
    path = tmp_path / "nice_servant.json"
    path.write_text(json.dumps([ATLAS_SAMPLE]), encoding="utf-8")
    assert load_servants(path, np_level=5)[0].np_level == 5


def test_enemy_np_uses_its_own_level():
    from simulator.quests import parse_enemy
    np_ = {"card": "1", "functions": [leveled("damageNp", "enemyAll", "player", Value=1000),
                                      leveled("addState", "self", "enemy", "upAtk", Value=100)]}
    data = {"name": "x", "hp": 100, "atk": 10, "chargeTurn": 3, "criticalRate": 0, "ai": {"maxActNum": 1},
            "svt": {"className": "saber"}, "serverMod": {"tdRate": 1000, "tdAttackRate": 1000, "starRate": 0}}
    for level in (1, 3):
        e = parse_enemy(data | {"noblePhantasm": {"noblePhantasm": np_, "noblePhantasmLv": level}})
        assert (e.np_mult, e.np_effects[0].value) == (level, level / 10)


def test_sample_battle_takes_np_levels_per_servant(monkeypatch):
    from simulator import __main__ as sample
    seen = {}
    monkeypatch.setattr(sample, "write_html", lambda frames, path: seen.update({s["name"]: s["np_level"] for s in frames[0]["party"] + frames[0]["reserve"]}))
    sample.main(["0", "--np", "artoria=5", "mash=2"])
    assert (seen["Altria Pendragon"], seen["Mash Kyrielight"], seen["Heracles"]) == (5, 2, 1)


@pytest.mark.parametrize("bad", ["artoria=6", "artoria", "nobody=5", "emiya=5"])
def test_sample_battle_rejects_bad_np_levels(bad, capsys):
    from simulator import __main__ as sample
    with pytest.raises(SystemExit):
        sample.main(["0", "--np", bad])
    assert bad in capsys.readouterr().err


# ========== Break Gauges (Break Bars) ==========

def test_break_bar_blocks_damage_carryover_and_refills_after_player_attacks():
    boss = enemy(hp=5000, atk=0, charge_max=99, break_bars=(20000, 30000))
    eng = engine([servant("a", atk=20000), servant("b", atk=20000), servant("c", atk=20000)], [[boss]])
    set_hand(eng, (0, B), (1, B), (2, B), (0, A), (1, A))
    res = eng.execute_cards(pick(0, 1, 2))
    # First card breaks bar 1; other servants do not damage bar 2 in the same turn
    assert len(res.attacks) == 1
    assert not res.wave_cleared and eng.state == "ongoing"
    assert eng.enemies[0].hp == 20000 and eng.enemies[0].max_hp == 20000
    assert eng.enemies[0].break_bars_remaining == 1 and eng.enemies[0].total_bars == 3
    assert any("[Break]" in line for line in res.log)


def test_break_bar_same_servant_combo_gets_overkill_without_damaging_next_bar():
    boss = enemy(hp=100, atk=0, charge_max=99, break_bars=(50000,))
    eng = engine([servant("a", atk=20000), servant("b"), servant("c")], [[boss]])
    set_hand(eng, (0, A), (0, A), (0, A), (1, B), (2, B))
    res = eng.execute_cards(pick(0, 1, 2))
    # Brave chain (3 Arts + Extra) all hit the broken bar for overkill, then bar 2 starts at full 50,000 HP
    assert len(res.attacks) == 4
    assert all(a.overkill_hits > 0 for a in res.attacks)
    assert eng.enemies[0].hp == 50000 and eng.enemies[0].break_bars_remaining == 0


def test_break_bar_triggers_break_effects_and_final_bar_kills_normally():
    boss = enemy(
        hp=100, atk=0, charge_max=99, break_bars=(100,),
        break_effects=((Effect(E.ATK_UP, 0.5, 3, T.SELF),),),
    )
    eng = engine([servant("a", atk=20000), servant("b"), servant("c")], [[boss]])
    set_hand(eng, (0, B), (1, B), (2, B), (0, A), (1, A))
    eng.execute_cards(pick(0, 1, 2))
    assert eng.enemies[0].hp == 100 and eng.enemies[0].atk_mod == pytest.approx(0.5)
    set_hand(eng, (0, B), (1, B), (2, B), (0, A), (1, A))
    res2 = eng.execute_cards(pick(0, 1, 2))
    assert res2.wave_cleared and eng.state == "win"


def test_break_bar_blocks_instant_death_and_defers_guts_to_final_bar():
    boss = enemy(
        hp=100, atk=0, charge_max=99, death_rate=1.0, break_bars=(100,),
        passives=(Effect(E.GUTS, 50, -1, T.SELF, times=1),),
    )
    killer = servant("a", atk=20000, skills=(skill(Effect(E.INSTANT_DEATH, 0, 0, T.ONE_ENEMY, probability=5.0)),))
    eng = engine([killer, servant("b"), servant("c")], [[boss]])
    log = eng.use_skill(0, 0)
    assert any("blocked" in line for line in log) and eng.enemies[0].hp == 100
    # Break bar 1: Guts must NOT be consumed on break bar
    set_hand(eng, (0, B), (1, B), (2, B), (0, A), (1, A))
    eng.execute_cards(pick(0, 1, 2))
    assert eng.enemies[0].hp == 100 and eng.enemies[0].has(E.GUTS)
    # Final bar: single-servant combo triggers Guts at end of chain
    set_hand(eng, (0, B), (0, B), (0, B), (1, A), (2, A))
    res2 = eng.execute_cards(pick(0, 1, 2))
    assert not res2.wave_cleared and eng.enemies[0].hp == 50 and not eng.enemies[0].has(E.GUTS)


def test_load_quest_parses_shift_break_bars(tmp_path):
    from simulator.quests import load_quest
    base = {
        "atk": 1000, "chargeTurn": 3, "criticalRate": 0, "ai": {"maxActNum": 1},
        "svt": {"className": "archer"}, "serverMod": {"tdRate": 1000, "tdAttackRate": 1000, "starRate": 0},
        "noblePhantasm": {"noblePhantasm": None},
    }
    quest = {"stages": [{"enemies": [
        base | {"deck": "enemy", "deckId": 1, "npcId": 100, "name": "Boss", "hp": 100000, "enemyScript": {"shift": [101, 102]}},
        base | {"deck": "shift", "deckId": 1, "npcId": 101, "name": "Boss", "hp": 150000},
        base | {"deck": "shift", "deckId": 2, "npcId": 102, "name": "Boss", "hp": 200000},
    ]}]}
    p = tmp_path / "q.json"
    p.write_text(json.dumps(quest), encoding="utf-8")
    waves = load_quest(p)
    assert len(waves) == 1 and len(waves[0]) == 1
    assert waves[0][0].max_hp == 100000 and waves[0][0].break_bars == (150000, 200000)


def test_replay_records_break_bar_frame():
    from simulator.replay import RecordingEngine
    rec = RecordingEngine()
    rec.reset([servant("a", atk=20000), servant("b"), servant("c")], [[enemy(hp=100, atk=0, charge_max=99, break_bars=(5000,))]], seed=0)
    set_hand(rec, (0, B), (1, B), (2, B), (0, A), (1, A))
    rec.execute_cards(pick(0, 1, 2))
    assert any(any("[Break]" in line for line in f["lines"]) for f in rec.frames)
    assert rec.frames[0]["enemies"][0]["break_bars"] == 1
    assert rec.frames[-1]["enemies"][0]["break_bars"] == 0 and rec.frames[-1]["enemies"][0]["hp"] == 5000


# ========== Cooldown Reduction & Max HP Up ==========

def test_cooldown_down_reduces_other_skills_without_affecting_self():
    s0 = servant("a", skills=(
        skill(Effect(E.ATK_UP, 0.2, 3, T.SELF), cooldown=5),
        skill(Effect(E.COOLDOWN_DOWN, 2, 0, T.SELF), cooldown=6),
    ))
    eng = engine([s0, servant("b"), servant("c")], [[enemy(atk=0, charge_max=99)]])
    eng.use_skill(0, 0)
    assert eng.party[0].cooldowns == [5, 0]
    eng.use_skill(0, 1)
    assert eng.party[0].cooldowns == [3, 6]


def test_max_hp_up_raises_hp_and_clamps_on_expiry():
    s0 = servant("a", max_hp=10000, skills=(skill(Effect(E.MAX_HP_UP, 3000, 1, T.SELF)),))
    eng = engine([s0, servant("b"), servant("c")], [[enemy(atk=0, charge_max=99)]])
    eng.use_skill(0, 0)
    assert eng.party[0].hp == 13000 and eng.party[0].effective_max_hp == 13000
    assert eng.get_state_snapshot()["party"][0]["max_hp"] == 13000
    # After 1 full turn, MAX_HP_UP expires and HP clamps back to 10,000
    eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].effective_max_hp == 10000 and eng.party[0].hp == 10000


def test_parser_loads_shorten_skill_and_add_maxhp():
    skipped = []
    funcs = [
        func("shortenSkill", "ptAll", "player", Value=1, Turn=0),
        func("addState", "ptAll", "player", "addMaxhp", Value=3000, Turn=3),
    ]
    effects = parse_effects(funcs, {"ptAll": T.ALL_ALLIES}, skipped)
    assert not skipped
    assert [(e.effect_type, e.value, e.turns) for e in effects] == [
        (E.COOLDOWN_DOWN, 1, 0),
        (E.MAX_HP_UP, 3000, 3),
    ]




# ---------- cards executed ----------

def test_cards_executed_stops_at_the_card_that_clears_the_wave():
    def play(hps, *choices, hand=((0, A), (1, A), (2, A), (0, Q), (1, Q)), np_=100.0, **kw):
        eng = engine(waves=[[enemy(hp, **kw) for hp in hps], [enemy()]])
        eng.party[0].np = np_
        set_hand(eng, *hand)
        return eng.execute_cards(list(choices))

    np_, (a, b, c) = np_choice(0), pick(0, 1, 2)
    wave = (100, 100, 100)
    for choices, cards in (((np_, b, c), 1), ((b, np_, c), 2), ((b, c, np_), 3), ((a, b, c), 3)):
        result = play(wave, *choices)
        assert (result.wave_cleared, result.cards_executed) == (True, cards)
    assert play((100,), a, b, c).cards_executed == 1  # a face card does it too

    # Nothing falls: all 3, and the Extra attack is not a 4th
    result = play((10**7,), a, b, c)
    assert (result.wave_cleared, result.cards_executed) == (False, 3)
    result = play((10**7,), a, b, c, hand=[(0, B), (0, A), (0, Q), (1, A), (2, A)])
    assert len(result.attacks) == 4 and result.cards_executed == 3

    # Face cards of the same servant go on hitting the corpse, those of another one do not
    result = play((100,), a, b, c, hand=[(0, B), (0, A), (1, Q), (1, A), (2, A)])
    assert len(result.attacks) == 2 and (result.wave_cleared, result.cards_executed) == (True, 2)


def test_turn_result_cards_executed_defaults_to_0():
    assert TurnResult(turn=1, wave=0).cards_executed == 0
