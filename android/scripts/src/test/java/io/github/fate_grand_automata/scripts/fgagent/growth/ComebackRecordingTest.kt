package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRoster
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.ai.sheba.StoryPlanner
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAction
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdvice
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdviser
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthCandidate
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthDecider
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NoAnswerException
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.fgagent.QuestHelp
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.StoryComeback
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.account.DailyWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedMaterials
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseWalk
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalk
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.WithdrawWalk
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStoryBattle
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback.End
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.clearAllMocks
import io.mockk.clearConstructorMockk
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkConstructor
import io.mockk.unmockkConstructor
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.random.Random
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * What the app does in the game after a battle that was lost or won, how that ends and what it says about it, compared
 * with `growth/comeback.txt`. The code from before the models were behind the contract has written that, so it shows
 * whether anything changes on the way there.
 *
 * In one half the answers of Trismegistus are scripted, in the other one everything that decides is real. Only
 * [Scripted.comeback] and [Story.comeback] know how the deciding is wired up.
 *
 * With other models or game data the answers are different ones. The file that a failed test leaves in `build` is the
 * new one then.
 */
class ComebackRecordingTest {
    private lateinit var story: Story

    /** The screens are read and tapped elsewhere. Here they show and do what the [story] says. */
    @BeforeEach
    fun replaceScreens() {
        mockkConstructor(*WALKS)
        every { anyConstructed<WithdrawWalk>().leave() } answers { story.does("withdraws") }
        every { anyConstructed<TerminalWalk>().open() } answers { story.does("goes to the Terminal") }
        every { anyConstructed<RaiseWalk>().raise(any(), any()) } answers { story.raise(firstArg(), secondArg()) }
        every { anyConstructed<RaiseWalk>().raised(any(), any()) } answers { story.raised(firstArg(), secondArg()) }
        every { anyConstructed<RaiseWalk>().raiseSkill(any(), any(), any(), any()) } answers {
            story.raiseSkill(firstArg(), secondArg(), thirdArg(), arg(3))
        }
        every { anyConstructed<RaiseWalk>().ascend(any(), any(), any()) } answers {
            story.ascend(firstArg(), secondArg(), thirdArg())
        }
        every { anyConstructed<DailyWalk>().open(any(), any(), any()) } answers {
            story.openDaily(firstArg(), secondArg(), thirdArg())
        }
        every { anyConstructed<SummonWalk>().open() } answers { story.does("opens the summons") }
        every { anyConstructed<SummonWalk>().leave() } answers { story.does("leaves the summons") }
        every { anyConstructed<SummonWalk>().tens() } answers { story.tens }
        every { anyConstructed<SummonWalk>().summonTens(any(), any()) } answers {
            repeat(firstArg()) { secondArg<() -> Unit>()() }
            story.summonTens(firstArg())
        }
        every { anyConstructed<SummonWalk>().quartz() } answers { story.quartz }
        every { anyConstructed<SummonWalk>().pickups() } answers { story.lookAtBanners() }
        every { anyConstructed<SummonWalk>().summonEleven(any(), any(), any()) } answers {
            secondArg<() -> Unit>()()
            story.summonEleven(firstArg())
        }
    }

    @AfterEach
    fun restoreScreens() = unmockkConstructor(*WALKS)

    @Test
    fun `the same steps as before`() {
        val cases = situations + (1..RANDOM_SCRIPTS).map { seed -> "script $seed" to { randomScript(Random(seed)) } } +
            storySituations + (1..STORIES).flatMap { seed ->
                listOf(true, false).map { isLost ->
                    "battle $seed ${if (isLost) "lost" else "won"}" to { randomStory(Random(seed), isLost) }
                }
            }
        val now = cases.flatMap { (name, play) ->
            val said = play().said
            // They would keep each other, with all that they were asked, and that is more than fits into the memory
            clearAllMocks(constructorMocks = false)
            clearConstructorMockk(*WALKS, answers = false)

            listOf("== $name") + said
        }
        val before = RECORDING.takeIf { it.exists() }?.readLines().orEmpty()
        if (now != before) File("build/${RECORDING.name}").writeText(now.joinToString("\n", postfix = "\n"))

        // One by one, as the first difference says more than all of them
        val (old, new) = listOf(before, now).map(::byCase)
        assertEquals(old.keys, new.keys)
        for ((name, lines) in new) {
            assertEquals(old.getValue(name).joinToString("\n"), lines.joinToString("\n"), name)
        }
        // Otherwise it would say nothing
        for (what in End.entries.map { "ends: $it" } + "tries again" + "stops: ") {
            assertTrue(before.count { it.startsWith(what) } >= MIN_OF_EACH, "Hardly any '$what'")
        }
    }

    private fun byCase(lines: List<String>): Map<String, List<String>> {
        val starts = lines.indices.filter { lines[it].startsWith("== ") }

        return starts.zip(starts.drop(1) + lines.size)
            .associate { (from, to) -> lines[from] to lines.subList(from, to) }
    }

    /** What the app is asked to do, whoever decides about it */
    private interface Asked {
        val isUnderway: Boolean

        /** @param battle `null` for a daily quest, or if it isn't known */
        fun onDefeat(battle: String?): End?
        fun prepare(): End?
        fun onWin(battle: String, isSlow: Boolean)
        fun report(): String
    }

