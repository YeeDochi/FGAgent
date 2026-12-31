package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BattleModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ModelFormat
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.contract.BattleAnswer
import kotlin.math.exp

/**
 * Laplace as a [GdnNet].
 *
 * It chooses all three cards at once, while the contract asks for one after the other: the first question decides, and the others get the
 * rest of that. As the same cards are asked for twice in a turn, before and after the card screen opens, the model only remembers an
 * attack once the next turn is there.
 */
class GdnLaplace(private val files: ModelFiles) : BattleModel {
    private class Attack(val wave: Int, val turn: Int, val answer: GdnAnswer)

    private var net: GdnNet? = null
    private val encoder by lazy { GdnEncoder(GdnTables.read(files)) }

    private var memory = FloatArray(GdnNet.MEMORY)
    private var attack: Attack? = null

    /** The last turn in which a servant has used a skill. Those of the Mystic Code don't count in the engine. */
    private var skillTurn = 0

    override fun prepare() {
        net = files.open(Format, ::GdnNet)
        // So that a file that can't be read is known before the first battle
        encoder
    }

    override fun begin() {
        memory = FloatArray(GdnNet.MEMORY)
        attack = null
        skillTurn = 0
    }

    override fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer {
        val last = attack
        if (last != null && (last.wave != state.wave || last.turn != state.turn)) {
            memory = last.answer.memory
            attack = null
        }
        val startNs = System.nanoTime()
        val planned = attack?.takeIf { state.selected.isNotEmpty() }?.answer
        val answer = planned ?: ask(state)

        val options = options(state, legal)
        require(options.isNotEmpty()) { "The model knows none of these actions" }
        val (number, action) = options.maxBy { (number, _) -> answer.logits[number] }
        if (GdnActions.slotOf(action) != null) {
            attack = Attack(state.wave, state.turn, answer)
        } else {
            memory = answer.memory
            attack = null
            if (action is AiAction.ServantSkill) skillTurn = state.turn
        }

        val best = answer.logits[number]
        val confidence = 1 / options.sumOf { (other, _) -> exp((answer.logits[other] - best).toDouble()) }
        val win = 1 / (1 + exp(-answer.win.toDouble()))
        val ms = (System.nanoTime() - startNs) / 1e6

        return BattleAnswer(action, "(%.0f%%, win %.0f%%, %.0f ms)".format(confidence * 100, win * 100, ms))
    }

    private fun ask(state: AiBattleState): GdnAnswer {
        val net = checkNotNull(net) { "The models are not prepared" }

        return net.ask(encoder.encode(state, isFirstSkill = skillTurn != state.turn), memory)
    }

    /** The numbers of what is [legal], each with what has to be answered for it now */
    private fun options(state: AiBattleState, legal: List<AiAction>): List<Pair<Int, AiAction>> {
        val picked = state.selected.map(GdnActions::slotOf)
        val cards = legal.mapNotNull { action -> GdnActions.slotOf(action)?.let { it to action } }.toMap()
        val chains = GdnActions.CHAINS.withIndex().filter { (_, chain) ->
            chain.take(picked.size) == picked && chain.drop(picked.size).all { it in cards }
        }.map { (number, chain) -> number to cards.getValue(chain[picked.size]) }

        return chains + legal.mapNotNull { action ->
            GdnActions.numberOf(action, state.mysticCode?.orderChangeSkill)?.let { it to action }
        }
    }

    override fun close() {
        net?.close()
    }

    companion object Format : ModelFormat {
        const val BUNDLED_MODEL = "ai/laplace_v2_gdn.onnx"

        override val kind get() = AiModel.Battle

        override fun open(model: ByteArray) = GdnNet(model)

        override fun check(files: ModelFiles) = files.open(this, ::GdnNet).use { net ->
            GdnTables.read(files)
            val answer = net.ask(GdnInput(), FloatArray(GdnNet.MEMORY))
            require(answer.logits.size == GdnActions.SIZE && answer.memory.size == GdnNet.MEMORY) {
                "The model has ${answer.logits.size} actions and remembers ${answer.memory.size} numbers"
            }
        }

        override fun slot(parts: ModelParts) = GdnLaplace(parts.nets)
    }
}
