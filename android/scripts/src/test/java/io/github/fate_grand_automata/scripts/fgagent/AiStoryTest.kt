package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.FakeRun.At
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import io.mockk.verifyOrder
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertSame

/** When the story ends, with a [StoryMenu] and a [StoryComeback] that are made up */
class AiStoryTest {
    private val game = FakeRun(At.Menu)

    /** What the way to the next quest leads to, one after the other. `null` if there is none */
    private var quests = listOf<At?>()
    private var steps = 0
    private val menu = mockk<StoryMenu> {
        every { step() } answers {
            val next = quests[steps++]
            next?.let(game::go)
            if (next == null) end else StoryMenu.Step.Going
        }
    }
    private val comeback = mockk<StoryComeback>(relaxUnitFun = true) {
        every { isUnderway } returns false
        every { isGrowing } returns false
        every { report } returns AiScript.Comebacks()
        every { rewards } returns null
    }
    private val parties = mockk<StoryParties>(relaxUnitFun = true) { every { place } returns null }

    /** What there is after the [quests] */
    private var end = StoryMenu.Step.NoQuest

    /** How many apples may still be eaten */
    private var allowed = 0

    /** Nobody has seen yet which of the two the game does */
    private var afterApple = At.Menu
    private var eaten = 0
    private val help = mockk<QuestHelp> {
        every { eat(any()) } answers {
            assertSame(game.screens.prefs.storyApples, firstArg())
            (allowed > 0).also {
                if (it) {
                    allowed--
                    eaten++
                    game.go(afterApple)
                }
            }
        }
        every { apples } answers { eaten }
    }

    private fun end(vararg quests: At?): AiScript.ExitException {
        this.quests = quests.toList()

        return game.end(AiStory(mockk(), game.screens, game.parts, menu, comeback, parties, help))
    }

    /** The window offers apples and Saint Quartz. */
    @Test
    fun `nothing is tapped when the AP have run out`() {
        val end = end(At.Supports, At.OutOfAp)

        assertEquals(ExitReason.OutOfAp to 1, end.reason to end.wins)
        assertEquals(emptyList(), game.taps.filter { (at, _) -> at == At.OutOfAp })
        assertEquals(At.OutOfAp, game.at)
    }

    @Test
    fun `a battle that goes on for a stone was not lost`() {
        game.after = { if (it == 1) listOf(At.Defeat) else listOf(At.Results, At.Menu) }
        every { comeback.revives(any(), any()) } answers {
            game.go(At.Battle)
            true
        }

        assertEquals(1, end(At.Supports, null).wins)
        verify(exactly = 1) { comeback.revives(null, match { it.turn == 1 }) }
        verify(exactly = 0) { comeback.onDefeat(any()) }
    }

    @Test
    fun `without a stone it is lost as ever`() {
        game.after = { listOf(At.Defeat) }
        every { comeback.revives(any(), any()) } returns false
        every { comeback.onDefeat(any()) } returns Comeback.End.Stays

        assertEquals(ExitReason.Defeated, end(At.Supports).reason)
        verifyOrder {
            comeback.revives(any(), any())
            comeback.onDefeat(any())
        }
    }

    /** The quest is opened again after each of them. */
    @Test
    fun `as many apples are eaten as the player allows`() {
        allowed = 2
        val end = end(At.OutOfAp, At.OutOfAp, At.Supports, At.OutOfAp)

        assertEquals(ExitReason.OutOfAp to 1, end.reason to end.wins)
        assertEquals(2, end.apples)
        // A daily quest may have been opened
        verify(exactly = 2) { comeback.onNotBegun() }
    }

    /** A daily quest that was played after an apple counts like any other. */
    @Test
    fun `the quest can go on after an apple`() {
        allowed = 1
        afterApple = At.Supports
        val end = end(At.OutOfAp, null)

        assertEquals(1 to 1, end.wins to end.apples)
        verify(exactly = 0) { comeback.onNotBegun() }
    }

    /** It was opened, but there was no battle. So it can't count as farmed. */
    @Test
    fun `a daily quest that has not begun is opened again`() {
        allowed = 1
        every { comeback.isUnderway } returns true
        val ways = ArrayDeque(listOf(At.OutOfAp, At.Supports, null))
        every { comeback.prepare() } answers {
            val way = ways.removeFirst()
            way?.let(game::go)
            if (way == null) Comeback.End.TooHard else null
        }

        assertEquals(ExitReason.TooHard to 1, end().run { reason to wins })
        verifyOrder {
            comeback.prepare()
            comeback.onNotBegun()
            comeback.prepare()
            comeback.prepare()
        }
        // The other one was played
        verify(exactly = 1) { comeback.onNotBegun() }
    }

    /** It may look for the next chapter more than once. */
    @Test
    fun `the way through the menus may be long`() {
        val way = List(StoryMenu.LONGEST_WAY - 1) { At.Menu }

        assertEquals(ExitReason.NoStoryQuest, end(*way.toTypedArray(), null).reason)
    }

    @Test
    fun `it ends after the last chapter`() {
        end = StoryMenu.Step.PastLast
        every { menu.last } returns "세프템"
        val end = end(At.Supports, null)

        assertEquals("세프템" to 1, assertIs<ExitReason.LastChapterDone>(end.reason).chapter to end.wins)
    }

    /** The window offers to sell cards. */
    @Test
    fun `nothing is tapped when the inventory is full`() {
        val end = end(At.Supports, At.Full)

        assertEquals(ExitReason.InventoryFull to 1, end.reason to end.wins)
        assertEquals(emptyList(), game.taps.filter { (at, _) -> at == At.Full })
        assertEquals(At.Full, game.at)
    }

    @Test
    fun `it ends when no quest is the next one`() {
        assertEquals(ExitReason.NoStoryQuest, end(null).reason)
        assertEquals(emptyList(), game.taps)
    }

    /** Quests of the story can't be repeated, so these are others, and it would go on with them until the AP have run out. */
    @Test
    fun `it ends after two quests that can be repeated, and repeats none`() {
        game.after = { listOf(At.Results, At.Repeat, At.Menu) }
        val end = end(At.Supports, At.Supports)

        assertEquals(ExitReason.NoStoryQuest to 2, end.reason to end.wins)
        val close = game.screens.run { places.continueCloseClick(locations.continueRegion) }
        assertEquals(List(2) { close }, game.taps.filter { (at, _) -> at == At.Repeat }.map { it.second })
    }

    @Test
    fun `it goes on if there was a quest of the story between them`() {
        game.after = { if (it % 2 == 0) listOf(At.Results, At.Menu) else listOf(At.Results, At.Repeat, At.Menu) }

        assertEquals(4, end(At.Supports, At.Supports, At.Supports, At.Supports, null).wins)
    }
}
