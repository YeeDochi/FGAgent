package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.BattleHudLayout
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin

/**
 * A command card, as it is on the card screen. The small ones over the Attack button look the same, but are turned and half as
 * big, which this undoes.
 *
 * All sizes in here are in pixels of the picture on the card, which is 256 wide on a 720p screenshot. A card can have something
 * above that picture too, so rows can be below 0.
 */
internal class UprightCard private constructor(
    private val screen: Pixels,
    /** On the [screen] */
    private val middleX: Double,
    private val middleY: Double,
    scale: Double,
    angle: Double,
) {
    class Part(val rows: IntRange, val columns: IntRange) {
        val width = columns.last - columns.first + 1
        val height = rows.last - rows.first + 1
    }

    /** Middle of a small card relative to the Attack button in script coordinates, and its angle in degrees, clockwise */
    private class Place(val x: Double, val y: Double, val angle: Double) {
        val cos = cos(angle * PI / 180)
        val sin = sin(angle * PI / 180)
    }

    private val cos = scale * cos(angle * PI / 180)
    private val sin = scale * sin(angle * PI / 180)

    /** One channel of a pixel, mixed from the four around its place on the screenshot. Black outside of it. */
    private fun value(x: Double, y: Double, channel: Int): Int {
        val left = floor(x).toInt()
        val top = floor(y).toInt()
        val right = x - left
        val low = y - top

        fun at(x: Int, y: Int) =
            if (x in 0 until screen.width && y in 0 until screen.height) screen[x, y, channel] else 0

        return (
            (at(left, top) * (1 - right) + at(left + 1, top) * right) * (1 - low) +
                (at(left, top + 1) * (1 - right) + at(left + 1, top + 1) * right) * low
            ).round()
    }

    /** Blue, green and red */
    private fun pixel(column: Double, row: Double): IntArray {
        val x = middleX + cos * (column - MIDDLE_X) - sin * (row - MIDDLE_Y)
        val y = middleY + sin * (column - MIDDLE_X) + cos * (row - MIDDLE_Y)

        return IntArray(3) { value(x, y, it) }
    }

    private fun pixel(part: Part, i: Int) = pixel(
        (part.columns.first + i % part.width).toDouble(),
        (part.rows.first + i / part.width).toDouble(),
    )

    fun colors(part: Part) = List(part.width * part.height) { i ->
        val (b, g, r) = pixel(part, i)
        toHsv(b, g, r)
    }

    fun gray(part: Part): GrayImage {
        val data = ByteArray(part.width * part.height * 3)
        for (i in 0 until part.width * part.height) {
            pixel(part, i).forEachIndexed { channel, value -> data[i * 3 + channel] = value.toByte() }
        }

        return GrayImage.of(Pixels(part.width, part.height, data))
    }

    /**
     * A square around a place, as blue, green and red.
     *
     * @param side of the result
     * @param step how far its pixels are apart
     */
    fun square(column: Double, row: Double, side: Int, step: Double): List<GrayImage> {
        val pixels = List(side * side) { i ->
            pixel(column + (i % side - side / 2) * step, row + (i / side - side / 2) * step)
        }

        return List(3) { channel -> GrayImage(side, side, FloatArray(side * side) { pixels[it][channel].toFloat() }) }
    }

    companion object {
        const val CARDS = 5
        private const val SCRIPT_TO_IMAGE = 0.5
        private const val SMALL = 0.5

        // The middle of the card from the upper left corner of its picture
        private const val MIDDLE_X = 128.0
        private const val MIDDLE_Y = (1013.0 - 690.0) / 2

        // Of the big ones, in script coordinates
        private const val PITCH = 512
        private const val BIG_Y = 1013

        /** Measured on Korean 1920x1080 screenshots. The cards sway by about 5 units. */
        private val PLACES = listOf(
            Place(-289.0, -110.0, -64.8),
            Place(-213.0, -215.0, -41.1),
            Place(-113.0, -267.0, -18.2),
            Place(7.0, -275.0, 7.6),
            Place(127.0, -241.0, 28.3),
        )

        // The upper left corner of the frame around the picture, with some room for the swaying and for hair above it
        private const val FRAME_X = 128 - 83
        private const val FRAME_Y = 161 - 114

        /**
         * Those over the Attack button, from the left.
         *
         * @param screen the game area at 720p, in color
         * @param attack the [BattleHudLayout.attackButton] in script coordinates
         */
        fun small(screen: Pixels, attack: Location) = PLACES.map {
            UprightCard(
                screen,
                (attack.x + it.x) * SCRIPT_TO_IMAGE,
                (attack.y + it.y) * SCRIPT_TO_IMAGE,
                SMALL,
                it.angle,
            )
        }

        /** Those on the card screen. @param centerX the middle of the screen in script coordinates */
        fun big(screen: Pixels, centerX: Int) = List(CARDS) {
            UprightCard(
                screen,
                (centerX + (it - CARDS / 2) * PITCH) * SCRIPT_TO_IMAGE,
                BIG_Y * SCRIPT_TO_IMAGE,
                scale = 1.0,
                angle = 0.0,
            )
        }

        /** Whether a place on a small card is behind the one to its right */
        fun isHidden(card: Int, column: Double, row: Double): Boolean {
            val own = PLACES[card]
            val next = PLACES.getOrNull(card + 1) ?: return false
            val (x, y) = column - MIDDLE_X to row - MIDDLE_Y
            val right = own.x - next.x + own.cos * x - own.sin * y
            val down = own.y - next.y + own.sin * x + own.cos * y

            return next.cos * right + next.sin * down + MIDDLE_X > FRAME_X &&
                next.cos * down - next.sin * right + MIDDLE_Y > FRAME_Y
        }
    }
}
