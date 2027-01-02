package io.github.fate_grand_automata.scripts.ai.trismegistus

import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedMaterials
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.growth.Stock
import io.github.fate_grand_automata.scripts.fgagent.growth.withAscension
import io.github.fate_grand_automata.scripts.fgagent.growth.withLevelRaised
import io.github.fate_grand_automata.scripts.fgagent.growth.withSkillRaised
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * What `python -m harness.port_growth` in FGAgent saw of some accounts, and what Trismegistus said there. Run it again if this
 * fails after a change there.
 */
class GrowthParityTest {
    @Serializable
    private class Servant(
        val number: Int,
        val level: Int,
        val maxLevel: Int,
        val np: Int,
        val skills: List<Int>,
        val locked: List<Int>,
    )

    @Serializable
    private class Sample(
        val quest: String,
        val servants: List<Servant>,
        val items: Map<String, Int>,
        val ces: List<JsonArray>,
        val embers: Int,
        val qp: Int,
        val limit: Int?,
        val losses: Int,
        val ap: Int?,
        val apples: Int,
        val materials: Boolean,
        val pickups: List<List<Int>>,
        val candidates: List<Int>,
        val obs: List<Float>,
        val mask: List<Int>,
        val action: Int,
        val name: String,
        val servant: String?,
        val farmLevel: Int,
        val helps: Boolean,
        val isAscension: Boolean,
        val skill: Int?,
        val bestSkills: List<Int?>,
        val classes: List<String>,
        val rated: List<Double>,
    ) {
        fun account() = Account(
            servants = servants.map { OwnedServant(it.number, it.level, it.maxLevel, it.np, it.skills, it.locked) },
            craftEssences = ces.map { (number, full) ->
                val copies = if (full.jsonPrimitive.boolean) 1 else 0
                OwnedCraftEssence(
                    number.jsonPrimitive.int,
                    copies = 1,
                    limitBreaks = 4 * copies,
                    level = 100,
                    fullCopies = copies,
                )
            },
            qp = qp.toLong(),
            materials = OwnedMaterials(embers = mapOf("5*/ALL" to embers)),
            items = items.map { (key, count) -> OwnedItem(key, count) },
        )

        fun facts() = GrowthFacts(losses, ap, apples, materials)
    }

    private val costs = PartyCosts(Catalog.parse(File("../app/src/main/assets/account/catalog.json").readText()))
    private val net = GrowthNet(File("../app/src/main/assets/ai/trismegistus_mlp_v2.onnx").readBytes())
    private val growthCosts = GrowthCosts.parse(File("../app/src/main/assets/account/costs.json").readText())
    private val planner = GrowthPlanner(Decks.book, growthCosts, Decks.net, net)
    private fun limit(limit: Int) = DeckLimit(limit) { servant, ce -> costs.of(servant.number, ce?.number) }

    @TestFactory
    fun `the same advice`() =
        Json.decodeFromString<List<Sample>>(File("src/test/resources/growth/growth.json").readText())
            .mapIndexed { i, sample ->
                dynamicTest("$i ${sample.quest} ${sample.name}") {
                    val quest = Decks.quest(sample.quest)
                    val outlook = planner.outlook(sample.account(), quest, sample.facts(), sample.limit?.let(::limit))
                    val state = outlook.state
                    val numbers = state.observation()

                    assertEquals(sample.candidates, state.candidates.map { it.servant })
                    assertEquals(sample.obs.size, numbers.size)
                    val wrong = sample.obs.indices.filter { abs(sample.obs[it] - numbers[it]) > TOLERANCE }
                    assertTrue(
                        wrong.isEmpty(),
                        wrong.joinToString {
                            "number $it is ${numbers[it]} instead of ${sample.obs[it]}"
                        },
                    )
                    assertEquals(sample.bestSkills, outlook.skills)
                    assertEquals(sample.classes, outlook.classes)
                    assertEquals(sample.mask, state.mask().map { if (it) 1 else 0 })
                    assertEquals(sample.action, net.decide(sample.obs.toFloatArray(), state.mask()))
                    assertEquals(sample.action, net.decide(numbers, state.mask()))

                    val advice = planner.advise(sample.account(), quest, sample.facts(), sample.limit?.let(::limit))
                    assertEquals(sample.name, advice.action.key)
                    assertEquals(sample.servant?.toInt(), advice.servant)
                    assertEquals(sample.farmLevel, advice.farmLevel)
                    assertEquals(sample.helps, advice.helps)
                    assertEquals(sample.isAscension, advice.isAscension)
                    assertEquals(sample.skill, advice.skill)

                    val rated = planner.ratePickups(sample.account(), quest, sample.pickups, sample.limit?.let(::limit))
                    for ((pickup, worth) in sample.pickups.zip(sample.rated)) {
                        assertEquals(worth, rated[pickup] ?: 0.0, TOLERANCE.toDouble(), "$pickup")
                    }
                }
            }

