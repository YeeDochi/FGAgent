package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.AreaAxis
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.round
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * A name on the screen, of which it can be asked how well other names fit it, letter by letter.
 *
 * @param ink how white each pixel is, 0 where there is no letter. The letters have to be as large as in the quest list at 720p
 * @param left where the ink begins, and [width] how wide it is
 */
internal class NameLine(
    private val letters: QuestLetters,
    private val ink: GrayImage,
    private val left: Int,
    val width: Int,
) {
    private val pictures = HashMap<Pair<Char, Int>, MatchTemplate>()
    private val fits = HashMap<Triple<Char, Int, Int>, Double>()

    fun score(name: String): Double {
        val natural = naturalWidth(name)
        if (abs(min(natural, MAX_WIDTH) - width) > max(WIDTH_OFF, WIDTH_SHARE_OFF * width)) return 0.0

        // Longer names are squeezed
        return fit(name, if (natural > MAX_WIDTH) min(width / natural, 1.0) else 1.0, left.toDouble())
    }

    /** @param from where its ink begins */
    private fun fit(name: String, squeeze: Double, from: Double): Double {
        var x = from - letters[name.first()].left * SIZE * squeeze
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

    /** How well [name] fits the end of the line, whatever stands before it */
    fun endScore(name: String): Double {
        val natural = naturalWidth(name)
        // How much the whole line is squeezed is not known. One that is only a pixel too short is not squeezed at all
        val widest = min((min(width, MAX_WIDTH.toInt()) + WIDTH_OFF) / natural, 1.0)

        return generateSequence(1.0) { it - SQUEEZE_STEP }.takeWhile { it >= MIN_SQUEEZE }.filter { it <= widest }
            .maxOfOrNull { fit(name, it, left + width - natural * it) } ?: 0.0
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

    companion object {
        /** The size of the letters in pixels */
        const val SIZE = 28 * 2 / 3.0

        /** Of a space, in parts of the size */
        const val SPACE = 0.36
        private const val MAX_WIDTH = 312.0

        /** Pixels around the ink of a letter */
        private const val EDGE = 2

        /** In a column or a row with a letter in it */
        const val MIN_INK = 50f
        private const val BORDER_X = 12
        private const val BORDER_Y = 2

        private const val WIDTH_OFF = 5.0
        private const val WIDTH_SHARE_OFF = 0.03

        /** How far a letter may be off. One more or less than the letter before */
        private const val SLACK = 3
        private const val SQUEEZE_STEP = 0.04

        /** Of the longest names */
        private const val MIN_SQUEEZE = 0.56

        /**
         * @param part with the name, and nothing else before it
         * @param gap wider than any space in a name. After that, there is something else
         * @param minInk that a letter has in each of its columns, and nothing else
         * @return `null` if there is no ink
         */
        fun of(letters: QuestLetters, part: GrayImage, gap: Int, minInk: Float = MIN_INK): NameLine? {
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
                (0 until rows).any { ink[x, it] >= minInk }
            }.ifEmpty { return null }
            val end = used.zipWithNext().firstOrNull { (x, next) -> next - x > gap }?.first ?: used.last()

            return NameLine(letters, ink, used.first(), end - used.first() + 1)
        }
    }
}
