package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAction
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdvice
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdviser
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthCandidate
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthDecider
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback.End
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The same as `tests/test_story_run.py` of FGAgent */
class ComebackTest {
    /** Notes what was done. @param advice one for each time that Trismegistus is asked, the last one again and again */
    private class Game(vararg advice: GrowthAdvice) :
        ComebackGame,
        GrowthAdviser {
        private val advice = advice.toMutableList()
        private val decider = GrowthDecider(this)
        val done = mutableListOf<String>()
        val losses = mutableListOf<Int>()
        var levels = mutableMapOf<Int, Int>()

        /** How many levels an enhancement adds */
        var growth = 5
        var today = setOf(Kind.Embers to 5, Kind.Embers to 10, Kind.Embers to 25, Kind.Qp to 10)

        override fun withdraw() {
            done += "withdraw"
        }

        /** Who has a place in the front line once raised, and from which level on */
        var front: (Int) -> Int? = { 0 }

        override fun ask(
            battle: String,
            wonIn: Int?,
            losses: Int,
            mayRaise: Boolean,
            mayUseMaterials: Boolean,
            summon: SummonKind?,
            banners: List<List<Int>>?,
        ) = decider.next(
            nextQuestion(battle, wonIn, losses, mayRaise, mayUseMaterials, summon, banners),
        )

        override fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean): Boolean {
            val from = front(servant) ?: return false

            return isRaised || level(servant) >= from
        }

        override fun isEasy(question: NextQuestion, quest: FarmQuest) = error("Nobody is raised ahead")
        override fun isSlow(question: NextQuestion) = question.wonIn == SLOW

        override fun advise(
            question: NextQuestion,
            mayUseMaterials: Boolean,
            isUseful: (Int) -> Boolean,
        ): GrowthAdvice {
            if (advice[0].servant?.let(isUseful) == false) return advice(GrowthAction.Fight)
            // It looks for something else then
            if (!mayUseMaterials && advice[0].isFor(materials = true)) return NOTHING.now()
            losses += question.losses

            return (if (advice.size > 1) advice.removeAt(0) else advice[0]).now()
        }

        /** With the levels of the game, as the app reads both from the account */
        private fun GrowthAdvice.now() = copy(
            level = servant?.let(::level),
            state = state.copy(candidates = state.candidates.map { it.copy(level = level(it.servant)) }),
        )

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

        /** Whether the game takes the materials */
        var isPaid = true

        override fun raiseSkill(servant: Int, level: Int, skill: Int): Boolean {
            done += "skill $servant $level $skill"

            return isPaid
        }

        override fun ascend(servant: Int, level: Int): Boolean {
            done += "ascend $servant $level"

            return isPaid
        }

        override fun readChanges() {
            done += "changes"
        }

        override fun readEmbers() {
            done += "embers"
        }

        override fun readItems() {
            done += "items"
        }

        override fun openDaily(kind: Kind, level: Int, classes: List<String>): DailyQuest? {
            val open = today.filter { it.first == kind && it.second <= level }.maxOfOrNull { it.second } ?: return null
            done += (listOf("open", kind.name, open) + classes).joinToString(" ")

            return DailyQuest(kind, open, 200)
        }

        override fun toStory() {
            done += "story"
        }

        // Summons
        var tens = 0
        var quartz: Int? = 0
        var rated = mapOf(listOf(316, 335) to .02, listOf(415) to .05)

        override fun openSummons(kind: SummonKind) {
            done += "summons"
        }

        override fun leaveSummons() {
            done += "leave"
        }

        override fun tens() = tens

        override fun summonTens(times: Int, onSummon: () -> Unit) {
            done += "tens $times"
            repeat(times) { onSummon() }
            tens -= times
        }

        override fun quartz() = quartz
        override fun pickups() = rated.keys.toList() + listOf(emptyList())
        override fun ratePickups(question: NextQuestion, banners: List<List<Int>>) = rated.filterKeys { it in banners }

        override fun summonEleven(pickup: List<Int>, onSummon: () -> Unit): Int? {
            done += "eleven $pickup"
            onSummon()
            quartz = quartz!! - 30

            return quartz
        }

