from copy import deepcopy
from dataclasses import FrozenInstanceError, replace

import pytest

from simulator import (
    CRAFT_ESSENCES, SERVANT_POOL, BattleEngine, CardChoice, CraftEssence, MysticCode, equip_ce, load_preset,
)
from simulator.models import (
    CardType, Effect, EffectType as E, Enemy, NoblePhantasm, Servant, Skill, TargetType as T,
)

B, A, Q, EX = CardType.BUSTER, CardType.ARTS, CardType.QUICK, CardType.EXTRA
FACE = [CardChoice("card", i) for i in range(3)]


def servant(name="s", **kw):
    base = dict(
        name=name, class_name="shielder", max_hp=10000, atk=10000, deck=(B, B, A, A, Q),
        hits={B: (100,), A: (100,), Q: (100,), EX: (100,)},
        np_gain=0.0, np_gain_def=0.0, star_rate=0.0, star_weight=100,
        skills=(), noble_phantasm=NoblePhantasm("np", B, 4.0, True),
    )
    return Servant(**(base | kw))


def enemy(hp=10**8, **kw):
    """Sturdy, harmless and worth no stars unless told otherwise."""
    return Enemy(**(dict(name="e", class_name="shielder", max_hp=hp, atk=0, charge_max=0, star_mod=-10.0) | kw))


def battle(*party, waves=None, seed=0):
    eng = BattleEngine()
    eng.reset(party, waves or [[enemy()]], seed)
    return eng


def turn(eng, *first):
    """Play the given choices, then fill up with hand cards. Hands are rainbow, so no chain pays out."""
    eng.hand = [replace(c, card_type=t, stars=0) for c, t in zip(eng.hand, (B, A, Q, B, A))]
    return eng.execute_cards([*first, *FACE][:3])


def buff(unit, effect_type):
    return next((b for b in unit.buffs if b.effect_type is effect_type), None)


# ---------- presets and equip_ce ----------

@pytest.mark.parametrize("key,atk,hp,np,effects", [
    ("kaleidoscope", 2000, 0, 80, []),
    ("kaleidoscope_mlb", 2000, 0, 100, []),
    ("black_grail", 2400, 0, 0, [(E.NP_DMG_UP, 0.6, -1, None), (E.HP_DRAIN, 500, -1, None)]),
    ("black_grail_mlb", 2400, 0, 0, [(E.NP_DMG_UP, 0.8, -1, None), (E.HP_DRAIN, 500, -1, None)]),
    ("imaginary_element", 750, 1125, 60, []),
    ("imaginary_element_mlb", 750, 1125, 75, []),
    ("fragment_of_2030", 0, 3000, 0, [(E.STAR_REGEN, 8, -1, None)]),
    ("fragment_of_2030_mlb", 0, 3000, 0, [(E.STAR_REGEN, 10, -1, None)]),
    ("golden_sumo", 2000, 0, 50, [(E.ATK_UP, 0.15, -1, None)]),
    ("aerial_drive", 2000, 0, 50, [(E.BUSTER_UP, 0.1, -1, None), (E.NP_DMG_UP, 0.1, -1, None)]),
    ("prisma_cosmos", 1000, 1500, 0, [(E.NP_REGEN, 8, -1, None)]),
    ("prisma_cosmos_mlb", 1000, 1500, 0, [(E.NP_REGEN, 10, -1, None)]),
    ("poster_girl", 0, 3000, 0, [(E.TAUNT, 0, 3, None), (E.ATK_UP, 0.6, 3, None)]),
    ("volumen_hydrargyrum", 0, 3000, 0, [(E.INVULN, 0, -1, 3), (E.DAMAGE_PLUS, 200, -1, None)]),
    ("holy_night_supper", 2000, 0, 50, [(E.CRIT_DMG_UP, 0.15, -1, None), (E.NP_DMG_UP, 0.15, -1, None)]),
    ("cranking", 2000, 0, 50, [(E.BUSTER_UP, 0.08, -1, None), (E.NP_DMG_UP, 0.15, -1, None)]),
    ("traces_of_christmases_past", 2000, 0, 50, [(E.QUICK_UP, 0.1, -1, None), (E.NP_GAIN_UP, 0.1, -1, None)]),
    ("ocean_flyer", 2000, 0, 50, [(E.ARTS_UP, 0.08, -1, None), (E.NP_DMG_UP, 0.15, -1, None)]),
    ("first_sunrise", 2000, 0, 50, [(E.BUSTER_UP, 0.2, -1, None)]),
    ("devilish_bodhisattva", 1000, 1600, 60, [(E.OVERCHARGE_UP, 2, -1, 1)]),
    ("fondant_au_chocolat", 2000, 0, 50, [(E.POWER_UP, 0.3, -1, None)]),
])
def test_presets(key, atk, hp, np, effects):
    ce = CRAFT_ESSENCES[key]
    assert (ce.atk, ce.hp, ce.starting_np) == (atk, hp, np)
    assert [(e.effect_type, e.value, e.turns, e.times) for e in ce.effects] == effects
    s = battle(equip_ce(servant(), key)).party[0]
    assert (s.atk, s.max_hp, s.hp, s.np) == (10000 + atk, 10000 + hp, 10000 + hp, np)


