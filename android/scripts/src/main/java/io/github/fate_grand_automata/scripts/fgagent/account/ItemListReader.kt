package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.CubicSample
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findTops
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlin.math.sqrt

/**
 * An item in the list of My Room.
 *
 * @param key its file, or empty if there is no picture of it
 */
class ItemCard internal constructor(val key: String, val count: Int, internal val picture: ItemPicture) {
    internal fun isSame(other: ItemCard) = if (key.isNotEmpty() && other.key.isNotEmpty()) {
        key == other.key
    } else {
        picture.isSame(other.picture)
    }
}

/** The picture on a card, in blue, green and red */
internal class ItemPicture(val colors: List<GrayImage>) {
    val width get() = colors[0].width
    val height get() = colors[0].height

    /** The list can stop between two pixels, so the same picture never looks quite the same. */
    fun isSame(other: ItemPicture): Boolean {
        val inner = ItemPicture(other.colors.map { it.part(4, 4, width - 8, height - 8) })

        return (ColorTemplate(inner).findIn(this)?.score ?: 0.0) >= SAME
    }

    fun smaller() = ItemPicture(colors.map { it.resizeArea(it.width / COARSE, it.height / COARSE) })

    companion object {
        /** The same one scores 0.96 or more, another one up to 0.9 */
        private const val SAME = 0.95

        /** How much smaller the pictures are that say which items to look at in detail */
        const val COARSE = 4
    }
}

/** The scores are those of OpenCV's `TM_CCOEFF_NORMED` on pictures with colours. */
internal class ColorTemplate(picture: ItemPicture) {
    class Match(val score: Double, val x: Int, val y: Int)

    private val width = picture.width
    private val height = picture.height
    private val means = picture.colors.map { it.values.average().toFloat() }
    private val norm = sqrt(
        picture.colors.indices.sumOf { c ->
            picture.colors[c].values.sumOf { ((it - means[c]) * (it - means[c])).toDouble() }
        },
    )
    private val kernels = picture.colors.mapIndexed { c, color ->
        FloatArray(color.values.size) {
            color.values[it] -
                means[c]
        }
    }

    fun findIn(
        image: ItemPicture,
        lefts: IntRange = 0..image.width - width,
        tops: IntRange = 0..image.height - height,
    ): Match? {
        var best: Match? = null
        for (top in maxOf(tops.first, 0)..minOf(tops.last, image.height - height)) {
            for (left in maxOf(lefts.first, 0)..minOf(lefts.last, image.width - width)) {
                val score = scoreAt(image, left, top)
                if (score > (best?.score ?: Double.NEGATIVE_INFINITY)) best = Match(score, left, top)
            }
        }

        return best
    }

    private fun scoreAt(image: ItemPicture, left: Int, top: Int): Double {
        var product = 0.0
        var variance = 0.0
        for (c in kernels.indices) {
            val values = image.colors[c].values
            val kernel = kernels[c]
            var products = 0f
            var sum = 0f
            var squares = 0.0
            for (y in 0 until height) {
                var i = (top + y) * image.width + left
                var rowSquares = 0f
                for (k in y * width until (y + 1) * width) {
                    val value = values[i++]
                    products += value * kernel[k]
                    sum += value
                    rowSquares += value * value
                }
                squares += rowSquares
            }
            product += products
            variance += squares - sum.toDouble() * sum / kernel.size
        }

        return if (variance > 1 && norm > 0) product / (sqrt(variance) * norm) else 0.0
    }
}

/**
 * Reads how many of each item the account has. This is a port of `harness/item_list.py` in FGAgent.
 *
 * @param pictures of the items, in colour
 * @param label "소지" on a card
 * @param digits "0" to "9" in the font of counts
 */
