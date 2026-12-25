package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class SimpleBuffTrackerTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val tracker = SimpleBuffTracker()

    private val castoria = ally("castoria")
    private val mash = ally("1")
    private val cu = ally("17")
    private val battle = AiBattleState(
        front = listOf(castoria, mash, cu),
        reserve = listOf(ally("2"), ally("castoria")),
        enemies = List(3) { EnemyState("saber", hp = 50_000, maxHp = 50_000, charge = 0, maxCharge = 3) },
        target = 1,
        hand = emptyList(),
        turn = 1,
        wave = 1,
        waves = 3,
        mysticCode = tables.mysticCodes.getValue("combat_uniform"),
        masterCooldowns = listOf(0, 0, 0),
    )

    private fun ally(name: String) = assertNotNull(tables.find(name)).let {
        AllyState(it, hp = it.hp, np = 0.0, cooldowns = listOf(0, 0, 0), buffs = emptyList())
    }

    private fun attack(slot: Int, state: AiBattleState = battle) =
        tracker.addTo(state).let { it.total(it.front[slot]!!, BuffKind.ATK_UP) }

    private fun assertAttack(vararg bySlot: Double, state: AiBattleState = battle) =
        bySlot.forEachIndexed { slot, expected -> assertEquals(expected, attack(slot, state), 1e-6, "slot $slot") }

    @Test
    fun buffForEverybodyLastsThreeTurns() {
        assertAttack(0.0, 0.0, 0.0)
        tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 0, allyTargetIdx = 0), battle)

        repeat(3) {
            assertAttack(0.2, 0.2, 0.2)
            tracker.onTurnEnd()
        }
        assertAttack(0.0, 0.0, 0.0)
    }

    @Test
    fun buffForOneAlly() {
        tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 2, allyTargetIdx = 2), battle)

        val state = tracker.addTo(battle)
        val protected = state.front.map { state.has(it!!, BuffKind.INVULN) }
        assertEquals(listOf(false, false, true), protected)
        // The skill also has "special attack", which is something else than attack up
        assertAttack(0.0, 0.0, 0.0)
        assertEquals(0.5, state.total(state.front[2]!!, BuffKind.ARTS_UP), 1e-6)

        // Each part of the skill has its own duration
        tracker.onTurnEnd()
        val later = tracker.addTo(battle)
        assertFalse(later.has(later.front[2]!!, BuffKind.INVULN))
        assertEquals(0.5, later.total(later.front[2]!!, BuffKind.ARTS_UP), 1e-6)
    }

    @Test
    fun skillLevelsCount() {
        // The step to level 10 is twice as big as the others
        for ((level, attack) in listOf(1 to 0.1, 9 to 0.18, 10 to 0.2)) {
            val tracker = SimpleBuffTracker()
            val state = battle.copy(front = listOf(castoria.copy(skillLevels = listOf(level, 1, 1)), mash, cu))
            tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 0, allyTargetIdx = 0), state)

            val after = tracker.addTo(state)
            for (ally in after.front) assertEquals(attack, after.total(ally!!, BuffKind.ATK_UP), 1e-6, "level $level")
        }
    }

    @Test
    fun pickedOptionOfASkill() {
        // Van Gogh (Miner): Quick, Arts or Buster for everybody
        val state = battle.copy(front = listOf(ally("428"), mash, cu))
        val skill = AiAction.ServantSkill(servantIdx = 0, skillIdx = 0, allyTargetIdx = 0)
        val kinds = listOf(BuffKind.QUICK_UP, BuffKind.ARTS_UP, BuffKind.BUSTER_UP)

        for (choice in kinds.indices) {
            val after = SimpleBuffTracker().apply { onUsed(skill, state, choice) }.addTo(state)
            assertEquals(listOf(kinds[choice]), after.front[1]!!.buffs.map { it.kind })
        }
    }

    @Test
    fun buffsForAFewAttacks() {
        // Altria Alter: Buster up for 3 attacks within 5 turns
        val hand = List(5) {
            HandCard(slot = if (it < 3) 0 else 1, if (it == 1) CardTypeEnum.Arts else CardTypeEnum.Buster, stars = 0)
        }
        val state = battle.copy(front = listOf(ally("3"), mash, cu), hand = hand)
        tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 0, allyTargetIdx = 0), state)
        fun hasBuster() = tracker.addTo(state).let { it.has(it.front[0]!!, BuffKind.BUSTER_UP) }

        fun attack(vararg cards: Int) {
            for (card in cards) tracker.onUsed(AiAction.CommandCard(card), state)
            assertTrue(hasBuster(), "all cards are picked before the first attack")
            tracker.onTurnEnd()
        }

        // The Arts card and those of Mash don't count, nor does the Extra Attack
        attack(0, 1, 2)
        assertTrue(hasBuster())
        attack(3, 4, 1)
        assertTrue(hasBuster())
        attack(3, 4, 0)
        assertFalse(hasBuster())
    }

    @Test
    fun stunOnlyHitsTheTargetAndEndsWithTheTurn() {
        tracker.onUsed(AiAction.MasterSkill(skillIdx = 1, allyTargetIdx = 0), battle)

        fun stunned() = tracker.addTo(battle).let { state -> state.enemies.map { state.isStunned(it!!) } }
        assertEquals(listOf(false, true, false), stunned())
        tracker.onTurnEnd()
        assertEquals(listOf(false, false, false), stunned())
    }

    @Test
    fun enemiesOfTheNextWaveAreNew() {
        tracker.onUsed(AiAction.MasterSkill(skillIdx = 1, allyTargetIdx = 0), battle)

        assertTrue(tracker.addTo(battle.copy(wave = 2)).enemies.all { it!!.buffs.isEmpty() })
    }

    @Test
    fun buffsLeaveWithTheServantAndStandStillInReserve() {
        tracker.onUsed(AiAction.MasterSkill(skillIdx = 0, allyTargetIdx = 0), battle)
        assertAttack(0.3, 0.3, 0.3)

        // The two Castorias trade places
        tracker.onUsed(AiAction.OrderChange(frontIdx = 0, backIdx = 1), battle)
        assertAttack(0.0, 0.3, 0.3)
        tracker.onTurnEnd()
        assertAttack(0.0, 0.0, 0.0)

        tracker.onUsed(AiAction.OrderChange(frontIdx = 0, backIdx = 1), battle)
        assertAttack(0.3, 0.0, 0.0)
    }

    @Test
    fun whoeverReplacesTheFallenHasNoBuffs() {
        tracker.onUsed(AiAction.MasterSkill(skillIdx = 0, allyTargetIdx = 0), battle)
        val later = battle.copy(front = listOf(castoria, battle.reserve[0], cu), reserve = battle.reserve.drop(1))

        assertAttack(0.3, 0.0, 0.3, state = later)
        // Mash is back, but as somebody else
        assertAttack(0.3, 0.0, 0.3)
    }

    @Test
    fun startingBuffsRunOut() {
        val buffs = listOf(Buff(BuffKind.ATK_UP, 0.1), Buff(BuffKind.ATK_UP, 0.4, turns = 2.5))
        val state = battle.copy(front = listOf(castoria.copy(buffs = buffs), mash, cu))

        repeat(3) {
            assertAttack(0.5, 0.0, 0.0, state = state)
            tracker.onTurnEnd()
        }
        assertAttack(0.1, 0.0, 0.0, state = state)
    }
}