def test_preset_table_is_complete():
    assert len(CRAFT_ESSENCES) == 21
    assert len({ce.name for ce in CRAFT_ESSENCES.values()}) == 21
    with pytest.raises(FrozenInstanceError):
        CRAFT_ESSENCES["kaleidoscope"].atk = 1


def test_equip_ce_does_not_mutate_the_template():
    template = SERVANT_POOL["artoria"]
    before = deepcopy(template)
    equipped = equip_ce(template, "black_grail_mlb")
    eng = battle(equipped)
    turn(eng)
    assert template == before and template.ce is None
    assert equipped is not template and equipped.ce is CRAFT_ESSENCES["black_grail_mlb"]
    # The equipped servant is a reusable template too: a second battle must not add the stats twice
    assert equipped == replace(before, ce=equipped.ce)
    eng.reset([equipped], [[enemy()]], 0)
    assert eng.party[0].atk == before.atk + 2400


def test_equip_ce_takes_objects_replaces_and_rejects_unknown_names():
    custom = CraftEssence("Custom", atk=1, hp=2)
    s = equip_ce(equip_ce(servant(), "kaleidoscope"), custom)
    s = battle(s).party[0]
    assert (s.ce, s.atk, s.max_hp, s.np) == (custom, 10001, 10002, 0)
    with pytest.raises(ValueError, match="unknown craft essence"):
        equip_ce(servant(), "nope")


# ---------- engine ----------

def test_kaleidoscope_starting_np():
    eng = battle(equip_ce(servant("a"), "kaleidoscope"), equip_ce(servant("b"), "kaleidoscope_mlb"), servant("c"))
    assert [s.np for s in eng.party] == [80, 100, 0]
    assert [s.atk for s in eng.party] == [12000, 12000, 10000]
    assert [c.index for c in eng.get_valid_cards() if c.kind == "np"] == [1]
    result = turn(eng, CardChoice("np", 1))
    assert result.turn == 1 and result.attacks[0].is_np and result.attacks[0].damage > 0


@pytest.mark.parametrize("np_level,expected", [(1, 100), (2, 150), (5, 150)])
def test_starting_np_respects_the_gauge_limit(np_level, expected):
    ce = CraftEssence("150%", starting_np=150.0)
    assert battle(equip_ce(load_preset("artoria", np_level), ce)).party[0].np == expected


def test_black_grail_boosts_excalibur():
    def excalibur(ce):
        # Same ATK and seed on both sides, so only the NP damage buff differs
        eng = battle(equip_ce(SERVANT_POOL["artoria"], ce))
        eng.party[0].np = 100.0
        result = turn(eng, CardChoice("np", 0))
        return result.attacks[0].damage, result.attacks[1].damage

    np_plain, card_plain = excalibur(CraftEssence("plain", atk=2400))
    np_grail, card_grail = excalibur("black_grail_mlb")
    assert np_grail == pytest.approx(np_plain * 1.8, abs=2)
    assert card_grail == card_plain  # face cards do not profit


def test_black_grail_drains_every_turn_and_can_kill():
    eng = battle(equip_ce(servant("a", max_hp=1200), "black_grail_mlb"), servant("b"))
    hp = []
    for _ in range(3):
        turn(eng)
        hp.append(eng.party[0].hp)
    assert hp == [700, 200, 0] and eng.party[1].hp == 10000


def test_black_grail_drain_cannot_kill_on_wave_clear():
    eng = battle(equip_ce(servant(max_hp=400), "black_grail_mlb"), waves=[[enemy(1)], [enemy()]])
    assert turn(eng).wave_cleared
    assert eng.party[0].hp == 1 and eng.state == "ongoing"
    assert buff(eng.party[0], E.NP_DMG_UP) and buff(eng.party[0], E.HP_DRAIN)


def test_permanent_ce_effects_cannot_be_removed():
    clear = Skill("clear", 5, (Effect(E.BUFF_CLEAR), Effect(E.DEBUFF_CLEAR)))
    eng = battle(equip_ce(servant(skills=(clear,)), "black_grail_mlb"))
    eng.use_skill(0, 0)
    assert [(b.effect_type, b.turns, b.passive) for b in eng.party[0].buffs] == [
        (E.NP_DMG_UP, -1, True), (E.HP_DRAIN, -1, True)]


@pytest.mark.parametrize("key,stars", [("fragment_of_2030", 8), ("fragment_of_2030_mlb", 10)])
def test_fragment_of_2030_gives_stars_every_turn(key, stars):
    eng = battle(equip_ce(servant(), key))
    assert [turn(eng).stars_gained for _ in range(4)] == [stars] * 4
    assert sum(c.stars for c in eng.hand) == stars


