package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlin.math.max
import kotlin.math.min

/**
 * Turns a battle into the 338 numbers that the model was trained on. Same as `FGOSimEnv._get_obs` in FGAgent:
 *
 * | Block | Size |
 * |---|---|
 * | Turn, wave, chosen cards | 10 |
 * | Servants in front | 3 * 62: state 12, NP 5, skills 3 * (cooldown + 14) |
 * | Servants in reserve | 3 * 10 |
 * | Master skills | 3 * (cooldown + 14) |
 * | Enemies | 3 * 9 |
 * | Command cards | 5 * 8 |
 *
 * Whatever isn't there is all zeros.
 */
class ObsBuilder338(private val tables: ServantTables) {
    fun build(state: AiBattleState): FloatArray {
        val obs = FloatArray(SIZE)
        // Without a target, the class advantage is that of a neutral class
        val targetClass = state.enemies.getOrNull(state.target)?.className ?: NEUTRAL_CLASS
        val firstClass = state.front.firstOrNull()?.takeIf { it.isStanding() }?.servant?.className ?: NEUTRAL_CLASS

        global(Block(obs, 0), state)

        for (i in 0 until FRONT) {
            val ally = state.front.getOrNull(i)?.takeIf { it.isStanding() } ?: continue
            front(Block(obs, FRONT_START + i * FRONT_SIZE), state, ally, targetClass)
        }
        for (i in 0 until RESERVE) {
            val ally = state.reserve.getOrNull(i)?.takeIf { it.isStanding() } ?: continue
            reserve(Block(obs, RESERVE_START + i * RESERVE_SIZE), state, ally, targetClass)
        }
        state.mysticCode?.skills?.take(SKILLS)?.forEachIndexed { i, skill ->
            skill(Block(obs, MASTER_START + i * SKILL_SIZE), skill, MAX_LEVEL, state.masterCooldowns[i], state.field)
        }
        for (i in 0 until ENEMIES) {
            val enemy = state.enemies.getOrNull(i)?.takeIf { it.isStanding() } ?: continue
            enemy(Block(obs, ENEMY_START + i * ENEMY_SIZE), state, enemy, isTarget = i == state.target, firstClass)
        }
        state.hand.take(CARDS).forEachIndexed { i, card ->
            card(Block(obs, HAND_START + i * CARD_SIZE), card, isSelected = CommandCard.Face.list[i] in state.selected)
        }

        return obs
    }

    private fun global(out: Block, state: AiBattleState) {
        out[0] = state.wave / tables.maxWaves.toDouble()
        out[1] = state.waves / tables.maxWaves.toDouble()
        out[2] = max(0, state.waves - state.wave) / tables.maxWaves.toDouble()
        out[3] = min(state.turn, tables.maxTurns) / tables.maxTurns.toDouble()
        out.share(4, state.unassignedStars / 50.0)
        out[5] = state.selected.size / 3.0
        when (val first = state.selected.firstOrNull()) {
            is CommandCard.Face -> out.cardType(6, state.hand[CommandCard.Face.list.indexOf(first)].card)
            is CommandCard.NP -> out.cardType(6, state.front[CommandCard.NP.list.indexOf(first)]!!.noblePhantasm.card)
            null -> {}
        }
        out[9] = state.canOrderChange
    }

    private fun front(out: Block, state: AiBattleState, ally: AllyState, targetClass: String) {
        out[0] = true
        out.share(1, ally.hp / max(1, ally.maxHp).toDouble())
        out.share(2, ally.atk / 15000.0)
        out.share(3, ally.np / 100)
        out[4] = ally.np >= 100
        out.share(5, tables.classAdvantage(ally.servant.className, targetClass) / 2)
        out.share(6, state.total(ally, BuffKind.ATK_UP, BuffKind.NP_DMG_UP) / 1.5)
        out.share(7, state.total(ally, BuffKind.DEF_UP))
        out.share(8, state.total(ally, BuffKind.BUSTER_UP, BuffKind.ARTS_UP, BuffKind.QUICK_UP) / 1.5)
        out[9] = state.has(ally, BuffKind.EVADE, BuffKind.INVULN, BuffKind.SPECIAL_INVULN)
        out[10] = state.has(ally, BuffKind.TAUNT, BuffKind.GUTS)
        out[11] = state.isStunned(ally) || state.has(ally, BuffKind.SKILL_SEAL, BuffKind.NP_SEAL)
        out.copy(STATE_SIZE, ally.noblePhantasm.features(ally.npLevel))

        ally.servant.skills.take(SKILLS).forEachIndexed { i, skill ->
            val start = STATE_SIZE + NoblePhantasmInfo.FEATURES + i * SKILL_SIZE
            skill(out.from(start), skill, ally.skillLevels[i], ally.cooldowns[i], state.field)
        }
    }

