package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.FilterDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortedByLevel
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/** For the lists of cards: what they show, and in which order. The buttons and dialogs for that are the same in all of them. */
abstract class ListWalk(screen: MenuScreen, menus: MenuFinder) : MenuWalk(screen, menus) {
    /** @param switches those that are on */
    internal data class Sorting(val key: Point, val switches: Set<Point> = emptySet())

    /** What a sort dialog has to offer, and where. The first key is the level. */
    internal class SortPlaces(val keys: List<Point>, val switches: List<Point>) {
        val byLevel get() = keys[0]
    }

    /** The lists whose sort settings were looked at already. A switch there that puts some cards first can't be seen on the list. */
    private val known = mutableSetOf<MenuMark>()

    /**
     * Gives the open list always the same look: all cards, the highest level first, and none put before the others. Only by level the
     * cards show the one that they are looked for by: a player who had them by bond saw how nobody was found, and another party went.
     * The game keeps this order.
     *
     * @param first the mark of a list that begins with the highest one
     */
    internal fun arrange(title: MenuMark, places: SortPlaces, first: MenuMark) {
        try {
            if (shot().isFiltered()) unfiltered { appears(listOf(title))?.let { shot() } }
        } catch (e: FilterException) {
            throw ScreenLostException("The filter of the list stays on: ${e.message}")
        }
        if (title !in known || appears(listOf(SortedByLevel), FEW_LOOKS) == null) {
            sort(title, Sorting(places.byLevel), places)
            known += title
        }
        direct(first)
    }

    /** What is chosen in the sort dialog. Two equal looks, as it fades in, or one that shows what is [wanted] */
    private fun sorting(places: SortPlaces, wanted: Sorting? = null): Sorting {
        var before: Sorting? = null
        repeat(LOOKS) {
            val picture = shot()
            if (!picture.shows(SortDialog)) {
                screen.wait(LOOK_WAIT)
                return@repeat
            }
            val keys = places.keys.filter { key ->
                val x = picture.stage.x(key)
                picture.whiteness(x - 100..x - 71, key.y - 15..key.y + 14) > 170
            }
            val on = places.switches.filter { switch ->
                val x = picture.stage.x(switch)
                val color = picture.color(x - 42..x + 41, switch.y - 30..switch.y + 29)
                color.max() - color.min() > 90
            }
            val now = if (keys.size == 1) Sorting(keys[0], on.toSet()) else null
            if (now != null && (now == before || now == wanted)) return now
            before = now
            screen.wait(200.milliseconds)
        }

        throw ScreenLostException("The sort settings cannot be read")
    }

    /** @return what was chosen before, to set it again afterwards */
    internal fun sort(title: MenuMark, wanted: Sorting, places: SortPlaces): Sorting {
        follow({
            waitFor(title)
            tap(SORT)
        }) { appears(listOf(SortDialog)) } ?: throw ScreenLostException("The sort settings did not open")
        val before = sorting(places)
        var now = before
        var seen = -1
        // Again if a window came up that took the taps
        while (now != wanted && helps != seen) {
            seen = helps
            for (switch in (now.switches - wanted.switches) + (wanted.switches - now.switches)) tap(switch)
            if (now.key != wanted.key) tap(wanted.key)
            now = sorting(places, wanted)
        }
        if (now != wanted) throw ScreenLostException("The list cannot be sorted")
        follow({ tap(SORT_OK) }) { appears(listOf(title)) }
            ?: throw ScreenLostException("The sort settings did not close")
        // The list behind it is put in order
        screen.wait(1.seconds)

        return before
    }

    /** Lets the list begin with the highest level or the newest card. @return whether it began with the others */
    protected fun direct(first: MenuMark): Boolean {
        if (appears(listOf(first), 4) != null) return false
        follow({ tap(DIRECTION) }) { appears(listOf(first)) }
            ?: throw ScreenLostException("The direction of the list is not clear")

        return true
    }

    /**
     * Lets the open list show all cards. A filter hides cards from the list and changes nothing about them.
     *
     * @param opened looks for the list once the dialog is closed
     */
    protected fun unfiltered(opened: () -> MenuPicture?): MenuPicture {
        follow({ tap(FILTER) }) { appears(listOf(FilterDialog)) } ?: throw FilterException()
        follow({
            waitFor(FilterDialog)
            tap(FILTER_RESET)
            tap(FILTER_OK)
        }) { opened() }
        repeat(LOOKS) {
            val list = opened() ?: throw FilterException()
            if (!list.isFiltered()) return list
            screen.wait(LOOK_WAIT)
        }

        throw FilterException()
    }

    /** The button for the filter is blue, and orange while the list doesn't show all cards. */
    protected fun MenuPicture.isFiltered(): Boolean {
        val x = stage.x(FILTER)
        // Above and below its name
        return listOf(FILTER.y - 28..FILTER.y - 20, FILTER.y + 24..FILTER.y + 32).all { rows ->
            val (blue, _, red) = color(x - 40..x + 40, rows)

            red - blue > FILTER_RED
        }
    }

    companion object {
        internal val SORT = Point(1687, 194, Side.Right)

        /** Measured at 2340x1080, where red is about 200 above blue with a filter and 200 below it without one */
        internal val FILTER = Point(1462, 194, Side.Right)
        private const val FILTER_RED = 60

        // The dialog of that button
        internal val FILTER_RESET = Point(337, 954)
        internal val FILTER_OK = Point(1581, 954)
        internal val DIRECTION = Point(1869, 200, Side.Right)

        // The dialog of the sort button
        internal val SORT_OK = Point(1280, 952)
        private val SORT_KEYS = listOf(286, 428, 574).flatMap { y ->
            listOf(480, 798, 1116, 1434).map { x -> Point(x, y) }
        }
        internal val BY_LEVEL = Point(480, 286)
        internal val BY_NP = Point(1116, 286)
        internal val BY_DATE = Point(1116, 574)

        // Smart sorting (only in the Enhance menu) and select sorting put some cards first
        internal val ENHANCE_SORTING = SortPlaces(SORT_KEYS, listOf(Point(866, 706), Point(1530, 706)))
        internal val SERVANT_SORTING = SortPlaces(SORT_KEYS, listOf(Point(1200, 706)))

        /** Craft Essences have fewer keys, and all of them are elsewhere */
        internal val CRAFT_ESSENCE_SORTING = SortPlaces(
            listOf(480, 798, 1116, 1434).map { x -> Point(x, 350) } + listOf(642, 960, 1280).map { x -> Point(x, 481) },
            listOf(Point(1200, 634)),
        )
    }
}
