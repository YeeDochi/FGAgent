"""Growth levels, told-apart status effects, status special attacks, enemy skills, skill costs and triggered effects."""
import json
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from env.fgo_sim_env import OBS_DIM, FGOSimEnv, _encode_effects
from simulator import formulas as F
from simulator.craft_essences import equip_ce
from simulator.engine import BattleEngine, CardChoice, TurnResult
from simulator.features import effect_features
from simulator.models import (
    DEBUFFS, Buff, CardType, Effect, EffectType as E, Enemy, NoblePhantasm, Servant, Skill, TargetType as T, append2_np,
    append5_uses,
)
from simulator.quests import load_quest, load_quest_field, parse_enemy
from simulator.servant_pool import SERVANT_POOL, load_preset, load_servants, parse_effects, parse_servant

B, A, Q, EX = CardType.BUSTER, CardType.ARTS, CardType.QUICK, CardType.EXTRA
DATA = Path(__file__).parents[1] / "data"
DOTS = [(E.BURN, E.BURN_AMP, "buffBurn"), (E.POISON, E.POISON_AMP, "buffPoison"), (E.CURSE, E.CURSE_AMP, "buffCurse")]


# ---------- helpers ----------

@lru_cache
def atlas():
    return json.loads((DATA / "atlas_servants_na.json").read_text(encoding="utf-8"))


def raw(name):
    return next(d for d in atlas() if d["name"] == name)


def servant(name="s", **kw):
    return Servant(**(dict(
        name=name, class_name="shielder", max_hp=10**6, atk=10000, deck=(B, B, A, A, Q),
        hits={B: (100,), A: (50, 50), Q: (25, 25, 50), EX: (100,)}, np_gain=0.5, np_gain_def=3.0, star_rate=0.1,
        star_weight=100, skills=(), noble_phantasm=NoblePhantasm("np", B, 4.0, False, (100,))) | kw))


def enemy(**kw):
    return Enemy(**(dict(name="e", class_name="shielder", max_hp=10**8, atk=1000, charge_max=0) | kw))


def engine(party=None, foes=None, seed=0, cls=BattleEngine):
    eng = cls()
    eng.reset(party or [servant()], [foes or [enemy()]], seed)
    return eng


def skill(*effects, cooldown=5, **kw):
    return Skill("skill", cooldown, effects, **kw)


def give_stars(eng, total):
    eng.hand = [replace(c, stars=min(10, max(total - 10 * i, 0))) for i, c in enumerate(eng.hand)]


def held_stars(eng):
    return sum(c.stars for c in eng.hand)


def pick(*idx):
    return [CardChoice("card", i) for i in idx]


def np_hit(attacker, foe_buffs=(), own_buffs=(), seed=0):
    """The NP's first hit; the same seed gives the same damage roll."""
    eng = engine([attacker], seed=seed)
    eng.party[0].np = 100
    eng.party[0].buffs += own_buffs
    eng.enemies[0].buffs = list(foe_buffs)
    return eng.execute_cards([CardChoice("np", 0), *pick(0, 1)]).attacks[0]


# ---------- 1. growth ----------

def test_skill_levels_change_effects_and_cooldowns():
    data = raw("Altria Pendragon")
    by_level = {lv: parse_servant(data, skill_levels=(lv,) * 3) for lv in (1, 6, 10)}
    for lv, s in by_level.items():
        assert s.skill_levels == (lv,) * 3
        for k, src in zip(s.skills, data["skills"]):
            assert k.cooldown == src["coolDown"][lv - 1]
    # Charisma B: attack up 9% at level 1, 13.5% at 6, 18% at 10
    assert [by_level[lv].skills[0].effects[0].value for lv in (1, 6, 10)] == pytest.approx([0.09, 0.135, 0.18])
    assert [by_level[lv].skills[0].cooldown for lv in (1, 6, 10)] == [7, 6, 5]
    mixed = parse_servant(data, skill_levels=(10, 1, 6))
    assert [k.cooldown for k in mixed.skills] == [
        by_level[lv].skills[i].cooldown for i, lv in enumerate((10, 1, 6))]
    assert parse_servant(data) == by_level[10]


def test_cooldown_rule_for_trimmed_lists_matches_the_full_lists():
    for data in atlas():
        trimmed = data | {"skills": [s | {"coolDown": s["coolDown"][-1:]} for s in data["skills"]]}
        for lv in (1, 5, 6, 9, 10):
            full, short = (parse_servant(d, skill_levels=(lv,) * 3) for d in (data, trimmed))
            assert [k.cooldown for k in full.skills] == [k.cooldown for k in short.skills], (data["name"], lv)
    # Lists shorter than the level use their last entry
    f = {"funcType": "gainNp", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [],
         "traitVals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": 1000}, {"Rate": 1000, "Value": 2000}]}
    data = raw("Altria Pendragon") | {"skills": [{"num": 1, "priority": 1, "name": "k", "coolDown": [9, 5], "functions": [f]}]}
    assert [(s.skills[0].cooldown, s.skills[0].effects[0].value) for s in (
        parse_servant(data, skill_levels=(lv,) * 3) for lv in (1, 2, 10))] == [(9, 10), (5, 20), (5, 20)]


def test_presets_have_real_level_values():
    low, high = load_preset("artoria", skill_levels=(1, 1, 1)), load_preset("artoria")
    assert high == SERVANT_POOL["artoria"] and high.skill_levels == (10, 10, 10)
    assert [k.cooldown - j.cooldown for k, j in zip(low.skills, high.skills)] == [2, 2, 2]
    assert low.skills[0].effects[0].value < high.skills[0].effects[0].value


def test_fous_and_level_scale(tmp_path):
    base = load_preset("artoria")
    s = load_preset("artoria", fou_atk=1000, fou_hp=2000)
    assert (s.atk, s.max_hp) == (base.atk + 1000, base.max_hp + 2000)
    s = load_preset("artoria", level_scale=0.5, fou_atk=1000, fou_hp=2000)  # Fous do not scale
    assert (s.atk, s.max_hp) == (round(base.atk * 0.5) + 1000, round(base.max_hp * 0.5) + 2000)
    assert load_preset("artoria", level_scale=1.2).atk == round(base.atk * 1.2)
    eng = engine([s])
    assert eng.party[0].hp == s.max_hp
    path = tmp_path / "s.json"
    path.write_text(json.dumps([raw("Altria Pendragon")]), encoding="utf-8")
    [loaded] = load_servants(path, np_level=2, skill_levels=(1, 6, 10), fou_atk=500)
    assert loaded == parse_servant(raw("Altria Pendragon"), np_level=2, skill_levels=(1, 6, 10), fou_atk=500)


@pytest.mark.parametrize("bad", [
    dict(skill_levels=(0, 1, 1)), dict(skill_levels=(1, 1, 11)), dict(skill_levels=(1, 1)), dict(level_scale=0),
    dict(level_scale=1.3), dict(fou_atk=-1), dict(fou_hp=-1)])
def test_impossible_growth_is_rejected(bad):
    with pytest.raises(ValueError):
        load_preset("artoria", **bad)


# ---------- 2. burn, poison, curse, charm ----------

def drained(*buffs):
    eng = engine([servant(atk=0)], [enemy(atk=0)])
    eng.enemies[0].buffs = list(buffs)
    result = eng.execute_cards(pick(0, 1, 2))
    return 10**8 - eng.enemies[0].hp - result.total_damage


@pytest.mark.parametrize("dot, amp, state", DOTS)
def test_dot_damage_and_amplifier(dot, amp, state):
    assert drained(Buff(dot, 1000, 3)) == 1000 == drained(Buff(E.HP_DRAIN, 1000, 3))
    assert drained(Buff(dot, 1000, 3), Buff(dot, 500, 3)) == 1500
    assert drained(Buff(dot, 1000, 3), Buff(amp, 2.0, 5)) == 3000
    assert drained(Buff(dot, 1000, 3), Buff(amp, 1.0, 5), Buff(amp, 0.5, 5)) == 2500  # amplifiers add up
    assert drained(Buff(dot, 100, 3), Buff(amp, 0.15, 5)) == 115  # no float error
    others = [Buff(o, 1000, 3) for o in (E.HP_DRAIN, E.BURN, E.POISON, E.CURSE) if o is not dot]
    assert drained(*others, Buff(amp, 2.0, 5)) == 3000  # leaves the other kinds alone
    assert drained(Buff(amp, 2.0, 5)) == 0


@pytest.mark.parametrize("dot, amp, state", DOTS)
def test_dots_are_debuffs_with_a_state(dot, amp, state):
    e = enemy()
    assert not e.matches((state,)) and not e.matches(("buffNegativeEffect",))
    e.buffs = [Buff(dot, 500, 3)]
    assert e.matches((state,)) and e.matches((state, "buffNegativeEffect"), need_all=True)
    assert not any(e.matches((s,)) for _, _, s in DOTS if s != state)
    eng = engine([servant(skills=(skill(Effect(dot, 500, 3, T.ONE_ENEMY)), skill(Effect(E.DEBUFF_CLEAR))))])
    eng.enemies[0].buffs = [Buff(E.DEBUFF_IMMUNE, 0, -1, 1)]
    eng.use_skill(0, 0)
    assert not eng.enemies[0].buffs  # the immunity was spent on it
    eng.party[0].buffs = [Buff(dot, 500, 3), Buff(E.ATK_UP, 0.1, 3)]
    eng.use_skill(0, 1)
    assert [b.effect_type for b in eng.party[0].buffs] == [E.ATK_UP]


def test_any_debuff_but_no_buff_counts_as_negative_effect():
    e = enemy()
    for kind in E:
        e.buffs = [Buff(kind, 0.1, 3)]
        assert e.matches(("buffNegativeEffect",)) == (kind in DEBUFFS), kind
    e.buffs = [Buff(E.DEBUFF_RESIST, -0.2, 3, states=("buffNegativeEffect",))]
    assert e.matches(("buffNegativeEffect",))


def test_charm_stops_actions_like_stun():
    eng = engine([servant(skills=(skill(Effect(E.CHARM, 0, 1, T.ONE_ENEMY)),))])
    eng.use_skill(0, 0)
    assert eng.enemies[0].stunned and eng.enemies[0].matches(("buffCharm",))
    assert "[Enemy] e#0 is stunned" in eng.execute_cards(pick(0, 1, 2)).log
    assert not eng.enemies[0].stunned
    eng.party[0].buffs = [Buff(E.CHARM, 0, 1)]
    assert eng.get_valid_skills() == []


def test_atlas_data_tells_the_states_apart():
    found = {}
    for data in atlas():
        s = parse_servant(data)
        for e in [e for k in s.skills for e in k.effects] + [*s.noble_phantasm.pre_effects, *s.noble_phantasm.effects]:
            found.setdefault(e.effect_type, set()).add(s.name)
    assert E.HP_DRAIN not in found
    assert "Yang Guifei" in found[E.BURN] and "Robin Hood" in found[E.POISON] and "Zhuge Liang (Lord El-Melloi II)" in found[E.CURSE]
    assert "Baobhan Sith" in found[E.CURSE_AMP] and "Tomoe Gozen" in found[E.BURN_AMP] and found[E.POISON_AMP]
    assert "Euryale" in found[E.CHARM] and "Chevalier d'Eon" in found[E.BUFF_REMOVAL_RESIST]


def test_data_without_buff_traits_keeps_the_general_types():
    def f(kind, *states):
        return {"funcType": "addState", "funcTargetType": "enemy", "funcTargetTeam": "playerAndEnemy", "functvals": [],
                "funcquestTvals": [], "buffs": [{"type": kind, "ckSelfIndv": [], "ckOpIndv": []} | (
                    {"vals": [{"name": n} for n in states]} if states else {})],
                "svals": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 500}]}
    kinds = lambda *fs: [(e.effect_type, e.states) for e in parse_effects(list(fs), {"enemy": T.ONE_ENEMY}, [])]
    assert kinds(f("reduceHp"), f("donotAct")) == [(E.HP_DRAIN, ()), (E.STUN, ())]
    assert kinds(f("reduceHp", "buffNegativeEffect", "buffCurse", "curse"), f("donotAct", "buffCharm", "buffImmobilize"),
                 f("donotAct", "buffNegativeEffect", "buffBound"), f("downTolerance", "buffNegativeEffect")) == [
        (E.CURSE, ()), (E.CHARM, ()), (E.STUN, ("buffBound",))]  # downTolerance here lacks its ckOpIndv


# ---------- status special attacks ----------

@pytest.mark.parametrize("name, mult, right, wrong", [
    ("Robin Hood", 2.0, E.POISON, E.BURN), ("Yang Guifei", 1.5, E.BURN, E.POISON),
    ("Kama (Avenger)", 1.5, E.CHARM, E.STUN), ("Utsumi Erice (Avenger)", 1.5, E.CURSE, E.BURN),
    ("Charlotte Corday (Caster)", 1.5, E.SKILL_SEAL, E.NP_SEAL), ("Sizuki Soujyuro", 1.5, E.DEF_UP, E.ATK_UP)])
def test_status_special_nps(name, mult, right, wrong):
    skipped = []
    s = parse_servant(raw(name), skipped)
    assert s.noble_phantasm.special_mult == mult and "damageNpStateIndividualFix" not in skipped
    # Value 0: only the state matters. The NP's own effects would change the target, and passives add flat damage.
    s = replace(s, passives=(), noble_phantasm=replace(s.noble_phantasm, pre_effects=(), overcharged=()))
    for seed in range(3):
        plain, off, on = (np_hit(s, buffs, seed=seed) for buffs in ((), [Buff(wrong, 0, 3)], [Buff(right, 0, 3)]))
        assert (plain.special, off.special, on.special) == (False, False, True)
        assert plain.damage == off.damage
        assert on.damage / plain.damage == pytest.approx(mult, rel=1e-3)


def test_bound_state_comes_from_the_buff_itself():
    np_ = parse_servant(raw("Kashin Koji")).noble_phantasm
    assert (np_.special_mult, np_.special_traits) == (1.5, ("buffBound",))
    e = enemy(buffs=[Buff(E.STUN, 0, 1)])
    assert not e.matches(np_.special_traits)
    e.buffs = [Buff(E.STUN, 0, 1, states=("buffBound",))]
    assert e.matches(np_.special_traits)


def test_arjuna_alter_hits_debuffed_enemies_harder():
    arjuna = parse_servant(raw("Arjuna (Alter)"))
    power = next(e for k in arjuna.skills for e in k.effects if e.effect_type is E.POWER_UP)
    assert (power.value, power.versus) == (0.5, ("buffNegativeEffect",))
    eng = engine([arjuna])
    eng.use_skill(0, 0)
    me, foe = eng.party[0], eng.enemies[0]
    assert me.total(E.POWER_UP, foe=foe) == 0
    foe.buffs = [Buff(E.DEF_UP, 0.1, 3)]
    assert me.total(E.POWER_UP, foe=foe) == 0
    for debuff in (E.POISON, E.CURSE, E.STUN, E.ATK_DOWN, E.HP_DRAIN):
        foe.buffs = [Buff(debuff, 0, 3)]
        assert me.total(E.POWER_UP, foe=foe) == 0.5, debuff
    # In damage: the same roll with and without a harmless debuff
    bare = replace(arjuna, passives=(), noble_phantasm=NoblePhantasm("plain", B, 4.0))
    buff = [Buff(E.POWER_UP, 0.5, 3, versus=power.versus)]
    plain, on = np_hit(bare, own_buffs=buff), np_hit(bare, [Buff(E.CURSE, 0, 3)], buff)
    assert not plain.special and on.special and on.damage / plain.damage == pytest.approx(1.5, rel=1e-3)
    # His real NP lowers Buster resistance first, so it turns its own bonus on
    assert np_hit(arjuna, own_buffs=buff).special


@pytest.mark.parametrize("name, state", [
    ("Europa", "buffCharm"), ("Kiyohime", "buffBurn"), ("Jacques de Molay", "buffCurse"), ("Mochizuki Chiyome", "buffCurse")])
def test_other_status_special_buffs_are_read(name, state):
    s = parse_servant(raw(name))
    assert [e.versus for k in s.skills for e in k.effects if e.effect_type is E.POWER_UP and state in e.versus] == [(state,)]


def test_states_nothing_can_cause_stay_reported():
    skipped = []
    parse_servant(raw("Cait Cú MikoCer"), skipped)  # for allies in a state that only a trigger we cannot read gives
    assert {"addStateShort upNpdamage", "gainNp"} <= set(skipped)


# ---------- buff removal resistance ----------

def clear_buffs(resist, seed=0, times=None):
    eng = engine([servant(skills=(skill(Effect(E.BUFF_CLEAR, target=T.ONE_ENEMY)),) * 2)], seed=seed)
    eng.enemies[0].buffs = [Buff(E.ATK_UP, 0.5, 3), Buff(E.DEF_DOWN, 0.1, 3), Buff(E.BUFF_REMOVAL_RESIST, resist, 3, times)]
    return eng, eng.use_skill(0, 0)


def test_buff_removal_resist():
    for seed in range(20):
        eng, log = clear_buffs(1.0, seed)
        assert eng.enemies[0].has(E.ATK_UP) and "    BUFF_CLEAR blocked by e" in log
        eng, _ = clear_buffs(0.0, seed)
        assert [b.effect_type for b in eng.enemies[0].buffs] == [E.DEF_DOWN]
    blocked = sum(clear_buffs(0.3, seed)[0].enemies[0].has(E.ATK_UP) for seed in range(600))
    assert blocked / 600 == pytest.approx(0.3, abs=0.06)


def test_buff_removal_resist_with_a_use_count():
    eng, _ = clear_buffs(1.0, times=1)
    assert eng.enemies[0].has(E.ATK_UP) and not eng.enemies[0].has(E.BUFF_REMOVAL_RESIST)
    eng.use_skill(0, 1)
    assert not eng.enemies[0].has(E.ATK_UP)


# ---------- 3. enemy skills ----------

RAGE = Skill("Rage", 5, (Effect(E.ATK_UP, 0.5, 3),))


def enemy_log(foe, buffs=(), seed=0, turns=1):
    eng = engine(foes=[foe], seed=seed)
    eng.enemies[0].buffs = list(buffs)
    return eng, [x for _ in range(turns) for x in eng.execute_cards(pick(0, 1, 2)).log]


def test_enemy_uses_a_skill_instead_of_attacking():
    eng, log = enemy_log(enemy(skills=(RAGE,), skill_chance=1.0))
    assert "[Enemy Skill] e#0: Rage" in log and "    ATK_UP 0.5 -> e" in log
    assert not any(x.startswith("[Enemy] ") for x in log)
    assert eng.enemies[0].atk_mod == 0.5 and eng.party[0].hp == 10**6
    _, log = enemy_log(enemy(skills=(RAGE,), skill_chance=1.0, max_actions=3))
    assert sum(x.startswith("[Enemy Skill]") for x in log) == 3


@pytest.mark.parametrize("foe, buffs, line", [
    (dict(), [Buff(E.SKILL_SEAL, 0, 3)], "[Enemy] e#0"), (dict(), [Buff(E.STUN, 0, 3)], "[Enemy] e#0 is stunned"),
    (dict(), [Buff(E.CHARM, 0, 3)], "[Enemy] e#0 is stunned"), (dict(skill_chance=0.0), [], "[Enemy] e#0")])
def test_when_enemy_skills_are_not_used(foe, buffs, line):
    _, log = enemy_log(enemy(**(dict(skills=(RAGE,), skill_chance=1.0) | foe)), buffs)
    assert not any("[Enemy Skill]" in x for x in log) and any(x.startswith(line) for x in log)


def test_enemy_np_goes_before_a_skill():
    eng = engine(foes=[enemy(skills=(RAGE,), skill_chance=1.0, charge_max=2)])
    eng.enemies[0].charge = 2
    result = eng.execute_cards(pick(0, 1, 2))
    assert result.enemy_nps == 1 and not any("[Enemy Skill]" in x for x in result.log)


def test_enemy_skill_reaches_its_targets():
    weaken = Skill("Weaken", 5, (Effect(E.DEF_DOWN, 0.2, 3, T.ALL_ENEMIES), Effect(E.CHARGE_DOWN, -1, 0, T.ONE_ALLY),
                                 Effect(E.NP_CHARGE, 50, 0, T.SELF), Effect(E.STAR_LOSS, 5, 0, T.SELF)))
    eng = engine([servant("a"), servant("b")], [enemy(skills=(weaken,), skill_chance=1.0, charge_max=5)])
    eng.execute_cards(pick(0, 1, 2))
    assert all(s.has(E.DEF_DOWN) for s in eng.party) and eng.enemies[0].charge == 2  # one from the skill, one per turn


def test_enemy_skill_chance_and_determinism():
    foe = enemy(skills=(RAGE, Skill("Curse", 5, (Effect(E.CURSE, 100, 3, T.ONE_ENEMY),))), max_actions=3)
    assert foe.skill_chance == 0.25
    logs = [enemy_log(foe, seed=s, turns=10)[1] for s in range(20)]
    assert logs == [enemy_log(foe, seed=s, turns=10)[1] for s in range(20)] and logs[0] != logs[1]
    used = sum("[Enemy Skill]" in x for log in logs for x in log)
    assert used / (20 * 10 * 3) == pytest.approx(0.25, abs=0.06)
    assert all(any(f"#0: {name}" in x for log in logs for x in log) for name in ("Rage", "Curse"))


