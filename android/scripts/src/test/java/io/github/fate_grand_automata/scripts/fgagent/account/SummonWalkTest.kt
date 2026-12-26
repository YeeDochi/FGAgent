package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/** The same as `tests/test_summons.py` of FGAgent, on drawn screens and with real ones (`port_account summons`) */
class SummonWalkTest {
    @TestFactory
    fun `real screens as FGAgent reads them`() = AccountSamples.each("summons") { columns ->
        val picture = AccountSamples.picture(columns[0])
        val screens = SummonKind.entries.map { READER.screen(picture, it) }
        fun text(value: Any?) = value?.toString()?.lowercase() ?: "-"

        assertEquals(columns.subList(5, 7), screens.map(::text))
        if (SummonReader.Screen.Dialog !in screens) {
            assertEquals(columns.subList(1, 3), SummonKind.entries.map { text(READER.counter(picture, it)) })
        }
        if (SummonReader.Screen.Banner in screens) {
            assertEquals(columns.subList(3, 5), SummonKind.entries.map { text(READER.price(picture, it)) })
        }
        assertEquals(columns[7] != "-", READER.isPageOpen(picture))
        if (columns[7] != "-") assertEquals(columns[7], READER.pickup(picture)?.joinToString(",") ?: "?")
    }

    /** It asks for 2,000 of 24,210 points. */
    @Test
    fun `the numbers of a real dialog`() {
        val picture = AccountSamples.picture("summons-03.png")

        assertTrue(READER.says(picture, 24_210, 22_210))
        assertFalse(READER.says(picture, 24_210, 4_210))
        assertFalse(READER.says(picture, 22_210, 24_210))
    }

