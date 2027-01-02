package io.github.fate_grand_automata.scripts.ai.trismegistus.v3

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.ai.NetFiles
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.contract.Revival
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.MissionBook
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedMaterials
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.mockk.every
import io.mockk.mockk
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.jsonPrimitive
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertTrue

/**
 * What the training of Trismegistus v3 saw of some accounts, and what the net said there. If this fails after a change there, run
 * `python scripts/export_v3_tables.py` in FGAgent again, with and without `--cases`.
 */
class CurriculumParityTest {
    /** @param servants see `_case` in the script. @param sources the best quest for each slot, and how often */
    @Serializable
    private class Case(
        val name: String,
        val servants: List<List<Int>>,
        val limit: Int,
        val qp: Int,
        val embers: Int,
        val items: List<Int>,
        val battle: String,
        val upcoming: List<String>,
        val isWon: Boolean,
        val mayRaise: Boolean,
        val wars: Set<Int>?,
        val losses: Int,
        val defeats: Int,
        val obs: List<Float>,
        val mask: List<Int>,
        val action: Int,
        val step: JsonArray,
        val sources: List<JsonArray?>,
    )

    @Serializable
    private class Cases(val items: List<String>, val cases: List<Case>)

    private val samples = Json.decodeFromString<Cases>(
        File("src/test/resources/ai/trismegistus_v3_cases.json").readText(),
    )
    private val book = MissionBook(asset("quests/missions.json").readText())
    private val atlas = QuestAtlas(asset("quests/free_quests.json").readText())
    private val tables = CurriculumTables.parse(asset(CurriculumTrismegistus.TABLES).readText())
    private val decks = mockk<DeckFiles> {
        every { deckBook } returns Decks.book
        every { deckStories } returns Decks.stories
        every { growthCosts } returns GrowthCosts.parse(asset("account/costs.json").readText())
    }
    private val nets = NetFiles(
        { asset(it).inputStream() },
        chosen = { if (it == AiModel.Growth) V3 else BundledModel.usual(it) },
    )

    private fun asset(path: String) = File("../app/src/main/assets/$path")

    private fun newModel() = CurriculumTrismegistus.slot(
        ModelParts(
            nets,
            mockk<AiFiles> { every { missions.book } returns book },
            decks,
            mockk { every { catalog } returns AccountSamples.catalog },
        ),
    )

    private fun account(case: Case) = Account(
        servants = case.servants.map { row ->
            OwnedServant(
                number = row[0],
                level = row[1],
                maxLevel = row[2],
                np = row[3],
                skills = row.subList(5, 8),
                lockedSkills = row.drop(8),
                details = ServantDetails(fouAtk = row[4]),
            )
        },
        items = samples.items.zip(case.items) { key, count -> OwnedItem(key, count) },
        qp = case.qp.toLong(),
        materials = OwnedMaterials(embers = mapOf("4*/ALL" to case.embers)),
        partyLimit = case.limit,
    )

    private fun question(case: Case) = NextQuestion(
        account(case),
        Decks.quest(case.battle),
        wonIn = if (case.isWon) 5 else null,
        losses = case.losses,
        wasLost = case.defeats > 0,
        friends = emptyList(),
        mayRaise = case.mayRaise,
        mayUseMaterials = case.mayRaise,
        ahead = case.wars?.let {
            Ahead(book.daily + atlas.quests(it), setOf(DailyQuest.Kind.Embers, DailyQuest.Kind.Qp))
        },
        defeats = case.defeats,
        upcoming = case.upcoming.map(Decks::quest),
    )

    private fun view(question: NextQuestion) = CurriculumView(question, tables, decks, book.daily)

    private fun List<Any?>.texts() = map { it.toString() }

    private val FarmQuest.id
        get() = when (this) {
            is FarmQuest.Free -> "${quest.id}"
            is FarmQuest.Daily -> "$className $level"
        }

    /** As in the file */
    private fun NextStep.parts() = when (this) {
        NextStep.Fight -> listOf("Fight")

        is NextStep.RaiseLevel -> listOf("RaiseLevel", servant)

        is NextStep.Ascend -> listOf("Ascend", servant)

        is NextStep.RaiseSkill -> listOf("RaiseSkill", servant, skill)

        is NextStep.Collect -> listOf("Collect", quest.id, times)

        is NextStep.Farm -> if (classes.isEmpty()) {
            listOf(
                "Farm",
                kind,
            )
        } else {
            listOf("Farm", kind, maxLevel, classes.first())
        }

        else -> error("The net does not know $this")
    }.texts()

