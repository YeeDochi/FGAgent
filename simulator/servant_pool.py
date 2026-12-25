"""Atlas Academy servant loader and the preset pool built from it.

data/servants.json holds trimmed Atlas JP entries (fetched 2026-12): every skill and NP level,
max-level stats without Fous/CEs, latest strengthened versions only.
data/traits.json is the Atlas trait id -> name table.
data/trigger_skills.json holds the skills run by triggered buffs, by id (see fetch_trigger_skills.py).
data/np_variants.json holds the NPs that NP change skills switch to, by collectionNo (see fetch_np_variants.py).
../data/servant_rankup_mats.json holds growth materials and the skills and NPs from before Rank Up Quests and Interludes
(see scripts/fetch_rankup_and_mats.py). It is optional and only read when asked for.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from .formulas import ATTRIBUTE_AFFINITY, CLASS_ATK_MOD, VALID_CLASSES
from .models import (
    ATTACK_TRAITS, BUFF_STATE, CARD_BUFF, CARD_TRAIT, COUNTERS, DEBUFF_STATE, DEBUFF_TRAITS, DEBUFFS, NEUTRAL, POSITIVE_TRAITS,
    TRACKED_STATES, CardType, Effect, EffectType as E,
    NoblePhantasm, Servant, Skill, TargetType as T, check_append_level, type_traits,
)

_CARDS = {"1": CardType.ARTS, "2": CardType.BUSTER, "3": CardType.QUICK, "4": CardType.EXTRA}
_CARD_TRAITS = {trait: card for card, trait in CARD_TRAIT.items()}
_TARGETS = {"self": T.SELF, "ptOne": T.ONE_ALLY, "ptAll": T.ALL_ALLIES, "ptOther": T.OTHER_ALLIES,
            "ptOneOther": T.NOT_ONE_ALLY, "enemy": T.ONE_ENEMY, "enemyAll": T.ALL_ENEMIES,
            "commandTypeSelfTreasureDevice": T.SELF, "ptSelfAnotherFirst": T.OTHER_ALLIES, "ptSelfAnotherLast": T.OTHER_ALLIES,
            "ptRandom": T.ALL_ALLIES, "ptOneHpLowestRate": T.ALL_ALLIES}
# The ones that stand for a single unit of the group -> Effect.pick
_PICKS = {"ptSelfAnotherFirst": "first", "ptSelfAnotherLast": "last", "ptRandom": "random", "ptOneHpLowestRate": "lowest_hp"}
_PASSIVE_TARGETS = {"self": T.SELF, "ptAll": T.ALL_ALLIES, "ptFull": T.ALL_ALLIES, "ptOther": T.OTHER_ALLIES,
                    "ptOtherFull": T.OTHER_ALLIES}
_TRAIT_NAMES: dict[str, str] = json.loads(Path(__file__).with_name("data").joinpath("traits.json").read_text("utf-8"))
_TRIGGER_SKILLS: dict[str, dict] = json.loads(
    Path(__file__).with_name("data").joinpath("trigger_skills.json").read_text("utf-8"))
_NP_VARIANTS: dict[str, list[dict]] = json.loads(
    Path(__file__).with_name("data").joinpath("np_variants.json").read_text("utf-8"))
_RANKUP_MATS_PATH = Path(__file__).parents[1] / "data" / "servant_rankup_mats.json"
# Atlas buff type -> trigger. Their "Value" / "Value2" are the id and level of a skill. Triggers at the start of a turn or
# of the battle, counterattacks and damage reflection are not modelled.
_TRIGGERS = {
    "attackBeforeFunction": E.TRIGGER_BEFORE_ATTACK, "attackBeforeFunctionMainOnly": E.TRIGGER_BEFORE_ATTACK,
    "commandattackBeforeFunction": E.TRIGGER_BEFORE_ATTACK, "commandattackBeforeFunctionMainOnly": E.TRIGGER_BEFORE_ATTACK,
    "attackAfterFunction": E.TRIGGER_ON_ATTACK, "attackAfterFunctionMainOnly": E.TRIGGER_ON_ATTACK,
    "commandattackAfterFunction": E.TRIGGER_ON_ATTACK, "commandattackAfterFunctionMainOnly": E.TRIGGER_ON_ATTACK,
    "damageFunction": E.TRIGGER_ON_HIT, "gutsFunction": E.TRIGGER_ON_GUTS, "deadFunction": E.TRIGGER_ON_DEATH,
    "selfturnendFunction": E.TRIGGER_TURN_END, "delayFunction": E.TRIGGER_DELAYED,
}
# Buff types whose "only against these traits" condition the engine checks
_VERSUS_BUFFS = {"upDamage", "upAtk", "downAtk", "upDefence", "downDefence", "upCriticaldamage", "upNpdamage",
                 "downCriticaldamage", "downNpdamage", "upCriticalpoint", "downCriticalpoint",
                 "upGrantInstantdeath", "upDamageIndividuality", "upDamageIndividualityActiveonly"}
# States that special attack NPs count, and the only ones that parse_effects reads as targets without `live_conditions`
_NP_STATES = {DEBUFF_STATE, "buffBound", "buffBurn", "buffPoison", "buffCurse", "buffCharm", "skillSeal", "buffDefUp",
              "buffEvade", "buffMentalEffect"}
# Effect arguments that make a buff depend on the battle
_LIVE_ARGS = {"while_hp", "hp_scale", "per_state", "on"}
# Effect types that the engine rolls a use rate for ("UseRate")
_ROLLED = {E.STAR_REGEN, E.NP_REGEN, E.HP_REGEN, E.CRIT_DMG_UP, E.STAR_DROP_UP, E.CRIT_CHANCE_UP, E.GUTS, E.GUTS_RATE}
# Special attack against buff states instead of traits
_STATE_VERSUS_BUFFS = {"upDamageIndividuality", "upDamageIndividualityActiveonly"}
# Buff types that can be limited to one card type, and the ones that can be limited to any kind of attack
_CARD_BUFFS = {"upCriticaldamage", "downCriticaldamage", "upStarweight", "downStarweight"}
_ATTACK_BUFFS = {"upDamage", "upCriticalpoint", "downCriticalpoint", "upDropnp", "multiattack"}
# Buff script keys that do not limit when the buff counts; any other key is not modelled, except for the traits
# ("INDIVIDUALITIE") and the HP ("HP_LOWER", "HP_HIGHER") that _own_conditions reads
_HARMLESS_SCRIPT = {"ProgressSelfTurn", "checkIndvType", "missText", "ReleaseText", "DamageRelease", "AppId"}

# Conditions on stars, enemy count, or a random / chosen branch. The stars are only modelled in servant skills, use rates
# and branches only with `live_conditions`.
_CONDITION_VALS = {"UseRate", "StarHigher", "TriggeredTargetHpRange", "TriggeredFieldCountTarget",
                   "TriggeredTargetBattlePointRateRange", "ActSet", "ActSelectIndex"}
# Conditions on the success of an earlier function -> Effect.after_who
_AFTER_VALS = {"TriggeredFuncPosition": "any", "TriggeredFuncPositionAll": "all", "TriggeredFuncPositionSameTarget": "same"}
# Takes the place of a function that is read somewhere else, because the others are referred to by their position
BLANK = {"funcType": "none", "funcTargetType": "self", "funcTargetTeam": "player", "functvals": [], "funcquestTvals": [],
         "traitVals": [], "buffs": [], "svals": [{}]}
# Buffs that switch the user's NP. The ones with a card type in their name are optional ("ActSelectIndex") or random.
_NP_CHANGES = {"tdTypeChange", "tdTypeChangeArts", "tdTypeChangeBuster", "tdTypeChangeQuick"}
# Buffs that give or take traits of the unit or of the field. Which ones is in the function's values.
_TRAIT_CHANGES = {
    "addIndividuality": E.TRAIT_ADD, "subIndividuality": E.TRAIT_REMOVE,
    "fieldIndividuality": E.FIELD_ADD, "toFieldChangeField": E.FIELD_ADD, "subFieldIndividuality": E.FIELD_REMOVE,
}
_NO_TRAIT = {0, 9999}  # stand-ins: what such a buff gives is the traits it has itself, e.g. "magicBullet"
# Traits of the battlefield. "fieldShoreOrImaginarySpace" is not one: Nemo has it himself while the field is either.
_NEMO_TRAIT = "fieldShoreOrImaginarySpace"
FIELD_TRAITS = frozenset(
    n for n in _TRAIT_NAMES.values() if n.startswith("field") and n != _NEMO_TRAIT) | {"milleniumCastle"}
# These only show a text or change the scenery, so leaving them out is not a gap
_COSMETIC_FUNCTIONS, _COSMETIC_BUFFS = {"none", "displayBuffstring"}, {"changeBgm"}
# Target "traits" that are really states given by buffs, on top of every buff* name. The ones in TRACKED_STATES count.
_STATE_TRAITS = {"happyHalloween", "quickBuff", "artsBuff", "busterBuff", "robinCounter",
                 "robinAllGone", "kuonjiAliceHasSkill3", "kingproteaProliferation", "myFairSoldier", "wrathOfTheEnshrinedDeity", "holdingHolyGrail", "2941", "3121", "3122", "10006", "10028"}

# NP charges that count buffs -> whether they count the units' own traits too
_COUNTED_CHARGES = {"gainNpBuffIndividualSum": False, "gainNpIndividualSum": True, "gainNpTargetSum": True}
# Their "Value2": on whom. Seen from the unit that gets the NP.
_COUNTED_UNITS = {0: (T.SELF,), 1: (T.ALL_ALLIES,), 2: (T.ALL_ENEMIES,), 3: (T.ALL_ALLIES, T.ALL_ENEMIES),
                  4: (T.OTHER_ALLIES, T.ALL_ENEMIES)}
# Whom "moveState" takes buffs from
_MOVED_FROM = {"ptOther": (T.OTHER_ALLIES,), "enemyAll": (T.ALL_ENEMIES,), "fieldOther": (T.OTHER_ALLIES, T.ALL_ENEMIES)}
# Functions that take something from other units and give it to the target, by what their "DependFunc" takes
# -> (effect type, factor on its value)
_ABSORBED = {"lossNp": (E.NP_ABSORB, 1e-2), "lossHpSafe": (E.HP_ABSORB, 1), "delayNpturn": (E.CHARGE_ABSORB, 1e-2)}
# How "overwriteClassRelation" changes a class advantage -> Effect.affinity
_AFFINITY_RULES = {"overwriteForce": "force", "overwriteMoreThanTarget": "min", "overwriteLessThanTarget": "max"}

# Atlas buff type -> (effect type, factor on Value)
_BUFFS = {
    "upAtk": (E.ATK_UP, 1e-3), "downAtk": (E.ATK_DOWN, 1e-3),
    "upDefence": (E.DEF_UP, 1e-3), "downDefence": (E.DEF_DOWN, 1e-3),
    "upNpdamage": (E.NP_DMG_UP, 1e-3), "upCriticaldamage": (E.CRIT_DMG_UP, 1e-3),
    "upDropnp": (E.NP_GAIN_UP, 1e-3), "upDamagedropnp": (E.DEF_NP_GAIN_UP, 1e-3),
    "upDamage": (E.POWER_UP, 1e-3), "upCriticalpoint": (E.STAR_DROP_UP, 1e-3),
    "upStarweight": (E.STAR_WEIGHT_UP, 1e-3), "downStarweight": (E.STAR_WEIGHT_UP, -1e-3),
    "addDamage": (E.DAMAGE_PLUS, 1), "subSelfdamage": (E.DAMAGE_CUT, 1),
    "regainNp": (E.NP_REGEN, 1e-2), "reduceHp": (E.HP_DRAIN, 1),
    "avoidance": (E.EVADE, 0), "invincible": (E.INVULN, 0), "specialInvincible": (E.SPECIAL_INVULN, 0),
    "breakAvoidance": (E.SURE_HIT, 0), "pierceInvincible": (E.IGNORE_INVULN, 0), "pierceDefence": (E.IGNORE_DEF, 0),
    "regainHp": (E.HP_REGEN, 1), "regainStar": (E.STAR_REGEN, 1),
    "upCriticalrate": (E.CRIT_CHANCE_UP, 1e-3), "downCriticalrate": (E.CRIT_CHANCE_DOWN, 1e-3),
    "donotSkill": (E.SKILL_SEAL, 0), "donotNoble": (E.NP_SEAL, 0),
    "upDefencecommandall": (E.CARD_RES_UP, 1e-3), "downDefencecommandall": (E.CARD_RES_DOWN, 1e-3),
    "upChagetd": (E.OVERCHARGE_UP, 1), "upHate": (E.TAUNT, 0), "guts": (E.GUTS, 1), "donotAct": (E.STUN, 0),
    "upResistInstantdeath": (E.DEATH_RESIST, 1e-3), "upNonresistInstantdeath": (E.DEATH_RESIST, -1e-3),
    "upGrantInstantdeath": (E.DEATH_CHANCE, 1e-3), "avoidInstantdeath": (E.DEATH_IMMUNE, 0),
    "addMaxhp": (E.MAX_HP_UP, 1), "subMaxhp": (E.MAX_HP_UP, -1),
    "upDamageIndividuality": (E.POWER_UP, 1e-3), "upDamageIndividualityActiveonly": (E.POWER_UP, 1e-3),
    "upToleranceSubstate": (E.BUFF_REMOVAL_RESIST, 1e-3),
    "downNpdamage": (E.NP_DMG_DOWN, 1e-3), "downCriticaldamage": (E.CRIT_DMG_DOWN, 1e-3),
    "downCriticalpoint": (E.STAR_DROP_DOWN, 1e-3),
    "upGainHp": (E.HEAL_UP, 1e-3), "downGainHp": (E.HEAL_DOWN, 1e-3),
    "downCriticalRateDamageTaken": (E.CRIT_CHANCE_RESIST, 1e-3),
    "fixCommandcard": (E.CARD_LOCK, 0), "donotSelectCommandcard": (E.NO_CARDS, 0),
    "gutsRatio": (E.GUTS_RATE, 1e-3), "donotRecovery": (E.HEAL_DOWN, 0), "upGivegainHp": (E.HEAL_GIVEN_UP, 1e-3),
    "downNpturnval": (E.CHARGE_SLOW, 1), "multiattack": (E.MULTI_HIT, 1), "addSelfdamage": (E.DAMAGE_TAKEN_PLUS, 1),
    "pierceSubdamage": (E.IGNORE_DAMAGE_CUT, 0),
}
_NO_HEALING = 100.0  # HEAL_DOWN of "cannot recover HP": more than any HEAL_UP can make up for
# What decides whether a buff gets onto a unit -> (effect type for debuffs, for other buffs, factor on Value)
_GUARDS = {
    "avoidState": (E.DEBUFF_IMMUNE, E.BUFF_BLOCK, 0),
    "upTolerance": (E.DEBUFF_RESIST, E.BUFF_RESIST, 1e-3), "downTolerance": (E.DEBUFF_RESIST, E.BUFF_RESIST, -1e-3),
    "upGrantstate": (E.DEBUFF_CHANCE, E.BUFF_CHANCE, 1e-3), "downGrantstate": (E.DEBUFF_CHANCE, E.BUFF_CHANCE, -1e-3),
}
# Buff types that stand for several states: the buff's own traits ("vals") tell which. Data without them keeps the
# general effect type.
_BUFF_KINDS = {
    "reduceHp": {"buffBurn": E.BURN, "buffPoison": E.POISON, "buffCurse": E.CURSE}, "donotAct": {"buffCharm": E.CHARM},
}
_AMPLIFIERS = {"buffBurn": E.BURN_AMP, "buffPoison": E.POISON_AMP, "buffCurse": E.CURSE_AMP}
# Atlas function type -> (effect type, factor on Value)
_FUNCTIONS = {
    "gainNp": (E.NP_CHARGE, 1e-2), "gainStar": (E.STAR_GAIN, 1), "gainHp": (E.HEAL, 1), "lossHpSafe": (E.HP_LOSS, 1),
    "lossHp": (E.HP_LOSS_LETHAL, 1),
    "delayNpturn": (E.CHARGE_DOWN, 1), "hastenNpturn": (E.CHARGE_DOWN, -1), "lossNp": (E.NP_LOSS, 1e-2),
    "lossStar": (E.STAR_LOSS, 1),
    "shortenSkill": (E.COOLDOWN_DOWN, 1), "extendSkill": (E.COOLDOWN_DOWN, -1),
    "instantDeath": (E.INSTANT_DEATH, 0), "forceInstantDeath": (E.FORCE_DEATH, 0),
    "cardReset": (E.CARD_SHUFFLE, 0), "gainMultiplyNp": (E.NP_MULTIPLY, 1e-3),
}


def _names(traits: list[dict]) -> list[str]:
    """Trait names; the ones Atlas has no name for go by their id."""
    return [str(t["id"]) if t["name"] == "unknown" and "id" in t else t["name"] for t in traits]


def parse_identity(attribute: str | None, traits: list[dict]) -> dict:
    """attribute / traits arguments shared by Servant and Enemy."""
    return dict(attribute=attribute if attribute in ATTRIBUTE_AFFINITY else None, traits=frozenset(_names(traits)))


def parse_special(damage: dict | None, skipped: list[str]) -> dict:
    """The NoblePhantasm arguments of an NP that is stronger in some cases. Ones that check rarity or states nobody gives
    are reported as skipped."""
    if damage is None or damage["funcType"] in ("damageNp", "damageNpPierce"):
        return {}
    vals, per_state, limit = damage["svals"][0], 0, 0
    if damage["funcType"] == "damageNpHpratioLow":
        return dict(hp_low_mult=vals["Target"] / 1000)
    if damage["funcType"] == "damageNpIndividualSum" and vals["Target"] == 0 and vals["Correction"] and vals.get("ParamAddMaxCount"):
        names = tuple(_TRAIT_NAMES.get(str(i), str(i)) for i in vals["TargetList"])
        if COUNTERS.issuperset(names):  # on the user
            return dict(special_mult=vals["Value2"] / 1000, special_traits=names, special_own=True,
                        special_per_state=vals["Correction"] / 1000, special_state_limit=vals["ParamAddMaxCount"])
    by_state = damage["funcType"] == "damageNpStateIndividualFix"
    need_all = damage["funcType"] == "damageNpAndOrCheckIndividuality" and bool(vals.get("AndCheckIndividualityList"))
    if by_state or damage["funcType"] == "damageNpIndividual":
        ids, mult = [vals["Target"]], vals["Correction"]
    elif need_all and "AndOrCheckIndividualityList" not in vals:
        ids, mult = vals["AndCheckIndividualityList"], vals["Correction"]
    elif damage["funcType"] == "damageNpIndividualSum" and vals["Target"] == 1 and (
            vals["Correction"] == 0 or len(vals["TargetList"]) == 1):
        ids, mult = vals["TargetList"], vals["Value2"] + vals["Correction"]
        names = {_TRAIT_NAMES.get(str(i)) for i in ids}
        # Buffs can be on the target several times, unlike its own traits
        if vals["Correction"] and vals.get("ParamAddMaxCount") and _NP_STATES.issuperset(names):
            by_state, mult, per_state, limit = True, vals["Value2"], vals["Correction"], vals["ParamAddMaxCount"]
    else:
        ids, mult = [], 0
    names = tuple(_TRAIT_NAMES.get(str(i), str(i)) for i in ids)
    # Unnamed ids may be buff traits, and only some of those are tracked
    if not names or not (_NP_STATES.issuperset(names) if by_state
                         else all(n == "buffEvade" or not n.startswith("buff") and not n.isdigit() for n in names)):
        skipped.append(damage["funcType"])
        return {}
    return dict(special_mult=mult / 1000, special_traits=names, special_per_state=per_state / 1000,
                special_state_limit=limit, special_all=need_all)


def _parse_guard(buff: dict) -> tuple[tuple[E, float], CardType | None, dict] | None:
    """_parse_buff for _GUARDS. One of the two trait lists is about the buff to be let through or kept off, the other
    one about the unit on the other side: who gets it for success rates."""
    kind, script = buff["type"], buff.get("script") or {}
    about, other = buff["ckOpIndv"], buff["ckSelfIndv"]
    if kind.endswith("Grantstate"):
        about, other = other, about
    names, need_all = _names(about), script.get("checkIndvType") in (1, 3)
    if any(t.get("negative") for t in about) or not script.keys() <= _HARMLESS_SCRIPT or not (
            names or kind == "upGrantstate"):
        return None
    if other and (names not in ([DEBUFF_STATE], [BUFF_STATE]) or not kind.endswith("Grantstate")):
        return None
    if not _plain_traits(n for n in names if n not in DEBUFF_TRAITS | POSITIVE_TRAITS | {DEBUFF_STATE, BUFF_STATE}):
        return None
    for_debuffs, for_buffs, factor = _GUARDS[kind]
    positive = not POSITIVE_TRAITS.union({BUFF_STATE}).isdisjoint(names)
    if names and positive != DEBUFF_TRAITS.union({DEBUFF_STATE}).isdisjoint(names):  # about both, or about neither
        return None
    # Which of the two sides a buff is on comes with the effect type
    versus = [n for n in names if n not in (DEBUFF_STATE, BUFF_STATE)]
    if len(versus) < len(names) and not need_all:
        versus = []
    if other:
        versus = [("-" if t.get("negative") else "") + n for t, n in zip(other, _names(other))]
        if not _plain_traits(n.lstrip("-") for n in versus):
            return None
    return (for_buffs if positive else for_debuffs, factor), None, (
        dict(versus=tuple(versus), versus_all=need_all) if versus else {})


def _plain_traits(names: Iterable[str]) -> bool:
    """Whether all of these are traits of units, not of buffs. Atlas has no names for some that buffs have."""
    return all(not n.isdigit() and not n.startswith("buff") and n not in _STATE_TRAITS for n in names)


def _own_conditions(buff: dict) -> tuple[dict, dict]:
    """(the buff without the conditions on its carrier that are modelled, Effect arguments for those)."""
    script, conditions = dict(buff.get("script") or {}), {}
    needed = script.get("INDIVIDUALITIE") or {}
    if needed and not needed.get("negative"):
        name = needed["name"]
        if name in FIELD_TRAITS:
            conditions["while_field"] = (name,)
        elif name in TRACKED_STATES or name.startswith(("class", "attribute", "alignment", "gender")):
            conditions["while_has"] = (name,)
        if conditions:
            del script["INDIVIDUALITIE"]
    if buff["type"] not in ("addMaxhp", "subMaxhp") and not script.keys().isdisjoint({"HP_LOWER", "HP_HIGHER"}):
        conditions["while_hp"] = script.pop("HP_HIGHER", 0) / 1000, script.pop("HP_LOWER", 1000) / 1000
    own = buff["ckSelfIndv"]
    if "while_has" not in conditions and _names(own) == [_NEMO_TRAIT] and not own[0].get("negative"):
        conditions["while_has"], own = (_NEMO_TRAIT,), []
    return buff | {"script": script, "ckSelfIndv": own}, conditions


def _attack_condition(names: list[str], need_all: bool) -> tuple[CardType | None, tuple[str, ...]] | None:
    """(card, Effect.on) of a buff that only counts for attacks with these traits, or None if that cannot be told."""
    if not ATTACK_TRAITS.issuperset(names):
        return None
    cards, others = [n for n in names if n in _CARD_TRAITS], [n for n in names if n not in _CARD_TRAITS]
    if len(cards) <= 1 and len(others) <= 1 and (need_all or len(names) <= 1):
        return _CARD_TRAITS[cards[0]] if cards else None, tuple(others)
    return None if need_all else (None, tuple(names))


def _parse_buff(buff: dict) -> tuple[tuple[E, float], CardType | None, dict] | None:
    """((effect type, factor), card restriction, Effect arguments), or None if the buff or its condition is not modelled."""
    buff, conditions = _own_conditions(buff)
    if parsed := _parse_guard(buff) if buff["type"] in _GUARDS else _parse_plain_buff(buff):
        return *parsed[:2], parsed[2] | conditions
    return None


def _parse_affinity(buff: dict) -> tuple[tuple[E, float], CardType | None, dict] | None:
    """_parse_buff for class advantages. Classes that the simulator does not know are left out."""
    script = buff["script"]
    if buff["ckSelfIndv"] or buff["ckOpIndv"] or not script.keys() <= _HARMLESS_SCRIPT | {"relationId"}:
        return None
    attacks, defends = script["relationId"]["atkSide"], script["relationId"]["defSide"]
    found = [("by", own, foe, rule) for own, foes in attacks.items() for foe, rule in foes.items()]
    found += [("on", own, foe, rule) for foe, owns in defends.items() for own, rule in owns.items()]
    if any(rule["type"] not in _AFFINITY_RULES for *_, rule in found):
        return None
    return (E.CLASS_AFFINITY, 0), None, dict(affinity=tuple(
        (when, own, foe, rule["damageRate"] / 1000, _AFFINITY_RULES[rule["type"]]) for when, own, foe, rule in found
        if own in VALID_CLASSES and foe in VALID_CLASSES))


def _parse_scripted(buff: dict) -> tuple[E, float] | None:
    """_BUFFS entry of a buff whose script tells what it does, None if that is something else than what is modelled."""
    kind, script = buff["type"], buff.get("script") or {}
    if buff["ckSelfIndv"] or buff["ckOpIndv"]:
        return None
    if kind == "buffRate":  # makes other buffs stronger
        return (E.NP_DMG_BOOST, 1e-3) if script.keys() == {"UpBuffRateBuffIndiv"} and _names(
            script["UpBuffRateBuffIndiv"]) == ["buffNpDamageUp"] else None
    if kind == "pierceSpecialInvincible":
        spared = [_names(group) for group in script.get("NotPierceIndividuality", ())]
        return (E.IGNORE_SPECIAL_INVULN, 0) if script.keys() == {"NotPierceIndividuality"} and ["buffEvade"] in spared else None
    change = script.get("convert") or {}  # "buffConvert": turns buffs into others as they arrive
    known = script.keys() == {"convert"} and (change.get("targetLimit"), change.get("convertType")) == ("all", "buff") and (
        {b["type"] for b in change["targets"]}, {b["type"] for b in change["convertBuffs"]}) == (
        {"invincible"}, {"specialInvincible"})
    return (E.CONVERT_INVULN, 0) if known else None


def _parse_plain_buff(buff: dict) -> tuple[tuple[E, float], CardType | None, dict] | None:
    """_parse_buff without the conditions that any buff can have."""
    own, other, versus = _names(buff["ckSelfIndv"]), _names(buff["ckOpIndv"]), {}
    kind, script = buff["type"], buff.get("script") or {}
    if kind == "overwriteClassRelation":
        return _parse_affinity(buff)
    if kind in ("buffRate", "pierceSpecialInvincible", "buffConvert"):
        return (scripted, None, {}) if (scripted := _parse_scripted(buff)) else None
    if other and TRACKED_STATES.issuperset(other):  # asks for the same buffs by type
        script = {k: v for k, v in script.items() if k != "CheckOpponentBuffTypes"}
    need_all = script.get("checkIndvType") in (1, 3)
    if kind == "subSelfdamage" and other == ["cardNP"] and buff["ckOpIndv"][0].get("negative") and not own:
        return _BUFFS[kind], None, dict(on=("faceCard",))  # every attack is one or the other
    negative = any(t.get("negative") for t in buff["ckSelfIndv"] + buff["ckOpIndv"])
    # Guts conditions only say "unless Guts is blocked", which nothing in the simulator does
    guts = kind in ("guts", "gutsRatio")
    if not guts and (negative or not script.keys() <= _HARMLESS_SCRIPT):
        return None
    card = _CARD_TRAITS.get(own[0]) if len(own) == 1 else None
    if kind in _STATE_VERSUS_BUFFS and not (other and TRACKED_STATES.issuperset(other)):
        return None
    if kind == "upFuncHpReduce":
        return ((_AMPLIFIERS[own[0]], 1e-3), None, {}) if len(own) == 1 and own[0] in _AMPLIFIERS and not other else None
    if kind == "upToleranceSubstate":  # lists every kind of buff next to the general one
        return (_BUFFS[kind], None, {}) if "buffPositiveEffect" in other and not own else None
    if kind == "upCommandall":
        return ((CARD_BUFF[card], 1e-3), None, {}) if card and not other else None
    if kind in ("upDefencecommandall", "downDefencecommandall"):
        if own or not other or not (attack := _attack_condition(other, need_all)):
            return None
        return _BUFFS[kind], attack[0], dict(on=attack[1]) if attack[1] else {}
    if kind in _CARD_BUFFS and card:
        own = []
    elif kind in _ATTACK_BUFFS and own and (attack := _attack_condition(own, need_all)):
        card, own = attack[0], []
        versus = dict(on=attack[1]) if attack[1] else {}
    if kind in _VERSUS_BUFFS and other and script.get("checkIndvType", 0) in (0, 1, 2, 3):
        versus = versus | dict(versus=tuple(other), versus_all=need_all)
        other = []
    elif guts:
        other = []
    elif kind == "donotRecovery":
        versus = dict(value=_NO_HEALING)
    if kind not in _BUFFS or own or other:
        return None
    states = {t["name"] for t in buff.get("vals", ())}
    special = next((e for state, e in _BUFF_KINDS.get(kind, {}).items() if state in states), None)
    return (special, _BUFFS[kind][1]) if special else _BUFFS[kind], card, versus


def _parse_trigger(buff: dict, vals: dict, holder: str, skipped: list[str], live: bool) -> tuple[E, dict] | None:
    """(effect type, Effect arguments) of a buff that runs a skill, or None if nothing of it is modelled.

    `holder` is the side that carries the buff. Parts of the skill that are not modelled are reported as "buff > part".
    """
    kind, script = buff["type"], buff.get("script") or {}
    trigger, own, other = _TRIGGERS[kind], _names(buff["ckSelfIndv"]), _names(buff["ckOpIndv"])
    # As with Guts itself, a condition on Guts only says "unless it is blocked"
    if any(t.get("negative") for t in buff["ckSelfIndv"] + buff["ckOpIndv"]) or (
            trigger is not E.TRIGGER_ON_GUTS and not script.keys() <= _HARMLESS_SCRIPT):
        return None
    command = kind.startswith("commandattack")  # these ignore NPs
    if trigger is E.TRIGGER_ON_HIT and not own and ATTACK_TRAITS.issuperset(other):
        own, other = other, []
    if not ATTACK_TRAITS.issuperset(own) or (command and len(own) > 1):
        return None
    if own and trigger not in (E.TRIGGER_BEFORE_ATTACK, E.TRIGGER_ON_ATTACK, E.TRIGGER_ON_HIT):
        return None
    if other and (trigger not in (E.TRIGGER_BEFORE_ATTACK, E.TRIGGER_ON_ATTACK) or any(
            n.isdigit() or n.startswith("buff") and n not in TRACKED_STATES for n in other)):
        return None
    card = _CARD_TRAITS.get(own[0]) if len(own) == 1 else None
    on = () if card else tuple(own)
    skill, missing = _TRIGGER_SKILLS.get(str(vals.get("Value"))), []
    effects = skill and parse_effects(at_level(skill["functions"], vals["Value2"]), _TARGETS, missing, holder, live_conditions=live)
    if not effects:
        return None
    skipped += [f"{kind} > {label}" for label in missing]
    return trigger, dict(card=card, on=on or (("faceCard",) if command else ()), versus=tuple(other),
                         once=kind.endswith("MainOnly"), sub_effects=tuple(effects))


def _extra_states(effect_type: E, buff: dict) -> tuple[str, ...]:
    """Known traits of a buff that its effect type does not already imply."""
    names = set(_names(buff.get("vals", ())))
    states = names & TRACKED_STATES - {BUFF_STATE}
    if effect_type in DEBUFFS:
        states.discard(DEBUFF_STATE)
    elif "vals" in buff and names.isdisjoint({DEBUFF_STATE, BUFF_STATE}):
        states.add(NEUTRAL)
    return tuple(sorted(states - type_traits(effect_type, states)))


def _parse_trait_change(buff: dict, vals: dict) -> tuple[E, dict] | None:
    """(effect type, Effect arguments) of a buff that changes traits of the unit or the field, or None if its condition
    is not modelled."""
    kind, script, conditions = _TRAIT_CHANGES[buff["type"]], dict(buff.get("script") or {}), {}
    if (needed := script.pop("INDIVIDUALITIE", None)) and needed["name"] in FIELD_TRAITS and not needed.get("negative"):
        conditions["while_field"] = (needed["name"],)
    elif needed:
        return None
    if not script.keys() <= _HARMLESS_SCRIPT or buff["ckSelfIndv"] or buff["ckOpIndv"]:
        return None
    ids = vals.get("FieldIndividuality") or vals.get("TargetList") or [vals.get("Value", 0)]
    grants = tuple(_TRAIT_NAMES.get(str(i), str(i)) for i in ids if i not in _NO_TRAIT) or tuple(
        n for n in _names(buff.get("vals", ())) if n not in (DEBUFF_STATE, BUFF_STATE))
    return kind, dict(grants=grants, stack_limit=vals.get("SameBuffLimitNum", 0), **conditions)


def _needs_sacrifice(buff: dict, vals: dict) -> bool:
    """Whether this is Chen Gong's rule: no NP without another unit in front that can be sacrificed."""
    who = (buff.get("script") or {}).get("TargetIndiv") or {}
    return vals.get("OnFieldCount") == -1 and _names(buff["ckSelfIndv"]) == ["chenGongNp"] and (
        who.get("name"), who.get("negative")) == ("cantBeSacrificed", True)


