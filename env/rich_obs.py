"""Observation block that `FGOSimEnv(rich_obs=True)` appends to the usual 338 numbers; those keep their places.

It holds what the first 338 leave out: expected damage against every enemy, overcharge, break bars, the whole class
matrix, each kind of buff, which cards and NPs are already chosen, and what every skill really does in this situation.
Nothing here may use the engine's rng: looking at the battle must not change it.
"""
from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from simulator import formulas as F
from simulator.models import CardType, Combatant, Effect, Servant, Skill
from simulator.models import EffectType as E
from simulator.models import TargetType as T

if TYPE_CHECKING:
    from .fgo_sim_env import FGOSimEnv

COLORS = CardType.BUSTER, CardType.ARTS, CardType.QUICK
FIELDS = "fieldSunlight", "fieldShore", "fieldCity", "fieldForest", "fieldBurning"

# What an effect does, one number per kind: (name, the value that counts as 1 or 0 for yes/no, effect types)
KINDS: tuple[tuple[str, float, tuple[E, ...]], ...] = (
    ("attack", 1, (E.ATK_UP,)),
    ("special attack", 1, (E.POWER_UP,)),
    ("NP strength", 1, (E.NP_DMG_UP, E.NP_DMG_BOOST)),
    ("Buster", 1, (E.BUSTER_UP,)),
    ("Arts", 1, (E.ARTS_UP,)),
    ("Quick", 1, (E.QUICK_UP,)),
    ("critical strength", 2, (E.CRIT_DMG_UP,)),
    ("stars now", 50, (E.STAR_GAIN,)),
    ("stars later", 50, (E.STAR_REGEN,)),
    ("star rate", 1, (E.STAR_DROP_UP,)),
    ("star weight", 10, (E.STAR_WEIGHT_UP,)),
    ("NP now", 100, (E.NP_CHARGE, E.NP_ABSORB)),
    ("NP later", 100, (E.NP_REGEN,)),
    ("NP gain", 1, (E.NP_GAIN_UP, E.DEF_NP_GAIN_UP)),
    ("overcharge", 4, (E.OVERCHARGE_UP,)),
    ("healing", 10000, (E.HEAL, E.HP_REGEN, E.MAX_HP_UP, E.HP_ABSORB)),
    ("dodge", 0, (E.EVADE, E.INVULN, E.SPECIAL_INVULN)),
    ("guts", 0, (E.GUTS, E.GUTS_RATE)),
    ("taunt", 0, (E.TAUNT,)),
    ("defence", 1, (E.DEF_UP,)),
    ("damage cut", 3000, (E.DAMAGE_CUT,)),
    ("defence down", 1, (E.DEF_DOWN, E.CARD_RES_DOWN)),
    ("attack down", 1, (E.ATK_DOWN, E.NP_DMG_DOWN, E.CRIT_CHANCE_DOWN)),
    ("stun", 0, (E.STUN, E.CHARM)),
    ("seal", 0, (E.SKILL_SEAL, E.NP_SEAL, E.BUFF_BLOCK)),
    ("charge down", 3, (E.CHARGE_DOWN, E.CHARGE_ABSORB)),
    ("cooldown down", 5, (E.COOLDOWN_DOWN,)),
    ("buff removal", 0, (E.BUFF_CLEAR, E.STATE_CLEAR)),
    ("cleansing", 0, (E.DEBUFF_CLEAR, E.DEBUFF_IMMUNE, E.DEBUFF_RESIST)),
    ("piercing", 0, (E.IGNORE_INVULN, E.SURE_HIT, E.IGNORE_DEF, E.IGNORE_SPECIAL_INVULN)),
    ("damage over time", 5000, (E.CURSE, E.BURN, E.POISON)),
    ("death", 0, (E.INSTANT_DEATH, E.FORCE_DEATH, E.HP_LOSS_LETHAL)),
    ("cost", 0, (E.HP_LOSS, E.NP_LOSS, E.STAR_LOSS)),
    ("traits and field", 0, (E.TRAIT_ADD, E.FIELD_ADD, E.CLASS_AFFINITY)),
    ("cards", 0, (E.CARD_CHANGE, E.CARD_SHUFFLE, E.CARD_LOCK, E.MULTI_HIT, E.NP_CHANGE)),
    ("anything else", 0, ()),
)
KIND_OF = {effect: (k, scale) for k, (_, scale, effects) in enumerate(KINDS) for effect in effects}
OTHER, COST = len(KINDS) - 1, KIND_OF[E.HP_LOSS][0]
# Also: has a trigger; for the user, one ally, the team, the enemy; how long; share of the effects that do nothing now
CODE_DIM = len(KINDS) + 7
ALLIES = T.SELF, T.ONE_ALLY, T.ALL_ALLIES, T.OTHER_ALLIES, T.NOT_ONE_ALLY
HARMFUL = {effect for name, _, effects in KINDS for effect in effects
           if name in ("defence down", "attack down", "stun", "seal", "damage over time", "death")}

