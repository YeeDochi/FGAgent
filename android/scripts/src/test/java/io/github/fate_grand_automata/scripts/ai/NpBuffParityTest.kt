package io.github.fate_grand_automata.scripts.ai

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * When the turn is over, every Noble Phantasm has to have left the same buffs on the same units as in FGAgent's simulator, where
 * these cases come from (`python scripts/export_android_tables.py`).
 */
class NpBuffParityTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val cases = Json.decodeFromString<Cases>(File("src/test/resources/ai/np_buff_cases.json").readText()).cases

    @Test
    fun sameBuffsAsPython() {
        val wrong = cases.mapNotNull { case ->
            val state = case.state()
            val tracker = SimpleBuffTracker()
            tracker.onUsed(AiAction.NoblePhantasm(case.user), state)
            tracker.onTurnEnd()
            val after = tracker.addTo(state)
            val buffs = after.front.map { asInPython(it!!.buffs) } to after.enemies.map { asInPython(it!!.buffs) }

            val expected = case.frontBuffs to case.enemyBuffs
            if (buffs == expected) null else "${case.name}:\n  expected $expected\n  but got  $buffs"
        }

        assertEquals(emptyList(), wrong, "${wrong.size} of ${cases.size} NPs:\n${wrong.joinToString("\n")}\n")
    }

    @Test
    fun allNpsAreThere() {
        val nps = cases.map { it.front[it.user] to it.np }

        assertEquals(tables.servants.flatMap { s -> s.nps.indices.map { s.id to it } }.toSet(), nps.toSet())
        for (seen in listOf(cases.map { it.level }, cases.map { it.overcharge })) {
            assertEquals((1..NoblePhantasmInfo.MAX_OVERCHARGE).toSet(), seen.toSet())
        }
        assertTrue(cases.count { it.leavesSomething } > cases.size / 3)
    }

    private fun Case.state() = AiBattleState(
        front = front.mapIndexed { slot, id ->
            val servant = assertNotNull(tables.find("$id"))
            AllyState(
                servant,
                hp = servant.hp,
                np = if (slot == user) 100.0 * overcharge else 0.0,
                cooldowns = List(3) { 0 },
                buffs = emptyList(),
                npLevel = level,
                npInUse = if (slot == user) np else 0,
            )
        },
        reserve = emptyList(),
        enemies = enemyBuffs.map { EnemyState("saber", hp = 1_000_000, maxHp = 1_000_000, charge = 0, maxCharge = 3) },
        target = target,
        hand = emptyList(),
        turn = 1,
        wave = 1,
        waves = 1,
        mysticCode = null,
        masterCooldowns = List(3) { 0 },
        field = field,
    )

    @Serializable
    private class Cases(val cases: List<Case>)

    @Serializable
    private class Case(
        val name: String,
        /** [ServantInfo.id] by slot */
        val front: List<Int>,
        val user: Int,
        /** Index in [ServantInfo.nps] */
        val np: Int,
        val level: Int,
        val overcharge: Int,
        val ally: Int,
        val target: Int,
        val choice: Int,
        val stars: Int,
        val field: Set<String>,
        @SerialName("front_buffs") val frontBuffs: List<List<Buff>>,
        @SerialName("enemy_buffs") val enemyBuffs: List<List<Buff>>,
    ) {
        val leavesSomething get() = (frontBuffs + enemyBuffs).any { it.isNotEmpty() }
    }
}
