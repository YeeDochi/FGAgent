package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.ai.sheba.DeckPlan
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAction
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdvice
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthAdviser
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthDecider
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthFacts
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthPlanner
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.contract.Ahead
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.account.MissionBook
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedMaterials
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class RaisingTest {
    /** Notes what was done. @param advice one for each time that Trismegistus is asked, the last one again and again */
    private class Game(vararg advice: GrowthAdvice) :
        RaisingGame,
        GrowthAdviser {
        private val decider = GrowthDecider(this)
        private val models = CheckedModels(FakeModels(next = { decider.next(it).step }))
        private val advice = advice.toMutableList()
        val done = mutableListOf<String>()
        var all = listOf(quest("near", 5, "bone" to .5), quest("far", 20, "bone" to .5), quest("hard", 1, "bone" to .9))
        var closed = setOf<String>()
        var isPaid = true

        override fun quests() = all
        override fun readAccount() {
            done += "account"
        }

        override fun goals() = listOf("1/1")
        override fun ask(battle: String, ahead: Ahead) =
            models.next(question(Account(listOf(OwnedServant(7, 20, 40))), Decks.quest("camelot_gawain"), ahead))

        override fun isEasy(question: NextQuestion, quest: FarmQuest) = quest.name != "hard"
        override fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean) = error("Nobody has fought")
        override fun ratePickups(question: NextQuestion, banners: List<List<Int>>) = error("Nobody summons")
        override fun isSlow(question: NextQuestion) = error("Nobody has fought")
        override fun open(quest: FarmQuest): Boolean {
            done += "open ${quest.name}"

            return quest.name !in closed
        }

        override fun advise(question: NextQuestion, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean) =
            if (advice.size > 1) advice.removeAt(0) else advice[0]

        override fun level(servant: Int) = 20
        override fun raise(servant: Int, level: Int) = false
        override fun raiseSkill(servant: Int, level: Int, skill: Int) = isPaid
        override fun ascend(servant: Int, level: Int): Boolean {
            done += "ascend $servant"

            return isPaid
        }

        override fun readChanges() = Unit
        override fun readEmbers() {
            done += "embers"
        }

        override fun readItems() {
            done += "items"
        }

        override fun openDaily(kind: Kind, level: Int, classes: List<String>): DailyQuest? {
            done += "$kind $level"

            return DailyQuest(kind, level, 200).takeIf { "$kind" !in closed }
        }

        override fun log(text: String) = Unit
    }

    private val bones = advice(GrowthAction.Fight, missing = listOf(cost("bone" to 1)))
    private val nothing = advice(GrowthAction.Fight)

    @Test
    fun `it farms what is missing, reads it and ascends`() {
        val game = Game(bones, advice(GrowthAction.LevelUp, isAscension = true), nothing)
        val raising = Raising(game)

        assertTrue(raising.openNext())
        assertTrue(raising.isSameNext)
        raising.onWon()
        assertTrue(raising.isSameNext)
        raising.onWon()
        assertFalse(raising.isSameNext)
        assertFalse(raising.openNext())
        // The hard one would be cheaper
        assertEquals(listOf("account", "open near", "items", "ascend 7"), game.done)
        assertEquals(1 to 2, raising.raised to raising.farmed)
        assertTrue(raising.isOver)
        assertFalse(raising.openNext())
    }

    @Test
    fun `after an apple the same quest is opened`() {
        val game = Game(bones)
        val raising = Raising(game)
        raising.openNext()

        assertTrue(raising.openNext())
        assertEquals(listOf("account", "open near", "open near"), game.done)
    }

    @Test
    fun `a quest that was lost or is not there is left out`() {
        val game = Game(bones)
        val raising = Raising(game)
        raising.openNext()
        raising.onLost()
        assertTrue(raising.openNext())
        raising.onLost()

        assertFalse(raising.openNext())
        assertEquals(listOf("account", "open near", "open far"), game.done)

        val other = Game(bones).apply { closed = setOf("near") }
        assertTrue(Raising(other).openNext())
        assertEquals(listOf("account", "open near", "open far"), other.done)
    }

    @Test
    fun `nothing is farmed for what can't be completed`() {
        val both = cost("bone" to 1, "egg" to 1)
        val game = Game(advice(GrowthAction.Fight, missing = listOf(both, cost("" to 1))))

        assertFalse(Raising(game).openNext())
        assertEquals(listOf("account"), game.done)
    }

    @Test
    fun `QP that is missing is farmed, on a lower level after a defeat`() {
        val game = Game(advice(GrowthAction.Fight, missing = listOf(GrowthCost(1, emptyMap()))))
        val raising = Raising(game)
        raising.openNext()
        raising.onLost()
        raising.openNext()

        assertEquals(listOf("account", "Qp 25", "Qp 10"), game.done)
    }

    @Test
    fun `embers that are not there today are not looked for again`() {
        val game = Game(advice(GrowthAction.FarmEmbers, missing = listOf(cost("bone" to 9)))).apply {
            closed = setOf("Embers")
        }
        val raising = Raising(game)
        raising.openNext()
        repeat(10) { raising.onWon() }
        raising.openNext()

        assertEquals(listOf("account", "Embers 25", "open near", "items", "open near"), game.done)
    }

    @Test
    fun `it ends if the game does not raise anybody`() {
        val game = Game(advice(GrowthAction.LevelUp, isAscension = true)).apply { isPaid = false }

        assertFalse(Raising(game).openNext())
        assertEquals(listOf("account", "ascend 7", "items", "ascend 7"), game.done)
    }

    /** @param steps what a model says in turn, whatever comes of it. @param refused whom the game does not raise */
    private class Stubborn(private val game: Game, private val refused: Set<Int>, private vararg val steps: NextStep) :
        RaisingGame by game {
        private var asked = 0

        override fun ask(battle: String, ahead: Ahead): NextAnswer {
            check(asked < 5 * steps.size) { "This does not end: ${game.done}" }

            return NextAnswer(steps[asked++ % steps.size])
        }

        override fun ascend(servant: Int, level: Int): Boolean {
            game.done += "ascend $servant"

            return servant !in refused
        }
    }

    @Test
    fun `it ends if the game raises none of two servants who are named in turn`() {
        val game = Game(nothing)
        val raising = Raising(Stubborn(game, setOf(7, 8), NextStep.Ascend(7), NextStep.Ascend(8)))

        assertFalse(raising.openNext())
        assertTrue(raising.isOver)
        assertEquals(listOf("account", "ascend 7", "items", "ascend 8", "items", "ascend 7"), game.done)
    }

    @Test
    fun `it ends if nothing can be farmed in between either`() {
        val game = Game(nothing).apply { closed = setOf("Embers", "near") }
        val steps = arrayOf(
            NextStep.Ascend(7),
            NextStep.Farm(Kind.Embers, 25),
            NextStep.Ascend(8),
            NextStep.Collect(game.all.first(), 1),
        )

        assertFalse(Raising(Stubborn(game, setOf(7, 8), *steps)).openNext())
        assertEquals(
            listOf("account", "ascend 7", "items", "Embers 25", "ascend 8", "items", "open near", "ascend 7"),
            game.done,
        )
    }

    @Test
    fun `whoever failed is tried anew once somebody else was raised`() {
        val game = Game(nothing)
        val steps = arrayOf(NextStep.Ascend(7), NextStep.Ascend(8), NextStep.Ascend(7), NextStep.Ascend(7))
        val raising = Raising(Stubborn(game, setOf(7), *steps))

        assertFalse(raising.openNext())
        assertEquals(1, raising.raised)
        assertEquals(listOf("account", "ascend 7", "items", "ascend 8", "ascend 7", "items", "ascend 7"), game.done)
    }

    // -- with the real models, costs and quests ------------------------------------------------------

    /** Every battle is won and brings what it does on average. */
    private class Simulation(var account: Account, private val wars: Set<Int>) :
        RaisingGame,
        GrowthAdviser {
        private val decider = GrowthDecider(this)
        private val models = CheckedModels(FakeModels(next = { decider.next(it).step }))
        private val assets = File("../app/src/main/assets")
        private val costs = GrowthCosts.parse(File(assets, "account/costs.json").readText())
        private val growth = GrowthNet(File(assets, "ai/trismegistus_mlp_v2.onnx").readBytes())
        private val planner = GrowthPlanner(Decks.book, costs, Decks.net, growth)
        private val halves = mutableMapOf<String, Double>()
        val opened = mutableListOf<FarmQuest?>()
        val ascended = mutableListOf<Int>()
        private var daily: Kind? = null

        override fun quests() = MissionBook(File(assets, "quests/missions.json").readText()).daily +
            QuestAtlas(File(assets, "quests/free_quests.json").readText()).quests(wars)

        override fun readAccount() = Unit
        override fun goals() = Decks.stories.wars.first { it.id == wars.max() }.battles.map { it.key }
        override fun ask(battle: String, ahead: Ahead) = models.next(question(account, Decks.quest(battle), ahead))
        override fun wouldFight(question: NextQuestion, servant: Int, isRaised: Boolean) = error("Nobody has fought")
        override fun ratePickups(question: NextQuestion, banners: List<List<Int>>) = error("Nobody summons")
        override fun isSlow(question: NextQuestion) = error("Nobody has fought")
        override fun isEasy(question: NextQuestion, quest: FarmQuest) = Decks.sideQuests.battles(quest).let { battles ->
            battles.isNotEmpty() &&
                battles.all { planner.chance(account, Decks.sideQuests.quest(it), null) >= DeckPlan.READY }
        }

        override fun open(quest: FarmQuest): Boolean {
            opened += quest

            return true
        }

        override fun openDaily(kind: Kind, level: Int, classes: List<String>): DailyQuest {
            opened += null
            daily = kind

            return DailyQuest(kind, level, 0)
        }

        fun win() {
            val quest = opened.last()
            if (quest == null) {
                account = if (daily == Kind.Qp) account.copy(qp = account.qp!! + 500_000) else account.withEmbers(10)
                return
            }
            for ((key, rate) in quest.drops) halves[key] = (halves[key] ?: 0.0) + rate
            account = account.copy(
                items = (account.items.map { it.key } + halves.keys).distinct().map { key ->
                    val whole = halves[key]?.toInt() ?: 0
                    if (whole > 0) halves[key] = halves.getValue(key) - whole
                    OwnedItem(key, (account.items.find { it.key == key }?.count ?: 0) + whole)
                },
            )
        }

        private fun Account.withEmbers(more: Int) =
            copy(materials = OwnedMaterials(mapOf(EMBERS to (materials.embers[EMBERS] ?: 0) + more)))

        override fun advise(question: NextQuestion, mayUseMaterials: Boolean, isUseful: (Int) -> Boolean) = planner
            .advise(account, question.battle, GrowthFacts(question.losses, mayUseMaterials = mayUseMaterials))

        private fun owned(servant: Int) = account.servants.first { it.number == servant }
        override fun level(servant: Int) = owned(servant).level
        override fun raise(servant: Int, level: Int): Boolean {
            account = account.withEmbers(-10).copy(
                qp = account.qp!! - 50_000,
                servants = account.servants.map {
                    if (it.number == servant) it.copy(level = minOf(it.level + 5, it.maxLevel)) else it
                },
            )

            return true
        }

        override fun raiseSkill(servant: Int, level: Int, skill: Int): Boolean {
            val cost = costs.skill(servant, owned(servant).skills[skill - 1])!!
            assertTrue(Stock(account).has(cost))
            account = account.withSkillRaised(servant, skill, cost)

            return true
        }

        override fun ascend(servant: Int, level: Int): Boolean {
            val natural = Decks.book.naturalLevel(planner.rarity(servant))
            val cost = costs.ascension(servant, ascensionsDone(natural, owned(servant).maxLevel))!!
            assertTrue(Stock(account).has(cost))
            account = account.withAscension(servant, natural, cost)
            ascended += servant

            return true
        }

        private fun GrowthPlanner.rarity(servant: Int) =
            planner.advise(account.copy(servants = listOf(owned(servant))), Decks.quest("camelot_gawain"))
                .state.candidates.first().rarity

        override fun readChanges() = Unit
        override fun readEmbers() = Unit
        override fun readItems() = Unit
        override fun log(text: String) = Unit

        private companion object {
            const val EMBERS = "4*/ALL"
        }
    }

    @Test
    fun `an account that lacks everything gets its ascensions`() {
        val game = Simulation(
            Account(
                servants = listOf(1 to 40, 2 to 40, 6 to 40, 16 to 20, 19 to 20, 27 to 20).map { (number, cap) ->
                    OwnedServant(number, 20, cap)
                },
                qp = 1_000_000,
            ),
            setOf(100, 101, 102),
        )
        val raising = Raising(game)
        var battles = 0
        while (battles < 80 && raising.openNext()) {
            do {
                game.win()
                raising.onWon()
                battles++
            } while (raising.isSameNext)
        }

        assertTrue(game.ascended.isNotEmpty())
        assertTrue(game.opened.any { it is FarmQuest.Free })
        assertTrue(game.account.items.all { it.count >= 0 } && game.account.qp!! >= 0)
    }

    private companion object {
        fun question(account: Account, battle: DeckQuest, ahead: Ahead) = NextQuestion(
            account, battle, wonIn = null, losses = 0, wasLost = false, friends = emptyList(),
            mayRaise = true, mayUseMaterials = true, ahead = ahead,
        )

        fun cost(vararg items: Pair<String, Int>) = GrowthCost(0, mapOf(*items))

        fun quest(name: String, ap: Int, vararg drops: Pair<String, Double>): FarmQuest {
            val quest = QuestAtlas.Quest(1, name, ap, 1, emptyMap(), emptyMap(), mapOf(*drops))

            return FarmQuest.Free(100, QuestAtlas.Place("", 100, 0, 0, listOf(quest)), quest)
        }

        val FarmQuest.name get() = (this as FarmQuest.Free).quest.name

        fun advice(action: GrowthAction, isAscension: Boolean = false, missing: List<GrowthCost> = emptyList()) =
            GrowthAdvice(
                action,
                servant = 7.takeIf { action == GrowthAction.LevelUp },
                level = 20.takeIf { action == GrowthAction.LevelUp },
                isAscension = isAscension,
                gain = 0.3,
                farmLevel = 25,
                helps = true,
                state = GrowthState(
                    .2, .2, 1000, 1, 0, false, 0, 0, 0, 0, 5, 0.5,
                    needsEmbers = true, needsQp = true, needsMaterials = false, losses = 0, candidates = emptyList(),
                ),
                missing = missing,
            )
    }
}
