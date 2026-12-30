package io.github.fate_grand_automata.scripts.ai

/** Something to do in a battle. All positions are 0-based. */
sealed class AiAction {
    /** @param allyTargetIdx only means something if the skill asks for an ally, see [asksForAlly] */
    data class ServantSkill(val servantIdx: Int, val skillIdx: Int, val allyTargetIdx: Int) : AiAction()

    /** @param allyTargetIdx only means something if the skill asks for an ally, see [asksForAlly] */
    data class MasterSkill(val skillIdx: Int, val allyTargetIdx: Int) : AiAction()

    /** @param backIdx index in [AiBattleState.reserve], which leaves out those who have fallen */
    data class OrderChange(val frontIdx: Int, val backIdx: Int) : AiAction()

    /** Takes one of [AiBattleState.commandSpells], no matter which of the two it is */
    data class CommandSpell(val spell: Spell, val allyIdx: Int) : AiAction()

    enum class Spell {
        /** 100% NP for one ally */
        NobleGauge,

        /** All HP for one ally */
        FullHp,
    }

    data class SetTarget(val enemyIdx: Int) : AiAction()

    data class CommandCard(val handIdx: Int) : AiAction()

    data class NoblePhantasm(val servantIdx: Int) : AiAction()
}
