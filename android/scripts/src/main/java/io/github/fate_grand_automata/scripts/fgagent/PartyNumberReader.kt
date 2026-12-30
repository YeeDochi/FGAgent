package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces.Card
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels

/**
 * Reads level, HP and ATK at the lower end of a card on the party screen. They are always there, unlike the levels of the skills.
 * HP and ATK are those of the battle, with Fous and the Craft Essence. A number that has all of its Fous is yellow, which makes no
 * difference in gray.
 *
 * Every digit has a fixed place, as on the battle screen, so it shows when one is covered. The pictures of the digits are the mean of
 * those on 59 cards from a Korean game, at 1080p.
 *
 * @param values digits of HP and ATK, and their "comma"
 * @param levels digits of the level, with their outline
 */
class PartyNumberReader(
    values: Map<String, Pixels>,
    levels: Map<String, Pixels>,
    private val reads: BattleReads = BattleReads(),
) {
    private val values = Digits(values)
    private val comma = Glyphs(listOf(GrayImage.of(values.getValue("comma"))))
    private val levels = Digits(levels)

    private class Digits(pictures: Map<String, Pixels>) {
        private val images = ('0'..'9').map { GrayImage.of(pictures.getValue("$it")) }
        private val whole = Glyphs(images)

        // Something can cover a part of a digit, and then a number must not end before it
        private val halves = images[0].run {
            listOf(
                Glyphs(images, rows = 0..height / 2),
                Glyphs(images, rows = height / 2 until height),
                Glyphs(images, columns = 0..width / 2),
                Glyphs(images, columns = width / 2 until width),
            )
        }

        fun look(row: Row, x: Double): Look {
            val (first, second) = whole.match(row.image, row.x(x), row.y).withIndex()
                .sortedByDescending { it.value.score }

            return when {
                first.value.score >= PRESENT && first.value.score - second.value.score >= MARGIN -> Look.Digit(
                    first.index,
                )

                first.value.score >= ABSENT -> Look.Unclear

                halves.any { half -> half.match(row.image, row.x(x), row.y).any { it.score >= HALF } } -> Look.Unclear

                else -> Look.Nothing
            }
        }
    }

    /** Whether [seen] has everything that this reads */
    fun isComplete(seen: ServantLevels?) = (BattleValue.PartyLevels !in reads || seen?.level != null) &&
        (BattleValue.PartyHp !in reads || seen?.hp != null) &&
        (BattleValue.PartyAtk !in reads || seen?.atk != null)

    /** @param screen the game area at 720p */
    internal fun read(screen: Pixels, card: Card) = ServantLevels(
        level = if (BattleValue.PartyLevels in reads) level(Row(screen, card, LEVEL)) else null,
        hp = if (BattleValue.PartyHp in reads) value(Row(screen, card, HP)) else null,
        atk = if (BattleValue.PartyAtk in reads) value(Row(screen, card, ATK)) else null,
    )

    /** Where a number is, in pixels of a 720p screen from the left end of the card and from the top of the word for the cost */
    private class Area(val left: Int, val top: Int, val width: Int, val height: Int, val middle: Double)

    /** The [area] in gray at 1080p. Digits are so thin that half a pixel counts, so [x] and [y] say where it really is. */
    private class Row(screen: Pixels, card: Card, private val area: Area) {
        private val left = (card.left * SCRIPT_TO_IMAGE).round() + area.left
        private val offset = card.left * SCRIPT_TO_IMAGE - left
        val image = if (left < 0 || left + area.width > screen.width || card.costTop + area.top < 0 ||
            card.costTop + area.top + area.height > screen.height
        ) {
            GrayImage(0, 0, FloatArray(0))
        } else {
            GrayImage.of(screen, left, card.costTop + area.top, area.width, area.height)
                .resizeCubic((area.width * SCALE).toInt(), (area.height * SCALE).toInt())
        }

        /** @param x from the left end of the card, at 1080p */
        fun x(x: Double) = x + offset * SCALE

        val y get() = area.middle - area.top * SCALE
    }

    private sealed class Look {
        class Digit(val value: Int) : Look()
        data object Nothing : Look()
        data object Unclear : Look()
    }

    /** From the last digit to the first. Nobody has less than 1,000, so there is always a comma. */
    private fun value(row: Row): Int? {
        var x = LAST_DIGIT
        var text = ""
        while (true) {
            if (text.length == 3) {
                if (comma.match(row.image, row.x(x + PITCH + COMMA_X), row.y + COMMA_Y).single().score <
                    COMMA
                ) {
                    return null
                }
                x -= COMMA_GAP
            }
            when (val look = values.look(row, x)) {
                is Look.Digit -> text = "${look.value}$text"
                Look.Unclear -> return null
                Look.Nothing -> break
            }
            if (text.length > MOST_DIGITS) return null
            x -= PITCH
        }

        return text.takeIf { it.length > 3 && it[0] != '0' }?.toInt()
    }

    private fun level(row: Row): Int? {
        var text = ""
        while (text.length < LEVEL_DIGITS) {
            when (val look = levels.look(row, FIRST_LEVEL_DIGIT + text.length * LEVEL_PITCH)) {
                is Look.Digit -> text += look.value
                Look.Unclear -> return null
                Look.Nothing -> break
            }
        }

        return text.takeIf { it.isNotEmpty() && it[0] != '0' }?.toInt()?.takeIf { it <= MAX_LEVEL }
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5

        /** From 720p to 1080p. All lengths below that are no whole numbers are for 1080p. */
        const val SCALE = 1.5

        val LEVEL = Area(left = 30, top = -72, width = 50, height = 30, middle = -86.0)
        val HP = Area(left = 86, top = -46, width = 88, height = 26, middle = -49.6)
        val ATK = Area(left = 86, top = -26, width = 88, height = 28, middle = -17.7)

        // The spacing at which the digits of 59 cards were the most alike, each compared to all others of its kind
        const val LAST_DIGIT = 244.5
        const val PITCH = 18.65
        const val COMMA_GAP = 7.5
        const val FIRST_LEVEL_DIGIT = 60.0
        const val LEVEL_PITCH = 21.0

        // From the digit to its right, which is the first of the last three
        const val COMMA_X = -14.0
        const val COMMA_Y = 8.0

        // On cards that the pictures were not made from, HP and ATK score at least 0.88 and lead by 0.09, and levels 0.93 and 0.19.
        // Where there is no digit, it is up to 0.42.
        const val PRESENT = 0.75
        const val ABSENT = 0.55
        const val MARGIN = 0.05

        // Half of a digit scores at least 0.92, and where there is none up to 0.67
        const val HALF = 0.8

        // 0.81 or more. Where digits have none between them, it is up to 0.65.
        const val COMMA = 0.73

        const val MOST_DIGITS = 5
        const val LEVEL_DIGITS = 3
        const val MAX_LEVEL = 120
    }
}
