package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.TouchWords
import io.github.fate_grand_automata.scripts.fgagent.account.MissionReader.Companion.FRAGMENTS_FOR_ONE
import io.github.fate_grand_automata.scripts.hud.median
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds

/**
 * What came from the missions. Only this is counted at the top of their screen.
 *
 * @param times how often there was something to take, whatever it was
 */
data class MissionRewards(val times: Int = 0, val quartz: Int = 0, val fragments: Int = 0) {
    operator fun plus(other: MissionRewards) =
        MissionRewards(times + other.times, quartz + other.quartz, fragments + other.fragments)
}

/** @param rewards `null` if they were not to be taken. @param exchanged how much Saint Quartz came from fragments */
data class MissionVisit(val rewards: MissionRewards?, val exchanged: Int)

/**
 * Reads the screen of the master missions. The tab that is open is blue and the others are white, whatever hangs over them.
 */
class MissionReader(private val items: ItemListReader) {
    /** @param x the left end of its button, beside the text. The game gives the rewards of the daily ones by itself. */
    enum class Tab(internal val x: Int) { Daily(885), Weekly(1088), Extra(1282), Limited(1482) }

    /** Whether there is something to take on the tab that is open: the button for all of it is bright green, and otherwise dark. */
    fun hasRewards(picture: MenuPicture): Boolean {
        val shift = picture.stage.shift(Side.Right)

        return BUTTON_ENDS.all { x ->
            val all = picture.hsv(x + shift until x + shift + BUTTON_WIDTH, BUTTON_Y)
            all.map { it.first }.median() in 72.0..92.0 && all.map { it.third }.median() > MIN_LIT_BUTTON
        }
    }

    /** How much Saint Quartz there is, and how many fragments of it. `null` if it isn't certain */
    fun counts(picture: MenuPicture): Pair<Int, Int>? {
        val (quartz, fragments) = listOf(QUARTZ, FRAGMENTS).map { last ->
            OFFS.firstNotNullOfOrNull { items.count(picture, picture.stage.x(last) + it / DIGITS, last.y, DIGITS) }
        }

        return (quartz ?: return null) to (fragments ?: return null)
    }

    /** For how much Saint Quartz the window of the shop asks now. `null` if it isn't open, or if its two numbers don't fit */
    fun amount(picture: MenuPicture): Int? {
        val (needed, quartz) = listOf(NEEDED, EXCHANGED).map { last ->
            OFFS.firstNotNullOfOrNull {
                items.count(picture, picture.stage.x(last) + it / SHOP_DIGITS, last.y, SHOP_DIGITS)
            }
        }

        return quartz?.takeIf { needed == it * FRAGMENTS_FOR_ONE }
    }

    companion object {
        const val FRAGMENTS_FOR_ONE = 7

        /** Which one is open. `null` if this is another screen, or if something covers it */
        fun tab(picture: MenuPicture): Tab? {
            val shift = picture.stage.shift(Side.Right)
            val looks = Tab.entries.associateWith { tab ->
                val all = picture.hsv(tab.x + shift until tab.x + shift + TAB_WIDTH, TAB_Y)
                Triple(all.map { it.first }.median(), all.map { it.second }.median(), all.map { it.third }.median())
            }
            val open = looks.filterValues { (h, s, v) ->
                h in 100.0..115.0 && s > 100 && v > MIN_LIT
            }.keys.singleOrNull()

            return open?.takeIf {
                looks.all { (tab, look) -> tab == open || (look.second < 25 && look.third > MIN_WHITE) }
            }
        }

        private const val TAB_WIDTH = 10
        private val TAB_Y = 203..226

        /** 243 or more. Under a dialog all of it is much darker. */
        private const val MIN_LIT = 200
        private const val MIN_WHITE = 170

        // Of the button, on both sides of its text. It has 212 or more, or 111 and less
        private val BUTTON_ENDS = listOf(1690, 1852)
        private const val BUTTON_WIDTH = 8
        private val BUTTON_Y = 306..333
        private const val MIN_LIT_BUTTON = 160

        // The last digits, and how much smaller they are than in the list of items
        private val QUARTZ = Point(915, 65)
        private val FRAGMENTS = Point(1202, 65)
        private const val DIGITS = 1.2
        private val OFFS = listOf(0, -1, 1)

        // The window of the shop goes with the middle of the screen. It is the same at 1920x1080 and 2340x1080
        private val NEEDED = Point(1323, 603)
        private val EXCHANGED = Point(1323, 721)
        private const val SHOP_DIGITS = 0.88
    }
}

/**
 * Takes the rewards of the master missions that are done, and exchanges fragments for Saint Quartz in the shop that opens from
 * there. In that part of the shop nothing can be bought. On the summon screen, the button for the same exchange is beside one that
 * buys Saint Quartz, so it isn't used. The present box stays closed.
 *
 * @param words with which the game asks for a tap after it has shown something special among the rewards, like a Holy Grail
 */