def _parse_counted_charge(function: dict) -> dict | None:
    """Effect arguments of an NP charge that is worth more for every buff or trait, None if those are not modelled."""
    names, by_trait = tuple(_names(function["traitVals"])), _COUNTED_CHARGES[function["funcType"]]
    # With "Value2" for a plain count of the unit's own buffs, the game does not look at it
    among = _COUNTED_UNITS.get(function["svals"][-1].get("Value2", 0) if by_trait else 0)
    known = all(n in COUNTERS | TRACKED_STATES or by_trait and _plain_traits([n]) for n in names)
    return dict(per_state=names, per_trait=by_trait, among=among) if names and known and among else None


def _parse_move(vals: dict) -> tuple[tuple[str, ...], tuple[T, ...]] | None:
    """(traits of the buffs that are taken over, from whom), None if either is not modelled."""
    source = vals["DependFunc"]
    names, among = tuple(_names(source["traitVals"])), _MOVED_FROM.get(source["funcTargetType"])
    sure = source["funcType"] == "subState" and vals["DependFuncVals"].keys() <= {"Rate", "HideMiss", "HideNoEffect"} and (
        vals["DependFuncVals"]["Rate"] >= 1000)
    return (names, among) if names and among and sure and (COUNTERS | TRACKED_STATES).issuperset(names) else None


