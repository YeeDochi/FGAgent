package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.max
import kotlin.math.min

/**
 * Reads the numbers of the battle screen.
 *
 * All of them use one [font] in several sizes: light digits of equal width with a dark outline. The outline is part of the
 * templates because it is what sets a digit apart from the art and the gauges behind it. Each number also has a fixed
 * place, so digits are only looked for where the layout puts them. That way it shows when one is missing.
 *
 * This is a port of `harness/battle_ocr.py` in FGAgent. Both have to read the same from the same picture of a Korean game.
 *
 * @param glyph loads the template of a character. Black pixels are "do not care".
 */
class NumberReader(private val font: NumberFont = NumberFont.KOREAN, private val glyph: (Char) -> Pixels) {
    /** See [NumberFont.countersFromLeft] */
    val countsFromLeft get() = font.countersFromLeft

    private val digits by lazy { glyphs(DIGITS) }

    // An effect can cover one half of a digit
    private val upperHalves by lazy { glyphs(DIGITS, 0 until CELL_HEIGHT / 2 + 1) }
    private val lowerHalves by lazy { glyphs(DIGITS, CELL_HEIGHT / 2 until CELL_HEIGHT) }
    private val signs = mutableMapOf<Char, Glyphs>()

    private fun glyphs(chars: String, rows: IntRange? = null) = Glyphs(chars.map { GrayImage.of(glyph(it)) }, rows)

    /** @param screen the game area at 720p */
    fun readHp(screen: Pixels, area: HudArea) = readHp(screen, area, font.allyHp)

    fun readEnemyHp(screen: Pixels, area: HudArea) = readHp(screen, area, font.enemyHp)

    private fun readHp(screen: Pixels, area: HudArea, line: NumberFont.Line) = strip(screen, area, line).let {
        it.number(it.width - line.edge, line, commas = true)
    }

    fun readNp(screen: Pixels, area: HudArea): Int? {
        val line = font.allyNp
        val strip = strip(screen, area, line)
        val percent = strip.width - line.edge

        return if (strip.has('%', percent, line.middle)) {
            strip.number(percent - font.percent, line, commas = false)?.takeIf { it <= MAX_NP }
        } else {
            null
        }
    }

    /**
     * The stars that can be used this turn: the "TOTAL" in brackets. The big number to its left is not that.
     */
    fun readStars(screen: Pixels, area: HudArea): Int? {
        val line = font.stars
        val strip = strip(screen, area, line)
        val center = strip.width / 2.0

        // The text is centered
        return listOf(1, 2)
            .mapNotNull { count ->
                val side = font.bracket + (count - 1) * line.pitch / 2
                if (!strip.has('(', center - side, line.middle) || !strip.has(')', center + side, line.middle)) {
                    return@mapNotNull null
                }

                val found = (0 until count).map {
                    strip.digit(center + (it - (count - 1) / 2.0) * line.pitch, line.middle)
                }
                if (found.all { it is Look.Digit } && (count == 1 || found[0] != Look.Digit('0', found[0].x))) {
                    found.joinToString("") { (it as Look.Digit).char.toString() }.toInt()
                } else {
                    null
                }
            }
            .singleOrNull()
    }

    fun readWave(screen: Pixels, area: HudArea): BattleHud.Wave? {
        val line = font.wave
        val strip = strip(screen, area, line)
        val slash = strip.width / 2.0
        if (!strip.has('/', slash, line.middle)) {
            return null
        }

        val current = strip.digit(slash - font.waveGap, line.middle) as? Look.Digit ?: return null
        val total = strip.digit(slash + font.waveGap, line.middle) as? Look.Digit ?: return null

        return BattleHud.Wave(current.char.digitToInt(), total.char.digitToInt())
            .takeIf { it.current in 1..it.total }
    }

    fun readAllyLevel(screen: Pixels, area: HudArea) = strip(screen, area, font.allyLevel).textNumber(font.allyLevel)

    fun readEnemyLevel(screen: Pixels, area: HudArea) = strip(screen, area, font.enemyLevel).textNumber(font.enemyLevel)

    /** One of the counters under the waves, see [NumberFont.countersFromLeft] */
    fun readCount(screen: Pixels, area: HudArea) =
        strip(screen, area, font.counter).textNumber(font.counter, fromLeft = font.countersFromLeft)

