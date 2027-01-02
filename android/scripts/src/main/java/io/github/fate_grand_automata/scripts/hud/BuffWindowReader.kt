package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor

/**
 * One line of the window.
 *
 * @param icon `null` if it isn't known
 * @param turns that are left, `null` = no limit
 * @param times that are left, `null` = no limit
 */
data class SeenBuff(val icon: BuffIcon?, val turns: Int?, val times: Int?) {
    override fun toString() = "${icon ?: "?"}" + (turns?.let { " ${it}T" } ?: "") + (times?.let { " ${it}x" } ?: "")
}

/**
 * Reads the windows that list the buffs of a unit, one below the other: a long touch on an enemy opens one, and that with the
 * details of an ally has a tab with the same list.
 *
 * @param words the digits "0" to "9", "title" over the list, "turn" in front of the turns and "times" behind the uses, for a
 * screen that is 720 high
 */
class BuffWindowReader(
    private val icons: BuffIconReader,
    words: Map<String, Pixels>,
    private val layout: Layout = Layout.KOREAN,
) {
    /**
     * What is at another place on each server.
     *
     * @param texts "턴 3" and below it "횟수 1회", which both end on the right
     * @param atk the left ends of the digits of the ATK from the right, with a comma after the third one, from the middle of the screen
     * @param atkName the last letter of "ATK"
     */
    class Layout internal constructor(
        internal val texts: IntRange,
        internal val atk: List<Int>,
        internal val atkName: Int,
    ) {
        companion object {
            val KOREAN = Layout(920..1023, listOf(393, 379, 365, 345, 331, 317), 290)

            /** Its digits are wider. Measured on three windows on 2027-01-01 */
            val JAPANESE = Layout(908..1023, listOf(390, 373, 355, 330, 313), 290)
        }
    }

    /**
     * Where the list is, in pixels at 720p. On longer screens it is in the middle, too.
     *
     * @param left of the icons
     * @param iconY how far their upper end is below that of the text beside them
     * @param rows what is in view of the list
     * @param icons so many in the row on the battle screen were seen to be all that the list has. Nobody knows how many fit in.
     */
    enum class Place(
        internal val left: Double,
        internal val iconY: Double,
        internal val size: Double,
        val rows: IntRange,
        internal val icons: Int,
    ) {
        Ally(256.0, -3.33, 60.0, 168..666, icons = 6),
        Enemy(258.67, -1.33, 55.1, 225..586, icons = 10),
    }

    /**
     * What is in view. The rows are [PITCH] apart.
     *
     * @param first where the text of the first of the [buffs] begins
     */
    data class Page(val buffs: List<SeenBuff>, val first: Int, internal val place: Place) {
        /** There may be more below, because no other one would fit in */
        val isFull get() = first + buffs.size * PITCH + place.iconY + place.size > place.rows.last
    }

    private val digits = (0..9).map { MatchTemplate(GrayImage.of(words.getValue("$it"))) }
    private val title = MatchTemplate(GrayImage.of(words.getValue("title")))
    private val turn = MatchTemplate(GrayImage.of(words.getValue("turn")))
    private val times = MatchTemplate(GrayImage.of(words.getValue("times")))

    /** Whether the list is open. @param screen the game area at 720p, in color */
    fun isOpen(screen: Pixels, place: Place): Boolean {
        val area = GrayImage.of(screen, screen.width / 2 - 130, place.rows.first - TITLE_HEIGHT, 260, TITLE_HEIGHT)

        return (title.findIn(area)?.score ?: 0.0) >= MIN_TITLE
    }

    /** @return `null` if something can't be read. An open window without any buffs is an empty page. */
    fun read(screen: Pixels, place: Place): Page? {
        val shift = (screen.width - WIDTH) / 2
        val first = firstRow(screen, place, shift) ?: return Page(emptyList(), place.rows.first, place)
        val rows = generateSequence(first) { it + PITCH }
            .takeWhile { it + place.iconY + place.size <= place.rows.last && hasText(screen, shift, it) }
        val buffs = mutableListOf<SeenBuff>()
        for (y in rows) {
            val texts = GrayImage.of(screen, layout.texts.first + shift, y - SLACK, layout.texts.count(), ROW_TEXT)
            val turnAt = turn.findIn(texts, tops = 0..2 * SLACK)?.takeIf { it.score >= MIN_WORD }
            // "回数 1回" has the same letter at both ends
            val timesAt = times.findIn(
                texts,
                texts.width / 2..texts.width - times.width,
                LINE - SLACK..texts.height - times.height,
            )?.takeIf { it.score >= MIN_WORD }

            buffs += SeenBuff(
                icons.at(screen, place.left + shift, y + place.iconY, place.size),
                turns = turnAt?.let { number(texts, it.x + turn.width until texts.width, it.y) ?: return null },
                times = timesAt?.let { number(texts, it.x - 3 * digits[0].width until it.x, it.y) ?: return null },
            )
        }

        return Page(buffs, first, place)
    }

    /** The first row that isn't cut off. `null` = nothing is listed */
    private fun firstRow(screen: Pixels, place: Place, shift: Int): Int? {
        val tops =
            ceil(place.rows.first - place.iconY).toInt()..floor(place.rows.last - place.iconY - place.size).toInt()
        for (y in linesIn(screen, layout.texts, shift, tops)) {
            val line = GrayImage.of(
                screen,
                layout.texts.first + shift,
                y - SLACK,
                layout.texts.count(),
                turn.height + 2 * SLACK,
            )
            val found = turn.findIn(line)?.takeIf { it.score >= MIN_WORD } ?: continue

            return firstOf(y - SLACK + found.y, place)
        }

        // Buffs without an end only have an icon and a name. The icon is also found a pixel above and below its place.
        for (y in linesIn(screen, NAMES_X, shift, tops)) {
            val hits = (y - SLACK..y + SLACK).filter {
                icons.at(screen, place.left + shift, it + place.iconY, place.size) != null
            }
            if (hits.isNotEmpty()) return firstOf(hits[hits.size / 2], place)
        }

        return null
    }

    /**
     * The ATK in the corner of the window over an ally, which is the same on both of its tabs. It is that of the battle, with Fous and
     * the Craft Essence, but without buffs.
     *
     * @return `null` if it can't be read
     */
    fun atk(screen: Pixels): Int? {
        val middle = screen.width / 2
        val row = GrayImage.of(screen, middle + ATK_X.first, ATK_Y - SLACK, ATK_X.count(), digits[0].height + 2 * SLACK)
        fun isDark(x: Int) = (0 until row.height).none { y ->
            (0 until digits[0].width).any { row[x - ATK_X.first + it, y] > BRIGHT }
        }

        // It ends on the right. Nothing is between it and its name
        val length = layout.atk.takeWhile { !isDark(it) }.size
        if (length == 0 || !layout.atk.drop(length).all(::isDark) || isDark(layout.atkName)) return null

        val read = layout.atk.take(length).map { place ->
            val x = place - ATK_X.first
            val found = digits.map { it.findIn(row, x - SLACK..x + SLACK, 0..2 * SLACK)?.score ?: 0.0 }
            found.indices.maxBy { found[it] }.takeIf { found[it] >= MIN_ATK } ?: return null
        }

        return read.reversed().joinToString("").toInt()
    }

    /** Where lines of bright letters begin in [xs], from the top. The words were cut out with a little room above them. */
    private fun linesIn(screen: Pixels, xs: IntRange, shift: Int, ys: IntRange): List<Int> {
        val area = GrayImage.of(screen, xs.first + shift, ys.first, xs.count(), ys.count() + SLACK)
        val isBright = (0 until area.height).map { y -> (0 until area.width).any { area[it, y] > BRIGHT } }

        return isBright.indices.filter { isBright[it] && (it == 0 || !isBright[it - 1]) }.map { ys.first + it - ROOM }
    }

    /** The highest row that is in view if there is one at [y] */
    private fun firstOf(y: Int, place: Place): Int {
        var top = y
        while (top + place.iconY < place.rows.first) top += PITCH
        while (top - PITCH + place.iconY >= place.rows.first) top -= PITCH
        return top
    }

    /** The name. What lies behind the window is dark. */
    private fun hasText(screen: Pixels, shift: Int, y: Int) =
        GrayImage.of(screen, NAMES_X.first + shift, y, NAMES_X.count(), turn.height).values.count { it > BRIGHT } >=
            LEAST_TEXT

    /** The digits in the columns [xs]. `null` if there are none. */
    private fun number(image: GrayImage, xs: IntRange, top: Int): Int? {
        val tops = (top - SLACK).coerceAtLeast(0)..(top + SLACK).coerceAtMost(image.height - digits[0].height)
        val found = mutableListOf<Triple<Int, Int, Double>>()
        for ((digit, template) in digits.withIndex()) {
            for (x in xs.first.coerceAtLeast(0) - 2..xs.last + 3 - template.width) {
                if (x !in 0..image.width - template.width) continue
                val score = template.findIn(image, x..x, tops)?.score ?: continue
                if (score >= MIN_DIGIT) found += Triple(x, digit, score)
            }
        }
        val best = mutableListOf<Triple<Int, Int, Double>>()
        for (one in found.sortedByDescending { it.third }) {
            if (best.none { abs(it.first - one.first) < digits[0].width / 2 }) best += one
        }

        return best.sortedBy { it.first }.joinToString("") { "${it.second}" }.toIntOrNull()
    }

    /**
     * All pages together.
     *
     * Each time the list has to move by less than a row. Then the place of the rows says exactly how far it was, even if many
     * buffs are the same.
     */
    class Pages(first: Page) {
        private val rows = first.buffs.toMutableList()
        private var last = first

        /** How many rows of the list are above the last page */
        private var above = 0
        val buffs: List<SeenBuff> get() = rows

        /** Whether these [icons] of the battle screen are all here, so that nothing can be further down */
        fun hasAll(icons: List<BuffIcon>) = icons.size in 1..last.place.icons &&
            rows.mapNotNull { it.icon }.groupingBy { it }.eachCount() == icons.groupingBy { it }.eachCount()

        /** @return whether the list has moved. `null` if the pages don't fit together. */
        fun add(page: Page): Boolean? {
            val moved = (last.first - page.first).mod(PITCH).let { if (it > PITCH - SLACK) 0 else it }
            // A row has left the view if the first one is further down now
            if (moved > 0 && page.first > last.first) above++
            last = page
            for ((i, buff) in page.buffs.withIndex()) {
                when {
                    above + i < rows.size -> if (rows[above + i] != buff) return null
                    above + i == rows.size -> rows += buff
                }
            }

            return moved > 0
        }
    }

    companion object {
        /** From one row to the next */
        const val PITCH = 100
        private const val WIDTH = 1280
        private const val TITLE_HEIGHT = 56

        // Where the names begin
        private val NAMES_X = 334..500

        /** Of both lines, and how far the second one is below the first */
        private const val ROW_TEXT = 64
        private const val LINE = 31
        private const val SLACK = 3
        private const val ROOM = 2

        // Of the ATK, from the middle of the screen
        private const val ATK_Y = 70
        private val ATK_X = 285..412

        // Letters have up to 255. The pictures behind the window had up to 95
        private const val BRIGHT = 150
        private const val LEAST_TEXT = 20

        // The right ones had 0.94 or more, others up to 0.65
        private const val MIN_WORD = 0.8
        private const val MIN_TITLE = 0.8

        /** The right one had 0.92 or more, others up to 0.75 */
        private const val MIN_DIGIT = 0.85

        /** Of the ATK. The right one had 0.86 or more in five windows, others up to 0.74 */
        private const val MIN_ATK = 0.8
    }
}