class ItemListReader(private val pictures: Map<String, Pixels>, label: Pixels, digits: Map<String, Pixels>) {
    private val label = GrayImage.of(label)
    private val digits = Glyphs(List(10) { GrayImage.of(digits.getValue(it.toString())) })
    private val coarse by lazy {
        pictures.flatMap { (key, picture) ->
            SCALES.map { scale -> Candidate(key, scale, ColorTemplate(scaled(picture, scale).smaller())) }
        }
    }

    private class Candidate(val key: String, val scale: Double, val template: ColorTemplate)

    private fun scaled(picture: Pixels, scale: Double): ItemPicture {
        val sample = CubicSample(
            0.5 / scale - 0.5,
            0.5 / scale - 0.5,
            1 / scale,
            (picture.width * scale).round(),
            (picture.height * scale).round(),
        )

        return ItemPicture(List(3) { sample.of(picture, it) })
    }

    /** Upper left corners of the cards that are completely in view, in the order of the list */
    fun cards(picture: MenuPicture): List<Point> {
        val found = COLUMNS.flatMap { x ->
            val left = x + picture.stage.shift(Side.Middle)
            picture.crop(left + LABEL_X - 8, 0, label.width + 16, MenuStage.HEIGHT)
                .findTops(label, MIN_LABEL, CARD_GAP)
                .map { Point(left, it - LABEL_Y, Side.Left) }
        }.filter { it.y >= VIEW.first && it.y + CARD_HEIGHT <= VIEW.last }.sortedBy { it.y }
        // Both cards of a row may differ by a pixel
        var row = -1
        var top = -MenuStage.HEIGHT

        return found
            .map { card ->
                if (card.y - top > CARD_GAP / 2) {
                    row++
                    top = card.y
                }
                row to card
            }
            .sortedWith(compareBy({ it.first }, { it.second.x }))
            .map { it.second }
    }

    /** The items on the screen. @throws ScanException if a number can't be read */
    fun read(picture: MenuPicture): List<ItemCard> = cards(picture).map { card ->
        val scale = picture.scale
        val sample = CubicSample(
            (card.x + 0.5) * scale - 0.5,
            (card.y + 0.5) * scale - 0.5,
            scale,
            PICTURE_WIDTH,
            PICTURE_HEIGHT,
        )
        val seen = ItemPicture(List(3) { sample.of(picture.screen, it) })
        val key = keyOf(seen)
        val count = count(picture, card.x + COUNT_X, card.y + COUNT_Y)
            ?: throw ScanException("The number of ${key.ifEmpty { "an unknown item" }} cannot be read")

        ItemCard(key, count, seen)
    }

    private fun keyOf(seen: ItemPicture): String {
        val small = seen.smaller()
        val rough = coarse.mapNotNull { candidate -> candidate.template.findIn(small)?.let { candidate to it } }
            .groupBy { it.first.key }
            .map { (_, matches) -> matches.maxBy { it.second.score } }
            .sortedByDescending { it.second.score }
            .take(CLOSER_LOOKS)
        val slack = -ItemPicture.COARSE..ItemPicture.COARSE
        val exact = rough.map { (candidate, match) ->
            val picture = pictures.getValue(candidate.key)
            val score = SCALES.maxOf { scale ->
                val x = match.x * ItemPicture.COARSE
                val y = match.y * ItemPicture.COARSE
                ColorTemplate(scaled(picture, scale))
                    .findIn(seen, x + slack.first..x + slack.last, y + slack.first..y + slack.last)?.score ?: 0.0
            }
            candidate.key to score
        }.sortedByDescending { it.second }
        val (key, score) = exact[0]

        return if (score >= MIN_ITEM && score - exact[1].second >= MIN_ITEM_LEAD) key else ""
    }

    /** The QP on the screen for skills, before a servant is chosen */
    fun qp(picture: MenuPicture): Int? {
        val width = picture.stage.width
        if (!picture.stage.isWide) return count(picture, QP_X, QP_Y, QP_SCALE)

        // It was only seen on one long screen, so it isn't known whether it belongs to the right side or to the middle
        return listOf(width - WIDE_QP_FROM_RIGHT, width / 2 + WIDE_QP_FROM_MIDDLE)
            .firstNotNullOfOrNull { count(picture, it, WIDE_QP_Y, QP_SCALE) }
    }

