package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

/** The same lists as in `tests/test_account_scan.py` and `tests/test_item_list.py` of FGAgent */
class ListScrollTest {
    private val reader = AccountSamples.readers.lists

    private fun rowsSeen(phone: CardListPhone, layout: ListLayout): Set<Int> {
        val seen = mutableSetOf<Int>()
        ListScroller(phone, reader, layout).forEachPage { firstRow, picture ->
            for (tile in reader.findTiles(picture, layout)) {
                val row = firstRow + tile.row
                assertTrue(
                    abs((phone.first - phone.offset) / layout.zoom + CardListPhone.PITCH * row - tile.y) <= 3,
                    "row $row at ${tile.y}",
                )
                seen += row
            }
            true
        }

        return seen
    }

    @TestFactory
    fun `every row is seen and known by its number`() = listOf(
        Triple(ListLayout.Origins, 14, 1200),
        Triple(ListLayout.Origins, 3, 0),
        Triple(ListLayout.Skills, 11, 900),
        Triple(ListLayout.Skills, 2, 0),
        Triple(ListLayout.Appends, 9, 0),
    ).flatMap { (layout, rows, scrolled) ->
        listOf(0, 20).map { slide ->
            dynamicTest("$layout $rows $slide") {
                assertEquals((0 until rows).toSet(), rowsSeen(CardListPhone(layout, rows, scrolled, slide), layout))
            }
        }
    }

    /**
     * The list of Craft Essences for a party shows less than two rows, so it can stop with no whole row in view. The app took that
     * for another screen, and put the whole party in again.
     */
    @TestFactory
    fun `a list that shows less than two rows is seen to its end`() = (0..60 step 4).map { slide ->
        dynamicTest("$slide") {
            val layout = ListLayout.PartyCraftEssences
            assertEquals((0 until 24).toSet(), rowsSeen(CardListPhone(layout, 24, 500, slide), layout))
        }
    }

    /**
     * Measured in the game on 2026-12-31: a swipe at 1524 darkened the card that ends at 1517, and one at 1546 the card from 1551
     * on. Between 1528 and 1540 none got dark. A dark card counts as a member of the party, so the app went past the Craft Essence
     * that it was looking for.
     */
    @TestFactory
    fun `a swipe touches no card`() = ListLayout.entries.map { layout ->
        dynamicTest("$layout") {
            for (column in 0 until layout.columns) {
                val left = layout.left + PITCH_X * column * layout.zoom
                val right = left + CARD_WIDTH * layout.zoom
                assertTrue(layout.swipeX >= right + 11 || layout.swipeX <= left - 11, "column $column: $left to $right")
            }
        }
    }

    /** A strong account begins with servants whose skills are all at 10. The game shows them darker, and once nothing was found. */
    @TestFactory
    fun `servants with every skill at 10 are part of the list`() =
        listOf(ListLayout.Skills, ListLayout.Appends, ListLayout.Levels).flatMap { layout ->
            mapOf<String, (Int) -> Boolean>(
                "all" to { true },
                "all but one" to { it != layout.columns * 2 - 1 },
                "the first ones" to { it < 17 },
            ).map { (name, isDark) ->
                dynamicTest("$layout $name") {
                    val phone = CardListPhone(layout, 9, 500, isDark = isDark)
                    assertEquals((0 until 9).toSet(), rowsSeen(phone, layout))
                    val tiles = reader.findTiles(CardListPhone(layout, 9, isDark = isDark).look(), layout)
                    assertEquals(tiles.indices.map(isDark), tiles.map { it.isDark })
                    assertEquals(tiles.indices.map { Metal.entries[it % layout.columns % 3] }, tiles.map { it.metal })
                }
            }
        }

    /** The scroll bar of a real phone ended higher, and the scan never came to an end there. */
    @TestFactory
    fun `the end is found on every phone`() = listOf(1, 4, 5, 6, 8, 11).flatMap { rows ->
        mapOf(
            "usual" to CardListPhone(ListLayout.Origins, rows),
            "short bar" to CardListPhone(ListLayout.Origins, rows, short = 25),
            "no bar" to CardListPhone(ListLayout.Origins, rows, hasBar = false),
        ).map { (name, phone) ->
            dynamicTest("$rows $name") {
                assertEquals((0 until rows).toSet(), rowsSeen(phone, ListLayout.Origins))
                assertTrue(phone.moves.size < 3 * rows + 6)
            }
        }
    }

