"""Data models. Percentages are fractions (0.3 = 30%) except NP gauge/gain, which is in % points (100 = full)."""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # craft_essences imports this module
    from .craft_essences import CraftEssence


class CardType(str, Enum):
    BUSTER = "B"
    ARTS = "A"
    QUICK = "Q"
    EXTRA = "EX"


class EffectType(str, Enum):
    ATK_UP = "ATK_UP"
    DEF_UP = "DEF_UP"
    BUSTER_UP = "BUSTER_UP"
    ARTS_UP = "ARTS_UP"
    QUICK_UP = "QUICK_UP"
    NP_DMG_UP = "NP_DMG_UP"
    CRIT_DMG_UP = "CRIT_DMG_UP"
    POWER_UP = "POWER_UP"  # "special attack" when it has a `versus` condition
    NP_GAIN_UP = "NP_GAIN_UP"
    EVADE = "EVADE"
    INVULN = "INVULN"
    TAUNT = "TAUNT"
    GUTS = "GUTS"
    NP_CHARGE = "NP_CHARGE"
    HEAL = "HEAL"
    STAR_GAIN = "STAR_GAIN"
    ATK_DOWN = "ATK_DOWN"
    DEF_DOWN = "DEF_DOWN"
    STUN = "STUN"
    DEBUFF_RESIST = "DEBUFF_RESIST"
    DEBUFF_CHANCE = "DEBUFF_CHANCE"
    DEBUFF_IMMUNE = "DEBUFF_IMMUNE"
    DEBUFF_CLEAR = "DEBUFF_CLEAR"
    CHARGE_DOWN = "CHARGE_DOWN"  # enemy charge gauge, in ticks
    EXTRA_UP = "EXTRA_UP"
    STAR_DROP_UP = "STAR_DROP_UP"
    STAR_WEIGHT_UP = "STAR_WEIGHT_UP"
    DAMAGE_PLUS = "DAMAGE_PLUS"  # flat damage
    DAMAGE_CUT = "DAMAGE_CUT"  # flat damage
    DEF_NP_GAIN_UP = "DEF_NP_GAIN_UP"
    NP_REGEN = "NP_REGEN"  # NP % every turn
    HP_DRAIN = "HP_DRAIN"  # curse / burn / poison, HP every turn
    HP_LOSS = "HP_LOSS"  # skill demerit, leaves at least 1 HP
    SPECIAL_INVULN = "SPECIAL_INVULN"
    SURE_HIT = "SURE_HIT"
    IGNORE_INVULN = "IGNORE_INVULN"
    IGNORE_DEF = "IGNORE_DEF"
    CRIT_CHANCE_UP = "CRIT_CHANCE_UP"  # enemies only; servants crit by stars
    CRIT_CHANCE_DOWN = "CRIT_CHANCE_DOWN"
    HP_REGEN = "HP_REGEN"  # HP every turn
    STAR_REGEN = "STAR_REGEN"  # stars every turn
    NP_LOSS = "NP_LOSS"
    SKILL_SEAL = "SKILL_SEAL"
    NP_SEAL = "NP_SEAL"
    BUFF_CLEAR = "BUFF_CLEAR"
    INSTANT_DEATH = "INSTANT_DEATH"  # chance = probability x target's death_rate x (1 + DEATH_CHANCE - DEATH_RESIST)
    FORCE_DEATH = "FORCE_DEATH"  # always works, for NPs that cost the user's life
    DEATH_CHANCE = "DEATH_CHANCE"
    DEATH_RESIST = "DEATH_RESIST"
    DEATH_IMMUNE = "DEATH_IMMUNE"
    OVERCHARGE_UP = "OVERCHARGE_UP"  # levels added to the next NP
    CARD_RES_UP = "CARD_RES_UP"  # against the card type in `card`
    CARD_RES_DOWN = "CARD_RES_DOWN"
    COOLDOWN_DOWN = "COOLDOWN_DOWN"  # reduces skill cooldowns (negative value extends)
    MAX_HP_UP = "MAX_HP_UP"  # temporary max HP change (negative = max HP down)
    ORDER_CHANGE = "ORDER_CHANGE"  # Mystic Code only, run through BattleEngine.order_change
    # HP every turn like HP_DRAIN, but other effects can tell them apart
    BURN = "BURN"
    POISON = "POISON"
    CURSE = "CURSE"
    BURN_AMP = "BURN_AMP"  # on the victim: raises the damage it takes from burn (1.0 = double)
    POISON_AMP = "POISON_AMP"
    CURSE_AMP = "CURSE_AMP"
    CHARM = "CHARM"  # cannot act, like STUN
    BUFF_REMOVAL_RESIST = "BUFF_REMOVAL_RESIST"  # chance to block BUFF_CLEAR
    STAR_LOSS = "STAR_LOSS"  # takes critical stars that are already on the cards
    HP_LOSS_LETHAL = "HP_LOSS_LETHAL"  # like HP_LOSS, but can take the last HP (Guts still works)
    NP_DMG_DOWN = "NP_DMG_DOWN"
    CRIT_DMG_DOWN = "CRIT_DMG_DOWN"
    STAR_DROP_DOWN = "STAR_DROP_DOWN"
    HEAL_UP = "HEAL_UP"  # on the healed unit: scales HEAL and HP_REGEN
    HEAL_DOWN = "HEAL_DOWN"
    CRIT_CHANCE_RESIST = "CRIT_CHANCE_RESIST"  # on servants: lowers the critical chance of enemies attacking them
    CARD_CHANGE = "CARD_CHANGE"  # all command cards of the unit count as the type in `card`
    NP_CHANGE = "NP_CHANGE"  # the unit uses Servant.np_variants[value - 1] as its NP; 0 = its own one
    CARD_SHUFFLE = "CARD_SHUFFLE"  # the whole deck is shuffled and a new hand dealt; critical stars stay
    CARD_LOCK = "CARD_LOCK"  # the same hand every turn, until the front line changes or the cards are shuffled
    NO_CARDS = "NO_CARDS"  # the next deal passes over this unit's cards, unless nobody else has any
    # Buffs that run their `sub_effects` when something happens to the unit that carries them (the "holder"). `value` is
    # the chance to run; 0 = always.
    TRIGGER_BEFORE_ATTACK = "TRIGGER_BEFORE_ATTACK"
    TRIGGER_ON_ATTACK = "TRIGGER_ON_ATTACK"  # after the damage
    TRIGGER_ON_HIT = "TRIGGER_ON_HIT"  # survived an enemy attack, dodged ones included
    TRIGGER_ON_GUTS = "TRIGGER_ON_GUTS"
    TRIGGER_ON_DEATH = "TRIGGER_ON_DEATH"
    TRIGGER_TURN_END = "TRIGGER_TURN_END"  # end of the holder's own turn
    TRIGGER_DELAYED = "TRIGGER_DELAYED"  # once, when its turns run out
    # What DEBUFF_IMMUNE, DEBUFF_RESIST and DEBUFF_CHANCE are for debuffs, for every other buff put on a unit
    BUFF_BLOCK = "BUFF_BLOCK"
    BUFF_RESIST = "BUFF_RESIST"
    BUFF_CHANCE = "BUFF_CHANCE"
    # `grants` lists the traits. For the field they work while the unit that carries the buff stands on it.
    TRAIT_ADD = "TRAIT_ADD"
    TRAIT_REMOVE = "TRAIT_REMOVE"
    FIELD_ADD = "FIELD_ADD"
    FIELD_REMOVE = "FIELD_REMOVE"
    CHECK = "CHECK"  # does nothing, but tells later effects (`after_func`) whether it reached anyone
    STATE_CLEAR = "STATE_CLEAR"  # takes a servant's own counters (`removes`), whether they count as good or bad
    STATE_MOVE = "STATE_MOVE"  # takes the buffs with one of `removes` from the units in `among` and carries them on
    CLASS_AFFINITY = "CLASS_AFFINITY"  # replaces class advantages, see `Effect.affinity`
    NP_NEEDS_ALLY = "NP_NEEDS_ALLY"  # the NP takes the life of an ally, so there has to be one left to take
    # Take something from every unit in `among` and give the sum to the target: up to `value` NP % each, up to `value` HP
    # each (never the last one), or up to `times` ticks of enemy charge for `value` NP % per tick
    NP_ABSORB = "NP_ABSORB"
    HP_ABSORB = "HP_ABSORB"
    CHARGE_ABSORB = "CHARGE_ABSORB"
    NP_MULTIPLY = "NP_MULTIPLY"  # adds `value` times the NP the unit has
    EXTEND_BUFFS = "EXTEND_BUFFS"  # `value` more turns for buffs with one of `removes`, if they have a turn limit
    CHARGE_SLOW = "CHARGE_SLOW"  # enemies only: `value` ticks less at the end of their turn
    NP_DMG_BOOST = "NP_DMG_BOOST"  # scales the unit's NP_DMG_UP (1.0 = twice as strong)
    HEAL_GIVEN_UP = "HEAL_GIVEN_UP"  # on the healer: scales its HEAL effects
    GUTS_RATE = "GUTS_RATE"  # GUTS that restores a share of max HP
    MULTI_HIT = "MULTI_HIT"  # face cards hit `value` times as often for the same damage, so NP and stars multiply
    IGNORE_DAMAGE_CUT = "IGNORE_DAMAGE_CUT"
    IGNORE_SPECIAL_INVULN = "IGNORE_SPECIAL_INVULN"  # goes through INVULN too, but not through EVADE
    DAMAGE_TAKEN_PLUS = "DAMAGE_TAKEN_PLUS"  # flat damage added to every attack on the unit
    CONVERT_INVULN = "CONVERT_INVULN"  # INVULN put on the unit turns into SPECIAL_INVULN