def test_quest_enemies_bring_their_skills():
    [[moriarty, enigma]] = load_quest(DATA / "quest_shinjuku_moriarty.json")
    assert [k.name for k in moriarty.skills] == ["The Freeshooter EX", "End of the Spider's Web A++", "Evil Charisma A"]
    types = [[e.effect_type for e in k.effects] for k in moriarty.skills]
    assert types == [[E.IGNORE_INVULN, E.CRIT_CHANCE_UP], [E.CHARGE_DOWN, E.NP_DMG_UP, E.CRIT_CHANCE_DOWN], [E.ATK_UP, E.ATK_UP]]
    assert moriarty.skills[1].effects[0].value == -1  # fills its own charge gauge
    assert [[e.effect_type for e in k.effects] for k in enigma.skills] == [[E.NP_LOSS], [E.CHARGE_DOWN], [E.NP_LOSS]]
    party = [SERVANT_POOL[k] for k in ("artoria", "mash", "zhuge_liang")]
    log = []
    eng = engine(party, [moriarty, enigma], seed=5)
    while eng.state == "ongoing" and eng.turn < 30:
        log += eng.execute_cards(pick(0, 1, 2)).log
    assert any(x.startswith("[Enemy Skill] Moriarty#0") for x in log)


def test_enemy_skill_list_and_level():
    base = json.loads((DATA / "quest_shinjuku_moriarty.json").read_text(encoding="utf-8"))["stages"][0]["enemies"][0]
    charisma = base["skills"]["skill3"]
    value = lambda skills: parse_enemy(base | {"skills": skills}).skills[0].effects[0].value
    assert value([charisma]) == value({"skill1": charisma, "skillLv1": 10}) > value({"skill1": charisma, "skillLv1": 1})
    assert parse_enemy(base | {"skills": {}}).skills == parse_enemy({k: v for k, v in base.items() if k != "skills"}).skills == ()


# ---------- 6. skill costs ----------

def test_hakuno_pays_np_for_every_use():
    hakuno = parse_servant(raw("Kishinami Hakuno"))
    sparks = hakuno.skills[0]
    assert (sparks.cooldown, sparks.min_np) == (0, 10)
    assert Effect(E.NP_LOSS, 10) in sparks.effects
    eng = engine([hakuno])
    assert (0, 0) not in eng.get_valid_skills()  # empty gauge
    eng.party[0].np = 35
    uses = 0
    while (0, 0) in eng.get_valid_skills():
        eng.use_skill(0, 0)
        uses += 1
        assert uses < 100
    assert (uses, eng.party[0].np) == (3, 5)
    with pytest.raises(ValueError):
        eng.use_skill(0, 0)
    eng.party[0].np = 10  # the gauge is all it waits for
    assert (0, 0) in eng.get_valid_skills()
    assert [parse_servant(raw("Kishinami Hakuno"), skill_levels=(lv, 1, 1)).skills[0].cooldown for lv in (1, 6, 10)] == [2, 1, 0]


@pytest.mark.parametrize("free", [
    skill(Effect(E.ATK_UP, 0.1, 3), cooldown=0),
    skill(Effect(E.ATK_UP, 0.1, 3), cooldown=0, min_np=10),  # needs NP but takes none
    skill(Effect(E.NP_LOSS, 10), Effect(E.NP_CHARGE, 20), cooldown=0, min_np=10),  # gives more than it takes
    skill(Effect(E.STAR_LOSS, 5), Effect(E.STAR_GAIN, 5), cooldown=0, min_stars=5),
], ids=["no cost", "not paid", "refunded", "stars refunded"])
def test_zero_cooldown_without_a_real_cost_works_once_a_turn(free):
    eng = engine([servant(skills=(free,))])
    for _ in range(2):
        eng.party[0].np = 50
        give_stars(eng, 20)
        eng.use_skill(0, 0)
        assert eng.get_valid_skills() == []
        eng.execute_cards(pick(0, 1, 2))
    eng.party[0].np = 50
    give_stars(eng, 20)
    assert eng.get_valid_skills() == [(0, 0)]


def test_zero_cooldown_star_cost():
    eng = engine([servant(skills=(skill(Effect(E.STAR_LOSS, 8), cooldown=0, min_stars=8),))])
    give_stars(eng, 20)
    left = []
    while eng.get_valid_skills():
        eng.use_skill(0, 0)
        left.append(held_stars(eng))
    assert left == [12, 4]


def test_real_star_and_np_conditions():
    semiramis = parse_servant(raw("Semiramis"))
    assert semiramis.skills[2].min_stars == 8
    eng = engine([semiramis])
    give_stars(eng, 7)
    assert (0, 2) not in eng.get_valid_skills()
    give_stars(eng, 10)
    eng.use_skill(0, 2)
    assert held_stars(eng) == 2 and eng.party[0].cooldowns[2] == semiramis.skills[2].cooldown
    assert parse_servant(raw("Elisabeth Báthory (Brave)")).skills[2].min_np == 50
    needs = [s.name for s in map(parse_servant, atlas()) for k in s.skills if k.min_np or k.min_stars]
    assert len(needs) == 11


# ---------- 7. demerits and healing received ----------

def all_effects(name):
    s = parse_servant(raw(name))
    return [e for k in s.skills for e in k.effects] + [*s.noble_phantasm.pre_effects, *s.noble_phantasm.effects, *s.passives]


def cast(*effects, buffs=(), foe_buffs=(), seed=0, hp=None, party=None, **kw):
    """Servant 0 uses one skill made of these effects."""
    eng = engine([servant(skills=(skill(*effects),), **kw), *(party or [])], seed=seed)
    eng.party[0].buffs, eng.enemies[0].buffs = list(buffs), list(foe_buffs)
    eng.party[0].hp = hp or eng.party[0].hp
    return eng, eng.use_skill(0, 0)


def kinds(unit):
    return [b.effect_type for b in unit.buffs]


def test_lethal_hp_loss_can_defeat_but_the_safe_one_cannot():
    for kind, left in ((E.HP_LOSS, 1), (E.HP_LOSS_LETHAL, 0)):
        for hp in (999, 1000):
            eng, _ = cast(Effect(kind, 1000), hp=hp)
            assert eng.party[0].hp == left
        eng, _ = cast(Effect(kind, 1000), hp=1001)
        assert eng.party[0].hp == 1
    eng, _ = cast(Effect(E.HP_LOSS_LETHAL, 1000), hp=500)
    assert not eng.party[0].alive and eng.execute_cards(pick(0, 1, 2)).state == "lose"


def test_lethal_hp_loss_triggers_guts():
    eng, log = cast(Effect(E.HP_LOSS_LETHAL, 1000), Effect(E.ATK_UP, 0.2, 3), hp=500, buffs=[Buff(E.GUTS, 2000, 3, 1)])
    assert eng.party[0].hp == 2000 and kinds(eng.party[0]) == [E.ATK_UP]
    assert "    GUTS 2000 -> s" in log
    # Without Guts the later effects have nobody to reach
    eng, _ = cast(Effect(E.HP_LOSS_LETHAL, 1000), Effect(E.ATK_UP, 0.2, 3), hp=500)
    assert eng.party[0].buffs == []


def test_lethal_hp_loss_on_enemies():
    hit = skill(Effect(E.HP_LOSS_LETHAL, 1000, target=T.ONE_ENEMY))
    eng = engine([servant(skills=(hit,) * 2)], [enemy(max_hp=800), enemy(max_hp=5000)])
    eng.use_skill(0, 0)
    assert not eng.enemies[0].alive and eng.target_idx == 1
    eng = engine([servant(skills=(hit,) * 2)], [enemy(max_hp=800, break_bars=(5000,))])
    eng.use_skill(0, 0)  # breaks the bar at once
    assert (eng.enemies[0].hp, eng.enemies[0].break_bars_remaining) == (5000, 0)
    eng = engine([servant(skills=(hit,))], [enemy(max_hp=800)])
    eng.enemies[0].buffs = [Buff(E.GUTS, 300, 3, 1)]
    eng.use_skill(0, 0)
    assert eng.enemies[0].hp == 300


@pytest.mark.parametrize("name, loss", [
    ("Nikola Tesla", 500), ("Don Quixote", 1000), ("Cleopatra", 1000), ("Jing Ke", 1000),
    ("Hassan of the Shining Star", 1000), ("Eric Bloodaxe", 1000)])
def test_real_lethal_np_demerits(name, loss):
    assert [e.value for e in all_effects(name) if e.effect_type is E.HP_LOSS_LETHAL] == [loss]
    for hp, alive in ((loss, False), (loss + 1, True)):
        s = parse_servant(raw(name))
        np_ = s.noble_phantasm
        only_loss = tuple(e for e in np_.effects if e.effect_type is E.HP_LOSS_LETHAL)  # no healing, no Guts
        s = replace(s, passives=(), noble_phantasm=replace(np_, pre_effects=(), effects=only_loss, overcharged=()))
        eng = engine([s, servant()], [enemy(atk=0)])
        eng.party[0].np, eng.party[0].hp = 100, hp
        eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
        assert eng.party[0].alive is alive


def test_zero_hp_loss_is_neither_applied_nor_reported():
    skipped = []
    s = parse_servant(raw("Medb (Saber)"), skipped)
    assert "lossHp" not in skipped and all(e.effect_type is not E.HP_LOSS_LETHAL for e in s.noble_phantasm.effects)


@pytest.mark.parametrize("name, cost", [("Van Gogh (Miner)", 10), ("Semiramis", 8), ("Astraea", 5)])
def test_real_star_loss(name, cost):
    s = parse_servant(raw(name))
    [(k, value)] = [(k, e.value) for k, sk in enumerate(s.skills) for e in sk.effects if e.effect_type is E.STAR_LOSS]
    assert value == cost
    s = replace(s, skills=(skill(Effect(E.STAR_LOSS, value)),))
    for held, left in ((20, 20 - cost), (cost, 0), (3, 0)):  # never below 0
        eng = engine([s])
        give_stars(eng, held)
        eng.use_skill(0, 0)
        assert held_stars(eng) == left and all(c.stars >= 0 for c in eng.hand)


def test_star_loss_in_an_np_takes_only_stars_already_made():
    def stars(*effects):
        s = servant(star_rate=0.0, deck=(Q,) * 5, noble_phantasm=NoblePhantasm("np", B, effects=effects))
        eng = engine([s], seed=1)
        eng.party[0].np = 100
        return eng.execute_cards([CardChoice("np", 0), *pick(0, 1)]).stars_gained
    plain = stars()
    assert plain > 0 and stars(Effect(E.STAR_LOSS, 50)) == plain  # the cards come after it
    assert stars(Effect(E.STAR_GAIN, 10), Effect(E.STAR_LOSS, 4)) == plain + 6


def test_charge_increase_demerit():
    assert Effect(E.CHARGE_DOWN, -1, target=T.ONE_ENEMY) in all_effects("Tamamo-no-Mae (Lancer)")
    eng = engine([servant(skills=(skill(Effect(E.CHARGE_DOWN, -1, target=T.ONE_ENEMY)),) * 3)], [enemy(charge_max=2)])
    charges = []
    for k in range(3):
        eng.use_skill(0, k)
        charges.append(eng.enemies[0].charge)
    assert charges == [1, 2, 2]  # full is full


def test_np_damage_down():
    s = servant()
    plain, down, both = (np_hit(s, own_buffs=b).damage for b in (
        [], [Buff(E.NP_DMG_DOWN, 0.3, 3)], [Buff(E.NP_DMG_DOWN, 0.3, 3), Buff(E.NP_DMG_UP, 0.5, 3)]))
    assert down / plain == pytest.approx(0.7, rel=1e-3) and both / plain == pytest.approx(1.2, rel=1e-3)
    assert np_hit(s, own_buffs=[Buff(E.NP_DMG_DOWN, 5.0, 3)]).damage >= 0

    def taken(*buffs, charge=1):
        eng = engine(foes=[enemy(charge_max=1, atk=5000)])
        eng.enemies[0].charge, eng.enemies[0].buffs = charge, list(buffs)
        eng.execute_cards(pick(0, 1, 2))
        return 10**6 - eng.party[0].hp
    assert taken(Buff(E.NP_DMG_DOWN, 0.5, 3)) / taken() == pytest.approx(0.5, rel=1e-3)
    assert taken(Buff(E.NP_DMG_DOWN, 0.5, 3), charge=0) == taken(charge=0)  # not its normal attacks


def test_critical_damage_down():
    def hit(crit, *buffs):
        eng = engine([servant(deck=(A,) * 5)])  # a Buster chain would add damage of its own
        eng.party[0].buffs = list(buffs)
        give_stars(eng, 50 if crit else 0)
        a = eng.execute_cards(pick(0, 1, 2)).attacks[0]
        assert a.crit is crit
        return a.damage
    down, up = Buff(E.CRIT_DMG_DOWN, 0.2, 3), Buff(E.CRIT_DMG_UP, 0.5, 3)
    assert hit(True, down) / hit(True) == pytest.approx(0.8, rel=1e-3)
    assert hit(True, down, up) / hit(True) == pytest.approx(1.3, rel=1e-3)
    assert hit(False, down) == hit(False)

    def taken(*buffs):
        eng = engine(foes=[enemy(crit_rate=1.0, atk=5000)])
        eng.enemies[0].buffs = list(buffs)
        eng.execute_cards(pick(0, 1, 2))
        return 10**6 - eng.party[0].hp
    assert taken(Buff(E.CRIT_DMG_DOWN, 0.5, 3)) / taken() == pytest.approx(0.5, rel=1e-3)


def test_star_drop_down():
    def stars(*buffs):
        eng = engine([servant(star_rate=1.0, deck=(A,) * 5)])  # one star per hit, plus nothing random
        eng.enemies[0].star_mod = 0.0
        eng.party[0].buffs = list(buffs)
        return eng.execute_cards(pick(0, 1, 2)).attacks[0].stars
    assert stars() == 2
    assert stars(Buff(E.STAR_DROP_DOWN, 1.0, 3)) == 0 == stars(Buff(E.STAR_DROP_DOWN, 9.0, 3))
    assert stars(Buff(E.STAR_DROP_DOWN, 1.0, 3), Buff(E.STAR_DROP_UP, 1.0, 3)) == 2


@pytest.mark.parametrize("buffs, rate", [
    ([], 1), ([(E.HEAL_UP, 0.5)], 1.5), ([(E.HEAL_DOWN, 0.3)], 0.7), ([(E.HEAL_UP, 1.0), (E.HEAL_UP, 0.5)], 2.5),
    ([(E.HEAL_UP, 0.5), (E.HEAL_DOWN, 0.5)], 1), ([(E.HEAL_DOWN, 0.6), (E.HEAL_DOWN, 0.6)], 0)])
def test_healing_received_scales_heals_and_regen(buffs, rate):
    buffs = [Buff(kind, value, 3) for kind, value in buffs]
    eng, _ = cast(Effect(E.HEAL, 1000), buffs=buffs, hp=5000)
    assert eng.party[0].hp == 5000 + round(1000 * rate)
    eng = engine([servant()], [enemy(atk=0)])
    for unit in (eng.party[0], eng.enemies[0]):
        unit.hp, unit.buffs = 5 * 10**5, [Buff(E.HP_REGEN, 1000, 3), *(replace(b) for b in buffs)]
    result = eng.execute_cards(pick(0, 1, 2))
    assert eng.party[0].hp == 5 * 10**5 + round(1000 * rate)
    assert eng.enemies[0].hp == 5 * 10**5 - result.total_damage + round(1000 * rate)


def test_healing_received_counts_on_the_healed_unit_only():
    heal = Effect(E.HEAL, 1000, target=T.ALL_ALLIES)
    eng = engine([servant(skills=(skill(heal, Effect(E.MAX_HP_UP, 2000, 3)),)), servant("b", max_hp=5000)])
    eng.party[0].buffs = [Buff(E.HEAL_UP, 1.0, 3)]
    eng.party[0].hp, eng.party[1].hp = 1000, 4500
    eng.use_skill(0, 0)
    assert eng.party[0].hp == 1000 + 2000 + 2000  # max HP up is not a heal
    assert eng.party[1].hp == 5000  # and never above the maximum


@pytest.mark.parametrize("name, effect", [
    ("Meltryllis", Effect(E.NP_DMG_DOWN, 0.5, 1, T.ALL_ENEMIES)), ("Meltryllis", Effect(E.NP_DMG_DOWN, 0.5, 1, T.OTHER_ALLIES)),
    ("Brynhild", Effect(E.NP_DMG_DOWN, 0.3, 1, T.ONE_ENEMY)), ("Gilgamesh (Child)", Effect(E.CRIT_DMG_DOWN, 0.5, 1, T.ALL_ENEMIES)),
    ("Yan Qing", Effect(E.CRIT_DMG_DOWN, 0.2, 3, T.ONE_ENEMY)),
    ("Antonio Salieri", Effect(E.STAR_DROP_DOWN, 0.2, 3, T.ALL_ALLIES, 5.0)),
    ("Ibaraki-Douji (Lancer)", Effect(E.STAR_DROP_DOWN, 0.5, 3, T.SELF, 5.0)),
    ("Asclepius", Effect(E.HEAL_UP, 1.0, 3, T.ALL_ALLIES)), ("Nero Claudius (Caster)", Effect(E.HEAL_UP, 0.1, -1)),
    ("Louhi", Effect(E.HEAL_DOWN, 0.5, 5, T.ALL_ENEMIES)), ("Queen of Sheba", Effect(E.HEAL_DOWN, 0.3, 3, T.ONE_ENEMY))])
def test_real_demerits_are_read(name, effect):
    assert effect in all_effects(name)


@pytest.mark.parametrize("kind", [E.NP_DMG_DOWN, E.CRIT_DMG_DOWN, E.STAR_DROP_DOWN, E.HEAL_DOWN])
def test_new_downs_are_debuffs(kind):
    down = Effect(kind, 0.2, 3, T.ONE_ENEMY)
    eng, log = cast(down, foe_buffs=[Buff(E.DEBUFF_IMMUNE, 0, -1, 1)])
    assert eng.enemies[0].buffs == [] and f"    {kind.value} blocked by e" in log
    eng, _ = cast(down, foe_buffs=[Buff(E.DEBUFF_RESIST, 1.0, 3)])
    assert not eng.enemies[0].has(kind)
    eng, _ = cast(Effect(E.DEBUFF_CLEAR), buffs=[Buff(kind, 0.2, 3), Buff(E.HEAL_UP, 0.2, 3)])
    assert kinds(eng.party[0]) == [E.HEAL_UP]


# ---------- 8. partial removal ----------

BUFFS = [E.ATK_UP, E.BUSTER_UP, E.NP_DMG_UP, E.CRIT_DMG_UP, E.POWER_UP, E.DAMAGE_PLUS, E.SURE_HIT, E.IGNORE_INVULN,
         E.DEF_UP, E.DAMAGE_CUT, E.EVADE, E.INVULN, E.SPECIAL_INVULN, E.GUTS, E.TAUNT, E.NP_REGEN, E.DEBUFF_RESIST]
ILLS = [E.BURN, E.POISON, E.CURSE, E.CHARM, E.STUN, E.ATK_DOWN, E.DEF_DOWN, E.NP_DMG_DOWN, E.SKILL_SEAL, E.NP_SEAL, E.BURN_AMP]
OFFENSE, DEFENSE = BUFFS[:8], BUFFS[8:13]


def sub_state(*names, team="playerAndEnemy", **vals):
    """The effect Atlas data for "remove buffs with these traits" is read as."""
    skipped = []
    found = parse_effects([{"funcType": "subState", "funcTargetType": "enemy", "funcTargetTeam": team, "functvals": [],
                            "funcquestTvals": [], "buffs": [], "traitVals": [{"name": n} for n in names],
                            "svals": [{"Rate": 1000} | vals]}], {"enemy": T.ONE_ENEMY}, skipped)
    assert len(found) + len(skipped) == 1
    return found[0] if found else None


@pytest.mark.parametrize("names, gone", [
    (["buffBurn"], [E.BURN]), (["buffPoison"], [E.POISON]), (["buffCurse"], [E.CURSE]), (["buffCharm"], [E.CHARM]),
    (["buffStun"], [E.STUN]), (["buffImmobilize"], [E.CHARM, E.STUN]), (["buffMentalEffect"], [E.CHARM]),
    (["buffPoison", "buffCurse", "buffBurn"], [E.BURN, E.POISON, E.CURSE]), (["buffDecreaseDamage"], [E.ATK_DOWN, E.NP_DMG_DOWN]),
    (["buffBurn", "burnEffectivenessUp"], [E.BURN, E.BURN_AMP]), (["skillSeal"], [E.SKILL_SEAL]),
    (["buffAtkUp"], [E.ATK_UP]), (["buffDefUp"], [E.DEF_UP]), (["buffEvade"], [E.EVADE]), (["buffInvincible"], [E.INVULN]),
    (["buffEvadeAndInvincible"], [E.EVADE, E.INVULN]), (["buffGuts"], [E.GUTS]), (["buffSureHit"], [E.SURE_HIT]),
    (["buffIncreaseDamage"], OFFENSE), (["buffIncreaseDefence"], DEFENSE),
    (["buffPositiveEffect"], BUFFS), (["buffNegativeEffect"], ILLS)], ids="+".join)
def test_removal_by_trait(names, gone):
    eng, log = cast(sub_state(*names), foe_buffs=[Buff(kind, 0.1, 3) for kind in BUFFS + ILLS])
    assert kinds(eng.enemies[0]) == [kind for kind in BUFFS + ILLS if kind not in gone]
    shown = "" if names[0] in ("buffPositiveEffect", "buffNegativeEffect") else f"({'/'.join(names)})"
    assert any(f"_CLEAR{shown} " in line for line in log)


def test_removal_leaves_passives_and_unknown_states_are_reported():
    eng, _ = cast(sub_state("buffIncreaseDamage"), foe_buffs=[Buff(E.ATK_UP, 0.1, -1, passive=True), Buff(E.ATK_UP, 0.2, 3)])
    assert [b.value for b in eng.enemies[0].buffs] == [0.1]
    for names in (["normalAokoBuff"], ["buffBurn", "manuscriptComplete"], ["buffBurn", "buffAtkUp"], []):
        assert sub_state(*names) is None
    assert sub_state("normalAokoBuff", Value=10, Value2=0) is None is sub_state("buffGuts", Value=1, Value2=0)


