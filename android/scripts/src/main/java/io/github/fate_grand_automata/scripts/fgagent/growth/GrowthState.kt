package io.github.fate_grand_automata.scripts.fgagent.growth

import kotlin.math.log10
import kotlin.math.max

/**
 * What Trismegistus can say. The order is that of its outputs, see [GrowthState.action].
 *
 * @param key its name in FGAgent
 */
enum class GrowthAction(val key: String) {
    Fight("FIGHT"),
    LevelUp("LEVEL_UP"),
    SkillUp("SKILL_UP"),
    FarmEmbers("FARM_EMBER"),
    FarmQp("FARM_QP"),
    FarmMaterials("FARM_MAT"),
}

/**
 * A servant that could be raised.
 *
 * @param servant the collection number
 * @param naturalLevel the highest level without grails
 * @param ascension how many of the four it has
 * @param advantage of its class over the boss, 1 = none
 * @param levelWin how much more often the party wins with it at [naturalLevel], and [levelStrength] = how much stronger it is
 * @param skillWin the same with all skills at level 10
 */
data class GrowthCandidate(
    val servant: Int,
    val isInParty: Boolean,
    val rarity: Int,
    val level: Int,
    val naturalLevel: Int,
    val ascension: Int,
    val skillLevel: Double,
    val np: Int,
    val advantage: Double,
    val levelWin: Double,
    val levelStrength: Double,
    val skillWin: Double,
    val canLevel: Boolean,
    val canAscend: Boolean,
    val canSkill: Boolean,
    val isSupport: Boolean,
) {
    internal val canRaiseLevel get() = (canLevel || canAscend) && level < naturalLevel
    internal val canRaiseSkill get() = canSkill && skillLevel < MAX_SKILL

    internal companion object {
        const val MAX_SKILL = 10
    }
}

/**
 * All that Trismegistus gets to see: `GrowthState` of `trismegistus.py` in FGAgent. [observation] and [mask] have to give the
 * same numbers as `encode_growth_state` there, because the model has only learned from those.
 *
 * @param candidates at most [SLOTS] of them count
 */
data class GrowthState(
    val win: Double,
    val strength: Double,
    val questHp: Int,
    val waves: Int,
    val breakBars: Int,
    val isBoss: Boolean,
    val qp: Int,
    val embers: Int,
    val ap: Int,
    val apples: Int,
    val servants: Int,
    val partyLevel: Double,
    val needsEmbers: Boolean,
    val needsQp: Boolean,
    val needsMaterials: Boolean,
    val losses: Int,
    val candidates: List<GrowthCandidate>,
) {
    private val slots = candidates.take(SLOTS)

    fun observation(): FloatArray {
        val out = FloatArray(OBS_SIZE)
        listOf(
            win,
            strength,
            log10(max(questHp, 1).toDouble()) / 7,
            waves / 3.0,
            breakBars / 5.0,
            isBoss.number,
            log10(max(qp, 1).toDouble()) / 9,
            embers / 200.0,
            ap / 140.0,
            apples / 20.0,
            servants / 30.0,
            partyLevel,
            slots.maxOfOrNull { it.levelWin } ?: 0.0,
            slots.maxOfOrNull { it.skillWin } ?: 0.0,
            slots.any { it.canRaiseLevel }.number,
            slots.any { it.canRaiseSkill }.number,
            needsEmbers.number,
            needsQp.number,
            needsMaterials.number,
            losses / 3.0,
        ).forEachIndexed { i, value -> out[i] = value.share }

        slots.forEachIndexed { slot, it ->
            listOf(
                1.0,
                it.isInParty.number,
                it.rarity / 5.0,
                it.level.toDouble() / max(it.naturalLevel, 1),
                it.level / 90.0,
                it.ascension / 4.0,
                it.skillLevel / 10,
                it.np / 5.0,
                it.advantage / 2,
                gain(it.levelWin),
                gain(it.levelStrength),
                gain(it.skillWin),
                it.canLevel.number,
                it.canAscend.number,
                it.canSkill.number,
                it.isSupport.number,
            ).forEachIndexed { i, value -> out[GLOBALS + slot * SLOT_SIZE + i] = value.share }
        }

        return out
    }

    /** Which actions are possible */
    fun mask(): BooleanArray {
        val out = BooleanArray(ACTIONS)
        slots.forEachIndexed { slot, it ->
            out[LEVEL_UP + slot] = it.canRaiseLevel
            out[SKILL_UP + slot] = it.canRaiseSkill
        }
        for (farm in FARM until ACTIONS) out[farm] = ap >= FARM_AP || apples > 0
        // After three losses something has to change first, if anything can
        out[0] = losses < MAX_LOSSES || out.none { it }

        return out
    }

    /** What the number of an action means, and whom it is about */
    fun action(number: Int): Pair<GrowthAction, GrowthCandidate?> = when (number) {
        0 -> GrowthAction.Fight to null
        in LEVEL_UP until SKILL_UP -> GrowthAction.LevelUp to slots[number - LEVEL_UP]
        in SKILL_UP until FARM -> GrowthAction.SkillUp to slots[number - SKILL_UP]
        FARM -> GrowthAction.FarmEmbers to null
        FARM + 1 -> GrowthAction.FarmQp to null
        FARM + 2 -> GrowthAction.FarmMaterials to null
        else -> throw IllegalArgumentException("There is no action $number")
    }

    companion object {
        const val SLOTS = 12
        const val OBS_SIZE = 212
        const val ACTIONS = 28

        private const val GLOBALS = 20
        private const val SLOT_SIZE = 16
        private const val LEVEL_UP = 1
        private const val SKILL_UP = LEVEL_UP + SLOTS
        private const val FARM = SKILL_UP + SLOTS
        private const val FARM_AP = 10
        private const val MAX_LOSSES = 3

        private val Boolean.number get() = if (this) 1.0 else 0.0
        private val Double.share get() = coerceIn(0.0, 1.0).toFloat()

        /** 0.5 = no change, and half more or less is the end of the scale */
        private fun gain(value: Double) = (value * 2).coerceIn(-1.0, 1.0) * .5 + .5
    }
}
