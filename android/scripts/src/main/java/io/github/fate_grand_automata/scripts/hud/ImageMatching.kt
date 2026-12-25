package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import io.github.lib_automata.Region
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/*
 * Template matching on copied pixels, for what has to be compared in a way that `Pattern` doesn't offer: with a mask, or
 * on a part of the screen that was turned upright first. The scores are those of OpenCV's `TM_CCOEFF_NORMED`, except that
 * an area without any contrast scores 0.
 */

private const val SCRIPT_TO_IMAGE = 0.5

internal fun Region.toHudArea() = HudArea(x.toDouble(), y.toDouble(), width.toDouble(), height.toDouble())

/** The part of a 720p screenshot that shows [area], in gray. Smaller if it isn't completely on the screenshot. */
internal fun Pixels.gray(area: HudArea): GrayImage {
    val x = (area.x * SCRIPT_TO_IMAGE).round()
    val y = (area.y * SCRIPT_TO_IMAGE).round()
    val left = max(x, 0)
    val top = max(y, 0)
    val width = min(x + (area.width * SCRIPT_TO_IMAGE).round(), this.width) - left
    val height = min(y + (area.height * SCRIPT_TO_IMAGE).round(), this.height) - top

    return if (width > 0 && height > 0) GrayImage.of(this, left, top, width, height) else GrayImage(0, 0, FloatArray(0))
}

internal fun GrayImage.mean() = values.sumOf { it.toDouble() } / values.size

/** A template of which only some pixels count */
internal class MatchTemplate(image: GrayImage, isUsed: (x: Int, y: Int) -> Boolean = { _, _ -> true }) {
    class Match(val score: Double, val x: Int, val y: Int)

    val width = image.width
    val height = image.height

    private val xs: IntArray
    private val ys: IntArray

    /** With a mean of 0 and a length of 1 */
    private val kernel: DoubleArray

    init {
        val used = (0 until height).flatMap { y ->
            (0 until width).map { x -> x to y }
        }.filter { (x, y) -> isUsed(x, y) }
        xs = IntArray(used.size) { used[it].first }
        ys = IntArray(used.size) { used[it].second }

        val mean = used.sumOf { (x, y) -> image[x, y].toDouble() } / used.size
        val centered = DoubleArray(used.size) { image[xs[it], ys[it]] - mean }
        val norm = sqrt(centered.sumOf { it * it })
        kernel = DoubleArray(used.size) { if (norm > 0) centered[it] / norm else 0.0 }
    }

    /** How similar [image] is with the upper left corner of the template at [left] and [top]. 1 = the same. */
    fun scoreAt(image: GrayImage, left: Int, top: Int): Double {
        var product = 0.0
        var sum = 0.0
        var squares = 0.0
        for (i in kernel.indices) {
            val value = image[left + xs[i], top + ys[i]].toDouble()
            product += value * kernel[i]
            sum += value
            squares += value * value
        }
        val variance = squares - sum * sum / kernel.size

        return if (variance > 1e-6 * kernel.size) product / sqrt(variance) else 0.0
    }

    /** `null` if [image] is smaller than the template */
    fun findIn(
        image: GrayImage,
        lefts: IntRange = 0..image.width - width,
        tops: IntRange = 0..image.height - height,
    ): Match? {
        var best: Match? = null
        for (top in max(tops.first, 0)..min(tops.last, image.height - height)) {
            for (left in max(lefts.first, 0)..min(lefts.last, image.width - width)) {
                val score = scoreAt(image, left, top)
                if (score > (best?.score ?: Double.NEGATIVE_INFINITY)) best = Match(score, left, top)
            }
        }

        return best
    }
}

/**
 * Like [MatchTemplate.findIn], but first looks for the place on pictures of half the size. That is about 15 times as fast
 * and good enough for the best match, which is all that counts.
 *
 * @param times how often to do so: 2 = first on pictures of a quarter of the size
 */
internal fun GrayImage.findFast(image: GrayImage, times: Int = 1): MatchTemplate.Match? {
    if (width > image.width || height > image.height) return null
    if (times == 0) return MatchTemplate(this).findIn(image)
    val rough = halved().findFast(image.halved(), times - 1) ?: return null

    return MatchTemplate(this).findIn(image, rough.x * 2 - 3..rough.x * 2 + 3, rough.y * 2 - 3..rough.y * 2 + 3)
}

private fun GrayImage.halved() = GrayImage(
    width / 2,
    height / 2,
    FloatArray((width / 2) * (height / 2)) { i ->
        val x = i % (width / 2) * 2
        val y = i / (width / 2) * 2
        (this[x, y] + this[x + 1, y] + this[x, y + 1] + this[x + 1, y + 1]) / 4
    },
)

/**
 * The upper edges of everything in this column that looks like [template], from the top. Two of them are at least [gap]
 * pixels apart.
 */
internal fun GrayImage.findTops(template: GrayImage, similarity: Double, gap: Int): List<Int> {
    if (template.width > width || template.height > height) return emptyList()

    // First on pictures of half the size, see findFast
    val rough = MatchTemplate(template.halved())
    val exact = MatchTemplate(template)
    val image = halved()
    val rows = Array(image.height - rough.height + 1) { y -> rough.findIn(image, tops = y..y) }
    val tops = mutableListOf<Int>()

    while (true) {
        val best = rows.filterNotNull().maxByOrNull { it.score } ?: break
        if (best.score < similarity - ROUGH_LOSS) break

        exact.findIn(this, best.x * 2 - 3..best.x * 2 + 3, best.y * 2 - 3..best.y * 2 + 3)
            ?.takeIf { it.score >= similarity }
            ?.let { tops += it.y }
        for (y in max(best.y - gap / 2, 0)..min(best.y + gap / 2, rows.lastIndex)) rows[y] = null
    }

    return tops.sorted()
}

/** How much less a match can score on pictures of half the size */
private const val ROUGH_LOSS = 0.2
