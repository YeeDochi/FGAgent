package io.github.fate_grand_automata.util

import android.content.ContextWrapper
import assertk.assertThat
import assertk.assertions.isEqualTo
import assertk.assertions.isNull
import io.github.fate_grand_automata.prefs.core.AccountBook
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.Test

class ModelPicksTest {
    @TempDir
    lateinit var phone: File

    private val prefs by lazy { newPrefs(AccountBook(File(phone, "accounts")) { emptyMap<String, Any>() }) }
    private val picks by lazy {
        val context = object : ContextWrapper(null) {
            override fun getExternalFilesDir(type: String?) = phone
        }

        ModelPicks(context, prefs)
    }
    private val battle get() = prefs.models.getValue(AiModel.Battle)

    private fun add(model: AiModel) = picks.add(model, File(phone, "new").apply { writeText("a model") })

    @Test
    fun theFirstOneOfTheAppPlaysAtFirst() {
        for (model in AiModel.entries) {
            assertThat(picks.own(model)).isNull()
            assertThat(picks.bundled(model)).isEqualTo(BundledModel.usual(model))
            assertThat(picks.key(model)).isEqualTo(BundledModel.usual(model).key)
        }
    }

    /** From before there was a choice */
    @Test
    fun aFileThatWasThereAlreadyGoesOnPlaying() {
        File(aiFolder(phone), AiModel.Battle.file).writeText("a model")

        assertThat(picks.key(AiModel.Battle)).isEqualTo(PrefsCore.OWN_MODEL)
        assertThat(picks.own(AiModel.Battle)?.readText()).isEqualTo("a model")
    }

    @Test
    fun anotherOneOfTheAppPlaysWithoutLosingTheFile() {
        add(AiModel.Battle)
        assertThat(picks.key(AiModel.Battle)).isEqualTo(PrefsCore.OWN_MODEL)

        battle.set(BundledModel.LaplaceV9.key)
        assertThat(picks.own(AiModel.Battle)).isNull()
        assertThat(picks.bundled(AiModel.Battle)).isEqualTo(BundledModel.LaplaceV9)
        assertThat(picks.key(AiModel.Battle)).isEqualTo(BundledModel.LaplaceV9.key)

        battle.set(PrefsCore.OWN_MODEL)
        assertThat(picks.own(AiModel.Battle)?.readText()).isEqualTo("a model")
        // Each has its own
        assertThat(picks.key(AiModel.Parties)).isEqualTo(BundledModel.Sheba.key)
    }

    @Test
    fun withoutWhatWasChosenTheUsualOnePlays() {
        add(AiModel.Growth)
        picks.delete(AiModel.Growth)
        assertThat(picks.key(AiModel.Growth)).isEqualTo(BundledModel.Trismegistus.key)

        battle.set("a model that left the app")
        assertThat(picks.key(AiModel.Battle)).isEqualTo(BundledModel.LaplaceToken.key)
    }

    private fun aiFolder(phone: File) = File(phone, "fgagent").apply { mkdirs() }
}
