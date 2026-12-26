package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ActionMask56
import io.github.fate_grand_automata.scripts.ai.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.OnnxBattlePolicy
import io.github.fate_grand_automata.scripts.ai.PolicyInference
import io.github.fate_grand_automata.scripts.ai.PolicyResult
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.models.CommandCard
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class TurnPlayerTest {
    /** Wants exactly these actions, one after the other. Then it picks the first cards that it may. */
    private class Script(vararg actions: Int) : PolicyInference {
        val left = actions.toMutableList()
        val masks = mutableListOf<BooleanArray>()
        val inputs = mutableListOf<FloatArray>()

        override fun selectAction(obs338: FloatArray, mask56: BooleanArray): PolicyResult {
            masks += mask56
            inputs += obs338
            val action =
                left.removeFirstOrNull() ?: mask56.withIndex().first { (i, legal) -> legal && i >= CARDS }.index
            check(mask56[action]) { "Action $action is not legal" }

            return PolicyResult(action, confidence = 1f, latencyMs = 0.0)
        }
    }

    private class Always(private val action: () -> Int) : PolicyInference {
        override fun selectAction(obs338: FloatArray, mask56: BooleanArray) =
            PolicyResult(action(), confidence = 1f, latencyMs = 0.0)
    }

    private val battle = FakeBattle()
    private val log = mutableListOf<String>()

    private fun player(
        policy: PolicyInference,
        // Altria (Caster), Altria, Cu Chulainn | Altria (Alter), Van Gogh (Miner), Emiya
        setup: BattleSetup =
            BattleSetup(listOf("castoria", "2", "17", "3", "428", "11"), mysticCode = "combat_uniform"),
        story: List<StoryBattle> = emptyList(),
    ) = TurnPlayer(BattlePlan(setup, tables), tables, policy, battle, story) { log += it }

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

    private fun FloatArray.weakened() = List(3) { this[ENEMIES + it * 9 + 7] > 0 }

    @Test
    fun lostScreenEndsTheTurn() {
        val lost = object : BattleGame by battle {
            override fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean =
                throw ScreenLostException("no battle")
        }
        val plan = BattlePlan(BattleSetup(listOf("2", "17", "3")), tables)
        battle.front.indices.forEach { battle.front[it] = it }

        assertFailsWith<ScreenLostException> { TurnPlayer(plan, tables, Script(skill(0, 0)), lost).playTurn() }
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
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        const val MASTER = ActionMask56.MASTER_SKILLS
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
