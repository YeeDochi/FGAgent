package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AllyState
import io.github.fate_grand_automata.scripts.ai.BattleUnit
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.EnemyState
import io.github.fate_grand_automata.scripts.ai.NoblePhantasmInfo
import io.github.fate_grand_automata.scripts.ai.isStanding
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlin.math.abs
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.sign

/**
 * A battle in the numbers that the model has learned from, which are those of `observe` in the engine Chaldeas. What nobody knows
 * is 0.
 */
class GdnEncoder(private val tables: GdnTables) {
    /** @param isFirstSkill whether no servant has used a skill in this turn yet */
    fun encode(state: AiBattleState, isFirstSkill: Boolean) = GdnInput().apply {
        putGlobal(state, isFirstSkill)

        for ((slot, ally) in state.front.take(FRONT).withIndex()) {
            if (ally != null && ally.isStanding()) {
                put(state, ally, at = slot, member = slot)
                npColor[slot] = ally.noblePhantasm.card.number
            }
        }
        for ((place, enemy) in state.enemies.take(ENEMIES).withIndex()) {
            if (enemy != null && enemy.isStanding()) put(state, enemy, at = FRONT + place)
        }
        for ((place, ally) in state.reserve.take(FRONT).withIndex()) {
            put(state, ally, at = FRONT + ENEMIES + place, member = FRONT + place)
        }
        for ((wave, enemies) in state.later.take(LATER_WAVES).withIndex()) {
            // Those of the reserve are not there yet when a wave begins, so the model has never seen them
            for ((place, enemy) in enemies.take(FRONT).withIndex()) {
                if (enemy != null) put(state, enemy, at = GdnInput.FIGHTERS + ENEMIES * wave + place)
            }
        }

        state.mysticCode?.let {
            tables.lookup.mysticCodes[tables.names.mysticCodes[it.name]]
        }?.toIntArray()?.copyInto(master)
        for ((place, held) in state.hand.take(GdnInput.HAND).withIndex()) {
            val holder = held.slot?.let { state.front.getOrNull(it) }
            owner[place] = held.slot ?: 0
            color[place] = held.card.number
            card[2 * place] = held.stars * CRIT_PER_STAR
            card[2 * place + 1] = (holder == null || !state.isStunned(holder)).toFloat()
        }
    }

    private fun GdnInput.putGlobal(state: AiBattleState, isFirstSkill: Boolean) {
        val cooldowns = List(GdnInput.SKILLS) { if (state.mysticCode == null) NONE else state.masterCooldowns[it] }
        val standing = state.enemies.count { it.isStanding() }

        listOf<Number>(
            state.wave,
            // Not [AiBattleState.waves], which counts a wave with many enemies more than once
            state.wave + state.later.size,
            state.waveTurn,
            state.turn,
            state.heldStars * STAR,
            UNKNOWN, // Which ally the player looks at
            state.target,
            state.reserve.size,
            max(state.enemiesLeft - standing, 0),
            if (isFirstSkill) 1 else 0,
            *cooldowns.map { if (it == NEVER) 0 else it }.toTypedArray(),
            *cooldowns.map { if (it == 0) 1 else 0 }.toTypedArray(),
            state.commandSpells,
            state.cardsLeft,
            *Array(GdnInput.SKILLS) { UNKNOWN }, // Levels of the Mystic Code
            *Array(ENDS) { UNKNOWN }, // How the battle ends if not everybody has to fall
        ).forEachIndexed { i, number -> global[i] = small(number.toDouble()) }
    }

    private fun GdnInput.put(state: AiBattleState, ally: AllyState, at: Int, member: Int) {
        val servant = ally.servant
        val rows = tables.lookup.servants[servant.id]
        val isStunned = state.isStunned(ally)
        val np = ally.noblePhantasm
        // One that isn't unlocked is as if it was not there
        val cooldowns = List(GdnInput.SKILLS) {
            ally.cooldowns.getOrElse(it) { NEVER }.let { n ->
                if (n ==
                    NEVER
                ) {
                    NONE
                } else {
                    n
                }
            }
        }
        val levels = cooldowns.mapIndexed { i, cooldown -> if (cooldown == NONE) 0 else ally.skillLevels[i] }
        val isSealed = isStunned || state.has(ally, BuffKind.SKILL_SEAL)

        putUnit(state, ally, at, servant.className, servant.attribute)
        who[member] = servant.collectionNo
        for (skill in 0 until GdnInput.SKILLS) {
            if (levels[skill] > 0) effects[at * GdnInput.EFFECTS + skill] = rows?.skill(skill, levels[skill]) ?: 0
        }
        effects[at * GdnInput.EFFECTS + GdnInput.SKILLS] = rows?.np(ally.npLevel) ?: 0
        putNumbers(
            at,
            ally.level,
            ally.hp,
            maxHp(state, ally),
            ally.atk,
            ally.np * NP,
            0, // Charge
            0,
            servant.rarity,
            (ally.np >= FULL_NP && !isStunned && !state.has(ally, BuffKind.NP_SEAL)).toFloat(),
            1, // Order Change
            (!isStunned).toFloat(),
            np.card.number,
            np.features(ally.npLevel)[IS_AOE],
            0, // Breaks
            *cooldowns.toTypedArray(),
            *cooldowns.map { (it == 0 && !isSealed).toFloat() }.toTypedArray(),
            *guards(ally),
            0, // Critical rate
            *levels.toTypedArray(),
            ally.npLevel,
        )
    }

