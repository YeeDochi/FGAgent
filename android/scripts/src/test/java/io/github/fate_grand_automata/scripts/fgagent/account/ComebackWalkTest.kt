package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.time.Duration

/** The ways that the app takes after a lost battle, on drawn screens and with real ones from FGAgent (`port_account comeback`) */
class ComebackWalkTest {
    private val reader by lazy { DailyQuestReader(AccountSamples.pictures("daily")) }

    @TestFactory
    fun `daily quests as FGAgent reads them`() = AccountSamples.each("daily") { (file, quests) ->
        val seen = reader.read(AccountSamples.picture(file))
        val expected = quests.split(" | ").map { it.split(' ') }

        assertEquals(expected.map { it.take(2) }, seen.map { listOf(it.kind.name.lowercase(), "${it.level}") })
        for ((quest, line) in seen.zip(expected)) {
            assert(abs(quest.y - line[2].toInt()) <= 2) {
                "$quest instead of $line"
            }
        }
    }

    @TestFactory
    fun `lists of servants to raise as FGAgent reads them`() = AccountSamples.each("levels") { (file, isEmpty, tiles) ->
        val picture = AccountSamples.picture(file)
        val seen = AccountSamples.readers.lists.read(picture, ListLayout.Levels)

        assertEquals(isEmpty == "empty", AccountSamples.readers.menus.isAt(picture, MenuWord.NoServant, 296, 610))
        assertEquals(tiles.replace(" | ", "\n"), seen.joinToString("\n", transform = AccountSamples::text))
    }

    // -- the daily quests -------------------------------------------------------------------------

    /** The menus from the Terminal to the daily quests, and the list of those with [quests] */
    private class DailyPhone(private val quests: List<Pair<Kind, Int>>, var at: String = "terminal") : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private var offset = 0
        var opened: Pair<Kind, Int>? = null

        override fun look(): MenuPicture {
            val drawing = Drawing(intArrayOf(120, 90, 40))
            when (at) {
                "terminal" -> drawing.paste(MenuMark.TitleTerminal, MenuMark.EntryGate)
                "gate" -> drawing.paste(MenuMark.TitleGate, MenuMark.EntryDaily)
                "daily" -> drawing.banners()
            }

            return drawing.toPicture()
        }

        private fun Drawing.paste(title: MenuMark, entry: MenuMark) {
            paste(title)
            paste(PICTURES.getValue(entry.file), 1150, ENTRY_Y)
        }

        private fun Drawing.paste(title: MenuMark) = paste(PICTURES.getValue(title.file), title.at!!.x, title.at!!.y)

        private fun Drawing.banners() {
            quests.forEachIndexed { i, (kind, level) ->
                val y = FIRST + PITCH * i - offset
                fill(937..1840, y..y + 98, *COLORS.getValue(kind))
                fill(937..1840, y + 99..y + 200, 160)
                if (y in -90..1040) paste(LEVELS.getValue("level_$level"), 1728, y + 40)
            }
            fill(0 until Drawing.WIDTH, 0..110, 120, 90, 40)
            paste(MenuMark.TitleDaily)
        }

        override fun tap(x: Int, y: Int) {
            when {
                y == 150 -> offset = 0

                at == "terminal" -> {
                    check(y in ENTRY_Y..ENTRY_Y + 150)
                    at = "gate"
                }

                at == "gate" -> {
                    check(y in ENTRY_Y..ENTRY_Y + 150)
                    at = "daily"
                }

                else -> {
                    opened = quests[(y + offset - FIRST) / PITCH]
                    at = "support"
                }
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            offset = (offset + fromY - toY).coerceIn(0, maxOf(FIRST + PITCH * quests.size - 1000, 0))
        }

        override fun wait(duration: Duration) = Unit

        private companion object {
            const val ENTRY_Y = 400
            const val FIRST = 173
            const val PITCH = 281
            val COLORS = mapOf(
                Kind.Embers to intArrayOf(30, 30, 170),
                Kind.Training to intArrayOf(30, 170, 110),
                Kind.Qp to intArrayOf(20, 150, 200),
            )
            val PICTURES: Map<String, Pixels> by lazy { AccountSamples.pictures("account") }
            val LEVELS: Map<String, Pixels> by lazy { AccountSamples.pictures("daily") }
        }
    }

    private fun DailyPhone.open(kind: Kind, level: Int) = DailyWalk(this, AccountSamples.readers.menus, reader) {
        at ==
            "support"
    }
        .open(kind, level)

    private val today = DailyQuest.LEVELS.map { Kind.Embers to it } +
        listOf(10, 25, 40).map { Kind.Training to it } + listOf(5, 10, 25, 40).map { Kind.Qp to it }

    @Test
    fun `the quest is found from the Terminal`() {
        for (wanted in listOf(Kind.Embers to 25, Kind.Embers to 80, Kind.Qp to 40)) {
            val phone = DailyPhone(today)

            assertEquals(wanted.second, phone.open(wanted.first, wanted.second)?.level)
            assertEquals(wanted, phone.opened)
        }
    }

    @Test
    fun `the hardest one below is taken if there is none of this level`() {
        val phone = DailyPhone(today, at = "daily")

        assertEquals(40, phone.open(Kind.Qp, 80)?.level)
        assertEquals(Kind.Qp to 40, phone.opened)
    }

    @Test
    fun `nothing is opened if there is none of this kind`() {
        val phone = DailyPhone(today.filter { it.first != Kind.Qp }, at = "daily")

        assertNull(phone.open(Kind.Qp, 80))
        assertNull(phone.opened)
    }

    // -- raising ----------------------------------------------------------------------------------