    @TestFactory
    fun `the same numbers and answers`() = samples.cases.mapIndexed { i, case ->
        dynamicTest("$i ${case.name} ${case.step}") {
            val question = question(case)
            val view = view(question)
            val numbers = view.observation()

            assertEquals(CurriculumView.OBS_SIZE, case.obs.size)
            val wrong = case.obs.indices.filter { abs(case.obs[it] - numbers[it]) > TOLERANCE }
            assertTrue(
                wrong.isEmpty(),
                wrong.joinToString {
                    "number $it is ${numbers[it]} instead of ${case.obs[it]}"
                },
            )
            assertEquals(case.mask, view.mask().indices.filter { view.mask()[it] })
            CurriculumNet(asset(CurriculumTrismegistus.MODEL).readBytes()).use {
                assertEquals(case.action, it.decide(numbers, view.mask()))
            }
            assertEquals(case.step.map { it.jsonPrimitive.content }, newModel().next(question).step.parts())
        }
    }

    /** Also where the net wants something else */
    @TestFactory
    fun `the same quests for materials`() = samples.cases.filter { it.wars != null }.mapIndexed { i, case ->
        dynamicTest("$i ${case.name}") {
            val view = view(question(case))
            case.sources.forEachIndexed { slot, source ->
                if (source == null) {
                    assertFailsWith<IllegalArgumentException> { view.step(COLLECT + slot) }
                } else {
                    val step = assertIs<NextStep.Collect>(view.step(COLLECT + slot))
                    assertEquals(source.map { it.jsonPrimitive.content }, listOf(step.quest.id, step.times).texts())
                }
            }
        }
    }

    // -- the contract -----------------------------------------------------------------------------
    private fun checked(model: CurriculumTrismegistus) =
        CheckedModels(CurrentModels(battles = { mockk() }, parties = { mockk() }, growth = { model }))

    /** Whatever the player allows, and whatever the net would like to do then */
    @Test
    fun `every action that is offered passes the checks`() {
        val questions = samples.cases.map(::question).flatMap { question ->
            listOf(true, false).flatMap { raise ->
                listOf(true, false).map { question.copy(mayRaise = raise, mayUseMaterials = it) }
            }
        } +
            samples.cases.map(::question).filter {
                it.ahead != null
            }.map { it.copy(ahead = Ahead(emptyList(), emptySet())) }

        for (question in questions) {
            val view = view(question)
            val mask = view.mask()
            assertTrue(mask.any { it })
            for (action in mask.indices.filter { mask[it] }) {
                val step = view.step(action)
                val models = CheckedModels(FakeModels(next = { step }))
                assertEquals(step, models.next(question).step)
            }
            checked(newModel()).next(question)
        }
    }

    /** The fight would mean that nothing more can be done, although levels and embers may be left. */
    @Test
    fun `materials that are too hard to get are not taken for the fight`() {
        // Only free quests drop them, and none is easy enough
        val ahead = samples.cases.map(::question).mapNotNull { question ->
            question.ahead?.let { all ->
                question.copy(ahead = Ahead(all.quests.filterIsInstance<FarmQuest.Free>(), all.dailies))
            }
        }
        var tooHard = 0
        for (question in ahead) {
            val view = CurriculumView(question, tables, decks, book.daily) { false }
            // Whatever materials it can have, then anything else, and the fight in the end
            val asked = mutableListOf<Int>()
            val step = view.best { _, mask ->
                val open = mask.indices.filter { mask[it] }
                val action = open.find { it in COLLECT until COLLECT + 12 } ?: open.last()

                action.also { asked += it }
            }
            if (step == NextStep.Fight) assertEquals(0, asked.last(), "It was not what the net wanted")
            tooHard += asked.size - 1
        }
        assertTrue(tooHard > 0, "No sample has such materials, so this shows nothing")
    }

    private fun allowedSteps(question: NextQuestion) =
        view(question).run { mask().indices.filter { mask()[it] }.map(::step) }

    @Test
    fun `after a win only raising, and nothing if nothing is allowed`() {
        val won = question(samples.cases.first { it.isWon && it.mayRaise })
        assertTrue(allowedSteps(won).none { it is NextStep.Farm || it is NextStep.Collect })
        // The defeats were in the battle that is over
        assertContentEquals(view(won).observation(), view(won.copy(defeats = 4, losses = 3)).observation())

        assertEquals(listOf(NextStep.Fight), allowedSteps(won.copy(mayRaise = false, mayUseMaterials = false)))
        assertEquals(NextStep.Fight, newModel().next(won.copy(mayRaise = false, mayUseMaterials = false)).step)
    }

    @Test
    fun `skills stay below 10, and locked ones and those that were never read as they are`() {
        val rich = question(samples.cases.first { it.name.startsWith("stage 0") })
        fun with(change: OwnedServant.() -> OwnedServant) = allowedSteps(
            rich.copy(
                account = rich.account.run {
                    copy(servants = servants.map(change))
                },
            ),
        ).filterIsInstance<NextStep.RaiseSkill>()

        assertTrue(
            with {
                copy(skills = listOf(8, 8, 8), lockedSkills = listOf(3))
            }.map { it.skill }.toSet() == setOf(1, 2),
        )
        assertEquals(emptyList(), with { copy(skills = listOf(9, 10, 9)) })
        assertEquals(emptyList(), with { copy(unread = setOf(AccountValue.Skills)) })
    }

