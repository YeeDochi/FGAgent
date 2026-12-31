package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseHelp
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseList
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseMenu
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseNews
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseNotice
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.FilterDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.GoBack
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEnhance
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleMyRoom
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleTerminal
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.ToTerminal
import kotlin.math.abs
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
    /** How many windows were closed that nobody expected */
    protected var helps = 0
        private set

    /** Whether a button that says 닫기 may be pressed wherever it comes up. Not where it could end something that was begun. */
    protected open val closesDialogs = false

    /** Whether windows are looked for in the whole screen. Not where most of the screens are none of those in [MenuMark]. */
    protected open val findsWindows = true

    private var lastTitle: MenuMark? = null

    /** Looks in a row that showed nothing known, and windows in a row that were closed */
    private var strange = 0
    private var closed = 0

    /** Whether what is expected hasn't come up for some time */
    private var isStuck = false

    // -- steps ------------------------------------------------------------------------------------

    protected fun tap(point: Point) {
        screen.tap(point)
        screen.wait(AFTER_TAP)
    }

    /** What [MenuFinder] has found is counted from the left end of the screen already, also on a long one. */
    protected fun tapFound(point: Point) {
        screen.tap(point.x, point.y)
        screen.wait(AFTER_TAP)
    }

    /**
     * The screen, after closing what may cover it: a new account sees an explanation on most screens, and the news open by
     * themselves once a day.
     */
    protected fun shot(): MenuPicture {
        while (true) {
            val picture = screen.look()
            if (!uncover(picture)) return picture
        }
    }

    /**
     * Closes a window that covers the screen.
     *
     * @param isExpected `false` if what should be there isn't, whatever the title says
     * @return whether it did, so that [picture] is out of date
     */
    protected fun uncover(picture: MenuPicture, isExpected: Boolean = true): Boolean {
        val close = menus.find(picture, CloseHelp) ?: menus.find(picture, CloseNews) ?: unexpected(picture, isExpected)
        if (close == null) {
            // Only then it is really gone
            if (strange == 0) closed = 0
            return false
        }
        if (++closed > MAX_PAGES) throw ScreenLostException("The window that covers the screen does not close")
        tapFound(close)
        helps++
        // It still fades out
        strange = 0

        return true
    }

    /** What closes a window at a place where none was seen before. That takes long, so only if nothing else explains the screen. */
    private fun unexpected(picture: MenuPicture, isExpected: Boolean): Point? {
        if (!findsWindows) return null
        strange = if (isExpected && !isStuck && isKnown(picture)) 0 else strange + 1

        // One menu fades into the next
        return if (strange < 2) null else menus.findClose(picture, closesDialogs)
    }

    /** Whether this is one of the screens on the way, so that nothing covers it */
    protected open fun isKnown(picture: MenuPicture): Boolean {
        val mark = (listOfNotNull(lastTitle) + MenuMark.titles + DIALOGS + CloseMenu + WAYS_BACK).firstOrNull {
            picture.shows(it)
        }
        if (mark?.isTitle == true) lastTitle = mark

        return mark != null
    }

    /**
     * Does [act], and once more if a window came up that took the tap.
     *
     * @param act has to check that the right screen is there
     * @param seen what should come of it, or `null`
     */
    protected fun <T : Any> follow(act: () -> Unit, seen: () -> T?): T? {
        repeat(MAX_HELPS) {
            val before = helps
            act()
            seen()?.let { return it }
            if (helps == before) return null
        }

        return null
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

    /** What is looked for, as soon as it comes up. `null` if it doesn't */
    protected fun <T : Any> look(find: (MenuPicture) -> T?): T? {
        repeat(LOOKS) {
            find(shot())?.let { return it }
            screen.wait(LOOK_WAIT)
        }

        return null
    }

    /** Where something is that others are measured from. Without it nothing is tapped. */
    protected fun <T : Any> seen(what: String, find: (MenuPicture) -> T?) = look(find)
        ?: throw ScreenLostException("$what is not on the screen. Nothing more is tapped")

    protected fun MenuPicture.shows(mark: MenuMark) = menus.find(this, mark) != null

    protected fun appears(marks: List<MenuMark>, looks: Int = LOOKS): MenuMark? {
        try {
            repeat(looks) { i ->
                isStuck = i % STUCK_AFTER >= STUCK_AFTER - 2
                val picture = shot()
                marks.firstOrNull { picture.shows(it) }?.let { return it }
                screen.wait(LOOK_WAIT)
            }
        } finally {
            isStuck = false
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
            // The maps of the story and the quests on them have titles of their own, and lead to the Terminal
            val here = appears(MenuMark.titles, FEW_LOOKS) ?: waitFor(MenuMark.titles + WAYS_BACK, FIRST_LOOKS)
            when (here) {
                title -> return

                in WITH_MENU -> {
                    if (here == TitleTerminal) closeNotices()
                    tap(MENU)
                    // It doesn't open if the screen was still coming in
                    if (appears(listOf(CloseMenu), LOOKS / 2) != null) tap(icon)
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
        waitFor(menu)
        var picture = shot()
        menus.find(picture, entry)?.let { return tapFound(it) }
        for ((up, few, most) in listOf(Triple(600, 2, 8), Triple(-450, 4, 12))) {
            for (count in 1..most) {
                screen.swipe(screen.stage.x(IN_MENU), IN_MENU.y + up / 2, IN_MENU.y - up / 2)
                screen.wait(1.seconds)
                waitFor(menu)
                val before = picture.menuBar()
                picture = shot()
                menus.find(picture, entry)?.let { return tapFound(it) }
                // How many entries there are depends on the account, e.g. new ones have a special ascension
                if (count >= few && isEnd(before, picture.menuBar())) break
            }
        }

        throw ScreenLostException("The menu has no $entry")
    }

    /** The scroll bar of a menu. `null` if it is short or has its bar elsewhere */
    private fun MenuPicture.menuBar() = stage.shift(Side.Right).let { shift ->
        barHandle(MENU_BAR.first + shift..MENU_BAR.last + shift, MENU_VIEW)
    }

    private fun isEnd(before: IntRange?, now: IntRange?) =
        before == null || now == null || abs(before.first - now.first) <= STILL_BAR

    // -- enhancing --------------------------------------------------------------------------------

    /** Whether the last question before something is used up comes up. Otherwise something is missing. */
    protected fun isSoonAsked(buttons: RaiseButtons) = (0 until LOOKS).any {
        buttons.isAsking(shot()).also { isThere -> if (!isThere) screen.wait(LOOK_WAIT) }
    }

    /**
     * Through the animation and the result, which waits for a tap, back to the screen with [title]. Without embers there is none of that,
     * and the screen just stays.
     */
    protected fun leaveResult(title: MenuMark, buttons: RaiseButtons) {
        var gone = 0
        var back = 0
        repeat(RESULT_LOOKS) {
            val picture = shot()
            if (picture.shows(title)) {
                back++
            } else {
                gone++
                back = 0
                screen.tap(if (buttons.isNews(picture)) RaiseButtons.CLOSE_NEWS else NOTHING)
            }
            if (back >= (if (gone >= STEADY_LOOKS) STEADY_LOOKS else START_LOOKS)) return
            screen.wait(RESULT_WAIT)
        }

        throw ScreenLostException("The result of the enhancement did not end")
    }

    protected companion object {
        const val LOOKS = 16

        /** The game may just have been brought to the front. */
        const val FIRST_LOOKS = 30

        /** For a title that may just be coming in */
        const val FEW_LOOKS = 3
        val LOOK_WAIT = 400.milliseconds
        val AFTER_TAP: Duration = 500.milliseconds
        const val MAX_WAY = 8

        /** A day can start with several login bonuses. */
        const val MAX_NOTICES = 15
        const val MAX_HELPS = 5

        /** Of explanations, one right after the other */
        const val MAX_PAGES = 15

        /** Every so many looks for something that should be there, two look for a window over it. */
        const val STUCK_AFTER = 6

        private val DIALOGS = listOf(SortDialog, FilterDialog)
        val WAYS_BACK = listOf(ToTerminal, CloseList, GoBack)
        val WITH_MENU = listOf(TitleFormation, TitleEnhance, TitleMyRoom, TitleTerminal)
        val CLOSE = Point(137, 63, Side.Left)
        val MENU = Point(1845, 975, Side.Right)
        val CLOSE_NOTICE = Point(960, 843)

        // Entries of the menu that MENU opens
        val TERMINAL = Point(204, 890)
        val FORMATION = Point(454, 890)
        val ENHANCE = Point(708, 890)

        /** How many sizes the cards of a list can have */
        const val GRID_SIZES = 4

        /** The middle of the entries of a menu */
        val IN_MENU = Point(1500, 575, Side.Right)
        private val MENU_BAR = 1880..1888
        private val MENU_VIEW = 140..900
        private const val STILL_BAR = 6

        /** Neither the result of an enhancement nor the screen behind it has a button there. Notices come down at the top. */
        private val NOTHING = Point(960, 1050)
        private val RESULT_WAIT = 500.milliseconds

        /** The game may have to wait for its server before the animation starts. */
        private const val START_LOOKS = 14
        private const val STEADY_LOOKS = 3
        private const val RESULT_LOOKS = 80
    }
}