def _parse_absorb(function: dict, vals: dict) -> tuple[tuple[E, float], dict] | None:
    """((effect type, factor on Value), Effect arguments) of a gain that is as big as what it takes from others."""
    source, loss = vals["DependFunc"], vals["DependFuncVals"]
    kind, among = _ABSORBED.get(source["funcType"]), _TARGETS.get(source["funcTargetType"])
    pays = "gainHpFromTargets" if source["funcType"] == "lossHpSafe" else "gainNpFromTargets"
    if not kind or not among or source["functvals"] or source["funcTargetType"] in _PICKS or (
            function["funcType"] != pays or loss.get("Rate", 0) < 1000):
        return None
    if kind[0] is E.CHARGE_ABSORB:  # "Value2": NP for each of the "Value" ticks
        return kind, dict(among=(among,), value=round(loss["Value2"] * kind[1], 6), times=loss["Value"])
    return kind, dict(among=(among,), value=round(loss["Value"] * kind[1], 6))


def _random_branches(all_vals: list[dict]) -> dict[int, tuple[float, float]]:
    """Effect.roll of every random branch ("ActSet"). Often only the first function of a branch lists its weight."""
    weights: dict[int, int] = {}
    for vals in all_vals:
        if branch := vals.get("ActSet"):
            weights[branch] = max(weights.get(branch, 0), vals.get("ActSetWeight", 0))
    if not (total := sum(weights.values())):
        return {}
    rolls, below = {}, 0
    for branch, weight in sorted(weights.items()):
        rolls[branch] = below / total, (below + weight) / total
        below += weight
    return rolls


