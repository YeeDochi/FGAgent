"""FGO battle formulas.

Constants were checked against Atlas Academy game data (NiceCard, NiceConstant, NiceClassRelation,
NiceClassAttackRate) and https://github.com/atlasacademy/fgo-docs (deeper/battle/*.md).
"""
from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from .models import ENEMY_ONLY_CLASSES, CardType, normalize_class_name

B, A, Q, EX = CardType.BUSTER, CardType.ARTS, CardType.QUICK, CardType.EXTRA

ATTACK_RATE = 0.23
RAND_MIN, RAND_MAX = 900, 1100  # permille, upper bound excluded
CRIT_MULT = 2.0
OVERKILL_NP_MULT = 1.5
FIRST_BUSTER_DAMAGE = 0.5
FIRST_ARTS_NP = 1.0
FIRST_QUICK_STAR = 0.2
BUSTER_CHAIN_RATE = 0.2
ARTS_CHAIN_NP = 20.0
QUICK_CHAIN_STARS = 20
FULL_NP = 100.0  # one NP; the gauge can hold more, see Servant.max_np
NP_ROUND_UP = 99.0  # the game lifts 99% to 100%
MAX_CARD_STARS = 10
MAX_STARS = 99

# value by position 1/2/3; Extra has a single value
CARD_DAMAGE = {B: (1.5, 1.8, 2.1), A: (1.0, 1.2, 1.4), Q: (0.8, 0.96, 1.12), EX: (1.0,)}
CARD_NP = {B: (0.0, 0.0, 0.0), A: (3.0, 4.5, 6.0), Q: (1.0, 1.5, 2.0), EX: (1.0,)}
CARD_STAR = {B: (0.1, 0.15, 0.2), A: (0.0, 0.0, 0.0), Q: (0.8, 1.3, 1.8), EX: (1.0,)}

CLASS_ATK_MOD = {
    "saber": 1.0, "archer": 0.95, "lancer": 1.05, "rider": 1.0, "caster": 0.9, "assassin": 0.9,
    "berserker": 1.1, "ruler": 1.1, "avenger": 1.1, "shielder": 1.0,
    "alterEgo": 1.0, "moonCancer": 1.0, "foreigner": 1.0, "pretender": 1.0,
}
# Kept apart, because CLASS_ATK_MOD is also the list of playable classes, and deck_net has an input for each of those
ENEMY_CLASS_ATK_MOD = dict.fromkeys(ENEMY_ONLY_CLASSES, 1.0)
VALID_CLASSES = frozenset(CLASS_ATK_MOD | ENEMY_CLASS_ATK_MOD)
_ATK_MOD = CLASS_ATK_MOD | ENEMY_CLASS_ATK_MOD

# attacker -> defender; pairs not listed are 1.0
CLASS_AFFINITY = {
    "saber": {"lancer": 2.0, "archer": 0.5, "berserker": 2.0, "ruler": 0.5},
    "archer": {"saber": 2.0, "lancer": 0.5, "berserker": 2.0, "ruler": 0.5},
    "lancer": {"archer": 2.0, "saber": 0.5, "berserker": 2.0, "ruler": 0.5},
    "rider": {"caster": 2.0, "assassin": 0.5, "berserker": 2.0, "ruler": 0.5},
    "caster": {"assassin": 2.0, "rider": 0.5, "berserker": 2.0, "ruler": 0.5},
    "assassin": {"rider": 2.0, "caster": 0.5, "berserker": 2.0, "ruler": 0.5},
    "berserker": {c: 1.5 for c in CLASS_ATK_MOD if c != "shielder"} | {"foreigner": 0.5},
    "ruler": {"berserker": 2.0, "avenger": 0.5, "moonCancer": 2.0},
    "avenger": {"ruler": 2.0, "berserker": 2.0, "moonCancer": 0.5},
    "shielder": {},
    "alterEgo": {"saber": 0.5, "archer": 0.5, "lancer": 0.5, "rider": 1.5, "caster": 1.5, "assassin": 1.5,
                 "berserker": 2.0, "foreigner": 2.0, "pretender": 0.5},
    "moonCancer": {"berserker": 2.0, "ruler": 0.5, "avenger": 2.0},
    "foreigner": {"berserker": 2.0, "alterEgo": 0.5, "foreigner": 2.0, "pretender": 2.0},
    "pretender": {"saber": 1.5, "archer": 1.5, "lancer": 1.5, "rider": 0.5, "caster": 0.5, "assassin": 0.5,
                  "berserker": 2.0, "alterEgo": 2.0, "foreigner": 0.5},
}
# Enemy-only boss classes, matched to Atlas NiceClassRelation (NA, 2026-12):
_PILLAR_ATTACK = {"saber": 2.0, "archer": 2.0, "lancer": 2.0, "berserker": 2.0, "avenger": 0.5}
CLASS_AFFINITY |= {c: {} for c in ENEMY_ONLY_CLASSES} | {
    "demonGodPillar": dict(_PILLAR_ATTACK),
    "beastI": dict(_PILLAR_ATTACK),
    "beastIV": {"caster": 0.5},
}
for _attacker, _rates in {
    **dict.fromkeys(("rider", "caster", "assassin"), {"demonGodPillar": 2.0, "beastI": 2.0}),
    "berserker": {"demonGodPillar": 1.5, "beastI": 1.5},
    "alterEgo": {"beastIII": 1.2, "beastIIIR": 1.2, "beastIIIL": 1.2},
    "moonCancer": {"beastIIIR": 1.2},
    "foreigner": {"beastIIIL": 1.2},
}.items():
    CLASS_AFFINITY[_attacker] |= _rates