class TargetType(str, Enum):
    SELF = "SELF"
    ONE_ALLY = "ONE_ALLY"
    ALL_ALLIES = "ALL_ALLIES"
    OTHER_ALLIES = "OTHER_ALLIES"  # everyone but the user
    NOT_ONE_ALLY = "NOT_ONE_ALLY"  # everyone but the chosen ally
    ONE_ENEMY = "ONE_ENEMY"
    ALL_ENEMIES = "ALL_ENEMIES"


# Atlas traits of attacks that triggers can ask for, next to the card type itself
ATTACK_TRAITS = frozenset({"cardArts", "cardBuster", "cardQuick", "cardExtra", "faceCard", "cardNP", "criticalHit"})
CARD_TRAIT = {CardType.ARTS: "cardArts", CardType.BUSTER: "cardBuster", CardType.QUICK: "cardQuick",
              CardType.EXTRA: "cardExtra"}

CARD_BUFF = {
    CardType.BUSTER: EffectType.BUSTER_UP,
    CardType.ARTS: EffectType.ARTS_UP,
    CardType.QUICK: EffectType.QUICK_UP,
    CardType.EXTRA: EffectType.EXTRA_UP,
}


DEBUFFS = frozenset({
    EffectType.ATK_DOWN, EffectType.DEF_DOWN, EffectType.STUN, EffectType.HP_DRAIN, EffectType.CRIT_CHANCE_DOWN,
    EffectType.SKILL_SEAL, EffectType.NP_SEAL, EffectType.CARD_RES_DOWN,
    EffectType.BURN, EffectType.POISON, EffectType.CURSE, EffectType.CHARM,
    EffectType.BURN_AMP, EffectType.POISON_AMP, EffectType.CURSE_AMP,
    EffectType.NP_DMG_DOWN, EffectType.CRIT_DMG_DOWN, EffectType.STAR_DROP_DOWN, EffectType.HEAL_DOWN,
    EffectType.BUFF_BLOCK, EffectType.CHARGE_SLOW, EffectType.DAMAGE_TAKEN_PLUS,
})

