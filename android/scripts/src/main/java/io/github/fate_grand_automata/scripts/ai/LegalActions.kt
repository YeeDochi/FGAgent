package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.fgagent.NobleGauge
import io.github.fate_grand_automata.scripts.models.CommandCard

private val slots = 0..2

/**
 * What the game accepts now, without what is known to do nothing. Skills that don't ask for an ally are only there with the first
 * one. Empty if the battle is over or nothing can be done.
 */
fun AiBattleState.legalActions(): List<AiAction> = if (isOver) {
    emptyList()
} else {
    (if (selected.isEmpty()) skills() + orderChanges() + commandSpells() + targets() else emptyList()) + cards()
}

/** Whether the game will ask which ally this is for */
fun AiBattleState.asksForAlly(action: AiAction) = when (action) {
    is AiAction.ServantSkill -> front[action.servantIdx]?.servant?.skills?.getOrNull(action.skillIdx)?.needsAlly
    is AiAction.MasterSkill -> mysticCode?.skills?.getOrNull(action.skillIdx)?.needsAlly
    is AiAction.CommandSpell -> true
    else -> false
} ?: false

private fun AiBattleState.standing() = slots.filter { front.getOrNull(it).isStanding() }

private fun AiBattleState.skills(): List<AiAction> {
    val allies = standing()
    fun picks(skill: SkillInfo) = if (skill.needsAlly) allies else listOf(0)

    val ofServants = allies.flatMap { slot ->
        val ally = front[slot]
        if (ally == null || isStunned(ally) || has(ally, BuffKind.SKILL_SEAL)) return@flatMap emptyList()

        ally.servant.skills.take(slots.count()).withIndex().filter { (i, skill) ->
            val level = ally.skillLevels[i]

            ally.cooldowns[i] == 0 && ally.np >= skill.minNp(level) && heldStars >= skill.minStars(level)
        }.flatMap { (i, skill) -> picks(skill).map { AiAction.ServantSkill(slot, i, it) } }
    }
    val ofMaster = mysticCode?.run {
        skills.take(slots.count()).withIndex()
            .filter { (i, _) -> masterCooldowns[i] == 0 && i != orderChangeSkill }
            .flatMap { (i, skill) -> picks(skill).map { AiAction.MasterSkill(i, it) } }
    }

    return ofServants + ofMaster.orEmpty()
}

private fun AiBattleState.orderChanges() = if (canOrderChange) {
    standing().flatMap { slot -> reserve.indices.take(slots.count()).map { AiAction.OrderChange(slot, it) } }
} else {
    emptyList()
}

private fun AiBattleState.commandSpells() = if (commandSpells > 0) {
    standing().flatMap { slot ->
        val ally = front[slot] ?: return@flatMap emptyList()

        listOfNotNull(
            AiAction.Spell.NobleGauge.takeIf { ally.np < NobleGauge.most(ally.npLevel) },
            AiAction.Spell.FullHp.takeIf { ally.hp < ally.maxHp && !ally.isMaxHpGuess },
        ).map { AiAction.CommandSpell(it, slot) }
    }
} else {
    emptyList()
}

private fun AiBattleState.targets() = if (targetSwitched) {
    emptyList()
} else {
    slots.filter { it != target && enemies.getOrNull(it).isStanding() }.map(AiAction::SetTarget)
}

private fun AiBattleState.cards() =
    CommandCard.Face.list.indices.filter { it in hand.indices && CommandCard.Face.list[it] !in selected }
        .map(AiAction::CommandCard) +
        CommandCard.NP.list.indices.filter { CommandCard.NP.list[it] !in selected && canUseNp(it) }
            .map(AiAction::NoblePhantasm)

private fun AiBattleState.canUseNp(slot: Int): Boolean {
    val ally = front.getOrNull(slot) ?: return false

    return ally.isStanding() && ally.np >= 100 && !isStunned(ally) && !has(ally, BuffKind.NP_SEAL) &&
        (!has(ally, BuffKind.NP_NEEDS_ALLY) || hasSacrifice(slot))
}

private fun AiBattleState.hasSacrifice(user: Int) = front.withIndex().any { (slot, ally) ->
    slot != user && ally != null && ally.isStanding() && ally.countMarks(listOf(Buff.NOT_SACRIFICED)) == 0
}
