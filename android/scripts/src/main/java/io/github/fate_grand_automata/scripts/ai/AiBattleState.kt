package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlin.math.max

/**
 * One moment of a battle, with everything that [ObsBuilder338] and [ActionMask56] need.
 *
 * Nothing in here can be "unknown". Whoever fills it in has to decide what to assume for things that couldn't be read.
 */
data class AiBattleState(
    /** By screen slot, `null` for an empty one */
    val front: List<AllyState?>,
    /** Only those who are still alive, in the order in which they will enter */
    val reserve: List<AllyState>,
    /** By position in the wave. Defeated ones stay in the list with 0 HP */
    val enemies: List<EnemyState?>,
    /** Index in [enemies] */
    val target: Int,
    val hand: List<HandCard>,
    /** 1-based */
    val turn: Int,
    /** 1-based */
    val wave: Int,
    val waves: Int,
    val mysticCode: MysticCodeInfo?,
    val masterCooldowns: List<Int>,
    /** Atlas traits of the battlefield as it is now, e.g. "fieldSunlight" */
    val field: Set<String> = emptySet(),
    /** Cards that were already picked this turn, in order. As soon as there is one, only cards and NPs are legal. */
    val selected: List<CommandCard> = emptyList(),
    /** Whether a target was already picked this turn. The model may only do it once. */
    val targetSwitched: Boolean = false,
    /** Some story quests forbid Order Change */
    val orderChangeAllowed: Boolean = true,
    /**
     * Not the star counter of the screen! The simulator hands out the stars to [hand] before it asks for an action, so
     * the model has only ever seen 0 here, and reacts at random to anything else. Stars belong in [HandCard.stars].
     */
    val unassignedStars: Int = 0,
    val isOver: Boolean = false,
    /** Total HP (including break bars) of each upcoming wave after the current one, if known */
    val remainingWavesHp: List<Int> = emptyList(),
    /** Number of enemies in the next wave, if known */
    val nextWaveEnemyCount: Int = 0,
    /** Enemies of this wave who still stand, also those who aren't in view yet. 0 = not known */
    val enemiesLeft: Int = 0,
    /** 0 to 3, and 0 if it isn't known */
    val commandSpells: Int = 0,
    /** 1-based, since the wave has begun. 0 = not known */
    val waveTurn: Int = 0,
    /**
     * How many cards of the servants in front come before all of them are dealt anew, without the [hand]. 0 = none, or not known: only
     * who has seen the battle from the start can count them.
     */
    val cardsLeft: Int = 0,
    /**
     * The enemies of each wave that is still to come: the first three places are those in front, `null` for an empty one, and then
     * comes the reserve. Empty for a wave that nobody knows. Unlike [waves], this has as many as the game counts.
     */
    val later: List<List<EnemyState?>> = emptyList(),
) {
    /** Whether somebody can be swapped right now */
    val canOrderChange: Boolean
        get() {
            val skill = mysticCode?.orderChangeSkill ?: return false

            return !isOver && orderChangeAllowed && masterCooldowns[skill] == 0 &&
                reserve.isNotEmpty() && front.any { it.isStanding() }
        }

    /** Stars that skills can use up */
    val heldStars get() = hand.sumOf { it.stars }

    fun has(unit: BattleUnit, vararg kinds: BuffKind) = unit.buffs.any { it.kind in kinds && isActive(unit, it) }

    /** Sum of the buffs that are active, no matter which card, foe or attack they are for */
    fun totalOfAll(unit: BattleUnit, vararg kinds: BuffKind) = unit.buffs
        .filter { it.kind in kinds && isActive(unit, it) }
        .sumOf { worth(unit, it) }

    /**
     * Sum of the buffs that count right now. Those for some cards, foes or attacks only count if such a [card], [foe] or
     * [attack] is given.
     *
     * @param attack Atlas traits of it, e.g. "faceCard"
     */
    fun total(
        unit: BattleUnit,
        vararg kinds: BuffKind,
        card: CardTypeEnum? = null,
        foe: BattleUnit? = null,
        attack: Set<String> = emptySet(),
    ) = unit.buffs
        .filter { it.kind in kinds && it.fits(card, foe, attack) && isActive(unit, it) }
        .sumOf { worth(unit, it) }

    private fun Buff.fits(card: CardTypeEnum?, foe: BattleUnit?, attack: Set<String>) =
        (this.card == null || this.card == card?.atlasCode) &&
            (versus.isEmpty() || foe?.isKnownAs(versus, versusAll) == true) &&
            (on.isEmpty() || on.any { it in attack })

    fun isStunned(unit: BattleUnit) = has(unit, BuffKind.STUN, BuffKind.CHARM)

    private fun isActive(unit: BattleUnit, buff: Buff) =
        (buff.whileField.isEmpty() || buff.whileField.any { it in field }) &&
            (buff.whileHas.isEmpty() || unit.countMarks(buff.whileHas) > 0) &&
            (buff.whileHp.isEmpty() || hpShare(unit) in buff.whileHp[0]..buff.whileHp[1])

    /** What the value of a buff is right now, for those that depend on something */
    fun worth(unit: BattleUnit, buff: Buff): Double {
        val value = if (buff.perState.isEmpty()) buff.value else buff.value * unit.countMarks(buff.perState)
        if (buff.hpScale.isEmpty()) return value

        val (atHigh, atLow, low, high) = buff.hpScale
        val share = hpShare(unit)

        return if (share > high) value else value + atHigh + (atLow - atHigh) * (high - max(share, low)) / (high - low)
    }

    /** Conditions compare HP in steps of 0.1% */
    internal fun hpShare(unit: BattleUnit): Double {
        val maxHp = max(1, unit.maxHp + total(unit, BuffKind.MAX_HP_UP).toInt())

        return (unit.hp * 1000L / maxHp) / 1000.0
    }
}

