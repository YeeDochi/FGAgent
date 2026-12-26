package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.CubicSample
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels

/** Where something goes on a screen that is longer than 16:9 */
enum class Side { Left, Middle, Right }

/**
 * A point of the menus on a screen of 1920x1080. That is the unit of everything in this package, because all of it was
 * measured at that size in FGAgent.
 */
data class Point(val x: Int, val y: Int, val side: Side = Side.Middle)

/**
 * How the menus stand on a screen that is 1080 pixels high. Measured at 2340x1080: what belongs to an edge stays the same
 * distance away from it, except that the edges are left free for cameras.
 */
class MenuStage(val width: Int) {
    val isWide = width > WIDTH + 2
    private val more = width - WIDTH

    fun shift(side: Side) = when {
        !isWide -> 0
        side == Side.Left -> INSET
        side == Side.Right -> more - INSET
        else -> more / 2
    }

    fun x(point: Point) = point.x + shift(point.side)

    companion object {
        const val WIDTH = 1920
        const val HEIGHT = 1080
        private const val INSET = 128
    }
}

/** A screenshot of any size, whose parts can be had as they would look on a screen that is 1080 pixels high. */
class MenuPicture(val screen: Pixels) {
    internal val scale = screen.height / MenuStage.HEIGHT.toDouble()
    val stage = MenuStage((screen.width / scale).round())
    internal val gray by lazy { GrayImage.of(screen) }

    /** The part with its upper left corner at [x] and [y] */
    internal fun crop(x: Int, y: Int, width: Int, height: Int): GrayImage {
        val left = x.coerceIn(0, stage.width)
        val top = y.coerceIn(0, MenuStage.HEIGHT)
        val right = (x + width).coerceIn(left, stage.width)
        val bottom = (y + height).coerceIn(top, MenuStage.HEIGHT)
        if (right == left || bottom == top) return GrayImage(0, 0, FloatArray(0))

        return CubicSample(
            (left + 0.5) * scale - 0.5,
            (top + 0.5) * scale - 0.5,
            scale,
            right - left,
            bottom - top,
        ).of(gray)
    }

    /** Of the area around a point, so that a shift by half a pixel makes no difference */
    internal fun brightness(x: Int, y: Int): Float {
        val left = ((x + 0.5) * scale).toInt()
        val top = ((y + 0.5) * scale).toInt()
        var sum = 0f
        for (dy in -2..2) {
            for (dx in -2..2) {
                sum +=
                    gray[(left + dx).coerceIn(0, gray.width - 1), (top + dy).coerceIn(0, gray.height - 1)]
            }
        }

        return sum / 25
    }

    /** The mean of blue, green and red, in a part around the middle [x] and [y] */
    internal fun color(xs: IntRange, ys: IntRange): DoubleArray {
        val sums = DoubleArray(3)
        val columns = scaled(xs, screen.width)
        val rows = scaled(ys, screen.height)
        for (y in rows) for (x in columns) for (c in 0..2) sums[c] += screen[x, y, c].toDouble()

        return DoubleArray(3) { sums[it] / (columns.count() * rows.count()) }
    }

    /** The mean of the darkest colour of each pixel: high only where it is white */
    internal fun whiteness(xs: IntRange, ys: IntRange): Double {
        val columns = scaled(xs, screen.width)
        val rows = scaled(ys, screen.height)

        return rows.sumOf { y -> columns.sumOf { x -> white(x, y) } } / (columns.count() * rows.count()).toDouble()
    }

    /** Hue, saturation and brightness of each pixel, as OpenCV has them */
    internal fun hsv(xs: IntRange, ys: IntRange): List<Triple<Int, Int, Int>> {
        val columns = scaled(xs, screen.width)

        return scaled(ys, screen.height)
            .flatMap { y -> columns.map { x -> toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2]) } }
    }

    private fun white(x: Int, y: Int) = minOf(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])

    private fun scaled(range: IntRange, size: Int): IntRange {
        val first = (range.first * scale).round().coerceIn(0, size - 1)

        return first..((range.last + 1) * scale - 1).round().coerceIn(first, size - 1)
    }

    /**
     * Upper and lower end of the handle of a scroll bar, which is the only bright thing in its groove.
     *
     * @param xs inside the groove
     */
    internal fun barHandle(xs: IntRange, ys: IntRange): IntRange? {
        val columns = scaled(xs, screen.width)
        val rows = scaled(ys, screen.height)
        val isBright = rows.map { y -> columns.count { white(it, y) > BRIGHT } > BRIGHT_SHARE * columns.count() }
        var best = 0 to 0
        var start = 0
        for (i in 0..isBright.size) {
            if (i < isBright.size && isBright[i]) continue
            if (i - start > best.first) best = i - start to start
            start = i + 1
        }
        val (length, top) = best
        val first = ((rows.first + top) / scale).round()
        val end = ((rows.first + top + length) / scale).round()

        return if (length / scale >= MIN_HANDLE) first..end else null
    }

    private companion object {
        const val BRIGHT = 170
        const val BRIGHT_SHARE = 0.6
        const val MIN_HANDLE = 15
    }
}

/**
 * A picture of FGA, which was cut from a screen that is 720 pixels high.
 *
 * @param least how similar it has to look
 */
internal class FgaPicture(picture: Pixels, private val least: Double) {
    private val sample = GrayImage.of(picture).let {
        it.resizeCubic((it.width * SCALE).round(), (it.height * SCALE).round())
    }

    /** Whether it is in this part around the middle of the screen */
    fun isIn(picture: MenuPicture, xs: IntRange, ys: IntRange): Boolean {
        val area = picture.crop(xs.first + picture.stage.shift(Side.Middle), ys.first, xs.count(), ys.count())

        return (sample.findFast(area)?.score ?: 0.0) >= least
    }

    private companion object {
        const val SCALE = 1.5
    }
}