    // -- what it means ------------------------------------------------------------------------------
    private val beginner = Account(
        servants = listOf(OwnedServant(1, 20, 40), OwnedServant(6, 30, 30), OwnedServant(16, 12, 20)),
        materials = OwnedMaterials(embers = mapOf("3*/ALL" to 40)),
        qp = 5_000_000,
    )

    /** Enough for all but the last level of a skill */
    private val rich = beginner.copy(items = growthCosts.all().map { OwnedItem(it, 999) })

    private fun advice(action: Int, facts: GrowthFacts = GrowthFacts(), account: Account = beginner) =
        GrowthPlanner(Decks.book, growthCosts, Decks.net) { _, _ -> action }
            .advise(account, Decks.quest("camelot_gawain"), facts)

    private fun GrowthCosts.all() = beginner.servants
        .flatMap { servant ->
            (0..3).mapNotNull { ascension(servant.number, it) } + (1..9).mapNotNull { skill(servant.number, it) }
        }
        .flatMap { it.items.keys }
        .distinct()

    @Test
    fun `an ascension is only possible with its materials`() {
        val number = beginner.servants[1].number
        val without = advice(0).state
        val with = advice(0, account = rich).state
        val notAllowed = advice(0, GrowthFacts(mayUseMaterials = false), rich).state
        val slot = without.candidates.indexOfFirst { it.servant == number }

        assertFalse(without.mask()[1 + slot])
        assertFalse(without.mask()[13 + slot])
        assertTrue(with.mask()[1 + slot])
        assertTrue(with.mask()[13 + slot])
        assertFalse(notAllowed.mask()[1 + slot] || notAllowed.mask()[13 + slot])
        assertTrue(advice(1 + slot, account = rich).isAscension)
        assertNull(advice(1 + slot, account = rich).skill)
        val skill = advice(13 + slot, account = rich)
        assertTrue(skill.skill in 1..3 && !skill.isAscension)
    }

    @Test
    fun `what an enhancement takes is gone from the account`() {
        val servant = beginner.servants[1].copy(lockedSkills = listOf(2, 3), skills = listOf(1, 1, 1))
        val account = rich.copy(servants = listOf(servant))
        val ascension = growthCosts.ascension(servant.number, 0)!!
        val after = account.withAscension(servant.number, 70, ascension)

        assertEquals(40, account.withAscension(servant.number, 70, ascension).servants[0].maxLevel)
        assertEquals(listOf(3), after.servants[0].lockedSkills)
        assertEquals(account.qp!! - ascension.qp, after.qp)
        for ((key, count) in ascension.items) assertEquals(999 - count, after.items.first { it.key == key }.count)

        val raised = account.withLevelRaised(servant.number, 30, 1234)
        assertEquals(30 to 1234L, raised.servants[0].level to raised.qp)

        val skill = growthCosts.skill(servant.number, 1)!!
        assertEquals(listOf(1, 2, 1), account.withSkillRaised(servant.number, 2, skill).servants[0].skills)
        assertFalse(Stock(account).has(growthCosts.skill(servant.number, 9)))
        assertNull(growthCosts.skill(servant.number, 10))
    }

    @Test
    fun `every action has a meaning`() {
        assertEquals(GrowthAction.Fight, advice(0).action)
        assertNull(advice(0).servant)
        assertEquals(GrowthAction.LevelUp, advice(1).action)
        assertEquals(GrowthAction.SkillUp, advice(13, account = rich).action)
        assertEquals(
            listOf(GrowthAction.FarmEmbers, GrowthAction.FarmQp, GrowthAction.FarmMaterials),
            listOf(25, 26, 27).map { advice(it).action },
        )
        // These are known to the model, but never offered
        for (action in 28 until GrowthState.ACTIONS) {
            assertFalse(advice(0, account = rich).state.mask()[action])
            assertFailsWith<IllegalArgumentException> { advice(action) }
        }
    }

    @Test
    fun `after three losses it does something else than fight, if it can`() {
        assertFalse(advice(0, GrowthFacts(losses = 3)).state.mask()[0])
        assertTrue(advice(0, GrowthFacts(losses = 2)).state.mask()[0])
        val nothingLeft = beginner.copy(qp = 0)
        val state =
            planner.outlook(nothingLeft, Decks.quest("camelot_gawain"), GrowthFacts(losses = 3, ap = 0), null).state
        assertEquals(listOf(0), state.mask().indices.filter { state.mask()[it] })
    }

    @Test
    fun `another model is refused`() {
        assertFailsWith<IllegalArgumentException> {
            GrowthNet(File("../app/src/main/assets/ai/deck_net.onnx").readBytes())
        }
        assertFailsWith<IllegalArgumentException> { planner.advise(Account(), Decks.quest("camelot_gawain")) }
    }

    private companion object {
        const val TOLERANCE = 3e-4f
    }
}