# Done at once, so nothing that blocks or resists buffs matters to them
INSTANT = frozenset({
    EffectType.NP_CHARGE, EffectType.NP_LOSS, EffectType.HEAL, EffectType.HP_LOSS, EffectType.HP_LOSS_LETHAL,
    EffectType.STAR_GAIN, EffectType.STAR_LOSS, EffectType.COOLDOWN_DOWN, EffectType.CHARGE_DOWN, EffectType.DEBUFF_CLEAR,
    EffectType.BUFF_CLEAR, EffectType.INSTANT_DEATH, EffectType.FORCE_DEATH, EffectType.ORDER_CHANGE,
    EffectType.CARD_SHUFFLE, EffectType.CHECK, EffectType.STATE_CLEAR, EffectType.STATE_MOVE,
    EffectType.NP_ABSORB, EffectType.HP_ABSORB, EffectType.CHARGE_ABSORB, EffectType.NP_MULTIPLY, EffectType.EXTEND_BUFFS,
})
FIELD_EFFECTS = frozenset({EffectType.FIELD_ADD, EffectType.FIELD_REMOVE})

# Damage every turn -> the effect that raises it
DOT_AMP = {
    EffectType.HP_DRAIN: None, EffectType.BURN: EffectType.BURN_AMP, EffectType.POISON: EffectType.POISON_AMP,
    EffectType.CURSE: EffectType.CURSE_AMP,
}

# Atlas trait names of buffs. A unit has them for as long as it carries the buff, and partial removal picks buffs by
# them. BUFF_TRAITS come with the effect type itself; a buff lists any others in `states`.
DEBUFF_STATE, BUFF_STATE = "buffNegativeEffect", "buffPositiveEffect"
NEUTRAL = "neutral"  # our own mark in `states`: neither of the two, so general immunity and removal pass over the buff
BUFF_TRAITS = {EffectType[kind]: frozenset(names.split()) for kind, names in {
    "ATK_UP": "buffIncreaseDamage buffAtkUp", "NP_DMG_UP": "buffIncreaseDamage buffNpDamageUp",
    "CRIT_DMG_UP": "buffIncreaseDamage buffCritDamageUp", "POWER_UP": "buffIncreaseDamage buffPowerModStrUp",
    "BUSTER_UP": "buffIncreaseDamage busterBuff", "ARTS_UP": "buffIncreaseDamage artsBuff",
    "QUICK_UP": "buffIncreaseDamage quickBuff", "EXTRA_UP": "buffIncreaseDamage extraBuff",
    "DAMAGE_PLUS": "buffIncreaseDamage buffDamagePlus", "CRIT_CHANCE_UP": "buffIncreaseDamage buffCritRateUp",
    "SURE_HIT": "buffIncreaseDamage buffSureHit", "IGNORE_INVULN": "buffIncreaseDamage buffInvinciblePierce",
    "IGNORE_DEF": "buffIncreaseDamage", "IGNORE_DAMAGE_CUT": "buffIncreaseDamage", "MULTI_HIT": "buffIncreaseDamage",
    "IGNORE_SPECIAL_INVULN": "buffIncreaseDamage buffSpecialInvinciblePierce", "NP_DMG_BOOST": "buffIncreaseDamage",
    "DEF_UP": "buffIncreaseDefence buffDefenceUp buffDefUp", "DAMAGE_CUT": "buffIncreaseDefence buffDefenceUp buffDamageCut",
    "EVADE": "buffIncreaseDefence buffEvadeAndInvincible buffEvade",
    "INVULN": "buffIncreaseDefence buffEvadeAndInvincible buffInvincible",
    "SPECIAL_INVULN": "buffIncreaseDefence buffSpecialInvincible", "CARD_RES_UP": "buffIncreaseDefence buffSpecialResistUp",
    "DEATH_RESIST": "buffIncreaseDefence buffDefenceUp",
    "GUTS": "buffGuts", "GUTS_RATE": "buffGuts", "TAUNT": "buffTargetFocus", "NP_REGEN": "buffNpPerTurn", "HP_REGEN": "buffHpRecoveryPerTurn",
    "STAR_REGEN": "buffStarPerTurn", "DEBUFF_IMMUNE": "buffNegativeEffectImmunity", "MAX_HP_UP": "buffMaxHpUp",
    "ATK_DOWN": "buffDecreaseDamage buffAtkDown", "NP_DMG_DOWN": "buffDecreaseDamage buffNpDamageDown",
    "CRIT_DMG_DOWN": "buffDecreaseDamage buffCritDamageDown", "CRIT_CHANCE_DOWN": "buffDecreaseDamage buffCritRateDown",
    "DEF_DOWN": "buffDecreaseDefence", "CARD_RES_DOWN": "buffDecreaseDefence", "DAMAGE_TAKEN_PLUS": "buffDecreaseDefence",
    "BURN": "buffBurn", "POISON": "buffPoison", "CURSE": "buffCurse",
    "BURN_AMP": "burnEffectivenessUp", "POISON_AMP": "buffIncreasePoisonEffectiveness", "CURSE_AMP": "buffCurseEffectUp",
    "STUN": "buffImmobilize buffStun", "CHARM": "buffImmobilize buffCharm buffMentalEffect",
    "SKILL_SEAL": "skillSeal", "NP_SEAL": "buffNpSeal",
    "BUFF_BLOCK": "buffNullifyBuff", "BUFF_CHANCE": "buffBuffSuccessRateUp", "FIELD_ADD": "buffChangeField",
}.items()}
_OTHER_STUNS = frozenset({"buffBound", "buffSleep", "buffPetrify"})  # stop actions like STUN without being a "buffStun"
DEBUFF_TRAITS = frozenset().union(*(BUFF_TRAITS.get(t, ()) for t in DEBUFFS), _OTHER_STUNS, {
    "buffMentalEffect", "buffMaxHpDown", "buffDeathResistDown",
    # Kinds of charm and stun, and the two that are triggers: "fear" and "confusion"
    "buffCharmFemale", "buffPigify", "3077", "buffTerrorStunChanceAfterTurn", "buffConfusion"})
