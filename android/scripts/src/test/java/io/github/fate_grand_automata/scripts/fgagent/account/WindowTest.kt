package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/**
 * Windows that come up while the account is read, and lists whose cards have another size. Same cases as in
 * `tests/test_account_scan.py` of FGAgent.
 */
class WindowTest {
    private val menus = AccountSamples.readers.menus

    /** The middle of an X, and how large it is */
    private data class Cross(val x: Int, val y: Int, val size: Double, val mark: MenuMark = MenuMark.CloseHelp)

    private fun Drawing.paste(cross: Cross) {
        val sample = PICTURES.getValue(cross.mark.file)
        paste(
            sample,
            (cross.x - sample.width * cross.size / 2).toInt(),
            (cross.y - sample.height * cross.size / 2).toInt(),
            cross.size,
        )
    }

    private fun drawing(): Drawing {
        val random = Random(1)
        val drawing = Drawing(intArrayOf(120, 90, 40))
        repeat(400) {
            val (x, y) = random.nextInt(1800) to random.nextInt(1000)
            drawing.fill(x..x + random.nextInt(8, 100), y..y + random.nextInt(8, 70), 40 + random.nextInt(80))
        }

        return drawing
    }

    @TestFactory
    fun `the X of a window is found anywhere`() = listOf(
        Cross(1698, 43, 0.88),
        Cross(1800, 49, 1.0),
        Cross(1500, 300, 1.25),
        Cross(1100, 520, 0.7),
        Cross(1647, 227, 1.4),
    ).flatMap { listOf(it, it.copy(mark = MenuMark.CloseNews)) }.map { cross ->
        dynamicTest("$cross") {
            assertNull(menus.findClose(drawing().toPicture(), withButton = true))
            val (x, y) = assertNotNull(
                menus.findClose(
                    drawing().apply {
                        paste(cross)
                    }.toPicture(),
                    withButton = false,
                ),
            )
            assertTrue(abs(x - cross.x) <= 4 && abs(y - cross.y) <= 4, "$x, $y")
        }
    }

    @TestFactory
    fun `the button for the next page is found at any size`() = listOf(
        Triple(1539, 794, 0.82),
        Triple(1748, 968, 1.0),
        Triple(1700, 900, 0.92),
    ).map { (x, y, size) ->
        dynamicTest("$x $y $size") {
            val sample = PICTURES.getValue(MenuWord.NextPage.file)
            val drawing = drawing()
            assertNull(menus.findClose(drawing.toPicture(), withButton = false))
            drawing.paste(
                sample,
                (x - sample.width * size / 2).toInt(),
                (y - sample.height * size / 2).toInt(),
                size,
            )
            val at = assertNotNull(menus.findClose(drawing.toPicture(), withButton = false))
            assertTrue(abs(at.x - x) <= 4 && abs(at.y - y) <= 4, "$at")
        }
    }

    @Test
    fun `a button closes a window only where nothing can be lost`() {
        val button = PICTURES.getValue(MenuMark.CloseNotice.file)
        val drawing = drawing()
        // It leaves a menu
        drawing.paste(button, 40, 20)
        assertNull(menus.findClose(drawing.toPicture(), withButton = true))
        drawing.paste(button, 960 - button.width / 2, 862 - button.height / 2)
        assertNull(menus.findClose(drawing.toPicture(), withButton = false))
        val (x, y) = assertNotNull(menus.findClose(drawing.toPicture(), withButton = true))
        assertTrue(abs(x - 960) <= 1 && abs(y - 862) <= 1)
    }

    /** `closes.tsv` has where the X of real windows is. Everywhere else, nothing may look like one. */
    @TestFactory
    fun `real windows of screens of several shapes`() = AccountSamples.each("closes") { (file, x, y) ->
        val at = assertNotNull(menus.findClose(AccountSamples.picture(file), withButton = false))
        assertTrue(abs(at.x - x.toInt()) <= 4 && abs(at.y - y.toInt()) <= 4, "$at")
    }

