package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEnemy
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback.End
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What [Comeback] does with the answers of any model, also with wrong ones. No real model is needed for that. */
class ComebackModelsTest {
    private class Game(models: Models) : ComebackGame {
        private val models = CheckedModels(models)
        val done = mutableListOf<String>()
        val log = mutableListOf<String>()
        private var level = 20
        var growth = 5

        /** `null` if it can't be read */
        var tens: Int? = 0

        /** Whether the game shows something unknown after a summon was paid */
        var losesResult = false
        var quartz = 900
        var banners = listOf(listOf(316, 335), emptyList(), listOf(415))

        /** The game goes to its title once while this is done */
        var titleAt: String? = null

        private fun did(what: String) {
            done += what
            if (what == titleAt) {
                titleAt = null
                throw ScreenLostException("The game went to its title")
            }
        }

        override fun ask(
            battle: String,
            wonIn: Int?,
            losses: Int,
            mayRaise: Boolean,
            mayUseMaterials: Boolean,
            summon: SummonKind?,
            banners: List<List<Int>>?,
        ) = models.next(nextQuestion(battle, wonIn, losses, mayRaise, mayUseMaterials, summon, banners))

        override fun withdraw() = did("withdraw")
        override fun level(servant: Int) = level
        override fun raise(servant: Int, level: Int): Boolean {
            did("raise $servant $level")
            this.level += growth

            return true
        }

        override fun raiseSkill(servant: Int, level: Int, skill: Int) = true.also { did("skill $servant $skill") }
        override fun ascend(servant: Int, level: Int) = true.also { did("ascend $servant") }
        override fun readChanges() = did("changes")
        override fun readEmbers() = did("embers")
        override fun readItems() = did("items")
        override fun openDaily(kind: Kind, level: Int, classes: List<String>): DailyQuest {
            did("open $kind $level")

            return DailyQuest(kind, level, 200)
        }

        override fun toStory() = did("story")
        override fun openSummons(kind: SummonKind) = did("summons $kind")
        override fun leaveSummons() = did("leave")
        override fun tens() = tens ?: throw ScreenLostException("The number of Friend Points can't be read")
        override fun summonTens(times: Int, onSummon: () -> Unit) {
            did("tens $times")
            repeat(times) {
                tens = tens!! - 1
                paid(onSummon)
            }
        }

        private fun paid(onSummon: () -> Unit) {
            onSummon()
            if (losesResult) throw ScreenLostException("The result of the summon did not appear")
        }

        override fun quartz() = quartz
        override fun pickups() = banners
        override fun summonEleven(pickup: List<Int>, onSummon: () -> Unit): Int {
            did("eleven $pickup")
            quartz -= 30
            paid(onSummon)

            return quartz
        }

        override fun log(text: String) {
            log += text
        }
    }

    private val everything = ComebackRules(
        maxDefeats = 3,
        mayRaise = true,
        mayUseMaterials = true,
        summons = SummonKind.entries,
    )
    private val onlyQuartz = everything.copy(summons = listOf(SummonKind.SaintQuartz))
    private val nothing = ComebackRules(maxDefeats = 3, mayRaise = false)

    /** Summons whenever it may, the first banner that is there */
    private val summoner = FakeModels(
        next = {
            if (it.summon == null) NextStep.GiveUp(isForbidden = false) else NextStep.Summon(it.banners?.first())
        },
    )
    private val FakeModels.questions get() = asked.map { it as NextQuestion }

    /** The first answer is for the screen of the defeat. */
    private fun fakes(vararg steps: NextStep): FakeModels {
        val left = steps.toMutableList()

        return FakeModels(next = { if (left.size > 1) left.removeAt(0) else left[0] })
    }

    private fun Game.play(rules: ComebackRules) = Comeback(rules, this).run { onDefeat(BATTLE) ?: prepare() }

    @Test
    fun `nothing is done that is not switched on`() {
        val steps = listOf(
            NextStep.Summon(),
            NextStep.Summon(listOf(415)),
            NextStep.RaiseLevel(OWN),
            NextStep.Ascend(OWN),
            NextStep.RaiseSkill(OWN, 1),
        ) + Kind.entries.map { NextStep.Farm(it, 40) }
        for (step in steps) {
            val game = Game(fakes(step))
            assertFailsWith<NoAnswerException>("$step") { game.play(nothing) }
            assertEquals(emptyList(), game.done)

            // It may also say so later
            val later = Game(fakes(NextStep.Fight, step))
            assertFailsWith<NoAnswerException>("$step") { later.play(nothing) }
            assertEquals(listOf("withdraw"), later.done)
        }
    }

    @Test
    fun `friend points are used before quartz whatever the model wants`() {
        val game = Game(summoner).apply { tens = 7 }

        assertEquals(End.TooHard, game.play(everything))
        assertEquals(
            listOf("tens 5", "tens 2", "eleven [316, 335]"),
            game.done.filter { it.startsWith("tens") || it.startsWith("eleven") },
        )
    }

