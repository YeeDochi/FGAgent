package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class AiDecisionLoopTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())

    private fun ally(name: String) = assertNotNull(tables.find(name)).let {
        AllyState(it, hp = it.hp, np = 100.0, cooldowns = listOf(0, 0, 0), buffs = emptyList())
    }

    /** The screen never changes, as if every cooldown was misread. */
    private class StuckBattle(val state: AiBattleState) : BattleControls {
        var reads = 0
        val performed = mutableListOf<AiDecision>()

        override fun read() = state.also { reads++ }

        override fun perform(decision: AiDecision) {
            performed += decision
        }
    }

    private val battle = StuckBattle(
        AiBattleState(
            front = listOf(ally("castoria"), ally("1"), ally("17")),
            reserve = listOf(ally("2")),
            enemies = List(3) { EnemyState("saber", hp = 50_000, maxHp = 50_000, charge = 0, maxCharge = 3) },
            target = 0,
            hand = List(5) { HandCard(slot = it % 3, CardTypeEnum.Arts, stars = 0) },
            turn = 1,
            wave = 1,
            waves = 3,
            mysticCode = tables.mysticCodes.getValue("combat_uniform"),
            masterCooldowns = listOf(0, 0, 0),
        ),
    )

    /** Takes the first legal action in the order of [wishes], or else the first one there is. */
    private class Scripted(vararg val wishes: Int) : PolicyInference {
        val inputs = mutableListOf<FloatArray>()

        override fun selectAction(obs338: FloatArray, mask56: BooleanArray): PolicyResult {
            inputs += obs338
            val action = wishes.firstOrNull { mask56[it] } ?: mask56.indexOf(true)

            return PolicyResult(action, confidence = 1f, latencyMs = 0.0)
        }
    }

    @Test
    fun skillsFirstThenThreeCards() {
        // Attack up for all, NP charge for the third servant, the last enemy, then NP and cards
        val policy = Scripted(0, 5, 47, 53, 50, 48)
        val decisions = AiDecisionLoop(tables, policy).playTurn(battle)

        assertEquals(
            listOf(
                AiAction.ServantSkill(0, 0, 0),
                AiAction.ServantSkill(0, 1, 2),
                AiAction.SetTarget(2),
                AiAction.NoblePhantasm(0),
                AiAction.CommandCard(2),
                AiAction.CommandCard(0),
            ),
            decisions.map { it.action },
        )
        assertEquals(listOf(false, true, false, false, false, false), decisions.map { it.asksForAlly })
        assertEquals(decisions, battle.performed)
        // Not while cards cover the screen
        assertEquals(4, battle.reads)

        // The model knows about the buff right after the skill, and about the cards
        val attackUp = policy.inputs.map { it[ATTACK_UP] }
        assertEquals(0f, attackUp.first())
        assertTrue(attackUp.drop(1).all { it > 0f })
        assertEquals(listOf(0f, 0f, 0f, 0f, 1 / 3f, 2 / 3f), policy.inputs.map { it[SELECTED] })
    }

    @Test
    fun endsEvenIfNothingEverChanges() {
        // Whatever is legal and has the lowest number, so cards come last
        val decisions = AiDecisionLoop(tables, Scripted()).playTurn(battle).map { it.action }

        assertEquals(1, decisions.count { it is AiAction.OrderChange })
        // Whoever comes in with the Order Change can use the same slot once more
        val before = decisions.takeWhile { it !is AiAction.OrderChange }
        val after = decisions.drop(before.size)
        assertEquals(before.distinct(), before)
        assertEquals(after.distinct(), after)
        assertTrue(after.filterIsInstance<AiAction.ServantSkill>().all { it.servantIdx == 0 })
        assertEquals(1, decisions.count { it is AiAction.SetTarget })
        assertEquals(3, decisions.takeLastWhile { it is AiAction.CommandCard }.size)
    }

    @Test
    fun nothingToDoAfterTheBattle() {
        val over = StuckBattle(battle.state.copy(isOver = true))

        assertEquals(emptyList(), AiDecisionLoop(tables, Scripted()).playTurn(over))
        assertEquals(emptyList(), over.performed)
    }

    private companion object {
        // Positions in the input
        const val SELECTED = 5
        const val ATTACK_UP = 10 + 6
    }
}