POSITIVE_TRAITS = frozenset().union(*BUFF_TRAITS.values()) - DEBUFF_TRAITS
# The ones special attacks and other trait conditions can ask for. The ones listed by name belong to single servants
# (Kingprotea, Cnoc na Riabh, Elisabeth (Halloween), and 2941: Kirei's second Guts) or keep Chen Gong from sacrificing a unit; others like them are left
# out until something in the simulator gives them.
TRACKED_STATES = DEBUFF_TRAITS | POSITIVE_TRAITS | {
    DEBUFF_STATE, BUFF_STATE, "kingproteaProliferation", "kingproteaInfiniteProliferation", "myFairSoldier",
    "happyHalloween", "cantBeSacrificed", "2941"}
# Counters that NPs and skills of the same servant count or use up. All but the first three are given by TRAIT_ADD.
COUNTERS = frozenset({
    "kingproteaProliferation", "kingproteaInfiniteProliferation", "happyHalloween", "happyHalloweenCounter", "exaltation",
    "like", "vengeance", "manuscriptComplete", "elementalsWrath", "magicBullet", "protoMerlinNPChargeBlock"})


def type_traits(effect_type: EffectType, states: Collection[str]) -> frozenset[str]:
    """BUFF_TRAITS of a buff that lists `states`: they tell stuns apart, and debuff versions of buffs (max HP down)."""
    if effect_type is EffectType.STUN and not _OTHER_STUNS.isdisjoint(states):
        return frozenset({"buffImmobilize"})
    if DEBUFF_STATE in states and effect_type not in DEBUFFS:
        return frozenset()
    return BUFF_TRAITS.get(effect_type, frozenset())


@lru_cache(maxsize=None)
def incoming_traits(effect_type: EffectType, states: tuple[str, ...]) -> frozenset[str]:
    """Everything immunity, resistance and success rates can ask about a buff that is about to be applied."""
    found = type_traits(effect_type, states).union(states)
    if effect_type in DEBUFFS or DEBUFF_STATE in states:
        return found | {DEBUFF_STATE}
    return found if NEUTRAL in states else found | {BUFF_STATE}


# Atlas "addStateShort" buffs: they end half a turn earlier, i.e. with the caster's own turn.
SHORT_BUFFS = frozenset({
    EffectType.ATK_UP, EffectType.BUSTER_UP, EffectType.ARTS_UP, EffectType.QUICK_UP, EffectType.NP_DMG_UP,
    EffectType.CRIT_DMG_UP, EffectType.POWER_UP, EffectType.NP_GAIN_UP, EffectType.DEF_DOWN, EffectType.DEBUFF_CHANCE,
    EffectType.EXTRA_UP, EffectType.STAR_WEIGHT_UP, EffectType.DAMAGE_PLUS, EffectType.NP_REGEN, EffectType.IGNORE_DEF,
    EffectType.IGNORE_INVULN, EffectType.CRIT_CHANCE_UP, EffectType.HP_REGEN, EffectType.STAR_REGEN,
    EffectType.OVERCHARGE_UP, EffectType.CARD_RES_DOWN, EffectType.CARD_CHANGE, EffectType.NP_CHANGE,
    EffectType.BUFF_CHANCE, EffectType.NP_DMG_BOOST, EffectType.MULTI_HIT, EffectType.IGNORE_DAMAGE_CUT,
    EffectType.IGNORE_SPECIAL_INVULN,
})


