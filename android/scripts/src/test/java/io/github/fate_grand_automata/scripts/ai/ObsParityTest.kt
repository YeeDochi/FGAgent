package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * The model's input and the legal actions have to be the same here as in FGAgent, where these battles come from
 * (`python scripts/export_android_tables.py`).
 *
 * Set the environment variables `AI_TABLES` and `OBS_PARITY_CASES` to check other files than the ones in the repo.
 */
class ObsParityTest {
    private val tables = ServantTables.parse(
        File(System.getenv("AI_TABLES") ?: "../app/src/main/assets/ai/fgo_android_tables.json").readText(),
    )
    private val cases = Json.decodeFromString<Cases>(
        File(System.getenv("OBS_PARITY_CASES") ?: "src/test/resources/ai/obs_parity_cases.json").readText(),
    ).cases

    @Test
    fun sameInputAsPython() {
        val builder = ObsBuilder338(tables)
        var largest = 0f

        for (case in cases) {
            val obs = builder.build(case.state.load())
            assertEquals(case.obs.size, obs.size)

            for ((i, expected) in case.obs.withIndex()) {
                val difference = abs(expected - obs[i])
                assertTrue(difference < TOLERANCE, "${case.name}: input $i is ${obs[i]} instead of $expected")
                largest = maxOf(largest, difference)
            }
        }

        println("${cases.size} battles, largest difference of an input: $largest")
    }

    @Test
    fun sameLegalActionsAsPython() {
        for (case in cases) {
            assertContentEquals(case.mask.toBooleanArray(), ActionMask56.build(case.state.load()), case.name)
        }

        println("${cases.size} battles, all ${cases.sumOf { it.mask.size }} actions are the same")
    }

    /** The whole way: state, input and legal actions, model. `policy_parity_cases.json` has what Python picks. */
    @Test
    fun sameActionsAsPython() {
        val json = Json { ignoreUnknownKeys = true }
        val picks = json.decodeFromString<Picks>(
            File("src/test/resources/ai/policy_parity_cases.json").readText(),
        ).cases.associate { it.name to it.action }

        OnnxBattlePolicy.load(null) {
            File("../app/src/main/assets", OnnxBattlePolicy.BUNDLED_V9_MODEL).inputStream()
        }.use { policy ->
            val decider = AiBattleDecider(tables, policy)

            for (case in cases.filter { it.name in picks }) {
                val action = decider.next(case.state.load())
                assertEquals(picks[case.name], action, case.name)
                assertTrue(case.mask[action], case.name)
            }
        }
        assertTrue(picks.isNotEmpty())
    }

    @Test
    fun tokenV1DecidesLegallyOnAllBattles() {
        val builder1611 = ObsBuilder1611(tables)
        OnnxBattlePolicy.load(null) { File("../app/src/main/assets", it).inputStream() }.use { policy ->
            assertEquals(ObsBuilder1611.SIZE, policy.obsSize)
            val decider = AiBattleDecider(tables, policy)
            for (case in cases.filter { !it.state.isOver }) {
                val state = case.state.load()
                val obs1611 = builder1611.build(state)
                assertEquals(ObsBuilder1611.SIZE, obs1611.size)
                assertTrue(obs1611.all { it.isFinite() }, "${case.name}: non-finite obs1611")
                val action = decider.next(state)
                assertTrue(case.mask[action], "${case.name}: illegal action $action")
            }
        }
    }

    @Test
    fun findsServants() {
        assertEquals(284, tables.find("Castoria")?.collectionNo)
        assertEquals(284, tables.find("altria_caster")?.collectionNo)
        assertEquals("Altria Caster", tables.find("284")?.name)
        assertEquals("Altria Caster", tables.find("altria-caster")?.name)
        assertNull(tables.find("nobody"))
        for (servant in tables.servants) assertEquals(servant, tables.find("${servant.id}"))
    }

    @Test
    fun classAdvantages() {
        assertEquals(2.0, tables.classAdvantage("saber", "lancer"))
        assertEquals(0.5, tables.classAdvantage("saber", "archer"))
        assertEquals(1.0, tables.classAdvantage("saber", "a class of the future"))
    }

    private fun CaseState.load(): AiBattleState {
        val craftEssences = (front + reserve).map { ally -> ally.ce?.let { tables.craftEssences.getValue(it) } }
        val servants = (front + reserve).map { assertNotNull(tables.find("${it.id}")) }
        // At the start of a battle, the buffs aren't in the file: the tables have to be enough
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
    private class Picks(val cases: List<Pick>)

    @Serializable
    private class Pick(val name: String, val action: Int)

    @Serializable
    private class Cases(val cases: List<Case>)

    @Serializable
    private class Case(val name: String, val state: CaseState, val obs: List<Float>, val mask: List<Boolean>)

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
        /** Numbers of the actions that picked them */
        val selected: List<Int>,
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

    private companion object {
        const val TOLERANCE = 1e-5f
    }
}
