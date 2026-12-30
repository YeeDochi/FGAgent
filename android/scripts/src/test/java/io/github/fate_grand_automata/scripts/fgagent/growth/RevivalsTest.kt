package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class RevivalsTest {
    private class Game : RevivalGame {
        var isOffered = true
        var step: NextStep? = NextStep.Revive
        var isStuck = false

        /** How many stones were left each time that somebody was asked */
        val asked = mutableListOf<Int>()
        var used = 0
        val log = mutableListOf<String>()

        override fun canRevive() = isOffered

        override fun askRevival(battle: String, left: Int): NextAnswer {
            asked += left

            return NextAnswer(step ?: throw NoAnswerException("Nobody knows", IllegalArgumentException()))
        }

        override fun revive(onPaid: () -> Unit) {
            onPaid()
            used++
            if (isStuck) throw ScreenLostException("It is stuck")
        }

        override fun log(text: String) {
            log += text
        }
    }

    private val game = Game()
    private var most = 2
    private val revivals = Revivals({ most }, game)

    @Test
    fun `no more stones are used than the player allows`() {
        assertEquals(listOf(true, true, false), List(3) { revivals.goesOn("1/2/3") })
        assertEquals(listOf(2, 1), game.asked)
        assertEquals(2 to 2, game.used to revivals.count)
    }

    @Test
    fun `nobody is asked if none is allowed or offered`() {
        game.isOffered = false
        assertFalse(revivals.goesOn("1/2/3"))
        game.isOffered = true
        most = 0
        assertFalse(revivals.goesOn("1/2/3"))

        assertEquals(0 to 0, game.asked.size to game.used)
    }

    @Test
    fun `the player can change it during a run`() {
        assertTrue(revivals.goesOn("1/2/3"))
        most = 1
        assertFalse(revivals.goesOn("1/2/3"))
        assertEquals(1, game.used)
    }

    @Test
    fun `any other answer, or none, uses no stone`() {
        for (step in listOf(NextStep.Fight, NextStep.GiveUp(isForbidden = false), null)) {
            game.step = step
            assertFalse(revivals.goesOn("1/2/3"), "$step")
        }

        assertEquals(0 to 0, game.used to revivals.count)
        assertTrue("Nobody knows" in game.log.single())
    }

    @Test
    fun `a stone counts even if the battle does not come back`() {
        game.isStuck = true
        assertFailsWith<ScreenLostException> { revivals.goesOn("1/2/3") }

        assertEquals(1, revivals.count)
    }
}
