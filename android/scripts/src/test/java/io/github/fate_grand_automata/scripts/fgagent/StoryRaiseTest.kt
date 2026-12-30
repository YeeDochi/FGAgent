package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.IScriptMessages
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseWalk
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback.End
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.fgagent.growth.RaiseGame
import io.github.fate_grand_automata.scripts.fgagent.growth.Raising
import io.github.fate_grand_automata.scripts.fgagent.growth.RaisingGame
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Pattern
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkConstructor
import io.mockk.unmockkConstructor
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What becomes of a run if the account has somebody whom the game does not have, or not like that */
class StoryRaiseTest {
    /** As it is saved */
    private var known = Account(listOf(FIRST, OTHER))

    /** What the short scan finds. It removes nobody. */
    private var onRead: (Account) -> Account = { it }

    /** Whether the game has a card like the one in the account */
    private var isThere: (OwnedServant) -> Boolean = { true }
    private var isRefused = false

    private val accounts = mockk<AccountFiles> {
        every { account() } answers { known }
        every { save(any()) } answers { known = firstArg() }
    }

    /** For all who ask the models in one run */
    private lateinit var missing: MissingServants
    private var isMissing = false
    private val tried = mutableListOf<Int>()
    private val log = mutableListOf<String>()

    @BeforeEach
    fun replaceScreens() {
        mockkConstructor(*WALKS)
        every { anyConstructed<WithdrawWalk>().leave() } answers { }
        every { anyConstructed<TerminalWalk>().open() } answers { }
        every { anyConstructed<RaiseWalk>().raise(any(), any()) } answers { enhance(firstArg()) }
        every { anyConstructed<RaiseWalk>().raiseSkill(any(), any(), any(), any()) } answers { enhance(firstArg()) }
        every { anyConstructed<RaiseWalk>().ascend(any(), any(), any()) } answers { enhance(firstArg()) }
        every { anyConstructed<RaiseWalk>().raised(any(), any()) } returns (RAISED to 0)
        every { anyConstructed<RaiseWalk>().isMissing } answers { isMissing }
    }

    @AfterEach
    fun restoreScreens() = unmockkConstructor(*WALKS)

    private fun enhance(servant: Int): Boolean {
        tried += servant
        isMissing = !isThere(known.servants.first { it.number == servant })

        return !isMissing && !isRefused
    }

    /** Raises everybody a little, one after the other. @param step for the first one */
    private fun models(step: NextStep = NextStep.RaiseLevel(FIRST.number)) = FakeModels(
        next = { question ->
            when (val next = question.account.servants.firstOrNull { it.level < RAISED }?.number) {
                null -> NextStep.Fight
                FIRST.number -> step
                else -> NextStep.RaiseLevel(next)
            }
        },
    )

    private fun story(models: FakeModels): StoryComeback {
        val picture = mockk<Pattern> { every { pixels() } returns PICTURE }
        val api = mockk<IFgoAutomataApi>(relaxUnitFun = true) {
            every { prefs } returns mockk<IPreferences>(relaxed = true) {
                every { storyMaxDefeats } returns 3
                every { storyRaises } returns true
                every { storyMaterials } returns true
            }
            every { messages } returns mockk<IScriptMessages> {
                every { log(any()) } answers {
                    this@StoryRaiseTest.log += (firstArg<ScriptLog>() as ScriptLog.FgAgent).text
                }
            }
            every { images } returns mockk<IImageLoader> { every { get(any(), any()) } returns picture }
        }

        missing = MissingServants(accounts)

        return StoryComeback(
            api,
            screen = mockk(relaxed = true),
            accounts,
            scanner = mockk<AccountScanner>(relaxUnitFun = true) {
                every { readers } returns mockk(relaxed = true)
                every { readChanges() } answers { known = onRead(known) }
            },
            decks = mockk<DeckFiles> {
                every { deckBook } returns Decks.book
                every { deckStories } returns Decks.stories
                every { growthCosts } returns COSTS
            },
            parties = mockk<StoryParties>(relaxUnitFun = true) {
                every { isChosen } returns true
                every { wasLost(any()) } returns true
                every { friends } returns emptyList()
            },
            menu = mockk(),
            help = mockk(),
            notes = mockk(),
            CheckedModels(models),
            missing,
        )
    }

    /** Like that of [AiRaise], but with nothing to farm */
    private class Round(private val story: StoryComeback) :
        RaisingGame,
        RaiseGame by story {
        override fun quests() = emptyList<FarmQuest>()
        override fun readAccount() = Unit
        override fun goals() = listOf(BATTLE.key)
        override fun ask(battle: String, ahead: Ahead) = story.ask(battle, ahead)
        override fun open(quest: FarmQuest) = false
    }

