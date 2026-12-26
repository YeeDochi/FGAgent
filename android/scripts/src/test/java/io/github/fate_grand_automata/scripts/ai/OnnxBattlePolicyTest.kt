package io.github.fate_grand_automata.scripts.ai

import ai.onnxruntime.OrtException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.io.FileNotFoundException
import java.security.MessageDigest
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

/** The model that comes with the app has to decide the same here as in Python (`export_policy_parity.py`). */
class OnnxBattlePolicyTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val assets = File("../app/src/main/assets")
    private val battles = json.decodeFromString<Battles>(read("obs_parity_cases.json")).cases
    private val expected = json.decodeFromString<Expected>(read("policy_parity_cases.json"))

    private fun read(name: String) = File("src/test/resources/ai", name).readText()

    private fun openAsset(name: String) = File(assets, name).inputStream()

    @Test
    fun sameDecisionsAsPython() {
        val hash = MessageDigest.getInstance(
            "SHA-256",
        ).digest(File(assets, OnnxBattlePolicy.BUNDLED_V9_MODEL).readBytes())
        assertEquals(expected.modelHash, hash.joinToString("") { "%02x".format(it) }, "run export_policy_parity.py")
        assertEquals(battles.map { it.name }, expected.cases.map { it.name }, "run export_policy_parity.py")

        OnnxBattlePolicy(File(assets, OnnxBattlePolicy.BUNDLED_V9_MODEL).readBytes()).use { policy ->
            val results = battles.map { policy.selectAction(it.obs.toFloatArray(), it.mask.toBooleanArray()) }

            val pairs = results.zip(expected.cases)
            val same = pairs.count { (result, case) -> result.action == case.action }
            val difference = pairs.maxOf { (result, case) -> abs(result.confidence - case.confidence) }

            // The first runs are slow because of the JVM, not the model
            repeat(WARM_UP) { run -> battles[run % battles.size].let { policy.ask(it) } }
            val times = List(MEASURED) { run -> policy.ask(battles[run % battles.size]).latencyMs }.sorted()

            println(
                "$same/${battles.size} actions are the same, largest difference of a confidence: $difference. " +
                    "On this PC: %.4f ms on average, median %.4f, 99%% within %.4f, very first %.2f".format(
                        times.average(),
                        times[MEASURED / 2],
                        times[MEASURED * 99 / 100],
                        results.first().latencyMs,
                    ),
            )
            assertEquals(expected.cases.map { it.action }, results.map { it.action })
            assertTrue(difference < 1e-4)
        }
    }

    @Test
    fun onlyLegalActions() {
        OnnxBattlePolicy(File(assets, OnnxBattlePolicy.BUNDLED_V9_MODEL).readBytes()).use { policy ->
            for (action in 0 until ActionMask56.SIZE) {
                val onlyThis = BooleanArray(ActionMask56.SIZE) { it == action }
                val result = policy.selectAction(battles[0].obs.toFloatArray(), onlyThis)

                assertEquals(action, result.action)
                assertEquals(1f, result.confidence)
            }
            assertFailsWith<IllegalArgumentException> {
                policy.selectAction(battles[0].obs.toFloatArray(), BooleanArray(ActionMask56.SIZE))
            }
        }
    }

    @Test
    fun modelPickedByTheUser() {
        val noAsset = { name: String -> throw AssertionError("$name isn't needed") }
        val picked = File.createTempFile("picked", ".onnx")

        try {
            File(assets, OnnxBattlePolicy.BUNDLED_V9_MODEL).copyTo(picked, overwrite = true)
            OnnxBattlePolicy.load(picked.path, noAsset).use { policy ->
                assertEquals(expected.cases[0].action, policy.ask(battles[0]).action)
            }

            picked.writeText("not a model")
            assertFailsWith<OrtException> { OnnxBattlePolicy.load(picked.path, noAsset) }
        } finally {
            picked.delete()
        }
        assertFailsWith<FileNotFoundException> { OnnxBattlePolicy.load(picked.path, noAsset) }
    }

    private fun OnnxBattlePolicy.ask(battle: Battle) =
        selectAction(battle.obs.toFloatArray(), battle.mask.toBooleanArray())

    @Serializable
    private class Battles(val cases: List<Battle>)

    @Serializable
    private class Battle(val name: String, val obs: List<Float>, val mask: List<Boolean>)

    @Serializable
    private class Expected(@SerialName("model_sha256") val modelHash: String, val cases: List<Decision>)

    @Serializable
    private class Decision(val name: String, val action: Int, val confidence: Float)

    private companion object {
        const val WARM_UP = 3_000
        const val MEASURED = 5_000
    }
}
