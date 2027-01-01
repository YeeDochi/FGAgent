package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs

class AiFarmTest {
    private enum class At(vararg val images: Images) {
        Menu(Images.Menu),
        Supports,
        Battle,
        Defeat(Images.Withdraw),
        Results(Images.Result),
        Reward(Images.QuestReward),
        Card(Images.CEDetails),
        Drops(Images.MatRewards),
        Repeat(Images.Repeat),
        OutOfAp(Images.Stamina),
    }

    /**
     * A quest of one battle.
     *
     * @param ap how often it can be started again
     * @param after what comes after the results of each battle
     * @param loses the number of the battle that is lost, from 1
     */
    private inner class Game(
        times: Int,
        private var ap: Int = 99,
        private var at: At = At.Supports,
        private val after: (battle: Int) -> List<At> = { listOf(At.Drops, At.Repeat) },
        private val loses: Int? = null,
    ) {
        val seen = mutableListOf(at)
        private val screens = FakeScreens()
        private val coming = ArrayDeque<At>()
        private var battles = 0
        private val battle = FakeBattle(size = 3)

        private fun go(to: At) {
            at = to
            seen += to
        }

        private val battleGame = mockk<LiveBattleGame>(relaxUnitFun = true) {
            every { look() } answers { battle.look() }
            every { members() } answers { battle.members() }
            every { atk() } answers { battle.atk() }
            every { isSameWave() } returns true
            every { smallHand() } answers { battle.smallHand() }
            every { openCards() } answers { battle.openCards() }
            every { readyNps() } returns emptySet()
            every { buffIcons() } returns null
            every { attack(any()) } answers {
                battle.attack(firstArg())
                battles++
                coming.clear()
                coming += after(battles)
                go(if (battles == loses) At.Defeat else At.Results)
            }
        }

        val help = mockk<QuestHelp>(relaxUnitFun = true) {
            every { apples } returns 0
            every { rewards } returns null
            every { eat() } returns false
            every { closeRefill() } answers { go(At.Menu) }
        }

        private val prefs = screens.prefs.apply {
            every { battleTimes } returns times
            every { stopOnCEGet } returns true
            every { stopOnFirstClearRewards } returns true
        }

        init {
            screens.shown = { at.images.toSet() }
            screens.onTap = { place ->
                when (at) {
                    At.Repeat -> when {
                        place != screens.locations.continueRegion.center -> go(At.Menu)
                        ap-- > 0 -> go(At.Supports)
                        else -> go(At.OutOfAp)
                    }

                    At.Results, At.Reward, At.Card, At.Drops -> go(coming.removeFirst())

                    else -> error("A tap at $at")
                }
            }
        }

        private val parts = AiParts(
            files = mockk {
                every { checkAccount() } returns Unit
                every { setup() } returns BattleSetup(listOf("2", "17", "37"))
                every { tables } returns AiFarmTest.tables
                every { faces } returns mockk()
                every { storyBattles } returns emptyList()
            },
            models = CheckedModels(FakeModels()),
            game = battleGame,
            caster = mockk { every { isIdle() } answers { at == At.Battle } },
            questStart = mockk {
                every { isSupportList() } answers { at == At.Supports }
                every { isParty() } returns false
                every { support } returns null
                every { pickSupport() } answers {
                    go(At.Battle)
                    true
                }
            },
            party = mockk { every { inBattle(any(), any()) } returns BattleSetup(listOf("2", "17", "37")) },
            connectionRetry = mockk { every { needsToRetry() } returns false },
            button = mockk(relaxed = true),
            windows = mockk { every { close() } returns false },
            loading = mockk { every { isShown() } returns false },
            battles = mockk { every { finder(any(), any()) } answers { StoryFinder(firstArg()) } },
        )

        fun play() = assertFailsWith<AiScript.ExitException> {
            AiFarm(mockk(), screens, parts, help, mockk(relaxed = true)).script()
        }.also { if (it.reason is ExitReason.Unexpected) throw it }
    }

    @Test
    fun `as often as it was said`() {
        val game = Game(times = 3)
        val end = game.play()

        assertEquals(3, assertIs<ExitReason.Repeated>(end.reason).times)
        assertEquals(3, end.wins)
        assertEquals(At.Menu, game.seen.last())
        verify(exactly = 1) { game.help.receiveRewards() }
    }

    @Test
    fun `until there is no AP left`() {
        val end = Game(times = 0, ap = 4).play()

        assertEquals(ExitReason.OutOfAp, end.reason)
        assertEquals(5, end.wins)
    }

    @Test
    fun `AP that runs out before that`() {
        val end = Game(times = 9, ap = 1).play()

        assertEquals(ExitReason.OutOfAp, end.reason)
        assertEquals(2, end.wins)
    }

    /** One of the main story or an interlude. Which quest of the list it was can't be told there. */
    @Test
    fun `a quest that the game does not offer again`() {
        val end = Game(times = 5, after = { listOf(At.Drops, At.Menu) }).play()

        assertEquals(ExitReason.NotRepeatable, end.reason)
        assertEquals(1, end.wins)
    }

    @Test
    fun `a run that was started in a menu does nothing`() {
        val game = Game(times = 5, at = At.Menu)

        assertEquals(ExitReason.NotRepeatable, game.play().reason)
        assertEquals(listOf(At.Menu), game.seen)
    }

    @Test
    fun `a new Craft Essence ends it, after all other rewards`() {
        val game = Game(times = 0, after = {
            if (it == 2) listOf(At.Card, At.Drops, At.Repeat) else listOf(At.Drops, At.Repeat)
        })
        val end = game.play()

        assertEquals(ExitReason.NewCraftEssence, end.reason)
        assertEquals(2, end.wins)
        assertEquals(listOf(At.Card, At.Drops, At.Repeat, At.Menu), game.seen.takeLast(4))
    }

    @Test
    fun `so does the reward for the first time`() {
        val end = Game(times = 0, after = { listOf(At.Reward, At.Drops, At.Repeat) }).play()

        assertEquals(ExitReason.FirstReward, end.reason)
        assertEquals(1, end.wins)
    }

    @Test
    fun `a defeat stays on the screen`() {
        val game = Game(times = 0, loses = 2)
        val end = game.play()

        assertEquals(ExitReason.Defeated, end.reason)
        assertEquals(1, end.wins)
        assertEquals(At.Defeat, game.seen.last())
    }

    private companion object {
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    }
}
