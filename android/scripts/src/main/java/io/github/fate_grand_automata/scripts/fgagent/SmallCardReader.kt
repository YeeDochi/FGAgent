package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.median
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.sin

/**
 * Reads the five cards over the Attack button, so that nobody has to open the card screen before using skills.
 *
 * A small card looks like the one on the card screen, but turned and half as big. [SmallCard] undoes that. The sizes in
 * here are in pixels of the upright card, which is 256 wide.
 *
 * This is a port of `read_mini_hand_colors` and `mini_card_owner` in `harness/vision.py` in FGAgent.
 *
 * @param supportRibbon the first half of the "support" ribbon
 */
class SmallCardReader(supportRibbon: Pixels) {
    private val supportRibbon = GrayImage.of(supportRibbon)

    /**
     * The colors of the cards from the left. `null` if any of them is unclear, for example while they are being dealt.
     *
     * @param screen the game area at 720p, in color
     * @param attack the middle of the Attack button in script coordinates
     */
    fun colors(screen: Pixels, attack: Location): List<CardTypeEnum>? {
        if (!areDealt(screen, attack)) {
            return null
        }
        val colors = PLACES.map { color(SmallCard(screen, attack, it)) }

        return colors.takeIf { null !in it }?.filterNotNull()
    }

    /** The Attack button is dimmed while the cards still fly to their places, and covered on other screens. */
    private fun areDealt(screen: Pixels, attack: Location): Boolean {
        val left = ((attack.x - 100) * SCRIPT_TO_IMAGE).round()
        val top = ((attack.y - 104) * SCRIPT_TO_IMAGE).round()
        if (left < 0 || top < 0 || left + FACE_WIDTH > screen.width || top + FACE_HEIGHT > screen.height) {
            return false
        }
        val pixels = List(FACE_WIDTH * FACE_HEIGHT) {
            val x = left + it % FACE_WIDTH
            val y = top + it / FACE_WIDTH
            toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])
        }

        return pixels.map { it.first }.median() in 85.0..100.0 &&
            pixels.map { it.second }.median() >= 200 &&
            pixels.map { it.third }.median() >= 225
    }

    /** From the emblem behind the first letter of "Buster", "Arts" or "Quick" */
    private fun color(card: SmallCard): CardTypeEnum? {
        val pixels = card.colors(LETTER)
        val hues = pixels.filter { (_, s, v) -> s > 150 && v > 90 }.map { it.first }
        val shares = listOf(
            CardTypeEnum.Buster to hues.count { it >= 172 || it <= 13 },
            CardTypeEnum.Arts to hues.count { it in 96..122 },
            CardTypeEnum.Quick to hues.count { it in 36..72 },
        ).map { (color, count) -> color to count / pixels.size.toDouble() }.sortedByDescending { it.second }
        val (first, second) = shares

        return first.first.takeIf { first.second >= MIN_SHARE && second.second <= MAX_OTHER * first.second }
    }

    /**
     * Whose cards they are: a key of [faces] for each card, or `null` if no face is similar enough, or if two of them are
     * about equally similar.
     *
     * @param faces the part of the card pictures that the details of a servant show, as big as on a 720p screenshot. A
     * servant can have several.
     * @param support the key of the support, whose cards have a ribbon
     */
    fun <T : Any> owners(screen: Pixels, attack: Location, faces: Map<T, List<Pixels>>, support: T?): List<T?> {
        val templates = faces.mapValues { (_, pictures) -> pictures.map { GrayImage.of(it) } }

        return PLACES.map { owner(SmallCard(screen, attack, it), templates, support) }
    }

    private fun <T : Any> owner(card: SmallCard, faces: Map<T, List<GrayImage>>, support: T?): T? {
        if (support != null) {
            val ribbon = supportRibbon.findFast(card.gray(RIBBON))?.score ?: 0.0
            if (ribbon >= RIBBON_SIMILARITY) return support
        }

        val picture = card.gray(FACE)
        val scores = faces.mapValues { (_, templates) ->
            templates.maxOfOrNull { it.findFast(picture)?.score ?: 0.0 }
                ?: 0.0
        }

        // Without the ribbon it is not the support's, unless nobody else looks like that: an effect may hide the ribbon
        val borrowed = scores[support] ?: 0.0
        val own = scores.filterKeys { it != support }.entries.sortedByDescending { it.value }
        val top = own.getOrNull(0)?.value?.coerceAtLeast(0.0) ?: 0.0
        val second = own.getOrNull(1)?.value?.coerceAtLeast(0.0) ?: 0.0

        return when {
            borrowed >= FACE_SIMILARITY && borrowed - top >= LEAD -> support
            top >= FACE_SIMILARITY && top - second >= LEAD -> own[0].key
            else -> null
        }
    }

    /** Middle of a card relative to the Attack button in script coordinates, and its angle in degrees, clockwise */
    private class Place(val x: Double, val y: Double, val angle: Double)

    private class Part(val rows: IntRange, val columns: IntRange) {
        val width = columns.last - columns.first + 1
        val height = rows.last - rows.first + 1
    }

    private class SmallCard(private val screen: Pixels, attack: Location, place: Place) {
        private val cos = CARD_SCALE * cos(place.angle * PI / 180)
        private val sin = CARD_SCALE * sin(place.angle * PI / 180)

        // Where the upper left corner of the upright picture is on the screenshot
        private val startX = (attack.x + place.x + cos * -MIDDLE_X - sin * -MIDDLE_Y) * SCRIPT_TO_IMAGE
        private val startY = (attack.y + place.y + sin * -MIDDLE_X + cos * -MIDDLE_Y) * SCRIPT_TO_IMAGE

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
        private fun pixel(part: Part, i: Int): IntArray {
            val column = part.columns.first + i % part.width
            val row = part.rows.first + i / part.width
            val x = startX + cos * column - sin * row
            val y = startY + sin * column + cos * row

            return IntArray(3) { value(x, y, it) }
        }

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
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5

        /** Compared to the card screen */
        const val CARD_SCALE = 0.5

        /** The middle of a card on the card screen from the upper left corner of the upright picture, in script units */
        const val MIDDLE_X = 256.0
        const val MIDDLE_Y = 1013.0 - 690.0

        /** Measured on Korean 1920x1080 screenshots. The cards sway by about 5 units. */
        val PLACES = listOf(
            Place(-289.0, -110.0, -64.8),
            Place(-213.0, -215.0, -41.1),
            Place(-113.0, -267.0, -18.2),
            Place(7.0, -275.0, 7.6),
            Place(127.0, -241.0, 28.3),
        )

        /** An even part of the Attack button above its text */
        const val FACE_WIDTH = 74
        const val FACE_HEIGHT = 34

        val LETTER = Part(222 until 262, 74 until 126)
        const val MIN_SHARE = 0.08
        const val MAX_OTHER = 0.5

        /** Without the faces of the neighbors */
        val FACE = Part(10 until 200, 40 until 200)
        const val FACE_SIMILARITY = 0.60
        const val LEAD = 0.1

        val RIBBON = Part(56 until 108, 130 until 216)
        const val RIBBON_SIMILARITY = 0.70
    }
}