interface BattleUnit {
    val hp: Int

    /** Without buffs to max HP. The model compares [hp] to this. */
    val maxHp: Int

    val buffs: List<Buff>

    /** Class and attribute as Atlas traits, e.g. "classSaber" and "attributeSky". The app doesn't know the others. */
    val traits: Set<String>

    /** Whether the unit has one of these Atlas traits, or all of them. What isn't known counts as not there. */
    fun isKnownAs(wanted: List<String>, all: Boolean = false): Boolean {
        fun has(trait: String) = trait in traits || countMarks(listOf(trait)) > 0

        return if (all) wanted.all(::has) else wanted.any(::has)
    }

    /** How many buffs the unit carries that have one of these [Buff.marks] */
    fun countMarks(marks: List<String>) = buffs.count { buff -> buff.marks.any { it in marks } }
}

fun BattleUnit?.isStanding() = this != null && hp > 0

private fun traitsOf(className: String, attribute: String?) = setOfNotNull(
    "class" + className.replaceFirstChar { it.uppercase() },
    attribute?.let { "attribute" + it.replaceFirstChar { first -> first.uppercase() } },
)

/** As in [Buff.card] */
private val CardTypeEnum.atlasCode
    get() = when (this) {
        CardTypeEnum.Buster -> "B"
        CardTypeEnum.Arts -> "A"
        CardTypeEnum.Quick -> "Q"
        CardTypeEnum.Unknown -> null
    }

data class AllyState(
    val servant: ServantInfo,
    override val hp: Int,
    /** In percent, 100 = one NP */
    val np: Double,
    /**
     * 0 = ready. Skills that aren't unlocked yet are never ready: the training used 99 for them. The turn that the fifth append skill
     * saves is already left out.
     */
    val cooldowns: List<Int>,
    /** Passives and Craft Essences are included, see [startingBuffs] */
    override val buffs: List<Buff>,
    val craftEssence: CraftEssenceInfo? = null,
    val npLevel: Int = 1,
    val skillLevels: List<Int> = listOf(10, 10, 10),
    /** Including Fous and the Craft Essence. By default those of the highest natural level. */
    override val maxHp: Int = servant.hp + (craftEssence?.hp ?: 0),
    val atk: Int = servant.atk + (craftEssence?.atk ?: 0),
    /** Index in [ServantInfo.nps]. Some skills change the NP. */
    val npInUse: Int = 0,
    /** 0 = not known, as for those in the reserve if the party screen wasn't seen before the battle */
    val level: Int = 0,
    /**
     * The battle screen shows no max HP. If the party screen wasn't seen either, [maxHp] is from the tables until it is sure that
     * somebody was seen with full HP.
     */
    val isMaxHpGuess: Boolean = false,
) : BattleUnit {
    init {
        require(minOf(cooldowns.size, skillLevels.size) >= servant.skills.size) {
            "$servant has ${servant.skills.size} skills, but there are $cooldowns cooldowns and $skillLevels levels"
        }
    }

    val noblePhantasm get() = servant.nps[npInUse]

    override val traits get() = traitsOf(servant.className, servant.attribute)
}

