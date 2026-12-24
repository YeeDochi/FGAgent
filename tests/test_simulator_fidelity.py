"""Growth levels, told-apart status effects, status special attacks, enemy skills and skill costs."""
import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest

from simulator.engine import BattleEngine, CardChoice
from simulator.features import effect_features
from simulator.models import (
    DEBUFFS, Buff, CardType, Effect, EffectType as E, Enemy, NoblePhantasm, Servant, Skill, TargetType as T,
)
from simulator.quests import load_quest, parse_enemy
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
    parse_servant(raw("Abigail Williams"), skipped)  # special attack against terror, which is not simulated
    assert "addStateShort upDamageIndividuality" in skipped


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
    eng = engine(party, [moriarty, enigma], seed=3)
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


# ---------- everything together ----------

def test_features_cover_the_new_effects():
    for kind in (E.BURN, E.POISON, E.CURSE):
        assert effect_features((Effect(kind, 1000, 3, T.ONE_ENEMY),)).max(axis=0)[0] == pytest.approx(0.1)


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