    /** A run of the app, with the game around it */
    private abstract class Run {
        /** What the app did, with the log */
        val said = mutableListOf<String>()
        abstract val app: Asked

        fun does(what: String) {
            said += what
        }

        fun log(text: String) = does("  $text")

        /** The daily quest that is open was won, which nobody tells the app */
        open fun onDailyWon() = Unit

        /** Before a battle of the story */
        open fun putParty() = Unit

        /** @return whether the story goes on. If not, that was the end of the run */
        fun lose(battle: String?, isDailyLost: () -> Boolean = { false }): Boolean {
            said += "-- lost ${battle ?: "something unknown"}"

            return goesOn {
                var end = app.onDefeat(battle)
                while (end == null) {
                    end = app.prepare()
                    if (end != null || !app.isUnderway) break
                    if (isDailyLost()) {
                        said += "the daily quest is lost"
                        end = app.onDefeat(null)
                    } else {
                        said += "the daily quest is won"
                        onDailyWon()
                    }
                }
                said += end?.let { "ends: $it" } ?: "tries again"

                end == null
            }
        }

        fun win(battle: String, isSlow: Boolean = false): Boolean {
            said += "-- won $battle${if (isSlow) ", slowly" else ""}"

            return goesOn {
                app.onWin(battle, isSlow)
                said += "goes on"

                true
            }
        }

        private fun goesOn(play: () -> Boolean) = try {
            play().also { if (it) putParty() }
        } catch (e: Exception) {
            // These end a run of the app. Anything else is a mistake in here
            if (ENDING.none { it.isInstance(e) }) throw e
            said += "stops: ${e.message}"
            false
        }

        fun play(random: Random, isFirstLost: Boolean, battle: () -> String) {
            var now = battle()
            var isLost = isFirstLost
            for (i in 1..random.nextInt(2, 6)) {
                val isOn = if (isLost) {
                    lose(now.takeUnless { random.chance(3) }) { random.chance(25) }
                } else {
                    win(now, isSlow = random.chance(50))
                }
                if (!isOn) break
                if (!isLost || random.chance(20)) now = battle()
                isLost = random.chance(60)
            }
            said += app.report()
        }
    }

    // -- with the answers of a script ---------------------------------------------------------------

    /**
     * @param script what Trismegistus says, first what it likes best. It goes on whenever something was done in the
     * game, and not when it is asked: the same question has the same answer. The last one stays. `null` = it can't say
     * anything
     */
    private class Scripted(private val rules: ComebackRules, private val script: List<List<GrowthAdvice>?>) : Run() {
        private var turn = 0
        val levels = mutableMapOf<Int, Int>()

        /** The level in the game, where the account was read before somebody was raised by hand */
        val real = mutableMapOf<Int, Int>()

        /** How many levels an enhancement adds, each time. The last one stays */
        var growth = listOf(5)

        /** Whether the game takes the materials, in the same way */
        var isPaid = listOf(true)

        /** Who has a place in the front line once raised, and from which level on */
        var front: (Int) -> Int? = { 0 }
        var today = setOf(Kind.Embers to 5, Kind.Embers to 10, Kind.Embers to 25, Kind.Qp to 10, Kind.Training to 25)
        var tens = 0
        var quartz: Int? = 0
        var rated = mapOf(listOf(316, 335) to .02, listOf(415) to .05)

        /**
         * What today's interfaces look like: [advise], [wouldFight] and [rate] go to [GrowthDecider], and everything
         * else is done in the game.
         */
        private val decider = GrowthDecider(
            object : GrowthAdviser {
                override fun advise(question: NextQuestion, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean) =
                    this@Scripted.advise(question.losses, mayUseMaterials, isUseful)

                override fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean) =
                    this@Scripted.wouldFight(servant, isRaised)

                override fun ratePickups(question: NextQuestion, banners: List<List<Int>>) = rate(banners)
                override fun isSlow(question: NextQuestion) = question.wonIn == SLOW
                override fun isEasy(question: NextQuestion, quest: FarmQuest) = error("Nobody is raised ahead")
            },
        )
        private val comeback = Comeback(
            rules,
            object : ComebackGame {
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

                override fun withdraw() = does("withdraws")
                override fun level(servant: Int) = this@Scripted.level(servant)
                override fun raise(servant: Int, level: Int) = this@Scripted.raise(servant, level)
                override fun raiseSkill(servant: Int, level: Int, skill: Int) =
                    pay("raises skill $skill of No.$servant Lv.$level")

                override fun ascend(servant: Int, level: Int) = pay("ascends No.$servant Lv.$level")
                override fun readChanges() = does("reads the servants")
                override fun readEmbers() = does("reads the embers")
                override fun readItems() = does("reads the items")
                override fun openDaily(kind: Kind, level: Int, classes: List<String>) =
                    this@Scripted.openDaily(kind, level, classes)

                override fun toStory() = does("goes back to the story")
                override fun openSummons(kind: SummonKind) = does("opens the summons for $kind")
                override fun leaveSummons() = does("leaves the summons")
                override fun tens() = tens
                override fun summonTens(times: Int, onSummon: () -> Unit) {
                    repeat(times) { onSummon() }
                    this@Scripted.summonTens(times)
                }

                override fun quartz() = quartz
                override fun pickups() = rated.keys.toList() + listOf(emptyList(), listOf(NOBODY))
                override fun summonEleven(pickup: List<Int>, onSummon: () -> Unit): Int? {
                    onSummon()

                    return this@Scripted.summonEleven(pickup)
                }

                /** Only the real battles have the line about who would not fight. */
                override fun log(text: String) {
                    if ("in the front line beside a friend" !in text) this@Scripted.log(text)
                }
            },
        )

