package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** The simulator only keeps those that its models look at. */
internal fun asInPython(buffs: List<Buff>) =
    buffs.filter { it.kind != BuffKind.OTHER || it.marks.isNotEmpty() || it.hasSubEffects }
        .map { if (it.kind == BuffKind.OTHER) it.copy(value = 0.0, times = null, type = "") else it }

/**
 * Every skill has to leave the same buffs on the same units as in FGAgent's simulator, where these cases come from
 * (`python scripts/export_android_tables.py`).
 */
class SkillBuffParityTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val suite = Json.decodeFromString<Cases>(
        File("src/test/resources/ai/skill_buff_cases.json").readText(),
    )
    private val cases = suite.cases

    @Test
    fun sameBuffsAsPython() {
        val wrong = cases.mapNotNull { case ->
            val state = case.state()
            val after = SimpleBuffTracker().apply { onUsed(case.action, state, case.choice) }.addTo(state)
            val buffs = after.front.map { asInPython(it!!.buffs) } to after.enemies.map { asInPython(it!!.buffs) }

            val expected = case.frontBuffs to case.enemyBuffs
            if (buffs == expected) null else "${case.name}:\n  expected $expected\n  but got  $buffs"
        }

        assertEquals(emptyList(), wrong, "${wrong.size} of ${cases.size} skills:\n${wrong.joinToString("\n")}\n")
        println("${cases.size} skills leave the same buffs, ${cases.count { it.leavesSomething }} of them at least one")
    }

    /** In a rehearsal the screen does not show it. */
    @Test
    fun sameNpAndStarsAsPython() {
        val wrong = cases.mapNotNull { case ->
            val state = case.state()
            val change = SimpleBuffTracker().shownAtOnce(case.action, state, case.choice)
            val skill = case.user?.let { state.front[it]!!.servant.skills[case.skill] }
                ?: state.mysticCode!!.skills[case.skill]

            val expected = ScreenChange(case.npGained, case.starsGained)
            if (change == expected || skill.showsMore) null else "${case.name}: expected $expected, but got $change"
        }

        assertEquals(emptyList(), wrong, "${wrong.size} of ${cases.size} skills:\n${wrong.joinToString("\n")}\n")
        assertTrue(cases.any { it.starsGained > 0 } && cases.any { case -> case.npGained.any { it > 0 } })
    }

    @Test
    fun allSkillsAreThere() {
        // Some are too new for the app, which leaves out a part of them
        val skills =
            cases.mapNotNull { case -> case.user?.let { case.front[it] to case.skill } } +
                suite.unknown.map { (servant, skill) -> servant to skill }

        assertEquals(tables.servants.flatMap { s -> s.skills.indices.map { s.id to it } }.toSet(), skills.toSet())
        assertEquals((1..10).toSet(), cases.map { it.level }.toSet())
        assertTrue(cases.count { it.leavesSomething } > cases.size / 2)
    }

    private fun Case.state() = AiBattleState(
        front = front.map { id ->
            val servant = assertNotNull(tables.find("$id"))
            AllyState(
                servant,
                hp = servant.hp,
                np = 100.0,
                cooldowns = List(3) { 0 },
                buffs = emptyList(),
                skillLevels = List(3) { level },
            )
        },
        reserve = emptyList(),
        enemies = enemyBuffs.map { EnemyState("saber", hp = 1_000_000, maxHp = 1_000_000, charge = 0, maxCharge = 3) },
        target = target,
        hand = listOf(HandCard(slot = 0, CardTypeEnum.Buster, stars)),
        turn = 1,
        wave = 1,
        waves = 1,
        mysticCode = mysticCode?.let { tables.mysticCodes.getValue(it) },
        masterCooldowns = List(3) { 0 },
        field = field,
    )

    @Serializable
    private class Cases(val cases: List<Case>, val unknown: List<List<Int>> = emptyList())

    @Serializable
    private class Case(
        val name: String,
        /** [ServantInfo.id] by slot */
        val front: List<Int>,
        /** `null` for a skill of the [mysticCode] */
        val user: Int? = null,
        @SerialName("mystic_code") val mysticCode: String? = null,
        val skill: Int,
        val level: Int = 10,
        val ally: Int,
        val target: Int,
        val choice: Int,
        val stars: Int,
        val field: Set<String>,
        @SerialName("np_gained") val npGained: List<Double>,
        @SerialName("stars_gained") val starsGained: Int,
        @SerialName("front_buffs") val frontBuffs: List<List<Buff>>,
        @SerialName("enemy_buffs") val enemyBuffs: List<List<Buff>>,
    ) {
        val action
            get() = if (user == null) AiAction.MasterSkill(skill, ally) else AiAction.ServantSkill(user, skill, ally)
        val leavesSomething get() = (frontBuffs + enemyBuffs).any { it.isNotEmpty() }
    }
}