def test_removal_with_a_limit_takes_the_newest():
    foe_buffs = [Buff(E.GUTS, v, 3, 1) for v in (100, 200, 300)] + [Buff(E.ATK_UP, 0.1, 3)]
    for limit, left in ((1, [100, 200]), (2, [100]), (0, []), (9, [])):
        eng, _ = cast(sub_state("buffGuts", Value=0, Value2=limit), foe_buffs=[replace(b) for b in foe_buffs])
        assert [b.value for b in eng.enemies[0].buffs] == [*left, 0.1]
    eng, _ = cast(sub_state("buffPositiveEffect", Value=0, Value2=1), foe_buffs=[replace(b) for b in foe_buffs])
    assert kinds(eng.enemies[0]) == [E.GUTS] * 3


def test_partial_removal_respects_buff_removal_resist():
    def left(effect, resist, seed=0, times=None, extra=(E.EVADE, E.CURSE)):
        eng, _ = cast(effect, seed=seed, foe_buffs=[*(Buff(k, 0.1, 3) for k in extra), Buff(E.BUFF_REMOVAL_RESIST, resist, 3, times)])
        return kinds(eng.enemies[0])
    evade, curse = sub_state("buffEvade"), sub_state("buffCurse")
    for seed in range(20):
        assert left(evade, 1.0, seed) == [E.EVADE, E.CURSE, E.BUFF_REMOVAL_RESIST]
        assert left(evade, 0.0, seed) == [E.CURSE, E.BUFF_REMOVAL_RESIST]
        assert left(curse, 1.0, seed) == [E.EVADE, E.BUFF_REMOVAL_RESIST]  # only protects buffs
    blocked = sum(E.EVADE in left(evade, 0.3, seed) for seed in range(600))
    assert blocked / 600 == pytest.approx(0.3, abs=0.06)
    assert left(evade, 1.0, times=1) == [E.EVADE, E.CURSE]
    assert left(evade, 1.0, times=1, extra=[E.CURSE]) == [E.CURSE, E.BUFF_REMOVAL_RESIST]  # nothing to protect
    assert left(sub_state("buffEvade", Rate=5000), 1.0) == [E.CURSE, E.BUFF_REMOVAL_RESIST]  # 500% - 100%


def test_other_ways_to_stop_a_unit_are_not_stuns():
    asleep = Buff(E.STUN, 0, 1, states=("buffMentalEffect", "buffSleep"))
    bound, stun = Buff(E.STUN, 0, 1, states=("buffBound",)), Buff(E.STUN, 0, 1)
    for name, gone in (("buffStun", [stun]), ("buffMentalEffect", [asleep]), ("buffBound", [bound]), ("buffImmobilize", [asleep, bound, stun])):
        eng, _ = cast(sub_state(name), foe_buffs=[asleep, bound, stun])
        assert eng.enemies[0].buffs == [b for b in (asleep, bound, stun) if b not in gone]


def test_debuff_versions_of_buffs_do_not_count_as_buffs():
    down = Buff(E.DEATH_RESIST, -0.5, 3, states=("buffDeathResistDown", "buffDecreaseDefence", "buffNegativeEffect"))
    eng, _ = cast(sub_state("buffIncreaseDefence"), foe_buffs=[down, Buff(E.DEATH_RESIST, 0.5, 3)])
    assert eng.enemies[0].buffs == [down]
    eng, _ = cast(sub_state("buffDecreaseDefence"), foe_buffs=[down, Buff(E.DEATH_RESIST, 0.5, 3)])
    assert [b.value for b in eng.enemies[0].buffs] == [0.5]


@pytest.mark.parametrize("name, effect", [
    ("Altera", Effect(E.BUFF_CLEAR, target=T.ALL_ENEMIES, removes=("buffIncreaseDefence",))),
    ("Lakshmi Bai", Effect(E.BUFF_CLEAR, target=T.ALL_ENEMIES, removes=("buffIncreaseDamage",))),
    ("Enkidu", Effect(E.BUFF_CLEAR, target=T.ONE_ENEMY, removes=("buffEvade",))),
    ("Tenochtitlan", Effect(E.BUFF_CLEAR, target=T.ALL_ENEMIES, times=1, removes=("buffGuts",))),
    ("Medea (Lily)", Effect(E.DEBUFF_CLEAR, target=T.ALL_ALLIES, removes=("buffPoison",))),
    ("David", Effect(E.DEBUFF_CLEAR, target=T.ALL_ALLIES, removes=("buffMentalEffect",))),
    ("Habetrot", Effect(E.DEBUFF_CLEAR, target=T.ONE_ALLY, needs=("genderFemale",), removes=("buffPoison", "buffCurse", "buffBurn"))),
    ("Mecha Eli-chan", Effect(E.BUFF_CLEAR, probability=5.0, removes=("buffIncreaseDefence",)))])
def test_real_partial_removals_are_read(name, effect):
    assert effect in all_effects(name)


def test_only_servant_mechanics_are_left_unread():
    left, lost = [], {"lossHp", "hastenNpturn"}
    for data in atlas():
        skipped = []
        parse_servant(data, skipped)
        left += [data["name"]] * skipped.count("subState")
        assert lost.isdisjoint(skipped)
        assert not any(x.split()[-1] in ("downNpdamage", "downCriticaldamage", "downCriticalpoint", "upGainHp", "downGainHp") for x in skipped)
    assert left == ["Aozaki Aoko"]  # part of her transformation


def test_zhuge_liang_preset_curse_matches_the_na_data():
    def curse(s):
        return [e for e in s.noble_phantasm.effects if e.effect_type in (E.CURSE, E.HP_DRAIN)]
    preset, na = SERVANT_POOL["zhuge_liang"], parse_servant(raw("Zhuge Liang (Lord El-Melloi II)"))
    assert curse(preset) == curse(na) == [Effect(E.CURSE, 1000, 6, T.ALL_ENEMIES, 1.5)]


def test_replay_page_has_a_label_for_every_effect():
    page = (Path(__file__).parents[1] / "simulator" / "data" / "replay_template.html").read_text(encoding="utf-8")
    table = page[page.index("const EFFECT = {"):page.index("const BAD")]
    assert [kind.value for kind in E if f" {kind.value}:[" not in table] == ["ORDER_CHANGE"]


# ---------- triggered effects ----------

def triggered(kind, *effects, turns=3, **kw):
    return Buff(kind, 0, turns, sub_effects=effects, **kw)


def hand_of(eng, card_type, crit=False):
    """Every hand card becomes this card of the first servant, so the turn is predictable."""
    eng.hand = [replace(c, servant_idx=0, card_type=card_type, stars=10 if crit else 0) for c in eng.hand]


def lines(result, start):
    return [x for x in result.log if x.startswith(start)]


def count(unit, kind):
    return sum(b.effect_type is kind for b in unit.buffs)


def test_before_attack_trigger_already_helps_the_attack_that_ran_it():
    up, idle = Effect(E.NP_DMG_UP, 1.0, 1), Effect(E.HEAL_UP, 1.0, 1)  # both draw the same random numbers
    for kind, factor in ((E.TRIGGER_BEFORE_ATTACK, 2), (E.TRIGGER_ON_ATTACK, 1)):
        plain, buffed = (np_hit(servant(), own_buffs=[triggered(kind, e)]).damage for e in (idle, up))
        assert buffed == pytest.approx(factor * plain, abs=2)


def test_after_attack_trigger_helps_the_next_attack():
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_ATTACK, Effect(E.DEF_DOWN, 0.1, 3, T.ONE_ENEMY))]
    hand_of(eng, B)
    log = eng.execute_cards(pick(0, 1, 2)).log
    order = [x.split()[0] for x in log if x.startswith(("[Card]", "[Trigger]"))]
    assert order == ["[Card]", "[Trigger]"] * 4  # three cards and the Extra attack
    assert eng.enemies[0].def_mod == pytest.approx(-0.4)


def test_after_attack_buff_is_not_used_up_by_the_attack_that_gave_it():
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_ATTACK, Effect(E.ATK_UP, 0.2, 5, times=1), times=1)]
    eng.party[0].np = 100
    hand_of(eng, B)
    eng._use_np(0, TurnResult(1, 0, np_gained=[0.0], np_gained_defending=[0.0]), 0)
    assert kinds(eng.party[0]) == [E.ATK_UP]


@pytest.mark.parametrize("card, crit, limits, runs", [
    (B, False, dict(card=B), 3), (Q, False, dict(card=B), 0),
    (B, True, dict(on=("criticalHit",)), 3), (B, False, dict(on=("criticalHit",)), 0),
    (B, False, dict(on=("faceCard",)), 4), (B, False, dict(on=("cardNP",)), 0),
    (B, False, dict(on=("cardBuster", "cardArts")), 3), (B, False, dict(times=2), 2),
    (B, False, dict(versus=("buffBurn",)), 0),
])
def test_attack_trigger_conditions(card, crit, limits, runs):
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_ATTACK, Effect(E.NP_CHARGE, 1), **limits)]
    hand_of(eng, card, crit)
    assert len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")) == runs


def test_versus_trigger_runs_against_the_right_state():
    eng = engine([servant()])
    eng.enemies[0].buffs = [Buff(E.BURN, 100, 3)]
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_ATTACK, Effect(E.NP_CHARGE, 1), versus=("buffBurn",))]
    hand_of(eng, B)
    assert len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")) == 4


def test_np_triggers_run_once_per_enemy_but_cost_one_use():
    aoe = NoblePhantasm("np", B, 0.1, True)
    eng = engine([servant(noble_phantasm=aoe)], [enemy(name=n) for n in "abc"])
    each = triggered(E.TRIGGER_ON_ATTACK, Effect(E.DEF_DOWN, 0.1, 3, T.ONE_ENEMY), Effect(E.ATK_UP, 0.1, 3, once=True), times=2)
    single = triggered(E.TRIGGER_ON_ATTACK, Effect(E.CRIT_DMG_UP, 0.1, 3), once=True)
    face_only = triggered(E.TRIGGER_ON_ATTACK, Effect(E.HEAL_UP, 1, 3), on=("faceCard",))
    eng.party[0].buffs = [each, single, face_only]
    eng.party[0].np = 100
    eng._use_np(0, TurnResult(1, 0, np_gained=[0.0], np_gained_defending=[0.0]), 0)
    assert [count(e, E.DEF_DOWN) for e in eng.enemies] == [1, 1, 1]
    assert [count(eng.party[0], k) for k in (E.ATK_UP, E.CRIT_DMG_UP, E.HEAL_UP)] == [1, 1, 0]
    assert each.times == 1


def test_trigger_chance():
    def runs(chance):
        total = 0
        for seed in range(50):
            eng = engine([servant()], seed=seed)
            eng.party[0].buffs = [Buff(E.TRIGGER_ON_ATTACK, chance, 3, sub_effects=(Effect(E.NP_CHARGE, 1),))]
            hand_of(eng, B)
            total += len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]"))
        return total
    assert runs(0) == runs(1.0) == 200 and 60 < runs(0.4) < 100


@pytest.mark.parametrize("own", [[], [Buff(E.EVADE, 0, -1)]])
def test_on_hit_trigger_runs_for_hits_and_dodged_attacks(own):
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_HIT, Effect(E.CRIT_DMG_UP, 0.1, 3), Effect(E.DEF_DOWN, 0.1, 3, T.ONE_ENEMY)), *own]
    log = eng.execute_cards(pick(0, 1, 2)).log
    assert [i for i, x in enumerate(log) if x.startswith("[Trigger]")] == [next(i for i, x in enumerate(log) if x.startswith("[Enemy]")) + 1]
    assert count(eng.party[0], E.CRIT_DMG_UP) == count(eng.enemies[0], E.DEF_DOWN) == 1


def test_on_hit_trigger_needs_a_survivor():
    for guts, runs in ((False, 0), (True, 1)):
        eng = engine([servant(max_hp=10), servant("b")], [enemy(atk=10**6)])
        eng.party[0].buffs = [triggered(E.TRIGGER_ON_HIT, Effect(E.STAR_GAIN, 10)), Buff(E.TAUNT, 0, 3)] + [Buff(E.GUTS, 5, 3, 1)] * guts
        assert len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")) == runs


def test_buffs_from_the_enemy_turn_keep_every_player_turn():
    """Three turns given while being hit are three player turns, although such buffs normally end half a turn early."""
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_HIT, Effect(E.ATK_UP, 0.1, 3), times=1)]
    active = []
    for _ in range(5):
        active.append(eng.party[0].atk_mod > 0)
        eng.execute_cards(pick(0, 1, 2))
    assert active == [False, True, True, True, False]


def test_enemies_trigger_too():
    eng = engine([servant()])
    eng.enemies[0].buffs = [triggered(E.TRIGGER_ON_HIT, Effect(E.ATK_DOWN, 0.1, 5, T.ONE_ENEMY), times=1),
                            triggered(E.TRIGGER_BEFORE_ATTACK, Effect(E.ATK_UP, 0.1, 5)),
                            triggered(E.TRIGGER_ON_ATTACK, Effect(E.POISON, 100, 5, T.ONE_ENEMY))]
    eng.execute_cards(pick(0, 1, 2))
    assert (count(eng.party[0], E.ATK_DOWN), count(eng.party[0], E.POISON), count(eng.enemies[0], E.ATK_UP)) == (1, 1, 1)


def test_guts_trigger_in_the_enemy_turn_and_from_a_demerit():
    def ready(**kw):
        eng = engine([servant(max_hp=1000, **kw)], [enemy(atk=10**6)])
        eng.party[0].buffs = [Buff(E.GUTS, 500, 5, 1), triggered(E.TRIGGER_ON_GUTS, Effect(E.NP_CHARGE, 50), Effect(E.STAR_GAIN, 20))]
        return eng
    eng = ready()
    log = eng.execute_cards(pick(0, 1, 2)).log
    hit = next(i for i, x in enumerate(log) if "(GUTS)" in x)
    assert log[hit + 1] == "[Trigger] s: TRIGGER_ON_GUTS"
    assert eng.party[0].hp == 500 and eng.party[0].np >= 50 and held_stars(eng) >= 20
    eng = ready(skills=(skill(Effect(E.HP_LOSS_LETHAL, 5000)),))
    eng.use_skill(0, 0)
    assert (eng.party[0].hp, eng.party[0].np, held_stars(eng)) == (500, 50, 20)


def test_guts_trigger_stays_quiet_without_guts_and_works_for_enemies():
    eng = engine([servant(max_hp=1000), servant("b")], [enemy(atk=10**6)])
    eng.party[0].buffs = [Buff(E.TAUNT, 0, 3), triggered(E.TRIGGER_ON_GUTS, Effect(E.ATK_UP, 0.2, 3, T.ALL_ALLIES))]
    assert not lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")
    eng = engine([servant()], [enemy(max_hp=10)])
    eng.enemies[0].buffs = [Buff(E.GUTS, 10**8, 3, 1), triggered(E.TRIGGER_ON_GUTS, Effect(E.DEF_UP, 0.2, 5))]
    eng.enemies[0].max_hp = 10**8
    eng.execute_cards(pick(0, 1, 2))
    assert eng.enemies[0].alive and count(eng.enemies[0], E.DEF_UP) == 1


def test_death_trigger_runs_once():
    eng = engine([servant(max_hp=1000), servant("b")], [enemy(atk=10**6)])
    eng.party[0].buffs = [Buff(E.TAUNT, 0, 3), triggered(E.TRIGGER_ON_DEATH, Effect(E.HEAL_UP, 0.5, 5, T.ALL_ALLIES), Effect(E.STAR_GAIN, 20))]
    assert len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")) == 1
    assert not eng.party[0].alive and count(eng.party[1], E.HEAL_UP) == 1 and held_stars(eng) >= 20
    eng = engine([servant()], [enemy(name="a", max_hp=1), enemy(name="b")])
    eng.enemies[0].buffs = [triggered(E.TRIGGER_ON_DEATH, Effect(E.DEF_DOWN, 0.2, 5, T.ALL_ALLIES))]
    log = eng.execute_cards(pick(0, 1, 2)).log + eng.execute_cards(pick(0, 1, 2)).log
    assert sum(x.startswith("[Trigger]") for x in log) == 1 and count(eng.enemies[1], E.DEF_DOWN) == 1


def test_delayed_effect_goes_off_when_its_turns_run_out():
    """Ishtar: attack up in the next turn, and only then."""
    delayed = Effect(E.TRIGGER_DELAYED, 0, 1, sub_effects=(Effect(E.ATK_UP, 0.5, 1),))
    eng = engine([servant(skills=(skill(delayed),))])
    eng.use_skill(0, 0)
    seen = []
    for _ in range(3):
        seen.append(eng.party[0].atk_mod)
        eng.execute_cards(pick(0, 1, 2))
    assert seen == [0, 0.5, 0] and eng.party[0].buffs == []


def test_delayed_effect_waits_for_all_its_turns_and_can_be_removed():
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_DELAYED, Effect(E.STUN, 0, 1), turns=3)]
    stunned = []
    for _ in range(5):
        stunned.append(eng.party[0].stunned)
        eng.execute_cards(pick(0, 1, 2))
    assert stunned == [False, False, False, True, False]
    eng = engine([servant(skills=(skill(Effect(E.DEBUFF_CLEAR)),))])
    eng.party[0].buffs = [triggered(E.TRIGGER_DELAYED, Effect(E.STUN, 0, 1), turns=1, states=("buffNegativeEffect",))]
    eng.use_skill(0, 0)
    assert not lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")


def test_delayed_death_can_end_the_battle_or_a_wave():
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_DELAYED, Effect(E.FORCE_DEATH, probability=5.0), turns=1)]
    assert eng.execute_cards(pick(0, 1, 2)).state == "lose"
    eng = engine([servant()])
    eng.enemies[0].buffs = [triggered(E.TRIGGER_DELAYED, Effect(E.FORCE_DEATH, probability=5.0), turns=1)]
    result = eng.execute_cards(pick(0, 1, 2))
    assert result.wave_cleared and result.state == "win"
    eng = engine([servant()], [enemy(break_bars=(5000,))])  # one bar of two
    eng.enemies[0].buffs = [triggered(E.TRIGGER_DELAYED, Effect(E.HP_LOSS_LETHAL, 10**9), turns=1)]
    result = eng.execute_cards(pick(0, 1, 2))
    assert not result.wave_cleared and result.state == "ongoing" and eng.enemies[0].hp == 5000


def test_turn_end_stun_costs_the_next_enemy_turn():
    """Terror: rolled at the end of the enemy's turn, one stun at most."""
    eng = engine([servant()])
    eng.enemies[0].buffs = [triggered(E.TRIGGER_TURN_END, Effect(E.STUN, 0, 1), times=1)]
    acted = [not lines(eng.execute_cards(pick(0, 1, 2)), "[Enemy] e#0 is stunned") for _ in range(3)]
    assert acted == [True, False, True]


def test_turn_end_trigger_runs_only_in_the_holders_own_turn():
    eng = engine([servant()])
    eng.party[0].buffs = [triggered(E.TRIGGER_TURN_END, Effect(E.STAR_GAIN, 10))]
    assert [len(lines(eng.execute_cards(pick(0, 1, 2)), "[Trigger]")) for _ in range(4)] == [1, 1, 1, 0]


def test_triggers_from_atlas_data():
    def found(name):
        return [e for e in all_effects(name) if e.sub_effects]
    assert found("Ishtar") == [Effect(E.TRIGGER_DELAYED, 0, 1, probability=5, states=("buffAtkUp",), sub_effects=(Effect(E.ATK_UP, 0.5, 1),))]
    assert found("Heracles") == [Effect(E.TRIGGER_ON_GUTS, 0, 5, sub_effects=(Effect(E.BUSTER_UP, 0.2, 5),))]
    assert found("Senji Muramasa") == [Effect(E.TRIGGER_ON_ATTACK, 0, 3, on=("faceCard",), sub_effects=(Effect(E.NP_CHARGE, 10),))]
    assert found("Gareth") == [Effect(E.TRIGGER_ON_HIT, 0, 3, sub_effects=(Effect(E.ATK_UP, 0.2, 5, times=1),))]
    assert found("Okita Souji") == [Effect(E.TRIGGER_BEFORE_ATTACK, 0, 1, on=("faceCard",), states=("buffIncreaseDamage",),
                                            sub_effects=(Effect(E.ATK_UP, 0.2, 1),))]
    assert [e.on for e in found("Katsushika Hokusai (Saber)")] == [("criticalHit",)]
    assert [e.versus for e in found("Kiyohime")] == [("buffBurn",)]
    [terror] = found("Astolfo (Saber)")
    assert (terror.effect_type, terror.value, terror.times, terror.target) == (E.TRIGGER_TURN_END, 0.4, 1, T.ALL_ENEMIES)
    drain, sleep = found("Oberon")
    assert drain.sub_effects == (Effect(E.NP_LOSS, 20),) and (E.STUN, -1) in [(e.effect_type, e.turns) for e in sleep.sub_effects]
    # Level of the triggered skill follows the level of the skill that gives it
    low = parse_servant(raw("Ishtar"), skill_levels=(1, 1, 1))
    assert [e.sub_effects[0].value for s in low.skills for e in s.effects if e.sub_effects] == [0.3]


def test_unread_parts_of_triggers_are_reported():
    skipped = []
    parse_servant(raw("Barghest"), skipped)  # "defence down if the removal worked"
    assert not [x for x in skipped if ">" in x]
    [trigger] = [e for k in parse_servant(raw("Barghest")).skills for e in k.effects if any(s.after_func for s in e.sub_effects)]
    assert [(e.effect_type, e.after_func, e.after_who) for e in trigger.sub_effects][1:] == [
        (E.BUFF_CLEAR, None, "any"), (E.DEF_DOWN, 2, "same")]
    skipped = []
    parse_servant(raw("Aŋra Mainiiu"), skipped)
    assert "addStateShort reflectionFunction" in skipped and "addState delayFunction" not in skipped