# Hidden attribute (sky / earth / human ...), attacker -> defender; missing pairs are 1.0
ATTRIBUTE_AFFINITY = {
    "human": {"sky": 1.1, "earth": 0.9}, "sky": {"earth": 1.1, "human": 0.9}, "earth": {"human": 1.1, "sky": 0.9},
    "star": {"beast": 1.1}, "beast": {"star": 1.1},
}

# Standard server mods by enemy class (real quests can override them per enemy); others are 1.0 / 0.0
ENEMY_NP_MOD = {"rider": 1.1, "caster": 1.2, "assassin": 0.9, "berserker": 0.8}
ENEMY_STAR_MOD = {"archer": 0.05, "lancer": -0.05, "rider": 0.1, "assassin": -0.1, "avenger": -0.1}


def _at(table: dict[CardType, tuple[float, ...]], card: CardType, position: int) -> float:
    return table[card][0 if card is EX else position - 1]


def _floor2(x: float) -> float:
    """Round down to 0.01; the inner round() absorbs float error such as 3.4399999."""
    return math.floor(round(x * 100, 6)) / 100


def damage_roll(rng: np.random.Generator) -> float:
    return int(rng.integers(RAND_MIN, RAND_MAX)) / 1000


def class_advantage(atk_class: str, def_class: str) -> float:
    return CLASS_AFFINITY[normalize_class_name(atk_class)].get(normalize_class_name(def_class), 1.0)


def attribute_advantage(atk_attr: str | None, def_attr: str | None) -> float:
    if atk_attr is None or def_attr is None:
        return 1.0
    ATTRIBUTE_AFFINITY[def_attr]  # a misspelt attribute must not pass as neutral
    return ATTRIBUTE_AFFINITY[atk_attr].get(def_attr, 1.0)


def _common_damage(atk, atk_class, def_class, atk_attr, def_attr, atk_mod, def_mod, rand, class_mod) -> float:
    return (atk * ATTACK_RATE * _ATK_MOD[normalize_class_name(atk_class)]
            * (class_advantage(atk_class, def_class) if class_mod is None else class_mod)
            * attribute_advantage(atk_attr, def_attr) * max(1 + atk_mod - def_mod, 0) * rand)


def card_damage(
    atk: float, card: CardType, position: int, *, first_card: CardType | None = None, mighty: bool = False,
    atk_class: str = "shielder", def_class: str = "shielder", atk_attr: str | None = None, def_attr: str | None = None,
    card_mod: float = 0.0, atk_mod: float = 0.0, def_mod: float = 0.0, power_mod: float = 0.0, crit: bool = False, crit_mod: float = 0.0,
    same_color: bool = False, buster_chain: bool = False, flat_damage: float = 0.0, rand: float = 1.0,
    class_mod: float | None = None,
) -> float:
    """Face card / Extra attack damage. `first_card` is the turn's 1st card and boosts every card.

    `mighty` (Buster + Arts + Quick chain) gives all three first-card bonuses at once. `class_mod` replaces the usual
    class advantage.
    """
    card_value = _at(CARD_DAMAGE, card, position) * max(1 + card_mod, 0)
    if mighty or first_card is B:
        card_value += FIRST_BUSTER_DAMAGE
    damage = _common_damage(atk, atk_class, def_class, atk_attr, def_attr, atk_mod, def_mod, rand, class_mod) * card_value
    # Power up shares one bracket with critical strength (and with NP strength in np_damage)
    damage *= max(1 + power_mod + (crit_mod if crit else 0), 0.001) * (CRIT_MULT if crit else 1)
    if card is EX:
        damage *= 3.5 if same_color else 2.0
    if buster_chain and card is B:
        damage += atk * BUSTER_CHAIN_RATE
    return max(damage + flat_damage, 0)


