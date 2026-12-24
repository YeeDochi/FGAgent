"""Mystic Code presets (Atlas Academy JP data, level 10)."""
from .models import Effect, EffectType as E, MysticCode, Skill, TargetType as T

MYSTIC_CODES: dict[str, MysticCode] = {
    "chaldea": MysticCode("Mystic Code: Chaldea", (
        Skill("First Aid", 7, (Effect(E.HEAL, 3000, 0, T.ONE_ALLY),)),
        Skill("Instant Enhancement", 13, (Effect(E.ATK_UP, 0.5, 1, T.ONE_ALLY),)),
        Skill("Emergency Evade", 13, (Effect(E.EVADE, 0, 1, T.ONE_ALLY),)),
    )),
    "combat_uniform": MysticCode("Mystic Code: Chaldea Combat Uniform", (
        Skill("Buff All Allies", 10, (Effect(E.ATK_UP, 0.3, 1, T.ALL_ALLIES),)),
        Skill("Gandr", 13, (Effect(E.STUN, 0, 1, T.ONE_ENEMY, probability=5.0),)),
        Skill("Order Change", 13, (Effect(E.ORDER_CHANGE),)),
    )),
    "mages_association": MysticCode("Mystic Code: Mage's Association Uniform", (
        Skill("Cure-All", 10, (Effect(E.HEAL, 2800, 0, T.ALL_ALLIES),)),
        Skill("Spiritron Transfer", 13, (Effect(E.NP_CHARGE, 20, 0, T.ONE_ALLY),)),
        Skill("Command Shuffle", 13, (Effect(E.CARD_SHUFFLE),)),
    )),
}