        override val app = object : Asked {
            override val isUnderway get() = comeback.isUnderway
            override fun onDefeat(battle: String?) = comeback.onDefeat(battle)
            override fun prepare() = comeback.prepare()
            override fun onWin(battle: String, isSlow: Boolean) = comeback.grow(battle, turns = if (isSlow) SLOW else 1)

            override fun report() = with(comeback) {
                "$defeats defeats, raised $raised, farmed $farmed, summons $summons and $quartzSummons"
            }
        }

        private fun level(servant: Int) = levels[servant] ?: 20

        private fun advise(losses: Int, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean): GrowthAdvice {
            val choices = requireNotNull(script[minOf(turn, script.lastIndex)]) { "No party of this account fits" }
            val possible = choices.filter { mayUseMaterials || !it.takesMaterials() }
            val advice = possible.firstOrNull { it.servant?.let(isUseful) != false }
                ?: if (possible.isEmpty()) NOTHING else FIGHT

            return advice.copy(
                level = advice.servant?.let(::level),
                state = advice.state.copy(
                    win = maxOf(advice.state.win - losses * .05, .0),
                    candidates = advice.state.candidates.map { it.copy(level = level(it.servant)) },
                ),
            )
        }

        private fun wouldFight(servant: Int, isRaised: Boolean): Boolean {
            val from = front(servant) ?: return false

            return isRaised || level(servant) >= from
        }

        private fun rate(pickups: List<List<Int>>) = rated.filterKeys { it in pickups }

        private fun raise(servant: Int, level: Int): Boolean {
            does("raises No.$servant Lv.$level")
            turn++
            real.remove(servant)?.let {
                levels[servant] = it
                return false
            }
            levels[servant] = level(servant) + growth.first()
            growth = growth.drop(1).ifEmpty { growth }

            return true
        }

        private fun pay(what: String): Boolean {
            does(what)
            turn++

            return isPaid.first().also { isPaid = isPaid.drop(1).ifEmpty { isPaid } }
        }

        private fun openDaily(kind: Kind, level: Int, classes: List<String>): DailyQuest? {
            val open = today.filter { it.first == kind && it.second <= level }.maxOfOrNull { it.second }
            does("looks for $kind Lv.$level $classes, and there is ${open ?: "none"}")
            if (open != null) turn++

            return open?.let { DailyQuest(kind, it, 200) }
        }

        private fun summonTens(times: Int) {
            does("summons $times times ten with Friend Points")
            turn++
            tens -= times
        }