    /** What the skill or the ascension on the screen takes, above that. Only known on a screen of 16:9 */
    fun neededQp(picture: MenuPicture) = count(picture, QP_X, NEEDED_QP_Y, QP_SCALE)

    /**
     * The number like "1,316" in the font of item counts.
     *
     * @param x middle of the last digit
     * @param size how much smaller than on the cards it is
     */
    internal fun count(picture: MenuPicture, x: Number, y: Number, size: Double = 1.0): Int? {
        val step = picture.scale / size
        var text = ""
        for (place in 0 until MAX_DIGITS) {
            val middle = x.toDouble() - (COUNT_PITCH * place + COUNT_COMMA * (place / 3)) / size
            val scores = SHIFTS.map { shift ->
                val look = CubicSample(
                    (middle + 0.5) * picture.scale - 0.5 + (shift - (LOOK_WIDTH - 1) / 2.0) * step,
                    (y.toDouble() + 0.5) * picture.scale - 0.5 - (LOOK_HEIGHT - 1) / 2.0 * step,
                    step,
                    LOOK_WIDTH,
                    LOOK_HEIGHT,
                ).of(picture.gray)

                digits.match(look, LOOK_WIDTH / 2 + 0.0, LOOK_HEIGHT / 2 + 0.0).map { it.score }
            }
            val (first, second) = scores[0].indices.map { digit -> scores.maxOf { it[digit] } }
                .withIndex().sortedByDescending { it.value }

            if (first.value < COUNT_ABSENT) break
            if (first.value < COUNT_PRESENT || first.value - second.value < COUNT_LEAD) return null
            text = first.index.toString() + text
        }

        return text.takeIf { it.isNotEmpty() && (it[0] != '0' || it == "0") }?.toIntOrNull()
    }

    internal companion object {
        /** Left edges of the two cards in a row */
        val COLUMNS = listOf(278, 943)
        val VIEW = 150..1075
        const val CARD_HEIGHT = 188

        /** The label is found once in so many rows. The cards are 216 apart. */
        const val CARD_GAP = 120
        const val LABEL_X = 208
        const val LABEL_Y = 84
        const val MIN_LABEL = 0.90
        const val PICTURE_WIDTH = 172
        const val PICTURE_HEIGHT = 170

        /** Of the pictures, which are smaller than on the cards */
        val SCALES = listOf(1.84, 1.88)

        // Right ones scored 0.92 or more; gems of another class 0.03 less, others up to 0.8
        const val MIN_ITEM = 0.90
        const val MIN_ITEM_LEAD = 0.02
        const val CLOSER_LOOKS = 8

        // Middle of the last digit on a card
        const val COUNT_X = 551
        const val COUNT_Y = 137
        const val COUNT_PITCH = 20.25
        const val COUNT_COMMA = 11.0
        const val LOOK_WIDTH = 31
        const val LOOK_HEIGHT = 45
        const val MAX_DIGITS = 10

        /** A narrow digit between two pixels scored only 0.79, and 0.89 half a pixel further. */
        val SHIFTS = listOf(0.0, 0.5)

        // Right ones scored 0.90 or more, and where there is none up to 0.5
        const val COUNT_PRESENT = 0.80
        const val COUNT_LEAD = 0.08
        const val COUNT_ABSENT = 0.60

        // Last digit of the QP, and how much smaller it is
        const val QP_X = 1296
        const val QP_Y = 1038
        const val NEEDED_QP_Y = 972
        const val QP_SCALE = 1.23

        // The same on a screen of 2340x1080
        const val WIDE_QP_FROM_RIGHT = 546
        const val WIDE_QP_FROM_MIDDLE = 624
        const val WIDE_QP_Y = 993
    }
}