def _whole_groups(function: dict) -> tuple[tuple[str, ...], ...] | None:
    """Effect.needs_any of a function whose targets have to have all traits of a group; None if a trait is not modelled."""
    groups = function.get("overWriteTvalsList") or ()
    if any(t.get("negative") for g in groups for t in g) or not all(_plain_traits(_names(g)) for g in groups):
        return None
    return tuple(tuple(_names(g)) for g in groups)


def _parse_removal(function: dict) -> tuple[E, tuple[str, ...], int | None] | None:
    """(effect type, traits of the removed buffs, most buffs removed), or None if it is after a state that is not modelled."""
    names, vals = _names(function["traitVals"]), function["svals"][-1]
    # "Value" above 0 counts from the oldest buff, which only servants' own counters use. Next to a known counter there can
    # be names of effects that are not modelled, so there is nothing to remove of those. Ordinary states follow other rules.
    if not COUNTERS.isdisjoint(names) and (DEBUFF_TRAITS | POSITIVE_TRAITS).isdisjoint(names) and not any(
            t.get("negative") for t in function["traitVals"]):
        first, last = vals.get("Value", 0), vals.get("Value2", 0)
        return (E.STATE_CLEAR, tuple(names), max(first, last) or None) if first > 0 or not last else None
    if not names or vals.get("Value", 0) > 0 or any(t.get("negative") for t in function["traitVals"]):
        return None
    limit = vals.get("Value2", 0) or None
    if names in ([DEBUFF_STATE], ["buffPositiveEffect"]):
        return E.DEBUFF_CLEAR if names == [DEBUFF_STATE] else E.BUFF_CLEAR, (), limit
    for kind, known in ((E.DEBUFF_CLEAR, DEBUFF_TRAITS), (E.BUFF_CLEAR, POSITIVE_TRAITS)):
        if known.issuperset(names):
            return kind, tuple(names), limit
    return None


