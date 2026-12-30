package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.sqrt

/**
 * A picture in gray or in colour that is only compared where it isn't black, as OpenCV's `TM_CCOEFF_NORMED` does it with a mask.
 *
 * @param step only every [step]th of its pixels, for a first look
 * @param isSeen whether a pixel can be seen where this is looked for, or something else covers it there
 */
internal class MaskedTemplate(picture: Pixels, step: Int = 1, isSeen: (x: Int, y: Int) -> Boolean = { _, _ -> true }) {
    class Found(val x: Int, val y: Int, val score: Double)

    private val xs: IntArray
    private val ys: IntArray

    /** By channel */
    private val kernels: List<FloatArray>

    init {
        val channels = 0 until picture.channels
        val places = (0 until picture.width * picture.height).map { it % picture.width to it / picture.width }
            .filter { (x, y) -> channels.any { picture[x, y, it] > 0 } && isSeen(x, y) }
            .filterIndexed { i, _ -> i % step == 0 }
        xs = places.map { it.first }.toIntArray()
        ys = places.map { it.second }.toIntArray()
        val centered = channels.map { c ->
            val values = places.map { (x, y) -> picture[x, y, c] }
            val mean = values.average()
            values.map { it - mean }
        }
        val norm = sqrt(centered.sumOf { channel -> channel.sumOf { it * it } })
        kernels = centered.map { channel -> FloatArray(channel.size) { (channel[it] / norm).toFloat() } }
    }

    /** The place in [image] that is most like it, with its upper left corner in [columns] and [rows]. @param image by channel */
    fun find(image: List<GrayImage>, columns: IntProgression, rows: IntProgression): Found {
        var best = Found(columns.first, rows.first, 0.0)
        for (top in rows) {
            for (left in columns) {
                val score = scoreAt(image, left, top)
                if (score > best.score) best = Found(left, top, score)
            }
        }

        return best
    }

    private fun scoreAt(image: List<GrayImage>, left: Int, top: Int): Double {
        var product = 0f
        var variance = 0.0
        for (c in kernels.indices) {
            val kernel = kernels[c]
            val channel = image[c]
            var sum = 0f
            var squares = 0f
            for (i in kernel.indices) {
                val value = channel[left + xs[i], top + ys[i]]
                product += value * kernel[i]
                sum += value
                squares += value * value
            }
            variance += squares - sum.toDouble() * sum / kernel.size
        }

        return if (variance > 1) product / sqrt(variance) else 0.0
    }
}
