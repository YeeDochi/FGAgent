package io.github.fate_grand_automata.scripts.ai

/** One of the model's 56 actions, see [ActionMask56] for their order. All positions are 0-based. */
sealed class AiAction {
    /** Number of the action */
    abstract val index: Int

    /** @param allyTargetIdx only means something if the skill asks for an ally, see [AiDecision.asksForAlly] */
    data class ServantSkill(val servantIdx: Int, val skillIdx: Int, val allyTargetIdx: Int) : AiAction() {
        override val index get() = ActionMask56.SERVANT_SKILLS + servantIdx * 9 + skillIdx * 3 + allyTargetIdx
    }

    /** @param allyTargetIdx only means something if the skill asks for an ally, see [AiDecision.asksForAlly] */
    data class MasterSkill(val skillIdx: Int, val allyTargetIdx: Int) : AiAction() {
        override val index get() = ActionMask56.MASTER_SKILLS + skillIdx * 3 + allyTargetIdx
    }

    /** @param backIdx index in [AiBattleState.reserve], which leaves out those who have fallen */
    data class OrderChange(val frontIdx: Int, val backIdx: Int) : AiAction() {
        override val index get() = ActionMask56.ORDER_CHANGES + frontIdx * 3 + backIdx
    }

    data class SetTarget(val enemyIdx: Int) : AiAction() {
        override val index get() = ActionMask56.TARGETS + enemyIdx
    }

    data class CommandCard(val handIdx: Int) : AiAction() {
        override val index get() = ActionMask56.CARDS + handIdx
    }

    data class NoblePhantasm(val servantIdx: Int) : AiAction() {
        override val index get() = ActionMask56.NPS + servantIdx
    }

    companion object {
        fun decode(index: Int): AiAction = when (index) {
            in ActionMask56.SERVANT_SKILLS until ActionMask56.MASTER_SKILLS ->
                ServantSkill(index / 9, index % 9 / 3, index % 3)

            in ActionMask56.MASTER_SKILLS until ActionMask56.ORDER_CHANGES ->
                (index - ActionMask56.MASTER_SKILLS).let { MasterSkill(it / 3, it % 3) }

            in ActionMask56.ORDER_CHANGES until ActionMask56.TARGETS ->
                (index - ActionMask56.ORDER_CHANGES).let { OrderChange(it / 3, it % 3) }

            in ActionMask56.TARGETS until ActionMask56.CARDS -> SetTarget(index - ActionMask56.TARGETS)

            in ActionMask56.CARDS until ActionMask56.NPS -> CommandCard(index - ActionMask56.CARDS)

            in ActionMask56.NPS until ActionMask56.SIZE -> NoblePhantasm(index - ActionMask56.NPS)

            else -> throw IllegalArgumentException("There is no action $index")
        }
    }
}
