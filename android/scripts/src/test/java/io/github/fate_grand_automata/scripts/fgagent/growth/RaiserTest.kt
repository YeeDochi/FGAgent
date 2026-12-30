package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.growth.Raiser.Result
import kotlin.test.Test
import kotlin.test.assertEquals

class RaiserTest {
    /** Raises nobody. @param levels what is read of every servant, one after the other and then from the start again */
    private class Game(private vararg val levels: Int) : RaiseGame {
        private var tries = 0
        val reads = mutableListOf<String>()

        override fun level(servant: Int) = levels[tries % levels.size]
        override fun raise(servant: Int, level: Int) = false.also { tries++ }
        override fun raiseSkill(servant: Int, level: Int, skill: Int) = false
        override fun ascend(servant: Int, level: Int) = false
        override fun readChanges() {
            reads += "changes"
        }

        override fun readEmbers() {
            reads += "embers"
        }

        override fun readItems() {
            reads += "items"
        }

        override fun openDaily(kind: DailyQuest.Kind, level: Int, classes: List<String>) = error("No farming here")
        override fun log(text: String) = Unit
    }

    private fun Game.raise(vararg steps: NextStep) = Raiser(this).let { raiser -> steps.map(raiser::raise) }

    @Test
    fun `everybody gets one more chance after the account was read`() {
        val game = Game(20)

        assertEquals(
            listOf(Result.Outdated, Result.Outdated, Result.Failed, Result.Failed),
            game.raise(
                NextStep.RaiseLevel(7),
                NextStep.RaiseLevel(8),
                NextStep.RaiseLevel(7),
                NextStep.RaiseLevel(8),
            ),
        )
        assertEquals(listOf("embers", "embers"), game.reads)
    }

    @Test
    fun `another step for the same servant is no new chance`() {
        assertEquals(
            listOf(Result.Outdated, Result.Failed),
            Game(20).raise(NextStep.RaiseLevel(7), NextStep.RaiseSkill(7, 1)),
        )
    }

    @Test
    fun `a level that is read differently each time does not go on forever`() {
        assertEquals(
            listOf(Result.Outdated, Result.Outdated, Result.Failed),
            Game(20, 19).raise(NextStep.RaiseLevel(7), NextStep.RaiseLevel(7), NextStep.RaiseLevel(7)),
        )
    }
}
