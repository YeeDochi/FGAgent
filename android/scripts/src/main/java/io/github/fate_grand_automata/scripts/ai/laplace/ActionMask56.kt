package io.github.fate_grand_automata.scripts.ai.laplace

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.legalActions

/**
 * The numbers of the model's 56 actions, and which of them are legal. Same as `FGOSimEnv.action_masks` in FGAgent.
 *
 * - 0..26: servant skill (slot * 9 + skill * 3 + target ally)
 * - 27..35: master skill (skill * 3 + target ally)
 * - 36..44: Order Change (slot * 3 + position in the reserve)
 * - 45..47: pick an enemy as the target
 * - 48..52: command card
 * - 53..55: NP
 *
 * Skills that don't ask for an ally only use the action of the first one.
 *
 * Command Spells are not among them, so this model never uses one.
 */
object ActionMask56 {
    const val SIZE = 56
    const val SERVANT_SKILLS = 0
    const val MASTER_SKILLS = 27
    const val ORDER_CHANGES = 36
    const val TARGETS = 45
    const val CARDS = 48
    const val NPS = 53

    fun build(state: AiBattleState): BooleanArray {
        val mask = BooleanArray(SIZE)
        state.legalActions().filter(::knows).forEach { mask[it.index] = true }

        // The model always needs something to pick
        if (mask.none { it }) mask[CARDS] = true

        return mask
    }

    fun knows(action: AiAction) = action !is AiAction.CommandSpell

    fun decode(index: Int): AiAction = when (index) {
        in SERVANT_SKILLS until MASTER_SKILLS -> AiAction.ServantSkill(index / 9, index % 9 / 3, index % 3)
        in MASTER_SKILLS until ORDER_CHANGES -> (index - MASTER_SKILLS).let { AiAction.MasterSkill(it / 3, it % 3) }
        in ORDER_CHANGES until TARGETS -> (index - ORDER_CHANGES).let { AiAction.OrderChange(it / 3, it % 3) }
        in TARGETS until CARDS -> AiAction.SetTarget(index - TARGETS)
        in CARDS until NPS -> AiAction.CommandCard(index - CARDS)
        in NPS until SIZE -> AiAction.NoblePhantasm(index - NPS)
        else -> throw IllegalArgumentException("There is no action $index")
    }
}

/** Number of the action, see [ActionMask56] */
internal val AiAction.index
    get() = when (this) {
        is AiAction.ServantSkill -> ActionMask56.SERVANT_SKILLS + servantIdx * 9 + skillIdx * 3 + allyTargetIdx
        is AiAction.MasterSkill -> ActionMask56.MASTER_SKILLS + skillIdx * 3 + allyTargetIdx
        is AiAction.OrderChange -> ActionMask56.ORDER_CHANGES + frontIdx * 3 + backIdx
        is AiAction.CommandSpell -> throw IllegalArgumentException("There is no number for $this")
        is AiAction.SetTarget -> ActionMask56.TARGETS + enemyIdx
        is AiAction.CommandCard -> ActionMask56.CARDS + handIdx
        is AiAction.NoblePhantasm -> ActionMask56.NPS + servantIdx
    }
