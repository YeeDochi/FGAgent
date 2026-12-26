package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ServantTablesTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())

    private fun find(spec: String) = assertNotNull(tables.find(spec), spec)

    @Test
    fun accentsDoNotMatter() {
        val expected = mapOf(
            "durga" to "Durgā",
            "cu chulainn" to "Cú Chulainn",
            "scathach" to "Scáthach",
            "scathach-skadi" to "Scáthach-Skadi",
            "angra mainiiu" to "Aŋra Mainiiu",
            "hai ba trung" to "Hai Bà Trưng",
            "asvatthaman" to "Aśvatthāman",
            "konstantinos xi" to "Kōnstantînos XI",
            "Fergus Mac Roich" to "Fergus mac Róich",
        )

        assertEquals(expected, expected.mapValues { (spec, _) -> find(spec).name })
        assertEquals(listOf(383, 17, 70, 215, 107), expected.keys.take(5).map { find(it).collectionNo })
    }

    @Test
    fun accentsCanStillBeTyped() {
        for (servant in tables.servants) assertEquals(servant.name, find(servant.name).name)

        assertEquals(383, find("DURGĀ").collectionNo)
        // The same letter as two characters
        assertEquals(383, find("Durga\u0304").collectionNo)
    }

    @Test
    fun namesInOtherScriptsFindNobody() {
        assertNull(tables.find("마슈"))
        assertNull(tables.find(""))
    }

    @Test
    fun mashOfPart1() {
        val mash = find("mash_base")
        val (snowflakes, chalk, resolution) = mash.skills

        for (spec in listOf(
            "mash_part1",
            "part1_mash",
            "MASH_BASE",
            "${mash.id}",
        )) {
            assertEquals(mash, tables.find(spec))
        }
        assertEquals("shielder", mash.className)
        assertEquals(3, mash.rarity)
        assertEquals(10302 to 6791, mash.hp to mash.atk)
        assertEquals(
            listOf(CardTypeEnum.Quick, CardTypeEnum.Arts, CardTypeEnum.Arts, CardTypeEnum.Buster, CardTypeEnum.Buster),
            mash.deck,
        )

        assertEquals(listOf(false, true, false), mash.skills.map { it.needsAlly })
        assertEquals(listOf(7, 9, 8), mash.skills.map { it.cooldown(1) })
        assertEquals(listOf(5, 7, 6), mash.skills.map { it.cooldown(10) })

        val defence = snowflakes.appliedBuffs.single()
        assertEquals(SkillBuffEffect.Target.ALL_ALLIES to BuffKind.DEF_UP, defence.target to defence.kind)
        assertEquals(listOf(0.10, 0.15), listOf(1, 10).map { defence.value(it) })
        assertEquals(3, defence.turns)

        val invincible = chalk.appliedBuffs.single()
        assertEquals(SkillBuffEffect.Target.ONE_ALLY to BuffKind.INVULN, invincible.target to invincible.kind)
        assertEquals(1, invincible.turns)

        val (taunt, npGain) = resolution.appliedBuffs
        assertEquals(SkillBuffEffect.Target.SELF to BuffKind.TAUNT, taunt.target to taunt.kind)
        assertEquals(SkillBuffEffect.Target.SELF to "NP_GAIN_UP", npGain.target to npGain.type)
        assertEquals(listOf(2.0, 4.0), listOf(1, 10).map { npGain.value(it) })
        assertEquals(listOf<Int?>(1, 1), resolution.appliedBuffs.map { it.turns })

        assertEquals(CardTypeEnum.Arts, mash.nps.single().card)
        assertTrue(!mash.nps.single().isAttack)
    }

    @Test
    fun theOtherMashIsStillThere() {
        val mash = find("mash")

        for (spec in listOf("1", "800100", "mashu", "Mash Kyrielight")) assertEquals(mash, tables.find(spec))
        assertEquals(800100, mash.id)
        assertEquals(listOf(false, false, false), mash.skills.map { it.needsAlly })
    }
}
