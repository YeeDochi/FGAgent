"""Iconic main story boss fights, ready to play offline.

    spec = get_story_quest("lb6_cernunnos")
    engine.reset(party, spec.build_waves(), seed, field_traits=spec.field_traits)

HP, ATK, break bars, charge, NPs, skills, traits and the skills used on a break are those of the quest phase named above
each entry (Atlas Academy NA, /nice/NA/quest/{id}/{phase} and /nice/NA/ai/svt/{id}). Field traits are those of the phase
plus those of its battlefield background, as in Chaldea.

Different from the game, besides what quests.py lists:
- Skills used at the start of the fight, by the battlefield or on an HP threshold are left out; `gimmicks_summary` names
  the ones that matter after "Not simulated:".
- An enemy keeps the ATK of its first bar (only Ivan's rises, by 9% and 14%).
- The 30% special defence of Gawain and Arjuna is a DEF_UP, so it adds up with other DEF and ATK changes.
- Two passives are our own reading of what the boss is known for, with numbers that are not in the quest data: Gawain's
  sunlight (his 30% defence is always on there) and the size of Cernunnos' Layered Curse.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from .models import SHORT_BUFFS, Buff, CardType, Effect, EffectType as E, Enemy, Skill, TargetType as T

FOE, FOES, ALLY, ALLIES = T.ONE_ENEMY, T.ALL_ENEMIES, T.ONE_ALLY, T.ALL_ALLIES  # as the boss sees it: a foe is a servant
_NEUTRAL = ("neutral",)
_CONFUSION = ("buffConfusion", "buffMentalEffect", "buffNegativeEffect")
_SEAL_SELF = (Effect(E.SKILL_SEAL, 0, 1, probability=5),)  # what confusion does when it strikes


class _Random(Protocol):
    """random.Random and numpy's Generator both fit."""

    def random(self) -> float: ...


@dataclass(frozen=True)
class StoryQuestSpec:
    key: str
    title: str
    chapter: str
    waves: tuple[tuple[Enemy, ...], ...]  # templates, use build_waves() to get enemies to fight
    field_traits: tuple[str, ...]
    gimmicks_summary: str
    recommended_classes: tuple[str, ...]
    disable_order_change: bool = False  # the real quest takes Order Change away; callers have to respect it

    def build_waves(self) -> list[list[Enemy]]:
        """Fresh enemies for BattleEngine.reset; changing them does not touch the quest."""
        return [[replace(e, buffs=[replace(b) for b in e.buffs]) for e in wave] for wave in self.waves]


def _boss(
    name: str, class_name: str, max_hp: int, atk: int, attribute: str, charge_max: int, np_card: CardType, np_mult: float,
    traits: str, *, np_aoe: bool = True, crit_rate: float = 0.1, **kw,
) -> Enemy:
    """An enemy that can take all three actions of a turn, with `traits` separated by spaces."""
    return Enemy(
        name=name, class_name=class_name, max_hp=max_hp, atk=atk, attribute=attribute, charge_max=charge_max, np_card=np_card,
        np_mult=np_mult, np_aoe=np_aoe, traits=frozenset(traits.split()), crit_rate=crit_rate, max_actions=3,
        cards=(CardType.BUSTER, CardType.ARTS, CardType.QUICK), **kw)


def _on_break(*effects: Effect) -> tuple[Effect, ...]:
    """Effects of a skill used when a bar breaks.

    The game uses it as the enemy turn starts, the engine still within the player's turn. The half turn that passes in
    between is added here, or a stun of 1 turn would be over before it stops anyone. SHORT_BUFFS already allow for it.
    """
    return tuple(e if e.turns <= 0 or e.effect_type in SHORT_BUFFS else replace(e, turns=e.turns + 0.5) for e in effects)


# Cernunnos' Layered Curse. Every layer takes 10% off the damage. An attack that he survives tears one off, which curses the
# attacker. The game stacks up to 10; with half of that, 1 back per break and this curse the trained policy wins as often as
# without layers (17 and 14 of 300 battles). Layers are ordinary buffs, because passives cannot be removed, but NEUTRAL, so
# removing his buffs does not get rid of them.
_LAYER, _MAX_LAYERS = ("layeredCurse", "neutral"), 5
_NEW_LAYER = Effect(E.DEF_UP, 0.1, -1, states=_LAYER, stack_limit=_MAX_LAYERS)  # on a break
_LAYER_BURST = Effect(E.TRIGGER_ON_HIT, 0, -1, states=_NEUTRAL, sub_effects=(
    Effect(E.STATE_CLEAR, removes=_LAYER[:1], times=1),
    Effect(E.CURSE, 100, 3, FOE, after_func=1),
))

