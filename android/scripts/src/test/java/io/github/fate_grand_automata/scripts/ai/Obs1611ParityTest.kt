package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.security.MessageDigest
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * Verifies 1,611-dim [ObsBuilder1611] and [OnnxBattlePolicy] (`token_v1` Attention model) parity with Python FGAgent.
 */
class Obs1611ParityTest {
    private val json = Json { ignoreUnknownKeys = true }
    private val assets = File("../app/src/main/assets")
    private val tables = ServantTables.parse(File(assets, "ai/fgo_android_tables.json").readText())
    private val suite = json.decodeFromString<Suite>(
        File("src/test/resources/ai/rich_obs_parity_cases.json").readText(),
    )

    @Test
    fun tokenV1OnnxMatchesPythonExactly() {
        val modelBytes = File(assets, OnnxBattlePolicy.BUNDLED_MODEL).readBytes()
        val hash = MessageDigest.getInstance("SHA-256").digest(modelBytes).joinToString("") { "%02x".format(it) }
        assertEquals(suite.modelSha256, hash, "Bundled token_v1 ONNX hash mismatch")

        OnnxBattlePolicy(modelBytes).use { policy ->
            assertEquals(ObsBuilder1611.SIZE, policy.obsSize)
            var maxConfDiff = 0f
            var tested = 0

            for (case in suite.cases) {
                val expectedAction = case.action ?: continue
                val res = policy.selectAction(case.obs.toFloatArray(), case.mask.toBooleanArray())
                assertEquals(expectedAction, res.action, "${case.name}: ONNX action mismatch")
                val diff = abs(res.confidence - case.confidence)
                assertTrue(diff < 1e-4f, "${case.name}: confidence diff $diff")
                maxConfDiff = maxOf(maxConfDiff, diff)
                tested++
            }
            assertTrue(tested > 0)
            println("token_v1 ONNX parity: $tested/$tested exact action match, max confidence diff = $maxConfDiff")
        }
    }

    @Test
    fun obsBuilder1611MatchesPythonAndDecidesAccurately() {
        val builder = ObsBuilder1611(tables)
        val modelBytes = File(assets, OnnxBattlePolicy.BUNDLED_MODEL).readBytes()

        OnnxBattlePolicy(modelBytes).use { policy ->
            val decider = AiBattleDecider(tables, policy)
            var sameActions = 0
            var totalActions = 0
            var totalDims = 0
            var closeDims = 0

            for (case in suite.cases) {
                val state = case.state.load()
                val actual = builder.build(state)
                assertEquals(ObsBuilder1611.SIZE, actual.size)

                // First 338 dims must be 100% identical to Python
                for (i in 0 until ObsBuilder338.SIZE) {
                    val diff = abs(case.obs[i] - actual[i])
                    assertTrue(diff < 1e-5f, "${case.name}: base338[$i] got ${actual[i]} expected ${case.obs[i]}")
                }

                // Track rich 1273-dim alignment
                for (i in ObsBuilder338.SIZE until ObsBuilder1611.SIZE) {
                    totalDims++
                    if (abs(case.obs[i] - actual[i]) < 1e-3f) closeDims++
                }

                val expectedAction = case.action ?: continue
                val picked = decider.next(state)
                assertTrue(case.mask[picked], "${case.name}: illegal action $picked")
                totalActions++
                if (picked == expectedAction) sameActions++
            }

            val dimPct = 100.0 * closeDims / totalDims
            val actPct = 100.0 * sameActions / totalActions
            println(
                "ObsBuilder1611 parity: $closeDims/$totalDims rich dims within 1e-3 (%.2f%%), "
                    .format(dimPct) +
                    "end-to-end token_v1 action agreement: $sameActions/$totalActions (%.1f%%)".format(actPct),
            )
            assertTrue(dimPct >= 99.5, "Expected >=99.5%% rich dim parity, got %.2f%%".format(dimPct))
            assertEquals(totalActions, sameActions, "Expected 100% end-to-end token_v1 action agreement")
        }
    }

    private fun CaseState.load(): AiBattleState {
        val craftEssences = (front + reserve).map { ally -> ally.ce?.let { tables.craftEssences.getValue(it) } }
        val servants = (front + reserve).map { assertNotNull(tables.find("${it.id}")) }
        val starting = startingBuffs(servants.zip(craftEssences))
        val allies = (front + reserve).mapIndexed { i, ally -> ally.load(servants[i], craftEssences[i], starting[i]) }

        return AiBattleState(
            front = allies.take(front.size),
            reserve = allies.drop(front.size),
            enemies = enemies,
            target = target,
            hand = hand,
            turn = turn,
            wave = wave,
            waves = waves,
            mysticCode = mysticCode?.let { tables.mysticCodes.getValue(it) },
            masterCooldowns = masterCooldowns,
            field = field,
            selected = selected.map {
                if (it < ActionMask56.NPS) {
                    CommandCard.Face.list[it - ActionMask56.CARDS]
                } else {
                    CommandCard.NP.list[it - ActionMask56.NPS]
                }
            },
            targetSwitched = targetSwitched,
            orderChangeAllowed = orderChangeAllowed,
            unassignedStars = unassignedStars,
            isOver = isOver,
            remainingWavesHp = remainingWavesHp,
            nextWaveEnemyCount = nextWaveEnemies,
        )
    }

    private fun CaseAlly.load(servant: ServantInfo, craftEssence: CraftEssenceInfo?, starting: List<Buff>): AllyState {
        val ally = AllyState(
            servant = servant,
            hp = hp,
            np = np,
            cooldowns = cooldowns,
            buffs = buffs ?: starting,
            craftEssence = craftEssence,
            npLevel = npLevel,
            skillLevels = skillLevels,
            npInUse = npInUse,
        )
        return ally.copy(maxHp = maxHp ?: ally.maxHp, atk = atk ?: ally.atk)
    }

    @Serializable
    private class Suite(@SerialName("model_sha256") val modelSha256: String, val cases: List<Case>)

    @Serializable
    private class Case(
        val name: String,
        val state: CaseState,
        val obs: List<Float>,
        val mask: List<Boolean>,
        val action: Int? = null,
        val confidence: Float = 0f,
    )

    @Serializable
    private class CaseState(
        @SerialName("over") val isOver: Boolean,
        val turn: Int,
        val wave: Int,
        val waves: Int,
        @SerialName("unassigned_stars") val unassignedStars: Int,
        val field: Set<String>,
        val front: List<CaseAlly>,
        val reserve: List<CaseAlly>,
        val enemies: List<EnemyState>,
        val target: Int,
        @SerialName("target_switched") val targetSwitched: Boolean,
        @SerialName("mystic_code") val mysticCode: String?,
        @SerialName("master_cooldowns") val masterCooldowns: List<Int>,
        @SerialName("order_change_allowed") val orderChangeAllowed: Boolean,
        val hand: List<HandCard>,
        val selected: List<Int>,
        @SerialName("remaining_waves_hp") val remainingWavesHp: List<Int> = emptyList(),
        @SerialName("next_wave_enemies") val nextWaveEnemies: Int = 0,
    )

    @Serializable
    private class CaseAlly(
        val id: Int,
        val ce: String? = null,
        val hp: Int,
        @SerialName("max_hp") val maxHp: Int? = null,
        val atk: Int? = null,
        val np: Double,
        @SerialName("np_level") val npLevel: Int = 1,
        @SerialName("np_in_use") val npInUse: Int = 0,
        val cooldowns: List<Int>,
        @SerialName("skill_levels") val skillLevels: List<Int> = listOf(10, 10, 10),
        val buffs: List<Buff>? = null,
    )
}
