package io.github.fate_grand_automata.scripts.hud

/**
 * How the numbers of the battle screen look on a server. They are at the same places everywhere, but each server has a font
 * of its own.
 *
 * All lengths are in pixels of the templates. With a [Line.size] of 1 those are the ones of a 1080p screenshot.
 */
class NumberFont internal constructor(
    internal val allyHp: Line,
    internal val allyNp: Line,
    internal val enemyHp: Line,
    internal val stars: Line,
    internal val wave: Line,
    internal val allyLevel: Line,
    internal val enemyLevel: Line,
    internal val counter: Line,
    /** From the last digit of the NP to the "%" */
    internal val percent: Double,
    /** From the center of a one-digit star count to its brackets */
    internal val bracket: Double,
    /** From the "/" of the wave counter to the digits */
    internal val waveGap: Double,
    internal val comma: Comma,
    /** Whether the counters under the waves begin at a fixed place. Otherwise they end at one, and words come before them. */
    val countersFromLeft: Boolean = false,
) {
    /**
     * @param size of the characters, compared with the templates
     * @param pitch from one digit to the next
     * @param edge from the end of the area where the number has its fixed place to the middle of the character there
     * @param middle height of the middle of the digits below the top of the area
     * @param commaGap extra gap after every third digit
     * @param most how many digits there can be
     * @param moreLeft how much further the characters reach than the area of [BattleHudLayout], in script units
     * @param present how much a digit looks like its picture at least, where other text stands beside it. Between this and
     * [absent] nobody can tell
     */
    internal class Line(
        val size: Double,
        val pitch: Double,
        val edge: Double = 0.0,
        val middle: Double = 16.0,
        val commaGap: Double = 0.0,
        val most: Int = Int.MAX_VALUE,
        val moreLeft: Double = 0.0,
        val moreRight: Double = 0.0,
        // The right digit of an enemy's level scored 0.74 or more, that of an ally 0.88. Where there was none, 0.43
        val present: Double = 0.65,
        val absent: Double = 0.5,
    )

    /** Where a comma is, from the middle of the digit to its right */
    internal class Comma(val x: Double, val y: Double)

    companion object {
        val KOREAN = NumberFont(
            allyHp = Line(1.0, 15.2, edge = 16.0, commaGap = 7.3, most = 5),
            allyNp = Line(1.0, 15.2, edge = 19.0),
            enemyHp = Line(1.1, 15.2, edge = 16.0, commaGap = 7.3),
            stars = Line(0.8, 15.2),
            wave = Line(1.2, 15.2),
            // From one digit to the next: 8.7 and 7.4 pixels at 720p
            allyLevel = Line(0.81, 16.1, edge = 23.0),
            enemyLevel = Line(0.65, 17.1, edge = 23.0),
            counter = Line(1.24, 15.2, edge = 16.0),
            percent = 15.7,
            bracket = 12.9,
            waveGap = 18.5,
            comma = Comma(-11.5, 11.5),
        )

        /** Measured on the battles of the tutorial at 1920x1080, on 2027-01-01. HP has as much space between the digits of allies as
         * between the larger ones of enemies. */
        val JAPANESE = NumberFont(
            allyHp = Line(0.92, 22.4, edge = 21.5, middle = 17.4, commaGap = 8.6, most = 5),
            allyNp = Line(0.92, 22.3, edge = 16.4, middle = 18.1, most = 3),
            enemyHp = Line(1.0, 20.65, edge = 20.1, middle = 17.9, commaGap = 9.35, most = 7),
            stars = Line(0.8, 21.6, middle = 15.2, moreLeft = 12.0, moreRight = 12.0),
            wave = Line(1.13, 20.65, middle = 18.2),
            allyLevel = Line(0.75, 22.5, edge = 26.8, middle = 17.5, moreRight = 16.0),
            enemyLevel = Line(0.62, 22.4, edge = 26.1, middle = 16.1),
            // The first stroke of "体" looks like a 1 with 0.66. The right digits had 0.86 or more
            counter = Line(1.13, 18.0, edge = 18.1, middle = 18.8, present = 0.8, absent = 0.8),
            percent = 25.6,
            bracket = 17.2,
            waveGap = 22.5,
            comma = Comma(-14.8, 10.0),
            countersFromLeft = true,
        )
    }
}