def test_most_na_triggers_are_read():
    found, unread = [], []
    for data in atlas():
        skipped = []
        s = parse_servant(data, skipped)
        unread += [x for x in skipped if x.endswith(("Function", "MainOnly", "ExecuteSelf")) and ">" not in x]
        found += [e for e in (*(e for k in s.skills for e in k.effects), *s.noble_phantasm.pre_effects,
                              *s.noble_phantasm.effects, *s.passives) if e.sub_effects]
    assert (len(found), len(unread)) == (158, 18)
    assert all(e.effect_type.value.startswith("TRIGGER_") for e in found)


# ---------- NPs with a variable multiplier ----------

@pytest.mark.parametrize("hp, mult", [(10000, 6.0), (5000, 9.0), (100, 11.94)])
def test_low_hp_np(hp, mult):
    """6.0 at full HP, up to 6.0 more: 100%, 50% and 1% HP."""
    def damage(np_, hp):
        eng = engine([servant(max_hp=10000, noble_phantasm=np_)])
        eng.party[0].hp = hp
        eng.party[0].np = 100
        eng._use_np(0, r := TurnResult(1, 0, np_gained=[0.0], np_gained_defending=[0.0]), 0)
        return r.attacks[0].damage
    assert damage(NoblePhantasm("np", B, 6.0, hp_low_mult=6.0), hp) == pytest.approx(damage(NoblePhantasm("np", B, mult), hp), abs=1)


def test_low_hp_np_uses_the_current_max_hp():
    s = servant(max_hp=10000, noble_phantasm=NoblePhantasm("np", B, 6.0, hp_low_mult=6.0))
    eng = engine([s])
    eng.party[0].buffs = [Buff(E.MAX_HP_UP, 10000, 3)]
    assert eng._hp_low_bonus(eng.party[0], 6.0) == pytest.approx(3.0)


@pytest.mark.parametrize("name, base, bonus", [
    ("Anne Bonny & Mary Read (Archer)", 6, [6, 6, 6, 6, 6]), ("Aśvatthāman", 6, [6, 7, 8, 9, 10]),
    ("Anne Bonny & Mary Read", 16, [12, 14, 16, 18, 20]), ("Hijikata Toshizo", 8, [8, 9, 10, 11, 12])])
def test_real_low_hp_nps(name, base, bonus):
    skipped = []
    np_ = parse_servant(raw(name), skipped).noble_phantasm
    assert np_.damage_mult == base and [np_.at_overcharge(n).hp_low_mult for n in range(1, 6)] == bonus
    assert "damageNpHpratioLow" not in skipped


@pytest.mark.parametrize("name, state, per_state", [
    ("Baobhan Sith", E.CURSE, 0.1), ("Locusta", E.POISON, 0.15), ("Monte Cristo", E.BURN, 0.1)])
def test_nps_that_count_states(name, state, per_state):
    def hit(n):
        attacker = replace(parse_servant(raw(name)), passives=())
        attacker = replace(attacker, noble_phantasm=replace(attacker.noble_phantasm, pre_effects=()))
        return np_hit(attacker, foe_buffs=[Buff(state, 1, 5) for _ in range(n)])
    plain = hit(0)
    assert not plain.special
    for n in (1, 3, 10, 15):  # counts ten at most
        assert hit(n).damage / plain.damage == pytest.approx(1 + per_state * min(n, 10), rel=1e-3) and hit(n).special


def test_enemy_nps_use_the_same_variable_multipliers():
    def damage(hp=None, own=(), **kw):
        eng = engine([servant(max_hp=10**8)], [enemy(max_hp=1000, charge_max=1, charge=1, np_mult=2.0, **kw)])
        eng.enemies[0].hp, eng.party[0].buffs = hp or 1000, list(own)
        eng._enemy_hit(eng.enemies[0], 0, 0, True, A, False, r := TurnResult(1, 0, np_gained_defending=[0.0]))
        return 10**8 - eng.party[0].hp
    assert damage(500, np_hp_low_mult=2.0) == pytest.approx(damage() * 1.5, abs=2)
    state = dict(np_special_traits=("buffCurse",), np_special_per_state=0.1, np_special_state_limit=10)
    assert damage(own=[Buff(E.CURSE, 1, 3)] * 5, **state) == pytest.approx(damage() * 1.5, abs=2)


# ---------- Jeanne d'Arc (Alter) preset ----------

def test_jeanne_alter_preset_curse_matches_the_na_data():
    def curse(np_):
        return [e for e in np_.effects if e.effect_type in (E.CURSE, E.HP_DRAIN)]
    preset, na = SERVANT_POOL["jeanne_alter"].noble_phantasm, parse_servant(raw("Jeanne d'Arc (Alter)")).noble_phantasm
    for level in range(1, 6):
        assert curse(preset.at_overcharge(level)) == curse(na.at_overcharge(level)) == [
            Effect(E.CURSE, 500 * level, 5, T.ONE_ENEMY)]


# ---------- everything together ----------

def test_features_cover_the_new_effects():
    for kind in (E.BURN, E.POISON, E.CURSE, E.HP_LOSS_LETHAL):
        assert effect_features((Effect(kind, 1000, 3, T.ONE_ENEMY),)).max(axis=0)[0] == pytest.approx(0.1)
    for kind in (E.NP_DMG_DOWN, E.CRIT_DMG_DOWN, E.STAR_DROP_DOWN, E.HEAL_UP, E.HEAL_DOWN):
        assert effect_features((Effect(kind, 0.3, 3, T.ONE_ENEMY),)).max(axis=0)[0] == pytest.approx(0.3)


def test_random_battles_with_real_servants_and_enemy_skills():
    """Growth, states and enemy skills mixed: no crash, no impossible value, same result for the same seed."""
    def play(seed):
        rng = np.random.default_rng(seed)
        party = [parse_servant(atlas()[i], skill_levels=rng.integers(1, 11, 3).tolist(), fou_atk=1000, fou_hp=1000,
                               level_scale=float(rng.uniform(0.3, 1.25))) for i in rng.integers(0, len(atlas()), 5)]
        donor = parse_servant(atlas()[rng.integers(len(atlas()))])  # its skills are also valid enemy skills
        foes = [enemy(name=f"e{i}", max_hp=150000, atk=6000, charge_max=3, max_actions=2, skills=donor.skills, skill_chance=0.5)
                for i in range(3)]
        eng, history = engine([parse_servant(raw("Kishinami Hakuno")), *party], foes, seed), []
        for _ in range(40):
            if eng.state != "ongoing":
                break
            for _ in range(200):
                usable = eng.get_valid_actions()["skills"]
                if not usable or rng.random() < 0.2:
                    break
                eng.use_skill(*usable[rng.integers(len(usable))])
            else:
                pytest.fail("skills never run out")
            cards = eng.get_valid_cards()
            history.append(eng.execute_cards([cards[i] for i in rng.permutation(len(cards))[:3]]))
            for u in (*eng.party, *eng.reserve, *eng.enemies):
                assert 0 <= u.hp <= u.effective_max_hp
            assert all(np.isfinite(s.np) and 0 <= s.np <= s.max_np for s in eng.party) and 0 <= held_stars(eng) <= 50
        return history
    for seed in range(25):
        assert play(seed) == play(seed)


# ---------- append skills ----------

def test_append_levels_follow_the_game_data():
    assert [append2_np(lv) for lv in range(11)] == [0, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20]
    assert [append5_uses(lv) for lv in range(11)] == [0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 3]
    s = load_preset("artoria", append2_level=3, append5_level=7)
    assert (s.append2_level, s.append5_level) == (3, 7)
    assert replace(s, append2_level=0, append5_level=0) == SERVANT_POOL["artoria"]  # locked by default
    for bad in (-1, 11, 2.5):
        for key in ("append2_level", "append5_level"):
            with pytest.raises(ValueError, match="append"):
                load_preset("artoria", **{key: bad})


@pytest.mark.parametrize("append2, ce, np_level, expected", [
    (0, None, 1, 0), (1, None, 1, 10), (9, None, 1, 18), (10, None, 1, 20),
    (10, "golden_sumo", 1, 70), (10, "kaleidoscope", 1, 100),
    (10, "kaleidoscope_mlb", 1, 100), (10, "kaleidoscope_mlb", 2, 120),  # NP1 stops at 100%
])
def test_append2_starting_np_stacks_with_the_ce(append2, ce, np_level, expected):
    s = servant(append2_level=append2, np_level=np_level)
    eng = engine([equip_ce(s, ce) if ce else s])
    assert eng.party[0].np == expected
    assert s.np == 0


@pytest.mark.parametrize("level, expected", [(0, [5, 5, 5]), (1, [4, 5, 5]), (6, [4, 4, 5]), (10, [4, 4, 4])])
def test_append5_shortens_one_skill_per_charge(level, expected):
    eng = engine([servant(skills=(skill(),) * 3, append5_level=level), servant("other", skills=(skill(),))])
    for k in range(3):
        eng.use_skill(0, k)
    eng.use_skill(1, 0)
    assert eng.party[0].cooldowns == expected
    assert eng.party[1].cooldowns == [5]  # only its owner


def test_append5_counts_each_skill_once_and_starts_anew_every_battle():
    s = servant(skills=(skill(cooldown=2), skill(cooldown=1), skill(cooldown=0)), append5_level=10)
    eng = engine([s])
    for k in range(3):
        eng.use_skill(0, k)
    # Nothing to shorten at one turn or none, so those skills keep their charges
    assert eng.party[0].cooldowns == [1, 1, 1] and eng.party[0].append5_used_skills == {0}
    eng.execute_cards(pick(0, 1, 2))
    eng.use_skill(0, 0)
    assert eng.party[0].cooldowns[0] == 2 and eng.party[0].append5_uses_left == 2
    eng.reset([s], [[enemy()]], 0)
    assert eng.party[0].append5_uses_left == 3 and eng.party[0].append5_used_skills == set()
    assert s.append5_used_skills == set()


def buster_loop(append5_level):
    """Arcueid and two Koyanskayas of Light up to turn 3, one wave per turn; no reserve and no Mystic Code."""
    arcueid = parse_servant(raw("Archetype: EARTH"), append5_level=append5_level)
    koyan = parse_servant(raw("Koyanskaya of Light"))
    eng = BattleEngine()
    eng.reset([arcueid, koyan, koyan], [[enemy(name=f"w{w}e{i}", max_hp=hp, atk=5000, charge_max=5) for i in range(3)]
                                        for w, hp in enumerate((15000, 20000, 25000))], seed=0)
    arc = eng.party[0]
    s2_cooldown = arc.skills[1].cooldown
    assert s2_cooldown == 7

    def np_clears_the_wave():
        wave = eng.wave_idx
        result = eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
        assert result.wave == wave and result.wave_cleared
        assert len(result.attacks) == 3 and all(a.is_np and a.actor_idx == 0 for a in result.attacks)

    eng.use_skill(0, 1)
    assert arc.np == 100 and arc.cooldowns[1] == s2_cooldown - (append5_level > 0)
    eng.use_skill(1, 2, 0)  # Buster +50% for all three turns
    np_clears_the_wave()

    assert arc.np < 100
    for k in (1, 2):
        eng.use_skill(k, 0, 0)  # NP +50%, cooldowns -2
    assert arc.np >= 100 and arc.cooldowns[1] == s2_cooldown - (append5_level > 0) - 1 - 4
    np_clears_the_wave()
    assert (eng.turn, eng.wave_idx, eng.state) == (3, 2, "ongoing")
    return eng, np_clears_the_wave


def test_arcueid_double_koyanskaya_three_turn_loop():
    eng, np_clears_the_wave = buster_loop(append5_level=1)
    arc = eng.party[0]
    assert arc.cooldowns[1] == 0 and arc.np < 100
    eng.use_skill(0, 1)
    assert arc.np == 100 and arc.cooldowns[1] == 7  # the only charge went on turn 1
    eng.use_skill(0, 0)  # ATK +30%, enemy DEF -20%
    np_clears_the_wave()
    assert eng.state == "win" and eng.turn - 1 <= 3


def test_the_loop_needs_append5():
    eng, _ = buster_loop(append5_level=0)
    assert eng.party[0].cooldowns[1] == 1 and (0, 1) not in eng.get_valid_skills()
    assert CardChoice("np", 0) not in eng.get_valid_cards()


def test_cooldown_reduction_has_its_own_observation_channel():
    down = _encode_effects((Effect(E.COOLDOWN_DOWN, 2, 0, T.ONE_ALLY),))
    assert down[10] == pytest.approx(2 / 3) and down[12] == 1 and np.count_nonzero(down) == 2
    assert _encode_effects((Effect(E.COOLDOWN_DOWN, 1, 0, T.ALL_ALLIES),))[[4, 10, 11, 13]] == pytest.approx([0, 1 / 3, 1, 0])
    charge = _encode_effects((Effect(E.CHARGE_DOWN, 1, 0, T.ONE_ENEMY),))
    assert charge[[10, 12, 13]].tolist() == [1, 0, 1]
    assert not _encode_effects((Effect(E.COOLDOWN_DOWN, -1, 0, T.SELF),)).any()  # longer cooldowns are no reduction

    koyan_s1 = _encode_effects(parse_servant(raw("Koyanskaya of Light")).skills[0].effects)
    assert koyan_s1[[4, 10, 13]] == pytest.approx([0.5, 2 / 3, 0])
    # No servant mixes the two meanings of the channel in one skill
    for s in map(parse_servant, atlas()):
        for sk in s.skills:
            if any(e.effect_type is E.COOLDOWN_DOWN for e in sk.effects):
                assert _encode_effects(sk.effects)[13] == 0, (s.name, sk.name)


def test_env_append_prob():
    def appends(prob, seeds=12):
        env, found = FGOSimEnv(append_prob=prob), []
        for seed in range(seeds):
            obs, _ = env.reset(seed=seed)
            assert obs.shape == (OBS_DIM,) == (338,)
            found += [(s.append2_level, s.append5_level, s.np) for s in (*env.eng.party, *env.eng.reserve)]
        return found
    assert set(appends(0.0)) == {(0, 0, 0)}
    always = appends(1.0)
    assert {(a2, gauge) for a2, _, gauge in always} == {(10, 20)}
    assert {a5 for _, a5, _ in always} == set(range(1, 11))
    assert {(a2 > 0, a5 > 0) for a2, a5, _ in appends(0.5)} == {(x, y) for x in (True, False) for y in (True, False)}
    assert appends(0.5) == appends(0.5)

    own = load_preset("artoria", append2_level=1, append5_level=2)  # levels already set are kept
    env = FGOSimEnv(custom_party=[own] * 3, append_prob=1.0)
    env.reset(seed=0)
    assert [(s.append2_level, s.append5_level) for s in env.eng.party] == [(1, 2)] * 3


# ---------- critical chance of attackers ----------

def by_number(n):
    return next(d for d in atlas() if d["collectionNo"] == n)


def crits_taken(resist, chance=0.5, turns=60):
    eng = engine([servant(max_hp=10**9)], [enemy(crit_rate=chance)])
    if resist:
        eng.party[0].buffs = [Buff(E.CRIT_CHANCE_RESIST, resist, -1)]
    return sum(" CRIT" in line for _ in range(turns)
               for line in eng.execute_cards(pick(0, 1, 2)).log if line.startswith("[Enemy]"))


def test_crit_chance_resist_lowers_the_chance_of_attackers():
    assert crits_taken(0) > crits_taken(0.3) > 0
    assert crits_taken(0.5) == 0 == crits_taken(0.9)
    assert crits_taken(0.2, chance=1.2) == 60  # subtracted, not multiplied


def test_crit_chance_resist_only_protects_its_holder():
    eng = engine([servant("a", max_hp=10**9), servant("b", max_hp=10**9)], [enemy(crit_rate=1.0)])
    eng.party[0].buffs = [Buff(E.CRIT_CHANCE_RESIST, 1.0, -1)]
    crits = {"a": set(), "b": set()}
    for _ in range(30):
        for line in eng.execute_cards(pick(0, 1, 2)).log:
            if line.startswith("[Enemy]"):
                crits[line.split(" -> ")[1][0]].add(" CRIT" in line)
    assert crits == {"a": {False}, "b": {True}}


def test_crit_chance_resist_is_read_from_atlas():
    found = [(s.name, e.value, e.turns, e.target) for s in map(parse_servant, atlas())
             for e in [*s.passives, *(e for k in s.skills for e in k.effects), *s.noble_phantasm.effects]
             if e.effect_type is E.CRIT_CHANCE_RESIST]
    assert len(found) == 18
    assert {("Zenobia", 0.3, 3, T.ALL_ALLIES), ("Morgan", 0.2, -1, T.SELF)} <= set(found)


# ---------- command card type change ----------

def hand_types(eng, idx=0):
    return {c.card_type for c in eng.hand if c.servant_idx == idx}


def test_card_change_turns_the_users_cards_for_one_turn():
    eng = engine([servant("a", skills=(skill(Effect(E.CARD_CHANGE, 0, 1, card=B)),)), servant("b"), servant("c")])
    before = list(eng.hand)
    eng.use_skill(0, 0)
    assert [c.card_type for c in eng.hand] == [B if c.servant_idx == 0 else c.card_type for c in before]
    assert [(c.servant_idx, c.deck_idx) for c in eng.hand] == [(c.servant_idx, c.deck_idx) for c in before]
    seen = list(eng.hand)
    for _ in range(2):
        eng.execute_cards(pick(0, 1, 2))
        seen += eng.hand
    # The deck itself was never touched: apart from the first hand every card has its real type
    assert all(c.card_type is eng.party[c.servant_idx].deck[c.deck_idx] for c in seen[5:])
    assert sorted((c.servant_idx, c.deck_idx) for c in seen) == [(i, k) for i in range(3) for k in range(5)]


def test_card_change_lasts_as_long_as_the_buff():
    eng = engine([servant(skills=(skill(Effect(E.CARD_CHANGE, 0, 2, card=A)),))])
    eng.use_skill(0, 0)
    assert hand_types(eng) == {A}
    eng.execute_cards(pick(0, 1, 2))
    assert hand_types(eng) == {A}
    eng.execute_cards(pick(0, 1, 2))
    assert hand_types(eng) == {A, B, Q}


def test_artoria_s2_makes_every_card_a_buster():
    s = parse_servant(raw("Altria Pendragon"))
    [change] = [e for e in s.skills[1].effects if e.effect_type is E.CARD_CHANGE]
    assert (change.card, change.turns, change.target) == (B, 1, T.SELF)
    eng = engine([s])
    assert hand_types(eng) == {B, A, Q}
    eng.use_skill(0, 1)
    assert hand_types(eng) == {B}
    result = eng.execute_cards(pick(0, 1, 2))
    assert [a.card_type for a in result.attacks] == [B, B, B, EX]
    assert "[Chain] Buster chain" in result.log
    assert hand_types(eng) == {B, A, Q}
    # Buster hit counts and Buster buffs count for the changed cards
    eng = engine([replace(s, deck=(Q,) * 5)], [enemy()])
    eng.use_skill(0, 1)
    changed = eng.execute_cards(pick(0, 1, 2)).attacks[0]
    eng = engine([replace(s, deck=(B,) * 5)], [enemy()])
    eng.use_skill(0, 1)
    assert changed == eng.execute_cards(pick(0, 1, 2)).attacks[0]


def test_durga_turns_her_cards_into_arts():
    eng = engine([parse_servant(raw("Durgā"))])
    eng.use_skill(0, 2)
    assert hand_types(eng) == {A}


def test_card_change_leaves_with_order_change():
    from simulator.mystic_codes import MYSTIC_CODES
    eng = BattleEngine()
    changer = servant("a", skills=(skill(Effect(E.CARD_CHANGE, 0, 1, card=B)),))
    eng.reset([changer, servant("b"), servant("c"), servant("d", deck=(Q,) * 5)], [[enemy()]], 0, MYSTIC_CODES["combat_uniform"])
    assert hand_types(eng)
    eng.use_skill(0, 0)
    eng.order_change(0, 0)
    assert hand_types(eng) == {Q}


# ---------- NP type change ----------

def test_emiya_s3_switches_the_np_to_arts_for_one_turn():
    s = parse_servant(raw("Emiya"))
    own, [arts] = s.noble_phantasm, s.np_variants
    assert (own.card_type, own.damage_mult) == (B, 4.0) and (arts.card_type, arts.damage_mult) == (A, 6.0)
    assert arts.hits == own.hits and arts.ignore_def and len(arts.overcharged) == 4
    eng = engine([s])
    assert eng.get_np_choices(0, 2) == [own, arts] and eng.get_np_choices(0, 0) == []
    eng.use_skill(0, 2)
    assert eng.party[0].noble_phantasm is arts
    assert eng.get_state_snapshot()["party"][0]["np_card"] == "A"
    eng.party[0].np = 100
    result = eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
    assert result.attacks[0].card_type is A and result.attacks[0].np_gain > 0
    assert eng.party[0].noble_phantasm is own
    assert s.noble_phantasm is own  # the template is never touched


def test_np_choice_can_keep_the_own_np():
    s = parse_servant(raw("Emiya"))
    eng = engine([s])
    eng.use_skill(0, 2, np_choice=0)
    assert eng.party[0].noble_phantasm is s.noble_phantasm and eng.party[0].cooldowns[2] > 0
    for bad in (-1, 2):
        with pytest.raises(ValueError, match="no NP choice"):
            engine([s]).use_skill(0, 2, np_choice=bad)
    with pytest.raises(ValueError, match="no NP choice"):
        engine([s]).use_skill(0, 0, np_choice=0)


