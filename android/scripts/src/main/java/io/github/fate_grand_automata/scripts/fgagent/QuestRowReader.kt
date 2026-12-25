package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.AreaAxis
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HsvCrop
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import java.nio.ByteBuffer
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * What the row of the next quest says.
 *
 * @param battles that can come now, usually one. Empty if the story goes on without a battle
 * @param phase from 1. `null` if it isn't clear how many battles of the quest are won
 */
class NextQuest(val name: String, val battles: List<StoryBattle>, val phase: Int?) {
    override fun toString() = listOfNotNull(name, phase).joinToString(" ")
}

/**
 * Small pictures of all letters in the names of the story quests, from `python -m harness.port_menus letters` in FGAgent.
 *
 * @throws IllegalArgumentException if the file is something else
 */
class QuestLetters(file: ByteArray) {
    /**
     * @param left from the start of the letter to that of its ink, in parts of its size
     * @param ink the width of the ink
     */
    internal class Letter(val picture: GrayImage, val left: Double, val ink: Double, val advance: Double)

    private val letters: Map<Char, Letter>

    init {
        val data = ByteBuffer.wrap(file)
        require(
            file.size > MAGIC.length + 3 && MAGIC.all {
                data.get().toInt() == it.code
            },
        ) { "This is no file with letters" }
        val count = data.short.toInt()
        val height = data.get().toInt()
        letters = (0 until count).associate {
            val char = data.char
            val (left, ink, advance) = List(3) { data.float.toDouble() }
            val width = data.get().toInt()

            char to
                Letter(
                    GrayImage(
                        width,
                        height,
                        FloatArray(width * height) {
                            (data.get().toInt() and 0xFF).toFloat()
                        },
                    ),
                    left,
                    ink,
                    advance,
                )
        }
    }

    internal operator fun get(char: Char) = letters.getValue(char)

    internal fun hasAll(name: String) = name.all { it == ' ' || it in letters }

    private companion object {
        const val MAGIC = "LTRS"
    }
}

/**
 * Reads which story quest is the next one: its name in the quest list, and how many of its battles are won already.
 *
 * There are only as many names as the story has, so this doesn't read letters: it asks for each name how well it fits, letter
 * by letter. This is a port of `harness/quest_row.py` in FGAgent, and both have to read the same. All screens are the game
 * area at 720p, in color.
 */
class QuestRowReader(private val letters: QuestLetters, battles: List<StoryBattle>) {
    private val quests = battles.groupBy { it.name }

    /**
     * @param at where to tap for the quest
     * @return `null` if it isn't one of those that are known
     */
    fun read(screen: Pixels, at: Location): NextQuest? {
        val row = steady(screen, at) ?: return null
        val names = names(screen, row).ifEmpty { return null }
        val battles = names.flatMap(quests::getValue)
        val phases = battles.map { it.phases }.distinct().singleOrNull()
        val won = phases?.let { won(screen, row, it) }?.takeIf { it < phases }
        val name = names.joinToString(" / ")

        return if (won !=
            null
        ) {
            NextQuest(name, battles.filter { it.phase == won + 1 }, won + 1)
        } else {
            NextQuest(name, battles, null)
        }
    }

    /**
     * Where the mark says to tap when it is in the middle of its way, by the line with the name. It swings up and down by a
     * third of the row, and everything else here is measured from where the row is.
     *
     * @return `null` if there is no line
     */
    internal fun steady(screen: Pixels, at: Location): Location? {
        val ink = ink(screen, at, AROUND) ?: return null
        val isUsed = (0..ink.height).map { y -> y < ink.height && (0 until ink.width).any { ink[it, y] >= MIN_INK } }
        val rows = isUsed.indices.filter { isUsed[it] }.ifEmpty { return null }
        val lines = mutableListOf(rows.first()..rows.first())
        for (row in rows.drop(1)) {
            if (row - lines.last().last >
                ROW_GAP
            ) {
                lines += row..row
            } else {
                lines += lines.removeAt(lines.lastIndex).first..row
            }
        }
        // What touches the upper end is a label above the row
        val line = lines.firstOrNull { it.first > 0 && it.count() in ROWS } ?: return null
        val middle = at.y + AROUND.y + (line.first + line.last + 1) / 2.0 / SCRIPT_TO_IMAGE

        return Location(at.x, (middle - NAME.y - NAME.height / 2).round())
    }