    private fun skill(out: Block, skill: SkillInfo, level: Int, cooldown: Int, field: Set<String>) {
        out.share(0, cooldown / max(1, skill.cooldown(level)).toDouble())
        out.copy(1, skill.features(level, field))
    }

    private fun reserve(out: Block, state: AiBattleState, ally: AllyState, targetClass: String) {
        out[0] = true
        out.share(1, ally.hp / max(1, ally.maxHp).toDouble())
        out.share(2, ally.atk / 15000.0)
        out.share(3, ally.np / 100)
        out.share(4, tables.classAdvantage(ally.servant.className, targetClass) / 2)
        // AoE, single target or support
        out.copy(5, ally.noblePhantasm.features(ally.npLevel).copyOf(3))

        // What the servant could do right after an Order Change. Added up as Float, like in Python.
        var np = 0f
        var help = 0f
        ally.servant.skills.forEachIndexed { i, skill ->
            if (ally.cooldowns[i] == 0) {
                val features = skill.features(ally.skillLevels[i], state.field)
                np += features[4]
                help += features[0] + features[1] + features[2] + features[6]
            }
        }
        out.copy(8, floatArrayOf(np.coerceAtMost(1f), (help / 3).coerceAtMost(1f)))
    }

    private fun enemy(out: Block, state: AiBattleState, enemy: EnemyState, isTarget: Boolean, firstClass: String) {
        out[0] = true
        out.share(1, enemy.hp / max(1, enemy.maxHp).toDouble())
        out.share(2, enemy.hp / 250000.0)
        out.share(3, enemy.charge / max(1, enemy.maxCharge).toDouble())
        out[4] = enemy.charge >= enemy.maxCharge
        out[5] = isTarget
        out[6] = state.isStunned(enemy)
        out.share(7, state.total(enemy, BuffKind.DEF_DOWN))
        out.share(8, tables.classAdvantage(firstClass, enemy.className) / 2)
    }

    private fun card(out: Block, card: HandCard, isSelected: Boolean) {
        if (card.slot in 0 until FRONT) out[card.slot!!] = true
        out.cardType(3, card.card)
        out.share(6, card.stars / 10.0)
        out[7] = isSelected
    }

    /** Part of the input. Everything is calculated as Double and only then stored as Float, like in Python. */
    private class Block(private val obs: FloatArray, private val start: Int) {
        fun from(offset: Int) = Block(obs, start + offset)

        operator fun set(i: Int, value: Double) {
            obs[start + i] = value.toFloat()
        }

        operator fun set(i: Int, value: Boolean) = set(i, if (value) 1.0 else 0.0)

        /** Cuts off everything outside of 0 to 1 */
        fun share(i: Int, value: Double) = set(i, value.coerceIn(0.0, 1.0))

        fun copy(i: Int, values: FloatArray) = values.copyInto(obs, start + i)

        fun cardType(i: Int, card: CardTypeEnum) = when (card) {
            CardTypeEnum.Buster -> set(i, true)
            CardTypeEnum.Arts -> set(i + 1, true)
            CardTypeEnum.Quick -> set(i + 2, true)
            CardTypeEnum.Unknown -> {}
        }
    }

    companion object {
        private const val FRONT = 3
        private const val RESERVE = 3
        private const val SKILLS = 3
        private const val ENEMIES = 3
        private const val CARDS = 5
        private const val MAX_LEVEL = 10
        private const val NEUTRAL_CLASS = "shielder"

        private const val GLOBAL_SIZE = 10
        private const val STATE_SIZE = 12
        private const val SKILL_SIZE = 1 + SkillInfo.FEATURES
        private const val FRONT_SIZE = STATE_SIZE + NoblePhantasmInfo.FEATURES + SKILLS * SKILL_SIZE
        private const val RESERVE_SIZE = 10
        private const val ENEMY_SIZE = 9
        private const val CARD_SIZE = 8

        private const val FRONT_START = GLOBAL_SIZE
        private const val RESERVE_START = FRONT_START + FRONT * FRONT_SIZE
        private const val MASTER_START = RESERVE_START + RESERVE * RESERVE_SIZE
        private const val ENEMY_START = MASTER_START + SKILLS * SKILL_SIZE
        private const val HAND_START = ENEMY_START + ENEMIES * ENEMY_SIZE

        const val SIZE = HAND_START + CARDS * CARD_SIZE
    }
}