@dataclass(frozen=True)
class Effect:
    effect_type: EffectType
    value: float = 0
    turns: float = 0  # -1 = no turn limit
    target: TargetType = TargetType.SELF
    probability: float = 1.0  # can exceed 1 to beat debuff resist (Gandr is 5.0)
    # Use count (EVADE, GUTS, "1 attack" buffs), or how many buffs a *_CLEAR takes, newest first; None = no limit
    times: int | None = None
    # Counts for one card type only (critical strength, star weight, card resistance). CARD_CHANGE: the new type.
    card: CardType | None = None
    # Counts only against an opponent with one of these traits. *_RESIST, *_CHANCE, DEBUFF_IMMUNE and BUFF_BLOCK: only
    # for buffs with one of these traits, or whose other side has it; "-x" = does not have x.
    versus: tuple[str, ...] = ()
    versus_all: bool = False  # ... with all of them
    needs: tuple[str, ...] = ()  # only reaches targets with one of these traits
    forbids: tuple[str, ...] = ()  # ... and with none of these
    sees_passives: bool = False  # `needs` and `forbids` also look at the states that passive buffs give
    needs_hp: tuple[float, float] = ()  # only reaches targets whose HP is within this share of their max HP (0.5 = 50%)
    states: tuple[str, ...] = ()  # traits the buff has beyond those of its effect type
    removes: tuple[str, ...] = ()  # *_CLEAR: only takes buffs with one of these traits
    # TRIGGER_*: what it runs. SELF is the holder and ONE_ENEMY the other side of the attack.
    sub_effects: tuple[Effect, ...] = ()
    # Attack and hit triggers, POWER_UP, NP_GAIN_UP, STAR_DROP_*, CARD_RES_*, DAMAGE_CUT: only for attacks with one of these
    # ATTACK_TRAITS
    on: tuple[str, ...] = ()
    once: bool = False  # trigger or sub-effect: once per attack, however many enemies it hits
    min_stars: int = 0  # skills: only works while the party holds this many critical stars ...
    max_stars: int | None = None  # ... and no more than this many
    grants: tuple[str, ...] = ()  # TRAIT_* and FIELD_*
    needs_field: tuple[str, ...] = ()  # only works if the field has one of these traits when it is used
    while_field: tuple[str, ...] = ()  # buff that only counts while the field has one of these traits
    while_has: tuple[str, ...] = ()  # ... while the unit that carries it has one of these
    stack_limit: int = 0  # not added to a unit that carries this many of the same already; 0 = no limit
    while_hp: tuple[float, float] = ()  # buff that only counts while its carrier's HP is within this share of the max HP
    # Added to `value` by the carrier's HP: (at the top of the range, at the bottom, bottom, top), nothing above the range
    hp_scale: tuple[float, float, float, float] = ()
    # `value` counts once for every buff of the carrier with one of these traits. NP_CHARGE: for every such buff of the
    # units in `among`, seen from the unit that gets the NP, and with `per_trait` also for every such trait of their own.
    # *_ABSORB: `among` is whom it takes from, seen from the user.
    per_state: tuple[str, ...] = ()
    per_trait: bool = False
    among: tuple[TargetType, ...] = (TargetType.SELF,)
    # CLASS_AFFINITY: (whether for attacks "by" or "on" the carrier, its class, the other class, multiplier, how).
    # "force" replaces the usual multiplier, "min" and "max" only lower or raise it.
    affinity: tuple[tuple[str, str, str, float, str], ...] = ()
    # Only works after effect number `after_func` (from 1) of the same skill or NP did; negative = only if that one failed.
    # An effect that removes buffs works if it finds one. `after_who`: "any" = on somebody, "all" = on every target,
    # "same" = on the unit that this effect is about to reach. Not for passives.
    after_func: int | None = None
    after_who: str = "any"
    # Only one of the units in `target`: the "first" or "last" in formation order, one at "random", or the one with the
    # "lowest_hp" share. Units that `needs` and `forbids` rule out are passed over.
    pick: str = ""
    # Part of this option (from 0) of a skill whose user picks one; an option without effects does nothing extra.
    choice: int | None = None
    # Random branch of a skill or NP: one number from 0 to 1 is rolled for the whole skill, and the effect only works if it
    # falls into this range (from, up to but without). Effects of the same branch share their range.
    roll: tuple[float, float] = ()
    use_rate: float = 1.0  # chance that the buff works, rolled anew for every attack, Guts and end of turn
    needs_any: tuple[tuple[str, ...], ...] = ()  # only reaches targets with every trait of at least one of these groups

    def reaches(self, unit: Combatant) -> bool:
        return (not self.needs or unit.matches(self.needs, passives=self.sees_passives)) and not (
            self.forbids and unit.matches(self.forbids, passives=self.sees_passives)) and (
            not self.needs_hp or self.needs_hp[0] <= unit.hp_rate <= self.needs_hp[1]) and (
            not self.needs_any or any(unit.matches(group, need_all=True) for group in self.needs_any))


@dataclass
class Buff:
    effect_type: EffectType
    value: float
    turns: float  # counts down 0.5 at the end of the player turn and 0.5 at the end of the enemy turn
    times: int | None = None
    card: CardType | None = None
    passive: bool = False
    versus: tuple[str, ...] = ()
    versus_all: bool = False
    states: tuple[str, ...] = ()
    sub_effects: tuple[Effect, ...] = ()
    on: tuple[str, ...] = ()
    once: bool = False
    grants: tuple[str, ...] = ()
    while_field: tuple[str, ...] = ()
    while_has: tuple[str, ...] = ()
    while_hp: tuple[float, float] = ()
    hp_scale: tuple[float, float, float, float] = ()
    per_state: tuple[str, ...] = ()
    affinity: tuple[tuple[str, str, str, float, str], ...] = ()
    use_rate: float = 1.0
    idle: bool = False  # lost its last use_rate roll

    @property
    def marks(self) -> frozenset[str]:
        """Everything the buff can be counted or taken by: its own traits and the ones it gives to its carrier."""
        return self.all_traits.union(self.grants) if self.effect_type is EffectType.TRAIT_ADD else self.all_traits

    @property
    def traits(self) -> frozenset[str]:
        return type_traits(self.effect_type, self.states).union(self.states)

    @property
    def all_traits(self) -> frozenset[str]:
        """`traits` and whether it is a buff or a debuff."""
        return incoming_traits(self.effect_type, self.states)


