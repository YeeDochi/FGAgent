package io.github.fate_grand_automata.data

import assertk.assertThat
import assertk.assertions.isEqualTo
import assertk.assertions.isNotNull
import assertk.assertions.isNull
import io.github.fate_grand_automata.scripts.ai.NetFiles
import java.io.File
import kotlin.test.Test

class ModelBookTest {
    private val assets = File("src/main/assets")
    private val parts = GameParts { File(assets, it).inputStream() }

    @Test
    fun theModelsOfTheAppHaveNames() {
        val files = mapOf(
            NetFiles.BATTLE to "라플라스",
            NetFiles.PARTIES to "시바",
            NetFiles.GROWTH to "트리스메기스투스",
        )

        for ((file, name) in files) {
            val model = parts.modelBook.find(File(assets, file).readBytes())
            assertThat(model, file).isNotNull()
            assertThat(model?.model, file).isEqualTo(name)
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
