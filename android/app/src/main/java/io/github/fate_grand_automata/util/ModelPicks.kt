package io.github.fate_grand_automata.util

import android.content.Context
import dagger.hilt.android.qualifiers.ApplicationContext
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import java.io.File
import java.io.IOException
import javax.inject.Inject

internal fun aiFolder(context: Context) = File(context.getExternalFilesDir(null), "fgagent").apply { mkdirs() }

/** Which of the models of the app plays, or the file that the user has put beside them */
class ModelPicks @Inject constructor(
    @param:ApplicationContext private val context: Context,
    private val prefs: PrefsCore,
) {
    private fun pick(model: AiModel) = prefs.models.getValue(model)

    /** The file of the user, whether it plays or not */
    fun added(model: AiModel) = File(aiFolder(context), model.file).takeIf { it.isFile }

    /** The same if it plays. It also does if nobody has chosen between it and those of the app. */
    fun own(model: AiModel) = added(model)?.takeIf { pick(model).get() in listOf("", PrefsCore.OWN_MODEL) }

    /** The one of the app that plays if [own] has none. A model that is not in the app any more can't stay chosen. */
    fun bundled(model: AiModel) =
        BundledModel.of(model).find { it.key == pick(model).get() } ?: BundledModel.usual(model)

    /** As [PrefsCore.models] has it */
    fun key(model: AiModel) = if (own(model) != null) PrefsCore.OWN_MODEL else bundled(model).key

    /** Instead of the one that was there before. It plays from now on. */
    fun add(model: AiModel, file: File) {
        if (!file.renameTo(File(aiFolder(context), model.file))) throw IOException("Can't save the model")
        pick(model).set(PrefsCore.OWN_MODEL)
    }

    /** One of the app plays again, if this one did. */
    fun delete(model: AiModel) {
        added(model)?.delete()
    }
}
