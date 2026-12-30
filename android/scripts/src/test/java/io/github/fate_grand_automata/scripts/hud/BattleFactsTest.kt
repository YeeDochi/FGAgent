package io.github.fate_grand_automata.scripts.hud

import io.github.fate_grand_automata.scripts.fgagent.BattleReads
import io.github.fate_grand_automata.scripts.fgagent.BattleValue
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.test.assertEquals

/** Levels, classes and counters that are written on the battle screen */
class BattleFactsTest {
    private class Sample(line: String) {
        private val columns = line.split('\t')
        val file = columns[0]
        val layout = if (columns[1] == "wide") KR_REFERENCE else USUAL
        val facts = BattleFacts(
            allyLevels = columns[2].split(' ').map { it.toIntOrNull() },
            enemyLevels = columns[3].split(' ').map { it.toIntOrNull() },
            enemyClasses = columns[4].split(' ').map { name -> name.takeIf { it != "-" } },
            enemiesLeft = columns[5].toInt(),
            turn = columns[6].toInt(),
            commandSpells = columns[7].toInt(),
        )
    }

    private val folder = BattleSamples.folder.resolve("facts")

    @TestFactory
    fun `real screens`() = BattleSamples.local(folder.resolve("expected.tsv")).readLines().map(::Sample).map {
        DynamicTest.dynamicTest(it.file) {
            assertEquals(it.facts, read(BattleSamples.load(folder.resolve(it.file)), it.layout))
        }
    }

    @Test
    fun `an empty screen says nothing`() {
        val nothing = Pixels(1280, 720, ByteArray(1280 * 720 * 3) { 90 })

        // All strokes are dark, as they are once they are used
        assertEquals(BattleFacts(commandSpells = 0), read(nothing, USUAL))
    }

    @Test
    fun `half used strokes are not counted`() {
        val screen = Pixels(1280, 720, ByteArray(1280 * 720 * 3) { 90 })
        // One half of the second stroke glows
        for (y in 65..80) for (x in 1040..1060) for (c in 0..2) screen.data[(y * 1280 + x) * 3 + c] = -1

        assertEquals(null, CommandSpellReader.read(screen, USUAL))
    }

    @Test
    fun `every icon is a class of the tables`() {
        assertEquals(14, ICONS.size)
        val tables = File("../app/src/main/assets/ai/fgo_android_tables.json").readText()
        for (name in ICONS.keys) assertEquals(true, "\"$name\"" in tables, name)
    }

    @TestFactory
    fun `every class is told from the others`() = ICONS.map { (name, icon) ->
        DynamicTest.dynamicTest(name) {
            for (layout in listOf(USUAL, KR_REFERENCE)) {
                val screen = Pixels(1544, 720, ByteArray(1544 * 720 * 3) { 90 })
                val place = layout.enemyClass(1)
                for (y in 0 until icon.height) {
                    for (x in 0 until icon.width) {
                        if (icon[x, y] == 0) continue
                        // Of a bronze enemy
                        val at = ((y + place.y.round() / 2) * 1544 + x + place.x.round() / 2) * 3
                        listOf(0.45, 0.6, 0.85).forEachIndexed { c, share ->
                            screen.data[at + c] = (icon[x, y] * share).toInt().toByte()
                        }
                    }
                }

                assertEquals(listOf(null, name, null), read(screen, layout).enemyClasses)
            }
        }
    }

    @Test
    fun `what is switched off is not read`() {
        val line = BattleSamples.local(folder.resolve("expected.tsv")).readLines().map(::Sample).first()
        val screen = BattleSamples.load(folder.resolve(line.file))

        for (value in BattleValue.entries) {
            val expected = with(line.facts) {
                when (value) {
                    BattleValue.AllyLevels -> copy(allyLevels = BattleFacts.NOBODY)

                    BattleValue.EnemyLevels -> copy(enemyLevels = BattleFacts.NOBODY)

                    BattleValue.EnemyClasses -> copy(enemyClasses = BattleFacts.NOBODY)

                    BattleValue.EnemiesLeft -> copy(enemiesLeft = null)

                    BattleValue.Turn -> copy(turn = null)

                    BattleValue.CommandSpells -> copy(commandSpells = null)

                    // On the cards, in the details of a servant, and on the party screen
                    BattleValue.CardStars, BattleValue.CardCodes,
                    BattleValue.AllyAtk, BattleValue.PartyLevels, BattleValue.PartyHp, BattleValue.PartyAtk,
                    -> this
                }
            }
            assertEquals(expected, read(screen, line.layout, BattleReads.allBut(value.key)), value.key)
        }
    }

    private fun read(screen: Pixels, layout: BattleHudLayout, reads: BattleReads = BattleReads()) =
        BattleHudReader.facts(screen, layout, BattleSamples.numbers, CLASSES, reads)

    private companion object {
        val USUAL = BattleHudLayout(
            isWide = false,
            firstSkills = listOf(148, 784, 1418).map { Location(it, 1158) },
            attack = Location(2300, 1200),
            stageCountX = 1754,
        )

        /** The Korean screenshot of FGA, 1544x720 */
        val KR_REFERENCE = BattleHudLayout(
            isWide = true,
            firstSkills = listOf(256, 892, 1526).map { Location(it, 1117) },
            attack = Location(3088 - 460, 1210),
            stageCountX = 2220,
        )

        val ICONS = File("../app/src/main/assets/Kr/class_icons").listFiles()!!.associate {
            it.nameWithoutExtension to BattleSamples.asset("Kr/class_icons/${it.name}")
        }
        val CLASSES = ClassIconReader(ICONS)
    }
}
