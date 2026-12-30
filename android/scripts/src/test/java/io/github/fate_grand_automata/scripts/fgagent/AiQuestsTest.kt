package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.FakeRun.At
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlin.test.Test
import kotlin.test.assertEquals

/** What the runs outside the story do when the game does not let them go on. [AiFarmTest] has their usual ends. */
class AiQuestsTest {
    private val game = FakeRun(At.Menu)
    private var allowed = 0
    private val help = mockk<QuestHelp>(relaxUnitFun = true) {
        every { apples } returns 0
        every { rewards } returns null
        every { eat() } answers { (allowed-- > 0).also { if (it) game.go(At.Menu) } }
        every { closeRefill() } answers { game.go(At.Menu) }
    }

    /** @param quests what comes up when one is opened, one after the other */
    private fun end(vararg quests: At): AiScript.ExitException {
        val left = quests.toMutableList()
        val run = object : AiQuests(mockk(), game.screens, game.parts, help) {
            override fun openNext(): ExitReason? {
                game.go(left.removeFirstOrNull() ?: return ExitReason.NoFreeQuest)

                return null
            }

            /** It wants nothing more, but the game asks for AP once again. */
            override fun onRepeat() {
                stop(ExitReason.NotRepeatable)
                game.go(At.OutOfAp)
            }
        }

        return game.end(run)
    }

    /** The window offers to sell cards. */
    @Test
    fun `nothing is tapped when the inventory is full`() {
        val end = end(At.Supports, At.Full)

        assertEquals(ExitReason.InventoryFull to 1, end.reason to end.wins)
        assertEquals(At.Full, game.at)
        assertEquals(emptyList(), game.taps.filter { (at, _) -> at == At.Full })
    }

    @Test
    fun `an apple lets it go on, and without one it ends in the menus`() {
        allowed = 1
        val end = end(At.OutOfAp, At.Supports, At.OutOfAp, At.Supports)

        assertEquals(ExitReason.OutOfAp to 1, end.reason to end.wins)
        assertEquals(At.Menu, game.at)
        verify(exactly = 2) { help.eat() }
        verify(exactly = 1) { help.closeRefill() }
    }

    @Test
    fun `no apple is eaten once the run is over`() {
        allowed = 1
        game.after = { listOf(At.Results, At.Repeat) }

        assertEquals(ExitReason.NotRepeatable, end(At.Supports).reason)
        verify(exactly = 0) { help.eat() }
    }
}
