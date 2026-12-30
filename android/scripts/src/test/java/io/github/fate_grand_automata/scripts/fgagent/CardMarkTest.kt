package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** The critical chances and the command codes over the pictures of the command cards */
class CardMarkTest {
    private class Sample(line: String) {
        private val columns = line.split('\t')
        val file = columns[0]
        val isBig = columns[1] == "big"
        val stars: List<Int?> = columns[2].split(' ').map { it.toInt() }
        val codes = columns[3].split(' ').map { it.toInt() }
        val picture by lazy { BattleSamples.load(folder.resolve(file)) }
    }

    private val samples by lazy { BattleSamples.local(folder.resolve("expected.tsv")).readLines().map(::Sample) }

    /** With every number from 10% to 100%, and each of them on small cards or big ones that sway */
    @TestFactory
    fun `the numbers on real screens`() = samples.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            assertEquals(
                sample.stars,
                if (sample.isBig) {
                    READER.bigStars(
                        sample.picture,
                        CENTER,
                    )
                } else {
                    READER.smallStars(sample.picture, ATTACK)
                },
            )
        }
    }

    @TestFactory
    fun `the codes on real screens`() = samples.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            if (sample.isBig) {
                assertEquals<List<Int?>>(sample.codes, READER.bigCodes(sample.picture, CENTER))
            } else {
                // The next card hides too much to say that there is none
                assertEquals(
                    sample.codes.map { code ->
                        code.takeIf { it > 0 }
                    },
                    READER.smallCodes(sample.picture, ATTACK),
                )
            }
        }
    }

    @Test
    fun `every code is read as itself`() {
        for (numbers in CODES.keys.map { it.toInt() }.chunked(UprightCard.CARDS)) {
            val screen = Drawing()
            numbers.forEachIndexed { card, number -> screen.code(card, number) }

            assertEquals<List<Int?>>(
                numbers + List(UprightCard.CARDS - numbers.size) { 0 },
                READER.bigCodes(screen.pixels, CENTER),
            )
        }
    }

    @Test
    fun `cards are where the middle of the screen is`() {
        val center = 1560
        val screen = Drawing(1560, center).apply {
            code(1, 6)
            number(3, 100)
            number(4, 80)
        }

        assertEquals(listOf<Int?>(0, 6, 0, 0, 0), READER.bigCodes(screen.pixels, center))
        assertEquals(listOf<Int?>(0, 0, 0, 10, 8), READER.bigStars(screen.pixels, center))
    }

    @Test
    fun `a number whose digit is covered is not guessed`() {
        val screen = Drawing().apply {
            number(0, 30)
            number(1, 30)
            hideDigit(1)
        }

        assertEquals(listOf(3, null, 0, 0, 0), READER.bigStars(screen.pixels, CENTER))
    }

    @Test
    fun `only what is behind the next card counts as hidden`() {
        // The middle of the code, and the lower right of it
        for (card in 0..3) {
            assertTrue(!UprightCard.isHidden(card, 190.0, 45.0), "$card")
            assertTrue(UprightCard.isHidden(card, 225.0, 85.0), "$card")
        }
        assertTrue(!UprightCard.isHidden(4, 225.0, 85.0))
    }

    @Test
    fun `without pictures nothing is known`() {
        val reader = CardMarkReader(emptyMap(), emptyMap())

        assertEquals(List<Int?>(5) { null }, reader.bigStars(Drawing().pixels, CENTER))
        assertEquals(List<Int?>(5) { null }, reader.bigCodes(Drawing().pixels, CENTER))
    }

    /** A card screen that only has marks, where they are on the real ones */
    internal class Drawing(private val width: Int = 1280, private val center: Int = CENTER) {
        private val data = Random(1).let { random -> ByteArray(width * 720 * 3) { random.nextInt(40, 90).toByte() } }
        val pixels get() = Pixels(width, 720, data)

        private fun left(card: Int) = center / 2 + (card - 2) * 256

        /** @param x and [y] of the upper left corner from the middle of the card */
        private fun draw(picture: Pixels, card: Int, x: Int, y: Int, size: Double = 1.0) {
            for (row in 0 until (picture.height * size).toInt()) {
                for (column in 0 until (picture.width * size).toInt()) {
                    val color =
                        List(3) { picture.mixed(column / size, row / size, it.coerceAtMost(picture.channels - 1)) }
                    val at = ((MIDDLE_Y + y + row) * width + left(card) + x + column) * 3
                    if (color.any { it > 0 }) color.forEachIndexed { i, value -> data[at + i] = value.toByte() }
                }
            }
        }

        /** Smooth, as the game draws it when it is a bit bigger. Black stays out of it. */
        private fun Pixels.mixed(x: Double, y: Double, channel: Int): Int {
            val (left, top) = x.toInt() to y.toInt()
            val places = listOf(0 to 0, 1 to 0, 0 to 1, 1 to 1).map { (right, down) ->
                val weight = (1 - abs(right - (x - left))) * (1 - abs(down - (y - top)))
                Triple((left + right).coerceAtMost(width - 1), (top + down).coerceAtMost(height - 1), weight)
            }.filter { (x, y, _) -> (0 until channels).any { this[x, y, it] > 0 } }
            if (places.sumOf { it.third } < 0.5) return 0

            return (places.sumOf { (x, y, weight) -> this[x, y, channel] * weight } / places.sumOf { it.third }).toInt()
        }

        fun code(card: Int, number: Int) = draw(CODES.getValue("$number"), card, 45, -131, size = 61 / 56.0)

        fun number(card: Int, percent: Int) {
            draw(DIGITS.getValue("zero"), card, -20, -149)
            draw(DIGITS.getValue("${percent / 10 % 10}"), card, -46, -149)
            if (percent == 100) draw(DIGITS.getValue("1"), card, -70, -149)
        }

        fun hideDigit(card: Int) {
            for (y in -149..-115) {
                for (x in -46..-21) {
                    repeat(3) { data[((MIDDLE_Y + y) * width + left(card) + x) * 3 + it] = 60 }
                }
            }
        }
    }

    internal companion object {
        private val folder = File("src/test/resources/battle-hud/cards")
        private const val CENTER = 1280
        private const val MIDDLE_Y = 506
        private val ATTACK = Location(2300, 1200)
        val DIGITS by lazy { AccountSamples.pictures("crit_digits") }
        val CODES by lazy { AccountSamples.codes }
        val READER by lazy { CardMarkReader(DIGITS, CODES) }
    }
}