    private val defeat = question(samples.cases.first { it.defeats > 0 && it.wars == null })

    @Test
    fun `summons only when nothing that is allowed is left`() {
        val stuck = defeat.copy(losses = 3, defeats = 3, mayRaise = false, mayUseMaterials = false)

        assertEquals(NextStep.GiveUp(isForbidden = true), newModel().next(stuck).step)
        assertEquals(NextStep.Summon(), checked(newModel()).next(stuck.copy(summon = SummonKind.FriendPoints)).step)
        assertEquals(NextStep.Fight, newModel().next(stuck.copy(losses = 2, summon = SummonKind.FriendPoints)).step)
        assertTrue(
            newModel().next(
                defeat.copy(losses = 3, defeats = 3, summon = SummonKind.FriendPoints),
            ).step !is NextStep.Summon,
        )
    }

    @Test
    fun `Saint Quartz is only for somebody who helps`() {
        val open = defeat.copy(summon = SummonKind.SaintQuartz)
        val own = defeat.account.servants.take(2).map { it.number }
        assertEquals(
            NextStep.GiveUp(isForbidden = false),
            checked(newModel()).next(open.copy(banners = listOf(own))).step,
        )

        val beginner = open.copy(
            battle = Decks.quest("1000413/5"),
            account = Account(listOf(OwnedServant(1, 20, 40), OwnedServant(6, 30, 50))),
        )
        val step = checked(newModel()).next(beginner.copy(banners = listOf(listOf(1), listOf(59)))).step
        assertEquals(NextStep.Summon(listOf(59)), step)
    }

    @Test
    fun `no answer about a lost battle that could go on, or without anybody it knows`() {
        val models = checked(newModel())

        assertFailsWith<NoAnswerException> { models.next(defeat.copy(revival = Revival(1, null))) }
        assertFailsWith<NoAnswerException> { models.next(defeat.copy(account = Account(listOf(OwnedServant(99_999))))) }
    }

    /** [io.github.fate_grand_automata.scripts.fgagent.growth.Comeback] asks once before it withdraws, and then twelve times. */
    @Test
    fun `it fights before the harness gives up`() {
        // Nobody is left to raise, and it farms for ever
        val poor = question(samples.cases.first { it.step.first().jsonPrimitive.content == "Farm" && it.wars == null })
        val model = newModel()

        val steps = List(13) { model.next(poor).step }
        assertTrue(steps.dropLast(1).none { it == NextStep.Fight })
        assertEquals(NextStep.Fight, steps.last())
        assertTrue(model.next(poor.copy(defeats = poor.defeats + 1)).step != NextStep.Fight)
    }

    // -- what the app has ---------------------------------------------------------------------------

    /** Battles that want certain servants were never shown to it. */
    @Test
    fun `battles that it does not know are passed over`() {
        val strange = listOf(Decks.quest("1000001/1"))

        assertContentEquals(
            view(defeat).observation(),
            view(defeat.copy(upcoming = strange + defeat.upcoming)).observation(),
        )
    }

    @Test
    fun `embers count as those of four stars`() {
        assertEquals(1, tables.embers(mapOf("3*/ALL" to 5)))
        assertEquals(3 + 1 + 1, tables.embers(mapOf("5*/SABER" to 1, "4*/ALL" to 1, "3*/ALL" to 2, "2*/ALL" to 3)))
    }

    /** Whom it doesn't know can't be raised, but the others can. */
    @Test
    fun `unknown servants are left out`() {
        val account = defeat.account.copy(servants = listOf(OwnedServant(99_999, 90, 90)) + defeat.account.servants)

        assertContentEquals(view(defeat).observation(), view(defeat.copy(account = account)).observation())
    }

    // -- the file ---------------------------------------------------------------------------------
    @Test
    fun `it is told apart from the model before it`() {
        val (before, now) = listOf(NetFiles.GROWTH, CurriculumTrismegistus.MODEL).map { asset(it).readBytes() }

        CurriculumTrismegistus.open(now).close()
        assertFailsWith<IllegalArgumentException> { CurriculumTrismegistus.open(before) }
        assertFailsWith<IllegalArgumentException> { BundledModel.Trismegistus.format.open(now) }
        CurriculumTrismegistus.check(nets)
        newModel().prepare()
    }

    private companion object {
        const val TOLERANCE = 1e-4
        const val COLLECT = 61
        val V3 = BundledModel("trismegistus_v3", CurriculumTrismegistus.MODEL, CurriculumTrismegistus.Format)
    }
}