def np_damage(
    atk: float, card: CardType, np_mult: float, *, atk_class: str = "shielder",
    def_class: str = "shielder", atk_attr: str | None = None, def_attr: str | None = None, card_mod: float = 0.0,
    atk_mod: float = 0.0, def_mod: float = 0.0, power_mod: float = 0.0, np_dmg_mod: float = 0.0, special_mult: float = 1.0, flat_damage: float = 0.0, rand: float = 1.0,
    class_mod: float | None = None,
) -> float:
    damage = (_common_damage(atk, atk_class, def_class, atk_attr, def_attr, atk_mod, def_mod, rand, class_mod) * np_mult * special_mult
              * CARD_DAMAGE[card][0] * max(1 + card_mod, 0) * max(1 + power_mod + np_dmg_mod, 0.001))
    return max(damage + flat_damage, 0)


def split_damage(total: int, hits: Sequence[int]) -> list[int]:
    """Split by hit share; the last hit takes the remainder."""
    parts = [total * h // sum(hits) for h in hits[:-1]]
    return parts + [total - sum(parts)]


def np_gain_per_hit(
    base_np_gain: float, card: CardType, position: int, *, first_card: CardType | None = None, mighty: bool = False,
    card_mod: float = 0.0, np_gain_mod: float = 0.0, crit: bool = False, overkill: bool = False,
    enemy_server_mod: float = 1.0,
) -> float:
    card_value = _at(CARD_NP, card, position) * max(1 + card_mod, 0)
    if mighty or first_card is A:
        card_value += FIRST_ARTS_NP
    gain = _floor2(base_np_gain * card_value * enemy_server_mod * (1 + np_gain_mod) * (CRIT_MULT if crit else 1))
    return _floor2(gain * OVERKILL_NP_MULT) if overkill else gain


def defensive_np_gain(
    base_def_np: float, hits: int, np_gain_mod: float = 0.0, enemy_server_mod: float = 1.0, def_np_gain_mod: float = 0.0,
) -> float:
    return _floor2(base_def_np * enemy_server_mod * (1 + np_gain_mod) * (1 + def_np_gain_mod)) * hits


def star_rate_per_hit(
    base_star_rate: float, card: CardType, position: int, *, first_card: CardType | None = None, mighty: bool = False,
    card_mod: float = 0.0, enemy_star_mod: float = 0.0, crit: bool = False, overkill: bool = False,
) -> float:
    """Expected stars of one hit, 0..3 (1.3 = one star plus 30% for another)."""
    rate = (base_star_rate + _at(CARD_STAR, card, position) * max(1 + card_mod, 0) + enemy_star_mod
            + (FIRST_QUICK_STAR if mighty or first_card is Q else 0) + (0.2 if crit else 0) + (0.3 if overkill else 0))
    return min(max(rate, 0.0), 3.0)


def star_weights(servant_weights: Sequence[float], rng: np.random.Generator) -> list[float]:
    """Per-card weight: servant star weight plus a shuffled 50/20/20/0/0 bonus."""
    return [w + b for w, b in zip(servant_weights, rng.permutation([50, 20, 20, 0, 0]).tolist(), strict=True)]


def distribute_stars(
    stars: int, weights: Sequence[float], rng: np.random.Generator, held: Sequence[int] | None = None,
) -> list[int]:
    """Hand out stars one by one by weight, up to 10 per card; returns totals including `held`."""
    out = list(held) if held is not None else [0] * len(weights)
    for r in rng.random(min(stars, MAX_CARD_STARS * len(out) - sum(out))).tolist():
        open_cards = [i for i, s in enumerate(out) if s < MAX_CARD_STARS]
        r *= sum(weights[i] for i in open_cards)
        for i in open_cards:
            r -= weights[i]
            if r < 0:
                break
        out[i] += 1
    return out


def crit_chance(stars: int) -> float:
    return min(stars, MAX_CARD_STARS) / MAX_CARD_STARS
