package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.max
import kotlin.math.min

private const val SCRIPT_TO_IMAGE = 0.5

/** Hue (0 to 179), saturation and value of the pixels of [area], row by row. */
internal class HsvCrop(screen: Pixels, area: HudArea) {
    private val left = max((area.x * SCRIPT_TO_IMAGE).round(), 0)
    private val top = max((area.y * SCRIPT_TO_IMAGE).round(), 0)
    val width =
        min((area.x * SCRIPT_TO_IMAGE).round() + (area.width * SCRIPT_TO_IMAGE).round(), screen.width) - left
    val height =
        min((area.y * SCRIPT_TO_IMAGE).round() + (area.height * SCRIPT_TO_IMAGE).round(), screen.height) - top

    private val pixels = List(width * height) {
        val x = left + it % width
        val y = top + it / width
        toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])
    }
    val h = pixels.map { it.first }
    val s = pixels.map { it.second }
    val v = pixels.map { it.third }

    /** One list for every row */
    fun rows(value: (Int) -> Int) = (0 until height).map { y -> (0 until width).map { x -> value(y * width + x) } }

    /** One list for every column */
    fun columns(value: (Int) -> Int) = (0 until width).map { x -> (0 until height).map { y -> value(y * width + x) } }
}

/** Same as OpenCV's `cvtColor` with `COLOR_BGR2HSV`. */
internal fun toHsv(b: Int, g: Int, r: Int): Triple<Int, Int, Int> {
    val v = max(b, max(g, r))
    val difference = v - min(b, min(g, r))
    if (difference == 0) {
        return Triple(0, 0, v)
    }

    val s = (difference * (255 * 4096 / v.toDouble()).round() + 2048) shr 12
    val sixths = when (v) {
        r -> g - b
        g -> b - r + 2 * difference
        else -> r - g + 4 * difference
    }
    val h = (sixths * (180 * 4096 / (6.0 * difference)).round() + 2048) shr 12

    return Triple(if (h < 0) h + 180 else h, s, v)
}

internal fun List<Int>.median(): Double {
    val sorted = sorted()

    return (sorted[(size - 1) / 2] + sorted[size / 2]) / 2.0
}

/** Groups of pixels that touch at their sides. */
internal fun connectedParts(lit: BooleanArray, width: Int): List<List<Int>> {
    val seen = BooleanArray(lit.size)

    return lit.indices.filter { lit[it] }.mapNotNull { start ->
        if (seen[start]) {
            return@mapNotNull null
        }

        seen[start] = true
        val part = mutableListOf(start)
        var next = 0
        while (next < part.size) {
            val i = part[next++]
            val neighbors = listOfNotNull(
                (i - 1).takeIf { i % width > 0 },
                (i + 1).takeIf { i % width < width - 1 },
                (i - width).takeIf { it >= 0 },
                (i + width).takeIf { it < lit.size },
            )
            for (neighbor in neighbors) {
                if (lit[neighbor] && !seen[neighbor]) {
                    seen[neighbor] = true
                    part += neighbor
                }
            }
        }

        part
    }
}
