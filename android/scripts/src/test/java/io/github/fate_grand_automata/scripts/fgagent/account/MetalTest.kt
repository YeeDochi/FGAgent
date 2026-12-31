package io.github.fate_grand_automata.scripts.fgagent.account

import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The frames that Grails and Grand Servants give to a card. The same as in `tests/test_spirit_list.py` of FGAgent */
class MetalTest {
    private fun metals(rarity: Int, maxLevel: Int?) = Metal.entries.filter {
        Metal.isRight(rarity, Tile(0, 0, 0, 0, it, maxLevel, maxLevel))
    }

    /** A real list had a servant of three stars at 100/100, and another one of two stars at 90/90. The scan stopped there. */
    @Test
    fun `Grails change the metal`() {
        assertEquals(listOf(Metal.Silver, Metal.Grand), metals(3, 70))
        assertEquals(listOf(Metal.Silver, Metal.Grand), metals(3, 75))
        assertEquals(listOf(Metal.Bronze, Metal.Grand), metals(2, 65))
        assertEquals(listOf(Metal.Silver, Metal.Grand), metals(2, 75))
        for (rarity in 1..5) {
            assertEquals(listOf(Metal.Gold, Metal.Grand), metals(rarity, 100))
            assertTrue(Metal.GoldRed in metals(rarity, 120))
        }
        // In the order of the Noble Phantasms the cards show their level instead
        assertEquals(listOf(Metal.Gold, Metal.Silver, Metal.GoldRed, Metal.Grand), metals(3, 5))
        assertFalse(Metal.Silver in metals(5, 5))
        assertFalse(Metal.Silver in metals(5, null))
        assertFalse(Metal.Gold in metals(0, 100))
        assertTrue(Metal.isRight(4, Tile(0, 0, 0, 0, null, 90, 90)))
    }

    /** A real scan stopped at a row where three of five servants had all skills at 10. */
    @Test
    fun `cards that have nothing left to enhance are found`() {
        for (dark in listOf(setOf(0, 1, 2), (0..14).toSet())) {
            for (layout in listOf(ListLayout.Skills, ListLayout.Levels, ListLayout.Appends)) {
                val phone = CardListPhone(layout, 3, isDark = { it in dark })
                val tiles = AccountSamples.readers.lists.findTiles(phone.look(), layout)

                assertTrue(tiles.size >= 2 * layout.columns, "$layout: ${tiles.size}")
                assertTrue(tiles.none { it.metal == null })
            }
        }
    }

    /** The list once began with such cards, and they were left out. */
    @TestFactory
    fun `cards with any frame are found`() = listOf<(Int) -> Metal?>(
        { if (it == 2) Metal.Grand else Metal.Gold },
        { if (it in setOf(0, 5, 14)) null else Metal.Gold },
        // The whole first row
        {
            if (it >= 8) {
                Metal.Silver
            } else if (it % 2 == 0) {
                Metal.Grand
            } else {
                null
            }
        },
    ).mapIndexed { i, metal ->
        dynamicTest("$i") {
            val phone = CardListPhone(ListLayout.Origins, 3, metal = metal)
            val tiles = AccountSamples.readers.lists.findTiles(phone.look(), ListLayout.Origins)

            assertEquals(List(24, metal), tiles.map { it.metal })
            assertTrue(tiles.none { it.isInParty })
        }
    }

    /**
     * A scan on a phone of 2340x1080 stopped after 215 servants, at the first silver cards. The list stood still, so every other
     * look at it failed as well. The colours and the frame of a silver card are from its last picture.
     */
    @TestFactory
    fun `silver cards do not hide the list of a longer screen`() = (0..42 step 2).map { off ->
        dynamicTest("$off to the right") {
            val silver = setOf(4, 12, 15)
            val phone = CardListPhone(
                ListLayout.Origins,
                3,
                metal = { if (it in silver) Metal.Silver else Metal.Gold },
                width = 2340,
                off = off,
            ) { corner ->
                for (card in 0 until 24) {
                    val (left, top) = corner(card)
                    for (x in 0..40) {
                        val color = when {
                            card !in silver -> intArrayOf(57 - 4 * x / 5, 174 + x / 4, 210 + 3 * x / 5)
                            x < 6 -> intArrayOf(143, 143, 143)
                            else -> IntArray(3) { 171 + x / 4 }
                        }
                        fill(left + x..left + x, top + 181..top + 198, *color)
                    }
                }
            }
            val tiles = AccountSamples.readers.lists.findTiles(phone.look(), ListLayout.Origins)

            assertEquals(24, tiles.size)
            assertTrue(tiles.all { abs(it.x - phone.corner(it.row * 8 + it.column).x) <= 2 }, "${tiles.map { it.x }}")
        }
    }
}
