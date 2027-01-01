package io.github.fate_grand_automata.scripts.hud

import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.test.assertEquals

/** The Japanese game has the numbers of a battle at the same places as the Korean one, but in another font. */
class JapaneseBattleTest {
    private val folder = File("src/test/resources/battle-hud-jp")

    /** The expected values were written down by eye. */
    @TestFactory
    fun `real screens`() = BattleSamples.local(folder.resolve("expected.tsv")).readLines().map { line ->
        val columns = line.split('\t')

        DynamicTest.dynamicTest(columns[0]) {
            val screen = BattleSamples.load(folder.resolve(columns[0]))
            val slots = 0..2
            fun text(values: List<Any?>) = values.joinToString(" ") { "${it ?: "-"}" }
            val facts = BattleHudReader.facts(screen, LAYOUT, NUMBERS, CLASSES)
            val seen = listOf(
                text(slots.map { NUMBERS.readHp(screen, LAYOUT.allyHp(it)) }),
                text(slots.map { NUMBERS.readNp(screen, LAYOUT.allyNp(it)) }),
                text(slots.map { NUMBERS.readEnemyHp(screen, LAYOUT.enemyHp(it)) }),
                text(listOf(NUMBERS.readStars(screen, LAYOUT.stars))),
                NUMBERS.readWave(screen, LAYOUT.wave)?.let { "${it.current}/${it.total}" } ?: "-",
                text(facts.allyLevels),
                text(facts.enemyLevels),
                text(facts.enemyClasses),
                text(listOf(facts.enemiesLeft)),
                text(listOf(facts.turn)),
            )

            assertEquals(columns.drop(1).joinToString(" | "), seen.joinToString(" | "))
        }
    }

    private companion object {
        val LAYOUT = BattleHudLayout(
            isWide = false,
            firstSkills = listOf(148, 784, 1418).map { Location(it, 1158) },
            attack = Location(2300, 1200),
            // 1752 is what the app finds on such a screen
            stageCountX = 1752 + BattleHudReader.JAPANESE_COUNTER,
        )
        val NUMBERS = NumberReader(NumberFont.JAPANESE) { char ->
            val name = mapOf(',' to "comma", '%' to "percent", '/' to "slash", '(' to "open", ')' to "close")[char]
            BattleSamples.asset("Jp/battle_digits/${name ?: char}.png")
        }
        val CLASSES = ClassIconReader(
            File("../app/src/main/assets/Kr/class_icons").listFiles()!!.associate {
                it.nameWithoutExtension to BattleSamples.asset("Kr/class_icons/${it.name}")
            },
        )
    }
}