    @Test
    fun `friend points that can't be read do not lead to quartz`() {
        val game = Game(summoner).apply { tens = null }

        assertFailsWith<ScreenLostException> { game.play(everything) }
        assertEquals(listOf("withdraw", "summons FriendPoints"), game.done)
        assertEquals(900, game.quartz)
    }

    @Test
    fun `a summon counts once it is paid, also if its result is never seen`() {
        for ((rules, counts) in listOf(everything to listOf(1, 0), onlyQuartz to listOf(0, 1))) {
            val game = Game(summoner).apply {
                tens = 3
                losesResult = true
            }
            val comeback = Comeback(rules, game).apply { onDefeat(BATTLE) }

            assertFailsWith<ScreenLostException> { comeback.prepare() }
            assertEquals(counts, listOf(comeback.summons, comeback.quartzSummons))
        }
    }

    /** As when the game goes to its title, where the run begins again */
    @Test
    fun `the rest of the friend points is used before quartz after an interruption`() {
        val game = Game(summoner).apply {
            tens = 3
            losesResult = true
        }
        val comeback = Comeback(everything, game).apply { onDefeat(BATTLE) }
        assertFailsWith<ScreenLostException> { comeback.prepare() }
        game.losesResult = false

        assertEquals(End.TooHard, comeback.prepare())
        assertEquals(
            listOf("tens 3", "tens 2", "eleven [316, 335]"),
            game.done.filter { it.startsWith("tens") || it.startsWith("eleven") },
        )
        assertEquals(listOf(3, 1), listOf(comeback.summons, comeback.quartzSummons))
    }

    /** Its servants are there already, though nothing is left for another one. The next answer may be about anything. */
    @Test
    fun `what was summoned before an interruption is read before the next question`() {
        for (rules in listOf(everything.copy(summons = listOf(SummonKind.FriendPoints)), onlyQuartz)) {
            for (isOver in listOf(true, false)) {
                lateinit var game: Game
                val models = FakeModels(
                    next = {
                        if (it.summon == null || (isOver && !game.losesResult)) {
                            NextStep.Fight
                        } else {
                            NextStep.Summon(it.banners?.first())
                        }
                    },
                )
                game = Game(models).apply {
                    tens = 1
                    quartz = 30
                    losesResult = true
                }
                val comeback = Comeback(rules, game).apply { onDefeat(BATTLE) }
                assertFailsWith<ScreenLostException> { comeback.prepare() }
                game.losesResult = false
                game.done.clear()
                val asked = models.questions.size

                assertNull(comeback.prepare())
                assertEquals(listOf("changes", "embers"), game.done.take(2), "$rules")
                assertEquals(1, game.done.count { it == "changes" }, "${game.done}")
                // Somebody new makes it another try
                assertEquals(0, models.questions[asked].losses)
            }
        }
    }

    @Test
    fun `reading what was summoned is done again if it is interrupted`() {
        for (at in listOf("leave", "changes", "embers")) {
            val game = Game(summoner).apply {
                tens = 1
                titleAt = at
            }
            val comeback = Comeback(everything.copy(summons = listOf(SummonKind.FriendPoints)), game)
            comeback.onDefeat(BATTLE)
            assertFailsWith<ScreenLostException> { comeback.prepare() }
            assertEquals(at, game.done.last())
            game.done.clear()

            assertEquals(End.TooHard, comeback.prepare())
            // Nothing is left for another one, and it was read
            assertEquals(listOf("changes", "embers"), game.done.take(2), at)
            assertEquals(1, game.done.count { it == "changes" }, "$at: ${game.done}")
        }
    }

    @Test
    fun `quartz three times for one battle at most`() {
        val game = Game(summoner)

        assertEquals(End.TooHard, game.play(onlyQuartz))
        assertEquals(3, game.done.count { it.startsWith("eleven") })
        assertEquals(810, game.quartz)
        // The third time is counted already then, but it is still about quartz
        val asked = summoner.questions.filter { it.banners != null }
        assertEquals(List(3) { SummonKind.SaintQuartz }, asked.map { it.summon })
        assertEquals(listOf(listOf(316, 335), listOf(415)), asked.first().banners)
    }

    @Test
    fun `a banner that nobody has read`() {
        for (banner in listOf(listOf(316), emptyList(), null)) {
            val game = Game(FakeModels(next = { NextStep.Summon(banner.takeIf { _ -> it.banners != null }) }))

            assertFailsWith<NoAnswerException>("$banner") { game.play(onlyQuartz) }
            assertEquals(listOf("withdraw", "summons SaintQuartz"), game.done)
            assertEquals(900, game.quartz)
        }
    }

    @Test
    fun `any other step with banners spends nothing`() {
        val others = listOf(
            NextStep.Fight,
            NextStep.RaiseLevel(OWN),
            NextStep.Farm(Kind.Embers, 40),
            NextStep.GiveUp(isForbidden = true),
        )
        for (other in others) {
            val models = FakeModels(
                next = {
                    when {
                        it.banners != null -> other
                        it.summon != null -> NextStep.Summon()
                        else -> NextStep.Fight
                    }
                },
            )
            val game = Game(models)

            assertNull(game.play(onlyQuartz))
            assertEquals(listOf("withdraw", "summons SaintQuartz", "leave", "story"), game.done, "$other")
            assertEquals(900, game.quartz)
        }
    }

