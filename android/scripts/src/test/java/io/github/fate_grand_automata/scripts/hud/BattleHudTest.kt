package io.github.fate_grand_automata.scripts.hud

import assertk.assertThat
import assertk.assertions.isEqualTo
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory

/** The numbers and gauges have to read the same here as in FGAgent, where the [BattleSamples] come from. */
class BattleHudTest {
    @TestFactory
    fun readsTheSameAsPython() = BattleSamples.all.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            val hud = BattleHudReader.read(sample.picture, sample.layout, BattleSamples.numbers, EnemyGaugeReader())

            assertThat(hud.toString()).isEqualTo(sample.hud)
        }
    }

    /** That of Gilgamesh did in the light battles of Orleans, so the model took him for a servant of the highest level. */
    @Test
    fun `armor that looks like half a digit does not hide four digits`() {
        val picture = BattleSamples.load(BattleSamples.local(BattleSamples.folder.resolve("ally_hp_armor.png")))

        // The picture begins at 204, 618 of the screen
        val hp = BattleSamples.numbers.readHp(picture, HudArea(411.6 - 2 * 204, 1240.7 - 2 * 618, 180.0, 52.0))

        assertThat(hp).isEqualTo(7575)
    }
}
