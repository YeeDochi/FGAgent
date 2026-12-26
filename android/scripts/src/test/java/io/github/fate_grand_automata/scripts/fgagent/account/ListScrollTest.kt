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
