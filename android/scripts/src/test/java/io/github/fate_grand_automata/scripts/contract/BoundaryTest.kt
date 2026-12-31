package io.github.fate_grand_automata.scripts.contract

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** The harness only knows [CheckedModels], see `docs/HARNESS_MODEL_CONTRACT.md`. */
class BoundaryTest {
    private val sources = listOf("src/main/java", "../app/src/main/java", "../prefs/src/main/java")
        .flatMap { root -> File(root).walk().filter { it.extension == "kt" } }

    private val harness = sources.filter { file -> MODEL_SIDE.none { it in file.invariantSeparatorsPath } }

    @Test
    fun `the harness does not use a model directly`() {
        assertTrue(harness.any { it.name == "TurnPlayer.kt" } && harness.any { it.name == "MockBattle.kt" })

        assertEquals(
            emptyList(),
            harness.map { it.invariantSeparatorsPath to modelsIn(it.readText()) - ALLOWED[it.name].orEmpty() }
                .filter { (_, models) -> models.isNotEmpty() },
        )
    }

    @Test
    fun `nobody is excused for nothing`() {
        MODEL_SIDE.forEach { path -> assertTrue(sources.any { path in it.invariantSeparatorsPath }, path) }
        ALLOWED.forEach { (name, models) ->
            assertEquals(emptySet(), models - modelsIn(harness.single { it.name == name }.readText()), name)
        }
    }

    @Test
    fun `finds what is used, but not what is only written about`() {
        assertEquals(
            setOf("scripts.ai.sheba"),
            modelsIn("import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet"),
        )
        assertEquals(setOf("Models"), modelsIn("class Walk(private val models: Models)"))
        assertEquals(setOf("openDeckNet"), modelsIn("pick(\"*/*\"); files.openDeckNet().use { } /* */"))
        assertEquals(emptySet(), modelsIn("/** Like [Models] */ // or CurrentModels\nval models: CheckedModels"))
    }

    private fun modelsIn(source: String): Set<String> {
        val code = source.replace(TEXT_OR_COMMENT) { if (it.value.startsWith('"')) it.value else "" }

        return MODELS.filter { Regex("\\b${Regex.escape(it)}\\b").containsMatchIn(code) }.toSet()
    }

    private companion object {
        val TEXT_OR_COMMENT = Regex(""""(?:\\.|[^"\\\n])*"|/\*[\s\S]*?\*/|//.*""")

        val MODELS = setOf(
            "ai.onnxruntime",
            "scripts.ai.laplace", "scripts.ai.sheba", "scripts.ai.trismegistus",
            "Models", "CurrentModels", "ModelFiles", "NetFiles",
            "ModelFormat", "ModelParts", "ModelSlot", "BattleModel", "PartyModel", "GrowthModel",
            "openPolicy", "openDeckNet", "openGrowthNet",
        )

        val MODEL_SIDE = setOf(
            "/scripts/ai/laplace/",
            "/scripts/ai/sheba/",
            "/scripts/ai/trismegistus/",
            "/scripts/ai/CurrentModels.kt",
            "/scripts/ai/ModelFormat.kt",
            "/scripts/ai/ModelSlots.kt",
            "/scripts/ai/NetFiles.kt",
            "/scripts/contract/",
        )

        /** Those who still know the models of today. They change together with [Models]. */
        val ALLOWED = mapOf(
            "LaplaceScriptModule.kt" to setOf("Models", "CurrentModels"),
            "LaplaceModule.kt" to setOf("ModelFiles"),
            // Knows where the files of the user are, but not what is in them
            "AndroidAiFiles.kt" to setOf("ModelFiles", "NetFiles"),
            "MockBattle.kt" to setOf("scripts.ai.sheba", "scripts.ai.trismegistus", "openDeckNet", "openGrowthNet"),
        )
    }
}
