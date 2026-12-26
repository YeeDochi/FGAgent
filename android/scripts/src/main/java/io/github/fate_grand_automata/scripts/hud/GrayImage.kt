package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.floor
import kotlin.math.round

/**
 * A region in script coordinates (1440p) with fractions. The digits of the battle screen are small enough that
 * the rounding of [io.github.lib_automata.Region] would matter.
 */
data class HudArea(val x: Double, val y: Double, val width: Double, val height: Double)

/** Rounds .5 to the even number like Python, so both readers look at the same pixels. */
internal fun Double.round() = round(this).toInt()

internal class GrayImage(val width: Int, val height: Int, val values: FloatArray) {
    operator fun get(x: Int, y: Int) = values[y * width + x]

    /** Same as OpenCV's `resize` with `INTER_CUBIC`. */
    fun resizeCubic(newWidth: Int, newHeight: Int): GrayImage {
        if (newWidth == width && newHeight == height) {
            return this
        }

        val columns = CubicAxis(width, newWidth)
        val rows = CubicAxis(height, newHeight)
        val stretched = Array(height) { y ->
            DoubleArray(newWidth) { x -> columns.sum(x) { get(it, y).toDouble() } }
        }

        return GrayImage(
            newWidth,
            newHeight,
            FloatArray(newWidth * newHeight) { i ->
                rows.sum(i / newWidth) { stretched[it][i % newWidth] }.round().coerceIn(0, 255).toFloat()
            },
        )
    }

    /** Which pixels of the old axis a pixel of the new one is made of, and how much of each. */
    private class CubicAxis(private val size: Int, newSize: Int) {
        private val scale = size / newSize.toDouble()
        private val first = IntArray(newSize)
        private val weights = Array(newSize) { i ->
            val center = (i + 0.5) * scale - 0.5
            val before = floor(center).toInt()
            first[i] = before - 1

            weightsFor(center - before)
        }

        inline fun sum(i: Int, value: (Int) -> Double): Double {
            var sum = 0.0
            for (k in 0..3) {
                sum += weights[i][k] * value((first[i] + k).coerceIn(0, size - 1))
            }

            return sum
        }

        private fun weightsFor(x: Double): DoubleArray {
            val a = -0.75
            val first = ((a * (x + 1) - 5 * a) * (x + 1) + 8 * a) * (x + 1) - 4 * a
            val second = ((a + 2) * x - (a + 3)) * x * x + 1
            val third = ((a + 2) * (1 - x) - (a + 3)) * (1 - x) * (1 - x) + 1

            // OpenCV calculates with steps of 1/2048
            return doubleArrayOf(first, second, third, 1 - first - second - third)
                .map { (it * 2048).round() / 2048.0 }
                .toDoubleArray()
        }
    }

    companion object {
        fun of(pixels: Pixels) = of(pixels, 0, 0, pixels.width, pixels.height)

        /** Same as OpenCV's `cvtColor` with `COLOR_BGR2GRAY`. */
        fun of(pixels: Pixels, left: Int, top: Int, width: Int, height: Int) = GrayImage(
            width,
            height,
            FloatArray(width * height) { i ->
                val x = left + i % width
                val y = top + i / width

                if (pixels.channels == 1) {
                    pixels[x, y].toFloat()
                } else {
                    ((pixels[x, y, 0] * 3735 + pixels[x, y, 1] * 19235 + pixels[x, y, 2] * 9798 + 16384) shr 15)
                        .toFloat()
                }
            },
        )
    }
}