GLOBAL_X = 4 + len(FIELDS) + 3 * 3  # what is still to come, field, colors of the chosen cards in order
FRONT_X = 14 + 3 * 3 + CODE_DIM + 3 * CODE_DIM  # state, against each enemy, NP, skills (last, see token_policy.py)
RESERVE_X = 5 + 3 + 3 * (1 + CODE_DIM)
MASTER_X = CODE_DIM
ENEMY_X = 14 + 3
HAND_X = 5
FRONT_E, RESERVE_E = 6, 9  # at the very end: how long buffs last, and what the reserve wears
RICH_DIM = GLOBAL_X + 3 * (FRONT_X + RESERVE_X + MASTER_X + ENEMY_X) + 5 * HAND_X + 3 * (FRONT_E + RESERVE_E)
STRONGER = E.ATK_UP, E.NP_DMG_UP, E.POWER_UP, E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP
GUARDS = E.EVADE, E.INVULN, E.SPECIAL_INVULN


def _clip(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else float(x)


def _signed(x: float) -> float:
    """Buffs minus debuffs: 0.5 = none, 0 and 1 = -200% and +200%."""
    return _clip(0.5 + x / 4)


# ---------- damage ----------

def _mods(user: Combatant, foe: Combatant, card: CardType, attack: set[str], ignore_def: bool = False) -> dict[str, Any]:
    """BattleEngine._battle_mods with an average damage roll, and so without its rng."""
    def_up = 0 if ignore_def or user.has(E.IGNORE_DEF) else foe.total(E.DEF_UP, foe=user)
    cut = 0 if user.has(E.IGNORE_DAMAGE_CUT) else foe.total(E.DAMAGE_CUT, card, attack=attack)
    return dict(
        atk_class=user.class_name, def_class=foe.class_name, atk_attr=user.attribute, def_attr=foe.attribute,
        atk_mod=user.total(E.ATK_UP, foe=foe) - user.total(E.ATK_DOWN, foe=foe),
        def_mod=def_up - foe.total(E.DEF_DOWN, foe=user), card_mod=user.card_mod(card, foe, attack),
        power_mod=user.total(E.POWER_UP, card, foe, attack),
        flat_damage=user.total(E.DAMAGE_PLUS) - cut + foe.total(E.DAMAGE_TAKEN_PLUS),
    )


def np_damage(eng: Any, user: Servant, foe: Combatant, nps_before: int = 0) -> float:
    """What the NP of `user` does to `foe` on average, at 100% NP if the gauge is not full yet."""
    np_ = user.noble_phantasm.at_overcharge(min(max(int(user.np // F.FULL_NP), 1) + nps_before + int(user.total(E.OVERCHARGE_UP)), 5))
    if not np_.damage_mult:
        return 0.0
    special = eng._special_mult(user if np_.special_own else foe, np_.special_traits, np_.special_mult,
                                np_.special_per_state, np_.special_state_limit, np_.special_all)
    mods = _mods(user, foe, np_.card_type, eng._attack_traits(np_.card_type, False, True), np_.ignore_def)
    return F.np_damage(user.atk, np_.card_type, np_.damage_mult + eng._hp_low_bonus(user, np_.hp_low_mult),
                       np_dmg_mod=user.np_dmg_mod(foe), special_mult=special, class_mod=eng._class_mod(user, foe), **mods)


def card_damage(eng: Any, user: Servant, foe: Combatant, card: Any, position: int, first: CardType) -> float:
    """Expected damage of a face card with its present chance to crit."""
    kind, chance = card.card_type, F.crit_chance(card.stars)
    args = dict(first_card=first, class_mod=eng._class_mod(user, foe),
                **_mods(user, foe, kind, eng._attack_traits(kind, False, False)))
    normal = F.card_damage(user.atk, kind, position, **args)
    crit = F.card_damage(user.atk, kind, position, crit=True, crit_mod=user.crit_mod(kind, foe), **args) if chance else 0.0
    return (1 - chance) * normal + chance * crit


# ---------- skills ----------

def _worth(ef: Effect, eng: Any, foe: Combatant | None, party: Sequence[Servant]) -> float:
    """0 to 1: how much of the effect works in this situation. Buffs against a trait only help against such an enemy."""
    if any(wanted and not any(t in eng.field_traits for t in wanted) for wanted in (ef.needs_field, ef.while_field)):
        return 0.0
    if eng.stars < ef.min_stars or ef.max_stars is not None and eng.stars > ef.max_stars:
        return 0.0
    if ef.versus and not (foe is not None and foe.matches(ef.versus, ef.versus_all)):
        return 0.0
    worth = min(ef.probability, 1.0) * ef.use_rate * (ef.roll[1] - ef.roll[0] if ef.roll else 1.0)
    if ef.target in (T.ONE_ENEMY, T.ALL_ENEMIES):
        return worth * float(foe is not None and ef.reaches(foe))
    if ef.target is not T.SELF and (ef.needs or ef.forbids or ef.needs_hp or ef.needs_any):
        return worth * sum(ef.reaches(s) for s in party) / max(len(party), 1)
    return worth


def _unconditional(ef: Effect) -> bool:
    return not (ef.needs_field or ef.while_field or ef.min_stars or ef.max_stars is not None or ef.versus or ef.needs
                or ef.forbids or ef.needs_hp or ef.needs_any)


_fixed: dict[tuple[int, bool], tuple[Any, list[float] | None]] = {}  # keeps the effects as well, so that no id is reused


def encode_effects(effects: Collection[Effect], eng: Any, foe: Combatant | None, party: Sequence[Servant]) -> list[float]:
    """What a skill or NP does right now, as CODE_DIM numbers. Most do the same in every situation and are looked up."""
    key = id(effects), foe is None
    if key not in _fixed:
        if len(_fixed) > 20_000:
            _fixed.clear()
        _fixed[key] = effects, _encode(effects, eng, foe, party) if all(map(_unconditional, effects)) else None
    return _fixed[key][1] or _encode(effects, eng, foe, party)


def _encode(effects: Collection[Effect], eng: Any, foe: Combatant | None, party: Sequence[Servant]) -> list[float]:
    v, idle = [0.0] * CODE_DIM, 0
    trigger, own, one, team, enemy, turns, nothing = range(len(KINDS), CODE_DIM)
    options = [ef.choice for ef in effects if ef.choice is not None]

    def add(ef: Effect, share: float) -> None:
        kind, scale = KIND_OF.get(ef.effect_type, (OTHER, 0))
        if ef.effect_type in HARMFUL and ef.target in ALLIES:
            kind, scale = COST, 0  # a demerit
        if ef.sub_effects:
            v[trigger] = 1.0
        else:
            v[kind] = min(v[kind] + (min(abs(ef.value) / scale, 1.0) if scale and ef.value else 1.0) * share, 1.0)
        for sub in ef.sub_effects:  # what a trigger does once it goes off
            add(sub, share / 2)

    for ef in effects:
        if ef.choice is not None and ef.choice != min(options):  # the engine takes one option, usually the first
            continue
        share = _worth(ef, eng, foe, party)
        if not share:
            idle += 1
            continue
        add(ef, share)
        v[own if ef.target is T.SELF else one if ef.target in (T.ONE_ALLY, T.NOT_ONE_ALLY)
          else team if ef.target in ALLIES else enemy] = 1.0
        v[turns] = max(v[turns], 1.0 if ef.turns < 0 else min(ef.turns / 5, 1.0))
    v[nothing] = idle / max(len(effects), 1)
    return v


_np_effects: dict[int, tuple[Any, tuple[Effect, ...]]] = {}


def _np_code(np_: Any, eng: Any, foe: Combatant | None, party: Sequence[Servant]) -> list[float]:
    """encode_effects of everything an NP does; the joined tuple is kept, because the lookup goes by its id."""
    if id(np_) not in _np_effects:
        if len(_np_effects) > 20_000:
            _np_effects.clear()
        _np_effects[id(np_)] = np_, (*np_.pre_effects, *np_.effects)
    return encode_effects(_np_effects[id(np_)][1], eng, foe, party)


# ---------- observation ----------

def rich_features(env: FGOSimEnv) -> np.ndarray:
    eng, out = env.eng, []
    front = [s if s.alive else None for s in eng.party[:3]]
    front += [None] * (3 - len(front))
    foes = [e if e.alive else None for e in eng.enemies[:3]]
    foes += [None] * (3 - len(foes))
    party = [s for s in front if s]
    target = eng.enemies[eng.target_idx] if 0 <= eng.target_idx < len(eng.enemies) else None

    def skill_codes(skills: Sequence[Skill]) -> Iterator[list[float]]:
        for k in range(3):
            yield encode_effects(skills[k].effects, eng, target, party) if k < len(skills) else [0.0] * CODE_DIM

    chosen = [(c.kind, c.index) for c in env.selected_cards]
    colors = [eng.hand[i].card_type if kind == "card" else eng.party[i].noble_phantasm.card_type for kind, i in chosen]
    nps_before = 0
    for kind, _ in reversed(chosen):
        if kind != "np":
            break
        nps_before += 1

    later = eng.waves[eng.wave_idx + 1:]
    left = [sum(e.max_hp + sum(e.break_bars) for e in wave) for wave in later]
    out += [_clip(sum(left) / 1e6), _clip(left[0] / 5e5) if left else 0.0, len(later[0]) / 3 if later else 0.0,
            _clip(sum(e.break_bars_remaining for e in foes if e) / 5)]
    out += [float(f in eng.field_traits) for f in FIELDS]
    for k in range(3):
        out += [float(k < len(colors) and colors[k] is c) for c in COLORS]

    for i, s in enumerate(front):
        if s is None:
            out += [0.0] * FRONT_X
            continue
        out += [_clip(s.np / 300), _clip(s.max_np / 300), _signed(s.atk_mod),
                _signed(s.total(E.NP_DMG_UP) - s.total(E.NP_DMG_DOWN)),
                *(_signed(s.total(up)) for up in (E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP)), _signed(s.total(E.CRIT_DMG_UP)),
                _clip(s.star_weight / 200), _clip(s.hp / 25000), float(s.has(E.GUTS)), float(s.has(E.TAUNT)),
                float(("np", i) in chosen), float(any(b.sub_effects for b in s.buffs))]
        for e in foes:
            if e is None:
                out += [0.0] * 3
                continue
            share = np_damage(eng, s, e, nps_before) / max(e.hp, 1)
            out += [_clip(F.class_advantage(s.class_name, e.class_name) / 2), _clip(share / 2), float(share * 0.9 >= 1)]
        np_ = s.noble_phantasm
        out += _np_code(np_, eng, target, party)
        for code in skill_codes(s.skills):
            out += code

    reserve = [r if r.alive else None for r in eng.reserve[:3]]
    for r in reserve + [None] * (3 - len(reserve)):
        if r is None:
            out += [0.0] * RESERVE_X
            continue
        np_ = r.noble_phantasm
        out += [_clip(r.max_np / 300), _clip(np_.damage_mult / 12), *(float(np_.card_type is c) for c in COLORS)]
        out += [_clip(F.class_advantage(r.class_name, e.class_name) / 2) if e else 0.0 for e in foes]
        for k, code in enumerate(skill_codes(r.skills)):
            out += [_clip(r.cooldowns[k] / max(1, r.skills[k].cooldown)) if k < len(r.skills) else 0.0, *code]

    for code in skill_codes(eng.mystic_code.skills if eng.mystic_code else ()):
        out += code

    for e in foes:
        if e is None:
            out += [0.0] * ENEMY_X
            continue
        out += [_clip(e.break_bars_remaining / 3), _clip(sum(e.break_bars[e.bars_broken:]) / 1e6), _clip(e.hp / 1e6),
                _clip(e.atk / 20000), float(e.np_aoe), _clip(e.np_mult / 10), _clip(e.max_actions / 3),
                _clip((e.charge_max - e.charge) / 5) if e.charge_max else 1.0, _signed(e.atk_mod), _signed(e.def_mod),
                float(e.has(E.EVADE) or e.has(E.INVULN) or e.has(E.SPECIAL_INVULN)), _clip(e.crit_rate),
                _clip(len(e.skills) / 5), float(e.has(E.GUTS))]
        out += [_clip(F.class_advantage(e.class_name, s.class_name) / 2) if s else 0.0 for s in front]

    position = min(len(chosen) + 1, 3)
    for i in range(5):
        card = eng.hand[i] if i < len(eng.hand) else None
        user = front[card.servant_idx] if card and card.servant_idx < 3 else None
        if user is None:
            out += [0.0] * HAND_X
            continue
        share = 0.0
        if target is not None and target.alive:
            share = card_damage(eng, user, target, card, position, colors[0] if colors else card.card_type) / max(target.hp, 1)
        out += [_clip(share), float(share * 0.9 >= 1), _clip(user.card_np_gain.get(card.card_type, user.np_gain) / 2),
                _clip(len(user.hits[card.card_type]) / 8),
                (chosen.index(("card", i)) + 1) / 3 if ("card", i) in chosen else 0.0]

    for s in front:
        if s is None:
            out += [0.0] * FRONT_E
            continue
        guards = [b for b in s.buffs if b.effect_type in GUARDS]
        out += [_signed(sum(b.value for b in s.buffs if b.effect_type in STRONGER and not 0 <= b.turns <= 1)),  # next turn
                max((1.0 if b.times is None else _clip(b.times / 5) for b in guards), default=0.0),
                max((1.0 if b.turns < 0 else _clip(b.turns / 5) for b in guards), default=0.0),
                _clip(s.total(E.HP_DRAIN) / 3000), _clip(s.total(E.NP_REGEN) / 50), s.np_level / 5]
    for r in reserve + [None] * (3 - len(reserve)):
        out += [0.0] * RESERVE_E if r is None else [
            _signed(r.atk_mod), *(_signed(r.total(up)) for up in (E.NP_DMG_UP, E.BUSTER_UP, E.ARTS_UP, E.QUICK_UP, E.CRIT_DMG_UP)),
            _clip(r.total(E.HP_DRAIN) / 3000), _clip(r.total(E.NP_REGEN) / 50), r.np_level / 5]
    return np.array(out, dtype=np.float32)
