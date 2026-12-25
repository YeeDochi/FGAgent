package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback.End
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The same as `tests/test_story_run.py` of FGAgent */
class ComebackTest {
    /** Notes what was done. @param advice one for each time that Trismegistus is asked, the last one again and again */
    private class Game(vararg advice: GrowthAdvice) : ComebackGame {
        private val advice = advice.toMutableList()
        val done = mutableListOf<String>()
        val losses = mutableListOf<Int>()
        var levels = mutableMapOf<Int, Int>()

        /** How many levels an enhancement adds */
        var growth = 5
        var today = setOf(Kind.Embers to 5, Kind.Embers to 10, Kind.Embers to 25, Kind.Qp to 10)

        override fun withdraw() {
            done += "withdraw"
        }

        override fun advise(battle: String, losses: Int): GrowthAdvice {
            this.losses += losses

            return if (advice.size > 1) advice.removeAt(0) else advice[0]
        }

        override fun level(servant: Int) = levels[servant] ?: 20

        /** The level in the game, where the account was read before somebody was raised by hand */
        var real: Int? = null

        override fun raise(servant: Int, level: Int): Boolean {
            done += "raise $servant $level"
            val isThere = real == null || real == level
            levels[servant] = if (isThere) level(servant) + growth else real!!
            real = null

            return isThere
        }

        override fun readServants() {
            done += "servants"
        }

        override fun readQp() {
            done += "qp"
        }

        override fun openDaily(kind: Kind, level: Int): DailyQuest? {
            val open = today.filter { it.first == kind && it.second <= level }.maxOfOrNull { it.second } ?: return null
            done += "open ${kind.name} $open"

            return DailyQuest(kind, open, 200)
        }

        override fun toStory() {
            done += "story"
        }

        override fun log(text: String) = Unit
    }

    private fun advice(action: GrowthAction, win: Double = 0.2, helps: Boolean = true, isAscension: Boolean = false) =
        GrowthAdvice(
            action,
            servant = 7.takeIf { action == GrowthAction.LevelUp || action == GrowthAction.SkillUp },
            level = 20.takeIf { action == GrowthAction.LevelUp || action == GrowthAction.SkillUp },
            isAscension = isAscension,
            gain = 0.3,
            farmLevel = 25,
            helps = helps,
            state = GrowthState(
                win, win, 1000, 1, 0, false, 0, 0, 0, 0, 5, 0.5,
                needsEmbers = true, needsQp = true, needsMaterials = false, losses = 0, candidates = emptyList(),
            ),
        )

    private val fight = advice(GrowthAction.Fight)
    private val raise = advice(GrowthAction.LevelUp)
    private val embers = advice(GrowthAction.FarmEmbers)

    private fun comeback(game: Game, defeats: Int = 3, mayRaise: Boolean = true) =
        Comeback(ComebackRules(defeats, mayRaise), game)

    private fun Comeback.lose() = onDefeat(BATTLE).also { assertNull(it) }

    @Test
    fun `a servant is raised and the story goes on`() {
        val game = Game(raise, raise, raise, fight)
        val comeback = comeback(game).apply { lose() }

        assertTrue(comeback.isUnderway)
        assertNull(comeback.prepare())
        assertFalse(comeback.isUnderway)
        assertEquals(listOf("withdraw", "raise 7 20", "raise 7 20", "story"), game.done)
        // Whoever was raised makes it another try
        assertEquals(listOf(1, 1, 0, 0), game.losses)
        assertEquals(listOf(7, 7), comeback.raised)
    }

    @Test
    fun `it goes on if the account was not up to date`() {
        val game = Game(raise, raise, raise, fight).apply { real = 24 }
        val comeback = comeback(game).apply { lose() }

        assertNull(comeback.prepare())
        assertEquals(listOf("withdraw", "raise 7 20", "raise 7 20", "story"), game.done)
        assertEquals(29, game.levels[7])
        // Nobody was raised the first time
        assertEquals(listOf(7), comeback.raised)
        assertEquals(listOf(1, 1, 1, 0), game.losses)
    }

    @Test
    fun `embers are farmed first and counted afterwards`() {
        val game = Game(embers, embers, raise, fight)
        val comeback = comeback(game).apply { lose() }

        assertNull(comeback.prepare())
        assertTrue(comeback.isUnderway)
        assertEquals(listOf("withdraw", "open Embers 25"), game.done)

        assertNull(comeback.prepare())
        assertFalse(comeback.isUnderway)
        assertEquals(listOf("servants", "raise 7 20", "story"), game.done.drop(2))
        assertEquals(1, comeback.farmed)
    }