    @Test
    fun `whoever is not in the game does not keep the others from being raised after a defeat`() {
        isThere = { it.number != FIRST.number }
        val steps = listOf(
            NextStep.RaiseLevel(FIRST.number),
            NextStep.Ascend(FIRST.number),
            NextStep.RaiseSkill(FIRST.number, 1),
        )
        for (step in steps) {
            known = Account(listOf(FIRST, OTHER))
            tried.clear()
            log.clear()
            val models = models(step)
            val story = story(models)

            assertNull(story.onDefeat(BATTLE))
            assertNull(story.prepare(), "$step")
            assertEquals(listOf(FIRST.number, OTHER.number), tried, "$step")
            // Only the models don't hear of the first one any more: a filter of the game may hide the card
            assertEquals(listOf(FIRST, OTHER.copy(level = RAISED)), known.servants)
            assertEquals(listOf(OTHER.number), (models.asked.last() as NextQuestion).account.servants.map { it.number })
            // Nor when the party is chosen
            assertEquals(listOf(OTHER.number), missing.present().servants.map { it.number })
            assertEquals(1, log.count { "No.${FIRST.number} Lv.${FIRST.level} is not in the list" in it }, "$log")
        }
    }

    @Test
    fun `nor after a win`() {
        isThere = { it.number != FIRST.number }
        val story = story(models())
        for (raised in listOf(listOf(FIRST.number, OTHER.number), emptyList())) {
            tried.clear()
            story.onWin(BATTLE, turns = 3)
            assertTrue(story.isGrowing)
            story.grow()

            // The next time in the same run the first one is not even looked for
            assertEquals(raised, tried)
        }
    }

    @Test
    fun `nor before a battle is tried`() {
        isThere = { it.number != FIRST.number }
        val raising = Raising(Round(story(models())))

        assertFalse(raising.openNext())
        assertEquals(listOf(FIRST.number, OTHER.number), tried)
        assertEquals(1, raising.raised)
    }

    /** Whoever the player has already would count as new, and Saint Quartz would go for them. */
    @Test
    fun `nobody is left out when a banner is chosen`() {
        isThere = { it.number != FIRST.number }
        val models = models()
        val story = story(models)
        assertNull(story.onDefeat(BATTLE))
        assertNull(story.prepare())

        val cases = listOf(null to listOf(OTHER), listOf(listOf(FIRST.number)) to listOf(FIRST, OTHER))
        for ((banners, servants) in cases) {
            story.ask(
                BATTLE.key,
                wonIn = null,
                losses = 0,
                mayRaise = true,
                mayUseMaterials = true,
                SummonKind.SaintQuartz,
                banners,
            )
            val asked = models.asked.last() as NextQuestion
            assertEquals(banners, asked.banners)
            assertEquals(servants.map { it.number }, asked.account.servants.map { it.number })
        }
    }

    /** The player has raised the servant by hand. */
    @Test
    fun `whoever has another level than was thought is raised all the same`() {
        isThere = { it.level != FIRST.level || it.number != FIRST.number }
        onRead = { it.withFirst(FIRST.copy(level = 22)) }
        val story = story(models())

        assertNull(story.onDefeat(BATTLE))
        assertNull(story.prepare())
        assertEquals(listOf(FIRST.number, FIRST.number, OTHER.number), tried)
    }

    /** The game is only searched for the number and the level, so the card would be missing again, and that ends all raising. */
    @Test
    fun `anything else that is new about a missing servant changes nothing`() {
        isThere = { it.number != FIRST.number }
        onRead = { it.withFirst(FIRST.copy(np = 2)) }
        val story = story(models())

        assertNull(story.onDefeat(BATTLE))
        assertNull(story.prepare())
        assertEquals(listOf(FIRST.number, OTHER.number), tried)
        assertEquals(2, known.servants.first().np)
    }

    private fun Account.withFirst(new: OwnedServant) = copy(servants = servants.map { if (it == FIRST) new else it })

    @Test
    fun `it still ends if the card is there and the game does not raise it`() {
        isRefused = true
        val story = story(models())

        assertNull(story.onDefeat(BATTLE))
        assertEquals(End.RaiseFailed, story.prepare())
        assertEquals(listOf(FIRST.number, FIRST.number), tried)
    }

    private companion object {
        /** The level that everybody gets to here */
        const val RAISED = 25
        val FIRST = OwnedServant(2, 20, 50)
        val OTHER = OwnedServant(11, 20, 40)
        val BATTLE = StoryBattle(Decks.stories.wars.first().battles.first().key, "", emptySet(), emptyList())
        val COSTS = GrowthCosts.parse(File("../app/src/main/assets/account/costs.json").readText())
        val WALKS = arrayOf(WithdrawWalk::class, TerminalWalk::class, RaiseWalk::class)

        /** Only so that the readers can be made. Nobody looks for it. */
        val PICTURE = AccountSamples.pictures("card_digits").values.first()
    }
}