    @Test
    fun `nobody is asked about banners without enough quartz or without banners`() {
        for (set in listOf<Game.() -> Unit>({ quartz = 29 }, { banners = listOf(emptyList()) })) {
            val models = fakes(NextStep.Summon(), NextStep.Summon(), NextStep.Fight)
            val game = Game(models).apply(set)

            assertNull(game.play(onlyQuartz))
            assertEquals(listOf("withdraw", "summons SaintQuartz", "leave", "story"), game.done)
            assertTrue(models.questions.all { it.banners == null })
        }
    }

    @Test
    fun `the same servant again and again`() {
        val always = fakes(NextStep.RaiseLevel(OWN))
        val game = Game(always)
        assertEquals(End.TooHard, game.play(everything))
        assertEquals(12, game.done.count { it.startsWith("raise") })

        val stuck = Game(always).apply { growth = 0 }
        assertEquals(End.RaiseFailed, stuck.play(everything))
        assertEquals(2, stuck.done.count { it.startsWith("raise") })
    }

    /** The last question is only there to show what has become of the third one. */
    @Test
    fun `three times after a win at most`() {
        val models = FakeModels(next = { if (it.mayRaise) NextStep.RaiseLevel(OWN) else NextStep.Fight })
        val game = Game(models)
        Comeback(everything, game).grow(BATTLE, turns = 7)

        assertEquals(listOf("raise 7 20", "raise 7 25", "raise 7 30", "story"), game.done)
        assertEquals(listOf(true, true, true, false), models.questions.map { it.mayRaise })
        assertTrue(models.questions.none { it.wonIn != 7 || it.summon != null })
        assertTrue(models.questions.last().run { !mayUseMaterials && account == models.questions.first().account })
    }

    /** Its answer to the last question is not needed, so that does not end the run. A broken model still does. */
    @Test
    fun `no answer after the third time`() {
        val raised = listOf("raise 7 20", "raise 7 25", "raise 7 30")
        fun failing(e: Exception) = Game(FakeModels(next = { if (it.mayRaise) NextStep.RaiseLevel(OWN) else throw e }))
        for (game in listOf(Game(fakes(NextStep.RaiseLevel(OWN))), failing(IllegalArgumentException("Nobody knows")))) {
            Comeback(everything, game).grow(BATTLE, turns = 7)
            assertEquals(raised + "story", game.done)
        }

        val broken = failing(IllegalStateException("Broken"))
        assertFailsWith<IllegalStateException> { Comeback(everything, broken).grow(BATTLE, turns = 7) }
        assertEquals(raised, broken.done)
    }

    @Test
    fun `nothing but raising after a win`() {
        val steps = Kind.entries.map { NextStep.Farm(it, 40) } + NextStep.Summon() + NextStep.GiveUp(isForbidden = true)
        for (step in steps) {
            val game = Game(fakes(step))

            assertFailsWith<NoAnswerException>("$step") { Comeback(everything, game).grow(BATTLE, turns = 3) }
            assertEquals(emptyList(), game.done)
        }
    }

    /** The screen of the defeat is still there then. */
    @Test
    fun `no answer after a defeat`() {
        for ((thrown, expected) in listOf(
            IllegalArgumentException("Nobody knows") to NoAnswerException::class,
            IllegalStateException("Broken") to IllegalStateException::class,
        )) {
            val game = Game(FakeModels(next = { throw thrown }))

            assertEquals(thrown.message, assertFailsWith(expected) { game.play(everything) }.message)
            assertEquals(emptyList(), game.done)
        }
    }

    @Test
    fun `what a step is for is only logged when it is carried out`() {
        val game = Game(
            object : Models by FakeModels() {
                override fun next(question: NextQuestion) = NextAnswer(NextStep.Fight, listOf("always"), "the step")
            },
        )

        assertNull(game.play(everything))
        assertEquals(listOf("always", "always", "the step"), game.log.drop(1))
    }

    private companion object {
        const val BATTLE = "1000101/3"
        const val OWN = 7
    }
}

/** A question for when only the rules matter, and not who is there */
internal fun nextQuestion(
    battle: String,
    wonIn: Int?,
    losses: Int,
    mayRaise: Boolean,
    mayUseMaterials: Boolean,
    summon: SummonKind?,
    banners: List<List<Int>>?,
) = NextQuestion(
    Account(listOf(OwnedServant(7, 20, 90))),
    DeckQuest(battle, emptySet(), listOf(listOf(DeckEnemy("saber", hp = 1, atk = 1)))),
    wonIn,
    losses,
    wasLost = wonIn == null,
    friends = emptyList(),
    mayRaise,
    mayUseMaterials,
    summon,
    banners,
)
