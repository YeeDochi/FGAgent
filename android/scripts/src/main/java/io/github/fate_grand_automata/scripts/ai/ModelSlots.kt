package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.contract.BattleAnswer
import io.github.fate_grand_automata.scripts.contract.FriendSearch
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion

/**
 * One of the three that [CurrentModels] is made of. Each can be replaced without the others: a model with other inputs or answers
 * gets a class of its own that translates between them and the contract, and a [ModelFormat] that says when to use it.
 */
interface ModelSlot : AutoCloseable {
    /** See [Models.prepare] */
    fun prepare() {}

    override fun close() {}
}

/** Laplace */
interface BattleModel : ModelSlot {
    /** See [Models.begin] */
    fun begin() {}

    /** See [Models.act] */
    fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer
}

/** Sheba */
interface PartyModel : ModelSlot {
    /** See [Models.lookFor] */
    fun lookFor(question: PartyQuestion): FriendSearch

    /** See [Models.party] */
    fun party(question: PartyQuestion): PartyAnswer?
}

/** Trismegistus */
interface GrowthModel : ModelSlot {
    /** See [Models.next] */
    fun next(question: NextQuestion): NextAnswer
}
