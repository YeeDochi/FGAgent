package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.models.CommandCard

/**
 * Which of the model's 56 actions are legal. Same as `FGOSimEnv.action_masks` in FGAgent.
 *
 * - 0..26: servant skill (slot * 9 + skill * 3 + target ally)
 * - 27..35: master skill (skill * 3 + target ally)
 * - 36..44: Order Change (slot * 3 + position in the reserve)
 * - 45..47: pick an enemy as the target
 * - 48..52: command card
 * - 53..55: NP
 *
 * Skills that don't ask for an ally only use the action of the first one.
 */
object ActionMask56 {
    const val SIZE = 56
    const val SERVANT_SKILLS = 0
    const val MASTER_SKILLS = 27
    const val ORDER_CHANGES = 36
    const val TARGETS = 45
    const val CARDS = 48
    const val NPS = 53

    private val slots = 0..2
    private val skills = 0..2

    fun build(state: AiBattleState): BooleanArray {
        val mask = BooleanArray(SIZE)

        if (!state.isOver) {
            if (state.selected.isEmpty()) {
                allowSkills(mask, state)
                allowOrderChange(mask, state)
                allowTargets(mask, state)
            }
            allowCards(mask, state)
        }

        // The model always needs something to pick
        if (mask.none { it }) mask[CARDS] = true

        return mask
    }

    private fun allowSkills(mask: BooleanArray, state: AiBattleState) {
        val allies = slots.filter { state.front.getOrNull(it).isStanding() }

        fun allow(skill: SkillInfo, firstAction: Int) {
            val picks = if (skill.needsAlly) allies else listOf(0)
            picks.forEach { mask[firstAction + it] = true }
        }

        for (slot in allies) {
            val ally = state.front[slot] ?: continue
            if (state.isStunned(ally) || state.has(ally, BuffKind.SKILL_SEAL)) continue

            for ((i, skill) in ally.servant.skills.withIndex().take(skills.count())) {
                val level = ally.skillLevels[i]
                val isReady = ally.cooldowns[i] == 0 &&
                    ally.np >= skill.minNp(level) &&
                    state.heldStars >= skill.minStars(level)

                if (isReady) allow(skill, SERVANT_SKILLS + slot * 9 + i * 3)
            }
        }

        val mysticCode = state.mysticCode ?: return
        for ((i, skill) in mysticCode.skills.withIndex().take(skills.count())) {
            if (state.masterCooldowns[i] == 0 && i != mysticCode.orderChangeSkill) allow(skill, MASTER_SKILLS + i * 3)
        }
    }

    private fun allowOrderChange(mask: BooleanArray, state: AiBattleState) {
        if (!state.canOrderChange) return

        for (slot in slots.filter { state.front.getOrNull(it).isStanding() }) {
            for (reserve in slots.filter { it in state.reserve.indices }) {
                mask[ORDER_CHANGES + slot * 3 + reserve] = true
            }
        }
    }

    private fun allowTargets(mask: BooleanArray, state: AiBattleState) {
        if (state.targetSwitched) return

        for (enemy in slots) {
            mask[TARGETS + enemy] = enemy != state.target && state.enemies.getOrNull(enemy).isStanding()
        }
    }

    private fun allowCards(mask: BooleanArray, state: AiBattleState) {
        CommandCard.Face.list.forEachIndexed { i, card ->
            mask[CARDS + i] = i in state.hand.indices && card !in state.selected
        }
        CommandCard.NP.list.forEachIndexed { slot, np ->
            mask[NPS + slot] = np !in state.selected && canUseNp(state, slot)
        }
    }

    private fun canUseNp(state: AiBattleState, slot: Int): Boolean {
        val ally = state.front.getOrNull(slot) ?: return false

        return ally.isStanding() && ally.np >= 100 && !state.isStunned(ally) && !state.has(ally, BuffKind.NP_SEAL) &&
            (!state.has(ally, BuffKind.NP_NEEDS_ALLY) || hasSacrifice(state, slot))
    }

    private fun hasSacrifice(state: AiBattleState, user: Int) = state.front.withIndex().any { (slot, ally) ->
        slot != user && ally != null && ally.isStanding() && ally.countMarks(listOf(Buff.NOT_SACRIFICED)) == 0
    }
}
