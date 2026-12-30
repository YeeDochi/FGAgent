package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.FakeRun.At
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs

/** The loop with a real [DailyPlan], in menus that are made up */
class AiDailyTest {
    private val game = FakeRun(At.Menu)

    /** What was opened in the menus. The game offers the same quest again after it was won. */
    private val opened = mutableListOf<DailyPlan.Step>()
    private var again = 0

    private fun end(wanted: Map<Kind, Int>, loses: Set<Int> = emptySet(), missing: Set<Kind> = emptySet()): ExitReason {
        val plan = DailyPlan(wanted, 80)
        val round = mockk<DailyRound> {
            every { this@mockk.plan } returns plan
            every { open(any()) } answers {
                val step = firstArg<DailyPlan.Step>()
                val isThere = step.kind !in missing
                if (isThere) {
                    opened += step
                    game.go(At.Supports)
                }
                isThere
            }
            every { isSame(any()) } answers { firstArg<DailyPlan.Step?>()?.kind == opened.last().kind }
            every { onLost() } answers {
                plan.onLost(opened.last().level)
                game.go(At.Menu)
            }
        }
        every { game.screens.prefs.daily.fillsWeekly } returns false
        game.after = { if (it in loses) listOf(At.Defeat) else listOf(At.Results, At.Repeat) }
        game.onTap = { place ->
            when {
                game.at != At.Repeat -> game.goOn()

                place == game.screens.locations.continueRegion.center -> {
                    again++
                    game.go(At.Supports)
                }

                else -> game.go(At.Menu)
            }
        }
        val help = mockk<QuestHelp>(relaxUnitFun = true) {
            every { apples } returns 0
            every { rewards } returns null
        }
        val weekly = mockk<WeeklyRun> { every { isUnderway } returns false }
        val run = AiDaily(mockk(), game.screens, game.parts, help, round, weekly, notes = mockk(relaxed = true))

        return game.end(run).reason.also { verify(exactly = 1) { help.receiveRewards() } }
    }

    @Test
    fun `each quest as often as it is wanted, and not once more`() {
        val done = assertIs<ExitReason.DailyDone>(end(mapOf(Kind.Embers to 3, Kind.Qp to 1)))

        assertEquals(4, game.attacks)
        assertEquals(listOf(Kind.Embers, Kind.Qp), opened.map { it.kind })
        assertEquals(2, again)
        assertEquals(emptySet(), done.givenUp)
    }

    @Test
    fun `after a defeat it goes on with an easier one`() {
        end(mapOf(Kind.Embers to 1), loses = setOf(1))

        assertEquals(listOf(80, 60), opened.map { it.level })
        assertEquals(2, game.attacks)
    }

    @Test
    fun `a quest that is not there today is left out`() {
        val end = end(mapOf(Kind.Embers to 2, Kind.Qp to 1), missing = setOf(Kind.Embers))

        val done = assertIs<ExitReason.DailyDone>(end)

        assertEquals(listOf(Kind.Qp), opened.map { it.kind })
        assertEquals(setOf(Kind.Embers), done.givenUp)
    }
}