    @Test
    fun `after QP only that is read`() {
        val farm = advice(GrowthAction.FarmQp)
        val game = Game(farm, farm, fight)
        comeback(game).apply { lose() }.run { repeat(2) { prepare() } }

        assertEquals(listOf("withdraw", "open Qp 10", "qp", "story"), game.done)
    }

    @Test
    fun `a daily quest that was lost is followed by an easier one`() {
        val game = Game(embers)
        val comeback = comeback(game).apply { lose() }
        val opened = generateSequence {
            comeback.prepare().also { if (it == null) comeback.onDefeat(null) } ?: End.Stays
        }.takeWhile { it != End.TooHard }.take(9).count()

        assertEquals(3, opened)
        assertEquals(listOf(25, 10, 5).flatMap { listOf("open Embers $it", "withdraw") }, game.done.drop(1))
        // Only battles of the story count
        assertEquals(1, comeback.defeats)
        assertEquals(0, comeback.farmed)
    }

    @Test
    fun `without a daily quest it ends`() {
        val game = Game(embers).apply { today = emptySet() }

        assertEquals(End.NoDailyQuest, comeback(game).apply { lose() }.prepare())
    }

    @Test
    fun `the screen of the defeat stays if something would have to be allowed first`() {
        for (step in listOf(raise, embers, advice(GrowthAction.FarmQp))) {
            val game = Game(step)

            assertEquals(End.NotAllowed, comeback(game, mayRaise = false).onDefeat(BATTLE))
            assertEquals(emptyList(), game.done)
        }
    }

    @Test
    fun `a battle that is often won is tried again even if nobody can be raised`() {
        for (mayRaise in listOf(true, false)) {
            val game = Game(advice(GrowthAction.LevelUp, win = 0.6, helps = mayRaise.not()))

            assertNull(comeback(game, mayRaise = mayRaise).apply { lose() }.prepare())
            assertEquals(listOf("withdraw", "story"), game.done)
        }
    }

    @Test
    fun `the screen of the defeat stays if nothing helps`() {
        val useless = listOf(
            advice(GrowthAction.LevelUp, helps = false),
            advice(GrowthAction.LevelUp, isAscension = true),
            advice(GrowthAction.SkillUp),
            advice(GrowthAction.FarmEmbers, helps = false),
            advice(GrowthAction.FarmMaterials),
        )
        for (step in useless) {
            for (mayRaise in listOf(true, false)) {
                val game = Game(step)

                assertEquals(End.TooHard, comeback(game, mayRaise = mayRaise).onDefeat(BATTLE), "$step")
                assertEquals(emptyList(), game.done)
            }
        }
    }

    @Test
    fun `it also ends later if nothing helps any more`() {
        val game = Game(raise, raise, advice(GrowthAction.LevelUp, helps = false))

        assertEquals(End.TooHard, comeback(game).apply { lose() }.prepare())
        assertEquals(listOf("withdraw", "raise 7 20"), game.done)
    }

    @Test
    fun `embers that change nothing are not used forever`() {
        val game = Game(raise).apply { growth = 0 }

        assertEquals(End.RaiseFailed, comeback(game).apply { lose() }.prepare())
        assertEquals(listOf("withdraw", "raise 7 20", "servants", "raise 7 20"), game.done)
    }

    @Test
    fun `the steps before one try have an end`() {
        val game = Game(raise)

        assertEquals(End.TooHard, comeback(game).apply { lose() }.prepare())
        assertEquals(12, game.done.count { it.startsWith("raise") })
    }

    @Test
    fun `the screen of the defeat stays after the last try`() {
        val game = Game(fight)
        val comeback = comeback(game, defeats = 2)
        repeat(2) {
            comeback.lose()
            comeback.prepare()
        }

        assertEquals(End.Stays, comeback.onDefeat(BATTLE))
        assertEquals(2, game.done.count { it == "withdraw" })
        assertEquals(3, comeback.defeats)
        // Another battle has its own tries
        assertNull(comeback.onDefeat("2/1"))
    }

    @Test
    fun `it stays where it is without tries or without knowing the battle`() {
        val game = Game(fight)

        assertEquals(End.Stays, comeback(game, defeats = 0).onDefeat(BATTLE))
        assertEquals(End.Stays, comeback(game).onDefeat(null))
        assertEquals(emptyList(), game.done)
    }

    private companion object {
        const val BATTLE = "1000101/3"
    }
}