    @TestFactory
    fun `no menu looks like a window`() = AccountSamples.each("menus") { (file, marks) ->
        val at = menus.findClose(AccountSamples.picture(file), withButton = false)
        assertEquals("help_close" in marks || "news_close" in marks, at != null, "$at")
    }

    // -- in the middle of a list ------------------------------------------------------------------

    /** Closes the window that comes up over [phone] after some swipes. Without that, nothing moves. */
    private inner class Covered(private val phone: ListPhone, private val after: Int, private val cross: Cross) :
        MenuScreen by phone {
        var taps = 0
        private val isCovered get() = phone.moves.size == after && taps == 0

        override fun look() = if (isCovered) {
            Drawing(intArrayOf(20, 20, 20)).apply {
                fill(300..cross.x - 30, cross.y + 60..1000, 225)
                paste(cross)
            }.toPicture()
        } else {
            phone.look()
        }

        override fun tap(x: Int, y: Int) {
            check(isCovered && abs(x - cross.x) < 20 && abs(y - cross.y) < 20) { "There is nothing at $x, $y" }
            taps++
        }
    }

    private class Walk(screen: MenuScreen) :
        AccountWalk(screen, AccountSamples.readers, Account(), ScanReport()) {
        val closer = ::uncover

        fun open(title: MenuMark, layout: ListLayout) = openServants(title, layout)
    }

    @TestFactory
    fun `a window that opens while a list is read is closed`() = listOf(0, 1, 3).flatMap { after ->
        listOf(Cross(1698, 43, 0.88), Cross(1500, 200, 1.2, MenuMark.CloseNews)).flatMap { cross ->
            listOf(
                dynamicTest("cards $after $cross") {
                    val phone = Covered(CardListPhone(ListLayout.Origins, 14), after, cross)
                    val rows = mutableSetOf<Int>()
                    val reader = AccountSamples.readers.lists
                    ListScroller(phone, reader, ListLayout.Origins, Walk(phone).closer).forEachPage { first, picture ->
                        rows += reader.findTiles(picture, ListLayout.Origins).map { first + it.row }
                        true
                    }
                    assertEquals((0 until 14).toSet(), rows)
                    assertEquals(1, phone.taps)
                },
                dynamicTest("items $after $cross") {
                    val bag = AccountSamples.catalog.items.keys.take(30).map { it to 7 }
                    val phone = Covered(ItemListPhone(bag), after, cross)
                    val items = ItemScroller(phone, AccountSamples.readers.items, Walk(phone).closer).items()
                    assertEquals(bag, items.map { it.key to it.count })
                    assertEquals(1, phone.taps)
                },
            )
        }
    }

    // -- the size of the cards --------------------------------------------------------------------

