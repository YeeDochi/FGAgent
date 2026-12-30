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
}

/**
 * What the files of today's models are called, and how each of them is opened. If one can't be used, that is a
 * [BattleSetupException] that names it: a broken model must not look like one that has no answer.
 *
 * @param bundled opens a file of the app
 * @param own the file that the user has chosen instead, or `null`
 * @param problem what the user reads about a file that can't be used. It gets the path in the app, and the model if it
 * was the user's own file
 */
class NetFiles(
    private val bundled: (path: String) -> InputStream,
    private val own: (AiModel) -> File? = { null },
    private val problem: (path: String, own: AiModel?) -> String = { path, _ -> "The model $path can't be used" },
) : ModelFiles {
    override fun openPolicy() = open(BATTLE, AiModel.Battle, ::OnnxBattlePolicy)

    override fun openDeckNet() = open(PARTIES, AiModel.Parties, ::DeckNet)

    override fun openGrowthNet() = open(GROWTH, null, ::GrowthNet)

    /** A file of the user that can't be used is an error. To play on with another model would only hide that. */
    private fun <T> open(path: String, model: AiModel?, net: (ByteArray) -> T): T {
        val file = model?.let(own)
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
        fun kindOf(model: ByteArray) = try {
            OnnxBattlePolicy(model).close()
            AiModel.Battle
        } catch (_: IllegalArgumentException) {
            // It is a model, but not one for battles
            DeckNet(model).close()
            AiModel.Parties
        }
    }
}

/**
 * Whether new files work with the models: each one is opened as in a run, and answers once, as what comes out can have
 * the wrong size as well.
 *
 * @param open the files as they will be
 * @throws Exception of any kind if they don't
 */
fun checkModels(tables: ServantTables, open: (path: String) -> InputStream) {
    val nets = NetFiles(open)

    tables.checkSize()
    nets.openPolicy().use { it.selectAction(FloatArray(it.obsSize), BooleanArray(ActionMask56.SIZE) { true }) }
    nets.openDeckNet().use { it.rate(listOf(FloatArray(DeckEncoder.SIZE))) }
    nets.openGrowthNet().use { it.decide(FloatArray(GrowthState.OBS_SIZE), BooleanArray(GrowthState.ACTIONS) { true }) }
}

/** The larger battle model begins with the same numbers as the first one, and the tables are made for those. */
internal fun ServantTables.checkSize() = require(obsDim == ObsBuilder338.SIZE && numActions == ActionMask56.SIZE) {
    "The tables are for a model with $obsDim inputs and $numActions actions"
}
