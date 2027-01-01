package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.laplace.OnnxBattlePolicy
import io.github.fate_grand_automata.scripts.ai.laplace.PolicyInference
import io.github.fate_grand_automata.scripts.ai.laplace.PolicyResult
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.BuffIcon
import io.github.fate_grand_automata.scripts.hud.SeenBuff
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class TurnPlayerTest {
    /** Wants exactly these actions, one after the other. Then it picks the first cards that it may. */
    private class Script(vararg actions: Int) : PolicyInference {
        val left = actions.toMutableList()
        val masks = mutableListOf<BooleanArray>()
        val inputs = mutableListOf<FloatArray>()
        private var orders = emptyList<Int>()

        /** After an Order Change, it is asked who that is for every order of the reserve. It always means the same one. */
        private fun samePerson(mask: BooleanArray): Int? {
            if (mask.withIndex().any { (i, legal) -> legal && i !in ORDER until TARGETS }) return null
            return orders.first().also { orders = orders.drop(1) }
        }

        private fun ordersFor(action: Int): List<Int> {
            val places = listOf("012", "021", "102", "120", "201", "210")
            return places.map { ORDER + (action - ORDER) / 3 * 3 + it.indexOf('0' + (action - ORDER) % 3) }
        }

        override fun selectAction(obs338: FloatArray, mask56: BooleanArray): PolicyResult {
            samePerson(mask56)?.let { return PolicyResult(it, confidence = 1f, latencyMs = 0.0) }
            masks += mask56
            inputs += obs338
            val action =
                left.removeFirstOrNull() ?: mask56.withIndex().first { (i, legal) -> legal && i >= CARDS }.index
            check(mask56[action]) { "Action $action is not legal" }
            if (action in ORDER until TARGETS) orders = ordersFor(action)

            return PolicyResult(action, confidence = 1f, latencyMs = 0.0)
        }
    }

    private class Always(private val action: () -> Int) : PolicyInference {
        override fun selectAction(obs338: FloatArray, mask56: BooleanArray) =
            PolicyResult(action(), confidence = 1f, latencyMs = 0.0)
    }

    private val battle = FakeBattle()
    private val log = mutableListOf<String>()

    /** Plays with [policy] as the model of the app */
    private fun modelsWith(policy: PolicyInference): Models {
        val files = mockk<AiFiles> { every { tables } returns TurnPlayerTest.tables }

        val nets = mockk<ModelFiles>(relaxed = true) {
            every { formatOf(any()) } answers { BundledModel.usual(firstArg()).format }
            every { openPolicy() } returns policy
        }

        return CurrentModels(nets, files, decks = mockk(), accounts = mockk()).apply { prepare() }
    }

    private fun player(policy: PolicyInference, setup: BattleSetup = party, story: List<StoryBattle> = emptyList()) =
        player(modelsWith(policy), setup, story)

    private fun player(models: Models, setup: BattleSetup = party, story: List<StoryBattle> = emptyList()) =
        TurnPlayer(BattlePlan(setup, tables), CheckedModels(models), battle, StoryFinder(story)) { log += it }

    @Test
    fun skillsThenCards() {
        // NP charge for the second servant, attack up of the Mystic Code, the first enemy, then the cards
        val script = Script(skill(0, 1, 1), MASTER, TARGETS, CARDS + 3, CARDS + 3, CARDS + 0, CARDS + 4)
        player(script).playTurn()

        assertEquals(
            listOf("skill 1.2 on 2", "master 1", "target 1", "open", "attack 4 1 5"),
            battle.done,
        )
        // Nothing is offered twice, and only cards once they are open
        assertFalse(script.masks[1][skill(0, 1, 1)])
        assertFalse(script.masks[2][MASTER])
        assertFalse(script.masks[3].sliceArray(TARGETS until CARDS).any { it })
        assertTrue(script.masks.drop(4).all { mask -> mask.take(CARDS).none { it } })
    }

    @Test
    fun `a run that comes later counts only its own turns`() {
        battle.facts = BattleFacts(turn = 60)
        val player = player(FakeModels()).apply { playTurn() }

        assertEquals(60 to 1, player.turn to player.played)
    }

    /** Whatever the screen says, a battle has only three of them. */
    private fun spellsOf(play: TurnPlayer.() -> Unit): List<String> {
        battle.facts = BattleFacts(commandSpells = 3)
        val models = FakeModels(
            act = { _, legal -> legal.firstOrNull { it is AiAction.CommandSpell } ?: legal.last() },
        )
        player(models).play()

        return battle.done.filter { it.startsWith("spell") }
    }

    @Test
    fun `each Command Spell is used once`() =
        assertEquals(List(3) { "spell NobleGauge on 1" }, spellsOf { repeat(2) { playTurn() } })

    @Test
    fun `a quest that refuses one gets no other`() {
        battle.areSpellsRefused = true

        assertEquals(listOf("spell NobleGauge on 1"), spellsOf { repeat(2) { playTurn() } })
    }

    @Test
    fun refusedSkillIsNotTriedAgain() {
        battle.refused.add(1 to 0)
        val script = Script(skill(1, 0), skill(1, 1), CARDS)
        val player = player(script)
        repeat(9) { player.playTurn() }

        assertEquals(listOf("skill 2.1", "skill 2.2"), battle.done.filter { it.startsWith("skill") })
        assertTrue(script.masks.drop(1).none { it[skill(1, 0)] })
    }

    @Test
    fun servantsWithoutDataOnlyUseTheirCards() {
        battle.reserve.clear()
        val script = Script(skill(1, 1), CARDS)
        player(script, BattleSetup(listOf("?", "2", "9999"))).playTurn()

        val skills = listOf(0, 2).flatMap { slot -> (0..2).map { skill(slot, it) } }
        assertTrue(script.masks.none { mask -> skills.any { mask[it] } })
        assertEquals(listOf("skill 2.2", "open", "attack 1 2 3"), battle.done)
    }

    @Test
    fun skillWithoutEffectIsTriedAgainNextTurn() {
        battle.losesTaps = true
        val script = Script(skill(1, 0), CARDS)
        val player = player(script)
        player.playTurn()
        assertFalse(script.masks[1][skill(1, 0)])

        script.left += listOf(skill(1, 0), CARDS)
        player.playTurn()
        assertEquals(2, battle.done.count { it == "skill 2.1" })
    }

    @Test
    fun masterSkillsAreOffAfterOneFailed() {
        battle.areMasterSkillsRefused = true
        val script = Script(order(0, 0), CARDS)
        val player = player(script)
        repeat(3) { player.playTurn() }

        assertEquals(1, battle.done.count { it.startsWith("order") })
        assertTrue(script.masks.drop(1).none { mask -> mask.slice(MASTER until TARGETS).any { it } })
    }

    @Test
    fun theAtkInTheDetailsReachesTheModel() {
        fun inputs(attacks: Map<Int, Int>) = Script(CARDS).also {
            battle.attacks = attacks
            player(it).playTurn()
        }.inputs[0].toList()

        assertNotEquals(inputs(emptyMap()), inputs(mapOf(0 to 1)))
    }

    @Test
    fun orderChangeBringsNewSkillsAndCards() {
        battle.onCooldown.add(0 to 0)
        val script = Script(skill(0, 1, 0), order(0, 1), skill(0, 0), CARDS)
        val player = player(script)
        player.playTurn()

        // Van Gogh asks which cards to make stronger
        assertEquals(listOf("skill 1.2 on 1", "order 1 2", "skill 1.1 option 1"), battle.done.take(3))
        assertEquals(listOf<Int?>(4, 1, 2), battle.members())
        assertEquals(2, log.count { it.startsWith("Hand") })
        assertTrue(log.any { it.startsWith("Order Change: castoria with") })
    }

    @Test
    fun opensTheCardsIfTheSmallOnesCantBeRead() {
        battle.small = null
        player(Script(CARDS)).playTurn()

        assertEquals(listOf("open", "close", "open", "attack 1 2 3"), battle.done)
    }

    @Test
    fun decidesWithTheRealHand() {
        battle.small = hand("A1 A1 A1 A1 A1")
        battle.hand = hand("B1 B2 B3 Q1 A?")
        val script = Script()
        player(script).playTurn()

        // The fifth card has the same type in both, so it is known whose it is
        assertTrue(log.any { it.startsWith("Cards: Buster(1) Buster(2) Buster(3) Quick(1) Arts(1)") })
        assertFalse(script.inputs[0].contentEquals(script.inputs[1]))
        assertEquals("attack 1 2 3", battle.done.last())
    }

    @Test
    fun cardsByPriorityIfOneIsUnknown() {
        battle.hand = hand("?? A1 Q2 B3 A3")
        battle.small = battle.hand
        battle.readyNps = setOf(CommandCard.NP.C)
        val player = player(Script())
        player.playTurn()

        assertEquals("attack NP3 4 2", battle.done.last())
        assertEquals(1, player.fallbackTurns)
    }

    @Test
    fun goesOnWithoutTheModel() {
        val player = player(Always { error("broken") })
        repeat(2) { player.playTurn() }

        assertEquals(List(2) { listOf("open", "attack 2 4 1") }.flatten(), battle.done)
        assertEquals(2, player.fallbackTurns)
        assertTrue(log.any { "broken" in it })
    }

    @Test
    fun nothingLegalIsNoReasonToPickOneCardThrice() {
        val player = player(Always { CARDS })
        player.playTurn()

        assertEquals("attack 2 4 1", battle.done.last())
        assertEquals(1, player.fallbackTurns)
    }

    /** Uses the second skill of the first servant, and then does [then] as often as it is asked */
    private fun afterOneSkill(then: (AiBattleState, List<AiAction>) -> AiAction): FakeModels {
        var isFirst = true

        return FakeModels(act = { state, legal ->
            if (isFirst) AiAction.ServantSkill(0, 1, 1).also { isFirst = false } else then(state, legal)
        })
    }

    @Test
    fun illegalSkillIsNotUsed() {
        // It has just been used. Only wanted once more, as the turn would never end if it was used each time.
        val illegal = mutableListOf(AiAction.ServantSkill(0, 1, 1))
        val models = afterOneSkill { _, legal ->
            illegal.removeFirstOrNull() ?: legal.first { it is AiAction.CommandCard }
        }
        val player = player(models)
        player.playTurn()

        assertEquals(listOf("skill 1.2 on 2", "open", "attack 1 2 3"), battle.done)
        assertEquals(0, player.fallbackTurns)
        assertEquals(1, log.count { it.startsWith("No skills:") && "is not legal" in it })
    }

    @Test
    fun brokenModelDuringSkillsMeansCards() {
        val models = afterOneSkill { _, legal ->
            check(legal.none { it is AiAction.SetTarget }) { "broken" }
            legal.first()
        }
        val player = player(models)
        player.playTurn()

        assertEquals(listOf("skill 1.2 on 2", "open", "attack 1 2 3"), battle.done)
        assertEquals(0, player.fallbackTurns)
        assertEquals(1, log.count { it.startsWith("No skills:") && "broken" in it })
    }

    /** Nothing of what was picked before is used then. */
    @Test
    fun illegalCardMeansCardsByPriority() {
        val player = player(FakeModels(act = { _, _ -> AiAction.CommandCard(0) }))
        player.playTurn()

        assertEquals(listOf("open", "attack 2 4 1"), battle.done)
        assertEquals(1, player.fallbackTurns)
        assertEquals(1, log.count { it.startsWith("Cards by priority:") && "is not legal" in it })
    }

    @Test
    fun brokenModelOnTheCardScreenMeansCardsByPriority() {
        val models = FakeModels(act = { state, _ ->
            check(state.selected.isEmpty()) { "broken" }
            AiAction.CommandCard(0)
        })
        val player = player(models)
        player.playTurn()

        assertEquals(listOf("open", "attack 2 4 1"), battle.done)
        assertEquals(1, player.fallbackTurns)
        assertEquals(1, log.count { it.startsWith("Cards by priority:") && "broken" in it })
    }

    /** In the training their cards could be played too, and did nothing. */
    @Test
    fun theModelIsAskedAboutStunnedCards() {
        battle.hand = hand("A1! B1! Q2 B3 A3")
        val asked = mutableListOf<AiBattleState>()
        val player = player(
            FakeModels(act = { state, legal ->
                asked += state
                legal.last { it is AiAction.CommandCard }
            }),
        )
        player.playTurn()

        val state = asked.last()
        assertEquals(listOf(true, false, false), state.front.map { state.isStunned(it!!) })
        assertEquals(CardTypeEnum.Arts, state.hand[0].card)
        assertEquals(0, player.fallbackTurns)
    }

    @Test
    fun npOnTheCardScreenIsReady() {
        battle.allyNp = listOf(null, 99, 0)
        battle.readyNps = setOf(CommandCard.NP.B)
        val script = Script(CARDS, NPS + 1, CARDS, CARDS + 1)
        player(script).playTurn()

        assertFalse(script.masks[0][NPS + 1])
        assertEquals("attack NP2 1 2", battle.done.last())
    }

    @Test
    fun buffsLastAsLongAsTheyShould() {
        // Attack up of the Mystic Code for one turn
        val script = Script(MASTER)
        val player = player(script)
        repeat(2) { player.playTurn() }
        val plain = Script()
        player(plain).playTurn()

        val withBuff = script.inputs[1]
        assertFalse(withBuff.contentEquals(plain.inputs[0]))
        // The next turn is the same as without it, except for the cooldown and the turn itself
        val nextTurn = script.inputs[5]
        val different = nextTurn.indices.filter { nextTurn[it] != plain.inputs[0][it] }
        assertTrue(different.size <= 3, "$different")
    }

    @Test
    fun debuffsDoNotStayForTheNextEnemy() {
        val old = BattleSetup.Enemy(className = "saber", maxHp = 30_000)
        val new = BattleSetup.Enemy(className = "lancer", maxHp = 70_000)
        val wave = StoryBattle.Wave(
            mapOf(0 to old, 1 to old.copy(maxHp = 40_000), 2 to old.copy(maxHp = 50_000)),
            listOf(new),
        )
        val story = listOf(StoryBattle("1/1", "Reserve", emptySet(), listOf(wave)))
        battle.wave = BattleHud.Wave(1, 1)

        // Lowers the defence of all enemies for three turns. In between, the first one falls and another one enters.
        val script = Script(skill(0, DEFENCE_DOWN))
        val player = player(script, BattleSetup(listOf("18", "2", "17")), story)
        player.playTurn()
        battle.enemyHp[0] = 70_000
        player.playTurn()

        assertEquals(listOf(true, true, true), script.inputs[1].weakened())
        assertEquals(listOf(false, true, true), script.inputs.last().weakened())
        assertEquals("Reserve (1/1)", "${player.storyBattle}")
    }

    /** Everywhere else the icons have to do, because nobody wants to wait. */
    @Test
    fun windowsWithBuffsAreOnlyOpenedIfTheBattleHasAGimmick() {
        val boss = BattleSetup.Enemy(className = "saber", maxHp = 30_000)
        val enemies = List(3) { boss.copy(maxHp = 30_000 + 10_000 * it) }
        fun story(first: BattleSetup.Enemy) = listOf(
            StoryBattle(
                "1/1",
                "Boss",
                emptySet(),
                listOf(
                    StoryBattle.Wave(
                        mapOf(
                            0 to first,
                            1 to enemies[1],
                            2 to enemies[2],
                        ),
                    ),
                ),
            ),
        )
        val owner = BuffOwner(isEnemy = true, 0)
        battle.wave = BattleHud.Wave(1, 1)
        battle.showsBuffs = true
        battle.icons[owner] = listOf(BuffIcon(305, listOf(BuffKind.EVADE)))
        battle.windows[owner] = listOf(SeenBuff(battle.icons.getValue(owner)[0], 2, null))
        fun reads(player: TurnPlayer): Boolean {
            battle.done.clear()
            player.playTurn()
            return "read $owner" in battle.done
        }

        assertFalse(reads(player(Script(), story = story(boss))))
        assertTrue(reads(player(Script(), story = story(boss.copy(buffs = listOf(Buff(BuffKind.GUTS)))))))
        // The player says so
        val plan = BattlePlan(party, tables)
        assertTrue(reads(TurnPlayer(plan, CheckedModels(modelsWith(Script())), battle, isGimmick = true)))
    }

    private fun FloatArray.weakened() = List(3) { this[ENEMIES + it * 9 + 7] > 0 }

    @Test
    fun lostScreenEndsTheTurn() {
        val lost = object : BattleGame by battle {
            override fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean =
                throw ScreenLostException("no battle")
        }
        val plan = BattlePlan(BattleSetup(listOf("2", "17", "3")), tables)
        battle.front.indices.forEach { battle.front[it] = it }
        val models = CheckedModels(modelsWith(Script(skill(0, 0))))

        assertFailsWith<ScreenLostException> { TurnPlayer(plan, models, lost).playTurn() }
        assertTrue(battle.done.isEmpty())
    }

    @Test
    fun realModelPlaysAWholeBattle() {
        val policy = OnnxBattlePolicy.load(null) { File("../app/src/main/assets", it).inputStream() }
        policy.use {
            val player = player(it)
            repeat(12) { turn ->
                battle.wave = BattleHud.Wave(turn / 4 + 1, 3)
                battle.allyNp = List(3) { slot -> (turn * 30 + slot * 20) % 120 }
                battle.readyNps = CommandCard.NP.list.filterIndexed { slot, _ -> battle.allyNp[slot]!! >= 100 }.toSet()
                battle.enemyHp[turn % 3] = if (turn % 4 == 3) 60_000 else 5_000
                player.playTurn()
            }

            assertEquals(12, battle.done.count { action -> action.startsWith("attack") })
            assertEquals(0, player.fallbackTurns)
            assertContains(battle.done.joinToString(), "skill")
            assertContains(battle.done.joinToString(), "NP")
        }
    }

    private companion object {
        /** Altria (Caster), Altria, Cu Chulainn | Altria (Alter), Van Gogh (Miner), Emiya */
        val party = BattleSetup(listOf("castoria", "2", "17", "3", "428", "11"), mysticCode = "combat_uniform")
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        const val MASTER = ActionMask56.MASTER_SKILLS
        const val ORDER = ActionMask56.ORDER_CHANGES
        const val TARGETS = ActionMask56.TARGETS
        const val CARDS = ActionMask56.CARDS
        const val NPS = ActionMask56.NPS

        /** Skill of Elisabeth Bathory */
        const val DEFENCE_DOWN = 1

        /** Where the enemies start in the input of the model: each has 9 numbers, and lower defence is the 8th */
        const val ENEMIES = ObsBuilder338.SIZE - 5 * 8 - 3 * 9

        fun skill(slot: Int, skill: Int, target: Int = 0) = slot * 9 + skill * 3 + target
        fun order(slot: Int, back: Int) = ActionMask56.ORDER_CHANGES + slot * 3 + back
    }
}
