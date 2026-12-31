package io.github.fate_grand_automata.scripts.ai.trismegistus

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.GrowthModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ModelFormat
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimits
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles

/**
 * Trismegistus as a [GrowthNet]. It sees what the [DeckNet][io.github.fate_grand_automata.scripts.ai.sheba.DeckNet] says about the
 * battle, so it needs that one as well, whoever chooses the parties.
 */
class GrowthTrismegistus(private val nets: ModelFiles, files: AiFiles, decks: DeckFiles, accounts: AccountFiles) :
    GrowthModel {
    private val decider = GrowthDecider(NetAdviser(nets, files, decks, DeckLimits(accounts)::of))

    /** They are opened again for each question. Here it only shows that they can be used. */
    override fun prepare() {
        nets.openDeckNet().close()
        nets.openGrowthNet().close()
    }

    override fun next(question: NextQuestion): NextAnswer {
        // Nobody has taught it what one is worth
        require(question.revival == null) { "The models don't know yet when to go on with a lost battle" }

        return decider.next(question)
    }

    companion object Format : ModelFormat {
        override val kind get() = AiModel.Growth

        override fun open(model: ByteArray) = GrowthNet(model)

        override fun check(files: ModelFiles) = files.openGrowthNet().use {
            it.decide(FloatArray(GrowthState.OBS_SIZE), BooleanArray(GrowthState.ACTIONS) { true })
            Unit
        }

        override fun slot(parts: ModelParts) = GrowthTrismegistus(parts.nets, parts.files, parts.decks, parts.accounts)
    }
}
