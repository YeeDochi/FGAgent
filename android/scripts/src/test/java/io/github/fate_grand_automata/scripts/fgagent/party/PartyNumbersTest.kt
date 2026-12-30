package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.BattleReads
import io.github.fate_grand_automata.scripts.fgagent.PartyNumberReader
import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces
import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.ServantLevels
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.TestFactory
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Level, HP and ATK on the party screen */
class PartyNumbersTest {
    private val marks = AccountSamples.pictures("marks")
    private val values = AccountSamples.pictures("party_stat_digits")
    private val levels = AccountSamples.pictures("party_level_digits")

    private fun reader(reads: BattleReads = BattleReads()) = PartyScreenReader(
        AccountSamples.pictures("party_digits"),
        PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code")),
        PartyNumberReader(values, levels, reads),
    )

    private val reader = reader()

    private fun numbers(seen: ServantLevels?) = listOf(seen?.level, seen?.hp, seen?.atk)

    /**
     * Cards of a real account, each with its place, level, HP and ATK as a person reads them. "?" is cut off by a window, and what
     * comes after "~" is in the dark behind one: there it may read nothing, but nothing wrong.
     */
    @TestFactory
    fun `real cards`() = AccountSamples.each("party_stats") { (file, cards) ->
        val screen = AccountSamples.picture(file, RunActivity.Party).screen
        val party = reader.read(screen, centerX = screen.width)

        for (card in cards.split(' ')) {
            val (place, expected) = card.split(':')
            val seen = numbers(party.levels[place.toInt()])
            val wanted = expected.removePrefix("~").split('/').map { it.toIntOrNull() }
            for ((value, want) in seen.zip(wanted)) {
                if (value != null || !expected.startsWith("~")) assertEquals(want, value, "$card, read $seen")
            }
        }
    }

    /** A party screen with nothing but the numbers. Coordinates are those of a screen 1080 pixels high. */
    private inner class Canvas(val width: Int, private val costTop: Int) {
        private val gray = GrayImage(width * 3 / 2, 1080, FloatArray(width * 3 / 2 * 1080) { 95f })
        val lefts = listOf(-1200, -800, -400, 29, 430, 829).map { (width + it) * 0.75 }

        private fun put(glyph: Pixels, x: Double, y: Double) {
            val left = (x - (glyph.width - 1) / 2.0).roundToInt()
            val top = (y - (glyph.height - 1) / 2.0).roundToInt()
            for (row in 0 until glyph.height) {
                for (column in 0 until glyph.width) {
                    gray.values[(top + row) * gray.width + left + column] = glyph[column, row, 0].toFloat()
                }
            }
        }

        private fun value(card: Int, number: String, y: Double) {
            var x = lefts[card] + 244.5
            for ((i, digit) in number.reversed().withIndex()) {
                if (i == 3) {
                    put(values.getValue("comma"), x + 4.65, y + 8)
                    x -= 7.5
                }
                put(values.getValue("$digit"), x, y)
                x -= 18.65
            }
        }

        fun card(card: Int, level: Int, hp: Int, atk: Int) = apply {
            level.toString().forEachIndexed { i, digit ->
                put(levels.getValue("$digit"), lefts[card] + 60 + 21 * i, costTop * 1.5 - 86)
            }
            value(card, "$hp", costTop * 1.5 - 49.6)
            value(card, "$atk", costTop * 1.5 - 17.7)
        }

        /** Something in front of the HP */
        fun cover(card: Int, from: Double, to: Double) = apply {
            for (y in (costTop * 1.5 - 66).toInt()..(costTop * 1.5 - 34).toInt()) {
                for (x in (lefts[card] + from).toInt()..(lefts[card] + to).toInt()) {
                    gray.values[y * gray.width + x] =
                        180f
                }
            }
        }

        fun screen(): Pixels {
            val small = gray.resizeArea(width, 720)
            val cost = marks.getValue("party_cost")
            val data = ByteArray(width * 720 * 3) {
                // Cards without any color are empty
                val value = small.values[it / 3]
                (if (it % 3 == 0) value * 0.8f else value).toInt().toByte()
            }
            for (left in lefts) {
                for (y in 0 until cost.height) {
                    for (x in 0 until cost.width) {
                        val at = ((costTop + y) * width + (left / 1.5).toInt() + 3 + x) * 3
                        for (channel in 0..2) data[at + channel] = cost[x, y, 0].toByte()
                    }
                }
            }

            return Pixels(width, 720, data)
        }
    }

    private val drawn = listOf(
        listOf(1, 1854, 1319),
        listOf(23, 14_175, 12_101),
        listOf(120, 18_173, 18_223),
        listOf(45, 6_790, 9_999),
        listOf(67, 20_346, 10_005),
        listOf(89, 15_825, 12_875),
    )

    private fun canvas(width: Int = 1280, costTop: Int = 595) = Canvas(width, costTop).apply {
        drawn.forEachIndexed { place, (level, hp, atk) -> card(place, level, hp, atk) }
    }

    private fun PartyScreenReader.numbers(canvas: Canvas) = read(canvas.screen(), canvas.width).let { party ->
        (0..5).map { numbers(party.levels[it]) }
    }

    @Test
    fun `every digit on every card, on both sizes of screens`() {
        assertEquals(drawn, reader.numbers(canvas()))
        assertEquals(drawn, reader.numbers(canvas(1560, 570)))
    }

    @Test
    fun `a number that is partly covered is not read as a shorter one`() {
        // From the left end of the card: the left half of the first digit, the comma, all before the comma and with it, the last digit
        for ((from, to) in listOf(150.0 to 162.0, 188.0 to 198.0, 150.0 to 198.0, 236.0 to 254.0)) {
            val seen = reader.numbers(canvas().cover(1, from, to))[1]

            assertEquals(12_101, seen[2])
            assertTrue(seen[1] == null, "$from to $to: ${seen[1]}")
        }
    }

    @Test
    fun `each of them can be left out`() {
        val off = reader(BattleReads.allBut("partyLevels,partyAtk"))
        assertEquals(drawn.map { listOf(null, it[1], null) }, off.numbers(canvas()))

        assertTrue(off.hasNumbers(ServantLevels(hp = 1)))
        assertFalse(off.hasNumbers(ServantLevels(level = 1, atk = 1)))
        assertFalse(reader.hasNumbers(null))
        assertTrue(reader(BattleReads.allBut("partyLevels,partyHp,partyAtk")).hasNumbers(null))
    }
}
