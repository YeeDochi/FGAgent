package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.max
import kotlin.math.min

/**
 * Reads the numbers of the battle screen.
 *
 * All of them use one font in four sizes: light digits of equal width with a dark outline. The outline is part of the
 * templates because it is what sets a digit apart from the art and the gauges behind it. Each number also has a fixed
 * place, so digits are only looked for where the layout puts them. That way it shows when one is missing.
 *
 * This is a port of `harness/battle_ocr.py` in FGAgent. Both have to read the same from the same picture.
 *
 * @param glyph loads the template of a character. Black pixels are "do not care".
 */
class NumberReader(private val glyph: (Char) -> Pixels) {
    private val digits by lazy { glyphs(DIGITS) }

    // An effect can cover one half of a digit
    private val upperHalves by lazy { glyphs(DIGITS, 0 until CELL_HEIGHT / 2 + 1) }
    private val lowerHalves by lazy { glyphs(DIGITS, CELL_HEIGHT / 2 until CELL_HEIGHT) }
    private val signs = mutableMapOf<Char, Glyphs>()

    private fun glyphs(chars: String, rows: IntRange? = null) = Glyphs(chars.map { GrayImage.of(glyph(it)) }, rows)

    /** @param screen the game area at 720p */
    fun readHp(screen: Pixels, area: HudArea) = strip(screen, area).let {
        it.number(it.width - RIGHT, commas = true, most = ALLY_HP_DIGITS)
    }

    fun readEnemyHp(screen: Pixels, area: HudArea) = strip(screen, area, ENEMY_FONT).let {
        it.number(it.width - RIGHT, commas = true)
    }

    fun readNp(screen: Pixels, area: HudArea): Int? {
        val strip = strip(screen, area)
        val percent = strip.width - PERCENT_RIGHT

        return if (strip.has('%', percent)) {
            strip.number(percent - PERCENT, commas = false)?.takeIf { it <= MAX_NP }
        } else {
            null
        }
    }

    /**
     * The stars that can be used this turn: the "TOTAL" in brackets. The big number to its left is not that.
     */
    fun readStars(screen: Pixels, area: HudArea): Int? {
        val strip = strip(screen, area, STAR_FONT)
        val center = strip.width / 2.0

        // The text is centered
        return listOf(1, 2)
            .mapNotNull { count ->
                val side = BRACKET + (count - 1) * PITCH / 2
                if (!strip.has('(', center - side) || !strip.has(')', center + side)) {
                    return@mapNotNull null
                }

                val found = (0 until count).map { strip.digit(center + (it - (count - 1) / 2.0) * PITCH) }
                if (found.all { it is Look.Digit } && (count == 1 || found[0] != Look.Digit('0', found[0].x))) {
                    found.joinToString("") { (it as Look.Digit).char.toString() }.toInt()
                } else {
                    null
                }
            }
            .singleOrNull()
    }

    fun readWave(screen: Pixels, area: HudArea): BattleHud.Wave? {
        val strip = strip(screen, area, WAVE_FONT)
        val slash = strip.width / 2.0
        if (!strip.has('/', slash)) {
            return null
        }

        val current = strip.digit(slash - WAVE_GAP) as? Look.Digit ?: return null
        val total = strip.digit(slash + WAVE_GAP) as? Look.Digit ?: return null

        return BattleHud.Wave(current.char.digitToInt(), total.char.digitToInt())
            .takeIf { it.current in 1..it.total }
    }

    fun readAllyLevel(screen: Pixels, area: HudArea) =
        strip(screen, area, ALLY_LEVEL_FONT).textNumber(LEVEL_LEFT, ALLY_LEVEL_PITCH)

    fun readEnemyLevel(screen: Pixels, area: HudArea) =
        strip(screen, area, ENEMY_LEVEL_FONT).textNumber(LEVEL_LEFT, ENEMY_LEVEL_PITCH)

    /** One of the counters under the waves */
    fun readCount(screen: Pixels, area: HudArea) = strip(screen, area, COUNT_FONT).let {
        it.textNumber(it.width - RIGHT, -PITCH)
    }

    /**
     * A number that begins or ends at [firstX] and has other text beside it, so nobody can look for halves of digits there.
     *
     * The levels are so small that they are less like the templates than the numbers at the gauges.
     *
     * @param pitch negative from right to left
     */
    private fun GrayImage.textNumber(firstX: Double, pitch: Double): Int? {
        var x = firstX
        var text = ""

        while (text.length < TEXT_DIGITS) {
            val matches = digits.match(this, x, MIDDLE)
            val (first, second) = matches.withIndex().sortedByDescending { it.value.score }
            if (first.value.score < TEXT_ABSENT) break
            if (first.value.score < TEXT_PRESENT || first.value.score - second.value.score < MARGIN) return null

            text = if (pitch > 0) text + DIGITS[first.index] else DIGITS[first.index] + text
            x = first.value.x + pitch
        }

        return text.takeIf { it.isNotEmpty() && it[0] != '0' }?.toInt()
    }

    /** The area in gray, scaled so that its characters are as big as the templates. */
    private fun strip(screen: Pixels, area: HudArea, font: Double = 1.0): GrayImage {
        val left = (area.x * SCRIPT_TO_IMAGE).round()
        val top = (area.y * SCRIPT_TO_IMAGE).round()
        val right = min(left + (area.width * SCRIPT_TO_IMAGE).round(), screen.width)
        val bottom = min(top + (area.height * SCRIPT_TO_IMAGE).round(), screen.height)
        val width = right - max(left, 0)
        val height = bottom - max(top, 0)

        if (width < 8 || height < 8) {
            return GrayImage(0, 0, FloatArray(0))
        }

        return GrayImage.of(screen, max(left, 0), max(top, 0), width, height).resizeCubic(
            (area.width * TEMPLATE_SCALE / font).round(),
            (area.height * TEMPLATE_SCALE / font).round(),
        )
    }

