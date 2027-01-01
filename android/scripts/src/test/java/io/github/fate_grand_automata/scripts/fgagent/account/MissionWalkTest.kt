package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.TouchWords
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/** On drawn screens, and with real ones that are not in git */
class MissionWalkTest {
    /**
     * `missions.tsv`: the open tab, both numbers, whether there are rewards, where 받기 or 닫기 is,
     * for how much quartz the shop asks, where it offers that, and whether the game asks for a tap after a special reward
     */
    @TestFactory
    fun `real screens`() = AccountSamples.each("missions") { columns ->
        val picture = AccountSamples.picture(columns[0])
        val counts = READER.counts(picture)
        fun text(point: Point?) = point?.let { "${it.x},${it.y}" } ?: "-"

        assertEquals(columns[1], MissionReader.tab(picture)?.name ?: "-")
        assertEquals(columns[2], counts?.let { "${it.first} ${it.second}" } ?: "-")
        assertEquals(columns[3], if (READER.hasRewards(picture)) "yes" else "no")
        assertEquals(columns[4], text(MENUS.find(picture, MenuWord.Receive, MissionWalk.BUTTON_ROWS)))
        assertEquals(columns[5], READER.amount(picture)?.toString() ?: "-")
        assertEquals(columns[6], text(MENUS.find(picture, MenuWord.FragmentOffer, MissionWalk.OFFER_ROWS)))
        assertEquals(columns[7], if (WORDS.areOn(picture.screen)) "yes" else "no")
    }