def is_debuff(b: Effect | Buff) -> bool:
    """Some types are only a debuff when they go down (debuff resist, max HP); `states` tells for those."""
    return b.effect_type in DEBUFFS or DEBUFF_STATE in b.states


@dataclass(frozen=True)
class Skill:
    name: str
    cooldown: int
    effects: tuple[Effect, ...]
    # Usable only while the user's NP gauge (%) / the party's critical stars are at least this high. The price itself
    # is an ordinary NP_LOSS / STAR_LOSS effect, as in the game data.
    min_np: float = 0.0
    min_stars: int = 0


@dataclass(frozen=True)
class MysticCode:
    name: str
    skills: tuple[Skill, ...]


@dataclass(frozen=True)
class NoblePhantasm:
    name: str
    card_type: CardType
    damage_mult: float = 0.0  # 4.0 = 400%; 0 = support NP
    is_aoe: bool = False
    hits: tuple[int, ...] = (100,)
    effects: tuple[Effect, ...] = ()  # applied after the damage
    pre_effects: tuple[Effect, ...] = ()  # applied before the damage
    ignore_def: bool = False
    special_mult: float = 1.0  # extra multiplier against targets with one of special_traits
    special_traits: tuple[str, ...] = ()
    special_per_state: float = 0.0  # added to special_mult for every buff on the target with one of special_traits
    special_state_limit: int = 0  # ... counting at most this many
    special_own: bool = False  # the user has to have special_traits, not the target
    special_all: bool = False  # ... with all of special_traits
    hp_low_mult: float = 0.0  # added to damage_mult in proportion to the user's missing HP (all of it at 0 HP)
    np_gain: float | None = None  # % per hit; None = the servant's np_gain
    overcharged: tuple[NoblePhantasm, ...] = ()  # this NP at Overcharge 2-5; empty = the same at every level

    def at_overcharge(self, level: int) -> NoblePhantasm:
        return self.overcharged[level - 2] if level > 1 and self.overcharged else self


@dataclass(frozen=True)
class CommandCard:
    servant_idx: int
    card_type: CardType
    stars: int = 0
    deck_idx: int = 0  # position in the servant's own 5-card deck


# Classes that only enemies have, by their Atlas Academy names. "beastIII" is for data that does not tell R from L.
ENEMY_ONLY_CLASSES = ("demonGodPillar", "beastI", "beastII", "beastIII", "beastIIIR", "beastIIIL", "beastIV")
_ENEMY_CLASS_SPELLINGS = {
    **{name.lower(): name for name in ENEMY_ONLY_CLASSES},
    # Story-specific boss class aliases from Atlas NA main story quests (Part 1 ~ Lostbelt 7)
    "ushichaostide": "beastII",
    "agarthapenth": "berserker",
    "salemabby": "foreigner",
    "beastunknown": "beastII",
    "uolgamariealiengod": "beastII",
    "uolgamarie": "beastII",
    "beastilost": "beastI",
}


@lru_cache(maxsize=256)
def normalize_class_name(name: str) -> str:
    """Atlas name of an enemy-only class written in another way ("beastIII_r"); any other name comes back unchanged."""
    return _ENEMY_CLASS_SPELLINGS.get(name.replace("_", "").lower(), name)