    private sealed interface Look {
        val x: Double

        data class Digit(val char: Char, override val x: Double) : Look
        data class Nothing(override val x: Double) : Look
        data class Unclear(override val x: Double) : Look
    }

    private fun GrayImage.digit(x: Double): Look {
        val matches = digits.match(this, x, MIDDLE)
        val (first, second) = matches.withIndex().sortedByDescending { it.value.score }

        return when {
            first.value.score < ABSENT -> Look.Nothing(x)
            first.value.score < PRESENT || first.value.score - second.value.score < MARGIN -> Look.Unclear(x)
            else -> Look.Digit(DIGITS[first.index], first.value.x.toDouble())
        }
    }

    private fun GrayImage.hasHalfDigit(x: Double) = sequenceOf(upperHalves, lowerHalves)
        .any { halves -> halves.match(this, x, MIDDLE).any { it.score >= HALF_ABSENT } }

    private fun GrayImage.has(char: Char, x: Double, y: Double = MIDDLE) =
        signs.getOrPut(char) { glyphs(char.toString()) }.match(this, x, y).single().score >= PRESENT

    /**
     * The number whose last digit is at [lastX], read from right to left.
     *
     * Effects can cover a part of it, and then "12,565" must not become a believable "5". So a number only ends where
     * not even half a digit is visible further left, and it goes on after three digits if, and only if, there is a
     * comma.
     *
     * Stripes in the art behind it can look like half a digit. They don't matter once there are as many digits as can
     * be ([most]).
     */
    private fun GrayImage.number(lastX: Double, commas: Boolean, most: Int = Int.MAX_VALUE): Int? {
        val left = digits.width / 2
        var x = lastX
        var text = ""
        var ended = false

        while (x >= left) {
            val look = digit(x)
            x = look.x

            when (look) {
                is Look.Unclear -> return null

                is Look.Digit -> {
                    if (ended) {
                        return null
                    }
                    text = look.char + text
                }

                is Look.Nothing -> {
                    if (text.isEmpty() || (text.length < most && hasHalfDigit(x))) {
                        return null
                    }
                    ended = true
                }
            }

            x -= PITCH

            if (commas && !ended && text.length % 3 == 0) {
                val comma = has(',', x + PITCH + COMMA_X, MIDDLE + COMMA_Y)
                x -= COMMA
                if (comma != (digit(x) is Look.Digit)) {
                    return null
                }
            }
        }

        // A number never starts with a zero, and one that does not end within the area is not one of ours
        return if (ended && (text[0] != '0' || text == "0")) text.toInt() else null
    }

    companion object {
        /** Every character that needs a template */
        const val DIGITS = "0123456789"
        const val SIGNS = ",%/()"

        private const val SCRIPT_TO_IMAGE = 0.5
        private const val MAX_NP = 300

        /** No servant has more */
        private const val ALLY_HP_DIGITS = 5

        // Lengths below are in template pixels: those of a 1080p screenshot for ally HP and NP (font size 1)
        private const val TEMPLATE_SCALE = 0.75
        private const val CELL_HEIGHT = 27

        /** Height of the middle of the digits below the top of an area */
        private const val MIDDLE = 16.0

        /** From one digit to the next */
        private const val PITCH = 15.2

        /** Extra gap after every third digit */
        private const val COMMA = 7.3

        // From the middle of the digit to its right
        private const val COMMA_X = -11.5
        private const val COMMA_Y = 11.5

        /** From the center of the last digit to the right end of an HP area */
        private const val RIGHT = 16.0

        /** The same for the "%" of an NP area */
        private const val PERCENT_RIGHT = 19.0

        /** From the last digit to the "%" */
        private const val PERCENT = 15.7

        /** From the center of a one-digit star count to its brackets */
        private const val BRACKET = 12.9

        /** From the "/" of the wave counter to the digits */
        private const val WAVE_GAP = 18.5

        private const val ENEMY_FONT = 1.1
        private const val STAR_FONT = 0.8
        private const val WAVE_FONT = 1.2
        private const val COUNT_FONT = 1.24
        private const val ALLY_LEVEL_FONT = 0.81
        private const val ENEMY_LEVEL_FONT = 0.65

        // From one digit to the next: 8.7 and 7.4 pixels at 720p
        private const val ALLY_LEVEL_PITCH = 16.1
        private const val ENEMY_LEVEL_PITCH = 17.1

        /** From the left end of the area to the middle of the first digit */
        private const val LEVEL_LEFT = 23.0
        private const val TEXT_DIGITS = 3

        // The right digit of an enemy's level scored 0.74 or more, that of an ally 0.88. Where there was none, 0.43
        private const val TEXT_PRESENT = 0.65
        private const val TEXT_ABSENT = 0.5

        // On the calibration screenshots digits score at least 0.74 and lead the next best by 0.04. Places without one
        // reach 0.45. For half a digit the art behind a number reaches 0.61 (the armor of Gilgamesh, turn after turn),
        // and of 1574 leading digits with one half covered all score at least 0.74.
        private const val PRESENT = 0.7
        private const val ABSENT = 0.55
        private const val HALF_ABSENT = 0.67

        /** Lead over the second best digit */
        private const val MARGIN = 0.03
    }
}
