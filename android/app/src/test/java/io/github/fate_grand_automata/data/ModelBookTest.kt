package io.github.fate_grand_automata.data

import assertk.assertThat
import assertk.assertions.isEqualTo
import assertk.assertions.isNotNull
import assertk.assertions.isNull
import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import java.io.File
import kotlin.test.Test

class ModelBookTest {
    private val assets = File("src/main/assets")
    private val parts = GameParts({ File(assets, it).inputStream() })

    @Test
    fun theModelsOfTheAppHaveNames() {
        val names = mapOf(
            AiModel.Battle to "라플라스",
            AiModel.Parties to "시바",
            AiModel.Growth to "트리스메기스투스",
        )

        for (bundled in BundledModel.entries) {
            val model = parts.modelBook.find(File(assets, bundled.path).readBytes())
            assertThat(model, bundled.key).isNotNull()
            assertThat(model?.model, bundled.key).isEqualTo(names[bundled.kind])
        }
    }

    @Test
    fun anotherFileHasNoName() {
        assertThat(parts.modelBook.find("something else".toByteArray())).isNull()
    }

    @Test
    fun theDateIsReadable() {
        assertThat(ModelBook.Model("시바", "v4 MSE", "2026-12-27", "").text).isEqualTo("v4 MSE · 2026.12.27")
    }
}
