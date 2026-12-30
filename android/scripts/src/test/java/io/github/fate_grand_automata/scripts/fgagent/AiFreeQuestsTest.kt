package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.FakeRun.At
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals

/** The loop of [AiQuestHunt], which is that of the interludes too. The quests are numbers here. */
class AiFreeQuestsTest {
    private val game = FakeRun(At.Menu)
    private val opened = mutableListOf<Int>()

    /** @param loses those that are lost. @param refuses those that the game does not start with this party */
    private fun end(quests: Int, loses: Set<Int> = emptySet(), refuses: Set<Int> = emptySet()): AiScript.ExitException {
        val left = (1..quests).toMutableList()
        val hunt = mockk<FreeQuestHunt> {
            every { open() } answers {
                left.firstOrNull()?.let {
                    opened += it
                    game.afterSupport = if (it in refuses) At.Party else At.Battle
                    game.go(At.Supports)
                } != null
            }
            every { leaveOut() } answers { left.removeFirst() }
        }
        val help = mockk<QuestHelp>(relaxUnitFun = true) {
            every { apples } returns 0
            every { rewards } returns null
            every { withdraw() } answers { game.go(At.Menu) }
            every { leaveParty() } answers { game.go(At.Menu) }
        }
        game.after = {
            if (opened.last() in loses) {
                listOf(At.Defeat)
            } else {
                left.removeFirst()
                listOf(At.Results, At.Menu)
            }
        }

        return game.end(AiFreeQuests(mockk(), game.screens, game.parts, help, hunt))
    }

    @Test
    fun `it goes on without a quest that was lost or did not start`() {
        val end = end(quests = 4, loses = setOf(1), refuses = setOf(3))

        assertEquals(listOf(1, 2, 3, 4), opened)
        assertEquals(ExitReason.NoFreeQuest to 2, end.reason to end.wins)
    }

    /** They begin with the easiest ones. */
    @Test
    fun `it ends after three defeats in a row`() {
        val end = end(quests = 9, loses = setOf(1, 3, 4, 5, 6))

        assertEquals(listOf(1, 2, 3, 4, 5), opened)
        assertEquals(ExitReason.TooManyDefeats, end.reason)
    }
}