def _most_stars(functions: list[dict], vals: dict) -> int | None:
    """The limit of an effect that only works below a number of stars (Hakuno's Sparks Route), if it is one.

    Atlas writes these as "if function n did not work", where function n is a text shown at that many stars.
    """
    position = -vals.get("TriggeredFuncPosition", 0)
    if not 0 < position <= len(functions) or functions[position - 1]["funcType"] != "displayBuffstring":
        return None
    stars = functions[position - 1]["svals"][-1].get("StarHigher")
    return stars - 1 if stars else None


def _applies(function: dict, caster: str) -> bool:
    """Functions for "player" / "enemy" only reach units of that side: the other side's copies in a skill are not a gap."""
    other = "enemy" if caster == "player" else "player"
    return function["funcTargetTeam"] != (caster if function["funcTargetType"].startswith("enemy") else other)


def _after(function: dict, vals: dict, i: int) -> tuple[int, str] | None:
    """(position from 1 of the function that function number `i` depends on, negative = on its failure; Effect.after_who),
    None without such a condition, or position 0 if it cannot be told."""
    found = [(vals[k], who) for k, who in _AFTER_VALS.items() if vals.get(k)]
    if vals.get("Rate", 0) < 0:  # "if the function right before this one worked on the same target"
        if function["funcType"] not in ("addState", "addStateShort") or any(f not in ((i, "any"), (i, "same")) for f in found):
            return 0, ""
        found = [(i, "same")]  # the stricter one of the two
    return None if not found else found[0] if len(found) == 1 else (0, "")


def _hp_range(texts: object) -> tuple[float, float] | None:
    """Lowest and highest share of the HP in "<750", "250<" or several of them joined by "/", both ends included as in
    the game. None if it is written in another way."""
    low, high = 0, 1000
    for text in texts.split("/") if isinstance(texts, str) else [texts]:
        if not isinstance(text, str) or not (m := re.fullmatch(r"([<>])=?(\d+)|(\d+)([<>])=?", text)):
            return None
        below, number = (m[1] == "<", int(m[2])) if m[1] else (m[4] == ">", int(m[3]))
        low, high = (low, min(high, number)) if below else (max(low, number), high)
    return low / 1000, high / 1000


def _scaling(vals: dict, factor: float) -> dict | None:
    """Effect arguments of a buff whose value follows the HP or the states of its carrier; None if it follows something else."""
    if "RatioHPLow" in vals or "RatioHPHigh" in vals:
        return dict(hp_scale=(
            round(vals.get("RatioHPHigh", 0) * factor, 6), round(vals.get("RatioHPLow", 0) * factor, 6),
            vals.get("RatioHPRangeLow", 0) / 1000, vals.get("RatioHPRangeHigh", 1000) / 1000))
    if not vals.get("Value") and "ParamAddSelfIndividuality" in vals:
        names = tuple(_TRAIT_NAMES.get(str(i), str(i)) for i in vals["ParamAddSelfIndividuality"])
        if not TRACKED_STATES.issuperset(names) or not vals.keys().isdisjoint({"ParamAddMaxCount", "ParamAddMaxValue"}):
            return None
        return dict(per_state=names, value=round(vals["ParamAddValue"] * factor, 6))
    return {}