@pytest.mark.parametrize("key,gain", [("prisma_cosmos", 8), ("prisma_cosmos_mlb", 10)])
def test_prisma_cosmos_charges_np_every_turn(key, gain):
    eng = battle(equip_ce(servant(), key))
    got = []
    for _ in range(4):
        turn(eng)
        got.append(eng.party[0].np)
    assert got == [gain * n for n in range(1, 5)]


def test_poster_girl_lasts_three_turns():
    eng = battle(equip_ce(servant("a"), "poster_girl"), servant("b"), servant("c"),
                 waves=[[enemy(atk=100, max_actions=3)]])
    assert [(b.effect_type, b.passive) for b in eng.party[0].buffs] == [(E.TAUNT, False), (E.ATK_UP, False)]
    for n in range(1, 4):
        assert eng.party[0].atk_mod == 0.6, f"turn {n}"  # still up when the cards of turn 3 are played
        hp = eng.party[0].hp
        turn(eng)
        # Taunt also covers the enemy half of turn 3
        assert eng.party[0].hp < hp and [s.hp for s in eng.party[1:]] == [10000, 10000]
    assert eng.party[0].atk_mod == 0 and not eng.party[0].buffs
    for _ in range(5):
        turn(eng)
    assert any(s.hp < 10000 for s in eng.party[1:])


def test_timed_ce_effects_wait_in_reserve():
    change = Skill("Order Change", 13, (Effect(E.ORDER_CHANGE),))
    eng = BattleEngine()
    eng.reset([servant("a"), servant("b"), servant("c"), equip_ce(servant("d"), "poster_girl")], [[enemy()]], 0,
              MysticCode("mc", (change,)))
    for _ in range(4):
        turn(eng)
    eng.order_change(0, 0)
    assert eng.party[0].name == "d" and eng.party[0].atk_mod == 0.6 and buff(eng.party[0], E.TAUNT).turns == 3


def test_volumen_hydrargyrum_blocks_three_hits():
    eng = battle(equip_ce(servant(), "volumen_hydrargyrum"), waves=[[enemy(atk=1000)]])
    for left in (2, 1, 0):
        turn(eng)
        assert eng.party[0].hp == 13000
        invuln = buff(eng.party[0], E.INVULN)
        assert (invuln.times if invuln else 0) == left
    assert buff(eng.party[0], E.DAMAGE_PLUS)
    turn(eng)
    assert eng.party[0].hp < 13000


def test_volumen_hydrargyrum_adds_flat_damage():
    plain, volumen = (turn(battle(equip_ce(servant(), ce))).attacks[0].damage
                      for ce in (CraftEssence("plain", hp=3000), "volumen_hydrargyrum"))
    assert volumen - plain == 200


def test_ce_effects_can_reach_allies():
    ce = CraftEssence("team", effects=(Effect(E.ARTS_UP, 0.1, -1, T.OTHER_ALLIES), Effect(E.ATK_UP, 0.1, 2, T.ALL_ALLIES)))
    eng = battle(equip_ce(servant("a"), ce), servant("b"))
    assert [[(b.effect_type, b.passive) for b in s.buffs] for s in eng.party] == [
        [(E.ATK_UP, False)], [(E.ARTS_UP, True), (E.ATK_UP, False)]]


def test_snapshot_names_the_ce_of_party_and_reserve():
    eng = battle(equip_ce(servant("a"), "kaleidoscope_mlb"), servant("b"), servant("c"),
                 equip_ce(servant("d"), "prisma_cosmos"), servant("e"))
    snap = eng.get_state_snapshot()
    assert [s["ce"] for s in snap["party"]] == ["Kaleidoscope (MLB)", None, None]
    assert [s["ce"] for s in snap["reserve"]] == ["Prisma Cosmos", None]
    assert snap["party"][0]["max_hp"] == 10000 and snap["party"][0]["atk"] == 12000 and snap["reserve"][0]["hp"] == 11500


def test_devilish_bodhisattva_raises_the_overcharge_of_one_np():
    ramp = tuple(NoblePhantasm("n", B, 4.0 + n) for n in range(1, 5))
    s = servant(noble_phantasm=NoblePhantasm("n", B, 4.0, overcharged=ramp), max_hp=10**6)
    eng = battle(equip_ce(s, "devilish_bodhisattva"))
    for overcharge in ("(OC 3)", ""):
        eng.party[0].np = 100
        [line] = [x for x in turn(eng, CardChoice("np", 0)).log if x.startswith("[NP] s: n")]
        assert line == f"[NP] s: n {overcharge}".rstrip()


def test_fondant_au_chocolat_only_helps_against_the_divine():
    def hit(ce, **foe):
        eng = battle(equip_ce(servant(), ce), waves=[[enemy(**foe)]])
        return turn(eng).attacks[0].damage

    plain = CraftEssence("same stats", atk=2000)
    assert hit("fondant_au_chocolat") == hit(plain)
    divine = dict(traits=frozenset({"divine"}))
    assert hit("fondant_au_chocolat", **divine) == pytest.approx(hit(plain, **divine) * 1.3, rel=1e-3)