    // -- the name ---------------------------------------------------------------------------------

    /** More than one if they look too much alike */
    private fun names(screen: Pixels, at: Location): List<String> {
        val found = scores(screen, at)
        val best = found.firstOrNull()?.second ?: return emptyList()

        return found.filter { (_, score) -> score >= max(MIN_SCORE, best - MIN_LEAD) }.map { it.first }
    }

    /** How well each name fits, the best first */
    internal fun scores(screen: Pixels, at: Location): List<Pair<String, Double>> {
        val line = line(screen, at) ?: return emptyList()

        return quests.keys.filter(letters::hasAll).map { it to line.score(it) }
            .sortedWith(compareByDescending<Pair<String, Double>> { it.second }.thenByDescending { it.first })
    }

    /** The letters are white and the row has a strong color, so its darkest channel shows only them. */
    private fun ink(screen: Pixels, at: Location, area: HudArea): GrayImage? {
        val x = ((at.x + area.x) * SCRIPT_TO_IMAGE).round()
        val y = ((at.y + area.y) * SCRIPT_TO_IMAGE).round()
        val left = max(x, 0)
        val top = max(y, 0)
        val width = min(x + (area.width * SCRIPT_TO_IMAGE).round(), screen.width) - left
        val height = min(y + (area.height * SCRIPT_TO_IMAGE).round(), screen.height) - top
        if (width <= 0 || height <= 0) return null

        return GrayImage(
            width,
            height,
            FloatArray(width * height) { i ->
                max((0..2).minOf { c -> screen[left + i % width, top + i / width, c] } - FLOOR, 0).toFloat()
            },
        )
    }

    /** @param at see [steady] */
    private fun line(screen: Pixels, at: Location): Line? {
        val part = ink(screen, at, NAME) ?: return null
        val columns = part.width + 2 * BORDER_X
        val rows = part.height + 2 * BORDER_Y
        val ink = GrayImage(
            columns,
            rows,
            FloatArray(columns * rows) {
                val x = it % columns - BORDER_X
                val y = it / columns - BORDER_Y
                if (x in 0 until part.width && y in 0 until part.height) part[x, y] else 0f
            },
        )
        val used = (0 until columns).filter { x ->
            (0 until rows).any { ink[x, it] >= MIN_INK }
        }.ifEmpty { return null }
        // After a wide space, there is something else
        val end = used.zipWithNext().firstOrNull { (x, next) -> next - x > GAP }?.first ?: used.last()

        return Line(ink, used.first(), end - used.first() + 1)
    }

    /** The name on the screen */
    private inner class Line(private val ink: GrayImage, private val left: Int, private val width: Int) {
        private val pictures = HashMap<Pair<Char, Int>, MatchTemplate>()
        private val fits = HashMap<Triple<Char, Int, Int>, Double>()

        fun score(name: String): Double {
            val natural = naturalWidth(name)
            if (abs(min(natural, MAX_WIDTH) - width) > max(WIDTH_OFF, WIDTH_SHARE_OFF * width)) return 0.0

            // Longer names are squeezed
            val squeeze = if (natural > MAX_WIDTH) min(width / natural, 1.0) else 1.0
            var x = left - letters[name.first()].left * SIZE * squeeze
            var best = DoubleArray(2 * SLACK + 1)
            var total = 0.0
            for (char in name) {
                if (char == ' ') {
                    x += SPACE * SIZE * squeeze
                    continue
                }
                val letter = letters[char]
                val at = (x + (letter.left * SIZE - EDGE) * squeeze).round()
                val before = best
                best = DoubleArray(before.size) { i ->
                    (max(i - 1, 0)..min(i + 1, before.size - 1)).maxOf(before::get) +
                        fit(char, squeeze, at + i - SLACK) * letter.ink
                }
                total += letter.ink
                x += letter.advance * SIZE * squeeze
            }

            return best.max() / total
        }

        /** Of the ink, if nothing is squeezed */
        private fun naturalWidth(name: String): Double {
            val first = letters[name.first()]
            val last = letters[name.last()]
            val advance = name.sumOf { if (it == ' ') SPACE else letters[it].advance }

            return (advance - first.left - (last.advance - last.left - last.ink)) * SIZE
        }

        /** How well a letter fits at [x], at any height */
        private fun fit(char: Char, squeeze: Double, x: Int): Double {
            val step = (squeeze / SQUEEZE_STEP).round()
            val picture = pictures.getOrPut(char to step) {
                MatchTemplate(letters[char].picture.squeezed(step * SQUEEZE_STEP))
            }
            if (x !in 0..ink.width - picture.width) return -1.0

            return fits.getOrPut(Triple(char, step, x)) { picture.findIn(ink, x..x)?.score ?: 0.0 }
        }

        private fun GrayImage.squeezed(share: Double): GrayImage {
            val new = max((width * share).round(), 3)
            if (new == width) return this
            val columns = AreaAxis(new, 0.0, width / new.toDouble(), width)

            return GrayImage(
                new,
                height,
                FloatArray(new * height) { i ->
                    columns.mean(i % new) { this[it, i / new].toDouble() }.toFloat()
                },
            )
        }
    }