def parse_effects(
    functions: list[dict], targets: dict[str, T], skipped: list[str], caster: str = "player", star_conditions: bool = False,
    live_conditions: bool = False,
) -> list[Effect]:
    """`star_conditions`: keep effects that need a number of critical stars. Only for skills the player uses, because
    the stars are gone once the cards are played.

    `live_conditions`: keep effects that the engine has to check against the battle: HP, buff states, the kind of attack,
    use rates, random and chosen branches or whether an earlier effect worked. All loaders ask for them; without it they are reported as skipped.
    """
    foe, passive = "enemy" if caster == "player" else "player", targets is _PASSIVE_TARGETS
    effects = []
    family_turns: dict[int, float] = {}
    all_vals = [f["svals"][0 if passive else -1] for f in functions]
    most_stars = [_most_stars(functions, vals) if star_conditions else None for vals in all_vals]
    after = [_after(f, vals, i) if _applies(f, caster) and stars is None else None
             for i, (f, vals, stars) in enumerate(zip(functions, all_vals, most_stars))]
    referred = {abs(a[0]) - 1 for a in after if a}
    # Passives do not run like skills, so they have no branches. Options that transform the user are not modelled at all:
    # the rest of such an option belongs to the new form.
    branches = _random_branches(all_vals) if live_conditions and not passive else {}
    options = {vals["ActSelectIndex"] for vals in all_vals if "ActSelectIndex" in vals} - {
        vals.get("ActSelectIndex") for f, vals in zip(functions, all_vals) if f["funcType"] == "transformServant"
    } if live_conditions and not passive else set()
    number: dict[int, int] = {}  # position of a function -> number of its effect, for `after_func`
    for i, (f, vals, max_stars) in enumerate(zip(functions, all_vals, most_stars)):
        target = targets.get(f["funcTargetType"])
        if not _applies(f, caster):
            continue
        label = " ".join([f["funcType"], *(b["type"] for b in f["buffs"])])
        found, card, extra, states, removes, limit, trigger = None, None, {}, (), (), None, {}
        kind = f["buffs"][0]["type"] if f["buffs"] else None
        # The function "fixCommandcard" only carries out the buff of the same name next to it
        cosmetic = f["funcType"] in _COSMETIC_FUNCTIONS or kind in _COSMETIC_BUFFS or f["funcType"] == "fixCommandcard"
        # Some are only there to test their targets for another function
        if cosmetic and (i not in referred or f["funcType"] != "displayBuffstring"):
            continue
        # The use rate of a trigger is its chance to run
        conditions = _CONDITION_VALS - {"UseRate"} if kind in _TRIGGERS or vals.get("UseRate") == 1000 else _CONDITION_VALS
        if kind in _NP_CHANGES:  # picking one of the NPs includes picking none
            conditions = conditions - {"ActSelectIndex"}
        if star_conditions:
            conditions = conditions - {"StarHigher"}
        roll, choice = (), None
        if kind not in _NP_CHANGES:
            if vals.get("ActSet") in branches:
                roll, conditions = branches[vals["ActSet"]], conditions - {"ActSet"}
            if vals.get("ActSelectIndex") in options:
                choice, conditions = vals["ActSelectIndex"], conditions - {"ActSelectIndex"}
        use_rate = 1.0
        if live_conditions and f["funcType"] in ("addState", "addStateShort") and _BUFFS.get(kind, (None,))[0] in _ROLLED:
            use_rate, conditions = vals.get("UseRate", 1000) / 1000, conditions - {"UseRate"}
        after_func, after_who = after[i] or (None, "any")
        if after_func is not None:
            earlier = number.get(abs(after_func) - 1, 0)
            after_func = -earlier if after_func < 0 else earlier
        needs_hp = _hp_range(vals["TriggeredTargetHpRateRange"]) if "TriggeredTargetHpRateRange" in vals else ()
        known = after_func != 0 and needs_hp is not None and not (passive and (after_func or needs_hp))
        needs, forbids = (tuple(_names([t for t in f["functvals"] if bool(t.get("negative")) is n])) for n in (False, True))
        state = any((n.startswith("buff") or n in _STATE_TRAITS) and n not in TRACKED_STATES
                    for n in needs + forbids)
        if (needs_any := _whole_groups(f)) is None or needs_any and not live_conditions:
            state = True
        sees_passives = bool(needs + forbids and vals.get("IncludePassiveIndividuality"))
        if "TargetIndiv" in vals:  # units that the function passes over when it looks for its target
            passed_over = _TRAIT_NAMES.get(str(-vals["TargetIndiv"])) if isinstance(vals["TargetIndiv"], int) else None
            state = state or passed_over not in TRACKED_STATES or f["funcTargetType"] not in _PICKS
            forbids, sees_passives = (*forbids, passed_over), True
        needs_field = tuple(_names(f["funcquestTvals"]))
        on_field = FIELD_TRAITS.issuperset(needs_field) and not any(t.get("negative") for t in f["funcquestTvals"])
        if target and not state and on_field and conditions.isdisjoint(vals) and known:
            if cosmetic:
                found = E.CHECK, 0
            elif kind in _TRIGGERS:
                holder = foe if target in (T.ONE_ENEMY, T.ALL_ENEMIES) else caster
                if parsed := _parse_trigger(f["buffs"][0], vals, holder, skipped, live_conditions):
                    found, trigger = (parsed[0], 0), parsed[1]
                    states = _extra_states(found[0], f["buffs"][0])
            elif kind in _NP_CHANGES:
                found = E.NP_CHANGE, 0
            elif kind == "donotNobleCondMismatch":
                if _needs_sacrifice(f["buffs"][0], vals):
                    found, states = (E.NP_NEEDS_ALLY, 0), _extra_states(E.NP_NEEDS_ALLY, f["buffs"][0])
            elif kind == "changeCommandCardType":
                found, card = (E.CARD_CHANGE, 0), _CARDS[str(vals["Value"])]
            elif kind in _TRAIT_CHANGES:
                if parsed := _parse_trait_change(f["buffs"][0], vals):
                    found, extra = (parsed[0], 0), parsed[1]
                    states = _extra_states(found[0], f["buffs"][0])
                    if not extra["grants"]:  # only shows an icon, or tests its targets
                        if i not in referred:
                            continue
                        found, extra, states = (E.CHECK, 0), {}, ()
            elif f["funcType"] in ("addState", "addStateShort"):
                found, card, extra = _parse_buff(f["buffs"][0]) or (None, None, {})
                states = _extra_states(found[0], f["buffs"][0]) if found else ()
                if found:
                    scaling = _scaling(vals, found[1])
                    found, extra = found if scaling is not None else None, extra | (scaling or {})
            elif f["funcType"] == "subState":
                if removal := _parse_removal(f):
                    found, removes, limit = (removal[0], 0), *removal[1:]
            elif f["funcType"] in _COUNTED_CHARGES:
                if counted := _parse_counted_charge(f):
                    found, extra = _FUNCTIONS["gainNp"], counted
                    sees_passives = bool(vals.get("GainNpTargetPassiveIndividuality"))
            elif f["funcType"] in ("gainNpFromTargets", "gainHpFromTargets"):
                if absorbed := _parse_absorb(f, vals):
                    found, extra = absorbed
                    limit = extra.pop("times", None)
            elif f["funcType"] == "extendBuffturn":
                removes = tuple(_TRAIT_NAMES.get(str(i), str(i)) for i in vals["TargetList"])
                found = (E.EXTEND_BUFFS, 1) if TRACKED_STATES.issuperset(removes) else None
            elif f["funcType"] == "moveState":
                if moved := _parse_move(vals):
                    found, removes, extra = (E.STATE_MOVE, 0), moved[0], dict(among=moved[1])
            else:
                found = _FUNCTIONS.get(f["funcType"])
        if not live_conditions and (
                after_func or needs_hp or not _LIVE_ARGS.isdisjoint(extra)
                or not TRACKED_STATES & {*needs, *forbids, *extra.get("while_has", ())} <= _NP_STATES):
            found = None
        if not found:
            if not cosmetic:
                skipped.append(label)
            continue
        value = extra.pop("value", None) or round(vals.get("Value", 0) * found[1], 6)
        if found[0] is E.HP_LOSS_LETHAL and not value:  # Medb (Saber)'s NP: takes 0 HP at every level
            continue
        times, turns = vals.get("Count", -1), vals.get("Turn", 0)
        if family := vals.get("AddLinkageTargetIndividualty"):  # these buffs end together, the unlimited ones too
            if vals.get("UnSubStateWhileLinkedToOthers"):
                turns = family_turns.get(family, turns)
            family_turns[family] = max(family_turns.get(family, turns), turns)
        if trigger:
            value = vals.get("UseRate", 0) / 1000
            if found[0] is E.TRIGGER_DELAYED and f["funcType"] == "addStateShort":
                turns -= 0.5  # goes off at the end of the caster's own turn
        effect = Effect(found[0], value, turns, target, abs(vals.get("Rate", 1000)) / 1000,
                        times if times > 0 else limit, card, **extra, needs=needs, forbids=forbids, states=states,
                        removes=removes, once=bool(vals.get("CheckDuplicate")) and target is not T.ONE_ENEMY,
                        min_stars=vals.get("StarHigher", 0), max_stars=max_stars, needs_field=needs_field,
                        sees_passives=sees_passives, needs_hp=needs_hp, after_func=after_func, after_who=after_who,
                        pick=_PICKS.get(f["funcTargetType"], ""), choice=choice, roll=roll, use_rate=use_rate,
                        needs_any=needs_any)
        number[i] = len(effects) + 1
        effects.append(replace(effect, **trigger) if trigger else effect)
    return effects


def at_level(functions: list[dict], level: int) -> list[dict]:
    """Functions reduced to the values of one NP or skill level. Lists cut down to one entry are the same at every level."""
    return [f | {"svals": [f["svals"][min(level, len(f["svals"])) - 1]]} for f in functions]