def test_space_ishtar_can_pick_any_card_type():
    s = parse_servant(raw("Space Ishtar"), np_level=5)
    assert [(n.card_type, n.is_aoe) for n in (s.noble_phantasm, *s.np_variants)] == [(A, True), (B, True), (Q, True)]
    for choice, card in ((None, B), (0, A), (1, B), (2, Q)):
        eng = engine([s])
        eng.use_skill(0, 1, np_choice=choice)
        cards = []
        for _ in range(4):
            cards.append(eng.party[0].noble_phantasm.card_type)
            eng.execute_cards(pick(0, 1, 2))
        assert cards == [card] * 3 + [A], choice  # 3 turns
    # Every variant follows the NP level
    low = parse_servant(raw("Space Ishtar"))
    assert all(a.damage_mult > b.damage_mult for a, b in zip(s.np_variants, low.np_variants))


def test_np_changes_without_another_card_type_keep_the_np_by_default():
    barghest, dubai = parse_servant(raw("UDK-Barghest")), parse_servant(raw("BB Dubai"))
    assert (barghest.noble_phantasm.is_aoe, barghest.np_variants[0].is_aoe) == (True, False)
    assert barghest.np_variants[0].damage_mult > barghest.noble_phantasm.damage_mult
    assert dubai.noble_phantasm.damage_mult > 0 == dubai.np_variants[0].damage_mult  # attack / defence type
    for s in (barghest, dubai):
        for choice, expected in ((None, s.noble_phantasm), (1, s.np_variants[0])):
            eng = engine([s])
            eng.use_skill(0, 2, np_choice=choice)
            assert eng.party[0].noble_phantasm is expected


def test_np_change_ends_when_the_buff_is_removed():
    s = parse_servant(raw("Space Ishtar"))
    eng = engine([replace(s, skills=(s.skills[1], skill(Effect(E.BUFF_CLEAR))))])
    eng.use_skill(0, 0)
    assert eng.party[0].noble_phantasm.card_type is B
    eng.use_skill(0, 1)
    assert eng.party[0].noble_phantasm is s.noble_phantasm


def test_np_change_without_known_variants_is_reported():
    skipped = []
    s = parse_servant(raw("Emiya") | {"collectionNo": 0}, skipped)
    assert s.np_variants == () and "addStateShort tdTypeChange" in skipped
    assert not any(e.effect_type is E.NP_CHANGE for k in s.skills for e in k.effects)


def test_the_emiya_preset_has_the_np_change_too():
    s = SERVANT_POOL["emiya"]
    assert [n.card_type for n in (s.noble_phantasm, *s.np_variants)] == [B, A]


# ---------- shuffling, blocking and locking cards ----------

def ids(cards):
    return sorted((c.servant_idx, c.deck_idx) for c in cards)


FULL_DECK = [(i, k) for i in range(3) for k in range(5)]


def test_shuffle_deals_from_the_full_deck_and_keeps_the_stars():
    eng = engine([servant(n, skills=(skill(Effect(E.CARD_SHUFFLE)),)) for n in "abc"])
    eng.execute_cards(pick(0, 1, 2))  # five cards are gone from the deck now
    give_stars(eng, 23)
    eng.use_skill(0, 0)
    assert held_stars(eng) == 23 and eng.stars == 0
    assert len(eng.hand) == 5 and ids(eng.hand + eng._deck) == FULL_DECK
    hands = {tuple(ids(e.hand)) for seed in range(20) for e in [engine([servant(n) for n in "abc"], seed=seed)]
             if e._shuffle_cards() is None}
    assert len(hands) > 10


def test_shuffle_is_a_mystic_code_skill():
    from simulator.mystic_codes import MYSTIC_CODES
    eng = BattleEngine()
    eng.reset([servant(n) for n in "abc"], [[enemy()]], 0, MYSTIC_CODES["mages_association"])
    before = ids(eng.hand)
    eng.use_master_skill(2)
    assert ids(eng.hand) != before and ids(eng.hand + eng._deck) == FULL_DECK
    eng.use_master_skill(1, 1)
    assert [s.np for s in eng.party] == [0, 20, 0]


def test_blocked_cards_are_not_dealt_once():
    ciel = parse_servant(raw("Mysterious Executor C.I.E.L"))
    for seed in range(5):
        eng = engine([ciel, servant("b"), servant("c")], seed=seed)
        eng.use_skill(0, 2)
        assert ids(eng.hand) == [(0, k) for k in range(5)]
        assert not any(s.has(E.NO_CARDS) for s in eng.party)
        eng.execute_cards(pick(0, 1, 2))
        assert {c.servant_idx for c in eng.hand} <= {1, 2}


def test_artoria_ruler_blocks_the_chosen_ally():
    s = parse_servant(raw("Altria Pendragon (Ruler)"))
    for seed in range(5):
        eng = engine([s, servant("b"), servant("c")], seed=seed)
        eng.use_skill(0, 1, 2)
        assert {c.servant_idx for c in eng.hand} <= {0, 1}
    eng = engine([s])  # no effect with one servant on the field
    eng.use_skill(0, 1, 0)
    assert len(eng.hand) == 5


def test_bb_locks_the_hand_for_three_turns():
    bb = parse_servant(by_number(220))  # the summer one
    eng = engine([bb, servant("b"), servant("c")])
    eng.use_skill(0, 2)
    first, hands = eng.hand, []
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
        hands.append(eng.hand)
    same = lambda hand: [(c.servant_idx, c.deck_idx, c.card_type) for c in hand]
    assert same(hands[0]) == same(hands[1]) == same(first) != same(hands[2])
    assert held_stars(eng) >= 0 and ids(first + eng.hand + eng._deck) == FULL_DECK


@pytest.mark.parametrize("how", ["shuffle", "order change", "death"])
def test_the_lock_breaks_when_cards_or_party_change(how):
    from simulator.mystic_codes import MYSTIC_CODES
    lock = skill(Effect(E.CARD_LOCK, 0, 3))
    eng = BattleEngine()
    eng.reset([servant("a", skills=(lock, skill(Effect(E.CARD_SHUFFLE)))), servant("b"), servant("c"), servant("d")],
              [[enemy(atk=0)]], 0, MYSTIC_CODES["combat_uniform"])
    eng.use_skill(0, 0)
    if how == "shuffle":
        eng.use_skill(0, 1)
    elif how == "order change":
        eng.order_change(1, 0)
    else:
        eng.party[1].hp = 0
        eng.execute_cards(pick(0, 1, 2))
        assert eng.party[1].name == "d"
    assert not any(s.has(E.CARD_LOCK) for s in (*eng.party, *eng.reserve))


# ---------- effects that depend on critical stars ----------

@pytest.mark.parametrize("stars, tiers", [(0, 0), (9, 0), (10, 1), (25, 2), (50, 5)])
def test_star_thresholds_of_van_gogh_miner(stars, tiers):
    eng = engine([parse_servant(raw("Van Gogh (Miner)"))])
    give_stars(eng, stars)
    log = eng.use_skill(0, 2)
    assert eng.party[0].total(E.CRIT_DMG_UP) == pytest.approx(0.3 * tiers)
    assert sum("needs at least" in line for line in log) == 5 - tiers
    assert eng.party[0].has(E.EVADE) and eng.party[0].total(E.CRIT_CHANCE_RESIST) == 0.3


def test_star_thresholds_of_calamity_jane():
    s = parse_servant(raw("Calamity Jane"))
    assert [e.min_stars for e in s.skills[2].effects] == [0, 10, 20, 30, 40, 50]
    for stars, np, evade in ((49, 0, True), (50, 20, True), (29, 0, False)):
        eng = engine([s, servant("b")])
        give_stars(eng, stars)
        eng.use_skill(0, 2, 1)
        assert (eng.party[1].np, eng.party[1].has(E.EVADE)) == (np, evade)


def test_hakuno_gains_stars_only_below_fifty():
    s = parse_servant(raw("Kishinami Hakuno"))
    [gain] = [e for e in s.skills[0].effects if e.effect_type is E.STAR_GAIN]
    assert (gain.value, gain.max_stars) == (10, 49)
    for stars, after in ((0, 10), (39, 49), (50, 50)):
        eng = engine([s, servant("b"), servant("c")])
        eng.party[0].np = 20
        give_stars(eng, stars)
        eng.use_skill(0, 0)
        assert (held_stars(eng), eng.party[0].np) == (after, 10)


def test_star_conditions_count_stars_from_the_same_skill():
    eng = engine([servant(skills=(skill(Effect(E.STAR_GAIN, 10), Effect(E.ATK_UP, 0.1, 3, min_stars=10)),
                                  skill(Effect(E.STAR_LOSS, 10), Effect(E.DEF_UP, 0.1, 3, min_stars=10))))])
    eng.use_skill(0, 0)
    eng.use_skill(0, 1)
    assert eng.party[0].has(E.ATK_UP) and not eng.party[0].has(E.DEF_UP)


def test_star_conditions_are_only_read_from_servant_skills():
    f = {"funcType": "gainNp", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [],
         "traitVals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": 1000, "StarHigher": 10}]}
    skipped = []
    assert parse_effects([f], {"self": T.SELF}, skipped) == [] and skipped == ["gainNp"]
    [e] = parse_effects([f], {"self": T.SELF}, [], star_conditions=True)
    assert e.min_stars == 10


# ---------- resistance, immunity and success rates of one kind of state ----------

def cast_on_enemy(effect, foe_buffs=(), own_buffs=(), foe=None, seed=0, **kw):
    """The enemy after a servant used a skill with this effect on it."""
    eng = engine([servant(skills=(skill(effect),), **kw)], [foe or enemy()], seed)
    eng.party[0].buffs += own_buffs
    eng.enemies[0].buffs += foe_buffs
    eng.use_skill(0, 0)
    return eng.enemies[0]


CHARM_IT, BURN_IT = (Effect(kind, 1, 3, T.ONE_ENEMY) for kind in (E.CHARM, E.BURN))


def test_immunity_to_one_state_only_stops_that_state():
    immune = Buff(E.DEBUFF_IMMUNE, 0, 3, 1, versus=("buffCharm",))
    e = cast_on_enemy(CHARM_IT, [replace(immune)])
    assert not e.stunned and not e.has(E.DEBUFF_IMMUNE)  # its one use is spent
    e = cast_on_enemy(BURN_IT, [replace(immune)])
    assert e.has(E.BURN) and e.has(E.DEBUFF_IMMUNE)  # not touched by other debuffs


@pytest.mark.parametrize("about, hits", [(("buffCharm",), CHARM_IT), (("buffMentalEffect",), CHARM_IT), (("buffBurn",), BURN_IT),
                                         (("buffPoison", "buffBurn"), BURN_IT)])
def test_resistance_and_success_rate_of_one_state(about, hits):
    other = BURN_IT if hits is CHARM_IT else CHARM_IT
    kind = hits.effect_type
    assert not cast_on_enemy(hits, [Buff(E.DEBUFF_RESIST, 1.0, 3, versus=about)]).has(kind)
    assert cast_on_enemy(other, [Buff(E.DEBUFF_RESIST, 1.0, 3, versus=about)]).has(other.effect_type)
    weak = replace(hits, probability=0.0)
    assert cast_on_enemy(weak, own_buffs=[Buff(E.DEBUFF_CHANCE, 1.0, 3, versus=about)]).has(kind)
    assert not cast_on_enemy(replace(other, probability=0.0), own_buffs=[Buff(E.DEBUFF_CHANCE, 1.0, 3, versus=about)]).has(
        other.effect_type)
    # A negative resistance makes that state easier to land, and adds up with the general kind
    assert cast_on_enemy(weak, [Buff(E.DEBUFF_RESIST, -1.0, 3, versus=about)]).has(kind)
    assert not cast_on_enemy(hits, [Buff(E.DEBUFF_RESIST, 0.5, 3, versus=about), Buff(E.DEBUFF_RESIST, 0.5, 3)]).has(kind)


def test_being_in_a_state_does_not_make_what_a_unit_casts_that_state():
    """The caster's own traits matter to some resistances, its buffs do not."""
    e = cast_on_enemy(BURN_IT, [Buff(E.DEBUFF_IMMUNE, 0, 3, versus=("buffCharm",))], [Buff(E.BUFF_RESIST, 0, 3, states=("buffCharm",))])
    assert e.has(E.BURN)


def test_erice_resists_debuffs_of_the_undead():
    [resist] = [e for e in parse_servant(raw("Utsumi Erice")).passives if e.versus]
    assert (resist.effect_type, resist.value, resist.versus) == (E.DEBUFF_RESIST, 0.2, ("undead",))
    foe = enemy(passives=(replace(resist, value=1.0),))
    assert not cast_on_enemy(BURN_IT, foe=foe, traits=frozenset({"undead"})).has(E.BURN)
    assert cast_on_enemy(BURN_IT, foe=foe).has(E.BURN)
    assert not cast_on_enemy(BURN_IT, own_buffs=[Buff(E.TRAIT_ADD, 0, 3, grants=("undead",))], foe=foe).has(E.BURN)


def test_success_rate_can_leave_out_some_targets():
    [bonus] = [e for e in parse_servant(raw("Oberon")).passives if e.versus == ("-classForeigner",)]
    assert (bonus.effect_type, bonus.value, bonus.target) == (E.DEBUFF_CHANCE, 0.1, T.ALL_ALLIES)
    weak, always = replace(BURN_IT, probability=0.0), Buff(E.DEBUFF_CHANCE, 1.0, -1, versus=bonus.versus)
    assert cast_on_enemy(weak, own_buffs=[always]).has(E.BURN)
    assert not cast_on_enemy(weak, own_buffs=[always], foe=enemy(class_name="foreigner")).has(E.BURN)


def test_buff_block_and_buff_resist_stop_the_enemy_from_buffing_itself():
    ups = skill(Effect(E.ATK_UP, 0.5, 3), Effect(E.DEF_UP, 0.5, 3), Effect(E.CHARGE_DOWN, -1))
    for buffs, kept in (([], {E.ATK_UP, E.DEF_UP}), ([Buff(E.BUFF_BLOCK, 0, 3, 1)], {E.DEF_UP}), ([Buff(E.BUFF_BLOCK, 0, 3)], set()),
                        ([Buff(E.BUFF_RESIST, 1.0, 3)], set()),
                        ([Buff(E.BUFF_RESIST, 1.0, 3, versus=("buffIncreaseDamage",))], {E.DEF_UP})):
        eng = engine(foes=[enemy(skills=(ups,), skill_chance=1.0, charge_max=5)])
        eng.enemies[0].buffs = [replace(b) for b in buffs]
        eng.execute_cards(pick(0, 1, 2))
        assert {b.effect_type for b in eng.enemies[0].buffs} & {E.ATK_UP, E.DEF_UP} == kept
        assert eng.enemies[0].charge == 2  # not a buff, so nothing blocks it
        assert eng.enemies[0].has(E.BUFF_BLOCK) == (buffs == [Buff(E.BUFF_BLOCK, 0, 3)])


def test_buff_success_rate_and_debuffs_are_separate():
    chance = Buff(E.BUFF_CHANCE, 1.0, 3)
    eng = engine([servant(skills=(skill(Effect(E.ATK_UP, 0.2, 3, probability=0.0)),))])
    eng.party[0].buffs = [chance]
    eng.use_skill(0, 0)
    assert eng.party[0].has(E.ATK_UP)
    assert not cast_on_enemy(replace(BURN_IT, probability=0.0), own_buffs=[replace(chance)]).has(E.BURN)
    assert cast_on_enemy(BURN_IT, [Buff(E.BUFF_BLOCK, 0, 3), Buff(E.BUFF_RESIST, 5.0, 3)]).has(E.BURN)


def test_buffs_that_are_neither_good_nor_bad_pass_general_immunity():
    """Atlas gives them neither buffPositiveEffect nor buffNegativeEffect, for example Georgios' dragon trait."""
    mark = Effect(E.TRAIT_ADD, 0, 3, T.ONE_ENEMY, states=("neutral",), grants=("dragon",))
    guards = [Buff(E.BUFF_BLOCK, 0, 3), Buff(E.DEBUFF_IMMUNE, 0, 3), Buff(E.BUFF_RESIST, 9, 3)]
    assert cast_on_enemy(mark, [replace(b) for b in guards]).matches(("dragon",))
    assert not cast_on_enemy(replace(mark, states=()), [replace(b) for b in guards]).matches(("dragon",))
    eng = engine([servant(skills=(skill(Effect(E.BUFF_CLEAR, 0, 0, T.ONE_ENEMY)),))])
    eng.enemies[0].buffs = [Buff(E.TRAIT_ADD, 0, 3, states=("neutral",), grants=("dragon",)), Buff(E.ATK_UP, 1, 3)]
    eng.use_skill(0, 0)
    assert [b.effect_type for b in eng.enemies[0].buffs] == [E.TRAIT_ADD]


def test_specific_guards_are_read_from_atlas():
    def guards(name, *kinds):
        s = parse_servant(raw(name))
        return [(e.effect_type, e.value, e.versus) for e in [*(e for k in s.skills for e in k.effects), *s.passives, *s.noble_phantasm.effects]
                if e.effect_type in kinds and (e.versus or e.effect_type.value.startswith("BUFF"))]
    assert guards("Arash", E.DEBUFF_RESIST) == [(E.DEBUFF_RESIST, 1.6, ("buffPoison",))]
    assert guards("Roland", E.DEBUFF_RESIST) == [(E.DEBUFF_RESIST, -0.5, ("buffCharm",))]
    assert guards("Himiko", E.DEBUFF_IMMUNE) == [(E.DEBUFF_IMMUNE, 0, ("buffPoison", "buffCurse"))]
    assert guards("Marie Antoinette", E.DEBUFF_CHANCE) == [(E.DEBUFF_CHANCE, 0.3, ("buffMentalEffect",))]
    assert guards("Cleopatra", E.BUFF_CHANCE, E.BUFF_BLOCK) == [(E.BUFF_CHANCE, 0.4, ()), (E.BUFF_BLOCK, 0, ())]
    assert guards("Tezcatlipoca", E.BUFF_BLOCK) == [(E.BUFF_BLOCK, 0, ("buffInvincible",))]
    assert guards("Scáthach", E.BUFF_RESIST) == [(E.BUFF_RESIST, -0.2, ())]
    # His chance grows from 0 with the HP he has lost
    [chance] = [e for e in parse_servant(raw("Gaius Julius Caesar")).noble_phantasm.pre_effects if e.effect_type is E.BUFF_CHANCE]
    assert (chance.value, chance.hp_scale) == (0, (0, 0.4, 0, 1))


def test_told_apart_states_of_real_servants():
    """Fear, confusion and being turned into a pig are told apart by servants that are immune to them."""
    abigail, circe = parse_servant(raw("Abigail Williams")), parse_servant(raw("Circe"))
    [fear] = [e for e in abigail.skills[1].effects if e.effect_type is E.TRIGGER_TURN_END]
    [pig] = [e for e in circe.noble_phantasm.effects if e.effect_type is E.STUN]
    for effect, immune, other in ((fear, "Sizuki Soujyuro", "Odysseus"), (pig, "Odysseus", "Sizuki Soujyuro")):
        for name, lands in ((immune, False), (other, True)):
            guards = tuple(e for e in parse_servant(raw(name)).passives if e.effect_type is E.DEBUFF_IMMUNE)
            assert cast_on_enemy(replace(effect, target=T.ONE_ENEMY, probability=5.0), foe=enemy(passives=guards)).has(effect.effect_type) == lands


# ---------- field ----------

def field_engine(party, *field, foes=None, waves=None, seed=0):
    eng = BattleEngine()
    eng.reset(party, waves or [foes or [enemy()]], seed, field_traits=field)
    return eng


def test_field_is_empty_unless_given():
    eng = engine()
    assert eng.field_traits == set() and eng.get_state_snapshot()["field_traits"] == []
    eng = field_engine([servant()], "fieldSunlight", "fieldCity")
    assert eng.field_traits == {"fieldSunlight", "fieldCity"}
    assert eng.get_state_snapshot()["field_traits"] == ["fieldCity", "fieldSunlight"]
    with pytest.raises(ValueError):
        BattleEngine().reset([servant()], [[enemy()]], field_traits="fieldCity")
    eng.reset([servant()], [[enemy()]])  # nothing is left from the battle before
    assert eng.field_traits == set() == eng.party[0].field_traits


def test_effects_that_need_a_field_when_used():
    nero = parse_servant(raw("Nero Claudius"))
    [arts] = [e for e in nero.skills[0].effects if e.effect_type is E.ARTS_UP]
    assert arts.needs_field == ("fieldShore", "fieldCity")
    for field, works in (((), False), (("fieldSunlight",), False), (("fieldShore",), True), (("fieldCity",), True)):
        eng = field_engine([nero], *field)
        log = eng.use_skill(0, 0)
        assert eng.party[0].has(E.ARTS_UP) == works
        assert ("    ARTS_UP needs field fieldShore/fieldCity" in log) != works
        assert eng.party[0].has(E.DEBUFF_RESIST)  # the rest of the skill works anyway


def test_gawain_makes_his_own_sunlight():
    eng = field_engine([parse_servant(raw("Gawain"))])
    eng.use_skill(0, 0)
    assert not eng.party[0].has(E.FIELD_ADD) and eng.field_traits == set()
    before = eng.party[0].total(E.BUSTER_UP)
    eng.party[0].cooldowns[0] = 0
    eng.use_skill(0, 1)
    assert eng.field_traits == {"fieldSunlight"}
    eng.use_skill(0, 0)
    assert eng.party[0].total(E.BUSTER_UP) == pytest.approx(2 * before + 0.3)
    eng.execute_cards(pick(0, 1, 2))
    assert eng.field_traits == set()  # one turn


