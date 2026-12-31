package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.PolicyLaplace
import io.github.fate_grand_automata.scripts.ai.laplace.v2.GdnLaplace
import io.github.fate_grand_automata.scripts.ai.sheba.DeckSheba
import io.github.fate_grand_automata.scripts.ai.sheba.v2.ShebaV2
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthTrismegistus
import io.github.fate_grand_automata.scripts.ai.trismegistus.v3.CurriculumTrismegistus
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles

/**
 * What goes into a model and what comes out of it, and so which class translates between it and the contract. Models that only
 * learned something else have the same one.
 *
 * A new one goes into [ModelFormat.ALL], and nothing else has to know it.
 */
interface ModelFormat {
    /** Whose place such a model takes */
    val kind: AiModel

    /**
     * Opens a file only to see whether it is one of these.
     *
     * @throws Exception of any kind if it isn't
     */
    fun open(model: ByteArray): AutoCloseable

    /**
     * Opens the one in [files] and lets it answer once, as what comes out can have the wrong size as well.
     *
     * @throws Exception of any kind if it can't be used
     */
    fun check(files: ModelFiles)

    /** Something that plays with such a model. It is a [BattleModel], [PartyModel] or [GrowthModel], as [kind] says. */
    fun slot(parts: ModelParts): ModelSlot

    companion object {
        /** All that the app can use, also those that only a file of the user has */
        val ALL: List<ModelFormat> by lazy {
            listOf(
                PolicyLaplace.Format,
                GdnLaplace.Format,
                DeckSheba.Format,
                ShebaV2.Format,
                GrowthTrismegistus.Format,
                CurriculumTrismegistus.Format,
            )
        }
    }
}

/** All that a model may use besides the question */
class ModelParts(val nets: ModelFiles, val files: AiFiles, val decks: DeckFiles, val accounts: AccountFiles) {
    /** What plays with the model that is chosen now */
    fun slot(kind: AiModel) = nets.formatOf(kind).slot(this)
}

/** What is no file at all for one of them can be one for another. */
internal fun ModelFormat.fits(model: ByteArray) = try {
    open(model).close()
    true
} catch (_: Exception) {
    false
}