    /**
     * One of the screens that raise a servant, and its list
     *
     * @param size how many times the button for the size was pressed since the cards were largest
     */
    private inner class RaisePhone(
        private val title: MenuMark,
        private val layout: ListLayout,
        private var size: Int,
        private var window: Cross? = null,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private val list = CardListPhone(layout, 3, extra = { paste(title) })
        private val smallLists = listOf(MenuWord.SevenInRow, MenuWord.EightInRow).map { word ->
            Drawing(intArrayOf(120, 90, 40)).apply {
                paste(title)
                PICTURES.getValue(word.file).let { paste(it, 48 - it.width / 2, 1008 - it.height / 2) }
            }.toPicture()
        }
        private var isOpen = false
        var taps = 0

        private fun Drawing.paste(mark: MenuMark) = paste(PICTURES.getValue(mark.file), mark.at!!.x, mark.at!!.y)

        override fun look() = when {
            window != null -> Drawing(intArrayOf(20, 20, 20)).apply { paste(window!!) }.toPicture()

            !isOpen -> Drawing(intArrayOf(120, 90, 40)).apply {
                paste(title)
                val plus = PICTURES.getValue(MenuWord.NoServant.file)
                paste(plus, 296 - plus.width / 2, 610 - plus.height / 2)
            }.toPicture()

            size == 0 -> list.look()

            else -> smallLists[size - 1]
        }

        override fun tap(x: Int, y: Int) {
            check(++taps < 12)
            val cross = window
            when {
                cross != null -> if (abs(x - cross.x) < 20 && abs(y - cross.y) < 20) window = null

                !isOpen -> {
                    check(x == 295 && y == 600)
                    isOpen = true
                }

                else -> {
                    check(abs(x - 48) < 3 && abs(y - 1008) < 3) { "$x, $y" }
                    size = (size + 1) % 3
                }
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing is swiped yet")
        override fun wait(duration: Duration) = Unit
    }

    @TestFactory
    fun `the lists of the Enhance menu get their size too`() = listOf(
        MenuMark.TitleSkills to ListLayout.Skills,
        MenuMark.TitleAppends to ListLayout.Appends,
        MenuMark.TitleLevels to ListLayout.Levels,
    ).flatMap { (title, layout) ->
        (0..2).map { size ->
            dynamicTest("$title $size") {
                val phone = RaisePhone(title, layout, size)
                Walk(phone).open(title, layout)
                assertTrue(AccountSamples.readers.lists.findTiles(phone.look(), layout).isNotEmpty())
                assertEquals(1 + (3 - size) % 3, phone.taps)
            }
        }
    }

    @Test
    fun `an explanation in front of the screen is closed first`() {
        val phone = RaisePhone(MenuMark.TitleSkills, ListLayout.Skills, 1, Cross(1698, 43, 0.88))
        Walk(phone).open(MenuMark.TitleSkills, ListLayout.Skills)
        assertEquals(1 + 1 + 2, phone.taps)
    }

    @Test
    fun `a window that does not close ends it`() {
        val phone = object : MenuScreen {
            override val stage = MenuStage(Drawing.WIDTH)
            var taps = 0

            override fun look() = Drawing(intArrayOf(20, 20, 20)).apply { paste(Cross(1698, 43, 0.88)) }.toPicture()
            override fun tap(x: Int, y: Int) {
                taps++
            }

            override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing is swiped")
            override fun wait(duration: Duration) = Unit
        }
        assertFailsWith<ScreenLostException> { Walk(phone).open(MenuMark.TitleSkills, ListLayout.Skills) }
        assertEquals(15, phone.taps)
    }

    // -- sorting ----------------------------------------------------------------------------------

    /**
     * A list and its sort dialog. An explanation with two pages comes up right before one of the taps, and takes it.
     *
     * @param key what the list is sorted by
     * @param list what it looks like, by what it is sorted by. It is too short to scroll
     */
    private inner class SortPhone(
        private val beforeTap: Int? = null,
        private var key: Point = ListWalk.BY_LEVEL,
        private val list: Map<Point, MenuPicture> = emptyMap(),
        private val places: ListWalk.SortPlaces = ListWalk.ENHANCE_SORTING,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private val switch = places.switches.first()
        var isOpen = false
            private set
        private var isSmart = true
        private var pages = 0
        private var taps = 0
        var saved = key to isSmart
            private set

        override fun look() = list[saved.first]?.takeIf { !isOpen } ?: Drawing(intArrayOf(60, 60, 60)).apply {
            when {
                pages == 2 -> paste(PICTURES.getValue(MenuWord.NextPage.file), 1539 - 66, 794 - 28, 0.82)

                pages == 1 -> paste(CROSS)

                else -> {
                    val mark = if (isOpen) MenuMark.SortDialog else MenuMark.TitleSkills
                    paste(PICTURES.getValue(mark.file), mark.at!!.x, mark.at!!.y)
                    if (isOpen) {
                        fill(key.x - 120..key.x + 120, key.y - 40..key.y + 40, 240)
                        val (x, y) = switch
                        if (isSmart) fill(x - 42..x + 42, y - 30..y + 30, 20, 160, 250)
                    }
                }
            }
        }.toPicture()

        override fun tap(x: Int, y: Int) {
            fun isNear(point: Point) = abs(x - point.x) < 30 && abs(y - point.y) < 30
            when {
                pages > 0 -> if (isNear(if (pages == 2) Point(1539, 794) else Point(CROSS.x, CROSS.y))) pages--

                ++taps == beforeTap -> pages = 2

                !isOpen -> {
                    check(isNear(ListWalk.SORT))
                    isOpen = true
                    key = saved.first
                    isSmart = saved.second
                }

                isNear(ListWalk.SORT_OK) -> {
                    isOpen = false
                    saved = key to isSmart
                }

                isNear(switch) -> isSmart = !isSmart

                else -> key = places.keys.first { isNear(it) }
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = check(!isOpen && list.isNotEmpty())
        override fun wait(duration: Duration) = Unit
    }

    @TestFactory
    fun `the list is sorted whenever a window comes up`() = listOf(
        "servants" to ListWalk.ENHANCE_SORTING,
        "Craft Essences" to ListWalk.CRAFT_ESSENCE_SORTING,
    ).flatMap { (name, places) ->
        val (byLevel, other) = places.keys.first() to places.keys[places.keys.size - 2]

        (0..5).map { beforeTap ->
            dynamicTest("$name $beforeTap") {
                val phone = SortPhone(beforeTap, byLevel, places = places)
                val before = Walk(phone).sort(MenuMark.TitleSkills, ListWalk.Sorting(other), places)
                assertEquals(ListWalk.Sorting(byLevel, setOf(places.switches.first())), before)
                assertEquals(other to false, phone.saved)
                assertTrue(!phone.isOpen)
            }
        }
    }

    /** A real page of the list of servants, as if it was all of the list */
    private fun wholeList(file: String) = Drawing(intArrayOf(0, 0, 0)).apply {
        val page = AccountSamples.picture(file).screen
        paste(page, 0, 0, Drawing.HEIGHT / page.height.toDouble())
        fill(ListLayout.Skills.barX, ListLayout.Skills.barY, 230)
    }.toPicture()

    /** Sorted by date, the cards show dates where the levels are. A scan that was stopped may leave the list like that. */
    @Test
    fun `a list that is sorted by date is read by level`() {
        val lists = mapOf(
            ListWalk.BY_LEVEL to wholeList("lists-08.png"),
            ListWalk.BY_DATE to wholeList("lists-09.png"),
        )
        val dated = AccountSamples.readers.lists.read(lists.getValue(ListWalk.BY_DATE), ListLayout.Skills)
        assertTrue(dated.size == 10 && dated.all { it.card != null && it.level == null })

        val phone = SortPhone(key = ListWalk.BY_DATE, list = lists)
        val cards = Walk(phone).all(MenuMark.TitleSkills, ListLayout.Skills)
        assertEquals(List(5) { 1 }, cards.values.map { it.level })
        assertEquals(ListWalk.BY_DATE to true, phone.saved)
        assertTrue(!phone.isOpen)
    }

    // -- where it starts --------------------------------------------------------------------------

    @Test
    fun `a map of the story leads to the menus too`() {
        // The quests of a place, the map, the Terminal, its menu, and the Enhance menu
        val ways = listOf(MenuMark.CloseList, MenuMark.ToTerminal, MenuMark.TitleTerminal, MenuMark.CloseMenu)
        val phone = object : MenuScreen {
            override val stage = MenuStage(Drawing.WIDTH)
            val taps = mutableListOf<Pair<Int, Int>>()

            override fun look() = drawing().apply {
                val mark = ways.getOrElse(taps.size) { MenuMark.TitleEnhance }
                paste(PICTURES.getValue(mark.file), mark.at!!.x, mark.at!!.y)
            }.toPicture()

            override fun tap(x: Int, y: Int) {
                taps += x to y
            }

            override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing is swiped")
            override fun wait(duration: Duration) = Unit
        }
        object : MenuWalk(phone, AccountSamples.readers.menus) {
            fun open() = toMenu(MenuMark.TitleEnhance, ENHANCE)
        }.open()
        assertEquals(listOf(137 to 63, 137 to 63, 1845 to 975, 708 to 890), phone.taps)
    }

    private companion object {
        val CROSS = Cross(1698, 43, 0.88)
        val PICTURES: Map<String, Pixels> by lazy { AccountSamples.pictures("account") }
    }
}