    /**
     * A number that begins or ends at the edge of its area and has other text beside it, so nobody can look for halves of digits there.
     *
     * The levels are so small that they are less like the templates than the numbers at the gauges.
     */
    private fun GrayImage.textNumber(line: NumberFont.Line, fromLeft: Boolean = true): Int? {
        val pitch = if (fromLeft) line.pitch else -line.pitch
        var x = if (fromLeft) line.edge else width - line.edge
        var text = ""

        while (text.length < TEXT_DIGITS) {
            val matches = digits.match(this, x, line.middle)
            val (first, second) = matches.withIndex().sortedByDescending { it.value.score }
            if (first.value.score < line.absent) break
            if (first.value.score < line.present || first.value.score - second.value.score < MARGIN) return null

            text = if (pitch > 0) text + DIGITS[first.index] else DIGITS[first.index] + text
            x = first.value.x + pitch
        }

        return text.takeIf { it.isNotEmpty() && it[0] != '0' }?.toInt()
    }

    /** The area in gray, scaled so that its characters are as big as the templates. */
    private fun strip(screen: Pixels, numberArea: HudArea, line: NumberFont.Line): GrayImage {
        val size = line.size
        val area = numberArea.copy(
            x = numberArea.x - line.moreLeft,
            width = numberArea.width + line.moreLeft + line.moreRight,
        )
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
            (area.width * TEMPLATE_SCALE / size).round(),
            (area.height * TEMPLATE_SCALE / size).round(),
        )
    }

    private sealed interface Look {
        val x: Double

        data class Digit(val char: Char, override val x: Double) : Look
        data class Nothing(override val x: Double) : Look
        data class Unclear(override val x: Double) : Look
    }

    private fun GrayImage.digit(x: Double, middle: Double): Look {
        val matches = digits.match(this, x, middle)
        val (first, second) = matches.withIndex().sortedByDescending { it.value.score }

        return when {
            first.value.score < ABSENT -> Look.Nothing(x)
            first.value.score < PRESENT || first.value.score - second.value.score < MARGIN -> Look.Unclear(x)
            else -> Look.Digit(DIGITS[first.index], first.value.x.toDouble())
        }
    }

    private fun GrayImage.hasHalfDigit(x: Double, middle: Double) = sequenceOf(upperHalves, lowerHalves)
        .any { halves -> halves.match(this, x, middle).any { it.score >= HALF_ABSENT } }

    private fun GrayImage.has(char: Char, x: Double, y: Double) =
        signs.getOrPut(char) { glyphs(char.toString()) }.match(this, x, y).single().score >= PRESENT

    /**
     * The number whose last digit is at [lastX], read from right to left.
     *
     * Effects can cover a part of it, and then "12,565" must not become a believable "5". So a number only ends where
     * not even half a digit is visible further left, and it goes on after three digits if, and only if, there is a
     * comma.
     *
     * Stripes in the art behind it can look like half a digit. They don't matter once there are as many digits as can
     * be ([NumberFont.Line.most]).
     */
    private fun GrayImage.number(lastX: Double, line: NumberFont.Line, commas: Boolean): Int? {
        val left = digits.width / 2
        var x = lastX
        var text = ""
        var ended = false

        while (x >= left) {
            val look = digit(x, line.middle)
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
                    if (text.isEmpty() || (text.length < line.most && hasHalfDigit(x, line.middle))) {
                        return null
                    }
                    ended = true
                }
            }

            x -= line.pitch

            if (commas && !ended && text.length % 3 == 0) {
                val comma = has(',', x + line.pitch + font.comma.x, line.middle + font.comma.y)
                x -= line.commaGap
                if (comma != (digit(x, line.middle) is Look.Digit)) {
                    return null
                }
            }
        }

        // A number never starts with a zero, and one that does not end within the area is not one of ours
        return if ((ended || text.length == line.most) && (text[0] != '0' || text == "0")) text.toInt() else null
    }

    companion object {
        /** Every character that needs a template */
        const val DIGITS = "0123456789"
        const val SIGNS = ",%/()"

        private const val SCRIPT_TO_IMAGE = 0.5
        private const val MAX_NP = 300

        /** Pixels of a 1080p screenshot for one of the script */
        private const val TEMPLATE_SCALE = 0.75
        private const val CELL_HEIGHT = 27
        private const val TEXT_DIGITS = 3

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