    /** The Enhance menu, and then real pictures: the empty screen, the top of the list, and somebody who was chosen there */
    private class RaisePhone(private val takesTaps: Boolean = true) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        var at = "menu"
            private set
        val cards = mutableListOf<Point>()
        val buttons = mutableListOf<Point>()
        val readers = AccountSamples.readers
        private val screens = listOf("empty", "list", "servant").withIndex()
            .associate { (i, name) -> name to AccountSamples.picture("levels-0$i.png") }

        override fun look() = screens[at] ?: MENU

        override fun tap(x: Int, y: Int) {
            when (at) {
                "menu" -> at = "empty"

                "empty" -> at = "list"

                "list" -> {
                    cards += Point(x, y)
                    if (takesTaps) at = "servant"
                }

                else -> buttons += Point(x, y)
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = Unit
        override fun wait(duration: Duration) = Unit

        private companion object {
            val MENU = Drawing(intArrayOf(120, 90, 40)).run {
                val pictures = AccountSamples.pictures("account")
                val title = MenuMark.TitleEnhance
                paste(pictures.getValue(title.file), title.at!!.x, title.at!!.y)
                paste(pictures.getValue(MenuMark.EntryLevels.file), 1150, 300)

                toPicture()
            }
        }
    }

    private fun RaisePhone.raise(servant: Int, level: Int) = RaiseWalk(this, readers).raise(servant, level)

    @Test
    fun `a servant is chosen and gets the embers of the game`() {
        val phone = RaisePhone()
        phone.raise(47, 15)

        // The first card of the second row
        val (x, y) = phone.cards.single()
        assert(x in 113..360 && y in 580..850) { "$x, $y" }
        // The recommended embers, OK, Enhance, OK
        assertEquals(listOf(Point(1633, 255), Point(1260, 947), Point(1709, 1007), Point(1265, 881)), phone.buttons)
    }

    @Test
    fun `nothing is enhanced if the servant is not there`() {
        for ((servant, level) in listOf(47 to 16, 200 to 1)) {
            val phone = RaisePhone()

            assertFailsWith<ScreenLostException> { phone.raise(servant, level) }
            assertEquals(emptyList(), phone.cards + phone.buttons)
        }
    }

    @Test
    fun `nothing is enhanced if the list stays open`() {
        val phone = RaisePhone(takesTaps = false)

        assertFailsWith<ScreenLostException> { phone.raise(47, 15) }
        assertEquals(emptyList(), phone.buttons)
    }

    // -- leaving the battle -----------------------------------------------------------------------

    /**
     * The screen of a defeat and what follows. It fails the test if OK is tapped in a dialog that isn't about withdrawing.
     *
     * @param sticks how many taps on the button do nothing
     * @param loads how many looks the black screen takes that follows
     */
    private class DefeatPhone(var at: String = "defeat", private var sticks: Int = 0, private var loads: Int = 0) :
        MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        val done = mutableListOf<String>()

        override fun look(): MenuPicture {
            if (at == "message" && loads-- > 0) return Drawing(intArrayOf(2, 2, 2)).toPicture()
            val drawing = Drawing(intArrayOf(40, 30, 30))
            if (at in listOf("defeat", "question", "revive")) drawing.paste(BUTTON, LEFT, TOP, 1.5)
            val picture = drawing.toPicture()

            return if (at == "defeat" || at !in listOf("question", "revive")) picture else picture.dark()
        }

        private fun MenuPicture.dark() = MenuPicture(
            Pixels(
                screen.width,
                screen.height,
                ByteArray(screen.width * screen.height * 3) { i ->
                    (screen[i / 3 % screen.width, i / 3 / screen.width, i % 3] * 0.4).toInt().toByte()
                },
            ),
        )

        override fun tap(x: Int, y: Int) {
            fun isAt(left: Int, top: Int) = abs(x - left) < 60 && abs(y - top) < 40
            when (at) {
                "defeat" -> {
                    check(isAt(LEFT + BUTTON.width * 3 / 4, TOP + BUTTON.height * 3 / 4)) { "$x, $y" }
                    if (sticks-- <= 0) at = "question"
                }

                "question" -> {
                    check(isAt(1324, 540))
                    done += "withdraw"
                    at = "message"
                }

                "message" -> {
                    check(loads <= 0) { "Nothing is there yet" }
                    check(isAt(952, 855))
                    at = "menu"
                }

                else -> error("Tapped on $at")
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing scrolls here")
        override fun wait(duration: Duration) = Unit
        fun leave() = WithdrawWalk(this, BUTTON) { at == "menu" }.leave()

        companion object {
            val BUTTON = BattleSamples.asset("Kr/withdraw.png")
            const val LEFT = 500
            const val TOP = 480
        }
    }

    @Test
    fun `the battle is left`() {
        for (sticks in listOf(0, 1, 2)) {
            val phone = DefeatPhone(sticks = sticks).apply { leave() }

            assertEquals("menu", phone.at)
            assertEquals(listOf("withdraw"), phone.done)
        }
    }

    @Test
    fun `nothing is tapped while the game is loading`() {
        val phone = DefeatPhone(loads = 8).apply { leave() }

        assertEquals("menu", phone.at)
    }

    @Test
    fun `a dialog that was open before is not answered`() {
        val phone = DefeatPhone(at = "revive")

        assertFailsWith<ScreenLostException> { phone.leave() }
        assertEquals("revive", phone.at)
    }

    @Test
    fun `OK is not tapped if the question does not come`() {
        val phone = DefeatPhone(sticks = 99)

        assertFailsWith<ScreenLostException> { phone.leave() }
        assertEquals(emptyList(), phone.done)
    }
}