    @TestFactory
    fun `an ignored swipe is not the end without the scroll bar`() =
        listOf(25 to true, 0 to false).flatMap { (short, hasBar) ->
            fun phone(ignored: (Int) -> Boolean) =
                CardListPhone(ListLayout.Origins, 11, short = short, hasBar = hasBar, ignored = ignored)

            listOf(setOf(2), setOf(2, 3), setOf(3, 4, 5)).map { ignored ->
                dynamicTest("$short $hasBar $ignored") {
                    assertEquals((0 until 11).toSet(), rowsSeen(phone { it in ignored }, ListLayout.Origins))
                }
            } + dynamicTest("$short $hasBar for good") {
                assertFailsWith<ScreenLostException> { rowsSeen(phone { it >= 3 }, ListLayout.Origins) }
            }
        }

    @Test
    fun `rows that look the same are counted by the scroll bar`() {
        for (short in listOf(0, 25)) {
            assertEquals(
                (0 until 11).toSet(),
                rowsSeen(CardListPhone(ListLayout.Origins, 11, short = short, same = 3..8), ListLayout.Origins),
            )
        }
        // Without it nobody can tell
        assertFailsWith<ScreenLostException> {
            rowsSeen(CardListPhone(ListLayout.Origins, 11, hasBar = false, same = 3..8), ListLayout.Origins)
        }
    }

    /** It was so on an account with 21 equal rows of embers. The bar had gone by 24 pixels of 13.8 each. */
    @Test
    fun `the scroll bar knows better than rows that look the same`() {
        val byBar = 8446.8 + 24 * 13.8

        assertEquals(null, ListScroller.choose(listOf(8446.8 + 117.6), 8446.8 + 357, byBar))
        assertEquals(8787.8, ListScroller.choose(listOf(8564.4, 8787.8, 9011.4), 8446.8 + 357, byBar))
        // Without a bar there is nothing better
        assertEquals(8564.4, ListScroller.choose(listOf(8564.4), 8446.8 + 357, null))
    }

    /** A new account has a few servants and then nothing but embers, and the first swipe already ends at the bottom. */
    @Test
    fun `the length of the handle tells the rows of a short list`() {
        fun phone(handle: Int) = CardListPhone(ListLayout.Origins, 5, cards = 35, handle = handle, same = 2..4)

        assertEquals((0 until 5).toSet(), rowsSeen(phone(566), ListLayout.Origins))
        // The shortest one says nothing
        assertFailsWith<ScreenLostException> { rowsSeen(phone(75), ListLayout.Origins) }
    }

    @Test
    fun `ignored swipes are not the end of the list`() {
        for (ignored in listOf(setOf(4, 5, 6), setOf(1, 2))) {
            val phone = CardListPhone(ListLayout.Origins, 14, ignored = { it in ignored })

            assertEquals((0 until 14).toSet(), rowsSeen(phone, ListLayout.Origins))
            assertTrue(0 in phone.moves)
        }
    }

    @Test
    fun `a list that stops moving is not taken for complete`() {
        val phone = CardListPhone(ListLayout.Origins, 14, ignored = { it >= 4 })
        assertFailsWith<ScreenLostException> { rowsSeen(phone, ListLayout.Origins) }
    }

    @Test
    fun `nothing is swiped where there is no list`() {
        val phone = CardListPhone(ListLayout.Origins, 10)
        assertFailsWith<ScreenLostException> { rowsSeen(phone, ListLayout.Skills) }
        assertTrue(phone.moves.isEmpty())
    }

    /** Also if the game ignores the tap */
    @Test
    fun `a tap on the scroll bar goes back to the top`() = ListLayout.entries.forEach { layout ->
        fun swipesUp(worksBar: Boolean): Int {
            val down = (30 * CardListPhone.PITCH * layout.zoom).toInt()
            val phone = CardListPhone(layout, 60, scrolled = down, worksBar = worksBar)
            ListScroller(phone, reader, layout).forEachPage { _, _ -> false }
            assertEquals(0.0, phone.offset)
            assertEquals(1, phone.taps)

            return phone.moves.size
        }

        assertTrue(swipesUp(worksBar = true) <= 3)
        // Lists with large cards can stop halfway up where no whole row is in view
        if (layout.columns == 8) assertTrue(swipesUp(worksBar = false) > 10)
    }