def test_buffs_that_count_only_while_the_field_is_right():
    earth = parse_servant(raw("Archetype: EARTH"))
    eng = field_engine([earth, servant("b")])
    a, castle = eng.party[0], ("milleniumCastle",)
    assert not a.has(E.BUSTER_UP) and a.total(E.BUSTER_UP) == 0
    a.np = 100
    eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
    assert eng.field_traits == set(castle) and a.total(E.BUSTER_UP) == pytest.approx(0.3)
    before = eng.party[1].np
    eng.use_skill(0, 2)  # 30% NP for the others inside the castle
    assert eng.party[1].np >= before + 30
    eng.execute_cards(pick(0, 1, 2))
    eng.execute_cards(pick(0, 1, 2))
    assert eng.field_traits == set() and a.total(E.BUSTER_UP) == 0


def test_nemo_has_a_trait_of_his_own_at_sea():
    nemo = parse_servant(raw("Nemo"))
    for field, cut in (((), 0), (("fieldShore",), 500), (("fieldImaginarySpace",), 500), (("fieldShore", "fieldImaginarySpace"), 500)):
        n = field_engine([nemo], *field).party[0]
        assert n.total(E.DAMAGE_CUT) == cut and n.matches(("fieldShoreOrImaginarySpace",)) == bool(cut)


def test_field_changes_end_with_the_unit_that_made_them():
    sun = skill(Effect(E.FIELD_ADD, 0, 5, grants=("fieldSunlight",)))
    out = skill(Effect(E.FORCE_DEATH))
    eng = field_engine([servant("a", skills=(sun, out)), servant("b", skills=(sun,)), servant("c"), servant("d")])
    eng.use_skill(0, 0)
    eng.use_skill(1, 0)
    eng.use_skill(0, 1)
    assert eng.field_traits == {"fieldSunlight"}  # the other one still holds it
    eng.party[1].hp = 1
    eng.party[1].buffs.append(Buff(E.CURSE, 100, 3))
    eng.execute_cards(pick(0, 1, 2))
    assert not eng.party[1].alive or eng.party[1].name == "d"
    assert eng.field_traits == set()


def test_field_follows_order_change_and_waves():
    from simulator.mystic_codes import MYSTIC_CODES
    sun = Buff(E.FIELD_ADD, 0, 5, grants=("fieldSunlight",))
    eng = BattleEngine()
    eng.reset([servant("a", skills=(skill(Effect(E.FIELD_ADD, 0, 5, grants=sun.grants)),)), servant("b"), servant("c"),
               servant("d", passives=(Effect(E.ATK_UP, 0.5, -1, while_field=sun.grants),))],
              [[enemy(max_hp=1)], [enemy()]], 0, MYSTIC_CODES["combat_uniform"])
    eng.use_skill(0, 0)
    assert eng.reserve[0].atk_mod == 0.5
    eng.execute_cards(pick(0, 1, 2))
    assert eng.wave_idx == 1 and eng.field_traits == {"fieldSunlight"} == eng.enemies[0].field_traits
    eng.order_change(0, 0)
    assert eng.field_traits == set() and eng.party[0].atk_mod == 0


def test_field_traits_can_be_taken_away():
    tez = parse_servant(raw("Tezcatlipoca"))
    [cut] = [e for e in tez.skills[2].effects if e.effect_type is E.FIELD_REMOVE]
    assert cut.grants == ("fieldSunlight",)
    eng = field_engine([tez], "fieldSunlight", "fieldCity")
    eng.use_skill(0, 2)
    assert eng.field_traits == {"fieldCity"}
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
    assert eng.field_traits == {"fieldSunlight", "fieldCity"}


def test_field_of_a_quest():
    path = DATA / "quest_shinjuku_moriarty.json"
    assert load_quest_field(path) == ("fieldCity",)
    eng = BattleEngine()
    eng.reset([servant()], load_quest(path), 0, field_traits=load_quest_field(path))
    assert eng.field_traits == {"fieldCity"}


def test_copied_battles_keep_their_own_field():
    from copy import deepcopy
    eng = field_engine([parse_servant(raw("Gawain"))])
    other = deepcopy(eng)
    other.use_skill(0, 1)
    assert (eng.field_traits, other.field_traits) == (set(), {"fieldSunlight"})
    assert eng.party[0].field_traits == set() and other.party[0].field_traits == {"fieldSunlight"}


# ---------- traits added and removed in battle ----------

def test_granted_traits_count_everywhere_and_run_out():
    e = enemy()
    e.buffs = [Buff(E.TRAIT_ADD, 0, 1, grants=("dragon",))]
    slayer = servant()
    slayer.buffs = [Buff(E.POWER_UP, 0.5, 3, versus=("dragon",))]
    assert e.matches(("dragon",)) and slayer.total(E.POWER_UP, foe=e) == 0.5
    e.tick_buffs()
    e.tick_buffs()
    assert not e.matches(("dragon",)) and slayer.total(E.POWER_UP, foe=e) == 0


def test_removed_traits():
    e = enemy(traits=frozenset({"dragon", "divine"}))
    e.buffs = [Buff(E.TRAIT_REMOVE, 0, 3, grants=("dragon",))]
    assert not e.matches(("dragon",)) and e.matches(("divine",))
    e.buffs.append(Buff(E.TRAIT_ADD, 0, 3, grants=("dragon",)))  # the later one wins
    assert e.matches(("dragon",)) and e.traits == {"dragon", "divine"}


@pytest.mark.parametrize("name", ["Siegfried", "Sigurd"])
def test_georgios_makes_a_dragon_for_the_dragon_slayers(name):
    george, slayer = parse_servant(raw("Georgios")), parse_servant(raw(name))
    [grant] = [e for e in george.noble_phantasm.pre_effects if e.effect_type is E.TRAIT_ADD]
    assert (grant.grants, grant.turns, grant.target) == (("dragon",), 3, T.ONE_ENEMY)
    assert slayer.noble_phantasm.special_traits == ("dragon",)
    damage = {}
    for first in (True, False):
        eng = engine([george, slayer], seed=3)
        for s in eng.party:
            s.np = 100
        nps = [CardChoice("np", 0), CardChoice("np", 1)]
        result = eng.execute_cards([*(nps if first else nps[::-1]), CardChoice("card", 0)])
        hit = next(a for a in result.attacks if a.actor_idx == 1 and a.is_np)
        assert hit.special == first
        damage[first] = hit.damage
        assert eng.enemies[0].matches(("dragon",))
    # Defence and attack buffs of the two NPs aside, the special attack is far above the damage roll's +-10%
    assert damage[True] > 1.2 * damage[False]


def test_dragon_trait_gives_exactly_the_special_attack_multiplier():
    slayer = parse_servant(raw("Sigurd"))
    plain = np_hit(slayer, seed=1)
    special = np_hit(slayer, [Buff(E.TRAIT_ADD, 0, 3, grants=("dragon",))], seed=1)
    assert special.special and not plain.special
    [flat] = [e.value for e in slayer.passives if e.effect_type is E.DAMAGE_PLUS]  # divinity, added after the multiplier
    assert (special.damage - flat) / (plain.damage - flat) == pytest.approx(slayer.noble_phantasm.special_mult, rel=1e-4)


def test_siegfried_power_up_sees_a_granted_dragon():
    eng = engine([parse_servant(raw("Siegfried"))])
    eng.use_skill(0, 2)
    s, foe = eng.party[0], eng.enemies[0]
    assert s.total(E.POWER_UP, foe=foe) == 0
    foe.buffs.append(Buff(E.TRAIT_ADD, 0, 3, grants=("dragon",)))
    assert s.total(E.POWER_UP, foe=foe) > 0


def test_quirinus_turns_both_sides_into_romans():
    q = parse_servant(raw("Romulus=Quirinus"))
    eng = engine([q, servant("b")])
    assert q.noble_phantasm.special_traits == ("roman",)
    eng.use_skill(0, 0)
    assert eng.enemies[0].matches(("roman",)) and not eng.party[1].matches(("roman",))
    eng.party[0].np = 100
    result = eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
    assert result.attacks[0].special and eng.party[1].matches(("roman",))


def test_feihu_trades_chaos_for_law_for_the_same_time():
    eng = engine([parse_servant(raw("Huang Feihu"))])
    s = eng.party[0]
    chaotic = s.matches(("alignmentChaotic",))
    eng.use_skill(0, 0)
    assert s.matches(("alignmentLawful",)) and not s.matches(("alignmentChaotic",))
    for _ in range(3):
        eng.execute_cards(pick(0, 1, 2))
    assert s.matches(("alignmentChaotic",)) == chaotic


def test_effects_for_units_with_a_granted_trait():
    eng = engine([parse_servant(raw("Ereshkigal")), servant("b")])
    np_ = eng.party[0].noble_phantasm
    assert [e.effect_type for e in np_.effects if e.needs == ("blessedByKur",)] == [E.ATK_UP, E.CRIT_CHANCE_RESIST, E.DEATH_IMMUNE]
    for blessed in (False, True):
        if blessed:
            eng.use_skill(0, 2)
        eng.party[0].np = 100
        eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
        assert eng.party[1].has(E.DEATH_IMMUNE) == blessed


def test_tell_hits_harder_against_marked_and_evading_enemies():
    tell = parse_servant(raw("William Tell"))
    assert (tell.noble_phantasm.special_mult, tell.noble_phantasm.special_traits) == (2.0, ("buffEvade", "marking"))
    eng = engine([tell], [enemy(), enemy()])
    eng.enemies[0].buffs = [Buff(E.EVADE, 0, 3)]
    eng.use_skill(0, 1)
    assert [e.matches(("marking",)) for e in eng.enemies] == [True, False]


def test_magic_bullets_have_a_limit():
    eng = engine([parse_servant(next(d for d in atlas() if d["name"] == "Aozaki Aoko" and d["collectionNo"] == 0))])
    for _ in range(6):
        eng.party[0].cooldowns[0] = 0
        eng.use_skill(0, 0)
    assert sum(b.grants == ("magicBullet",) for b in eng.party[0].buffs) == 20


# ---------- effects that depend on an earlier one ----------

UP = dict(value=0.1, turns=3)


def cast_skill(*effects, foes=None, own_buffs=(), hp=None, seed=0, **kw):
    """The battle after a servant used a skill with these effects."""
    eng = engine([servant(skills=(skill(*effects),), **kw), servant("b"), servant("c")], foes, seed)
    eng.party[0].buffs += own_buffs
    if hp is not None:
        eng.party[0].hp = hp
    eng.use_skill(0, 0)
    return eng


@pytest.mark.parametrize("works", [True, False])
@pytest.mark.parametrize("who", ["any", "all", "same"])
def test_effects_after_success_or_failure(works, who):
    first = Effect(E.DEF_UP, 0.1, 3, probability=float(works))
    eng = cast_skill(first, Effect(E.ATK_UP, **UP, after_func=1, after_who=who), Effect(E.NP_CHARGE, 20, after_func=-1, after_who=who))
    assert (eng.party[0].has(E.ATK_UP), eng.party[0].np) == (works, 0 if works else 20)


@pytest.mark.parametrize("after, who, expected", [
    (1, "any", [1, 1]), (1, "all", [0, 0]), (1, "same", [0, 1]), (-1, "any", [1, 1]), (-1, "all", [0, 0]), (-1, "same", [1, 0])])
def test_partial_success_on_several_targets(after, who, expected):
    """The first enemy is immune, so only the second one is burnt."""
    immune = enemy(passives=(Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffBurn",)),))
    eng = cast_skill(Effect(E.BURN, 100, 3, T.ALL_ENEMIES),
               Effect(E.DEF_DOWN, 0.1, 3, T.ALL_ENEMIES, after_func=after, after_who=who), foes=[immune, enemy()])
    assert [e.has(E.BURN) for e in eng.enemies] == [False, True]
    assert [e.has(E.DEF_DOWN) for e in eng.enemies] == expected


def test_conditions_chain_and_an_effect_nobody_qualifies_for_has_failed():
    nobody = Effect(E.ATK_UP, **UP, target=T.ALL_ALLIES, needs=("dragon",))
    eng = cast_skill(nobody, Effect(E.DEF_UP, **UP, after_func=1), Effect(E.STAR_GAIN, 10, after_func=2),
               Effect(E.NP_CHARGE, 10, after_func=-2), Effect(E.NP_CHARGE, 5, after_func=4))
    assert not eng.party[0].has(E.DEF_UP) and held_stars(eng) == 0 and eng.party[0].np == 15


@pytest.mark.parametrize("foe_buffs, works", [([], False), ([Buff(E.ATK_UP, 0.1, 3)], True), ([Buff(E.DEF_DOWN, 0.1, 3)], False),
                                              ([Buff(E.ATK_UP, 0.1, 3), Buff(E.BUFF_REMOVAL_RESIST, 1.0, 3)], False)])
def test_removal_works_only_if_it_takes_something(foe_buffs, works):
    eng = engine([servant(skills=(skill(Effect(E.BUFF_CLEAR, target=T.ONE_ENEMY, times=1),
                                        Effect(E.DEF_DOWN, 0.5, 3, T.ONE_ENEMY, after_func=1, after_who="same")),))])
    eng.enemies[0].buffs = foe_buffs
    eng.use_skill(0, 0)
    assert any(b.value == 0.5 for b in eng.enemies[0].buffs if b.effect_type is E.DEF_DOWN) == works


def test_outcome_of_a_once_effect_counts_for_every_enemy_hit():
    """An attack trigger on two enemies: the `once` part runs for the first enemy only, but it did work."""
    burst = NoblePhantasm("np", B, 1.0, True, (100,))
    eng = engine([servant(noble_phantasm=burst)], [enemy(), enemy()])
    eng.party[0].np = 100
    eng.party[0].buffs = [triggered(E.TRIGGER_ON_ATTACK, Effect(E.HEAL, 1, once=True), Effect(
        E.DEF_DOWN, 0.1, 5, T.ONE_ENEMY, after_func=1), times=1)]
    eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
    assert all(sum(b.effect_type is E.DEF_DOWN for b in e.buffs) == 1 for e in eng.enemies)


def test_cursed_arm_hassan_gains_np_only_if_the_target_falls():
    hassan = parse_servant(raw("Hassan of the Cursed Arm"), np_level=2)
    for death_rate, falls in ((100.0, True), (0.0, False)):
        eng = engine([hassan], [enemy(death_rate=death_rate, max_hp=10**9), enemy()])
        eng.party[0].np = 100
        r = eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
        assert eng.enemies[0].alive != falls
        assert any("NP_CHARGE" in line and "50" in line for line in r.log) == falls
        assert any("needs effect 1 to work" in line for line in r.log) != falls


def test_caesar_keeps_adding_attack_until_it_fails():
    counts = set()
    for seed in range(40):
        eng = engine([parse_servant(raw("Gaius Julius Caesar"))], seed=seed)
        eng.party[0].np = 100
        rolls = [("ATK_UP 0.1 ->" in x) for x in eng.execute_cards([CardChoice("np", 0), *pick(0, 1)]).log if "ATK_UP" in x]
        assert rolls == sorted(rolls, reverse=True)  # nothing works any more after the first failure
        counts.add(sum(rolls))
    assert {0, 5} & counts and len(counts) > 2


@pytest.mark.parametrize("name", ["Frankenstein", "Frankenstein (Saber)", "Charles Babbage", "Demon King Nobunaga"])
def test_burning_oneself_keeps_other_burns_away(name):
    s = parse_servant(raw(name))
    k = next(i for i, sk in enumerate(s.skills) if any(e.after_func for e in sk.effects))
    for immune in (False, True):
        eng = engine([s])
        if immune:  # not burnt, so not protected by the burn either
            eng.party[0].buffs = [Buff(E.DEBUFF_IMMUNE, 0, 9, 1, versus=("buffBurn",))]
        eng.use_skill(0, k)
        assert eng.party[0].has(E.BURN) != immune
        assert any(b.effect_type is E.DEBUFF_IMMUNE and b.versus == ("buffBurn",) for b in eng.party[0].buffs) != immune


def test_effects_that_test_the_party_first():
    gilles = parse_servant(raw("Gilles de Rais"))
    assert [e.effect_type for e in gilles.skills[0].effects if e.effect_type is E.CHECK] == [E.CHECK]
    for attribute, stars in (("star", 20), ("earth", 0)):
        eng = engine([gilles, servant("b", attribute=attribute)])
        eng.use_skill(0, 0)
        assert held_stars(eng) == stars and not any(b.effect_type is E.CHECK for s in eng.party for b in s.buffs)


def test_aesc_makes_stars_only_while_everybody_is_unhurt():
    for hurt in (False, True):
        eng = engine([parse_servant(raw("Aesc the Rain Witch")), servant("b")])
        eng.use_skill(0, 1)
        [trigger] = [b for b in eng.party[0].buffs if b.effect_type is E.TRIGGER_TURN_END]
        eng.party[1].hp -= 5000 * hurt
        log = []
        eng._fire(eng.party[0], [trigger], log)
        assert eng._trigger_stars == (0 if hurt else 10)


def test_positions_survive_a_damage_function_and_unreadable_neighbours():
    f = {"funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [], "traitVals": [], "buffs": []}
    def func(kind, **vals):
        return f | {"funcType": kind, "svals": [{"Rate": 1000, "Value": 1000} | vals]}
    parse = lambda *fs, **kw: (parse_effects(list(fs), {"self": T.SELF}, skipped := [], live_conditions=True, **kw), skipped)
    got, skipped = parse(func("none"), func("gainHp"), func("gainNp", TriggeredFuncPosition=2), func("gainStar", TriggeredFuncPositionAll=-2))
    assert [(e.after_func, e.after_who) for e in got] == [(None, "any"), (1, "any"), (-1, "all")] and not skipped
    # The effect it depends on is not read, comes later, or is the other side's; a negative rate only exists for buffs
    for bad in ((func("unheardOf"), func("gainNp", TriggeredFuncPosition=1)), (func("gainNp", TriggeredFuncPosition=2), func("gainHp")),
                (func("gainHp") | {"funcTargetTeam": "enemy"}, func("gainNp", TriggeredFuncPosition=1)),
                (func("gainHp"), func("gainNp", Rate=-1000))):
        got, skipped = parse(*bad)
        assert "gainNp" in skipped and all(e.effect_type is not E.NP_CHARGE for e in got)


# ---------- HP conditions ----------

@pytest.mark.parametrize("hp, count", [(1.0, 1), (0.751, 1), (0.75, 2), (0.5, 3), (0.2501, 4), (0.249, 4)])
def test_soujyuro_hits_harder_the_more_he_is_hurt(hp, count):
    """`TriggeredTargetHpRateRange`: checked once, when the skill is used. The limits themselves count (0.2501 is cut to 0.250)."""
    s = parse_servant(raw("Sizuki Soujyuro"))
    assert [e.needs_hp for e in s.skills[1].effects if e.needs_hp] == [(0, 0.75), (0, 0.5), (0, 0.25)]
    s = replace(s, max_hp=10000)
    eng = engine([s])
    eng.party[0].hp = int(10000 * hp)
    eng.use_skill(0, 1)
    found = [b for b in eng.party[0].buffs if b.effect_type is E.CRIT_DMG_UP and not b.passive]
    assert len(found) == count
    eng.party[0].hp = 10000
    assert eng.party[0].total(E.CRIT_DMG_UP) >= 0.25 * count  # stays, whatever happens to the HP later


@pytest.mark.parametrize("text, expected", [("<750", (0, 0.75)), (">=500", (0.5, 1)), ("500<", (0.5, 1)), ("500>", (0, 0.5)),
                                            (">200/<800", (0.2, 0.8)), ("1000<", (1, 1)), ("half", None), (1, None)])
def test_hp_ranges(text, expected):
    from simulator.servant_pool import _hp_range
    assert _hp_range(text) == expected


def test_hp_ranges_of_targets():
    eng = engine([servant(skills=(skill(Effect(E.DEF_DOWN, 0.1, 3, T.ALL_ENEMIES, needs_hp=(0, 0.5))),))], [enemy(), enemy()])
    eng.enemies[1].hp //= 2
    eng.use_skill(0, 0)
    assert [e.has(E.DEF_DOWN) for e in eng.enemies] == [False, True]


def test_buffs_that_count_only_at_some_hp():
    def total(name, skill_idx, kind, *shares):
        eng = engine([replace(parse_servant(raw(name)), max_hp=10000, passives=())])
        eng.use_skill(0, skill_idx)
        out = []
        for share in shares:
            eng.party[0].hp = round(10000 * share)
            out.append(round(eng.party[0].total(kind), 4))
        return out
    base = total("Aesc the Rain Witch", 1, E.ATK_UP, 1.0)[0]
    assert total("Aesc the Rain Witch", 1, E.ATK_UP, 0.99, 0.75, 0.5, 0.25) == pytest.approx([base + 0.1 * n for n in (1, 2, 3, 4)])
    assert total("Nero Claudius (Caster)", 0, E.NP_GAIN_UP, 1.0, 0.6, 0.5, 0.1) == pytest.approx([0, 0, 0.5, 0.5])
    crit = total("Mysterious Executor C.I.E.L", 1, E.CRIT_DMG_UP, 1.0, 0.99, 0.5, 0.49)
    assert crit == pytest.approx([1.0, 0.5, 0.5, 0])
    assert total("Passionlip", 1, E.ATK_UP, 1.0, 0.51, 0.5, 0.25, 0.0001) == pytest.approx([0, 0, 0.3, 0.4, 0.5])
    # Read before too, but only with the value at full HP
    assert total("Hijikata Toshizo", 2, E.CRIT_DMG_UP, 1.0, 0.5) == pytest.approx([0.2, 0.6])


# ---------- buff states as conditions ----------

STATES = [("buffBurn", Buff(E.BURN, 1, 3)), ("buffPoison", Buff(E.POISON, 1, 3)), ("buffCurse", Buff(E.CURSE, 1, 3)),
          ("buffCharm", Buff(E.CHARM, 0, 3)), ("buffStun", Buff(E.STUN, 0, 3)), ("buffNegativeEffect", Buff(E.DEF_DOWN, 0.1, 3)),
          ("buffPositiveEffect", Buff(E.DEF_UP, 0.1, 3)), ("buffGuts", Buff(E.GUTS, 1, 3)), ("buffInvincible", Buff(E.INVULN, 0, 3)),
          ("buffSleep", Buff(E.STUN, 0, 3, states=("buffImmobilize", "buffSleep")))]


@pytest.mark.parametrize("state, buff", STATES)
@pytest.mark.parametrize("negative", [False, True])
def test_effects_for_targets_in_a_state(state, buff, negative):
    f = {"funcType": "addState", "funcTargetType": "enemyAll", "funcTargetTeam": "playerAndEnemy", "funcquestTvals": [], "traitVals": [],
         "functvals": [{"name": state, "negative": negative}], "svals": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 200}],
         "buffs": [{"type": "downAtk", "ckSelfIndv": [], "ckOpIndv": [], "vals": [{"name": "buffNegativeEffect"}]}]}
    [effect] = parse_effects([f], {"enemyAll": T.ALL_ENEMIES}, [], live_conditions=True)
    assert (effect.forbids if negative else effect.needs) == (state,)
    other = Buff(E.TRAIT_ADD, 0, 3, states=("neutral",), grants=("dragon",))  # neither good nor bad
    eng = engine([servant(skills=(skill(effect),))], [enemy(), enemy(), enemy()])
    eng.enemies[0].buffs, eng.enemies[1].buffs = [replace(buff)], [other]
    eng.use_skill(0, 0)
    assert [e.has(E.ATK_DOWN) for e in eng.enemies] == ([False, True, True] if negative else [True, False, False])


def test_passive_buffs_are_a_state_only_if_the_effect_says_so():
    lucky = servant(passives=(Effect(E.GUTS, 1, -1),), skills=(
        skill(Effect(E.ATK_UP, **UP, needs=("buffGuts",))), skill(Effect(E.DEF_UP, **UP, needs=("buffGuts",), sees_passives=True))))
    eng = engine([lucky])
    eng.use_skill(0, 0)
    eng.use_skill(0, 1)
    assert not eng.party[0].has(E.ATK_UP) and eng.party[0].has(E.DEF_UP)


def test_conditions_are_only_read_when_asked_for():
    f = {"funcType": "gainNp", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [{"name": "buffGuts"}],
         "funcquestTvals": [], "traitVals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": 1000}]}
    hurt = f | {"functvals": [], "svals": [{"Rate": 1000, "Value": 1000, "TriggeredTargetHpRateRange": "<500"}]}
    for one in (f, hurt):
        assert parse_effects([one], {"self": T.SELF}, skipped := []) == [] and skipped == ["gainNp"]
        assert len(parse_effects([one], {"self": T.SELF}, [], live_conditions=True)) == 1


