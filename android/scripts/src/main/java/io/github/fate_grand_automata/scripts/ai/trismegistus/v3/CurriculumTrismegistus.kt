package io.github.fate_grand_automata.scripts.ai.trismegistus.v3

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.GrowthModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ModelFormat
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimits
import io.github.fate_grand_automata.scripts.ai.trismegistus.NetAdviser
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles

/**
 * Trismegistus v3, a [CurriculumNet]. It looks at the battles to come as well, and needs nobody to rate parties.
 *
 * It knows nothing about summons. They only come when all that the player allows is of no use, and who is worth Saint Quartz is up to
 * [Sheba][io.github.fate_grand_automata.scripts.ai.sheba.DeckNet], as with the model before this one.
 */
class CurriculumTrismegistus(
    private val nets: ModelFiles,
    private val files: AiFiles,
    private val decks: DeckFiles,
    accounts: AccountFiles,
) : GrowthModel {
    private val tables by lazy { nets.asset(TABLES).bufferedReader().use { CurriculumTables.parse(it.readText()) } }
    private val limits = DeckLimits(accounts)
    private val adviser = NetAdviser(nets, files, decks, limits::of)

    /** What [NetAdviser.isEasy] said for these servants */
    private var easy = emptyList<OwnedServant>() to mutableMapOf<FarmQuest, Boolean>()

    /** Which try of which battle is prepared for, and how many steps that has taken */
    private var preparing: Pair<String, Int>? = null
    private var steps = 0

    /** It is asked once in minutes, so the nets are opened again for each question, and take no memory during the battles. */
    override fun prepare() {
        tables
        nets.openDeckNet().close()
        nets.open(Format, ::CurriculumNet).close()
    }

    override fun next(question: NextQuestion): NextAnswer {
        // Nobody has taught it what one is worth
        require(question.revival == null) { "The models don't know yet when to go on with a lost battle" }
        question.banners?.let { return NextAnswer(bestOf(question, it)) }

        val view = CurriculumView(question, tables, decks, files.missions.book.daily) { isEasy(question, it) }
        val step = when {
            view.isStuck -> if (question.summon != null) NextStep.Summon() else NextStep.GiveUp(isForbidden = true)
            isLongEnough(question) -> NextStep.Fight
            else -> nets.open(Format, ::CurriculumNet).use { view.best(it::decide) }
        }

        return NextAnswer(step, note = "Trismegistus for ${question.battle.key}: ${step.text}")
    }

    /**
     * In the training it had to fight after so many steps, and nothing in the question says how many there were. Without this it
     * would farm on now and then until the harness ends the run. After a victory the harness itself says when it is enough.
     */
    private fun isLongEnough(question: NextQuestion): Boolean {
        if (question.wonIn != null) return false
        val now = question.battle.key to question.defeats
        if (preparing != now) steps = 0
        preparing = now

        return steps++ >= MAX_STEPS
    }

    private fun isEasy(question: NextQuestion, quest: FarmQuest): Boolean {
        val servants = question.account.servants
        if (easy.first != servants) easy = servants to mutableMapOf()

        return easy.second.getOrPut(quest) { adviser.isEasy(question, quest) }
    }

    private fun bestOf(question: NextQuestion, banners: List<List<Int>>) =
        adviser.ratePickups(question, banners).maxByOrNull { it.value }?.let { NextStep.Summon(it.key) }
            ?: NextStep.GiveUp(isForbidden = false)

    private val NextStep.text
        get() = when (this) {
            is NextStep.Collect -> "${quest.label} x$times"
            else -> toString()
        }

    companion object Format : ModelFormat {
        const val MODEL = "ai/trismegistus_v3.onnx"
        const val TABLES = "ai/trismegistus_v3_tables.json"

        /** `STEPS_AFTER_DEFEAT` of the training, which is the limit of the harness */
        private const val MAX_STEPS = 12

        override val kind get() = AiModel.Growth

        override fun open(model: ByteArray) = CurriculumNet(model)

        override fun check(files: ModelFiles) = files.open(this, ::CurriculumNet).use {
            it.decide(FloatArray(CurriculumView.OBS_SIZE), BooleanArray(CurriculumView.ACTIONS) { true })
            Unit
        }

        override fun slot(parts: ModelParts) =
            CurriculumTrismegistus(parts.nets, parts.files, parts.decks, parts.accounts)
    }
}
