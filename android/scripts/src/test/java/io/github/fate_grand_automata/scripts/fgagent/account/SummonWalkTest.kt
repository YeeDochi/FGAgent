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

/** The same as `tests/test_summons.py` of FGAgent, on drawn screens and with real ones (`compare_account summons`) */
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

        assertTrue(READER.says(picture, SummonKind.FriendPoints, 24_210, 22_210))
        assertFalse(READER.says(picture, SummonKind.FriendPoints, 24_210, 4_210))
        assertFalse(READER.says(picture, SummonKind.FriendPoints, 22_210, 24_210))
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
     * @param showsPoints whether the number of Friend Points can be read
     * @param hasHundred whether there is a button for a hundred with enough points for it, as in the real game
     */
    internal class SummonPhone(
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
        private val showsPoints: Boolean = true,
        private val hasHundred: Boolean = true,
        private var deaf: Int = 0,
        width: Int = Drawing.WIDTH,
    ) : MenuScreen {
        override val stage = MenuStage(width)

        /** So much higher the prices stand on a longer screen, and the button for the page about the pickup. Nobody has seen 2400 */
        private val up = when (width) {
            1920 -> 0
            2340 -> 6
            else -> 11
        }
        private val pageButton = Point(
            150,
            when (width) {
                1920 -> 1048
                2340 -> 1005
                else -> 990
            },
            Side.Left,
        )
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

        /** What the button that was tapped takes */
        var price = 0
        private val offersHundred get() = hasHundred && isOnPoints && !isFree && points >= 20_000
        private val shown get() = if (at == "animation" && animation - tapsLeft < lingers) "banner" else at
        val hasMenu get() = shown in listOf("banner", "terminal") && !hasBar

        /** Drawing takes most of the time. */
        private var last: Pair<Any, MenuPicture>? = null

        override fun look(): MenuPicture {
            val key = listOf(shown, banner, points, quartz, isFree, hasBar, price)

            return (last?.takeIf { it.first == key } ?: (key to draw())).also { last = it }.second
        }

        private fun draw() = Drawing(intArrayOf(70, 40, 20), stage).apply {
            if (shown == "banner" && !isOnPoints && banners[banner].isNotEmpty()) {
                val word = MARKS.getValue("summon_owned")
                paste(word, pageButton.copy(x = pageButton.x - word.width / 2, y = pageButton.y - word.height / 2))
            }
            on(Side.Middle) { drawScreen() }
        }.toPicture()

        private fun Drawing.drawScreen() {
            if (shown in listOf("banner", "result", "page")) {
                fill(1148..1207, 34..93, *if (isOnPoints) GREEN else DARK)
                fill(480..529, 40..94, *if (isOnPoints) DARK else RAINBOW)
                if (showsPoints) number(points, SummonKind.FriendPoints.counter, 1.33)
                number(quartz, SummonKind.SaintQuartz.counter, 1.33)
            }
            when (shown) {
                "banner" -> if (isOnPoints) {
                    paste(FRIEND_POINTS, 820 - 12, 865 - up - 12, 1.5)
                    if (offersHundred) paste(FRIEND_POINTS, 1180 - 12, 865 - up - 12, 1.5)
                    number(cost, Point(1090, 868 - up), if (isFree) 0.98 else 0.8)
                } else if (banners[banner].isNotEmpty()) {
                    // One for paid quartz, one, and eleven
                    for ((x, price) in listOf(538 to 1, 898 to 3, 1258 to 30)) {
                        MARKS.getValue("summon_price").let { paste(it, x - it.width / 2, 914 - up - it.height / 2) }
                        number(price, Point(x + 159, 914 - up), 0.98)
                    }
                }

                "terminal" -> paste(MARKS.getValue("title_terminal"), MenuMark.TitleTerminal.at!!.copy(y = 8))

                "dialog" -> {
                    fill(1100..1410, 840..885, 230)
                    val asks = offers ?: price
                    val had = if (isOnPoints) points else quartz
                    if (asks > 0) {
                        for ((value, y) in listOf(had to 450, had - asks to 499)) {
                            number(value, Point(1160, y), if (isOnPoints) 0.78 else 0.99)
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
                paste(MARKS.getValue("menu_close"), MenuMark.CloseMenu.at!!)
            }
        }

        override fun tap(x: Int, y: Int) {
            taps += Point(x, y)
            fun isAt(left: Int, top: Int, side: Side = Side.Middle) =
                abs(x - stage.x(Point(left, top, side))) < 8 && abs(y - top) < 8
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

                hasMenu && isAt(1845, 975, Side.Right) -> if (deaf-- <= 0) hasBar = true

                at == "banner" -> when {
                    isAt(469, 979) -> turn(-1)

                    isAt(1451, 979) -> turn(1)

                    isAt(pageButton.x, pageButton.y, Side.Left) && !isOnPoints && banners[banner].isNotEmpty() ->
                        at =
                            "page"

                    offersHundred && isAt(1320, 780) -> open(20_000)

                    if (isOnPoints) isAt(960, 780) else isAt(1318, 828) -> open(cost)
                }

                at == "page" -> if (isAt(960, 857)) at = "banner"

                at == "dialog" -> if (isAt(668, 862)) {
                    at = "banner"
                } else if (isAt(1252, 862)) {
                    roll()
                }

                at == "animation" -> if (--tapsLeft <= 0) at = "result"

                at == "result" -> if (isAt(137, 63, Side.Left)) at = "banner"
            }
        }

        private fun turn(by: Int) {
            banner = Math.floorMod(banner + by, banners.size + if (hasFriendPoints) 1 else 0)
        }

        private fun open(price: Int) {
            this.price = price
            at = if (rolls.size >= fullAfter) "full" else "dialog"
        }

        private fun roll() {
            val taken = takes ?: price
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
        val points = SummonKind.FriendPoints
        fun dialog(price: Int, phone: SummonPhone = SummonPhone("dialog")) = phone.apply { this.price = price }.look()
        val dialog = dialog(2_000)

        assertTrue(READER.says(dialog, points, 44_210, 42_210) && READER.says(dialog, points, 44_210))
        assertFalse(READER.says(dialog, points, 44_210, 24_210) || READER.says(dialog, points, 42_210, 44_210))
        assertFalse(READER.says(dialog(0), points, 44_210))
        val hundred = dialog(20_000)
        assertTrue(READER.says(hundred, points, 44_210, 24_210))
        assertFalse(READER.says(hundred, points, 44_210, 42_210))

        // Its text is smaller
        val quartz = dialog(30, SummonPhone("dialog", quartz = 56).apply { banner = 0 })
        assertTrue(READER.says(quartz, SummonKind.SaintQuartz, 56, 26))
        assertFalse(READER.says(quartz, SummonKind.SaintQuartz, 56, 25) || READER.says(quartz, points, 56, 26))
    }

    @Test
    fun `the summons are opened from themselves too`() {
        for (banner in 0..PICKUPS.size) {
            val phone = SummonPhone().apply { this.banner = banner }
            phone.walk().open()

            assertTrue(phone.isOnPoints)
            assertFalse(Point(1845, 975) in phone.taps)
        }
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

    /** Nobody may take that for "none left", because Saint Quartz comes next. */
    @Test
    fun `points that can't be read are not the same as none`() {
        val phone = SummonPhone(showsPoints = false)

        assertFailsWith<ScreenLostException> { phone.walk().tens() }
        assertFailsWith<ScreenLostException> { phone.walk().summonTens(1) }
        assertEquals(emptyList(), phone.taps)
        assertEquals(0, SummonPhone(points = 0).walk().tens())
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

    @Test
    fun `a summon counts once OK was tapped`() {
        for ((phone, times) in listOf(
            SummonPhone() to 2,
            SummonPhone(animation = 10_000) to 1,
            SummonPhone(takes = 20_000) to 1,
            SummonPhone(offers = 20_000) to 0,
            SummonPhone(fullAfter = 0) to 0,
        )) {
            var count = 0
            runCatching { phone.walk().summonTens(2) { count++ } }

            assertEquals(times, count)
            assertEquals(times, phone.rolls.size)
        }
        var elevens = 0
        val phone = SummonPhone(animation = 10_000)
        assertFailsWith<ScreenLostException> { phone.walk().summonEleven(PICKUPS[0], { elevens++ }) { true } }
        assertEquals(1, elevens)
    }

    // -- as many as possible ----------------------------------------------------------------------

    /** The first one has the free ten, and the last one takes quartz. */
    @Test
    fun `whether real banners offer a hundred`() {
        val pictures = listOf("00", "01", "17", "05").map { AccountSamples.picture("summons-$it.png") }

        assertEquals(listOf(false, true, true, false), pictures.map(READER::offersHundred))
    }

    @Test
    fun `where summons with Friend Points can go on`() {
        for (width in listOf(1920, 2340)) {
            assertTrue(SummonPhone(width = width).walk().isOnFriendPoints())
            assertTrue(SummonPhone("result", width = width).walk().isOnFriendPoints())
        }
        val others = listOf("banner", "result", "page", "dialog").map { SummonPhone(it).apply { banner = 0 } } +
            listOf("dialog", "full", "animation", "terminal").map { SummonPhone(it) } +
            SummonPhone(showsPoints = false)
        for (phone in others) {
            assertFalse(phone.walk().isOnFriendPoints(), phone.at)
            assertEquals(emptyList(), phone.taps, phone.at)
        }
    }

    // -- long screens -----------------------------------------------------------------------------

    /** Every step once on the screen of a phone. The rules are the same as above. */
    @Test
    fun `everything stands elsewhere on a long screen`() {
        for (width in listOf(2338, 2340, 2400)) {
            val page = SummonPhone("page", listOf(listOf(281, 176, 80)), width = width).apply { banner = 0 }
            assertEquals(listOf(281, 176, 80), READER.pickup(page.look()), "$width")

            val phone = SummonPhone("terminal", isFree = true, banners = PICKUPS + listOf(emptyList()), width = width)
            phone.walk().open()
            assertEquals(23, phone.walk().tens(), "$width")
            phone.walk().summonTens(2)
            phone.walk().leave()
            phone.walk().open()
            assertEquals(PICKUPS + listOf(emptyList()), phone.walk().pickups(), "$width")
            assertEquals(63, phone.walk().summonEleven(PICKUPS[1]) { true }, "$width")
            assertEquals(listOf(0, 2000, 30), phone.rolls.map { it.second })
            phone.walk().leave()
            assertEquals("terminal", phone.at)
        }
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

        assertEquals(63, phone.walk().summonEleven(PICKUPS[1]) { true })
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
            assertFailsWith<ScreenLostException> { phone.walk().summonEleven(pickup) { true } }
            assertEquals(emptyList(), phone.rolls)
        }
        assertFailsWith<IllegalArgumentException> { SummonPhone().walk().summonEleven(emptyList()) { true } }
    }

    /** The way to the banner takes long enough to switch it off meanwhile. */
    @Test
    fun `quartz is not spent if the player forbids it on the way`() {
        val phone = SummonPhone()

        assertFailsWith<ScreenLostException> { phone.walk().summonEleven(PICKUPS[0]) { phone.at != "dialog" } }
        assertEquals(emptyList(), phone.rolls)
        assertEquals("banner", phone.at)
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
            SummonReader(items, MENUS, CARD_DIGITS, FRIEND_POINTS)
        }
    }
}