def test_tezcatlipoca_and_yui_help_allies_in_a_state():
    eng = engine([parse_servant(raw("Tezcatlipoca")), servant("b"), servant("c")])
    eng.party[1].buffs = [Buff(E.GUTS, 1, 3)]
    eng.use_skill(0, 0)
    assert eng.party[1].total(E.ATK_UP) == pytest.approx(eng.party[2].total(E.ATK_UP) + 0.2)
    yui = parse_servant(raw("Yui Shousetsu"))
    needs = [(e.needs, e.effect_type) for e in (*yui.noble_phantasm.pre_effects, *yui.noble_phantasm.effects) if e.needs]
    assert needs == [(("quickBuff",), E.ATK_UP), (("artsBuff",), E.CRIT_DMG_UP), (("busterBuff",), E.NP_DMG_UP)]


def test_charlemagne_cannot_use_his_np_under_invincibility():
    for buffs, sealed in (([], False), ([Buff(E.INVULN, 0, 3)], True), ([Buff(E.EVADE, 0, 3)], False)):
        eng = engine([parse_servant(raw("Charlemagne")), servant("b")])  # the skill makes the chosen ally invincible
        eng.party[0].buffs += buffs
        eng.use_skill(0, 0, 1)
        assert eng.party[0].has(E.NP_SEAL) == sealed and (eng.party[0].total(E.NP_GAIN_UP) >= 0.2) != sealed


def test_buffs_that_count_while_the_carrier_is_in_a_state():
    amor = engine([parse_servant(raw("Amor (Caren)"))]).party[0]
    before = amor.total(E.ATK_UP)
    amor.buffs.append(Buff(E.DEF_DOWN, 0.1, 3))
    assert amor.total(E.ATK_UP) == pytest.approx(before + 0.2)
    [asleep] = [e for k in parse_servant(raw("Abigail Williams (Summer)")).skills for e in k.effects if e.while_has]
    foe = cast_on_enemy(asleep)
    assert foe.def_mod == 0
    foe.buffs.append(replace(STATES[-1][1]))
    assert foe.def_mod == -0.5


def test_kingprotea_grows_with_every_proliferation():
    [np_up] = [e for k in parse_servant(raw("Kingprotea")).skills for e in k.effects
               if e.per_state and e.effect_type is E.NP_DMG_UP]
    eng = cast_skill(np_up)
    for n in range(4):
        assert eng.party[0].total(E.NP_DMG_UP) == pytest.approx(0.1 * n)
        eng.party[0].buffs.append(Buff(E.MAX_HP_UP, 4000, -1, states=("kingproteaProliferation",)))


def test_kazuradrop_needs_the_class_on_both_sides():
    eng = engine([parse_servant(raw("Kazuradrop"))], [enemy(class_name="alterEgo"), enemy(class_name="saber")])
    assert [eng.party[0].total(E.POWER_UP, foe=e) for e in eng.enemies] == [0.75, 0]
    eng.party[0].buffs.append(Buff(E.TRAIT_ADD, 0, 3, grants=("classSaber",)))
    assert eng.party[0].total(E.POWER_UP, foe=eng.enemies[1]) == 0.75


# ---------- buffs for one kind of attack ----------

def test_buffs_for_one_kind_of_attack():
    def damage(own=(), foe=(), choice=None, crit=False):
        eng = engine([servant()])
        eng.party[0].np, eng.party[0].buffs, eng.enemies[0].buffs = 100, list(own), list(foe)
        hand_of(eng, A, crit)
        return eng.execute_cards([choice or CardChoice("card", 0), *pick(1, 2)]).attacks[0].damage
    np_, power = CardChoice("np", 0), Buff(E.POWER_UP, 1.0, 3, on=("faceCard",))
    assert damage([power]) == pytest.approx(2 * damage(), rel=0.01) and damage([power], choice=np_) == damage(choice=np_)
    assert damage([replace(power, card=B)]) == damage() < damage([replace(power, card=A)])
    weak = Buff(E.CARD_RES_DOWN, 0.5, 3, on=("criticalHit",))
    assert damage(foe=[weak]) == damage() and damage(foe=[weak], crit=True) == pytest.approx(1.5 * damage(crit=True), rel=0.01)
    cut = Buff(E.DAMAGE_CUT, 400, 3, on=("faceCard",))
    assert damage(foe=[cut]) == damage() - 400 and damage(foe=[cut], choice=np_) == damage(choice=np_)


def test_np_gain_and_stars_of_one_card_or_against_one_class():
    def attack(card, buff, foe_class="shielder"):
        eng = engine([servant()], [enemy(class_name=foe_class)])
        eng.party[0].buffs = [buff] if buff else []
        hand_of(eng, card)
        return eng.execute_cards(pick(0, 1, 2)).attacks[0]
    gain = Buff(E.NP_GAIN_UP, 1.0, 3, card=Q)
    assert attack(Q, gain).np_gain == pytest.approx(2 * attack(Q, None).np_gain, abs=0.02)
    assert attack(A, gain).np_gain == attack(A, None).np_gain
    stars = Buff(E.STAR_DROP_UP, 3.0, 3, versus=("classSaber",))
    assert attack(Q, stars, "saber").stars == 9 > attack(Q, stars, "lancer").stars


def test_use_limited_buffs_are_only_spent_by_their_kind_of_attack():
    eng = engine([servant()])
    eng.party[0].buffs = [Buff(E.POWER_UP, 1.0, 3, 1, on=("faceCard",))]
    eng.party[0].spend({E.POWER_UP}, B, [], {"cardBuster", "cardNP"})
    assert eng.party[0].has(E.POWER_UP)
    eng.party[0].spend({E.POWER_UP}, B, [], {"cardBuster", "faceCard"})
    assert not eng.party[0].has(E.POWER_UP)


def test_attack_conditions_from_atlas():
    def found(name, *kinds):
        s = parse_servant(raw(name))
        return [(e.card, e.on, e.versus) for effects in (*(k.effects for k in s.skills), s.passives) for e in effects
                if e.effect_type in kinds and (e.card or e.on or e.versus)]
    assert (None, ("faceCard",), ()) in found("Miyamoto Musashi", E.POWER_UP)
    assert (A, ("faceCard",), ()) in found("Miyamoto Musashi (Berserker)", E.POWER_UP)
    assert found("Sen-no-Rikyu", E.NP_GAIN_UP) == [(Q, (), ())]
    assert found("Miss Crane", E.STAR_DROP_UP) == [(A, (), ())]
    assert found("Mysterious Heroine X", E.STAR_DROP_UP) == [(None, (), ("classSaber",))]
    assert (None, ("criticalHit",), ()) in found("Kazuradrop", E.CARD_RES_DOWN)
    assert found("Kuonji Alice", E.DAMAGE_CUT) == [(None, ("faceCard",), ())]
    assert (None, (), ("buffEvade", "buffInvincible", "buffEvadeAndInvincible")) in found("Senji Muramasa", E.CRIT_DMG_UP)
    assert (None, (), ("buffTerrorStunChanceAfterTurn",)) in found("Abigail Williams", E.POWER_UP)


# ---------- NPs and skills aimed at one unit of the party ----------

def np_turn(eng, slot=0, np_=100):
    eng.party[slot].np = np_
    return eng.execute_cards([CardChoice("np", slot), *pick(0, 1)])


def test_chen_gong_sacrifices_the_first_other_ally():
    chen = parse_servant(raw("Chen Gong"))
    party = [servant("a"), chen, servant("c"), servant("d"), servant("e")]
    eng = engine(party, [enemy(name=f"e{i}") for i in range(3)])
    result = np_turn(eng, 1)
    hits = [a for a in result.attacks if a.is_np]
    assert [(a.card_type, a.target_idx) for a in hits] == [(A, 0), (A, 1), (A, 2)] and all(a.damage > 0 for a in hits)
    order = [i for i, x in enumerate(result.log) if x.startswith("[NP] Chen Gong A") or "FORCE_DEATH" in x]
    assert "FORCE_DEATH" in result.log[order[-1]] and result.log[order[-1]].endswith("-> a")  # after the damage
    # The first reserve takes the empty place when the turn is over
    assert [s.name for s in eng.party] == ["d", "Chen Gong", "c"] and [s.name for s in eng.reserve] == ["e"]
    assert "[Party] d enters for a" in result.log and all(s.alive for s in eng.party)


@pytest.mark.parametrize("dead, slot, victim", [((), 0, "b"), ((), 1, "a"), ((), 2, "a"), (("a",), 1, "c"), (("a",), 2, "b")])
def test_who_chen_gong_sacrifices(dead, slot, victim):
    names = ["a", "b", "c"]
    party = [parse_servant(raw("Chen Gong")) if i == slot else servant(n) for i, n in enumerate(names)]
    eng = engine(party)
    for s in eng.party:
        if s.name in dead:
            s.hp = 0
    eng._deal_hand()
    standing = {s.name for s in eng.party if s.alive}
    np_turn(eng, slot)
    assert standing - {s.name for s in eng.party if s.alive} == {victim}


def test_the_sacrifice_ignores_resistance_but_not_guts():
    chen = parse_servant(raw("Chen Gong"))
    safe = servant("a", passives=(Effect(E.DEATH_IMMUNE, 0, -1), Effect(E.DEATH_RESIST, 9, -1)))
    eng = engine([chen, safe, servant("c")])
    np_turn(eng)
    assert [s.alive for s in eng.party] == [True, False, True]
    eng = engine([chen, servant("a", passives=(Effect(E.GUTS, 700, -1, times=1),)), servant("c")], [enemy(atk=0)])
    np_turn(eng)
    assert eng.party[1].hp == 700
    # Units that cannot be sacrificed are passed over
    eng = engine([chen, servant("a"), servant("c")])
    eng.party[1].buffs = [Buff(E.STUN, 0, 3, states=("cantBeSacrificed",))]
    np_turn(eng)
    assert [s.alive for s in eng.party] == [True, True, False]


def test_chen_gong_cannot_use_his_np_alone():
    chen = parse_servant(raw("Chen Gong"))
    eng = engine([chen, servant("a")])
    eng.party[0].np = eng.party[1].np = 100
    assert CardChoice("np", 0) in eng.get_valid_cards()
    eng.party[1].buffs = [Buff(E.STUN, 0, 3, states=("cantBeSacrificed",))]
    assert CardChoice("np", 0) not in eng.get_valid_cards()
    eng = engine([chen])
    eng.party[0].np = 100
    assert CardChoice("np", 0) not in eng.get_valid_cards()
    # The only other one falls to its own NP first, so his NP does not happen and he keeps the gauge
    eng = engine([chen, parse_servant(raw("Arash"))], [enemy(atk=0)])
    eng.party[0].np = eng.party[1].np = 100
    result = eng.execute_cards([CardChoice("np", 1), CardChoice("np", 0), *pick(0)])
    assert "[Card] Chen Gong has nobody to sacrifice" in result.log
    assert eng.party[0].alive and eng.party[0].np >= 100 and not any(a.is_np and a.actor_idx == 0 for a in result.attacks)


def test_chen_gongs_victim_plays_no_more_cards():
    eng = engine([parse_servant(raw("Chen Gong")), servant("a"), servant("c")])
    eng.party[0].np = 100
    eng.hand = [replace(c, servant_idx=1) for c in eng.hand]
    result = eng.execute_cards([CardChoice("np", 0), *pick(0, 1)])
    assert result.log.count("[Card] a is defeated") == 2 and not any(a.actor_idx == 1 for a in result.attacks)


def test_one_unit_of_the_party():
    def reached(how, target=T.ALL_ALLIES, seed=0, **kw):
        eng = engine([servant(n, skills=(skill(Effect(E.ATK_UP, 0.1, 3, target, pick=how, **kw)),)) for n in "abc"], seed=seed)
        eng.party[1].hp, eng.party[2].hp = 400_000, 300_000
        eng.party[2].max_hp = 500_000  # 60% of it, more than b's 40%
        eng.use_skill(0, 0)
        return "".join(s.name for s in eng.party if s.has(E.ATK_UP))

    assert (reached("first", T.OTHER_ALLIES), reached("last", T.OTHER_ALLIES), reached("lowest_hp")) == ("b", "c", "b")
    assert {reached("random", seed=n) for n in range(20)} == {"a", "b", "c"}
    assert reached("first", T.OTHER_ALLIES, needs=("dragon",)) == ""
    crane = parse_servant(raw("Miss Crane"))
    eng = engine([servant("a"), servant("b"), crane], [enemy(atk=0)])
    np_turn(eng, 2)
    assert [(s.np >= 30, s.has(E.NP_DMG_UP)) for s in eng.party[:2]] == [(True, True), (False, False)]


# ---------- counters of single servants ----------

@pytest.mark.parametrize("number, mark, per, limit", [
    (343, "exaltation", 0.1, 12), (339, "like", 0.05, 10), (303, "vengeance", 0.25, 4),  # Charlemagne, Bunyan, Kagekiyo
    (388, "manuscriptComplete", 0.1, 10), (393, "elementalsWrath", 0.1, 10)])  # Chloe, Wandjina
def test_nps_that_count_the_users_own_counters(number, mark, per, limit):
    s = parse_servant(by_number(number))
    base = np_hit(s)
    assert not base.special
    marks = lambda n: [Buff(E.TRAIT_ADD, 0, 3, grants=(mark,)) for _ in range(n)]
    for n in (1, 3, limit, limit + 3):
        hit = np_hit(s, own_buffs=marks(n))
        assert hit.special and hit.damage == pytest.approx(base.damage * (1 + per * min(n, limit)), rel=1e-4)
    assert np_hit(s, foe_buffs=marks(3)).damage == base.damage  # not the target's


def test_aoko_uses_up_ten_magic_bullets_the_oldest_first():
    aoko = next(d for d in atlas() if (d["name"], d["collectionNo"]) == ("Aozaki Aoko", 0))  # after she transformed
    eng = engine([parse_servant(aoko)], [enemy(atk=0)])
    eng.party[0].buffs += [Buff(E.TRAIT_ADD, n, -1, grants=("magicBullet",)) for n in range(1, 13)]
    np_turn(eng)
    assert [b.value for b in eng.party[0].buffs if b.grants == ("magicBullet",) and b.value] == [11, 12]


def test_kiara_counts_mental_debuffs_and_heroine_xx_needs_both_traits():
    kiara = parse_servant(raw("Sessyoin Kiara (Moon Cancer)"))
    charm = [Buff(E.CHARM, 0, 3)]
    assert np_hit(kiara, charm * 2).damage == pytest.approx(np_hit(kiara).damage * 1.4, rel=1e-4)
    xx = parse_servant(raw("Mysterious Heroine XX (Alter)"))
    hit = lambda cls, *traits: _np_against(xx, enemy(class_name=cls, traits=frozenset(traits)))
    assert hit("ruler", "servant") == pytest.approx(hit("ruler") * 2, rel=1e-4)
    assert hit("shielder", "servant") == hit("shielder")


def _np_against(s, foe):
    eng = engine([s], [foe])
    return np_turn(eng).attacks[0].damage


def test_np_charges_that_count_states():
    def used(name, k, buffs=(), foes=1, allies=(), foe_traits=()):
        eng = engine([parse_servant(raw(name), np_level=5), *allies], [enemy(traits=frozenset(foe_traits)) for _ in range(foes)])
        eng.party[0].buffs += buffs
        eng.use_skill(0, k)
        return eng

    # Kingprotea: 20% for every proliferation, which are used up
    grown = [Buff(E.MAX_HP_UP, 4000, -1, states=("kingproteaProliferation",)) for _ in range(4)]
    eng = used("Kingprotea", 1, grown)
    assert eng.party[0].np == 80 and not count(eng.party[0], E.MAX_HP_UP)
    assert used("Kingprotea", 1).party[0].np == 0
    # Van Gogh curses herself three times first
    curse = Buff(E.CURSE, 100, 3)
    assert (used("Van Gogh", 0).party[0].np, used("Van Gogh", 0, [curse]).party[0].np) == (30, 40)
    # Lady Avalon and Heroine XX (Alter): for every enemy
    for foes in (1, 3):
        eng = used("Lady Avalon", 2, foes=foes)
        assert eng.party[0].np == 20 * foes
        assert not any(b.grants for u in (*eng.party, *eng.enemies) for b in u.buffs if not b.passive)
        assert used("Mysterious Heroine XX (Alter)", 2, foes=foes).party[0].np == 20 + 10 * foes
    # Kazuradrop: for every other Sakura on either side, and a turn less cooldown if there is none
    sakura = servant("bb", traits=frozenset({"sakuraSeries"}))
    alone, both = used("Kazuradrop", 1), used("Kazuradrop", 1, allies=[sakura], foe_traits=("sakuraSeries",))
    assert (alone.party[0].np, both.party[0].np) == (50, 150)


def test_every_ally_is_charged_by_its_own_count():
    eng = engine([parse_servant(by_number(388), np_level=2), servant("a"), servant("b")])
    for s, n in zip(eng.party, (1, 3, 0)):
        s.buffs += [Buff(E.TRAIT_ADD, 0, 5, grants=("manuscriptComplete",)) for _ in range(n)]
    eng.use_skill(0, 2)
    assert [s.np for s in eng.party] == [10, 30, 0]
    assert not any(b.grants == ("manuscriptComplete",) for s in eng.party for b in s.buffs)


def test_van_gogh_takes_all_curses_on_herself():
    eng = engine([parse_servant(raw("Van Gogh")), servant("a")], [enemy()])
    eng.party[1].buffs = [Buff(E.CURSE, 300, 3), Buff(E.BURN, 300, 3)]
    eng.enemies[0].buffs = [Buff(E.CURSE, 700, 3)]
    eng.use_skill(0, 2, 1)
    assert {b.value for b in eng.party[0].buffs if b.effect_type is E.CURSE} >= {300, 700}
    assert [b.effect_type for b in eng.party[1].buffs if b.effect_type in (E.CURSE, E.BURN)] == [E.BURN]
    assert not eng.enemies[0].has(E.CURSE)


def test_overcharge_adds_a_second_damage():
    for name, mults in (("Arash", [8, 10, 12, 14, 16]), ("Chen Gong", [9, 11.25, 13.5, 15.75, 18])):
        np_ = parse_servant(raw(name)).noble_phantasm
        assert [np_.at_overcharge(n).damage_mult for n in range(1, 6)] == mults


# ---------- changed class advantages ----------

