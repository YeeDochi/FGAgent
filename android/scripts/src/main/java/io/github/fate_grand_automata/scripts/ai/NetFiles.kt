package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.laplace.OnnxBattlePolicy
import io.github.fate_grand_automata.scripts.ai.laplace.PolicyLaplace
import io.github.fate_grand_automata.scripts.ai.laplace.v2.GdnLaplace
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.sheba.DeckSheba
import io.github.fate_grand_automata.scripts.ai.sheba.v2.ShebaV2
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthTrismegistus
import io.github.fate_grand_automata.scripts.ai.trismegistus.v3.CurriculumTrismegistus
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import java.io.File
import java.io.IOException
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
data class BundledModel(val key: String, val path: String, val format: ModelFormat) {
    val kind get() = format.kind

    companion object {
        val LaplaceToken = BundledModel("token_v1", NetFiles.BATTLE, PolicyLaplace.Format)
        val LaplaceV9 = BundledModel("v9", OnnxBattlePolicy.BUNDLED_V9_MODEL, PolicyLaplace.Format)
        val LaplaceV2 = BundledModel("v2_gdn", GdnLaplace.BUNDLED_MODEL, GdnLaplace.Format)
        val Sheba = BundledModel("deck_net", NetFiles.PARTIES, DeckSheba.Format)
        val ShebaV2Net = BundledModel("v2", ShebaV2.MODEL, ShebaV2.Format)
        val Trismegistus = BundledModel("mlp_v2", NetFiles.GROWTH, GrowthTrismegistus.Format)
        val TrismegistusV3 = BundledModel("v3", CurriculumTrismegistus.MODEL, CurriculumTrismegistus.Format)

        val entries = listOf(LaplaceToken, LaplaceV9, LaplaceV2, Sheba, ShebaV2Net, Trismegistus, TrismegistusV3)

        fun of(kind: AiModel) = entries.filter { it.kind == kind }

        fun usual(kind: AiModel) = of(kind).first()
    }
}

/**
 * Opens the model that is chosen, whatever [ModelFormat] it has. If it can't be used, that is a [BattleSetupException] that
 * names it: a broken model must not look like one that has no answer.
 *
 * @param bundled opens a file of the app
 * @param own the file that the user has chosen instead, or `null`
 * @param chosen which of those of the app plays if there is no such file
 * @param problem what the user reads about a file that can't be used. It gets the path in the app, and the model if it
 * was the user's own file
 * @param models those of the app
 * @param formats what a file of the user can be
 */
class NetFiles(
    private val bundled: (path: String) -> InputStream,
    private val own: (AiModel) -> File? = { null },
    private val chosen: (AiModel) -> BundledModel = BundledModel::usual,
    private val problem: (path: String, own: AiModel?) -> String = { path, _ -> "The model $path can't be used" },
    private val models: List<BundledModel> = BundledModel.entries,
    private val formats: List<ModelFormat> = ModelFormat.ALL,
) : ModelFiles {
    override fun openPolicy() = open(PolicyLaplace.Format, ::OnnxBattlePolicy)

    override fun openDeckNet() = open(DeckSheba.Format, ::DeckNet)

    override fun openGrowthNet() = open(GrowthTrismegistus.Format, ::GrowthNet)

    override fun asset(path: String) = bundled(path)

    override fun formatOf(kind: AiModel) = own(kind)?.let { formatOf(it, kind) } ?: chosen(kind).format

    /** A file that can't be used has the usual one, so that [open] tells the user about it. */
    private fun formatOf(file: File, kind: AiModel): ModelFormat {
        val possible = formats.filter { it.kind == kind }
        if (possible.size == 1) return possible.single()

        val model = try {
            file.readBytes()
        } catch (_: IOException) {
            return possible.first()
        }

        return possible.find { it.fits(model) } ?: possible.first()
    }

    /** A file of the user that can't be used is an error. To play on with another model would only hide that. */
    override fun <T> open(format: ModelFormat, net: (ByteArray) -> T): T {
        val isChosen = formatOf(format.kind) == format
        val file = if (isChosen) own(format.kind) else null
        val model = chosen(format.kind).takeIf { it.format == format } ?: models.find { it.format == format }
        val path = model?.path.orEmpty()
        try {
            return net(file?.readBytes() ?: bundled(path).use { it.readBytes() })
        } catch (e: Exception) {
            // The runtime has its own exceptions for each way in which a file can be wrong
            // Without one in the app, it was a file of the user that has gone since
            throw BattleSetupException(problem(path, format.kind.takeIf { file != null || model == null }), e)
        }
    }

    companion object {
        const val BATTLE = OnnxBattlePolicy.BUNDLED_MODEL
        const val PARTIES = "ai/deck_net.onnx"
        const val GROWTH = "ai/trismegistus_mlp_v2.onnx"

        /**
         * @param open the files of the app
         * @return which one a file is that the user has picked. It has answered once.
         * @throws Exception of any kind if it is none of them, or can't be used
         */
        fun kindOf(
            file: File,
            formats: List<ModelFormat> = ModelFormat.ALL,
            open: (path: String) -> InputStream,
        ): AiModel {
            val model = file.readBytes()
            val format = requireNotNull(formats.find { it.fits(model) }) { "It is no model that the app can use" }
            format.check(
                NetFiles(open, own = { kind ->
                    file.takeIf { kind == format.kind }
                }, formats = listOf(format)),
            )

            return format.kind
        }
    }
}

/**
 * Whether new files work with all [BundledModel]s, see [ModelFormat.check]
 *
 * @param open the files as they will be
 * @throws Exception of any kind if they don't
 */
fun checkModels(
    tables: ServantTables,
    models: List<BundledModel> = BundledModel.entries,
    open: (path: String) -> InputStream,
) {
    tables.checkSize()
    for (model in models) model.format.check(NetFiles(open, chosen = { model }))
}

/** The larger battle model begins with the same numbers as the first one, and the tables are made for those. */
internal fun ServantTables.checkSize() = require(obsDim == ObsBuilder338.SIZE && numActions == ActionMask56.SIZE) {
    "The tables are for a model with $obsDim inputs and $numActions actions"
}