        private fun summonEleven(pickup: List<Int>): Int? {
            does("summons eleven with Saint Quartz, for $pickup")
            turn++
            quartz = quartz!! - SummonKind.SaintQuartz.cost

            return quartz
        }
    }

    private fun scripted(
        vararg script: GrowthAdvice?,
        rules: ComebackRules = ComebackRules(maxDefeats = 3, mayRaise = true),
        set: Scripted.() -> Unit = {},
        play: Run.() -> Unit = { lose(BATTLE) },
    ): Run = Scripted(rules, script.map { it?.let(::listOf) }).apply(set).apply(play).apply { said += app.report() }

    /** Those of [ComebackTest] */
    private val situations: List<Pair<String, () -> Run>> = run {
        val raise = advice(GrowthAction.LevelUp)
        val embers = advice(GrowthAction.FarmEmbers)
        val qp = advice(GrowthAction.FarmQp)
        val skill = advice(GrowthAction.SkillUp)
        val ascension = advice(GrowthAction.LevelUp, isAscension = true)
        val training = advice(GrowthAction.FarmMaterials)
        val steps = listOf(raise, embers, qp, skill, ascension, training)

        val nothing = ComebackRules(maxDefeats = 3, mayRaise = false)
        val materials = ComebackRules(maxDefeats = 3, mayRaise = true, mayUseMaterials = true)
        fun summons(vararg kinds: SummonKind) = ComebackRules(maxDefeats = 3, mayRaise = true, summons = kinds.toList())
        val points = summons(SummonKind.FriendPoints)
        val saintQuartz = summons(SummonKind.SaintQuartz)

        listOf<Pair<String, () -> Run>>(
            "a servant is raised" to { scripted(raise, raise, FIGHT) },
            "the account was not up to date" to { scripted(raise, raise, FIGHT, set = { real[7] = 24 }) },
            "embers are farmed first" to { scripted(embers, raise, FIGHT) },
            "after QP only that is read" to { scripted(qp, FIGHT) },
            "a daily quest that was lost" to { scripted(embers) { lose(BATTLE) { true } } },
            "without a daily quest" to { scripted(embers, set = { today = emptySet() }) },
            "nothing helps any more" to { scripted(raise, NOTHING) },
            "embers that change nothing" to { scripted(raise, set = { growth = listOf(0) }) },
            "skills" to { scripted(skill, FIGHT, rules = materials.copy(mayRaise = false)) },
            "ascensions" to { scripted(ascension, FIGHT, rules = materials.copy(mayRaise = false)) },
            "materials that the game does not take" to {
                scripted(skill, rules = materials, set = { isPaid = listOf(false) })
            },
            "materials are farmed" to { scripted(training, FIGHT, rules = materials) },
            "it summons if nothing else helps" to {
                scripted(NOTHING, raise, FIGHT, rules = points, set = { tens = 22 })
            },
            "quartz is not switched on" to { scripted(NOTHING, set = { quartz = 300 }) },
            "quartz is not switched on, but Friend Points are" to {
                scripted(NOTHING, rules = points, set = { quartz = 300 })
            },
            "the best one who is picked up" to {
                scripted(NOTHING, FIGHT, rules = saintQuartz, set = { quartz = 45 })
            },
            "nobody who is picked up helps" to {
                scripted(
                    NOTHING,
                    rules = saintQuartz,
                    set = {
                        quartz = 900
                        rated = emptyMap()
                    },
                )
            },
            "Friend Points before quartz" to {
                scripted(
                    NOTHING,
                    rules = summons(SummonKind.FriendPoints, SummonKind.SaintQuartz),
                    set = {
                        tens = 2
                        quartz = 900
                    },
                )
            },
            "the steps before one try" to { scripted(raise) },
            "after the last try" to {
                scripted(FIGHT, rules = ComebackRules(maxDefeats = 2, mayRaise = true)) {
                    repeat(3) { lose(BATTLE) }
                    lose(OTHER)
                }
            },
            "without tries" to { scripted(FIGHT, rules = ComebackRules(maxDefeats = 0, mayRaise = true)) },
            "without knowing the battle" to { scripted(FIGHT) { lose(null) } },
            "nobody can say anything" to { scripted(null) },
            "nobody can say anything any more" to { scripted(raise, null) },
            "nobody can say anything after a win" to { scripted(null) { win(BATTLE) } },
            "raised after a win" to { scripted(raise, raise, FIGHT) { win(BATTLE) } },
            "the story does not wait forever" to { scripted(raise) { repeat(2) { win(BATTLE) } } },
            "nothing is allowed after a win" to { scripted(raise, rules = nothing) { win(BATTLE, isSlow = true) } },
            "materials after a win" to { scripted(ascension, skill, FIGHT, rules = materials) { win(BATTLE) } },
            "too weak for the front line" to {
                val weak = raise.with(candidate(7, .0))
                scripted(weak, weak, weak, FIGHT.with(candidate(7, .0)), set = { front = { 40 } }) {
                    repeat(2) { win(BATTLE) }
                }
            },
            "nobody is raised who would not fight" to {
                scripted(raise, FIGHT, set = { front = { null } }) {
                    win(BATTLE)
                    lose(BATTLE)
                }
            },
            "raising does not work after a win" to {
                scripted(raise, set = { growth = listOf(0) }) {
                    repeat(2) { win(BATTLE) }
                    lose(BATTLE)
                }
            },
        ) + steps.map { step -> "${step.text()} is not allowed" to { scripted(step, rules = nothing) } } +
            steps.flatMap { step ->
                listOf(nothing, materials).map { rules ->
                    "${step.text()} does not help, raising ${rules.mayRaise}" to {
                        scripted(step.copy(helps = false), rules = rules)
                    }
                }
            } +
            listOf(true, false).map { mayRaise ->
                "often won, raising $mayRaise" to {
                    scripted(
                        advice(GrowthAction.LevelUp, win = .6, helps = !mayRaise),
                        rules = nothing.copy(mayRaise = mayRaise),
                    )
                }
            } +
            listOf(99, 7, 0).map { tens ->
                "$tens times ten" to { scripted(NOTHING, rules = points, set = { this.tens = tens }) }
            } +
            listOf(45, 29, null, 75, 900).map { quartz ->
                "$quartz quartz" to { scripted(NOTHING, rules = saintQuartz, set = { this.quartz = quartz }) }
            } +
            listOf(embers, training, FIGHT, NOTHING, ascension, skill).map { step ->
                "${step.text()} after a win, helps ${step.helps}" to {
                    scripted(step, rules = points, set = { tens = 5 }) { win(BATTLE) }
                }
            } +
            listOf(true, false).map { isSlow ->
                "a battle that is won anyway, slow $isSlow" to {
                    val won = advice(GrowthAction.Fight, win = .97)
                    val some = won.with(
                        candidate(1, .01),
                        candidate(2, .05),
                        candidate(3, .04),
                        candidate(4, .3).copy(isInParty = false),
                        candidate(5, .3).copy(canLevel = false),
                    )
                    scripted(some, won.with(candidate(1, .01))) { win(BATTLE, isSlow) }
                }
            }
    }

    private fun randomScript(random: Random): Run {
        val who = listOf(7, 12, 64, 351)
        val rules = ComebackRules(
            maxDefeats = random.nextInt(1, 5),
            mayRaise = random.chance(80),
            mayUseMaterials = random.chance(50),
            summons = randomSummons(random),
        )
        val script = List(random.nextInt(2, 12)) {
            val candidates = who.map {
                candidate(it, random.nextInt(8) / 100.0)
                    .copy(isInParty = random.chance(70), canLevel = random.chance(80))
            }
            List(random.nextInt(1, 4)) {
                advice(
                    ACTIONS.random(random),
                    win = random.nextInt(65) / 100.0,
                    helps = random.chance(65),
                    isAscension = random.chance(30),
                    servant = if (random.chance(60)) who.first() else who.random(random),
                ).with(*candidates.toTypedArray())
            }.takeUnless { random.chance(2) }
        }

        return Scripted(rules, script).apply {
            who.forEach { levels[it] = random.nextInt(1, 60) }
            who.filter { random.chance(15) }.forEach { real[it] = levels.getValue(it) + random.nextInt(5) }
            val trouble = if (random.chance(25)) 80 else 10
            growth = List(10) { if (random.chance(trouble)) 0 else random.nextInt(1, 15) }
            isPaid = List(10) { !random.chance(trouble) }
            val places = who.associateWith { if (random.chance(25)) null else random.nextInt(70) }
            front = places::getValue
            today = today.filter { random.chance(75) }.toSet()
            tens = random.nextInt(20)
            quartz = listOf(null, 0, 29, 30, 75, 900).random(random)
            rated = rated.filterKeys { random.chance(60) }
            play(random, isFirstLost = random.chance(70)) { listOf(BATTLE, OTHER).random(random) }
        }
    }

    // -- with the real answers ----------------------------------------------------------------------

    /** What the player has switched on */
    private class Switches(
        val defeats: Int = 3,
        val raises: Boolean = true,
        val materials: Boolean = false,
        var summons: List<SummonKind> = emptyList(),
    )

    /**
     * @param real what is there in the game
     * @param known the same, as the app has read it last
     */
    private inner class Story(
        private val random: Random,
        private var real: Account,
        private var known: Account,
        private val friends: List<StoryFriend>,
        private val switches: Switches,
    ) : Run() {
        var tens = 0
        var quartz: Int? = 0
        var banners = emptyList<List<Int>>()
        var today = emptyList<DailyQuest>()

        /** While the banners are looked at */
        var onBanners: () -> Unit = {}

        /** In percent, how often the game shows something else than it should */
        var trouble = 0
        private var battle = ""
        private var daily: DailyQuest? = null

        init {
            story = this
        }

        private val api = mockk<HarnessApi>(relaxUnitFun = true) {
            every { prefs } returns mockk<IPreferences> {
                every { parties[any()] } returns PartyPick.Ai
                every { scriptMode } returns ScriptModeEnum.AiStory
                every { recommendedParty } returns STORY_PARTY
                every { gameServer } returns GameServer.Kr
                every { storyMaxDefeats } returns switches.defeats
                every { storyRaises } returns switches.raises
                every { storyMaterials } returns switches.materials
                every { storySummons } answers { SummonKind.FriendPoints in switches.summons }
                every { storyQuartzSummons } answers { SummonKind.SaintQuartz in switches.summons }
            }
            every { talk } returns mockk<RunTalk> {
                every { say(any()) } answers { this@Story.log(firstArg<String>()) }
            }
            every { images } returns mockk<IImageLoader> {
                every { get(any(), any()) } returns pattern(PICTURE)
            }
            every { pictures } returns mockk<Pictures> pictures@{
                every { this@pictures[any()] } returns pattern(PICTURE)
                every { folder(any(), any()) } answers {
                    PICTURES.getValue(firstArg()).associateWith { pattern(PICTURE) }
                }
            }
        }

        private fun pattern(pixels: Pixels) = mockk<Pattern>(relaxUnitFun = true) { every { pixels() } returns pixels }

        private val accounts = mockk<AccountFiles> {
            every { catalog } returns AccountSamples.catalog
            every { account() } answers { known }
            every { save(any()) } answers { known = firstArg() }
        }
        private val scanner = mockk<AccountScanner> {
            every { readers } returns mockk(relaxed = true) {
                every { menus } returns mockk(relaxed = true) {
                    every { find(any(), MenuMark.CloseNews) } returns null
                }
            }
            every { readChanges() } answers {
                does("reads the servants")
                known = known.copy(servants = real.servants)
            }
            every { read(any(), any(), any()) } answers {
                val part = firstArg<AccountPart>()
                does("reads $part")
                known = if (part == AccountPart.Items) {
                    known.copy(qp = real.qp, items = real.items)
                } else {
                    known.copy(materials = real.materials)
                }
            }
        }
        private val help = mockk<QuestHelp> {
            every { receiveRewards(any()) } answers { does("takes the rewards, for ${firstArg<Int>()} quartz") }
        }

        /** What today's classes need */
        private val comeback = run {
            val files = mockk<AiFiles> { every { storyBattles } returns STORY.values.toList() }
            val decks = mockk<DeckFiles> {
                every { deckBook } returns Decks.book
                every { deckStories } returns Decks.stories
                every { growthCosts } returns COSTS
            }
            val nets = mockk<ModelFiles> {
                every { formatOf(any()) } answers { BundledModel.usual(firstArg()).format }
                every { openDeckNet() } returns deckNet
                every { openGrowthNet() } returns growthNet
            }
            val models = CheckedModels(CurrentModels(nets, files, decks, accounts))
            val missing = MissingServants(accounts)
            val parties = StoryParties(
                api,
                hud = mockk(),
                screen = mockk(),
                accounts,
                files,
                decks,
                scanner,
                finder = mockk(),
                shown = mockk(),
                button = mockk(),
                models,
                missing,
            ).also { it.friends = friends }

            StoryComeback(
                api,
                screen = mockk(relaxed = true),
                accounts,
                scanner,
                decks,
                parties,
                menu = mockk(),
                help,
                notes = mockk(relaxUnitFun = true),
                models,
                missing,
            )
        }

        override val app = object : Asked {
            override val isUnderway get() = comeback.isUnderway

            override fun onDefeat(battle: String?): End? {
                if (battle != null) this@Story.battle = battle

                return comeback.onDefeat(battle?.let(STORY::getValue))
            }

            override fun prepare() = comeback.prepare()

            /** As `AiStory` does it */
            override fun onWin(battle: String, isSlow: Boolean) {
                this@Story.battle = battle
                val waves = STORY.getValue(battle).waves.size
                comeback.onWin(STORY.getValue(battle), turns = 3 * waves + if (isSlow) 1 else 0)
                if (comeback.isGrowing) comeback.grow()
            }

            override fun report() = "${comeback.report}"
        }

        /** Whoever was raised can only fight if there is a new party. */
        override fun putParty() {
            val limit = known.partyLimit?.let {
                DeckLimit(it) { servant, ce -> PARTY_COSTS.of(servant.number, ce?.number) }
            }
            val party = try {
                StoryPlanner(Decks.book, Decks.net).plan(
                    DeckRoster.of(known, Decks.book),
                    Decks.stories.quest(Decks.stories.battle(battle) ?: return),
                    friends,
                    limit,
                    known.storyParty,
                    raised = known.raised,
                )
            } catch (_: IllegalArgumentException) {
                return
            }
            known = known.withStoryParty(STORY_PARTY, party.members)
        }

        private fun troubles(): Boolean = random.chance(trouble)

        private fun owned(servant: Int) = real.servants.first { it.number == servant }

        fun raise(servant: Int, level: Int): Boolean {
            does("raises No.$servant Lv.$level")
            if (troubles()) throw ScreenLostException("The list of servants did not open")
            val now = owned(servant)
            if (now.level != level) return false
            val embers = real.materials.embers.getOrDefault(EMBERS, 0)
            val used = minOf(embers, 20)
            val exp = exp(now.level) + used * EMBER_EXP
            val after = (now.level..maxOf(now.level, now.maxLevel)).last { exp(it) <= exp }
            real = real.withLevelRaised(servant, after, maxOf(real.qp!! - used * 5_000, 0))
                .copy(materials = OwnedMaterials(embers = mapOf(EMBERS to embers - used)))

            return true
        }

        fun raised(servant: Int, level: Int): Pair<Int, Long>? {
            if (troubles()) throw ScreenLostException("The list of servants did not come back")

            return owned(servant).level.takeIf { it > level }?.let { it to real.qp!! }
        }

        fun raiseSkill(servant: Int, level: Int, skill: Int, cost: GrowthCost): Boolean {
            does("raises skill $skill of No.$servant Lv.$level for ${cost.qp} QP")
            if (owned(servant).level != level || !Stock(real).has(cost)) return false
            real = real.withSkillRaised(servant, skill, cost)

            return true
        }

        fun ascend(servant: Int, level: Int, cost: GrowthCost): Boolean {
            does("ascends No.$servant Lv.$level for ${cost.qp} QP")
            if (owned(servant).level != level || !Stock(real).has(cost)) return false
            val natural = Decks.book.naturalLevel(AccountSamples.catalog.servants.getValue(servant).rarity)
            real = real.withAscension(servant, natural, cost)

            return true
        }

        fun openDaily(kind: Kind, level: Int, className: String?): DailyQuest? {
            daily = today.filter { it.kind == kind && it.level!! <= level }
                .filter { className == null || it.className == className }
                .maxByOrNull { it.level!! }
            does("looks for $kind Lv.$level ${className ?: "of any class"}, and there is ${daily?.level ?: "none"}")

            return daily
        }

        override fun onDailyWon() {
            val quest = daily!!
            when (quest.kind) {
                Kind.Embers -> addEmbers(40)

                Kind.Qp -> real = real.copy(qp = real.qp!! + 600_000)

                Kind.Training -> real = real.copy(
                    items = real.items + listOf("skill_blue", "skill_red", "skill_gold", "piece", "monument")
                        .map { OwnedItem("${it}_${quest.className}", 12) },
                )
            }
        }

        private fun addEmbers(count: Int) {
            val had = real.materials.embers.getOrDefault(EMBERS, 0)
            real = real.copy(materials = OwnedMaterials(embers = mapOf(EMBERS to had + count)))
        }

        private fun add(servant: Int) {
            if (real.servants.any { it.number == servant }) return
            real = real.copy(servants = real.servants + OwnedServant(servant, 1, 50, lockedSkills = listOf(2, 3)))
        }

        fun summonTens(times: Int) {
            does("summons $times times ten with Friend Points")
            tens -= times
            addEmbers(6 * times)
            add(COMMON.random(random))
        }

        fun lookAtBanners() = banners.also {
            does("looks at the banners")
            onBanners()
        }

        fun summonEleven(pickup: List<Int>): Int? {
            does("summons eleven with Saint Quartz, for $pickup")
            quartz = quartz!! - SummonKind.SaintQuartz.cost
            add(COMMON.random(random))
            if (random.chance(30)) add(pickup.random(random))

            return quartz
        }
    }

    /** The real ones, but they stay open: they are asked for hundreds of times here. */
    private val deckNet get() = mockk<DeckNet>(relaxUnitFun = true) {
        every { rate(any()) } answers { Decks.net.rate(firstArg()) }
    }
    private val growthNet get() = mockk<GrowthNet>(relaxUnitFun = true) {
        every { decide(any(), any()) } answers { NET.decide(firstArg(), secondArg()) }
    }

    /** The accounts of [RaisedFightTest], where everything that a comeback can use may be there or not */
    private fun randomStory(random: Random, isLost: Boolean): Story {
        // The hard ones are lost
        fun battle() = if (isLost) List(4) { BATTLES.random(random) }.maxBy { it.hp } else BATTLES.random(random)
        val first = battle().key
        val friends = EVERYBODY.shuffled(random).take(12).map { StoryFriend(it, 90) }
        val servants = listOf(OwnedServant(STRONGEST, 90, 90), OwnedServant(EVERYBODY.random(random), 25, 50)) +
            COMMON.shuffled(random).take(20).map { OwnedServant(it, if (random.nextInt(4) == 0) 30 else 1, 40) }
        // Not everybody has pulled the strongest one, and without her there is more to do
        val own = servants.drop(if (random.chance(75)) 1 else 0).map {
            it.copy(
                level = if (random.chance(35)) it.maxLevel else it.level,
                skills = List(3) { random.nextInt(1, 7) },
                lockedSkills = if (random.chance(30)) listOf(3) else emptyList(),
            )
        }
            .let { all -> if (random.chance(25)) all.takeLast(8).map { grown(it.number) } else all }
        val items = if (random.chance(60)) {
            AccountSamples.catalog.items.keys.map { OwnedItem(it, random.nextInt(60)) }
        } else {
            emptyList()
        }
        val real = Account(
            own,
            items = items,
            qp = listOf(0L, 250_000, 5_000_000, 50_000_000, 50_000_000).random(random),
            materials = OwnedMaterials(embers = mapOf(EMBERS to listOf(0, 5, 45, 200, 200).random(random))),
            partyLimit = listOf(null, null, 20, 40, 60, 80, 113, 113).random(random),
        )
        // It was read some time ago
        val known = if (random.chance(80)) {
            real
        } else {
            real.copy(
                servants = own.map { if (random.chance(80)) it else it.copy(level = maxOf(it.level - 5, 1)) },
                qp = 50_000_000,
                materials = OwnedMaterials(embers = mapOf(EMBERS to 200)),
                items = AccountSamples.catalog.items.keys.map { OwnedItem(it, 60) },
            )
        }
        val switches = Switches(
            defeats = random.nextInt(1, 4),
            raises = random.chance(85),
            materials = random.chance(65),
            summons = randomSummons(random),
        )

        return Story(random, real, known, if (random.chance(90)) friends else emptyList(), switches).apply {
            tens = random.nextInt(12)
            quartz = listOf(null, 29, 30, 75, 900).random(random)
            banners = List(random.nextInt(4)) { EVERYBODY.shuffled(random).take(random.nextInt(3)) }
            today = (Kind.entries.flatMap { kind -> DailyQuest.LEVELS.map { DailyQuest(kind, it, 200) } })
                .filter { random.chance(70) }
                .map { if (it.kind == Kind.Training) it.copy(className = DailyQuest.CLASSES.random(random)) else it }
            trouble = if (random.chance(20)) 30 else 0
            play(random, isLost) { if (said.isEmpty()) first else battle().key }
        }
    }

    /** What only the app knows about, before anybody is asked */
    private val storySituations: List<Pair<String, () -> Run>> = run {
        fun story(
            switches: Switches = Switches(),
            servants: List<OwnedServant> = listOf(OwnedServant(COMMON.first(), 1, 40), OwnedServant(COMMON[1], 1, 40)),
            embers: Int = 200,
            set: Story.() -> Unit = {},
            play: Run.() -> Unit,
        ): Run {
            val account = Account(
                servants,
                qp = 50_000_000,
                materials = OwnedMaterials(embers = mapOf(EMBERS to embers)),
            )

            return Story(Random(1), account, account, EVERYBODY.take(12).map { StoryFriend(it, 90) }, switches)
                .apply(set).apply(play).apply { said += app.report() }
        }
        val limited = STORY.values.first { it.limited }.key
        val hard = BATTLES.last().key
        val everything = Switches(materials = true, summons = SummonKind.entries)
        val grown = COMMON.take(6).map(::grown)

        listOf<Pair<String, () -> Run>>(
            "a battle with rules" to {
                story {
                    win(limited, isSlow = true)
                    lose(limited)
                }
            },
            "an account that was not read" to {
                story(servants = emptyList()) {
                    win(hard)
                    lose(hard)
                }
            },
            "an account that nobody knows" to {
                story(servants = listOf(OwnedServant(NOBODY))) { lose(hard) }
            },
            "an account that nobody knows, after a win" to {
                story(servants = listOf(OwnedServant(NOBODY))) { win(hard) }
            },
            "an unknown battle" to { story { lose(null) } },
            "everything that can be summoned" to {
                story(
                    everything,
                    grown,
                    set = {
                        tens = 3
                        quartz = 900
                        banners = EVERYBODY.takeLast(8).chunked(2) + listOf(emptyList())
                    },
                ) { lose(hard) }
            },
            "quartz is switched off just before it is used" to {
                val onlyOnce = Switches(summons = SummonKind.entries)
                story(
                    onlyOnce,
                    grown,
                    set = {
                        quartz = 900
                        banners = EVERYBODY.takeLast(8).chunked(2)
                        onBanners = { onlyOnce.summons = emptyList() }
                    },
                ) { lose(hard) }
            },
        ) + EVERYBODY.chunked(4).take(20).map { pickedUp ->
            // Some of them help
            "nobody is left to raise, and $pickedUp are picked up" to {
                story(
                    Switches(summons = listOf(SummonKind.SaintQuartz)),
                    grown,
                    set = {
                        quartz = 75
                        banners = pickedUp.chunked(2)
                    },
                ) { lose(hard) }
            }
        }
    }

    private companion object {
        const val STORY_PARTY = 15
        const val BATTLE = "1000101/3"
        const val OTHER = "2/1"
        const val SLOW = 99
        const val STRONGEST = 351

        /** A collection number that no servant has */
        const val NOBODY = 99_999
        const val RANDOM_SCRIPTS = 200
        const val STORIES = 100
        const val MIN_OF_EACH = 5
        const val EMBERS = "4*/ALL"
        const val EMBER_EXP = 9_000
        val ACTIONS = GrowthAction.entries + List(3) { GrowthAction.LevelUp } + GrowthAction.SkillUp

        val RECORDING = File("src/test/resources/growth/comeback.txt")
        val WALKS = arrayOf(
            WithdrawWalk::class,
            TerminalWalk::class,
            RaiseWalk::class,
            DailyWalk::class,
            SummonWalk::class,
        )

        /** An [IllegalArgumentException] becomes a [NoAnswerException] once the models are behind the contract. */
        val ENDING = listOf(
            NoAnswerException::class,
            IllegalArgumentException::class,
            IllegalStateException::class,
            ScreenLostException::class,
        )

        val NET = GrowthNet(File("../app/src/main/assets/ai/trismegistus_mlp_v2.onnx").readBytes())
        val COSTS = GrowthCosts.parse(File("../app/src/main/assets/account/costs.json").readText())
        val PARTY_COSTS = PartyCosts(AccountSamples.catalog)
        val STORY = File("../app/src/main/assets/story").listFiles()!!.sorted()
            .flatMap { StoryBattle.parse(it.readText()) }.associateBy { it.key }
        val BATTLES = Decks.stories.wars.take(5).flatMap { it.battles }.filter { !it.restricted }
        val DeckStoryBattle.hp get() = Decks.stories.quest(this).enemies.sumOf { it.totalHp }
        val EVERYBODY = Decks.book.servants(rarity = 5).filter { it in AccountSamples.catalog.servants }
        val COMMON = Decks.book.servants(rarity = 3).filter { it in AccountSamples.catalog.servants }

        /** Only so that the readers can be made. Nobody looks for them, so a small one does for all. */
        val PICTURES = listOf("daily", "card_digits", "price_digits").associateWith { AccountSamples.pictures(it).keys }
        val PICTURE = AccountSamples.pictures("card_digits").values.first()

        /** One of [COMMON] with nothing left to raise, so that only a summon can help */
        fun grown(servant: Int) = OwnedServant(servant, 70, 70, skills = List(3) { 9 })

        fun exp(level: Int) = 100 * (level - 1) * level * (level + 1) / 6

        fun Random.chance(percent: Int) = nextInt(100) < percent

        /** Friend Points always come first, as in the app. */
        fun randomSummons(random: Random) = SummonKind.entries.filter { random.chance(50) }

        val FIGHT = advice(GrowthAction.Fight)
        val NOTHING = advice(GrowthAction.LevelUp, helps = false)

        fun GrowthAdvice.takesMaterials() =
            isAscension || action == GrowthAction.SkillUp || action == GrowthAction.FarmMaterials

        fun GrowthAdvice.text() = if (isAscension) "ascension" else action.key
        fun GrowthAdvice.with(vararg candidates: GrowthCandidate) =
            copy(state = state.copy(candidates = candidates.toList()))

        fun candidate(servant: Int, strength: Double) = GrowthCandidate(
            servant, isInParty = true, rarity = 4, level = 20, naturalLevel = 80, ascension = 0, skillLevel = 1.0,
            np = 1, advantage = 1.0, levelWin = .0, levelStrength = strength, skillWin = .0, canLevel = true,
            canAscend = false, canSkill = false, isSupport = false,
        )

        fun advice(
            action: GrowthAction,
            win: Double = .2,
            helps: Boolean = true,
            isAscension: Boolean = false,
            servant: Int = 7,
        ) = GrowthAdvice(
            action,
            servant.takeIf { action == GrowthAction.LevelUp || action == GrowthAction.SkillUp },
            level = null,
            isAscension = isAscension && action == GrowthAction.LevelUp,
            gain = .3,
            farmLevel = 25,
            helps = helps || action == GrowthAction.Fight,
            state = GrowthState(
                win, win, 1000, 1, 0, false, 0, 0, 0, 0, 5, .5,
                needsEmbers = true, needsQp = true, needsMaterials = false, losses = 0, candidates = emptyList(),
            ),
            skill = 2.takeIf { action == GrowthAction.SkillUp },
            classes = listOf("saber").takeIf { action == GrowthAction.FarmMaterials }.orEmpty(),
        )
    }
}
