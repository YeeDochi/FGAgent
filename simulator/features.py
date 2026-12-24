"""Turn skill / NP effects into a fixed-size numeric summary for a learning agent."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from .models import Effect, EffectType as E, TargetType as T

EFFECT_ROWS = tuple(t for t in E if t is not E.ORDER_CHANGE)
EFFECT_COLUMNS = ("strength", "turns", "allies", "enemies")

# Brings every strength to roughly 0..1; effects not listed are fractions already.
_SCALE = {
    E.NP_CHARGE: 100, E.NP_REGEN: 100, E.NP_LOSS: 100, E.STAR_GAIN: 50, E.STAR_REGEN: 50, E.STAR_LOSS: 50, E.OVERCHARGE_UP: 4,
    E.COOLDOWN_DOWN: 3, E.NP_ABSORB: 100, E.CHARGE_ABSORB: 100, E.EXTEND_BUFFS: 10,
    **dict.fromkeys((E.HEAL, E.GUTS, E.HP_DRAIN, E.HP_LOSS, E.HP_LOSS_LETHAL, E.HP_REGEN, E.MAX_HP_UP, E.DAMAGE_PLUS, E.DAMAGE_CUT,
                     E.BURN, E.POISON, E.CURSE, E.HP_ABSORB, E.DAMAGE_TAKEN_PLUS), 10000),
}
_REACH = {  # (allies, enemies)
    T.SELF: (1, 0), T.ONE_ALLY: (1, 0), T.OTHER_ALLIES: (2, 0), T.NOT_ONE_ALLY: (2, 0), T.ALL_ALLIES: (3, 0),
    T.ONE_ENEMY: (0, 1), T.ALL_ENEMIES: (0, 3),
}


def effect_features(effects: Sequence[Effect]) -> np.ndarray:
    """Matrix (EFFECT_ROWS x EFFECT_COLUMNS). Strength is value x chance, or just the chance for on/off effects.

    Strengths of repeated effects add up; turns and reach keep the largest. Unlimited effects have turns = -1.
    """
    out = np.zeros((len(EFFECT_ROWS), len(EFFECT_COLUMNS)), dtype=np.float32)
    for e in effects:
        row = out[EFFECT_ROWS.index(e.effect_type)]
        row[0] += (e.value / _SCALE.get(e.effect_type, 1) if e.value else 1.0) * min(e.probability, 1.0)
        row[1] = e.turns if row[1] == 0 else max(row[1], e.turns)
        row[2:] = np.maximum(row[2:], _REACH[e.target])
    return out