_SPECS = (
    # The Replica (4/5), quest 1000631 phase 2
    StoryQuestSpec(
        key="camelot_gawain",
        title="Gawain, Knight of the Sun",
        chapter="Part 1 Ch.6 - Camelot",
        waves=((
            _boss(
                "Gawain", "saber", 480_849, 9_850, "earth", 4, CardType.BUSTER, 5.0,
                "alignmentGood alignmentLawful brynhildsBeloved fourStarServant genderMale hasCostume hominidaeServant humanoid "
                "knightsOfTheRound riding saberClassServant servant skyOrEarthExceptPseudoAndDemiServant skyOrEarthServant "
                "standardClassServant weakToEnumaElish",
                def_np_mod=2.0,
                passives=(
                    # Numeral of the Saint: untouchable while the sun is up
                    Effect(E.DEF_UP, 0.3, -1, while_field=("fieldSunlight",)),
                    Effect(E.ATK_UP, 0.2, -1, while_field=("fieldSunlight",)),
                    Effect(E.DEBUFF_RESIST, 0.175, -1), Effect(E.QUICK_UP, 0.08, -1),
                ),
                np_effects=(Effect(E.SKILL_SEAL, 0, 1, FOES), Effect(E.BURN, 1000, 5, FOES)),
                skills=(
                    Skill("Numeral of the Saint EX", 5, (
                        Effect(E.ATK_UP, 0.2, 3),
                        Effect(E.BUSTER_UP, 0.3, 3, needs_field=("fieldSunlight",)),
                    )),
                    Skill("Charisma E", 5, (Effect(E.ATK_UP, 0.12, 3, ALLIES),)),
                    Skill("Belt of Bertilak EX", 6, (
                        Effect(E.CHARGE_DOWN, -1), Effect(E.CRIT_CHANCE_UP, 0.2, 2), Effect(E.GUTS, 2000, 1, times=1),
                    )),
                ),
            ),
        ),),
        field_traits=("fieldSunlight",),
        gimmicks_summary="Numeral of the Saint: while the field is sunlit he takes 30% less damage, has 20% more ATK and his "
                         "skill adds Buster power; taking the sunlight away ends all three. AoE Buster NP seals skills for 1 "
                         "turn and burns for 5; Belt of Bertilak gives Guts.",
        recommended_classes=("archer",),
    ),
    # The Replica (5/5), quest 1000632 phase 1
    StoryQuestSpec(
        key="camelot_lion_king",
        title="The Lion King, Goddess Rhongomyniad",
        chapter="Part 1 Ch.6 - Camelot",
        waves=((
            _boss(
                "Goddess Rhongomyniad", "lancer", 671_058, 10_465, "sky", 4, CardType.BUSTER, 5.0,
                "alignmentGood alignmentLawful arthur dragon fiveStarServant genderFemale hominidaeServant humanoid king "
                "knightsOfTheRound riding saberface servant servantsWithSkyAttribute skyOrEarthExceptPseudoAndDemiServant "
                "skyOrEarthServant standardClassServant weakToEnumaElish",
                passives=(Effect(E.DEBUFF_RESIST, 0.175, -1), Effect(E.QUICK_UP, 0.1, -1)),
                np_effects=(Effect(E.IGNORE_INVULN, 0, 1), Effect(E.CHARGE_DOWN, -1)),
                skills=(
                    Skill("Mana Burst A", 5, (Effect(E.BUSTER_UP, 0.5, 1),)),
                    Skill("Charisma B", 5, (Effect(E.ATK_UP, 0.18, 3, ALLIES),)),
                    Skill("Protection of World's End EX", 6, (Effect(E.CHARGE_DOWN, -1), Effect(E.DEBUFF_CLEAR))),
                ),
            ),
        ),),
        field_traits=(),
        gimmicks_summary="One long HP bar. AoE Buster NP refills 1 charge right after use, and Protection of World's End "
                         "charges once more while clearing debuffs, so NPs come faster than the gauge suggests.",
        recommended_classes=("saber",),
    ),
    # Absolute Demonic Front Mesopotamia (II), quest 1000721 phase 6.
    # Played as "shielder", which like "beastII" neither has nor gives any class advantage: checkpoints and the inputs of
    # deck_net, which has none for enemy-only classes, know this boss that way.
    StoryQuestSpec(
        key="babylonia_tiamat",
        title="Tiamat, Beast II",
        chapter="Part 1 Ch.7 - Babylonia",
        waves=((
            _boss(
                "Tiamat", "shielder", 704_822, 10_444, "beast", 4, CardType.ARTS, 5.0,
                "alignmentChaotic alignmentEvil classBeastII divine divineOrDemonOrUndead superGiant",
                passives=(Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffCharm",), states=_NEUTRAL),),
                np_effects=(Effect(E.BUFF_BLOCK, 0, -1, FOES, times=1),),
            ),
        ),),
        field_traits=("fieldAir",),
        gimmicks_summary="Beast II: no class is strong or weak against it, played as a Shielder. AoE Arts NP blocks the next "
                         "buff of everyone hit; immune to charm. Not simulated: Sea of Life (fills its charge below 80% HP), "
                         "Nega-Genesis (seals the NPs of Human and Star servants below 50% HP), Chaos Tide (4,000 damage a "
                         "turn, healed back by Merlin).",
        recommended_classes=("berserker", "ruler", "avenger"),  # no advantage to be had, but 10% more damage by class
    ),
    # The Lightning Tsar Reigns, quest 3000124 phase 2
    StoryQuestSpec(
        key="lb1_ivan",
        title="Ivan the Terrible, the Lightning Tsar",
        chapter="Lostbelt 1 - Anastasia",
        waves=((
            _boss(
                "Ivan the Terrible", "rider", 245_005, 11_000, "human", 5, CardType.ARTS, 5.0,
                "alignmentEvil alignmentLawful genderMale king notBasedOnServant superGiant wildbeast",
                crit_rate=0.15,
                break_bars=(309_229, 356_803),
                break_effects=(
                    _on_break(Effect(E.HEAL_DOWN, 0.5, 3, FOES), Effect(E.CHARGE_DOWN, -1)),
                    _on_break(Effect(E.CHARGE_DOWN, -1)),
                ),
                np_effects=(Effect(E.COOLDOWN_DOWN, -1, 0, FOES),),
                skills=(
                    Skill("Mental Schism A", 5, (Effect(E.CHARGE_DOWN, -1), Effect(E.DEBUFF_CLEAR))),
                    Skill("Innocent Monster (Foreign) A", 5, (Effect(E.CRIT_CHANCE_UP, 0.1, 3), Effect(E.BUSTER_UP, 0.4, 3))),
                    Skill("Emergency Prerogative A", 6, (
                        Effect(E.INVULN, 0, 1), Effect(E.ATK_DOWN, 0.2, 3, FOES), Effect(E.BUFF_CLEAR, 0, 0, FOES),
                    )),
                ),
            ),
        ),),
        field_traits=("fieldAir",),
        gimmicks_summary="Two breaks: the first halves healing for 3 turns, both add 1 charge. AoE Arts NP makes every "
                         "cooldown 1 turn longer; Emergency Prerogative strips the party's buffs. The Mystic Code is replaced "
                         "by three Golem skills. Not simulated: those Golem skills, less NP gain after the second break.",
        recommended_classes=("assassin",),
        disable_order_change=True,
    ),
    # Go, Beyond the Twilight, quest 3000218 phase 1
    StoryQuestSpec(
        key="lb2_skadi_valkyrie",
        title="Scáthach-Skadi and Ortlinde",
        chapter="Lostbelt 2 - Götterdämmerung",
        waves=((
            _boss(
                "Ortlinde", "lancer", 108_563, 11_520, "sky", 4, CardType.QUICK, 10.0,
                "alignmentGood alignmentLawful divine divineOrDemonOrUndead genderFemale humanoid",
                break_bars=(170_599,),
                break_effects=(_on_break(Effect(E.CRIT_CHANCE_UP, 0.3, -1, ALLIES, states=_NEUTRAL)),),
                passives=(Effect(E.DEBUFF_RESIST, 0.175, -1), Effect(E.DAMAGE_PLUS, 200, -1)),
                np_effects=(Effect(E.SURE_HIT, 0, 1), Effect(E.INSTANT_DEATH, 0, 0, FOES, 0.5, needs=("demonic",))),
                skills=(
                    Skill("Primordial Rune", 6, (Effect(E.QUICK_UP, 0.3, 3), Effect(E.NP_DMG_UP, 0.2, 3))),
                    Skill("Swan Mystic Code A", 6, (
                        Effect(E.EVADE, 0, 3, times=1), Effect(E.DEBUFF_IMMUNE, 0, 3, times=1),
                        Effect(E.DAMAGE_CUT, 1000, 3, times=3),
                    )),
                    Skill("Fate Weaver B", 7, (
                        Effect(E.CHARGE_DOWN, -1), Effect(E.HP_REGEN, 1000, 3), Effect(E.CRIT_CHANCE_UP, 0.1, 3),
                    )),
                ),
            ),
            _boss(
                "Scáthach-Skadi", "caster", 115_248, 10_753, "sky", 5, CardType.ARTS, 0.0,
                "alignmentChaotic alignmentGood divine divineOrDemonOrUndead genderFemale humanoid immuneToPigify king",
                np_aoe=False,  # her NP only supports
                break_bars=(129_654, 201_684),
                break_effects=(
                    _on_break(Effect(E.STUN, 0, 1, FOES)),
                    _on_break(Effect(E.CHARGE_DOWN, -10, 0, ALLIES)),
                ),
                passives=(
                    Effect(E.ARTS_UP, 0.12, -1), Effect(E.DEBUFF_CHANCE, 0.1, -1), Effect(E.DAMAGE_PLUS, 250, -1),
                    Effect(E.DEBUFF_RESIST, 0.25, -1),
                ),
                np_effects=(
                    Effect(E.CRIT_DMG_UP, 0.5, 5, ALLIES, times=3), Effect(E.EVADE, 0, 3, ALLIES, times=1),
                    Effect(E.DEATH_IMMUNE, 0, 3, ALLIES, times=1), Effect(E.DAMAGE_CUT, 500, 3, ALLIES),
                ),
                skills=(
                    Skill("Primordial Rune", 8, (
                        Effect(E.QUICK_UP, 0.5, 3, ALLY), Effect(E.CRIT_DMG_UP, 1.0, 3, ALLY, card=CardType.QUICK),
                    )),
                    Skill("Chilling Blizzard B", 8, (Effect(E.DEF_DOWN, 0.3, 3, FOES), Effect(E.STAR_DROP_DOWN, 0.3, 3, FOES))),
                    Skill("Allfather's Wisdom B+", 8, (Effect(E.CHARGE_DOWN, -1, 0, ALLY),)),
                ),
            ),
        ),),
        field_traits=("fieldSunlight",),
        gimmicks_summary="Two bosses at once. Breaking Skadi stuns the whole party for 1 turn, breaking her again fills every "
                         "enemy charge; breaking Ortlinde raises their crit chance for good. Ortlinde has a heavy AoE Quick "
                         "NP, Skadi's NP gives both evade and crit damage. Not simulated: Skadi starts with a full charge.",
        recommended_classes=("saber", "rider"),
    ),
    # The Crimson Beauty under the Moon, quest 3000320 phase 2
    StoryQuestSpec(
        key="lb3_qsh",
        title="Qin Shi Huang (Shi Huang Di)",
        chapter="Lostbelt 3 - SIN",
        waves=((
            _boss(
                "Qin Shi Huang", "ruler", 250_082, 12_000, "human", 4, CardType.ARTS, 0.0,
                "alignmentGood alignmentLawful genderUnknown human humanoid king",
                np_aoe=False,  # the NP only buffs himself
                break_bars=(270_658, 300_732),
                break_effects=(
                    _on_break(Effect(E.DEBUFF_IMMUNE, 0, 5, states=_NEUTRAL), Effect(E.CHARGE_DOWN, -10)),
                    _on_break(Effect(E.BUFF_CLEAR, 0, 0, FOES), Effect(E.CHARGE_DOWN, -10)),
                ),
                passives=(
                    Effect(E.DEBUFF_RESIST, 0.18, -1), Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffStun",), states=_NEUTRAL),
                ),
                np_effects=(
                    Effect(E.INVULN, 0, 1), Effect(E.TAUNT, 0, 1), Effect(E.ATK_UP, 1.0, 3), Effect(E.CRIT_DMG_UP, 1.0, 3),
                    Effect(E.CRIT_CHANCE_UP, 0.3, 3),
                ),
                skills=(
                    Skill("Scripts Should be Burned A", 6, (Effect(E.NP_LOSS, 20, 0, FOES), Effect(E.DEF_DOWN, 0.2, 3, FOES))),
                    Skill("Confucianism Should be Suppressed A", 6, (
                        Effect(E.STUN, 0, 1, FOES, 0.7), Effect(E.ATK_UP, 0.3, 3),
                    )),
                    Skill("Eternal Reign A", 6, (Effect(E.CHARGE_DOWN, -1), Effect(E.DEBUFF_CLEAR), Effect(E.HEAL, 3000))),
                ),
            ),
        ),),
        field_traits=("fieldSunlight", "fieldCity"),
        gimmicks_summary="Every break fills his 4-tick charge: the first adds 5 turns of debuff immunity, the second strips the "
                         "party's buffs. His NP deals no damage but makes him invincible for a turn and doubles his ATK and "
                         "crit damage for 3. Immune to stun. Poison blocks Master Skills for the first 5 turns. Not "
                         "simulated: that block, his 10,000 HP regeneration.",
        recommended_classes=("avenger", "berserker"),
        disable_order_change=True,
    ),
    # The Final Dark God, quest 3000420 phase 4
    StoryQuestSpec(
        key="lb4_arjuna_alter",
        title="God Arjuna and the Tree of Emptiness",
        chapter="Lostbelt 4 - Yugakshetra",
        waves=((
            _boss(
                "God Arjuna", "berserker", 315_483, 10_000, "sky", 5, CardType.BUSTER, 3.0,
                "alignmentEvil alignmentGood alignmentLawful divine divineOrDemonOrUndead genderMale humanoid immuneToPigify",
                break_bars=(325_169, 360_453),
                break_effects=(
                    _on_break(Effect(E.ATK_UP, 1.0, 5), Effect(E.CRIT_CHANCE_UP, 0.5, 5)),
                    _on_break(Effect(E.NP_DMG_UP, 1.0, 3), Effect(E.IGNORE_INVULN, 0, 3), Effect(E.CHARGE_DOWN, -10)),
                ),
                passives=(
                    Effect(E.DEF_UP, 0.3, -1), Effect(E.ATK_UP, 0.5, -1, states=_NEUTRAL),
                    Effect(E.DEBUFF_IMMUNE, 0, -1, states=_NEUTRAL),
                    Effect(E.BUSTER_UP, 0.12, -1), Effect(E.DAMAGE_PLUS, 250, -1),
                ),
                np_effects=(Effect(E.CARD_RES_DOWN, 0.2, 3, FOES, card=CardType.BUSTER),),
                skills=(
                    Skill("Anti-Evil (Unique) EX", 5, (
                        Effect(E.ATK_UP, 0.3, 3), Effect(E.POWER_UP, 0.5, 3, versus=("buffNegativeEffect",)),
                    )),
                    Skill("Clairvoyance (Transcendent) EX", 5, (Effect(E.CHARGE_DOWN, -1),)),
                    Skill("Soul's Light EX", 7, (Effect(E.GUTS, 2000, 3, times=1), Effect(E.HP_REGEN, 2000, 3))),
                ),
            ),
            _boss(
                "Tree of Emptiness Spiral", "berserker", 120_761, 10_000, "sky", 5, CardType.ARTS, 5.0,
                "notBasedOnServant superGiant threatToHumanity",
                passives=(
                    Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffStun",), states=_NEUTRAL),
                    Effect(E.DEF_UP, 0.5, -1, states=_NEUTRAL),
                ),
                np_effects=(Effect(E.DEF_DOWN, 0.3, 5, FOES),),
                skills=(
                    Skill("Eclipse", 0, (Effect(E.BUFF_CLEAR, 0, 0, FOE),)),
                    Skill("Prominence", 0, (Effect(E.ATK_UP, 0.3, 3, ALLY),)),
                ),
            ),
        ),),
        field_traits=(),
        gimmicks_summary="Arjuna is immune to debuffs, takes 30% less damage and has 50% more ATK. The first break doubles his "
                         "ATK for 5 turns, the second fills his charge with a stronger AoE Buster NP that ignores "
                         "invincibility. The tree fights along with an AoE NP of its own. Not simulated: the tree taking half "
                         "damage from NPs, the blessings of Shiva and Vishnu on the party.",
        recommended_classes=("saber", "archer", "lancer", "rider", "caster", "assassin"),
    ),
    # Thou Art the Harvest that Reaps the Stars (IV), quest 3000607 phase 2. In the quest, allied support fire at once
    # removes her 97% damage cut, 200,000 HP regeneration and endless Guts. They are left out: with them she cannot lose.
    StoryQuestSpec(
        key="lb5_demeter",
        title="Demeter",
        chapter="Lostbelt 5.2 - Olympus",
        waves=((
            _boss(
                "Demeter", "caster", 230_360, 9_000, "sky", 5, CardType.ARTS, 5.0,
                "alignmentBalanced alignmentLawful divine divineOrDemonOrUndead mechanical notBasedOnServant superGiant",
                break_bars=(270_540, 321_433),
                break_effects=(
                    _on_break(Effect(E.BUFF_CLEAR, 0, 0, FOES), Effect(E.BUFF_BLOCK, 0, 3, FOES, times=3)),
                    _on_break(
                        Effect(E.TRIGGER_TURN_END, 0.5, 3, probability=5, states=_CONFUSION, sub_effects=_SEAL_SELF),
                        Effect(E.HP_REGEN, 10_000, -1),
                        Effect(E.GUTS, 150_000, -1, times=1),
                    ),
                ),
                passives=(
                    Effect(E.DEBUFF_IMMUNE, 0, -1, states=_NEUTRAL),
                    Effect(E.POWER_UP, 0.15, -1, versus=("attributeStar",), states=_NEUTRAL),
                ),
                skills=(
                    Skill("Authority of the Great Land A++", 0, (Effect(E.DEF_UP, 0.5, 3), Effect(E.DAMAGE_CUT, 10_000, 1))),
                    Skill("Mother's Authority B", 0, (
                        Effect(E.DEBUFF_CLEAR), Effect(E.DEBUFF_IMMUNE, 0, 3, times=1), Effect(E.HEAL, 50_000),
                    )),
                    Skill("Grieving Mother EX", 0, (Effect(E.CHARGE_DOWN, -3), Effect(E.ATK_UP, 1.0, 3, times=1))),
                ),
            ),
        ),),
        field_traits=("fieldBurning", "fieldCity", "fieldAir"),
        gimmicks_summary="Outlasts slow teams: heals 50,000 at a time, cuts 10,000 off every hit for a turn and gains 3 charge "
                         "at once. The first break strips buffs and blocks the next 3, the second gives 10,000 HP a turn and "
                         "a 150,000 HP Guts. Immune to debuffs, AoE Arts NP. Not simulated: the max HP cut of that NP, the "
                         "support fire that lowers her DEF and healing.",
        recommended_classes=("rider",),
    ),
    # Thou Art the Ardor that Corrupts the Stars (V), quest 3000614 phase 2
    StoryQuestSpec(
        key="lb5_aphrodite",
        title="Aphrodite",
        chapter="Lostbelt 5.2 - Olympus",
        waves=((
            _boss(
                "Aphrodite", "assassin", 220_948, 10_000, "sky", 3, CardType.ARTS, 4.0,
                "alignmentEvil alignmentLawful divine divineOrDemonOrUndead mechanical notBasedOnServant superGiant",
                crit_rate=0.3,
                break_bars=(276_185, 344_169),
                break_effects=(
                    _on_break(Effect(E.SKILL_SEAL, 0, 1, FOES), Effect(E.NP_SEAL, 0, 1, FOES)),
                    _on_break(
                        Effect(E.ATK_UP, 0.3, 5), Effect(E.CRIT_CHANCE_UP, 0.3, 5), Effect(E.DEF_DOWN, 0.3, 5, probability=5),
                    ),
                ),
                passives=(Effect(E.POWER_UP, 0.18, -1, versus=("attributeStar",), states=_NEUTRAL),),
                np_effects=(
                    Effect(E.DEBUFF_RESIST, -1.0, 5, FOES, versus=("buffCharm",),
                           states=("buffMentalEffect", "buffNegativeEffect")),
                ),
                skills=(
                    Skill("Authority of Love A+", 0, (
                        Effect(E.TRIGGER_TURN_END, 0.5, 3, FOES, states=_CONFUSION, sub_effects=_SEAL_SELF),
                        Effect(E.DEBUFF_RESIST, -0.5, 3, FOES, states=("buffNegativeEffect",)),
                    )),
                    Skill("Authority of Beauty A++", 0, (
                        Effect(E.CHARM, 0, 1, FOE),
                        Effect(E.ATK_DOWN, 0.5, 3, FOE, 5, after_func=1, after_who="same"),
                        Effect(E.DEF_DOWN, 0.5, 3, FOE, 5, after_func=2, after_who="same"),
                        Effect(E.CRIT_DMG_DOWN, 0.5, 3, FOE, 5, after_func=3, after_who="same"),
                    )),
                ),
            ),
        ),),
        field_traits=("fieldCity", "fieldAir"),
        gimmicks_summary="AoE Arts NP every 3 ticks and 30% crit chance. Charms and confuses the party, and her NP makes charm "
                         "land more easily. The first break seals skills and NPs for 1 turn, the second trades her DEF for ATK "
                         "and crit chance. Not simulated: Soul Relaxation, the NP's extra damage states, the support of "
                         "Caligula and the Golden Huge Bear.",
        recommended_classes=("caster",),
    ),
    # A Prophecy, quest 3001007 phase 5. Its three signature moves follow a script in the game and are random skills here.
    StoryQuestSpec(
        key="lb6_barghest",
        title="Demonic Dog Barghest, Calamity of the Beast",
        chapter="Lostbelt 6 - Avalon le Fae",
        waves=((
            _boss(
                "Demonic Dog Barghest", "saber", 252_972, 10_000, "earth", 4, CardType.ARTS, 4.0,
                "demonic fae notBasedOnServant superGiant threatToHumanity wildbeast",
                break_bars=(307_181, 352_354),
                break_effects=(
                    _on_break(Effect(E.BUFF_CLEAR, 0, 0, FOES)),
                    _on_break(Effect(E.ATK_DOWN, 0.2, -1, FOES)),
                ),
                np_effects=(
                    Effect(E.ATK_UP, 0.3, 1),
                    Effect(E.MAX_HP_UP, -3000, 5, FOES, states=("buffMaxHpDown", "buffNegativeEffect")),
                    Effect(E.MAX_HP_UP, 10_000, 5),
                ),
                skills=(
                    Skill("Black Explosive Flame", 3, (
                        Effect(E.BURN, 1000, 5, FOES), Effect(E.BUFF_CLEAR, 0, 0, FOES, times=3),
                    )),
                    Skill("Magical Energy Absorb", 3, (
                        Effect(E.MAX_HP_UP, -3000, -1, FOES, states=("buffMaxHpDown", "buffNegativeEffect")),
                    )),
                    Skill("Black Lightning", 3, (Effect(E.STUN, 0, 1, FOE), Effect(E.CURSE, 1000, 5, FOE))),
                ),
            ),
        ),),
        field_traits=("fieldSunlight", "fieldBurning"),
        gimmicks_summary="Devours the party: Magical Energy Absorb and her AoE Arts NP cut max HP by 3,000 each. Flames burn and "
                         "strip 3 buffs, lightning stuns and curses. The first break strips all buffs, the second lowers ATK "
                         "by 20% for good. Only 2 own servants may join in the game. Not simulated: that limit, Magical "
                         "Energy Devourer at the start, NP drain.",
        recommended_classes=("archer",),
    ),
    # A Prophecy, quest 3001007 phase 8
    StoryQuestSpec(
        key="lb6_cernunnos",
        title="Enshrined Deity Cernunnos",
        chapter="Lostbelt 6 - Avalon le Fae",
        waves=((
            _boss(
                "Enshrined Deity Cernunnos", "berserker", 176_126, 9_000, "sky", 5, CardType.ARTS, 5.0,
                "demonic divine divineOrDemonOrUndead divineSpirit notBasedOnServant superGiant threatToHumanity",
                break_bars=(244_620, 342_468, 538_164),
                break_effects=(
                    _on_break(Effect(E.NP_SEAL, 0, 1, FOES), Effect(E.SKILL_SEAL, 0, 1, FOES), _NEW_LAYER),
                    _on_break(Effect(E.CRIT_CHANCE_UP, 0.2, -1), _NEW_LAYER),
                    # Also lowers the NP gauge gain of the party, which the engine cannot do
                    _on_break(_NEW_LAYER),
                ),
                buffs=[Buff(E.DEF_UP, 0.1, -1, states=_LAYER) for _ in range(_MAX_LAYERS)],
                passives=(
                    _LAYER_BURST,
                    Effect(E.DEBUFF_CHANCE, 0.3, -1, versus=("fae",)),
                    Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffStun", "buffCharm", "buffPetrify", "buffImmobilize"),
                           states=_NEUTRAL),
                ),
                np_effects=(Effect(E.CURSE, 500, 10, FOES), Effect(E.CURSE_AMP, 1.0, 3, FOES)),
                skills=(
                    Skill("Grimalkin A", 0, (
                        Effect(E.ATK_UP, 0.2, 3), Effect(E.INVULN, 0, 1), Effect(E.HP_LOSS, 1000, 0, FOES),
                    )),
                    Skill("Fae Vampirism A", 0, (Effect(E.NP_LOSS, 20, 0, FOE), Effect(E.CHARGE_DOWN, -1))),
                    Skill("Curse Consolidation", 0, (
                        Effect(E.CURSE, 200, 10, FOE), Effect(E.CURSE, 300, 10, FOE), Effect(E.CURSE, 300, 10, FOE),
                    )),
                ),
            ),
        ),),
        field_traits=("fieldSunlight",),
        gimmicks_summary="Three breaks, 1.3 million HP in all, each bar bigger than the last. AoE Arts NP and Curse Consolidation "
                         "stack curses, and the NP doubles their damage. The first break seals NPs and skills for 1 turn, the "
                         "second raises crit chance for good. Immune to stun and charm. Layered Curse: starts with 5 layers that "
                         "cut 10% damage each; every attack he survives tears one off and curses the attacker, and each "
                         "break adds 1 back. The game goes up to 10, so he is still easier here.",
        recommended_classes=("saber", "archer", "lancer", "rider", "caster", "assassin"),
    ),
    # A Midsummer Night's Dream, quest 3001008 phase 3
    StoryQuestSpec(
        key="lb6_oberon_vortigern",
        title="Oberon-Vortigern, the Abyssal Worm",
        chapter="Lostbelt 6 - Avalon le Fae",
        waves=((
            _boss(
                "Oberon-Vortigern", "pretender", 203_856, 10_300, "earth", 4, CardType.BUSTER, 3.0,
                "alignmentChaotic alignmentEvil dragon fae genderMale humanoid king riding servant "
                "skyOrEarthExceptPseudoAndDemiServant skyOrEarthServant threatToHumanity",
                crit_rate=0.3, star_mod=-0.1, np_special_mult=1.5, np_special_traits=("alignmentLawful",),
                break_bars=(302_496, 407_712),
                break_effects=(
                    _on_break(Effect(E.POWER_UP, 0.3, -1, versus=("buffNegativeEffect",)), Effect(E.NP_DMG_UP, 0.25, -1)),
                    _on_break(Effect(E.CHARGE_DOWN, -10), Effect(E.IGNORE_INVULN, 0, -1), Effect(E.IGNORE_DEF, 0, -1)),
                ),
                passives=(
                    Effect(E.DEBUFF_CHANCE, 0.1, -1, ALLIES, versus=("-classForeigner",)), Effect(E.DEBUFF_CHANCE, 0.11, -1),
                    Effect(E.ARTS_UP, 0.015, -1), Effect(E.QUICK_UP, 0.1, -1),
                    Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffMentalEffect",)),
                    Effect(E.DEBUFF_IMMUNE, 0, -1, versus=("buffCurse",)),
                ),
                np_effects=(
                    Effect(E.BUFF_CLEAR, 0, 0, FOES, removes=("buffIncreaseDamage",)),
                    Effect(E.STUN, 0, 1, FOES, states=("buffMentalEffect", "buffSleep")),
                    Effect(E.INVULN, 0, 1, FOES, 5),
                ),
                skills=(
                    Skill("Evening Shroud EX", 7, (Effect(E.NP_DMG_UP, 0.2, 3, ALLIES), Effect(E.CHARGE_DOWN, -1, 0, ALLIES))),
                    Skill("Morning Lark EX", 8, (
                        Effect(E.CHARGE_DOWN, -2, 0, ALLY),
                        Effect(E.TRIGGER_TURN_END, 0, -1, ALLY, 5, times=1, sub_effects=(Effect(E.CHARGE_DOWN, 1),)),
                        Effect(E.CRIT_CHANCE_UP, 0.2, 2),
                    )),
                ),
            ),
        ),),
        field_traits=("fieldAir", "fieldDarkness"),
        gimmicks_summary="AoE Buster NP hits Lawful servants 1.5 times as hard, removes damage buffs and puts the party to sleep "
                         "for a turn. The first break adds damage against debuffed servants and NP damage, the second fills "
                         "his charge and lets him ignore invincibility and DEF for good. Not simulated: Scales of Enchantment "
                         "(3 turns of sleep on one servant), the guest-only slots of Mash and Altria.",
        recommended_classes=("foreigner", "berserker"),
    ),
)

STORY_QUESTS: dict[str, StoryQuestSpec] = {spec.key: spec for spec in _SPECS}


def list_story_quests() -> list[StoryQuestSpec]:
    """All story quests in story order."""
    return list(STORY_QUESTS.values())


def get_story_quest(key: str) -> StoryQuestSpec:
    try:
        return STORY_QUESTS[key]
    except KeyError:
        raise KeyError(f"unknown story quest {key!r}, available: {', '.join(STORY_QUESTS)}") from None


def sample_story_quest(rng: _Random) -> StoryQuestSpec:
    """A random story quest, all equally likely. `rng` is a random.Random or a numpy Generator."""
    specs = list_story_quests()
    return specs[int(rng.random() * len(specs))]
