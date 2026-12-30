package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** The way to a menu, which every walk through the game begins with */
class MenuWalkTest {
    /** @param screen what is drawn after so many taps */
    private class Phone(private val screen: Drawing.(taps: Int) -> Unit) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        val taps = mutableListOf<Point>()
        private val drawn = mutableMapOf<Int, MenuPicture>()

        override fun look() = drawn.getOrPut(taps.size) {
            Drawing(intArrayOf(120, 90, 40)).apply { screen(taps.size) }.toPicture()
        }

        override fun tap(x: Int, y: Int) {
            taps += Point(x, y)
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing is swiped")
        override fun wait(duration: Duration) = Unit

        fun toFormation() = object : MenuWalk(this@Phone, MENUS) {
            fun open() = toMenu(MenuMark.TitleFormation, FORMATION)
        }.open()
    }

    /** Not even the button to close something, because nobody knows what that is. */
    @Test
    fun `nothing is tapped on a screen that nobody knows`() {
        val phone = Phone {
            val random = Random(1)
            repeat(300) {
                val (x, y) = random.nextInt(1800) to random.nextInt(1000)
                fill(x..x + random.nextInt(8, 100), y..y + random.nextInt(8, 70), 40 + random.nextInt(80))
            }
            mark(MenuMark.CloseNotice)
        }

        assertFailsWith<ScreenLostException> { phone.toFormation() }
        assertEquals(emptyList(), phone.taps)
    }

    @Test
    fun `nothing more is tapped if the menu leads to a screen that nobody knows`() {
        val phone = Phone { taps ->
            if (taps < 2) mark(MenuMark.TitleTerminal)
            if (taps == 1) mark(MenuMark.CloseMenu)
        }

        assertFailsWith<ScreenLostException> { phone.toFormation() }
        assertEquals(listOf(MENU, FORMATION), phone.taps)
    }

    @Test
    fun `login bonuses are closed before anything else`() {
        val phone = Phone { taps ->
            mark(if (taps < 5) MenuMark.TitleTerminal else MenuMark.TitleFormation)
            if (taps < 3) mark(MenuMark.CloseNotice)
            if (taps == 4) mark(MenuMark.CloseMenu)
        }
        phone.toFormation()

        assertEquals(List(3) { NOTICE } + MENU + FORMATION, phone.taps)
    }

    @Test
    fun `notices that never end stop it`() {
        val phone = Phone {
            mark(MenuMark.TitleTerminal)
            mark(MenuMark.CloseNotice)
        }

        assertFailsWith<ScreenLostException> { phone.toFormation() }
        assertEquals(List(15) { NOTICE }, phone.taps)
    }

    private companion object {
        val NOTICE = Point(960, 843)
        val MENU = Point(1845, 975)
        val FORMATION = Point(454, 890)
        val PICTURES by lazy { AccountSamples.pictures("account") }
        val MENUS by lazy { MenuFinder(PICTURES) }

        fun Drawing.mark(mark: MenuMark) = paste(PICTURES.getValue(mark.file), mark.at!!)
    }
}