internal class MissionWalk(
    screen: MenuScreen,
    menus: MenuFinder,
    private val reader: MissionReader,
    private val words: TouchWords,
) : MenuWalk(screen, menus) {
    /** The lists of rewards have signs that look like the X of a window. */
    override val findsWindows get() = !isInside
    private var isInside = false

    /**
     * From any menu that is known here to the missions and back to the Terminal.
     *
     * @param takes whether the rewards are taken
     * @param quartz how much Saint Quartz there should be then. If it is less, the rest comes from fragments, or nothing if there
     * are too few of them
     * @return `null` if the missions can't be opened there
     */
    fun visit(takes: Boolean = true, quartz: Int = 0): MissionVisit? = inside {
        val rewards = if (takes) receiveAll() else null

        MissionVisit(rewards, exchange(quartz))
    }

    private fun <T : Any> inside(act: () -> T): T? {
        toMenu(MenuMark.TitleTerminal, TERMINAL)
        // Perhaps a new account doesn't have them yet
        look { menus.find(it, MenuWord.Missions, MISSIONS_ROWS) } ?: return null
        isInside = true
        try {
            repeat(OPEN_TAPS) {
                menus.find(shot(), MenuWord.Missions, MISSIONS_ROWS)?.let(::tapFound)
                if (waitForTab { true }) {
                    val result = act()
                    tap(CLOSE)
                    waitFor(MenuMark.TitleTerminal)

                    return result
                }
            }
        } finally {
            isInside = false
        }
        waitFor(MenuMark.TitleTerminal)

        return null
    }

    /**
     * The weekly missions that are still open. From any menu that is known here, and back to the Terminal.
     *
     * @return `null` if the missions can't be opened there
     */
    fun weekly(weekly: WeeklyReader): List<WeeklyMission>? = inside { readWeekly(weekly) }

    private fun readWeekly(weekly: WeeklyReader): List<WeeklyMission> {
        open(MissionReader.Tab.Weekly)
        val seen = LinkedHashSet<WeeklyMission>()
        var before = emptyList<WeeklyMission>()
        repeat(MAX_WEEKLY_PAGES) {
            val page = steady { picture ->
                weekly.read(picture).takeIf { MissionReader.tab(picture) == MissionReader.Tab.Weekly }
            } ?: throw ScreenLostException("The weekly missions can't be read")
            page.filterNotTo(seen) { it.isDone }
            // Behind those that are done, there is nothing else
            if (page == before || (page.lastOrNull()?.isDone == true && seen.isNotEmpty())) return seen.toList()
            before = page
            screen.swipe(screen.stage.x(Point(LIST_X, 0, Side.Right)), LIST_FROM, LIST_TO)
            screen.wait(AFTER_SCROLL)
        }

        return seen.toList()
    }

    private fun receiveAll(): MissionRewards {
        val before = steady(reader::counts)
        val times = WITH_BUTTON.sumOf(::receive)
        val after = steady(reader::counts)
        if (before == null || after == null) return MissionRewards(times)

        return MissionRewards(times, after.first - before.first, after.second - before.second)
    }

    /** @return how often there was something to take */
    private fun receive(tab: MissionReader.Tab): Int {
        open(tab)
        // If it takes nothing, for example because there is no space for it, the button stays bright
        repeat(MAX_TIMES) { times ->
            val hasRewards =
                steady { picture -> reader.hasRewards(picture).takeIf { MissionReader.tab(picture) == tab } }
            if (hasRewards != true) return times
            tap(RECEIVE_ALL)
            confirm(tab)
        }

        return MAX_TIMES
    }

    /** The game lists the rewards and asks. Then it shows each that is special on a screen of its own, and tells what came. */
    private fun confirm(tab: MissionReader.Tab) {
        // The missions are in view between the two windows as well. The tap may have been lost: then there is none of them
        var patience = FEW_LOOKS
        var looksBack = 0
        var shown = 0
        var looks = 0
        while (looks++ < CONFIRM_LOOKS) {
            val picture = shot()
            if (MissionReader.tab(picture) == tab) {
                if (looksBack++ >= patience) return
            } else {
                looksBack = 0
                // Both look almost the same. The signs in the lists look like the X of a window, so that isn't looked for
                val question = menus.find(picture, MenuWord.Receive, BUTTON_ROWS)
                val result = if (question == null) menus.findCloseButton(picture) else null
                (question ?: result)?.let { screen.tap(it.x, it.y) }
                if (question != null) patience = RESULT_LOOKS
                if (result != null) patience = 0
                if (question == null && result == null && shown < MAX_SHOWN && words.areOn(picture.screen)) {
                    screen.tap(SHOWN)
                    shown++
                    // The next one takes its time too
                    looks = 0
                }
            }
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The window about the rewards does not close")
    }

    private fun open(tab: MissionReader.Tab) {
        tap(Point(tab.x + IN_TAB, TAB_Y, Side.Right))
        if (!waitForTab { it == tab }) throw ScreenLostException("The missions of $tab did not open")
    }

    // -- fragments --------------------------------------------------------------------------------

    /** @param wanted how much Saint Quartz there should be. @return how much came from fragments */
    private fun exchange(wanted: Int): Int {
        if (wanted == 0) return 0
        val (quartz, fragments) = steady(reader::counts) ?: throw ScreenLostException("The fragments can't be counted")
        val missing = wanted - quartz
        if (missing <= 0 || missing * FRAGMENTS_FOR_ONE > fragments) return 0

        // On the other tabs, the button is dark
        open(MissionReader.Tab.Weekly)
        tap(SHOP)
        val offer =
            waitUntil("The shop for fragments did not open") { menus.find(it, MenuWord.FragmentOffer, OFFER_ROWS) }
        screen.tap(offer.x, offer.y)
        setAmount(missing)
        tap(EXCHANGE)
        // It isn't tapped again: if only the answer takes long, that would exchange twice as much
        val close = waitUntil("The shop does not say what came", menus::findCloseButton)
        screen.tap(close.x, close.y)
        waitUntil("The shop does not come back") { picture ->
            menus.find(picture, MenuWord.FragmentOffer, OFFER_ROWS).takeIf { menus.findCloseButton(picture) == null }
        }
        tap(CLOSE)
        if (!waitForTab { true }) throw ScreenLostException("The missions did not come back")
        val left = steady(reader::counts)
        if (left != quartz + missing to fragments - missing * FRAGMENTS_FOR_ONE) {
            throw ScreenLostException(
                "There were $quartz and $fragments fragments, and $left after an exchange for $missing",
            )
        }

        return missing
    }

    private fun setAmount(wanted: Int) {
        repeat(MAX_CORRECTIONS) {
            val now = steady(reader::amount) ?: throw ScreenLostException("The window for the exchange can't be read")
            if (now == wanted) return
            repeat(abs(wanted - now)) {
                screen.tap(if (now < wanted) MORE else LESS)
                screen.wait(AFTER_STEP)
            }
        }

        throw ScreenLostException("The window for the exchange does not take the amount")
    }

    private fun <T : Any> waitUntil(problem: String, find: (MenuPicture) -> T?): T {
        repeat(CONFIRM_LOOKS) {
            screen.wait(LOOK_WAIT)
            find(shot())?.let { return it }
        }

        throw ScreenLostException(problem)
    }

    private fun waitForTab(isRight: (MissionReader.Tab) -> Boolean): Boolean {
        repeat(LOOKS) {
            if (MissionReader.tab(shot())?.let(isRight) == true) return true
            screen.wait(LOOK_WAIT)
        }

        return false
    }

    override fun isKnown(picture: MenuPicture) = MissionReader.tab(picture) != null || super.isKnown(picture)

    internal companion object {
        private val WITH_BUTTON = MissionReader.Tab.entries - MissionReader.Tab.Daily

        private val MISSIONS_ROWS = 860..1080

        /** From the left end of a tab to its middle */
        private const val IN_TAB = 80
        private const val TAB_Y = 214
        private val RECEIVE_ALL = Point(1776, 320, Side.Right)

        /** Beside the tabs. It has the number of what the fragments are enough for */
        private val SHOP = Point(1790, 205, Side.Right)
        val OFFER_ROWS = 180..440

        // In the window of the shop
        private val LESS = Point(550, 493)
        private val MORE = Point(1370, 493)
        private val EXCHANGE = Point(1218, 895)
        private val AFTER_STEP = 250.milliseconds
        private const val MAX_CORRECTIONS = 6
        private const val OPEN_TAPS = 3
        private const val MAX_TIMES = 5

        // Of the list. A bit more than one card, of which three are in view
        private const val LIST_X = 1280
        private const val LIST_FROM = 900
        private const val LIST_TO = 520
        private val AFTER_SCROLL = 1100.milliseconds
        private const val MAX_WEEKLY_PAGES = 10
        private const val CONFIRM_LOOKS = 40

        /** On the screen for a special reward, any place will do. */
        val SHOWN = Point(960, 540)

        /** Taps on such screens, so that one that stays doesn't hold the run forever */
        private const val MAX_SHOWN = 20

        /** How long the result may take to come, about eight seconds. Without it, it goes on */
        private const val RESULT_LOOKS = 20

        /** Where the buttons of windows are */
        val BUTTON_ROWS = 700..1060
    }
}