    /**
     * Summon screens that react to taps. Only what is looked at is drawn.
     *
     * @param banners who is picked up on each one for quartz. That of the Friend Points comes after them
     * @param offers what the dialog asks for, if it is something else than what the banner says
     * @param takes the same for what is gone in the end
     * @param fullAfter how many summons the inventory has room for
     * @param animation taps until the result
     * @param lingers how many of them the old screen stays in view
     */
    private class SummonPhone(
        var at: String = "banner",
        val banners: List<List<Int>> = PICKUPS,
        var points: Int = 44_210,
        var quartz: Int = 93,
        var isFree: Boolean = false,
        private val offers: Int? = null,
        private val takes: Int? = null,
        private val fullAfter: Int = 99,
        private val animation: Int = 15,
        private val lingers: Int = 0,
        private val hasFriendPoints: Boolean = true,
        private var deaf: Int = 0,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        var banner = banners.size
        val rolls = mutableListOf<Pair<List<Int>, Int>>()
        val taps = mutableListOf<Point>()
        private var hasBar = false
        private var tapsLeft = 0
        val isOnPoints get() = banner == banners.size
        private val cost get() = if (!isOnPoints) {
            30
        } else if (isFree) {
            0
        } else {
            2000
        }
        private val shown get() = if (at == "animation" && animation - tapsLeft < lingers) "banner" else at
        val hasMenu get() = shown in listOf("banner", "terminal") && !hasBar

        /** Drawing takes most of the time. */
        private var last: Pair<Any, MenuPicture>? = null

        override fun look(): MenuPicture {
            val key = listOf(shown, banner, points, quartz, isFree, hasBar)

            return (last?.takeIf { it.first == key } ?: (key to draw())).also { last = it }.second
        }

        private fun draw() = Drawing(intArrayOf(70, 40, 20)).apply {
            if (shown in listOf("banner", "result", "page")) {
                fill(1148..1207, 34..93, *if (isOnPoints) GREEN else DARK)
                fill(480..529, 40..94, *if (isOnPoints) DARK else RAINBOW)
                number(points, SummonKind.FriendPoints.counter, 1.33)
                number(quartz, SummonKind.SaintQuartz.counter, 1.33)
            }
            when (shown) {
                "banner" -> if (isOnPoints) {
                    paste(FRIEND_POINTS, 800, 860, 1.5)
                    number(cost, SummonKind.FriendPoints.price, if (isFree) 0.98 else 0.8)
                } else if (banners[banner].isNotEmpty()) {
                    number(30, SummonKind.SaintQuartz.price, 0.98)
                }

                "terminal" -> paste(MARKS.getValue("title_terminal"), MenuMark.TitleTerminal.at!!.x, 8)

                "dialog" -> {
                    fill(1100..1410, 840..885, 230)
                    val asks = offers ?: cost
                    val had = if (isOnPoints) points else quartz
                    if (asks > 0) {
                        for ((value, y) in listOf(had to 450, had - asks to 499)) {
                            number(value, Point(1160, y), 0.78)
                            fill(1180..1217, y - 14..y + 13, 230)
                        }
                    }
                }

                "page" -> {
                    fill(810..869, 845..871, 214)
                    fill(1050..1109, 845..871, 214)
                    val who = banners.getOrElse(banner) { emptyList() }
                    who.forEachIndexed { i, servant ->
                        "$servant".reversed().forEachIndexed { place, digit ->
                            val x = 960 + (i - (who.size - 1) / 2.0) * 256 + 82.5 - place * 16.5
                            paste(CARD_DIGITS.getValue("$digit"), Math.round(x).toInt() - 8, 347)
                        }
                    }
                }
            }
            if (hasBar) {
                val place = MenuMark.CloseMenu.at!!
                paste(MARKS.getValue("menu_close"), place.x, place.y)
            }
        }.toPicture()

        override fun tap(x: Int, y: Int) {
            taps += Point(x, y)
            fun isAt(left: Int, top: Int) = abs(x - left) < 8 && abs(y - top) < 8
            when {
                hasBar -> {
                    hasBar = false
                    at = if (isAt(966, 890)) {
                        "banner"
                    } else if (isAt(204, 890)) {
                        "terminal"
                    } else {
                        "lost"
                    }
                    banner = 0
                }

                hasMenu && isAt(1845, 975) -> if (deaf-- <= 0) hasBar = true

                at == "banner" -> when {
                    isAt(469, 979) -> turn(-1)

                    isAt(1451, 979) -> turn(1)

                    isAt(150, 1043) && !isOnPoints && banners[banner].isNotEmpty() -> at = "page"

                    if (isOnPoints) isAt(960, 780) else isAt(1318, 828) ->
                        at = if (rolls.size >= fullAfter) "full" else "dialog"
                }

                at == "page" -> if (isAt(960, 857)) at = "banner"

                at == "dialog" -> if (isAt(668, 862)) {
                    at = "banner"
                } else if (isAt(1252, 862)) {
                    roll()
                }

                at == "animation" -> if (--tapsLeft <= 0) at = "result"

                at == "result" -> if (isAt(137, 63)) at = "banner"
            }
        }

        private fun turn(by: Int) {
            banner = Math.floorMod(banner + by, banners.size + if (hasFriendPoints) 1 else 0)
        }

        private fun roll() {
            val taken = takes ?: cost
            rolls += (if (isOnPoints) emptyList() else banners[banner]) to taken
            if (isOnPoints) {
                points -= taken
                isFree = false
            } else {
                quartz -= taken
            }
            at = "animation"
            tapsLeft = animation
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing scrolls here")
        override fun wait(duration: Duration) = Unit
        fun walk() = SummonWalk(this, MENUS, READER) { hasMenu }
    }

    // -- reading ----------------------------------------------------------------------------------
    @Test
    fun `numbers are read`() {
        val picture = SummonPhone(points = 1_234_560, quartz = 1307).look()
        assertEquals(listOf(1_234_560, 1307), SummonKind.entries.map { READER.counter(picture, it) })
        assertNull(READER.price(picture, SummonKind.FriendPoints))
        assertEquals(0, READER.price(SummonPhone(isFree = true).look(), SummonKind.FriendPoints))
        assertNull(READER.pickup(picture))

        for (who in listOf(listOf(316, 335), listOf(281, 176, 80), listOf(9), listOf(4, 27, 350, 1, 80))) {
            assertEquals(who, READER.pickup(SummonPhone("page", listOf(who)).apply { banner = 0 }.look()))
        }
    }

    @Test
    fun `what a dialog says`() {
        val dialog = SummonPhone("dialog").look()

        assertTrue(READER.says(dialog, 44_210, 42_210) && READER.says(dialog, 44_210))
        assertFalse(READER.says(dialog, 44_210, 24_210) || READER.says(dialog, 42_210, 44_210))
        assertFalse(READER.says(SummonPhone("dialog", isFree = true).look(), 44_210))
    }

    // -- Friend Points ----------------------------------------------------------------------------
    @Test
    fun `ten with Friend Points after the free ones`() {
        val phone = SummonPhone(isFree = true)

        assertEquals(23, phone.walk().tens())
        phone.walk().summonTens(3)
        assertEquals(listOf(0, 2000, 2000), phone.rolls.map { it.second })
        assertEquals(listOf(40_210, 93), listOf(phone.points, phone.quartz))
        assertEquals("result", phone.at)
    }

    /** As after the free summon of the day, where the game goes on with a hundred for 20,000 points */
    @Test
    fun `nothing is summoned at another price`() {
        for (phone in listOf(
            SummonPhone(offers = 20_000),
            SummonPhone(isFree = true, offers = 20_000),
            SummonPhone(offers = 0),
        )) {
            assertFailsWith<ScreenLostException> { phone.walk().summonTens(1) }
            assertEquals(emptyList(), phone.rolls)
            assertEquals("banner", phone.at)
        }
    }

    @Test
    fun `it stops if more is gone than the game said`() {
        val phone = SummonPhone(takes = 20_000)

        assertFailsWith<ScreenLostException> { phone.walk().summonTens(2) }
        assertEquals(1, phone.rolls.size)
    }

    @Test
    fun `nothing is tapped with too few points or on another screen`() {
        val poor = SummonPhone(points = 1_999)
        assertEquals(0, poor.walk().tens())
        val others = listOf("dialog", "result", "full", "animation", "page", "terminal").map { SummonPhone(it) }
        for (phone in others + poor + SummonPhone().apply { banner = 0 }) {
            assertFailsWith<ScreenLostException>(phone.at) { phone.walk().summonTens(1) }
            assertEquals(emptyList(), phone.taps, phone.at)
        }
    }

    @Test
    fun `it stops when the inventory is full`() {
        val phone = SummonPhone(fullAfter = 2)

        assertFailsWith<ScreenLostException> { phone.walk().summonTens(5) }
        assertEquals(2, phone.rolls.size)
        // OK was not tapped
        assertEquals(Point(960, 780), phone.taps.last())
    }

    @Test
    fun `an old screen that is still there is not taken for the result`() {
        val phone = SummonPhone(animation = 20, lingers = 6)

        phone.walk().summonTens(3)
        assertEquals(3, phone.rolls.size)
    }

    @Test
    fun `it stops if the result never comes`() {
        val phone = SummonPhone(animation = 10_000)

        assertFailsWith<ScreenLostException> { phone.walk().summonTens(2) }
        assertEquals(1, phone.rolls.size)
    }

    // -- ways -------------------------------------------------------------------------------------
    @Test
    fun `from the Terminal and back`() {
        for (deaf in listOf(0, 1)) {
            val phone = SummonPhone("terminal", deaf = deaf)
            phone.walk().open()
            assertTrue(phone.isOnPoints)
            assertEquals(3 + deaf, phone.taps.size)

            phone.walk().summonTens(1)
            phone.walk().leave()
            assertEquals("terminal", phone.at)
        }
    }

    @Test
    fun `nothing else is tapped if the menu does not open`() {
        val phone = SummonPhone("terminal", deaf = 99)

        assertFailsWith<ScreenLostException> { phone.walk().open() }
        assertEquals(setOf(Point(1845, 975)), phone.taps.toSet())
        assertEquals(3, phone.taps.size)
    }

    @Test
    fun `it ends without a banner for Friend Points`() {
        val phone = SummonPhone("terminal", banners = List(3) { emptyList() }, hasFriendPoints = false)

        assertFailsWith<ScreenLostException> { phone.walk().open() }
        assertEquals(emptyList(), phone.rolls)
    }

    // -- Saint Quartz -----------------------------------------------------------------------------
    @Test
    fun `the pickups are read without summoning`() {
        val phone = SummonPhone(banners = PICKUPS + listOf(emptyList()))

        assertEquals(93, phone.walk().quartz())
        assertEquals(PICKUPS + listOf(emptyList()), phone.walk().pickups())
        assertTrue(phone.isOnPoints && phone.rolls.isEmpty())
        assertEquals(93, phone.quartz)
    }

    @Test
    fun `eleven with quartz`() {
        val phone = SummonPhone(banners = PICKUPS + listOf(emptyList()))

        assertEquals(63, phone.walk().summonEleven(PICKUPS[1]))
        assertEquals(listOf(PICKUPS[1] to 30), phone.rolls)
        assertEquals(44_210, phone.points)
        phone.walk().leave()
        assertEquals("terminal", phone.at)
    }

    @Test
    fun `quartz is not spent unless everything is as expected`() {
        for ((phone, pickup) in listOf(
            SummonPhone(offers = 3) to PICKUPS[0],
            SummonPhone(offers = 0) to PICKUPS[0],
            SummonPhone(quartz = 29) to PICKUPS[0],
            SummonPhone() to PICKUPS[0].reversed(),
            SummonPhone().apply { banner = 0 } to PICKUPS[0],
            SummonPhone(fullAfter = 0) to PICKUPS[0],
        )) {
            assertFailsWith<ScreenLostException> { phone.walk().summonEleven(pickup) }
            assertEquals(emptyList(), phone.rolls)
        }
        assertFailsWith<IllegalArgumentException> { SummonPhone().walk().summonEleven(emptyList()) }
    }

    private companion object {
        val PICKUPS = listOf(listOf(316, 335), listOf(415), listOf(281, 176, 80))
        val GREEN = intArrayOf(40, 200, 160)
        val DARK = intArrayOf(25, 60, 50)
        val RAINBOW = intArrayOf(60, 120, 220)
        val MARKS by lazy { AccountSamples.pictures("account") }
        val CARD_DIGITS by lazy { AccountSamples.pictures("card_digits") }
        val FRIEND_POINTS by lazy { BattleSamples.asset("En/friend_summon.png") }

        // Without the portraits, which are not in git, so that these tests run everywhere
        val MENUS by lazy { MenuFinder(MARKS) }
        val READER by lazy {
            val items = ItemListReader(emptyMap(), MARKS.getValue("item_label"), AccountSamples.pictures("item_digits"))
            SummonReader(items, CARD_DIGITS, FRIEND_POINTS)
        }
    }
}
