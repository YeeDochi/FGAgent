package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.models.CommandCard

/**
 * The 457 actions of the model. Three cards are one action, and where a card stands in that is a "slot": 0 to 4 in the hand, 5 to 7 for
 * the Noble Phantasms.
 */
object GdnActions {
    const val SIZE = 457
    private const val SKILLS = 336
    private const val MASTER = 417
    private const val SPELLS = 444
    private const val TARGETS = 450

    private const val HAND = 5
    private const val SLOTS = 8

    /** Every choice of three cards, by the number of the action */
    val CHAINS: List<List<Int>> = (0 until SLOTS).flatMap { a ->
        (0 until SLOTS).filter { it != a }.flatMap { b ->
            (0 until SLOTS).filter { it != a && it != b }.map { c -> listOf(a, b, c) }
        }
    }

    /** @return `null` for a card, which is only a part of an action. A skill with several options gets the first one. */
    fun numberOf(action: AiAction, orderChangeSkill: Int?) = when (action) {
        is AiAction.ServantSkill -> SKILLS + 27 * action.servantIdx + 9 * action.skillIdx + 3 * action.allyTargetIdx

        is AiAction.MasterSkill -> MASTER + 9 * action.skillIdx + 3 * action.allyTargetIdx

        is AiAction.OrderChange ->
            MASTER + 9 * checkNotNull(orderChangeSkill) + 3 * action.frontIdx + action.backIdx

        is AiAction.CommandSpell -> SPELLS + action.allyIdx + when (action.spell) {
            AiAction.Spell.FullHp -> 0
            AiAction.Spell.NobleGauge -> 3
        }

        is AiAction.SetTarget -> TARGETS + action.enemyIdx

        is AiAction.CommandCard, is AiAction.NoblePhantasm -> null
    }

    /** `null` if it isn't a card */
    fun slotOf(action: AiAction) = when (action) {
        is AiAction.CommandCard -> action.handIdx
        is AiAction.NoblePhantasm -> HAND + action.servantIdx
        else -> null
    }

    fun slotOf(card: CommandCard) = when (card) {
        is CommandCard.Face -> CommandCard.Face.list.indexOf(card)
        is CommandCard.NP -> HAND + CommandCard.NP.list.indexOf(card)
    }
}