@dataclass(kw_only=True)
class Combatant:
    name: str
    class_name: str
    max_hp: int
    atk: int
    attribute: str | None = None  # hidden attribute: human / sky / earth / star / beast; None = always neutral
    traits: frozenset[str] = frozenset()  # Atlas Academy trait names, e.g. "dragon"
    death_rate: float = 0.0  # base chance to fall to instant death; 0 = never
    passives: tuple[Effect, ...] = ()
    hp: int = 0  # set by BattleEngine.reset
    buffs: list[Buff] = field(default_factory=list)
    field_traits: frozenset[str] = frozenset()  # of the battlefield, kept up to date by BattleEngine

    def __post_init__(self) -> None:
        self.class_name = normalize_class_name(self.class_name)

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def effective_max_hp(self) -> int:
        return max(1, self.max_hp + int(self.total(EffectType.MAX_HP_UP)))

    @property
    def stunned(self) -> bool:
        return self.has(EffectType.STUN) or self.has(EffectType.CHARM)

    @property
    def hp_rate(self) -> float:
        """HP as a share of max HP, cut to 0.1% steps like in the game's own conditions."""
        return self.hp * 1000 // self.effective_max_hp / 1000

    def states(self, passives: bool = True) -> set[str]:
        """Traits given by the current buffs."""
        return set().union(*(b.all_traits for b in self.buffs if passives or not b.passive))

    @property
    def atk_mod(self) -> float:
        return self.total(EffectType.ATK_UP) - self.total(EffectType.ATK_DOWN)

    @property
    def def_mod(self) -> float:
        return self.total(EffectType.DEF_UP) - self.total(EffectType.DEF_DOWN)

    def np_dmg_mod(self, foe: Combatant) -> float:
        boost = 1 + self.total(EffectType.NP_DMG_BOOST)
        return self.total(EffectType.NP_DMG_UP, foe=foe) * boost - self.total(EffectType.NP_DMG_DOWN, foe=foe)

    def crit_mod(self, card: CardType, foe: Combatant) -> float:
        return self.total(EffectType.CRIT_DMG_UP, card, foe) - self.total(EffectType.CRIT_DMG_DOWN, card, foe)

    def heal(self, amount: float) -> None:
        """Restore HP, scaled by the unit's own healing received buffs."""
        rate = max(1 + self.total(EffectType.HEAL_UP) - self.total(EffectType.HEAL_DOWN), 0)
        self.hp = min(self.hp + int(round(amount * rate, 6)), self.effective_max_hp)

    def identity(self) -> set[str]:
        """Class, attribute and traits, with the changes that buffs make to them right now."""
        own = {"class" + self.class_name[0].upper() + self.class_name[1:], *self.traits}
        if self.attribute:
            own.add("attribute" + self.attribute.capitalize())
        for b in self.buffs:
            if b.grants and (not b.while_field or not self.field_traits.isdisjoint(b.while_field)):
                if b.effect_type is EffectType.TRAIT_ADD:
                    own.update(b.grants)
                elif b.effect_type is EffectType.TRAIT_REMOVE:
                    own.difference_update(b.grants)
        return own

    def matches(self, required: tuple[str, ...], need_all: bool = False, passives: bool = True) -> bool:
        """Trait check. Class, attribute and buff states count too ("classSaber", "attributeSky", "buffPoison").
        `passives`: whether passive buffs give states."""
        own = self.identity()
        if self.buffs and not TRACKED_STATES.isdisjoint(required):
            own |= self.states(passives)
        return own.issuperset(required) if need_all else not own.isdisjoint(required)

    def count_states(self, names: Collection[str], own_traits: bool = False, passives: bool = True) -> int:
        """How many buffs with one of these traits the unit carries, plus how many of them it has by itself."""
        count = sum(not b.marks.isdisjoint(names) for b in self.buffs if passives or not b.passive)
        # Every unit in the game "canBeInBattle", also the ones made by hand that do not list it
        return count + len(self.traits.union({"canBeInBattle"}).intersection(names)) if own_traits else count

    def active(self, b: Buff) -> bool:
        """Whether a buff of this unit counts here and now."""
        return not b.idle and (not b.while_field or not self.field_traits.isdisjoint(b.while_field)) and (
            not b.while_has or self.matches(b.while_has)) and (
            not b.while_hp or b.while_hp[0] <= self.hp_rate <= b.while_hp[1])

    def _worth(self, b: Buff) -> float:
        """Value of a buff that depends on the HP or the states of this unit."""
        value = b.value * sum(not x.all_traits.isdisjoint(b.per_state) for x in self.buffs) if b.per_state else b.value
        if b.hp_scale and self.hp_rate <= b.hp_scale[3]:
            top, bottom, low, high = b.hp_scale
            value += top + (bottom - top) * (high - max(self.hp_rate, low)) / (high - low)
        return value

    def has(self, effect_type: EffectType) -> bool:
        # Plain loops here and in total(): these two are the hottest calls of the simulator.
        for b in self.buffs:
            if b.effect_type is effect_type and self.active(b):
                return True
        return False

    def total(
        self, effect_type: EffectType, card: CardType | None = None, foe: Combatant | None = None, attack: Collection[str] = (),
    ) -> float:
        """Buffs limited to a card, a foe's traits or a kind of attack only count when that card / foe / attack is given."""
        value = 0
        for b in self.buffs:
            if b.effect_type is effect_type and (b.card is None or b.card is card) and (
                    not b.versus or foe is not None and foe.matches(b.versus, b.versus_all)) and (
                    not b.on or any(t in attack for t in b.on)) and self.active(b):
                value += self._worth(b) if b.hp_scale or b.per_state else b.value
        return value

    @staticmethod
    def _concerns(b: Buff, incoming: frozenset[str], other: Combatant | None) -> bool:
        """Whether an immunity, resistance or success rate is about a buff with the traits `incoming`."""
        if not b.versus:
            return NEUTRAL not in incoming
        known = incoming.union(other.identity()) if other else incoming
        return (all if b.versus_all else any)(n[1:] not in known if n[0] == "-" else n in known for n in b.versus)

    def rate_for(self, effect_type: EffectType, incoming: frozenset[str], other: Combatant | None) -> float:
        """total() of a resistance or success rate for one buff that is about to be applied. `other`: the unit on the
        other side, i.e. who gives it (resistance) or gets it (success rate)."""
        value = 0
        for b in self.buffs:
            if b.effect_type is effect_type and self._concerns(b, incoming, other) and self.active(b):
                value += self._worth(b)
        return value

    def consume_immunity(self, effect_type: EffectType, incoming: frozenset[str], giver: Combatant | None) -> bool:
        """Use one charge of an immunity to a buff that is about to be applied; False if it gets through."""
        return self._use([b for b in self.buffs if b.effect_type is effect_type
                          and self._concerns(b, incoming, giver) and self.active(b)]) is not None

    def card_mod(self, card_type: CardType, target: Combatant, attack: Collection[str] = ()) -> float:
        """Own card buffs minus the target's resistance to that card."""
        return (self.total(CARD_BUFF[card_type]) - target.total(EffectType.CARD_RES_UP, card_type, attack=attack)
                + target.total(EffectType.CARD_RES_DOWN, card_type, attack=attack))

    def spend(
        self, effect_types: set[EffectType], card: CardType, foes: list[Combatant], attack: Collection[str] = (),
    ) -> None:
        """An attack uses up one charge of every use-limited buff that took part in it."""
        for b in self.buffs:
            if b.times is not None and b.effect_type in effect_types and b.card in (None, card) and (
                    not b.versus or any(f.matches(b.versus, b.versus_all) for f in foes)) and (
                    not b.on or any(t in attack for t in b.on)) and self.active(b):
                b.times -= 1
        self.buffs = [b for b in self.buffs if b.times != 0]

    def consume(self, *effect_types: EffectType) -> Buff | None:
        """Use one charge of a matching buff (unlimited ones first); None if there is none."""
        return self._use([b for b in self.buffs if b.effect_type in effect_types and self.active(b)])

    def _use(self, found: list[Buff]) -> Buff | None:
        if not found:
            return None
        buff = min(found, key=lambda b: b.times is not None)
        if buff.times is not None:
            buff.times -= 1
            if buff.times <= 0:
                self.buffs = [b for b in self.buffs if b is not buff]
        return buff

    def tick_buffs(self) -> None:
        """Half a turn passes."""
        for b in self.buffs:
            if b.turns > 0:
                b.turns -= 0.5
        self.buffs = [b for b in self.buffs if b.turns != 0]
        if self.hp > self.effective_max_hp:
            self.hp = self.effective_max_hp


