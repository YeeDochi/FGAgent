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
    fun `an enemy also gets what has only a name`() {
        val state = battle.copy(front = listOf(ally("353"), mash, cu))
        tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 2, allyTargetIdx = 0), state)

        assertTrue(tracker.addTo(state).enemies.all { enemy -> enemy!!.buffs.any { it.type == "TRAIT_ADD" } })
        // There is nothing on the screen to compare it with
        assertTrue(tracker.ofEnemy(0).none { it.type == "TRAIT_ADD" })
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
            assertEquals(listOf(kinds[choice]), after.front[1]!!.buffs.map { it.kind } - BuffKind.OTHER)
        }
    }

    /** Salome's debuff immunity can have the same icon as her defence up, and comes before it. */
    @Test
    fun whatHasOnlyANameTakesNoIcon() {
        val state = battle.copy(front = listOf(ally("260"), mash, cu))
        tracker.onUsed(AiAction.ServantSkill(servantIdx = 0, skillIdx = 1, allyTargetIdx = 0), state)
        fun names() = tracker.addTo(state).front[0]!!.buffs.map { it.name }
        assertEquals(listOf("DEBUFF_IMMUNE", "DEF_UP", "INVULN"), names().filter { it != "OTHER" }.take(3))
        assertFalse(tracker.ofAlly(0).any { it.kind == BuffKind.OTHER })

        // The immunity is used up, and there is something that nobody knew of
        val shared = ShownBuff.icon(listOf(BuffKind.DEF_UP, BuffKind.DAMAGE_CUT, BuffKind.OTHER))
        val shown =
            listOf(
                shared,
                ShownBuff.icon(listOf(BuffKind.INVULN, BuffKind.OTHER)),
                ShownBuff.icon(listOf(BuffKind.ATK_DOWN)),
            )
        tracker.onAllyRead(0, shown, BuffKind.entries.toSet() - BuffKind.OTHER, state)

        assertEquals(setOf("DEF_UP", "INVULN", "ATK_DOWN", "DEBUFF_IMMUNE"), names().toSet())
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

    /** Reines: less defence for all enemies, and Overcharge for everybody's next NP. Andersen: more attack by Overcharge */
    private val nps = battle.copy(
        front = listOf(ally("241").copy(np = 100.0), ally("33").copy(np = 100.0, npLevel = 5), cu),
    )
    private fun np(slot: Int, state: AiBattleState = nps) = tracker.onUsed(AiAction.NoblePhantasm(slot), state)

    @Test
    fun noblePhantasmsLeaveBuffsOnceTheyArePlayed() {
        fun defence() = tracker.addTo(nps).let { state -> state.enemies.map { state.total(it!!, BuffKind.DEF_DOWN) } }
        np(0)
        assertEquals(List(3) { 0.0 }, defence(), "nothing has been played yet")
        tracker.onTurnEnd()

        // One of three turns is over
        repeat(2) {
            for (down in defence()) assertEquals(0.3, down, 1e-6)
            tracker.onTurnEnd()
        }
        assertEquals(List(3) { 0.0 }, defence())
    }

    @Test
    fun overchargeOfNoblePhantasms() {
        np(1)
        tracker.onTurnEnd()
        assertAttack(0.2, 0.2, 0.2, state = nps)
        repeat(3) { tracker.onTurnEnd() }

        // A second gauge
        np(1, nps.copy(front = nps.front.map { it!!.copy(np = 200.0) }))
        tracker.onTurnEnd()
        assertAttack(0.25, 0.25, 0.25, state = nps)
        repeat(3) { tracker.onTurnEnd() }

        // One more for the NP before it, and one more for what that NP does
        np(0)
        np(1)
        tracker.onTurnEnd()
        assertAttack(0.3, 0.3, 0.3, state = nps)
        // Both have used it up or got it after their own NP
        val left = nps.front.indices.map { slot -> tracker.ofAlly(slot).count { it.kind == BuffKind.OVERCHARGE_UP } }
        assertEquals(listOf(1, 0, 1), left)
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
