package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.PolicyInference
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.lib_automata.dagger.ScriptScope
import java.io.InputStream
import javax.inject.Inject

/**
 * Where [CurrentModels] gets its nets from, see [NetFiles]. They can be replaced without a new app. The caller has to
 * close each of them.
 */
interface ModelFiles {
    /** Of the model that is chosen now */
    fun formatOf(kind: AiModel): ModelFormat

    /**
     * The model that is chosen, if it has this [format]. If not, one of the app that has it: a model may need another one that
     * doesn't play any more.
     */
    fun <T> open(format: ModelFormat, net: (ByteArray) -> T): T

    /** Another file that a model needs, such as a table. @param path as in the assets */
    fun asset(path: String): InputStream

    /** Laplace, for the battles */
    fun openPolicy(): PolicyInference

    /** Sheba, for the parties */
    fun openDeckNet(): DeckNet

    /** Trismegistus, for what to do between the battles */
    fun openGrowthNet(): GrowthNet
}

/**
 * The models that play: each question goes to the one of the three that it is for. Nothing else knows that there are three.
 *
 * Who plays is what the [ModelFormat] of the chosen model says when it is needed first. It stays the same until the end.
 */
@ScriptScope
class CurrentModels(battles: () -> BattleModel, parties: () -> PartyModel, growth: () -> GrowthModel) : Models {
    @Inject
    constructor(nets: ModelFiles, files: AiFiles, decks: DeckFiles, accounts: AccountFiles) :
        this(ModelParts(nets, files, decks, accounts))

    private constructor(parts: ModelParts) : this(
        { parts.slot(AiModel.Battle) as BattleModel },
        { parts.slot(AiModel.Parties) as PartyModel },
        { parts.slot(AiModel.Growth) as GrowthModel },
    )

    private val ofBattles = lazy(battles)
    private val ofParties = lazy(parties)
    private val ofGrowth = lazy(growth)
    private val battles by ofBattles
    private val parties by ofParties
    private val growth by ofGrowth
    private val all: List<Lazy<ModelSlot>> = listOf(ofParties, ofGrowth, ofBattles)

    override fun prepare() = all.forEach { it.value.prepare() }
    override fun begin() = battles.begin()
    override fun act(state: AiBattleState, legal: List<AiAction>) = battles.act(state, legal)
    override fun lookFor(question: PartyQuestion) = parties.lookFor(question)
    override fun party(question: PartyQuestion) = parties.party(question)
    override fun next(question: NextQuestion) = growth.next(question)
    override fun close() = all.filter { it.isInitialized() }.forEach { it.value.close() }
}
