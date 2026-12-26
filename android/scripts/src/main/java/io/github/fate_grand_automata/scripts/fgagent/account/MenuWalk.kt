package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseHelp
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseMenu
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseNews
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseNotice
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEnhance
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleMyRoom
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleTerminal
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * Goes from one menu of the game to another.
 *
 * Every tap is checked: the screen before it must be the expected one, told by its title, and the one after it too. Otherwise
 * it throws [ScreenLostException] and taps nothing more.
 */
abstract class MenuWalk(protected val screen: MenuScreen, protected val menus: MenuFinder) {
    /** How many explanations were closed */
    protected var helps = 0
        private set

    // -- steps ------------------------------------------------------------------------------------

    protected fun tap(point: Point) {
        screen.tap(point)
        screen.wait(AFTER_TAP)
    }

    /** What [MenuFinder] has found is counted from the left end of the screen already, also on a long one. */
    private fun tapFound(point: Point) {
        screen.tap(point.x, point.y)
        screen.wait(AFTER_TAP)
    }

    /**
     * The screen, after closing what may cover it: a new account sees an explanation on most screens, and the news open by
     * themselves once a day.
     */
    protected fun shot(): MenuPicture {
        repeat(MAX_HELPS + 1) {
            val picture = screen.look()
            val close = menus.find(picture, CloseHelp) ?: menus.find(picture, CloseNews) ?: return picture
            tapFound(close)
            helps++
        }

        throw ScreenLostException("The window with an X on the screen does not close")
    }

    /** What two looks in a row have in common. The screen may still be fading in. `null` if there is no such thing */
    protected fun <T : Any> steady(read: (MenuPicture) -> T?): T? {
        var before: T? = null
        repeat(LOOKS) {
            val now = read(shot())
            if (now != null && now == before) return now
            before = now
            screen.wait(LOOK_WAIT)
        }

        return null
    }

    protected fun MenuPicture.shows(mark: MenuMark) = menus.find(this, mark) != null

    protected fun appears(marks: List<MenuMark>, looks: Int = LOOKS): MenuMark? {
        repeat(looks) {
            val picture = shot()
            marks.firstOrNull { picture.shows(it) }?.let { return it }
            screen.wait(LOOK_WAIT)
        }

        return null
    }

    protected fun waitFor(marks: List<MenuMark>, looks: Int = LOOKS) = appears(marks, looks)
        ?: throw ScreenLostException("Expected ${marks.joinToString(" or ")}, but the screen shows something else")

    protected fun waitFor(mark: MenuMark) = waitFor(listOf(mark))

    // -- ways -------------------------------------------------------------------------------------

    /** Opens a screen with the MENU button from any screen that is known here. */
    protected fun toMenu(title: MenuMark, icon: Point) {
        closeNotices()
        repeat(MAX_WAY) {
            val here = waitFor(MenuMark.titles, FIRST_LOOKS)
            when (here) {
                title -> return

                in WITH_MENU -> {
                    tap(MENU)
                    // It doesn't open if the screen was still coming in
                    if (appears(listOf(CloseMenu)) != null) tap(icon)
                }

                // From a list to its screen, and from there to the menu
                else -> tap(CLOSE)
            }
        }

        throw ScreenLostException("$title was not reached")
    }

    /** Those of login bonuses, which cover the Terminal from 4 in the morning */
    private fun closeNotices() {
        repeat(MAX_NOTICES) {
            val picture = shot()
            if (!picture.shows(TitleTerminal) || !picture.shows(CloseNotice)) return
            tap(CLOSE_NOTICE)
            screen.wait(1.seconds)
        }

        throw ScreenLostException("The notices on the Terminal do not end")
    }

    protected fun openEntry(entry: MenuMark, menu: MenuMark = TitleEnhance) {
        for (up in listOf(0, 600, 600, -450, -450, -450, -450)) {
            if (up != 0) {
                screen.swipe(screen.stage.x(IN_MENU), IN_MENU.y + up / 2, IN_MENU.y - up / 2)
                screen.wait(1.seconds)
            }
            waitFor(menu)
            menus.find(shot(), entry)?.let { return tapFound(it) }
        }

        throw ScreenLostException("The menu has no $entry")
    }

    protected companion object {
        const val LOOKS = 16

        /** The game may just have been brought to the front. */
        const val FIRST_LOOKS = 30
        val LOOK_WAIT = 400.milliseconds
        val AFTER_TAP: Duration = 500.milliseconds
        const val MAX_WAY = 8

        /** A day can start with several login bonuses. */
        const val MAX_NOTICES = 15
        const val MAX_HELPS = 5

        val WITH_MENU = listOf(TitleFormation, TitleEnhance, TitleMyRoom, TitleTerminal)
        val CLOSE = Point(137, 63, Side.Left)
        val MENU = Point(1845, 975, Side.Right)
        val CLOSE_NOTICE = Point(960, 843)

        // Entries of the menu that MENU opens
        val TERMINAL = Point(204, 890)
        val FORMATION = Point(454, 890)
        val ENHANCE = Point(708, 890)

        /** The button at the bottom left of a list, and how many sizes it goes through */
        val GRID = Point(48, 1008, Side.Left)
        val WIDE_GRID = Point(55, 949, Side.Left)
        const val GRID_SIZES = 4

        /** The middle of the entries of a menu */
        val IN_MENU = Point(1500, 575, Side.Right)
    }
}
