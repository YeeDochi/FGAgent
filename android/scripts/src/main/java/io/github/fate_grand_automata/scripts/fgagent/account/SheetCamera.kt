package io.github.fate_grand_automata.scripts.fgagent.account

import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.time.Duration.Companion.milliseconds

/**
 * Goes through the details of a servant as fast as the game can show them. It only takes pictures. They are read in the
 * background, while the next servant is opened.
 *
 * @param codes are only loaded when they are needed
 * @param values what is needed
 */
internal class SheetCamera(
    private val screen: MenuScreen,
    private val details: DetailReader,
    private val codes: () -> CodeReader,
    private val values: Set<AccountValue>,
) {
    /**
     * What is still being read.
     *
     * @param pages how many were taken
     */
    class Reading(private val sheet: Later<ServantSheet>, val pages: Int) {

        /** Waits for it. Something is missing in it if a page was skipped or not clear. */
        fun get(): ServantSheet = sheet.value()
    }

    /** How many pages it took down to the command cards the last time, 0 = not known yet */
    @Volatile
    private var usual = 0

    /**
     * From the top of the details, which must be open, to the command cards.
     *
     * A phone takes about 2 seconds to read a page, and much less to show the next one. So it only waits for what the pages say where
     * the end may be near: after as many as the servant before had. A page too many does no harm.
     */
    fun shoot(): Reading {
        val top = first()
        val head = Later { details.head(top) }
        val pages = mutableListOf<Later<Seen>>()
        // If the box can't be moved, the sheet stays incomplete
        val (second, step) = secondPage(top) ?: return reading(head, pages)
        var picture = second
        pages += picture.read()
        // The first few pixels of a finger only take hold of it
        var lost = 0
        var ignored = 0

        while (pages.size < MOST_PAGES) {
            val bar = picture.bar() ?: barAgain() ?: break
            val y = (bar.first + bar.last) / 2
            screen.slide(screen.stage.x(BAR), y, minOf(y + step + lost, BAR_ROWS.last))
            // The pages before are read in the meantime
            if (pages.any { (it.isReady || pages.size >= usual) && it.value().isEnd }) break
            val next = still(picture)
            // Now and then the game doesn't take the finger, and the same again works. At the end nothing ever moves
            if (next === picture) {
                if (++ignored == MOST_IGNORED) break
                continue
            }
            ignored = 0
            picture = next
            pages += picture.read()
            picture.bar()?.let { lost = (lost + step - (it.first - bar.first)).coerceIn(0, MOST_LOST) }
        }

        return reading(head, pages)
    }

    /**
     * The game darkens the handle under the finger and lets sparks fly around it, and then it isn't found for a moment. It was taken
     * for the end of the details, and the slow way took 16 seconds instead of 5.
     */
    private fun barAgain(): IntRange? {
        repeat(LOADING_LOOKS) {
            screen.wait(WAIT)
            screen.look().bar()?.let { return it }
        }

        return null
    }

    private fun List<Later<Seen>>.countToEnd(): Int = indexOfFirst { it.value().isEnd } + 1

    /**
     * The top of the details. A servant whom the game has not shown for long is loaded first, and without the bar nothing takes
     * a finger yet, not even the button that closes the details.
     */
    private fun first(): MenuPicture {
        var picture = still(null)
        repeat(LOADING_LOOKS) {
            if (picture.bar() != null) return picture
            screen.wait(LOADING_WAIT)
            picture = still(null)
        }

        return picture
    }

    /**
     * The box moves as far as the finger, which tells how far it goes for each pixel of the bar.
     *
     * The game may still be loading the servant. Then the details are there already, but it takes no swipe.
     *
     * @return the page and how far the bar has moved. `null` without a bar, or if nothing moves
     */
    private fun secondPage(top: MenuPicture): Pair<MenuPicture, Int>? {
        val x = screen.stage.x(IN_BOX)
        val start = top.bar() ?: return null
        var picture = top
        repeat(FIRST_SWIPES) {
            screen.swipe(x, IN_BOX.y + PAGE / 2, IN_BOX.y - PAGE / 2)
            picture = still(picture)
            // It may begin to load only now
            if (picture.bar() == null) picture = first()
            val moved = (picture.bar() ?: return null).first - start.first
            if (moved >= LEAST_MOVE) return picture to moved
        }

        return null
    }

    /** @param isEnd nothing further down is needed */
    private class Seen(val picture: MenuPicture, val page: DetailReader.Page, val cards: Point?, val isEnd: Boolean)

    private fun MenuPicture.read() = Later {
        val cards = codes().find(this)
        val page = details.page(this)

        Seen(this, page, cards, isEnd = cards != null || (AccountValue.CommandCodes !in values && page.np != null))
    }

    private fun reading(head: Later<DetailReader.Head?>, pages: List<Later<Seen>>) = Reading(
        Later {
            val sheet = ServantSheet()
            sheet.head = head.value()
            // What comes after the end was only seen because nobody waited
            val end = pages.countToEnd()
            if (end > 0) usual = end
            for (page in if (end > 0) pages.take(end) else pages) {
                val seen = page.value()
                sheet.add(seen.page)
                if (seen.cards != null && AccountValue.CommandCodes in values) {
                    sheet.codes = codes().read(seen.picture, seen.cards)
                }
            }

            sheet
        },
        pages.size,
    )

    /**
     * The first picture that is the same as the one before it.
     *
     * @param last where the box was. It may take a moment until it moves. If it doesn't, this is what comes back
     */
    private fun still(last: MenuPicture?): MenuPicture {
        var before = screen.look()
        repeat(LOOKS) { i ->
            screen.wait(WAIT)
            val now = screen.look()
            val isNew = last == null || !now.isLike(last)
            if (now.isLike(before) && (isNew || i >= PATIENCE)) return if (isNew) now else last!!
            before = now
        }

        return before
    }

    /** Only the box, because the picture beside it glitters */
    private fun MenuPicture.isLike(other: MenuPicture): Boolean {
        var different = 0
        var all = 0
        for (y in BOX_Y step GRID) {
            for (x in inBox(BOX_X) step GRID) {
                val (column, row) = (x * scale).toInt() to (y * scale).toInt()
                all++
                if ((0..2).any {
                        abs(screen[column, row, it] - other.screen[column, row, it]) > SAME_COLOR
                    }
                ) {
                    different++
                }
            }
        }

        return different <= all * MOST_DIFFERENT
    }

    private fun MenuPicture.bar(): IntRange? {
        val middle = BAR.x + stage.shift(Side.Right)

        return barHandle(middle - BAR_WIDTH / 2..middle + BAR_WIDTH / 2, BAR_ROWS)
    }

    private companion object {
        val IN_BOX = Point(1300, 710, Side.Right)
        val BAR = Point(1877, 0, Side.Right)
        const val BAR_WIDTH = 16
        val BAR_ROWS = 272..1072

        /** The box, and what a skill in it needs to be read: from the top of its icon to the end of its name */
        val VIEW = 275..1070
        const val NAME = 60

        /** So much is new on each page. What was cut off at its end is whole on the next one, with as much again to spare. */
        val PAGE = VIEW.last - VIEW.first - 2 * NAME
        const val LEAST_MOVE = 15

        /** It was loading for up to 1 second, and a swipe takes about as long. The slow way takes 50 seconds more. */
        const val FIRST_SWIPES = 6
        const val MOST_LOST = 12

        /** The bar was gone for at least 0.1 seconds, and what was tapped then had no effect. This waits for about 5 seconds. */
        const val LOADING_LOOKS = 16
        val LOADING_WAIT = 200.milliseconds

        /** So many slides in a row without effect. One of about 100 had none, and the slow way took 66 seconds instead. */
        const val MOST_IGNORED = 3
        const val MOST_PAGES = 14

        val BOX_X = 740..1840
        val BOX_Y = 280..1060
        const val GRID = 12
        const val SAME_COLOR = 24
        const val MOST_DIFFERENT = 0.01

        val WAIT = 60.milliseconds
        const val LOOKS = 25
        const val PATIENCE = 5
    }
}