    // -- the progress -----------------------------------------------------------------------------

    /** How many of the battles are won, or `null` if there are not [total] arrows */
    internal fun won(screen: Pixels, at: Location, total: Int): Int? {
        val area = HsvCrop(screen, HudArea(at.x + PROGRESS.x, at.y + PROGRESS.y, PROGRESS.width, PROGRESS.height))
        if (area.width <= 0 || area.height <= 0) return null
        val isBlue = area.columns { if (area.h[it] in WON_HUE && area.s[it] >= WON_SATURATION) 1 else 0 }
        val isGray = area.columns {
            if (area.v[it] < DARK &&
                !(area.h[it] in WON_HUE && area.s[it] >= WON_SATURATION)
            ) {
                1
            } else {
                0
            }
        }
        val (won, left) = listOf(isBlue, isGray).map { columns ->
            arrows(columns.map { column -> column.all { it == 1 } })
        }

        return won.size.takeIf {
            it + left.size == min(total, ROOM) &&
                (won.isEmpty() || left.isEmpty() || won.last() < left.first())
        }
    }

    /** Where they start */
    private fun arrows(columns: List<Boolean>): List<Int> {
        val found = mutableListOf<Int>()
        var start = 0
        for (i in 0..columns.size) {
            if (columns.getOrElse(i) { false }) continue
            if (i - start >= MIN_ARROW) found += start
            start = i + 1
        }

        return found
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5

        // From where to tap for the quest, in script coordinates. See [steady]
        val NAME = HudArea(155.0, -157.0, 706.0, 56.0)

        /** Through the points of the arrows. There is one for each battle of the quest. */
        val PROGRESS = HudArea(436.0, 10.0, 372.0, 10.0)

        /** Has all of the name wherever the mark is, and the end of a label above it */
        val AROUND = HudArea(155.0, -175.0, 706.0, 85.0)

        // The size of the letters in pixels, and of a space in parts of it
        const val SIZE = 28 * 2 / 3.0
        const val SPACE = 0.36
        const val MAX_WIDTH = 312.0

        /** Pixels around the ink of a letter */
        const val EDGE = 2

        const val FLOOR = 50
        const val MIN_INK = 50f

        /** Pixels of a line of letters, and of a gap inside of it */
        val ROWS = 10..25
        const val ROW_GAP = 3
        const val GAP = 27
        const val BORDER_X = 12
        const val BORDER_Y = 2

        const val WIDTH_OFF = 5.0
        const val WIDTH_SHARE_OFF = 0.03

        /** How far a letter may be off. One more or less than the letter before */
        const val SLACK = 3
        const val SQUEEZE_STEP = 0.04

        // See `quest_row.py`
        const val MIN_SCORE = 0.70
        const val MIN_LEAD = 0.008

        const val MIN_ARROW = 6

        /** A chest covers the arrows after them. */
        const val ROOM = 7
        val WON_HUE = 95..115
        const val WON_SATURATION = 110
        const val DARK = 150
    }
}
