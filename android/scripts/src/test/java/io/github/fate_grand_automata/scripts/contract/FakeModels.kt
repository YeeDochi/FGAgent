package io.github.fate_grand_automata.scripts.contract

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.enums.SupportClass

/** Fixed answers. The defaults are the simplest valid ones: play a card, take the first friend, change nothing, fight on. */
class FakeModels(
    private val act: (AiBattleState, List<AiAction>) -> AiAction = { _, legal -> legal.last() },
    private val lookFor: (PartyQuestion) -> List<SupportClass> = { listOf(SupportClass.All) },
    private val party: (PartyQuestion) -> PartyAnswer? = { PartyAnswer(it.friends.first()) },
    private val next: (NextQuestion) -> NextStep = { NextStep.Fight },
) : Models {
    /** [AiBattleState], [PartyQuestion] and [NextQuestion], in order */
    val asked = mutableListOf<Any>()

    /** For every battle that has begun, how much was [asked] before that */
    val begun = mutableListOf<Int>()

    override fun begin() {
        begun += asked.size
    }

    override fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer {
        asked += state

        return BattleAnswer(act.invoke(state, legal))
    }

    override fun lookFor(question: PartyQuestion): FriendSearch {
        asked += question

        return FriendSearch(lookFor.invoke(question))
    }

    override fun party(question: PartyQuestion): PartyAnswer? {
        asked += question

        return party.invoke(question)
    }

    override fun next(question: NextQuestion): NextAnswer {
        asked += question

        return NextAnswer(next.invoke(question))
    }
}