    /**
     * @param rewards how often there is something to take on each tab. Each time gives three fragments
     * @param deaf how many taps on the button for rewards get lost
     * @param isFull the game says that it has no space, and gives nothing
     * @param slips how many taps on the plus of the shop get lost
     * @param gap for how many looks the missions are in view again between the question and the result
     * @param special how many of the rewards come on a screen of their own, each time
     * @param slow for how many looks such a screen shows the reward before it asks for a tap
     */
    private class MissionPhone(
        width: Int,
        val rewards: MutableMap<MissionReader.Tab, Int> = mutableMapOf(),
        private var deaf: Int = 0,
        private val isFull: Boolean = false,
        private val hasMissions: Boolean = true,
        var quartz: Int = 0,
        var fragments: Int = 118,
        private var slips: Int = 0,
        private val gap: Int = 0,
        private val special: Int = 0,
        private val slow: Int = 0,
    ) : MenuScreen {
        override val stage = MenuStage(width)

        /** The middle of the button, from the left end of the screen. Nobody has seen that of 2400 */
        private val notepad = when (width) {
            1920 -> Point(802, 1004)
            2340 -> Point(929, 942)
            else -> Point(946, 928)
        }
        var at = "terminal"
        private var tab = MissionReader.Tab.Limited
        private var amount = 1
        var asked = 0
        private var looksToResult = 0
        private var specialLeft = 0
        private var looksToWords = 0

        override fun look() = Drawing(intArrayOf(60, 30, 10), stage).run {
            if (at == "terminal") {
                paste(SAMPLES.getValue("title_terminal"), MenuMark.TitleTerminal.at!!)
                if (hasMissions) {
                    SAMPLES.getValue("missions_button").let {
                        paste(
                            it,
                            notepad.x - it.width / 2,
                            notepad.y - it.height / 2,
                        )
                    }
                }
            }
            val isBetween = at == "result" && looksToResult-- > 0
            if (at == "missions" || isBetween) {
                on(Side.Right) {
                    for (each in MissionReader.Tab.entries) {
                        if (each == tab) {
                            fill(each.x..each.x + 170, 195..235, 243, 134, 62)
                        } else {
                            fill(each.x..each.x + 170, 195..235, 208)
                        }
                    }
                    if (tab != MissionReader.Tab.Daily) {
                        if (hasRewards()) {
                            fill(
                                1665..1885,
                                300..340,
                                162,
                                216,
                                13,
                            )
                        } else {
                            fill(1665..1885, 300..340, 81, 108, 7)
                        }
                    }
                }
                on(Side.Middle) {
                    number(quartz, Point(915, 65), 1.2)
                    number(fragments, Point(1202, 65), 1.2)
                }
            }
            if (at == "shop") paste(SAMPLES.getValue("fragment_offer"), OFFER)
            if (at == "window") {
                on(Side.Middle) {
                    number(7 * amount, Point(1323, 603), .88)
                    number(amount, Point(1323, 721), .88)
                }
            }
            if (at == "exchanged") paste(SAMPLES.getValue("notice_close"), Point(960 - 100, 842 - 40))
            if (at == "special" && looksToWords-- <= 0) {
                on(Side.Middle) { paste(TOUCH, 960 - 74, 948, size = 1.5) }
            }
            if (at == "ask") paste(SAMPLES.getValue("receive"), Point(RECEIVE.x - 60, RECEIVE.y - 33))
            if (at == "result" &&
                !isBetween
            ) {
                paste(SAMPLES.getValue("notice_close"), Point(CLOSE.x - 100, CLOSE.y - 40))
            }

            toPicture()
        }

        private fun hasRewards() = (rewards[tab] ?: 0) > 0

        override fun tap(x: Int, y: Int) {
            fun isOn(point: Point) = abs(stage.x(point) - x) < 60 && abs(point.y - y) < 30
            val tabs = MissionReader.Tab.entries.associateBy { Point(it.x + 80, 214, Side.Right) }
            when {
                at == "terminal" && hasMissions && abs(notepad.x - x) < 60 && abs(notepad.y - y) < 30 -> at = "missions"

                at == "missions" && isOn(Point(137, 63, Side.Left)) -> at = "terminal"

                at == "missions" && isOn(Point(1790, 205, Side.Right)) -> {
                    check(tab == MissionReader.Tab.Weekly)
                    at = "shop"
                }

                at == "shop" && isOn(Point(137, 63, Side.Left)) -> at = "missions"

                at == "shop" && isOn(Point(1300, 297, Side.Right)) -> {
                    amount = 1
                    at = "window"
                }

                at == "window" && isOn(Point(1370, 493)) -> if (slips-- <= 0) amount++

                at == "window" && isOn(Point(550, 493)) -> amount--

                at == "window" && isOn(Point(1218, 895)) -> {
                    quartz += amount
                    fragments -= 7 * amount
                    at = "exchanged"
                }

                at == "exchanged" && isOn(Point(960, 842)) -> at = "shop"

                at == "missions" && isOn(Point(1777, 318, Side.Right)) ->
                    if (deaf-- <= 0 && hasRewards()) at = "ask"

                at == "missions" -> tab = tabs.entries.first { isOn(it.key) }.value

                at == "ask" && isOn(RECEIVE) -> {
                    asked++
                    if (!isFull) {
                        rewards[tab] = rewards.getValue(tab) - 1
                        fragments += 3
                    }
                    specialLeft = special
                    looksToWords = slow
                    at = if (special > 0) "special" else "result"
                    looksToResult = gap
                }

                // Before that, a tap does nothing
                at == "special" -> if (looksToWords < 0) {
                    looksToWords = slow
                    if (--specialLeft == 0) at = "result"
                }

                at == "result" && isOn(CLOSE) -> at = "missions"

                // For example the present box, or the shop for fragments
                else -> error("A tap on nothing at $x, $y of $at")
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing to swipe")

        override fun wait(duration: Duration) = Unit

        private companion object {
            val RECEIVE = Point(1257, 905)
            val CLOSE = Point(960, 828)
            val OFFER = Point(1100, 272, Side.Right)
        }
    }

    private fun MissionPhone.receive() = visit()?.rewards

    private fun MissionPhone.visit(quartz: Int = 0) = MissionWalk(this, MENUS, READER, WORDS).visit(quartz = quartz)

    private fun rewards() = mutableMapOf(MissionReader.Tab.Weekly to 1, MissionReader.Tab.Extra to 2)

    @Test
    fun `all that is done is taken in any shape of the screen`() {
        for (width in listOf(1920, 2340, 2400)) {
            val phone = MissionPhone(width, rewards())

            assertEquals(MissionRewards(times = 3, quartz = 0, fragments = 9), phone.receive(), "$width")
            assertEquals(setOf(0), phone.rewards.values.toSet())
            assertEquals("terminal", phone.at)
        }
    }

    @Test
    fun `nothing is asked for if no mission is done`() {
        val phone = MissionPhone(1920)

        assertEquals(MissionRewards(), phone.receive())
        assertEquals(0, phone.asked)
        assertEquals("terminal", phone.at)
    }

    @Test
    fun `a tap that got lost is made again`() {
        val phone = MissionPhone(1920, rewards(), deaf = 1)

        assertEquals(9, phone.receive()?.fragments)
    }

    /** On the emulator, this gap was taken for the end, and the result stood before the next tab. */
    @Test
    fun `the missions in view before the result are not the end`() {
        for (gap in listOf(1, 3, 8)) {
            val phone = MissionPhone(2340, rewards(), gap = gap)

            assertEquals(MissionRewards(times = 3, quartz = 0, fragments = 9), phone.receive(), "$gap")
            assertEquals("terminal", phone.at)
        }
    }

    /** The game showed a Holy Grail on a screen of its own, and the run ended there. */
    @Test
    fun `special rewards are tapped away`() {
        for (width in listOf(1920, 2340, 2400)) {
            // Together they take longer than one may
            for ((special, slow) in listOf(1 to 0, 2 to 5, 4 to 25)) {
                val phone = MissionPhone(width, rewards(), special = special, slow = slow)

                assertEquals(MissionRewards(times = 3, quartz = 0, fragments = 9), phone.receive(), "$width $special")
                assertEquals("terminal", phone.at)
            }
        }
    }

    @Test
    fun `a screen that stays in spite of the taps ends the run`() {
        val phone = MissionPhone(1920, rewards(), special = Int.MAX_VALUE)

        assertFailsWith<ScreenLostException> { phone.receive() }
    }

    @Test
    fun `it goes on if the account has no space for the rewards`() {
        val phone = MissionPhone(1920, rewards(), isFull = true)

        assertEquals(0, phone.receive()?.fragments)
        assertEquals("terminal", phone.at)
    }

    /** A run can be started from there. */
    @Test
    fun `the missions are left for the Terminal`() {
        for (width in listOf(1920, 2340, 2400)) {
            val phone = MissionPhone(width).apply { at = "missions" }

            assertTrue(TerminalWalk(phone, MENUS).leave())
            assertEquals("terminal", phone.at)
        }
    }

    @Test
    fun `an account without missions stays on the Terminal`() {
        val phone = MissionPhone(1920, hasMissions = false)

        assertNull(phone.receive())
        assertEquals("terminal", phone.at)
    }

    @Test
    fun `fragments are exchanged for what is missing`() {
        for (width in listOf(1920, 2340, 2400)) {
            val phone = MissionPhone(width, rewards(), quartz = 26, slips = 1)

            assertEquals(MissionVisit(MissionRewards(3, 0, 9), exchanged = 4), phone.visit(quartz = 30), "$width")
            assertEquals(30 to 118 + 9 - 28, phone.quartz to phone.fragments)
            assertEquals("terminal", phone.at)
        }
    }

    /** The rewards may be just what was missing. */
    @Test
    fun `the new fragments count too`() {
        val phone = MissionPhone(1920, rewards(), quartz = 28, fragments = 5)

        assertEquals(2, phone.visit(quartz = 30)?.exchanged)
        assertEquals(30 to 0, phone.quartz to phone.fragments)
    }

    @Test
    fun `nothing is exchanged if there is enough quartz or too few fragments`() {
        for ((quartz, fragments) in listOf(30 to 118, 63 to 118, 13 to 118, 29 to 6)) {
            val phone = MissionPhone(1920, quartz = quartz, fragments = fragments)

            assertEquals(0, phone.visit(quartz = 30)?.exchanged)
            assertEquals(quartz to fragments, phone.quartz to phone.fragments)
            assertEquals("terminal", phone.at)
        }
    }

    private companion object {
        val SAMPLES by lazy { AccountSamples.pictures("account") }
        val MENUS by lazy { MenuFinder(SAMPLES) }
        val READER by lazy { MissionReader(AccountSamples.readers.items) }
        val TOUCH by lazy { BattleSamples.asset("Kr/touch_screen.png") }
        val WORDS by lazy { TouchWords(TOUCH) }
    }
}