@Serializable
data class EnemyState(
    /** Atlas name, e.g. "moonCancer". Classes that aren't in the tables count as neutral. */
    @SerialName("class") val className: String,
    override val hp: Int,
    /** Of the current bar */
    @SerialName("max_hp") override val maxHp: Int,
    val charge: Int,
    @SerialName("max_charge") val maxCharge: Int,
    override val buffs: List<Buff> = emptyList(),
    val attribute: String? = null,
    val atk: Int = 0,
    @SerialName("break_bars") val breakBars: List<Int> = emptyList(),
    @SerialName("bars_broken") val barsBroken: Int = 0,
    @SerialName("np_aoe") val npAoe: Boolean = false,
    @SerialName("np_mult") val npMult: Double = 3.0,
    @SerialName("max_actions") val maxActions: Int = 1,
    @SerialName("crit_rate") val critRate: Double = 0.0,
    @SerialName("skill_count") val skillCount: Int = 0,
    /** 0 = not known */
    val level: Int = 0,
) : BattleUnit {
    override val traits get() = traitsOf(className, attribute)

    val breakBarsRemaining get() = max(0, breakBars.size - barsBroken)
}

@Serializable
data class HandCard(
    /** Index in [AiBattleState.front], `null` if it couldn't be told */
    val slot: Int?,
    val card: CardTypeEnum,
    /** 0 to 10, each is worth 10% critical chance */
    val stars: Int,
    /** Collection number of the command code on it, 0 = none, `null` if it couldn't be told */
    val code: Int? = null,
)

/** The kinds of buffs that the model's input or the legal actions depend on. Others don't have to be tracked. */
@Serializable
enum class BuffKind {
    ATK_UP,
    ATK_DOWN,
    NP_DMG_UP,
    NP_DMG_DOWN,
    NP_DMG_BOOST,
    DEF_UP,
    DEF_DOWN,
    BUSTER_UP,
    ARTS_UP,
    QUICK_UP,
    CRIT_DMG_UP,
    CRIT_DMG_DOWN,
    POWER_UP,
    CARD_RES_UP,
    CARD_RES_DOWN,
    DAMAGE_PLUS,
    DAMAGE_CUT,
    DAMAGE_TAKEN_PLUS,
    IGNORE_DEF,
    IGNORE_DAMAGE_CUT,
    OVERCHARGE_UP,
    HP_DRAIN,
    NP_REGEN,
    EVADE,
    INVULN,
    SPECIAL_INVULN,
    TAUNT,
    GUTS,
    STUN,
    CHARM,
    SKILL_SEAL,
    NP_SEAL,

    /** Only matters to buffs that depend on HP */
    MAX_HP_UP,

    /** The NP takes the life of an ally (Chen Gong) */
    NP_NEEDS_ALLY,

    /** Any other buff or debuff, see [Buff.type] */
    OTHER,
}

/** All conditions have to be met for the buff to count. Empty ones are none. */
@Serializable
data class Buff(
    val kind: BuffKind,
    /** 0.3 = 30% */
    val value: Double = 0.0,
    /** Turns that are left, -1 = no limit. Half of one passes with the turn of each side. */
    val turns: Double = -1.0,
    /** Remaining hits/uses, `null` = no limit */
    val times: Int? = null,
    /** What the tables call it, if [kind] is only [BuffKind.OTHER], e.g. "NP_GAIN_UP" */
    val type: String = "",
    /** From a passive skill or a Craft Essence, so it was there when the battle began */
    @SerialName("is_innate") val isInnate: Boolean = false,
    /** Whether this buff carries triggered sub-effects */
    @SerialName("has_sub_effects") val hasSubEffects: Boolean = false,
    /** The battlefield has one of these traits */
    @SerialName("while_field") val whileField: List<String> = emptyList(),
    /** The unit carries a buff with one of these [marks] */
    @SerialName("while_has") val whileHas: List<String> = emptyList(),
    /** The unit's share of HP is between these two */
    @SerialName("while_hp") val whileHp: List<Double> = emptyList(),
    /** Added to [value] by the share of HP: (at the top of the range, at the bottom, bottom, top) */
    @SerialName("hp_scale") val hpScale: List<Double> = emptyList(),
    /** [value] counts once for every buff that the unit carries with one of these [marks] */
    @SerialName("per_state") val perState: List<String> = emptyList(),
    /** Atlas traits. Only counts against a foe with one of them, e.g. "dragon" */
    val versus: List<String> = emptyList(),
    /** The foe needs all of [versus] */
    @SerialName("versus_all") val versusAll: Boolean = false,
    /** Only for cards of this type: "B", "A", "Q" or "EX" */
    val card: String? = null,
    /** Only for attacks with one of these traits, e.g. "faceCard" */
    val on: List<String> = emptyList(),
    /**
     * Atlas traits of this buff, e.g. "buffNegativeEffect" for every debuff. Only those that [whileHas], [perState]
     * or [versus] of some buff ask for, and [NOT_SACRIFICED], are of any use.
     */
    val marks: List<String> = emptyList(),
) {
    val name get() = type.ifEmpty { kind.name }

    companion object {
        /** On an ally whose life can't be used for the NP of [BuffKind.NP_NEEDS_ALLY] */
        const val NOT_SACRIFICED = "cantBeSacrificed"
    }
}
