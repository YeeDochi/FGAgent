package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.laplace.OnnxBattlePolicy
import io.github.fate_grand_automata.scripts.ai.sheba.DeckEncoder
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import java.io.File
import java.io.InputStream

/** The models that the user can replace. @param file what the file of the user is called */
enum class AiModel(val file: String) {
    /** Laplace, for the battles */
    Battle("model.onnx"),

    /** Sheba, for the parties */
    Parties("party_model.onnx"),

    /** Trismegistus, for what to do between the battles */
    Growth("growth_model.onnx"),
}

/**
 * Every model that comes with the app. The first one of each kind plays until the player chooses another one.
 *
 * @param key what the settings remember, so it stays the same for as long as the model is there
 */
enum class BundledModel(val kind: AiModel, val key: String, val path: String) {
    LaplaceToken(AiModel.Battle, "token_v1", NetFiles.BATTLE),
    LaplaceV9(AiModel.Battle, "v9", OnnxBattlePolicy.BUNDLED_V9_MODEL),
    Sheba(AiModel.Parties, "deck_net", NetFiles.PARTIES),
    Trismegistus(AiModel.Growth, "mlp_v2", NetFiles.GROWTH),
    ;

    companion object {
        fun of(kind: AiModel) = entries.filter { it.kind == kind }

        fun usual(kind: AiModel) = of(kind).first()
    }
}

/**
 * What the files of today's models are called, and how each of them is opened. If one can't be used, that is a
 * [BattleSetupException] that names it: a broken model must not look like one that has no answer.
 *
 * @param bundled opens a file of the app
 * @param own the file that the user has chosen instead, or `null`
 * @param chosen which of those of the app plays if there is no such file
 * @param problem what the user reads about a file that can't be used. It gets the path in the app, and the model if it
 * was the user's own file
 */
class NetFiles(
    private val bundled: (path: String) -> InputStream,
    private val own: (AiModel) -> File? = { null },
    private val chosen: (AiModel) -> BundledModel = BundledModel::usual,
    private val problem: (path: String, own: AiModel?) -> String = { path, _ -> "The model $path can't be used" },
) : ModelFiles {
    override fun openPolicy() = open(AiModel.Battle, ::OnnxBattlePolicy)

    override fun openDeckNet() = open(AiModel.Parties, ::DeckNet)

    override fun openGrowthNet() = open(AiModel.Growth, ::GrowthNet)

    /** A file of the user that can't be used is an error. To play on with another model would only hide that. */
    private fun <T> open(model: AiModel, net: (ByteArray) -> T): T {
        val file = own(model)
        val path = chosen(model).path
        try {
            return net(file?.readBytes() ?: bundled(path).use { it.readBytes() })
        } catch (e: Exception) {
            // The runtime has its own exceptions for each way in which a file can be wrong
            throw BattleSetupException(problem(path, model.takeIf { file != null }), e)
        }
    }

    companion object {
        const val BATTLE = OnnxBattlePolicy.BUNDLED_MODEL
        const val PARTIES = "ai/deck_net.onnx"
        const val GROWTH = "ai/trismegistus_mlp_v2.onnx"

        /**
         * @return which one a file is that the user has picked
         * @throws Exception of any kind if it is none of them
         */
        fun kindOf(model: ByteArray): AiModel {
            fun fits(net: (ByteArray) -> AutoCloseable) = try {
                net(model).close()
                true
            } catch (_: IllegalArgumentException) {
                // It is a model, but another one
                false
            }

            return when {
                fits(::OnnxBattlePolicy) -> AiModel.Battle
                fits(::DeckNet) -> AiModel.Parties
                fits(::GrowthNet) -> AiModel.Growth
                else -> throw IllegalArgumentException("It is a model, but none that the app can use")
            }
        }
    }
}

/**
 * Whether new files work with all [BundledModel]s: each one is opened as in a run, and answers once, as what comes out can have
 * the wrong size as well.
 *
 * @param open the files as they will be
 * @throws Exception of any kind if they don't
 */
fun checkModels(tables: ServantTables, open: (path: String) -> InputStream) {
    tables.checkSize()
    for (model in BundledModel.entries) {
        val nets = NetFiles(open, chosen = { model })
        when (model.kind) {
            AiModel.Battle -> nets.openPolicy().use {
                it.selectAction(FloatArray(it.obsSize), BooleanArray(ActionMask56.SIZE) { true })
            }

            AiModel.Parties -> nets.openDeckNet().use { it.rate(listOf(FloatArray(DeckEncoder.SIZE))) }

            AiModel.Growth -> nets.openGrowthNet().use {
                it.decide(FloatArray(GrowthState.OBS_SIZE), BooleanArray(GrowthState.ACTIONS) { true })
            }
        }
    }
}

/** The larger battle model begins with the same numbers as the first one, and the tables are made for those. */
internal fun ServantTables.checkSize() = require(obsDim == ObsBuilder338.SIZE && numActions == ActionMask56.SIZE) {
    "The tables are for a model with $obsDim inputs and $numActions actions"
}
