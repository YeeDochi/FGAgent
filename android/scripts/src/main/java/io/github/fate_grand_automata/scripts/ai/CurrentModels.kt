package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.PolicyInference
import io.github.fate_grand_automata.scripts.ai.laplace.PolicyLaplace
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.sheba.DeckSheba
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthTrismegistus
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Where [CurrentModels] gets its nets from, see [NetFiles]. They can be replaced without a new app. The caller has to
 * close each of them.
 */
interface ModelFiles {
    /** Laplace, for the battles */
    fun openPolicy(): PolicyInference

    /** Sheba, for the parties */
    fun openDeckNet(): DeckNet

    /** Trismegistus, for what to do between the battles */
    fun openGrowthNet(): GrowthNet
}

/** The models that play: each question goes to the one of the three that it is for. Nothing else knows that there are three. */
@ScriptScope
class CurrentModels(
    private val battles: BattleModel,
    private val parties: PartyModel,
    private val growth: GrowthModel,
) : Models {
    /** Those that the app has files for. This is where a model of another kind gets its place. */
    @Inject
    constructor(nets: ModelFiles, files: AiFiles, decks: DeckFiles, accounts: AccountFiles) : this(
        PolicyLaplace(nets, files),
        DeckSheba(nets, decks, accounts),
        GrowthTrismegistus(nets, files, decks, accounts),
    )

    private val all get() = listOf(parties, growth, battles)

    override fun prepare() = all.forEach { it.prepare() }
    override fun begin() = battles.begin()
    override fun act(state: AiBattleState, legal: List<AiAction>) = battles.act(state, legal)
    override fun lookFor(question: PartyQuestion) = parties.lookFor(question)
    override fun party(question: PartyQuestion) = parties.party(question)
    override fun next(question: NextQuestion) = growth.next(question)
    override fun close() = all.forEach { it.close() }
}
