package io.github.fate_grand_automata.scripts.hud

import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/** Templates of one size for normalized cross-correlation, of which only the visible part counts. */
internal class Glyphs(images: List<GrayImage>, rows: IntRange? = null, columns: IntRange? = null) {
    val width = images[0].width
    private val height = images[0].height
    private val templates = images.map { Template(it, rows ?: 0 until height, columns ?: 0 until width) }

    class Match(val score: Double, val x: Int)

    private class Template(image: GrayImage, rows: IntRange, columns: IntRange) {
        val xs: IntArray
        val ys: IntArray
        val kernel: DoubleArray

        init {
            val visible = rows.flatMap { y -> columns.map { x -> x to y } }
                .filter { (x, y) -> image[x, y] > 0 }
            xs = visible.map { it.first }.toIntArray()
            ys = visible.map { it.second }.toIntArray()

            val mean = visible.sumOf { (x, y) -> image[x, y].toDouble() } / visible.size
            val centered = visible.map { (x, y) -> image[x, y] - mean }
            val norm = sqrt(centered.sumOf { it * it })
            kernel = centered.map { it / norm }.toDoubleArray()
        }

        fun score(strip: GrayImage, left: Int, top: Int): Double {
            var product = 0.0
            var sum = 0.0
            var squares = 0.0
            for (i in kernel.indices) {
                val value = strip[left + xs[i], top + ys[i]].toDouble()
                product += value * kernel[i]
                sum += value
                squares += value * value
            }

            val mean = sum / kernel.size
            val variance = squares / kernel.size - mean * mean

            // The floor keeps noise on an even background from looking like a faint character
            return product / sqrt(max(variance, 100.0) * kernel.size)
        }
    }

    /** The best place for every template with its center near [x], [y]. */
    fun match(strip: GrayImage, x: Double, y: Double): List<Match> {
        val firstX = max(x.round() - SLACK_X - width / 2, 0)
        val firstY = max(y.round() - SLACK_Y - height / 2, 0)
        val lastX = min(x.round() + SLACK_X + width / 2 + 1, strip.width) - width
        val lastY = min(y.round() + SLACK_Y + height / 2 + 1, strip.height) - height

        if (lastX < firstX || lastY < firstY) {
            return templates.map { Match(0.0, x.toInt()) }
        }

        return templates.map { template ->
            var best = Match(Double.NEGATIVE_INFINITY, 0)
            for (top in firstY..lastY) {
                for (left in firstX..lastX) {
                    val score = template.score(strip, left, top)
                    if (score > best.score) {
                        best = Match(score, left + width / 2)
                    }
                }
            }

            best
        }
    }

    private companion object {
        // How far off a character may be
        const val SLACK_X = 2
        const val SLACK_Y = 3
    }
}