def check_append_level(level: int) -> int:
    if level not in range(11):
        raise ValueError(f"append skill levels must be 0 (locked) to 10, not {level}")
    return level


def append2_np(level: int) -> float:
    """Append 2, Mana Loading: starting NP %, 10 to 18 at levels 1 to 9 and 20 at level 10."""
    return 0.0 if check_append_level(level) == 0 else 20.0 if level == 10 else 9.0 + level


def append5_uses(level: int) -> int:
    """Append 5, Skill Reloading: how many skills per battle come back a turn earlier, each skill once at most."""
    return 0 if check_append_level(level) == 0 else 1 + (level >= 6) + (level == 10)


@dataclass(kw_only=True)
class Servant(Combatant):
    deck: tuple[CardType, ...]
    hits: dict[CardType, tuple[int, ...]]  # damage share of each hit
    np_gain: float  # % per hit, attacking
    card_np_gain: dict[CardType, float] = field(default_factory=dict)  # only cards that differ from np_gain
    np_gain_def: float  # % per hit taken
    star_rate: float
    star_weight: int
    skills: tuple[Skill, ...]
    noble_phantasm: NoblePhantasm
    np_level: int = 1  # sets the gauge limit; the NP's own numbers are in noble_phantasm
    skill_levels: tuple[int, ...] = (10, 10, 10)  # for information; the numbers are already in skills
    append2_level: int = 0  # Mana Loading, see append2_np; 0 = locked
    append5_level: int = 0  # Skill Reloading, see append5_uses; 0 = locked
    np: float = 0.0
    cooldowns: list[int] = field(default_factory=list)
    append5_uses_left: int = 0  # set by BattleEngine.reset, like the two fields around it
    append5_used_skills: set[int] = field(default_factory=set)  # skills that already had their turn off
    np_variants: tuple[NoblePhantasm, ...] = ()  # other NPs that NP_CHANGE can switch to
    own_np: NoblePhantasm | None = None  # set by BattleEngine.reset; noble_phantasm is always the one in use
    ce: CraftEssence | None = None  # BattleEngine.reset adds its stats to the battle copy

    @property
    def max_np(self) -> float:
        return 100.0 if self.np_level == 1 else 200.0 if self.np_level < 5 else 300.0

    def star_pull(self, card: CardType) -> float:
        return self.star_weight * max(1 + self.total(EffectType.STAR_WEIGHT_UP, card), 0)

    def sync_np(self) -> None:
        """Bring noble_phantasm in line with the newest NP_CHANGE buff, after buffs were added or removed."""
        if self.np_variants:
            choice = next((int(b.value) for b in reversed(self.buffs) if b.effect_type is EffectType.NP_CHANGE), 0)
            self.noble_phantasm = self.np_variants[choice - 1] if choice else self.own_np

    def tick_buffs(self) -> None:
        super().tick_buffs()
        self.sync_np()


@dataclass(kw_only=True)
class Enemy(Combatant):
    charge_max: int = 3  # 0 = never uses an NP
    charge: int = 0
    hits: int = 1
    np_card: CardType = CardType.ARTS
    np_mult: float = 3.0
    np_aoe: bool = False
    np_special_mult: float = 1.0  # extra multiplier against targets with one of np_special_traits
    np_special_traits: tuple[str, ...] = ()
    np_special_per_state: float = 0.0  # these five work like the fields of NoblePhantasm
    np_special_state_limit: int = 0
    np_special_own: bool = False
    np_special_all: bool = False
    np_hp_low_mult: float = 0.0
    np_effects: tuple[Effect, ...] = ()  # applied after the damage
    cards: tuple[CardType, ...] = (CardType.ARTS,)  # one is picked at random for each normal attack
    crit_rate: float = 0.0
    max_actions: int = 1
    # NP gained by attacking it / being hit by it and star rate; None = the usual value of its class
    np_mod: float | None = None
    def_np_mod: float | None = None
    star_mod: float | None = None
    # Break gauges: HP of each subsequent bar after the initial max_hp
    break_bars: tuple[int, ...] = ()
    break_effects: tuple[tuple[Effect, ...], ...] = ()  # optional effects triggered on each bar break
    skills: tuple[Skill, ...] = ()  # one is picked at random; cooldowns are not used
    skill_chance: float = 0.25  # chance that an action is a skill instead of an attack
    bars_broken: int = 0
    broken_this_turn: bool = False

    @property
    def break_bars_remaining(self) -> int:
        return max(len(self.break_bars) - self.bars_broken, 0)

    @property
    def total_bars(self) -> int:
        return 1 + len(self.break_bars)
