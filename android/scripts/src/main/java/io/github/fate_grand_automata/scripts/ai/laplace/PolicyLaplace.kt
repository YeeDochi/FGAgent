package io.github.fate_grand_automata.scripts.ai.laplace

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.BattleModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.checkSize
import io.github.fate_grand_automata.scripts.contract.BattleAnswer
import io.github.fate_grand_automata.scripts.fgagent.AiFiles

/** Laplace as a [PolicyInference], for all battle models with 56 actions. It sees each question as a new one. */
class PolicyLaplace(private val nets: ModelFiles, private val files: AiFiles) : BattleModel {
    private var policy: PolicyInference? = null
    private val battle by lazy {
        AiDecisionLoop(files.tables, checkNotNull(policy) { "The models are not prepared" })
    }

    override fun prepare() {
        files.tables.checkSize()
        policy = nets.openPolicy()
    }

    override fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer {
        val excluded = BooleanArray(ActionMask56.SIZE) { true }
        val known = legal.filter(ActionMask56::knows)
        require(known.isNotEmpty()) { "The model knows none of these actions" }
        known.forEach { excluded[it.index] = false }
        val decision = battle.decide(state, excluded)

        return BattleAnswer(
            decision.action,
            note = "(%.0f%%, %.0f ms)".format(decision.confidence * 100, decision.latencyMs),
        )
    }

    override fun close() {
        policy?.close()
    }
}