def test_class_advantages_changed_by_buffs():
    def ratio(name, k, foe_class, defending=False):
        """Damage with the skill over damage without it."""
        damage = []
        for use in (False, True):
            eng = engine([parse_servant(raw(name))], [enemy(class_name=foe_class)])
            if use:
                eng.use_skill(0, k)
            pair = (eng.enemies[0], eng.party[0]) if defending else (eng.party[0], eng.enemies[0])
            mod = eng._class_mod(*pair)
            damage.append(F.class_advantage(*(u.class_name for u in pair)) if mod is None else mod)
        return tuple(damage)

    assert ratio("Kama", 2, "alterEgo") == (1, 2) and ratio("Kama", 2, "alterEgo", True) == (1.5, 0.5)
    assert ratio("Kama", 2, "rider") == (2, 2)
    assert ratio("Semiramis", 1, "caster") == (0.5, 1) and ratio("Semiramis", 1, "caster", True) == (2, 1)
    # Reines only takes the disadvantage away: "min" leaves a better one alone
    eng = engine([parse_servant(raw("Sima Yi (Reines)")), servant("s", class_name="archer")], [enemy(atk=0)])
    np_turn(eng)
    archer = eng.party[1]
    assert [F.class_advantage(c, "archer") for c in ("lancer", "berserker", "saber")] == [2, 1.5, 0.5]
    assert [eng._class_mod(enemy(class_name=c), archer) for c in ("lancer", "berserker", "saber")] == [1, 1, 0.5]
    # A passive: Kiara has the advantage over Rulers all the time, and it reaches the damage
    kiara = parse_servant(raw("Sessyoin Kiara"))
    plain = replace(kiara, passives=tuple(e for e in kiara.passives if e.effect_type is not E.CLASS_AFFINITY))
    foe = enemy(class_name="ruler")
    assert _np_against(kiara, foe) == pytest.approx(_np_against(plain, foe) * 1.5, rel=1e-4)


# ---------- coverage and replay ----------

def test_functions_that_do_nothing_are_not_gaps():
    f = {"funcType": "none", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [],
         "traitVals": [], "buffs": [], "svals": [{}]}
    skipped = []
    assert parse_effects([f, f | {"funcType": "displayBuffstring"}], {"self": T.SELF}, skipped) == [] == skipped


def test_audit_accounts_for_every_skipped_effect(capsys):
    from simulator import audit
    audit.main(str(DATA / "atlas_servants_na.json"))  # raises if its categories do not add up to what the parser skips
    servants, read, skipped = (int(n) for n in re.findall(r"\d+", capsys.readouterr().out)[:3])
    assert servants == 423 and read >= 5690 and skipped <= 110


def test_resistances_fields_and_traits_survive_random_battles_and_replays(tmp_path):
    from simulator.benchmark import play_random
    from simulator.replay import RecordingEngine, write_html
    names = ("Gawain", "Nemo", "Archetype: EARTH", "Zhang Jue", "Tezcatlipoca", "Aozaki Aoko", "Romulus=Quirinus", "Cleopatra",
             "Oberon", "Huang Feihu", "Kama", "Georgios")
    everyone = [parse_servant(raw(n), np_level=2) for n in names]
    for seed in range(8):
        party = [everyone[i] for i in np.random.default_rng(seed).permutation(len(everyone))[:6]]
        foe = enemy(max_hp=300000, atk=4000, passives=(Effect(E.DEBUFF_RESIST, 0.3, -1, versus=("buffCharm",)),),
                    skills=(skill(Effect(E.BUFF_BLOCK, 0, 3, T.ALL_ENEMIES, times=1), Effect(E.ATK_UP, 0.1, 3)),))
        setup = dict(party=party, waves=[[foe] * 2] * 2, seed=seed, field_traits=("fieldShore",) if seed % 2 else ())
        eng, quiet = RecordingEngine(), BattleEngine(enable_logging=False)
        for e in (eng, quiet):
            e.reset(**setup)
            play_random(e, seed)
        assert eng.get_state_snapshot() == quiet.get_state_snapshot()
        assert all(f["field"] == sorted(set(f["field"])) for f in eng.frames)
        assert json.dumps(eng.get_state_snapshot())
    write_html(eng.frames, tmp_path / "r.html")


def test_conditional_effects_survive_random_battles_and_replays(tmp_path):
    from simulator.benchmark import play_random
    from simulator.replay import RecordingEngine, write_html
    names = ("Gaius Julius Caesar", "Hassan of the Cursed Arm", "Aesc the Rain Witch", "Barghest", "Frankenstein", "Yui Shousetsu",
             "Tezcatlipoca", "Sizuki Soujyuro", "Passionlip", "Kingprotea", "UDK-Barghest", "Tenochtitlan", "Charlemagne", "Kazuradrop")
    everyone = [parse_servant(raw(n), np_level=2) for n in names]
    for seed in range(12):
        party = [everyone[i] for i in np.random.default_rng(seed).permutation(len(everyone))[:6]]
        foe = enemy(max_hp=300000, atk=4000, death_rate=0.5, skills=(skill(
            Effect(E.CURSE, 300, 3, T.ONE_ENEMY, probability=0.5), Effect(E.ATK_UP, 0.1, 3, after_func=1), Effect(E.DEF_UP, 0.1, 3, after_func=-1)),))
        eng, quiet = RecordingEngine(), BattleEngine(enable_logging=False)
        for e in (eng, quiet):
            e.reset(party, [[foe] * 2] * 2, seed)
            play_random(e, seed)
        assert eng.get_state_snapshot() == quiet.get_state_snapshot()
    write_html(eng.frames, tmp_path / "r.html")


def test_sacrifices_and_counters_survive_random_battles_and_replays(tmp_path):
    from simulator.benchmark import play_random
    from simulator.replay import RecordingEngine, write_html
    names = ("Chen Gong", "Arash", "Miss Crane", "Kingprotea", "Van Gogh", "Lady Avalon", "Chloe von Einzbern", "Wandjina",
             "Kama", "Sima Yi (Reines)", "Elisabeth Báthory (Halloween)", "Kōnstantînos XI", "Percival", "Duryodhana")
    everyone = [parse_servant(raw(n), np_level=2) for n in names]
    for seed in range(16):
        party = [everyone[0], *(everyone[1 + i] for i in np.random.default_rng(seed).permutation(len(everyone) - 1)[:5])]
        party = [equip_ce(s, "kaleidoscope_mlb") for s in party]
        eng, quiet = RecordingEngine(), BattleEngine(enable_logging=False)
        for e in (eng, quiet):
            e.reset(party, [[enemy(max_hp=300000, atk=4000, class_name="alterEgo")] * 2] * 2, seed)
            play_random(e, seed)
        assert eng.get_state_snapshot() == quiet.get_state_snapshot()
        write_html(eng.frames, tmp_path / "r.html")


def test_new_mechanics_survive_random_battles_and_replays(tmp_path):
    from simulator.benchmark import play_random
    from simulator.mystic_codes import MYSTIC_CODES
    from simulator.replay import RecordingEngine, write_html
    party = [parse_servant(by_number(n), np_level=2) for n in (268, 11, 220, 2, 424, 418)]
    assert [s.name for s in party] == ["Space Ishtar", "Emiya", "BB", "Altria Pendragon", "Kishinami Hakuno",
                                       "Mysterious Executor C.I.E.L"]
    for seed in range(8):
        eng = RecordingEngine()
        eng.reset(party, [[enemy(max_hp=300000, atk=4000, crit_rate=0.3)] * 2] * 2, seed, MYSTIC_CODES["mages_association"])
        play_random(eng, seed)
        assert all(len(f["hand"]) == 5 for f in eng.frames)
    write_html(eng.frames, tmp_path / "r.html")
    eng = RecordingEngine()
    eng.reset(party, [[enemy()]], 0)
    eng.use_skill(1, 2, np_choice=0)
    assert eng.frames[-1]["party"][1]["np_card"] == "B"


# ---------- branches, absorbed gauges and other effects of Pass 8 ----------

def chosen_and_random(name, k=2):
    return [e for e in parse_servant(raw(name)).skills[k].effects if e.choice is not None or e.roll]


def test_na_coverage_and_the_branches_that_are_read():
    from simulator import audit
    skipped = [f for data in atlas() for _, f in audit.skipped_functions(data)]
    assert len(skipped) == 46 and not any(audit.categorize(f) == 3 for f in skipped)
    assert [e.roll for e in chosen_and_random("Elisabeth Báthory (Brave)")] == [
        pytest.approx((i / 5, (i + 1) / 5)) for i in range(5)]
    assert [(e.roll, e.card) for e in parse_servant(by_number(346)).skills[2].effects if e.roll] == [((0, 0.5), A), ((0.5, 1), B)]
    assert [(e.choice, e.versus) for e in chosen_and_random("Kishinami Hakuno")] == [
        (0, ("attributeSky",)), (1, ("attributeEarth",)), (2, ("attributeHuman",))]
    assert [e.choice for e in chosen_and_random("Kukulcan")] == [1, 1]


def test_random_branches_take_exactly_one_side():
    enkidu, seen = parse_servant(raw("Enkidu")), []
    for seed in range(200):
        eng = engine([enkidu], seed=seed)
        eng.use_skill(0, 0)
        s = eng.party[0]
        assert s.total(E.BUSTER_UP) == 0.5 and s.total(E.QUICK_UP) + s.total(E.ARTS_UP) == 0.5
        seen.append(s.total(E.QUICK_UP) > 0)
    assert 70 < sum(seen) < 130
    # Effects of the same branch come together, and unequal weights are kept
    fs = [{"funcType": "gainStar", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [],
           "traitVals": [], "buffs": [], "svals": [{"Rate": 1000, "Value": v} | vals]}
          for v, vals in ((1, dict(ActSet=1, ActSetWeight=90)), (2, dict(ActSet=2, ActSetWeight=10)), (4, dict(ActSet=2)))]
    effects = parse_effects(fs, {"self": T.SELF}, [], live_conditions=True)
    assert [e.roll for e in effects] == [(0, 0.9), (0.9, 1), (0.9, 1)]
    eng = engine()
    stars = [eng._apply_effects(effects, eng.party[0], eng.party, eng.enemies, None, eng.enemies[0], []) for _ in range(500)]
    assert set(stars) == {1, 6} and 25 < stars.count(6) < 80


def test_skill_options_can_be_chosen_and_have_a_default():
    corday = parse_servant(raw("Charlotte Corday"))

    def bonus(choice):
        eng = engine([corday])
        assert eng.get_skill_choices(0, 2) == [0, 1, 2] and eng.get_skill_choices(0, 0) == []
        eng.use_skill(0, 2, choice=choice)
        return [eng.party[0].total(k) for k in (E.ARTS_UP, E.CRIT_DMG_UP, E.NP_DMG_UP)]

    assert [bonus(c) for c in (None, 0, 1, 2)] == [[0.3, 0, 0], [0.3, 0, 0], [0, 0.5, 0], [0, 0, 0.5]]
    for k, choice in ((2, 3), (0, 0)):
        with pytest.raises(ValueError, match="option"):
            engine([corday]).use_skill(0, k, choice=choice)
    # Without a choice Hakuno takes the option that is about the target, and the first one if none is
    for attribute, versus in (("sky", "attributeSky"), ("earth", "attributeEarth"), ("human", "attributeHuman"), ("star", "attributeSky")):
        eng = engine([parse_servant(raw("Kishinami Hakuno"))], [enemy(attribute=attribute)])
        eng.use_skill(0, 2)
        assert [b.versus for b in eng.party[0].buffs if b.effect_type is E.POWER_UP and not b.passive] == [(versus,)]


def test_kukulcan_pays_stars_for_her_bonus_if_there_are_enough():
    for stars, choice, options, bonus, left in ((25, None, [0, 1], 0.5, 15), (25, 0, [0, 1], 0.2, 25), (9, None, [0], 0.2, 9)):
        eng = engine([parse_servant(raw("Kukulcan"))])
        give_stars(eng, stars)
        assert eng.get_skill_choices(0, 0) == options
        eng.use_skill(0, 0, choice=choice)
        assert sum(b.value for b in eng.party[0].buffs if b.effect_type is E.ATK_UP and not b.passive) == pytest.approx(bonus)
        assert held_stars(eng) == left
    with pytest.raises(ValueError, match="option 1"):
        engine([parse_servant(raw("Kukulcan"))]).use_skill(0, 0, choice=1)


def test_soujuurou_changes_his_cards_a_turn_later():
    eng = engine([parse_servant(raw("Sizuki Soujyuro"))], [enemy(atk=0)])
    eng.use_skill(0, 2, choice=1)
    assert {c.card_type for c in eng.hand} != {A}
    eng.execute_cards(pick(0, 1, 2))
    assert {c.card_type for c in eng.hand} == {A} and eng.party[0].total(E.ARTS_UP) == pytest.approx(0.3)


def test_absorbing_takes_only_what_is_there():
    eng = engine([parse_servant(raw("Mysterious Alter Ego Λ")), servant("a"), servant("b")])
    eng.party[1].np, eng.party[2].np = 50, 10
    eng.use_skill(0, 2)
    assert [s.np for s in eng.party] == [40, 20, 0]
    eng = engine([parse_servant(raw("Yang Guifei"))], [enemy(charge_max=5), enemy(charge_max=5), enemy(charge_max=5)])
    for e, charge in zip(eng.enemies, (3, 1, 0)):
        e.charge = charge
    eng.use_skill(0, 1)
    assert eng.party[0].np == 40 and [e.charge for e in eng.enemies] == [2, 0, 0]
    eng = engine([parse_servant(raw("Carmilla (Rider)"))], [enemy(), enemy(max_hp=500)])
    eng.party[0].hp = 1
    eng.use_skill(0, 2)
    assert eng.party[0].hp == 1 + 2000 + 499 and [e.hp for e in eng.enemies] == [10**8 - 2000, 1]
    eng = engine([parse_servant(raw("Sizuki Soujyuro"), np_level=2)])
    eng.party[0].np = 60
    eng.use_skill(0, 1)
    assert eng.party[0].np == 120


def test_oberon_doubles_np_damage_buffs_only():
    eng = engine([parse_servant(raw("Oberon")), servant("dps")])
    eng.use_skill(0, 0)
    dps, foe = eng.party[1], eng.enemies[0]
    before = dps.np_dmg_mod(foe)
    dps.buffs.append(Buff(E.NP_DMG_DOWN, 0.1, 3))
    eng.use_skill(0, 2, 1)
    assert before == pytest.approx(0.3) and dps.np_dmg_mod(foe) == pytest.approx(0.5)


def test_invincible_becomes_special_and_what_goes_through_it():
    eng = engine([parse_servant(raw("Kukulcan")), servant("b")])
    eng.use_skill(0, 2)
    s, foe = eng.party[0], eng.enemies[0]
    assert s.has(E.SPECIAL_INVULN) and not s.has(E.INVULN)
    foe.buffs = [Buff(E.IGNORE_INVULN, 0, 3)]
    assert eng._blocked(foe, s)
    foe.buffs = [Buff(E.IGNORE_SPECIAL_INVULN, 0, 3)]
    assert not eng._blocked(foe, s)
    for kind, stopped in ((E.INVULN, False), (E.EVADE, True)):
        eng.party[1].buffs = [Buff(kind, 0, 3)]
        assert bool(eng._blocked(foe, eng.party[1])) is stopped
    assert [e.effect_type for e in parse_servant(raw("Kishinami Hakuno")).noble_phantasm.pre_effects] == [E.IGNORE_SPECIAL_INVULN]


def test_double_hits_gain_more_for_the_same_damage():
    def first(*buffs):
        eng = engine([servant(star_rate=1.0)])
        eng.party[0].buffs += buffs
        return eng.execute_cards(pick(0, 1, 2)).attacks[0]

    once, twice = first(), first(Buff(E.MULTI_HIT, 2, 3, on=("faceCard",)))
    assert twice.damage == once.damage and twice.np_gain == pytest.approx(2 * once.np_gain) and twice.stars == 2 * once.stars
    musashi = parse_servant(raw("Miyamoto Musashi"))
    assert [e.value for e in musashi.skills[0].effects if e.effect_type is E.MULTI_HIT] == [2]
    assert np_hit(servant()).np_gain == np_hit(servant(), own_buffs=[Buff(E.MULTI_HIT, 2, 3, on=("faceCard",))]).np_gain


def test_use_rates_are_rolled_every_time():
    astolfo = parse_servant(raw("Astolfo"))
    eng, stars, crits = engine([astolfo]), [], []
    eng.use_skill(0, 2)
    s = eng.party[0]
    assert {b.effect_type for b in s.buffs if b.use_rate == 0.65} == {E.STAR_REGEN, E.STAR_DROP_UP, E.CRIT_DMG_UP}
    for _ in range(400):
        eng._roll_uses(s)
        stars.append(s.total(E.STAR_REGEN))
        crits.append(s.crit_mod(Q, eng.enemies[0]))
    assert set(stars) == {0, 10} and 0.55 < stars.count(10) / 400 < 0.75
    assert any(bool(a) != (c > 0.1) for a, c in zip(stars, crits))  # each buff on its own
    # Kirei: one sure Guts and one that works 80% of the time, which is used first and does not run out
    kirei, saved = parse_servant(raw("Kotomine Kirei")), 0
    for seed in range(100):
        eng = engine([kirei], seed=seed)
        eng.use_skill(0, 2)
        for _ in range(2):
            eng.party[0].hp = 0
            eng._try_guts(eng.party[0])
        saved += eng.party[0].alive
    assert 85 < saved < 100  # falls only if the roll fails twice: 4%


def test_guts_with_a_share_of_max_hp():
    eng = engine([parse_servant(raw("Aŋra Mainiiu"))])
    eng.use_skill(0, 2)
    s = eng.party[0]
    s.hp = 0
    assert eng._try_guts(s) and s.hp == s.max_hp // 2 and not eng._try_guts(s)


def test_healing_charge_and_flat_damage_effects():
    eng = engine([servant()])
    s, foe = eng.party[0], eng.enemies[0]
    s.hp, s.buffs = 1, [Buff(E.HEAL_GIVEN_UP, 1.0, 3)]
    eng._apply_effects([Effect(E.HEAL, 1000)], s, eng.party, eng.enemies, s, foe, [])
    assert s.hp == 2001
    # No healing at all, whatever raises it
    eng = engine([parse_servant(raw("Larva/Tiamat"))])
    foe = eng.enemies[0]
    foe.hp, foe.buffs = 1, [Buff(E.HEAL_UP, 5.0, 3)]
    eng.use_skill(0, 0)
    foe.heal(1000)
    assert foe.hp == 1
    # Lady Avalon: the next charge does not come, the one after does
    eng = engine([parse_servant(raw("Lady Avalon"))], [enemy(charge_max=5, atk=0)])
    eng.use_skill(0, 2)
    charges = []
    for _ in range(2):
        eng.execute_cards(pick(0, 1, 2))
        charges.append(eng.enemies[0].charge)
    assert charges == [0, 1]
    eng = engine([servant()], [enemy(charge_max=0, atk=0)])  # no gauge, so nothing to hold back
    eng.enemies[0].buffs = [Buff(E.CHARGE_SLOW, 1, -1, 1)]
    eng.execute_cards(pick(0, 1, 2))
    assert eng.enemies[0].has(E.CHARGE_SLOW)
    plain = np_hit(servant()).damage
    assert np_hit(servant(), [Buff(E.DAMAGE_TAKEN_PLUS, 2000, 5)]).damage == plain + 2000
    cut = Buff(E.DAMAGE_CUT, 1000, 5)
    assert np_hit(servant(), [cut]).damage == plain - 1000
    assert np_hit(servant(), [cut], [Buff(E.IGNORE_DAMAGE_CUT, 0, 1)]).damage == plain


def test_cait_cu_extends_only_the_listed_buffs():
    eng = engine([parse_servant(raw("Cait Cú MikoCer"))])
    s, foe = eng.party[0], eng.enemies[0]
    s.buffs = [Buff(E.NP_REGEN, 10, 2), Buff(E.STAR_REGEN, 5, -1), Buff(E.CRIT_DMG_UP, 0.1, 2)]
    foe.buffs = [Buff(E.CURSE, 100, 1), Buff(E.DEF_DOWN, 0.1, 1)]
    eng.use_skill(0, 0)
    assert [b.turns for b in s.buffs[:3]] == [5, -1, 2] and [b.turns for b in foe.buffs] == [4, 1]


def test_gilgamesh_helps_servants_that_are_sky_only():
    eng = engine([servant("sky", attribute="sky", traits=frozenset({"servant"})), parse_servant(raw("Gilgamesh")),
                  servant("earth", attribute="earth", traits=frozenset({"servant"}))])
    eng.use_skill(1, 0)
    assert [s.total(E.NP_DMG_UP) for s in (eng.party[0], eng.party[2])] == [0.2, 0]


def test_the_observation_counts_one_branch():
    three = [Effect(E.NP_DMG_UP, 0.5, 3, choice=i) for i in range(3)]
    assert _encode_effects(three)[0] == pytest.approx(0.5) and _encode_effects([replace(three[0], choice=1)])[0] == 0.5
    assert _encode_effects([Effect(E.NP_DMG_UP, 0.5, 3, roll=(0, 0.2))])[0] == pytest.approx(0.1)


def test_pass_8_servants_survive_random_battles_and_replays(tmp_path):
    from simulator.benchmark import play_random
    from simulator.replay import RecordingEngine, write_html
    names = ("Elisabeth Báthory (Brave)", "Enkidu", "Van Gogh (Miner)", "Charlotte Corday", "Sizuki Soujyuro",
             "Leonardo da Vinci (Ruler)", "Kukulcan", "Oberon", "Astolfo", "Kotomine Kirei", "Yang Guifei", "Miyamoto Musashi",
             "Cait Cú MikoCer", "Amor (Caren)", "Baobhan Sith", "Aŋra Mainiiu", "Lancelot")
    everyone = [parse_servant(raw(n), np_level=2) for n in names]
    for seed in range(12):
        party = [equip_ce(everyone[i], "kaleidoscope_mlb") for i in np.random.default_rng(seed).permutation(len(everyone))[:6]]
        eng, quiet = RecordingEngine(), BattleEngine(enable_logging=False)
        for e in (eng, quiet):
            e.reset(party, [[enemy(max_hp=300000, atk=4000, charge_max=3)] * 2] * 2, seed)
            play_random(e, seed)
        assert eng.get_state_snapshot() == quiet.get_state_snapshot()
    write_html(eng.frames, tmp_path / "r.html")