    private fun GdnInput.put(state: AiBattleState, enemy: EnemyState, at: Int) {
        val isStunned = state.isStunned(enemy)
        val isFull = enemy.maxCharge > 0 && enemy.charge >= enemy.maxCharge
        // How many skills it has is only known for some. What they do and when they are ready is not.
        val cooldowns = List(GdnInput.SKILLS) { if (enemy.skillCount in 1..it) NONE else UNKNOWN }

        putUnit(state, enemy, at, enemy.className, enemy.attribute)
        putNumbers(
            at,
            enemy.level,
            enemy.hp,
            maxHp(state, enemy),
            enemy.atk,
            0, // NP
            enemy.charge,
            enemy.maxCharge,
            UNKNOWN, // Rarity
            (isFull && !isStunned && !state.has(enemy, BuffKind.NP_SEAL)).toFloat(),
            1, // As it is for all enemies there
            (!isStunned).toFloat(),
            UNKNOWN, // Card of the Noble Phantasm
            enemy.npAoe.toFloat(),
            enemy.breakBarsRemaining,
            *cooldowns.toTypedArray(),
            *Array(GdnInput.SKILLS) { UNKNOWN },
            *guards(enemy),
            enemy.critRate * PER_MILLE,
        )
    }

    private fun GdnInput.putUnit(
        state: AiBattleState,
        unit: BattleUnit,
        at: Int,
        className: String,
        attribute: String?,
    ) {
        exists[at] = true
        classes[at] = CLASSES[className] ?: 0
        attributes[at] = ATTRIBUTES[attribute] ?: 0
        if (at >= GdnInput.FIGHTERS) return

        val known = active(unit).asReversed().filter { tables.names.of(it) != null }
        for ((i, buff) in known.take(GdnInput.BUFFS).withIndex()) {
            val type = tables.names.of(buff) ?: continue
            val place = at * GdnInput.BUFFS + i
            // The model counts in halves of a turn, and has never seen how strong a buff of an enemy is
            val halves = (if (buff.turns < 0) NO_LIMIT else buff.turns) * 2 - if (type.short) 1 else 0
            val value = if (unit is EnemyState) 0.0 else state.worth(unit, buff) * type.per
            buffs[place] = type.type
            amounts[place * GdnInput.AMOUNTS] = small(value)
            amounts[place * GdnInput.AMOUNTS + 1] = small(halves)
            amounts[place * GdnInput.AMOUNTS + 2] = small((buff.times ?: NONE).toDouble())
            tables.names.marksOf(buff).take(GdnInput.MARKS)
                .forEachIndexed { n, mark -> marks[place * GdnInput.MARKS + n] = mark }
        }
    }

    /** @param after what follows the one that says that there is somebody. The rest stays 0. */
    private fun GdnInput.putNumbers(at: Int, vararg after: Number) {
        numbers[at * GdnInput.NUMBERS] = small(1.0)
        after.forEachIndexed { i, number -> numbers[at * GdnInput.NUMBERS + 1 + i] = small(number.toDouble()) }
    }

    /** Without passive skills and Craft Essences, which the engine doesn't show either */
    private fun active(unit: BattleUnit) = unit.buffs.filter { !it.isInnate }

    /** How many buffs there are of these kinds, and of all */
    private fun guards(unit: BattleUnit): Array<Int> {
        val active = active(unit)

        return arrayOf(
            active.count { it.kind == BuffKind.GUTS },
            active.count { it.kind == BuffKind.INVULN },
            active.count { it.kind == BuffKind.EVADE },
            active.size,
        )
    }

    private fun maxHp(state: AiBattleState, unit: BattleUnit) =
        max(unit.maxHp + state.total(unit, BuffKind.MAX_HP_UP).toInt(), unit.hp)

    companion object {
        private const val FRONT = 3
        private const val ENEMIES = 6
        private const val LATER_WAVES = 2

        /** Turn limit, turn to survive, enemies who have to fall, other ends */
        private const val ENDS = 4

        /** What the engine has for something that is not there or has no limit */
        private const val NONE = -1
        private const val NO_LIMIT = -1.0
        private const val UNKNOWN = 0

        /** The cooldown of what can't be used at all, see `BattleMemory` */
        private const val NEVER = 99

        private const val STAR = 1000
        private const val CRIT_PER_STAR = .1f
        private const val NP = 100
        private const val FULL_NP = 100
        private const val PER_MILLE = 1000

        /** In [NoblePhantasmInfo.features] */
        private const val IS_AOE = 0

        /** Atlas numbers */
        private val CLASSES = mapOf(
            "saber" to 1,
            "archer" to 2,
            "lancer" to 3,
            "rider" to 4,
            "caster" to 5,
            "assassin" to 6,
            "berserker" to 7,
            "shielder" to 8,
            "ruler" to 9,
            "alterEgo" to 10,
            "avenger" to 11,
            "moonCancer" to 23,
            "foreigner" to 25,
            "pretender" to 28,
            "beast" to 33,
        )
        private val ATTRIBUTES = mapOf("human" to 1, "sky" to 2, "earth" to 3, "star" to 4, "beast" to 5, "void" to 10)

        private val CardTypeEnum.number
            get() = when (this) {
                CardTypeEnum.Arts -> 1
                CardTypeEnum.Buster -> 2
                CardTypeEnum.Quick -> 3
                CardTypeEnum.Unknown -> 0
            }

        /** Numbers from 1 to millions, with their sign, into about -2 to 2 */
        internal fun small(x: Double) = (sign(x) * ln(1 + abs(x)) / 8).toFloat()

        private fun Boolean.toFloat() = if (this) 1f else 0f
    }
}