        override fun log(text: String) = Unit
    }

    private val fight = advice(GrowthAction.Fight)
    private val raise = advice(GrowthAction.LevelUp)
    private val embers = advice(GrowthAction.FarmEmbers)

    private val skill = advice(GrowthAction.SkillUp)
    private val ascension = advice(GrowthAction.LevelUp, isAscension = true)
    private val training = advice(GrowthAction.FarmMaterials)

    private fun comeback(
        game: Game,
        defeats: Int = 3,
        mayRaise: Boolean = true,
        mayUseMaterials: Boolean = false,
        vararg summons: SummonKind,
    ) = Comeback(ComebackRules(defeats, mayRaise, mayUseMaterials, summons.toList()), game)

    private fun Comeback.grow(battle: String, isSlow: Boolean) = grow(battle, turns = if (isSlow) SLOW else 1)

    private fun Comeback.lose() = onDefeat(BATTLE).also { assertNull(it) }

    @Test
    fun `a servant is raised and the story goes on`() {
        val game = Game(raise, raise, raise, fight)
        val comeback = comeback(game).apply { lose() }

        assertTrue(comeback.isUnderway)
        assertNull(comeback.prepare())
        assertFalse(comeback.isUnderway)
        assertEquals(listOf("withdraw", "raise 7 20", "raise 7 25", "story"), game.done)
        // Whoever was raised makes it another try
        assertEquals(listOf(1, 1, 0, 0), game.losses)
        assertEquals(listOf(7, 7), comeback.raised)
    }

    @Test
    fun `it goes on if the account was not up to date`() {
        val game = Game(raise, raise, raise, fight).apply { real = 24 }
        val comeback = comeback(game).apply { lose() }

        assertNull(comeback.prepare())
        assertEquals(listOf("withdraw", "raise 7 20", "raise 7 24", "story"), game.done)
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
        assertEquals(listOf("embers", "raise 7 20", "story"), game.done.drop(2))
        assertEquals(1, comeback.farmed)
    }

    /** Otherwise it would count as farmed, although it was never played. */
    @Test
    fun `a daily quest is opened again after an apple`() {
        val game = Game(embers)
        val comeback = comeback(game).apply { lose() }
        // More often than there are steps
        repeat(50) {
            assertNull(comeback.prepare())
            comeback.onNotBegun()
        }
        assertEquals(setOf("open Embers 25"), game.done.drop(1).toSet())
        assertEquals(0, comeback.farmed)
    }

    @Test
    fun `after QP only that is read`() {
        val farm = advice(GrowthAction.FarmQp)
        val game = Game(farm, farm, fight)
        comeback(game).apply { lose() }.run { repeat(2) { prepare() } }

        assertEquals(listOf("withdraw", "open Qp 10", "items", "story"), game.done)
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
        for (step in listOf(raise, embers, advice(GrowthAction.FarmQp), skill, ascension, training)) {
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
            advice(GrowthAction.LevelUp, helps = false, isAscension = true),
            advice(GrowthAction.SkillUp, helps = false),
            advice(GrowthAction.FarmEmbers, helps = false),
            advice(GrowthAction.FarmMaterials, helps = false),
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
        assertEquals(listOf("withdraw", "raise 7 20", "embers", "raise 7 20"), game.done)
    }

    // -- materials --------------------------------------------------------------------------------
    @Test
    fun `skills and ascensions are used if they are allowed`() {
        for ((step, done) in listOf(skill to "skill 7 20 2", ascension to "ascend 7 20")) {
            val game = Game(step, step, fight)
            // Levels are something else
            val comeback = comeback(game, mayRaise = false, mayUseMaterials = true).apply { lose() }

            assertNull(comeback.prepare())
            assertEquals(listOf("withdraw", done, "story"), game.done)
            assertEquals(listOf(1, 1, 0), game.losses)
            assertEquals(listOf(7), comeback.raised)
        }
    }

    @Test
    fun `materials that the game does not take are not tried forever`() {
        val game = Game(skill).apply { isPaid = false }

        assertEquals(End.RaiseFailed, comeback(game, mayUseMaterials = true).apply { lose() }.prepare())
        assertEquals(listOf("skill 7 20 2", "items", "changes", "skill 7 20 2"), game.done.drop(1))
    }

    @Test
    fun `materials are farmed where they are missing`() {
        val game = Game(training, training, fight).apply { today = setOf(Kind.Training to 25) }
        val comeback = comeback(game, mayUseMaterials = true).apply { lose() }
        repeat(2) { assertNull(comeback.prepare()) }

        assertEquals(listOf("open Training 25 saber", "items", "story"), game.done.drop(1))
    }

    // -- summons ----------------------------------------------------------------------------------
    private val points = SummonKind.FriendPoints
    private val saintQuartz = SummonKind.SaintQuartz

    @Test
    fun `it summons if nothing else helps`() {
        val game = Game(NOTHING, NOTHING, raise, fight).apply { tens = 22 }
        val comeback = comeback(game, summons = arrayOf(points)).apply { lose() }

        assertNull(comeback.prepare())
        assertEquals(
            listOf("withdraw", "summons", "tens 5", "leave", "changes", "embers", "raise 7 20", "story"),
            game.done,
        )
        assertEquals(5, comeback.summons)
        // Somebody new makes it another try
        assertEquals(listOf(1, 1, 0, 0), game.losses)
    }

    @Test
    fun `summons have an end`() {
        val rich = Game(NOTHING).apply { tens = 99 }
        assertEquals(End.TooHard, comeback(rich, summons = arrayOf(points)).apply { lose() }.prepare())
        assertEquals(3, rich.done.count { it == "tens 5" })

        val poor = Game(NOTHING).apply { tens = 7 }
        assertEquals(End.TooHard, comeback(poor, summons = arrayOf(points)).apply { lose() }.prepare())
        assertEquals(listOf("tens 5", "tens 2"), poor.done.filter { it.startsWith("tens") })

        val none = Game(NOTHING)
        assertEquals(End.TooHard, comeback(none, summons = arrayOf(points)).apply { lose() }.prepare())
        assertEquals(listOf("withdraw", "summons", "leave"), none.done)
    }

    @Test
    fun `quartz is only used if that is switched on`() {
        val game = Game(NOTHING).apply { quartz = 300 }

        assertEquals(End.TooHard, comeback(game).onDefeat(BATTLE))
        assertEquals(End.TooHard, comeback(game, summons = arrayOf(points)).apply { lose() }.prepare())
        assertEquals(300, game.quartz)
    }

    @Test
    fun `quartz is used where the best one is picked up`() {
        val game = Game(NOTHING, NOTHING, fight).apply { quartz = 45 }
        val comeback = comeback(game, summons = arrayOf(saintQuartz)).apply { lose() }

        assertNull(comeback.prepare())
        assertEquals(
            listOf("withdraw", "summons", "eleven [415]", "leave", "changes", "embers", "story"),
            game.done,
        )
        assertEquals(1, comeback.quartzSummons)
    }

    @Test
    fun `there is a limit for quartz too`() {
        for ((quartz, times) in listOf(45 to 1, 29 to 0, null to 0, 75 to 2, 900 to 3)) {
            val game = Game(NOTHING).apply { this.quartz = quartz }
            val comeback = comeback(game, summons = arrayOf(saintQuartz)).apply { lose() }

            assertEquals(End.TooHard, comeback.prepare())
            assertEquals(times, comeback.quartzSummons, "$quartz")
        }
    }

    @Test
    fun `quartz is kept if nobody who is picked up helps`() {
        val game = Game(NOTHING).apply {
            quartz = 900
            rated = emptyMap()
        }

        assertEquals(End.TooHard, comeback(game, summons = arrayOf(saintQuartz)).apply { lose() }.prepare())
        assertEquals(900, game.quartz)
        assertEquals(1, game.done.count { it == "summons" })
    }

    @Test
    fun `friend points are used before quartz`() {
        val game = Game(NOTHING).apply {
            tens = 2
            quartz = 900
        }
        val comeback = comeback(game, summons = arrayOf(points, saintQuartz)).apply { lose() }

        assertEquals(End.TooHard, comeback.prepare())
        assertEquals(listOf(2, 2), listOf(comeback.summons, comeback.quartzSummons))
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

    // -- after a battle that was won ---------------------------------------------------------------

    @Test
    fun `servants are raised after a battle that was won`() {
        val game = Game(raise, raise, fight)
        val comeback = comeback(game).apply { grow(BATTLE, isSlow = false) }

        assertEquals(listOf("raise 7 20", "raise 7 25", "story"), game.done)
        assertEquals(listOf(7, 7), comeback.raised)
        assertEquals(0, comeback.defeats)
        assertFalse(comeback.isUnderway)
    }

    @Test
    fun `the story does not wait forever for it`() {
        val game = Game(raise)
        comeback(game).grow(BATTLE, isSlow = false)

        assertEquals(listOf("raise 7 20", "raise 7 25", "raise 7 30", "story"), game.done)
    }

    @Test
    fun `nothing is farmed, summoned or used without leave after a win`() {
        for (advice in listOf(embers, training, fight, NOTHING, ascension, skill)) {
            val game = Game(advice).apply { tens = 5 }
            comeback(game, summons = arrayOf(SummonKind.FriendPoints)).grow(BATTLE, isSlow = false)
            assertEquals(listOf("story"), game.done)
        }
        val game = Game(raise)
        comeback(game, mayRaise = false).grow(BATTLE, isSlow = true)
        assertEquals(emptyList(), game.done)
        assertEquals(emptyList(), game.losses)
    }

    @Test
    fun `materials are used after a win too if they are allowed`() {
        val game = Game(ascension, skill, fight)
        comeback(game, mayUseMaterials = true).grow(BATTLE, isSlow = false)

        assertEquals(listOf("ascend 7 20", "skill 7 20 2", "story"), game.done)
    }

    @Test
    fun `a slow battle is a reason to raise the one who makes it quicker`() {
        fun winning(vararg candidates: GrowthCandidate) =
            fight.copy(state = fight.state.copy(win = .97, candidates = candidates.toList()))
        val some = winning(
            candidate(1, .01),
            candidate(2, .05),
            candidate(3, .04),
            candidate(4, .3, isInParty = false),
            candidate(5, .3, canLevel = false),
        )

        val quick = Game(some)
        comeback(quick).grow(BATTLE, isSlow = false)
        assertEquals(listOf("story"), quick.done)

        val slow = Game(some, winning(candidate(1, .01)))
        comeback(slow).grow(BATTLE, isSlow = true)
        assertEquals(listOf("raise 2 20", "story"), slow.done)
    }

    @Test
    fun `whoever is still too weak for the front line is raised further`() {
        val weak = raise.copy(state = raise.state.copy(candidates = listOf(candidate(7, .0))))
        val game = Game(weak, weak, fight).apply { front = { 30 } }
        val comeback = comeback(game).apply { grow(BATTLE, isSlow = false) }
        assertEquals(listOf("raise 7 20", "raise 7 25", "story"), game.done)

        // If there was no time for it, that goes on after the next battle, though the model says something else then
        val slow = Game(weak, weak, weak, fight.copy(state = weak.state)).apply { front = { 40 } }
        val later = comeback(slow).apply { grow(BATTLE, isSlow = false) }
        assertEquals(3, later.raised.size)
        later.grow(BATTLE, isSlow = false)
        assertEquals(listOf(7, 7, 7, 7), later.raised)
    }

    @Test
    fun `after a win nobody is raised who would not fight`() {
        val game = Game(raise).apply { front = { null } }
        comeback(game).grow(BATTLE, isSlow = false)

        assertEquals(listOf("story"), game.done)
    }

    @Test
    fun `after a defeat even the reserve is raised if nobody else is left`() {
        val game = Game(raise, raise, fight).apply { front = { null } }
        comeback(game).apply { lose() }.prepare()

        assertTrue("raise 7 20" in game.done, "${game.done}")
    }

    @Test
    fun `if raising does not work after a win, the story goes on without it`() {
        val game = Game(raise).apply { growth = 0 }
        val comeback = comeback(game).apply { grow(BATTLE, isSlow = false) }
        assertEquals(listOf("raise 7 20", "embers", "raise 7 20", "story"), game.done)

        game.done.clear()
        comeback.grow(BATTLE, isSlow = false)
        assertEquals(emptyList(), game.done)
        // After a defeat it is tried again
        comeback.lose()
        assertTrue(comeback.isUnderway)
    }

    private companion object {
        const val BATTLE = "1000101/3"
        const val SLOW = 99
        val NOTHING = advice(GrowthAction.LevelUp, helps = false)

        fun GrowthAdvice.isFor(materials: Boolean) = materials ==
            (isAscension || action == GrowthAction.SkillUp || action == GrowthAction.FarmMaterials)

        fun candidate(servant: Int, strength: Double, isInParty: Boolean = true, canLevel: Boolean = true) =
            GrowthCandidate(
                servant, isInParty, rarity = 4, level = 30, naturalLevel = 80, ascension = 0, skillLevel = 1.0, np = 1,
                advantage = 1.0, levelWin = .0, levelStrength = strength, skillWin = .0, canLevel, canAscend = false,
                canSkill = false, isSupport = false,
            )

        fun advice(action: GrowthAction, win: Double = 0.2, helps: Boolean = true, isAscension: Boolean = false) =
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
                skill = 2.takeIf { action == GrowthAction.SkillUp },
                classes = listOf("saber").takeIf { action == GrowthAction.FarmMaterials }.orEmpty(),
            )
    }
}