def merge_damage(functions: list[dict]) -> list[dict]:
    """NP functions with the damage that some NPs only add from Overcharge 2 on (Arash) as part of the main damage.

    Approximation: in the data it is a second attack, which would roll its own damage and could gain NP and stars again.
    """
    at = next((i for i, f in enumerate(functions) if f["funcType"] == "damageNp"), len(functions))
    more = [i for i, f in enumerate(functions) if i > at and (f["funcType"], f["funcTargetType"]) == (
        "damageNp", functions[at]["funcTargetType"])]
    if not more:
        return functions
    vals = functions[at]["svals"][0]
    total = vals["Value"] + sum(functions[i]["svals"][0]["Value"] for i in more if functions[i]["svals"][0].get("Rate", 1000) > 0)
    return [BLANK if i in more else f | {"svals": [vals | {"Value": total}]} if i == at else f for i, f in enumerate(functions)]


def _parse_np(data: dict, np_gain: float | None, level: int, overcharge: int, skipped: list[str]) -> NoblePhantasm:
    # Atlas keeps one list per Overcharge level ("svals", "svals2", ...) with one entry per NP level.
    key = f"svals{overcharge}" if overcharge > 1 else "svals"
    functions = merge_damage(at_level([f | {"svals": f.get(key, f["svals"])} for f in data["functions"]], level))
    at = next((i for i, f in enumerate(functions) if f["funcType"].startswith("damageNp")), None)
    damage = None if at is None else functions[at]
    return NoblePhantasm(
        data["name"], _CARDS[data["card"]],
        damage["svals"][0]["Value"] / 1000 if damage else 0.0,
        bool(damage) and damage["funcTargetType"] == "enemyAll",
        tuple(data["npDistribution"]) or (100,),
        effects=tuple(parse_effects(
            functions if at is None else [BLANK] * (at + 1) + functions[at + 1:], _TARGETS, skipped,
            live_conditions=True)),
        pre_effects=tuple(parse_effects(functions[:at or 0], _TARGETS, skipped, live_conditions=True)),
        ignore_def=bool(damage) and damage["funcType"] == "damageNpPierce",
        np_gain=np_gain, **parse_special(damage, skipped),
    )


def _parse_np_levels(data: dict, own_gain: float, np_level: int, skipped: list[str]) -> NoblePhantasm:
    """An NP with all its Overcharge levels. `own_gain`: the servant's np_gain."""
    gain = data["npGain"]["np"][min(np_level, len(data["npGain"]["np"])) - 1] / 100
    # Every level skips the same functions, so only the first one reports them
    first, *overcharged = (_parse_np(data, gain if gain != own_gain else None, np_level, n, skipped if n == 1 else [])
                           for n in range(1, 6))
    return replace(first, overcharged=tuple(overcharged)) if any(n != first for n in overcharged) else first


def _cooldown(cooldowns: list[int], level: int) -> int:
    """Cooldown at a skill level. A list cut down to level 10 is extended by the game's rule: 1 turn less at 6 and at 10."""
    if len(cooldowns) > 1:
        return cooldowns[min(level, len(cooldowns)) - 1]
    return cooldowns[0] + (level < 6) + (level < 10)


def _parse_skill(data: dict, level: int, skipped: list[str]) -> Skill:
    def needed(condition: str) -> int:
        values = (data.get("script") or {}).get(condition) or [0]
        return values[min(level, len(values)) - 1]

    return Skill(data["name"], _cooldown(data["coolDown"], level),
                 tuple(parse_effects(at_level(data["functions"], level), _TARGETS, skipped, star_conditions=True,
                                     live_conditions=True)),
                 min_np=needed("NP_HIGHER"), min_stars=needed("STAR_HIGHER"))


def _fill_np_change(skill: Skill, own: NoblePhantasm, variants: tuple[NoblePhantasm, ...], skipped: list[str]) -> Skill:
    """Choose the NP that an NP change takes when the player does not say: the first one of another card type, if any."""
    if not (changes := sum(e.effect_type is E.NP_CHANGE for e in skill.effects)):
        return skill
    if not variants:
        skipped += ["addStateShort tdTypeChange"] * changes
        return replace(skill, effects=tuple(  # later effects may refer to it by number
            replace(e, effect_type=E.CHECK) if e.effect_type is E.NP_CHANGE else e for e in skill.effects))
    default = next((n for n, v in enumerate(variants, 1) if v.card_type is not own.card_type), 0)
    return replace(skill, effects=tuple(
        replace(e, value=default) if e.effect_type is E.NP_CHANGE else e for e in skill.effects))


@lru_cache(maxsize=1)
def load_rankup_mats() -> dict[int, dict]:
    """The servants of data/servant_rankup_mats.json by collectionNo, {} without the file. Shared: do not change it."""
    try:
        text = _RANKUP_MATS_PATH.read_text("utf-8")
    except FileNotFoundError:
        return {}
    return {int(number): entry for number, entry in json.loads(text)["servants"].items()}


def get_growth_materials(collection_no: int) -> dict[str, dict]:
    """{"ascension": {"0".."3": cost}, "skill": {"1".."9": cost}}, a cost being {"qp", "items": [{"id", "name", "amount"}]}.

    Skill costs are for one skill, from the level in the key to the next. Both are empty for servants without any.
    """
    entry = load_rankup_mats().get(collection_no, {})
    return {"ascension": entry.get("ascension_materials", {}), "skill": entry.get("skill_materials", {})}


def get_rankup_slots(collection_no: int) -> dict:
    """{"skills": skill slots (1 to 3) that a quest strengthens, "np": whether one strengthens the NP}."""
    entry = load_rankup_mats().get(collection_no, {})
    return {"skills": sorted(int(n) for n in entry.get("un_strengthened_skills", {})),
            "np": bool(entry.get("un_strengthened_np"))}


def parse_servant(
    data: dict, skipped: list[str] | None = None, np_level: int = 1, skill_levels: Sequence[int] = (10, 10, 10),
    fou_atk: int = 0, fou_hp: int = 0, level_scale: float = 1.0, append2_level: int = 0, append5_level: int = 0,
    *, strengthened_skills: Sequence[bool] | None = None, strengthened_np: bool | None = None,
) -> Servant:
    """Build a Servant from one Atlas Academy "nice servant" object.

    Uses the highest-priority version of each skill and NP. Labels of functions the simulator does not
    model (transformations, counterattacks, ...) are appended to `skipped`.

    `level_scale` multiplies the stats of the natural max level: below 1 for a servant still being raised, up to
    1.25 for grails. Fous are added afterwards. Append skills are locked at level 0.

    `strengthened_skills` (one per slot) and `strengthened_np`: False takes the version from before any Rank Up Quest or
    Interlude, if there is one in data/servant_rankup_mats.json. True and None keep the one in `data`.
    """
    if not 1 <= np_level <= 5:
        raise ValueError(f"np_level must be 1 to 5, not {np_level}")
    skill_levels = tuple(skill_levels)
    if len(skill_levels) != 3 or any(lv not in range(1, 11) for lv in skill_levels):
        raise ValueError(f"skill_levels must be three levels from 1 to 10, not {skill_levels}")
    if fou_atk < 0 or fou_hp < 0:
        raise ValueError("fou_atk and fou_hp cannot be negative")
    if not 0 < level_scale <= 1.25:
        raise ValueError(f"level_scale must be above 0 and at most 1.25, not {level_scale}")
    if strengthened_skills is not None and len(strengthened_skills) != 3:
        raise ValueError(f"strengthened_skills must be three values, not {strengthened_skills}")
    skipped = [] if skipped is None else skipped
    skills: dict[int, dict] = {}
    for s in data["skills"]:
        if s["num"] not in skills or s["priority"] > skills[s["num"]]["priority"]:
            skills[s["num"]] = s
    np_data = max(data["noblePhantasms"], key=lambda n: n["priority"])
    variant_data = _NP_VARIANTS.get(str(data.get("collectionNo")), ())
    plain_slots = [n for n, done in enumerate(strengthened_skills or (), 1) if done is not None and not done]
    plain_np = strengthened_np is not None and not strengthened_np
    if plain_slots or plain_np:
        before = load_rankup_mats().get(data.get("collectionNo"), {})
        for num in plain_slots:
            if num in skills:
                skills[num] = before.get("un_strengthened_skills", {}).get(str(num), skills[num])
        if plain_np and before.get("un_strengthened_np"):
            np_data = before["un_strengthened_np"]
            variant_data = before.get("un_strengthened_np_variants", variant_data)
    gains = {k: v[min(np_level, len(v)) - 1] / 100 for k, v in np_data["npGain"].items()}
    np_gain = gains.get("arts", gains["np"])
    noble_phantasm = _parse_np_levels(np_data, np_gain, np_level, skipped)
    parsed_skills = tuple(
        _parse_skill(s, skill_levels[min(num, 3) - 1], skipped) for num, s in sorted(skills.items()))
    np_variants = ()
    if any(e.effect_type is E.NP_CHANGE for k in parsed_skills for e in k.effects):
        missing = []
        np_variants = tuple(_parse_np_levels(n, np_gain, np_level, missing)
                            for n in variant_data)
        skipped += [f"tdTypeChange > {label}" for label in missing]
        parsed_skills = tuple(_fill_np_change(k, noble_phantasm, np_variants, skipped) for k in parsed_skills)
    return Servant(
        name=data["name"], class_name=data["className"],
        max_hp=max(round(data["hpMax"] * level_scale), 1) + fou_hp, atk=round(data["atkMax"] * level_scale) + fou_atk,
        **parse_identity(data.get("attribute"), data.get("traits", [])),
        death_rate=data.get("instantDeathChance", 0) / 1000,
        deck=tuple(_CARDS[c] for c in data["cards"]),
        hits={card: tuple(data["hitsDistribution"][key]) for key, card in _CARDS.items()},
        np_gain=np_gain, np_gain_def=gains["defence"],
        card_np_gain={c: gains[k] for k, c in (("buster", CardType.BUSTER), ("quick", CardType.QUICK), ("extra", CardType.EXTRA))
                      if gains.get(k, np_gain) != np_gain},
        star_rate=data["starGen"] / 1000, star_weight=data["starAbsorb"],
        skills=parsed_skills,
        noble_phantasm=noble_phantasm, np_variants=np_variants, np_level=np_level, skill_levels=skill_levels,
        append2_level=check_append_level(append2_level), append5_level=check_append_level(append5_level),
        passives=tuple(e for p in data["classPassive"] for e in parse_effects(
            p["functions"], _PASSIVE_TARGETS, skipped, live_conditions=True)),
    )


