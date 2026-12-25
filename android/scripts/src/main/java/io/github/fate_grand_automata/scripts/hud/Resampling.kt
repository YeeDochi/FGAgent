package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/**
 * The part of an axis that each of [size] equal cells covers. The first cell starts at [start], which can be between two
 * pixels.
 */
internal class AreaAxis(size: Int, start: Double, cell: Double, length: Int) {
    private val first = IntArray(size)
    private val shares = Array(size) { i ->
        val from = start + i * cell
        val to = from + cell
        first[i] = floor(from + EPSILON).toInt()

        DoubleArray(max(floor(to - EPSILON).toInt() - first[i] + 1, 1)) { k ->
            (min(to, first[i] + k + 1.0) - max(from, (first[i] + k).toDouble())) / cell
        }
    }
    private val last = length - 1

    /** The mean of what the cell covers */
    inline fun mean(i: Int, value: (Int) -> Double): Double {
        var sum = 0.0
        for (k in shares[i].indices) sum += shares[i][k] * value((first[i] + k).coerceIn(0, last))

        return sum
    }

    private companion object {
        const val EPSILON = 1e-9
    }
}

/** Same as OpenCV's `resize` with `INTER_AREA`. */
internal fun GrayImage.resizeArea(newWidth: Int, newHeight: Int): GrayImage {
    val columns = AreaAxis(newWidth, 0.0, width / newWidth.toDouble(), width)
    val rows = AreaAxis(newHeight, 0.0, height / newHeight.toDouble(), height)

    return GrayImage(
        newWidth,
        newHeight,
        FloatArray(newWidth * newHeight) { i ->
            rows.mean(i / newWidth) { y -> columns.mean(i % newWidth) { x -> get(x, y).toDouble() } }
                .round().coerceIn(0, 255).toFloat()
        },
    )
}

/**
 * A part of the picture at another size.
 *
 * @param left the middle of the first pixel, which can be between two pixels of this picture
 * @param step how far it is from one pixel to the next
 */
internal fun GrayImage.sample(left: Double, top: Double, step: Double, newWidth: Int, newHeight: Int) = GrayImage(
    newWidth,
    newHeight,
    FloatArray(newWidth * newHeight) { i ->
        val x = left + step * (i % newWidth)
        val y = top + step * (i / newWidth)
        val x0 = floor(x).toInt()
        val y0 = floor(y).toInt()
        val right = x - x0
        val low = y - y0

        fun at(x: Int, y: Int) = get(x.coerceIn(0, width - 1), y.coerceIn(0, height - 1))

        (
            (at(x0, y0) * (1 - right) + at(x0 + 1, y0) * right) * (1 - low) +
                (at(x0, y0 + 1) * (1 - right) + at(x0 + 1, y0 + 1) * right) * low
            ).toFloat()
    },
)

/**
 * A part of a picture at another size, with the weights of OpenCV's `INTER_CUBIC`. For the same size or a larger one.
 *
 * @param left the middle of the first pixel, which can be between two pixels of the old picture
 * @param step how far it is from one pixel to the next
 */
internal class CubicSample(
    left: Double,
    top: Double,
    step: Double,
    private val newWidth: Int,
    private val newHeight: Int,
) {
    private class Axis(start: Double, step: Double, size: Int) {
        val first = IntArray(size)
        val weights = Array(size) { i ->
            val place = start + step * i
            val before = floor(place).toInt()
            first[i] = before - 1

            weightsFor((place - before).toFloat())
        }

        private fun weightsFor(x: Float): FloatArray {
            val a = -0.75f
            val first = ((a * (x + 1) - 5 * a) * (x + 1) + 8 * a) * (x + 1) - 4 * a
            val second = ((a + 2) * x - (a + 3)) * x * x + 1
            val third = ((a + 2) * (1 - x) - (a + 3)) * (1 - x) * (1 - x) + 1

            return floatArrayOf(first, second, third, 1 - first - second - third)
        }
    }

    private val columns = Axis(left, step, newWidth)
    private val rows = Axis(top, step, newHeight)

    /** @param value of the old picture, whose size is [width] and [height] */
    private inline fun of(width: Int, height: Int, value: (x: Int, y: Int) -> Float): GrayImage {
        val firstRow = rows.first.first()
        val stretched = Array(rows.first.last() + 4 - firstRow) { row ->
            val y = (firstRow + row).coerceIn(0, height - 1)

            FloatArray(newWidth) { x ->
                val weights = columns.weights[x]
                val from = columns.first[x]
                var sum = 0f
                for (k in 0..3) sum += weights[k] * value((from + k).coerceIn(0, width - 1), y)

                sum
            }
        }

        return GrayImage(
            newWidth,
            newHeight,
            FloatArray(newWidth * newHeight) { i ->
                val x = i % newWidth
                val weights = rows.weights[i / newWidth]
                val from = rows.first[i / newWidth] - firstRow
                var sum = 0f
                for (k in 0..3) sum += weights[k] * stretched[from + k][x]

                floor(sum + 0.5f).coerceIn(0f, 255f)
            },
        )
    }

    fun of(image: GrayImage) = of(image.width, image.height) { x, y -> image[x, y] }
    fun of(pixels: Pixels, channel: Int) = of(pixels.width, pixels.height) { x, y -> pixels[x, y, channel].toFloat() }
}
