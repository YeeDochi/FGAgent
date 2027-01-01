package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.lib_automata.Pixels
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * The words with which the game asks for a tap anywhere, over a picture that can be as bright as they are. A blue light lies
 * around them. So only the red of the screen counts, and how much brighter it is than what is around it.
 *
 * Same as `asks_for_tap` in `harness/vision.py`.
 *
 * @param words how they look on a dark screen that is [HEIGHT] high
 */
internal class TouchWords(words: Pixels) {
    private val sample = GrayImage.of(words).relief()
    private val template = MatchTemplate(sample)
    private val contrast = sample.contrast(0, 0)

    fun areOn(screen: Pixels) = score(screen) >= MIN_SCORE

    /** Of the words there, it is at least 0.68. Of 2,330 other screens, at most 0.35 */
    fun score(screen: Pixels): Double {
        val scale = screen.height / HEIGHT.toDouble()
        val left = (screen.width / 2 + X * scale).roundToInt()
        val top = (Y * scale).roundToInt()
        val width = (AREA_WIDTH * scale).roundToInt()
        val height = (AREA_HEIGHT * scale).roundToInt()
        val red = GrayImage(
            width,
            height,
            FloatArray(width * height) { i -> screen[left + i % width, top + i / width, RED].toFloat() },
        )

        val area = red.resizeCubic(AREA_WIDTH, AREA_HEIGHT).relief()
        val match = template.findIn(area) ?: return 0.0

        // Where there is almost nothing, the little that is there can have any shape
        return if (area.contrast(match.x, match.y) < MIN_SHARE_CONTRAST * contrast) 0.0 else match.score
    }

    /** Of the part that is as large as the words */
    private fun GrayImage.contrast(left: Int, top: Int): Double {
        val all = List(sample.values.size) { this[left + it % sample.width, top + it / sample.width].toDouble() }
        val mean = all.average()

        return sqrt(all.sumOf { (it - mean) * (it - mean) } / all.size)
    }

    /** How much brighter each pixel is than the mean around it */
    private fun GrayImage.relief(): GrayImage {
        val means = blurred { x, y, i -> this[(x + i).coerceIn(0, width - 1), y] }
            .run { blurred { x, y, i -> this[x, (y + i).coerceIn(0, height - 1)] } }

        return GrayImage(
            width,
            height,
            FloatArray(values.size) { min(max(values[it] - means.values[it], -MOST), MOST) },
        )
    }

    private inline fun GrayImage.blurred(value: (x: Int, y: Int, i: Int) -> Float) = GrayImage(
        width,
        height,
        FloatArray(values.size) { at ->
            var sum = 0f
            for (i in -AROUND..AROUND) sum += value(at % width, at / width, i)
            sum / (2 * AROUND + 1)
        },
    )

    private companion object {
        const val RED = 2
        const val MIN_SCORE = 0.5

        /** The words have 0.24 or more, also on a screen that is dimmed. An empty one has up to 0.01. */
        const val MIN_SHARE_CONTRAST = 0.1

        const val HEIGHT = 720

        /** From the middle of the screen */
        const val X = -100
        const val AREA_WIDTH = 320

        /** The top of the words is at 657, or at 632 on the screens for what the player got, or at 615 */
        const val Y = 605
        const val AREA_HEIGHT = 105

        const val AROUND = 7
        const val MOST = 60f
    }
}
