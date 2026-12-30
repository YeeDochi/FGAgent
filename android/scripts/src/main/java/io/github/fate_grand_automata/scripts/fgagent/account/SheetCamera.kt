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
    /** What is still being read. */
    class Reading(private val sheet: Later<ServantSheet>) {
        /** Waits for it. Something is missing in it if a page was skipped or not clear. */
        fun get(): ServantSheet = sheet.value()
    }

    /** From the top of the details, which must be open, to the command cards */
    fun shoot(): Reading {
        val top = still(null)
        val head = Later { details.head(top) }
        val pages = mutableListOf<Later<Seen>>()
        val before = top.bar()
        // The box moves as far as the finger, which tells how far it goes for each pixel of the bar
        val x = screen.stage.x(IN_BOX)
        screen.swipe(x, IN_BOX.y + PAGE / 2, IN_BOX.y - PAGE / 2)
        var picture = still(top)
        pages += picture.read()
        val moved = picture.bar().let { bar -> if (before == null || bar == null) 0 else bar.first - before.first }
        // Without the bar it can't go on. Then the sheet stays incomplete
        val step = if (moved >= LEAST_MOVE) moved else return reading(head, pages)
        // The first few pixels of a finger only take hold of it
        var lost = 0

        while (pages.size < MOST_PAGES) {
            val bar = picture.bar() ?: break
            val y = (bar.first + bar.last) / 2
            screen.slide(screen.stage.x(BAR), y, minOf(y + step + lost, BAR_ROWS.last))
            // The page before was read in the meantime
            if (pages.last().value().isEnd) break
            val next = still(picture)
            if (next === picture) break
            picture = next
            pages += picture.read()
            picture.bar()?.let { lost = (lost + step - (it.first - bar.first)).coerceIn(0, MOST_LOST) }
        }

        return reading(head, pages)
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
            for (page in pages) {
                val seen = page.value()
                sheet.add(seen.page)
                if (seen.cards != null && AccountValue.CommandCodes in values) {
                    sheet.codes = codes().read(seen.picture, seen.cards)
                }
            }

            sheet
        },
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
        val shift = stage.shift(Side.Right)
        var different = 0
        var all = 0
        for (y in BOX_Y step GRID) {
            for (x in BOX_X step GRID) {
                val (column, row) = ((x + shift) * scale).toInt() to (y * scale).toInt()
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
        const val MOST_LOST = 12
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
