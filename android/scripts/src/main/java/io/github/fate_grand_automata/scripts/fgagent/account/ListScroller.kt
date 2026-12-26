package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.round
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.time.Duration.Companion.milliseconds

/**
 * Scrolls through a list of cards and says which row of the whole list every picture starts with.
 *
 * The place in the list comes from the way that was swiped, from the scroll bar, and from comparing the rows that are on both
 * pages. None of these is enough: a swipe ends early at the bottom, a phone may show the bar elsewhere, and rows of embers
 * look the same.
 *
 * The end is where the bar says so, or where the list comes back to when it was pushed up a little and swiped down again.
 *
 * This is a port of `harness/list_scroll.py` in FGAgent.
 */
class ListScroller(
    private val screen: MenuScreen,
    private val reader: OriginListReader,
    private val layout: ListLayout,
    private val uncover: (picture: MenuPicture, isList: Boolean) -> Boolean = { _, _ -> false },
) {
    private class Look(val picture: MenuPicture, val tiles: List<Tile>, val bar: IntRange?) {
        val top = tiles[0].y
    }

    /** @param offset how far the list is scrolled, at the size at which the cards were measured. @param bar upper end of its handle */
    private class Place(val offset: Double, val bar: Int?)

    /** The longest swipe that shows every row in full at least once, and a little less */
    private val by = min(
        (layout.view.last - layout.view.first - ROW_HEIGHT * layout.zoom) * SPARE,
        2 * PITCH_Y * layout.zoom * SPARE,
    ).round()

    // -- looking ----------------------------------------------------------------------------------

    /** The list once it stands still. If it isn't there, nothing else is ever swiped. */
    private fun look(): Look {
        var before: Look? = null
        repeat(SETTLE_LOOKS) {
            val picture = screen.look()
            val tiles = reader.findTiles(picture, layout)
            if (uncover(picture, tiles.isNotEmpty())) {
                before = null
                return@repeat
            }
            val look = if (tiles.isEmpty()) null else Look(picture, tiles, layout.barHandle(picture))
            if (look != null && before != null && isSame(look, before)) return look
            before = look
            screen.wait(SETTLE_WAIT)
        }

        throw ScreenLostException(
            "This is not a list with ${layout.columns} cards in a row, or it does not stand still",
        )
    }

    /** The list once it has moved, or stands still for longer than the game ever hangs */
    private fun lookAfter(before: Look): Look {
        val look = look()
        if (!isSame(look, before) || isAtEnd(before)) return look
        screen.wait(LATE)

        return look()
    }

    /** Whether nothing has moved */
    private fun isSame(a: Look, b: Look): Boolean {
        if (abs(a.top - b.top) > STILL || (a.bar == null) != (b.bar == null)) return false

        // Without a bar it could have gone on by whole rows
        return if (a.bar != null &&
            b.bar != null
        ) {
            abs(a.bar.first - b.bar.first) <= STILL
        } else {
            match(a, b, 0.0) >= MIN_MATCH
        }
    }

    // A list without a bar is short, or this phone shows it elsewhere
    private fun isAtTop(look: Look) = look.bar == null || look.bar.first <= layout.barY.first + BAR_SLACK
    private fun isAtEnd(look: Look) = look.bar == null || look.bar.last >= layout.barY.last - BAR_SLACK
    private fun isNearEnd(look: Look) = look.bar == null || look.bar.last >= layout.barY.last - NEAR_END

    // -- comparing two pages ----------------------------------------------------------------------

    /**
     * The share of the screen that looks as if the list went on by [move], at the size at which the cards were measured. 0 if
     * the pages have too little in common.
     */
    private fun match(before: Look, after: Look, move: Double): Double {
        val shift = (move * layout.zoom).round()
        val rows = layout.view.first + 8 + max(-shift, 0) until layout.view.last - 8 - max(shift, 0) step STEP
        if (rows.count() * STEP < 0.8 * ROW_HEIGHT * layout.zoom) return 0.0
        val left = layout.left + layout.shift(before.picture.stage).roundToInt()
        val columns = left until left + (PITCH_X * layout.zoom * layout.columns).roundToInt() - 20 step STEP
        val equal = rows.sumOf { y ->
            columns.count { x ->
                abs(before.picture.brightness(x, y + shift) - after.picture.brightness(x, y)) <
                    MAX_DIFFERENCE
            }
        }

        return equal / (rows.count() * columns.count()).toDouble()
    }

    /** How far the list may have gone, by what both pages show. Several if rows look the same. */
    private fun moves(before: Look, after: Look, isDown: Boolean): List<Double> {
        val found = (-4..4).map { before.top - after.top + PITCH_Y * it }
            .filter { (if (isDown) it else -it) > -0.1 * PITCH_Y }
            .associateWith { match(before, after, it) }
        val enough = max(MIN_MATCH, found.values.max() - MATCH_LEAD)

        return found.filterValues { it >= enough }.keys.toList()
    }

    // -- scrolling --------------------------------------------------------------------------------

    private fun swipe(up: Int) {
        val x = layout.swipeX + layout.shift(screen.stage).roundToInt()
        val y = layout.view.last - FROM_BOTTOM
        if (up > 0) screen.swipe(x, y, y - up) else screen.swipe(x, y + up, y)
    }

    private fun toTop(): Look {
        var look = look()
        var ignored = 0
        repeat(MAX_PAGES) {
            if (look.bar != null && isAtTop(look)) {
                // The bar doesn't show the last few pixels
                swipe(-NUDGE)
                return look()
            }
            // Above the list a swipe does nothing
            swipe(-min(MAX_WAY_UP, layout.view.last - layout.view.first - FROM_BOTTOM - 20))
            val next = look()
            ignored = if (isSame(next, look)) ignored + 1 else 0
            look = next
            if (ignored > 0 && look.bar == null) return look
            if (ignored > MAX_IGNORED) throw ScreenLostException("The top of the list was not reached")
        }

        throw ScreenLostException("The top of the list was not reached")
    }

    /**
     * Goes through the whole list from the top.
     *
     * @param onPage the first row, and the screen. Returns `false` to stop.
     */
    fun forEachPage(onPage: (firstRow: Int, picture: MenuPicture) -> Boolean) {
        var last = toTop()
        val top = last.top
        val places = mutableListOf(Place(0.0, last.bar?.first))
        var ignored = 0
        var isDown = true
        var isUnsure = false
        // Where the list didn't go on, while it is pushed up to see whether it takes swipes at all
        var bottom: Double? = null
        if (!onPage(0, last.picture)) return

        repeat(MAX_PAGES) {
            val by = if (isDown) by else -PUSH_UP
            swipe(by)
            val look = lookAfter(last)
            if (isSame(look, last)) {
                ignored++
                if (isDown && isEnd(look, ignored, hasMoved = places.size > 1)) return end(isUnsure)
                if (ignored > MAX_IGNORED) throw ScreenLostException("The list does not move, but this is not its end")
                isDown = !(isDown && places.size > 1 && ignored >= if (isNearEnd(look)) 1 else 2)
                return@repeat
            }

            ignored = 0
            val phase = (top - look.top).toDouble().mod(PITCH_Y)
            val (offset, isClear) = place(places, look, phase, by / layout.zoom, moves(last, look, isDown))
            // With a bar, only the first moves can be unclear, and they don't matter unless the list ends there
            isUnsure = !isClear || (isUnsure && look.bar == null)
            if (!isDown) {
                bottom = places.last().offset
            } else if (bottom != null) {
                if (abs(offset - bottom!!) < 0.1 * PITCH_Y) return end(isUnsure)
                bottom = null
            }
            last = look
            places += Place(offset, look.bar?.first)
            if (isDown && !onPage(((offset - (top - look.top)) / PITCH_Y).roundToInt(), look.picture)) return
            isDown = true
        }

        throw ScreenLostException("The list has no end")
    }

    private fun end(isUnsure: Boolean) {
        if (isUnsure) throw ScreenLostException("It is not clear which rows the end of the list shows")
    }

    /** Whether the list ends where it has just taken no swipe */
    private fun isEnd(look: Look, ignored: Int, hasMoved: Boolean) = when {
        look.bar != null -> isAtEnd(look)

        hasMoved -> false

        // A row that isn't full is always the last one
        else -> ignored >= 3 || look.tiles.size % layout.columns != 0
    }

    /**
     * How far the list is scrolled, and whether that is certain.
     *
     * @param phase exact, but only within one row
     * @param by what the swipe should have done
     * @param moves what the pages allow
     */
    private fun place(
        places: List<Place>,
        look: Look,
        phase: Double,
        by: Double,
        moves: List<Double>,
    ): Pair<Double, Boolean> {
        val far = places.last()
        val firstBar = places.first().bar
        var guess = far.offset + by
        val hasBar = look.bar != null && firstBar != null && far.bar != null && far.bar - firstBar >= MIN_BAR_WAY
        if (hasBar) {
            val byBar = far.offset + (look.bar!!.first - far.bar!!) * far.offset / (far.bar - firstBar!!)
            // A swipe ends early at the bottom
            if (abs(byBar - guess) > PITCH_Y / 4) guess = byBar
        }
        moves.minByOrNull { abs(far.offset + it - guess) }?.let { guess = far.offset + it }

        return ((guess - phase) / PITCH_Y).round() * PITCH_Y + phase to (hasBar || moves.size == 1)
    }

    private companion object {
        /** Of a card, at the size at which they were measured */
        const val ROW_HEIGHT = 201
        const val SPARE = 0.90

        /** Where a swipe starts, above the end of the list */
        const val FROM_BOTTOM = 80
        const val MAX_WAY_UP = 620
        const val NUDGE = 150

        /** Must be less than a swipe down, to come back to the end */
        const val PUSH_UP = 150
        const val SETTLE_LOOKS = 25
        val SETTLE_WAIT = 200.milliseconds

        /** Pixels that the list may seem to move while it stands still */
        const val STILL = 2
        const val MAX_PAGES = 250

        /** The game can hang for a moment. Then the list only moves when it already looks as if a swipe did nothing. */
        val LATE = 1500.milliseconds

        /** Swipes in a row that the game may ignore before the end of the list */
        const val MAX_IGNORED = 5
        const val BAR_SLACK = 5

        /** The handle is this close to where it should end: worth a look whether this is the end */
        const val NEAR_END = 40

        /** That the handle has gone, to tell from it how far the list goes per pixel */
        const val MIN_BAR_WAY = 40

        // To compare two pages: every so many pixels, and how much a point may differ. The right number of rows gives 0.76 or
        // more on real lists. Wrong ones stay below 0.75, except between rows of embers.
        const val STEP = 12
        const val MAX_DIFFERENCE = 25
        const val MIN_MATCH = 0.7
        const val MATCH_LEAD = 0.08
    }
}