    /** With hundreds of cards the bar stands at its top while a whole row is still above the screen. */
    @Test
    fun `a very long list begins with its first row`() {
        val phone = CardListPhone(ListLayout.Origins, 200, scrolled = 300)
        ListScroller(phone, reader, ListLayout.Origins).forEachPage { _, _ -> false }

        assertEquals(0.0, phone.offset)
    }

    @Test
    fun `the rest of the list is not looked at once it is enough`() {
        val phone = CardListPhone(ListLayout.Origins, 14)
        var pages = 0
        ListScroller(phone, reader, ListLayout.Origins).forEachPage { _, _ -> ++pages < 2 }

        assertEquals(2, pages)
        assertTrue(phone.offset < 500)
    }

    // -- items --------------------------------------------------------------------------------------

    private fun items(phone: ItemListPhone) = ItemScroller(phone, itemReader).items().map { it.key to it.count }

    @TestFactory
    fun `all items are read even if a swipe is ignored`() = mapOf(
        "as it should" to ItemListPhone(BAG),
        "some short ones" to ItemListPhone(BAG, 0.0, 1.4, 0.0, 0.6),
        "three ignored" to ItemListPhone(BAG, 1.4, 0.0, 0.0, 0.0, 1.0),
        "a short list" to ItemListPhone(BAG.take(3)),
        "not at the top" to ItemListPhone(BAG, 0.0, 0.0, 1.0, offset = 500),
        "no scroll bar" to ItemListPhone(BAG, 0.0, 1.4, hasBar = false),
        "a scroll bar that ends higher" to ItemListPhone(BAG, 1.4, 0.0, short = 25),
        "that and no more swipes" to ItemListPhone(BAG, 1.4, *DoubleArray(50), short = 25),
        "no scroll bar and whole rows" to ItemListPhone(BAG, hasBar = false),
    ).map { (name, phone) ->
        dynamicTest(name) { assertEquals(if (name == "a short list") BAG.take(3) else BAG, items(phone)) }
    }

    @Test
    fun `a page without a scroll bar is the whole list`() {
        val phone = ItemListPhone(BAG.take(6), hasBar = false)
        assertEquals(BAG.take(6), items(phone))
        assertTrue(phone.moves.size < 6)
        // Nobody knows whether this one goes on
        assertFailsWith<ScanException> { items(ItemListPhone(BAG, 2.0, *DoubleArray(50), hasBar = false)) }
    }

    @Test
    fun `the scroll bar helps if the game takes no swipes any more`() {
        for (offset in listOf(0, 500)) {
            val stuck = ItemListPhone(BAG, 1.0, *DoubleArray(90), offset = offset)
            assertEquals(BAG, items(stuck))
            assertTrue(stuck.dragged > 0)
        }
        val usual = ItemListPhone(BAG)
        items(usual)
        assertEquals(0, usual.dragged)
    }

    @Test
    fun `it goes back if it came too far`() {
        assertEquals(BAG, items(ItemListPhone(BAG, 4.0)))
        assertEquals(BAG, items(ItemListPhone(BAG, 1.0, 4.0, 1.0, 3.9)))
        // The bar goes back too
        assertEquals(BAG, items(ItemListPhone(BAG, 4.0, *DoubleArray(90))))
    }

    @Test
    fun `nothing is skipped silently`() {
        assertFailsWith<ScanException> { items(ItemListPhone(BAG + BAG, *DoubleArray(90) { 4.0 })) }
        assertFailsWith<ScanException> { items(ItemListPhone(BAG, 1.0, *DoubleArray(20), worksBar = false)) }
        assertFailsWith<ScanException> { items(ItemListPhone(emptyList())) }
    }

    private companion object {
        /** Whether all other pictures are told apart from these is tested with real screens. That takes longer. */
        val itemReader by lazy {
            ItemListReader(
                BAG.associate { (key, _) ->
                    key to ItemListPhone.item(key)
                },
                ItemListPhone.LABEL,
                ItemListPhone.DIGITS.mapKeys { "${it.key}" },
            )
        }
        val BAG = listOf(
            "sq_fragment" to 18, "mana_prism" to 1316, "silver_apple" to 46, "golden_apple" to 165,
            "skill_red_archer" to 2,
            "skill_red_caster" to 7, "bone" to 33, "proof" to 43, "dust" to 116, "grail" to 27, "lore" to 80,
            "medal" to 9,
            "heart" to 5, "teapot" to 6, "teapot" to 30,
        )
    }
}