def read_servant_data(path: str | Path) -> list[dict]:
    """The entries of a downloaded nice_servant.json that parse_servant can build, in the order of load_servants."""
    return [d for d in json.loads(Path(path).read_text(encoding="utf-8"))
            if d["className"] in CLASS_ATK_MOD and d["noblePhantasms"] and _CARDS.keys() <= d["hitsDistribution"].keys()]


def load_servants(path: str | Path, np_level: int = 1, **growth) -> list[Servant]:
    """Load a downloaded nice_servant.json, skipping classes and card layouts the simulator does not support.

    `growth`: skill_levels, fou_atk, fou_hp, level_scale and append levels of parse_servant, the same for everyone.
    """
    return [parse_servant(d, np_level=np_level, **growth) for d in read_servant_data(path)]


def _function(kind: str, target: str, values: Sequence[int | None], buff: str = "", states: Sequence[str] = (),
              turns: int = -1, about: dict | None = None) -> dict:
    """A function in the Atlas format from its "Value" at every level. `about`: conditions of its buff."""
    vals = {"Turn": turns, "Count": -1} if buff else {}
    return {"funcType": kind, "funcTargetType": target, "funcTargetTeam": "playerAndEnemy", "functvals": [],
            "funcquestTvals": [], "traitVals": [],
            "buffs": [{"type": buff, "ckSelfIndv": [], "ckOpIndv": [], "script": {},
                       "vals": [{"name": n} for n in (BUFF_STATE, *states)]} | (about or {})] if buff else [],
            "svals": [{"Rate": 1000} | vals | ({} if v is None else {"Value": v}) for v in values]}


# Mash as she is from Fuyuki until the Lostbelts: Atlas NA servant 800101 (the story's own entry for her, with the skills
# and stats of servant 800100), fetched 2026-12. The downloaded lists only have the last version of every skill.
# - Skills are the first versions. Skill 1 becomes "Honorable Wall of Snowflakes" during Camelot (quest 1000624).
# - Stats are those of 3 stars, which she has until her third ascension; the maximum is at Lv.70.
# - The NP is the one she gets at the end of Fuyuki (quest 1000008). Before that, it does nothing.
_MASH_BASE: dict = {
    "id": 800101, "collectionNo": 1, "name": "Mash Kyrielight (Part 1)", "className": "shielder", "rarity": 3,
    "attribute": "earth", "hpMax": 10302, "atkMax": 6791, "instantDeathChance": 245, "cards": ["3", "1", "1", "2", "2"],
    "hitsDistribution": {"1": [33, 67], "2": [100], "3": [25, 75], "4": [12, 25, 63]}, "starGen": 99, "starAbsorb": 99,
    "traits": [{"name": n} for n in (
        "genderFemale", "classShielder", "attributeEarth", "alignmentLawful", "alignmentGood", "threeStarServant", "servant",
        "humanoid", "weakToEnumaElish", "riding", "skyOrEarthServant", "hominidaeServant", "livingHuman", "hasCostume",
        "knightsOfTheRound", "canBeInBattle")] + [{"id": 800101, "name": "unknown"}],
    "skills": [
        {"num": 1, "priority": 1, "name": "Transient Wall of Snowflakes", "coolDown": [7] * 5 + [6] * 4 + [5], "functions": [
            _function("addState", "ptAll", (100, 105, 110, 115, 120, 125, 130, 135, 140, 150), "upDefence",
                      ("buffIncreaseDefence", "buffDefenceUp", "buffDefUp"), turns=3)]},
        {"num": 2, "priority": 1, "name": "Obscurant Wall of Chalk", "coolDown": [9] * 5 + [8] * 4 + [7], "functions": [
            _function("addState", "ptOne", (None,) * 10, "invincible",
                      ("buffEvadeAndInvincible", "buffInvincible", "buffIncreaseDefence"), turns=1),
            _function("gainNp", "ptOne", (1000, 1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 2000))]},
        {"num": 3, "priority": 1, "name": "Shield of Rousing Resolution", "coolDown": [8] * 5 + [7] * 4 + [6], "functions": [
            _function("addState", "self", (1000, 1200, 1400, 1600, 1800, 2000, 2200, 2400, 2600, 3000), "upHate",
                      ("buffTargetFocus",), turns=1),
            _function("addStateShort", "self", (2000, 2200, 2400, 2600, 2800, 3000, 3200, 3400, 3600, 4000), "upDropnp",
                      turns=1)]},
    ],
    "noblePhantasms": [{
        "priority": 101, "name": "Lord Chaldeas", "card": "1", "npDistribution": [100],
        "npGain": {k: [84] * 5 for k in ("buster", "arts", "quick", "extra", "np")} | {"defence": [300] * 5},
        "functions": [
            _function("addState", "ptAll", (300,) * 5, "upDefence", ("buffIncreaseDefence", "buffDefenceUp", "buffDefUp"),
                      turns=3) | {f"svals{oc}": [{"Rate": 1000, "Turn": 3, "Count": -1, "Value": 250 + 50 * oc}] * 5
                                  for oc in range(2, 6)},
            _function("addState", "ptAll", (100, 550, 775, 888, 1000), "subSelfdamage",
                      ("buffIncreaseDefence", "buffDamageCut", "buffDefenceUp"), turns=3)],
    }],
    "classPassive": [
        {"name": "Magic Resistance A", "functions": [
            _function("addState", "self", (200,), "upTolerance", about={"ckOpIndv": [{"name": DEBUFF_STATE}]})]},
        {"name": "Riding Skill C", "functions": [
            _function("addStateShort", "self", (60,), "upCommandall", ("buffIncreaseDamage", "quickBuff"),
                      about={"ckSelfIndv": [{"name": "cardQuick"}]})]},
    ],
}
# How a servant is at some point of the story, for load_preset. The servant's own preset or Atlas entry is the final form.
# They are not in SERVANT_POOL, because random parties are drawn from it and a servant should not be in there twice.
STORY_FORMS: dict[str, dict] = {"mash_base": _MASH_BASE}

_PRESETS: dict[str, dict] = json.loads(Path(__file__).with_name("data").joinpath("servants.json").read_text("utf-8"))


def load_preset(key: str, np_level: int = 1, **growth) -> Servant:
    """`key`: of SERVANT_POOL or STORY_FORMS. `growth`: skill_levels, fou_atk, fou_hp, level_scale, append2_level and
    append5_level of parse_servant."""
    return parse_servant(STORY_FORMS[key] if key in STORY_FORMS else _PRESETS[key], np_level=np_level, **growth)


SERVANT_POOL: dict[str, Servant] = {key: load_preset(key) for key in _PRESETS}
