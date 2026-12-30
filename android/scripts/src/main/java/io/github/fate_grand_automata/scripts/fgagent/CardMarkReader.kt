package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.MaskedTemplate
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels

/**
 * Reads what is above the pictures of the five command cards: the critical chance on the left and the icon of the command code on
 * the right.
 *
 * `null` always means that it can't be told.
 *
 * shortcut: a code that is newer than [codes] looks like no code at all, until `python -m harness.port_codes` adds it.
 *
 * @param digits the ten digits in front of the last "0", and "zero" for that and the "%", in gray. What is around them is black
 * @param codes icons by collection number, in colour. What is transparent is black
 */
class CardMarkReader(digits: Map<String, Pixels>, codes: Map<String, Pixels>) {
    private val zero = digits[ZERO]?.let { MaskedTemplate(it) }
    private val digits = (digits - ZERO).map { (name, picture) -> name.toInt() to MaskedTemplate(picture) }

    /** @param card a small one that is partly behind the next one, or `null` */
    private class Icon(val number: Int, picture: Pixels, card: Int?) {
        private val isSeen = { x: Int, y: Int -> card == null || !UprightCard.isHidden(card, column(x), row(y)) }
        val coarse = MaskedTemplate(picture, COARSE, isSeen)
        val exact by lazy { MaskedTemplate(picture, isSeen = isSeen) }

        private fun column(x: Int) = CODE_X + (x - CODE_SIZE / 2) * CODE_STEP
        private fun row(y: Int) = CODE_Y + (y - CODE_SIZE / 2) * CODE_STEP
    }

    private fun icons(codes: Map<String, Pixels>, card: Int?) = codes.map { (number, it) ->
        Icon(number.toInt(), it, card)
    }
    private val whole by lazy { icons(codes, card = null) }

    /** By card. Nothing is over the last one. */
    private val covered by lazy {
        val last = UprightCard.CARDS - 1
        List(last) { icons(codes, it) } + listOf(whole)
    }

    /**
     * How many stars each card over the Attack button has. Every one of them is worth 10%.
     *
     * @param screen the game area at 720p, in color
     */
    fun smallStars(screen: Pixels, attack: Location) = UprightCard.small(screen, attack).map(::stars)

    /** The same on the card screen. @param centerX the middle of the screen in script coordinates */
    fun bigStars(screen: Pixels, centerX: Int) = UprightCard.big(screen, centerX).map(::stars)

    private fun stars(card: UprightCard): Int? {
        val image = listOf(card.gray(NUMBER))
        val last = zero?.find(image, LAST_X - SLACK..LAST_X + SLACK, SWAY) ?: return null
        if (last.score < NO_NUMBER) return 0
        if (last.score < MIN_NUMBER) return null

        val columns = last.x - PITCH - 1..last.x - PITCH + 1
        val rows = (last.y - 1).coerceAtLeast(SWAY.first)..(last.y + 1).coerceAtMost(SWAY.last)
        val (first, second) = digits.map { (digit, it) -> digit to it.find(image, columns, rows).score }
            .sortedByDescending { it.second }
        if (first.second < MIN_DIGIT || first.second - second.second < DIGIT_LEAD) return null

        // 100% has a "0" there
        return if (first.first == 0) FULL else first.first
    }

    /**
     * The collection numbers of the codes on the cards over the Attack button. The next card hides a part of them, so `null` is
     * also what most cards without a code have.
     */
    fun smallCodes(screen: Pixels, attack: Location) = UprightCard.small(screen, attack).mapIndexed { i, card ->
        best(card, covered[i])?.takeIf { it.second >= MIN_SMALL_CODE }?.first
    }

    /** The same on the card screen, 0 = none */
    fun bigCodes(screen: Pixels, centerX: Int) = UprightCard.big(screen, centerX).map { card ->
        val (number, score) = best(card, whole) ?: return@map null
        when {
            score >= MIN_CODE -> number
            score < NO_CODE -> 0
            else -> null
        }
    }

    /** The code that is most like the one on [card], and how much */
    private fun best(card: UprightCard, icons: List<Icon>): Pair<Int, Double>? {
        val image = card.square(CODE_X, CODE_Y, CODE_SIZE + 2 * CODE_SLACK, CODE_STEP)

        return icons.map { it to it.coarse.find(image, CODE_COLUMNS step 2, CODE_ROWS step 2).score }
            .sortedByDescending { it.second }
            .take(CLOSER_LOOKS)
            .map { (icon, _) -> icon.number to icon.exact.find(image, CODE_COLUMNS, CODE_ROWS).score }
            .maxByOrNull { it.second }
    }

    private companion object {
        const val ZERO = "zero"
        const val FULL = 10

        // On 119 screenshots, with every number from 10% to 100%. The cards sway, so the number can be lower
        const val PITCH = 26
        const val SLACK = 6
        const val LAST_X = PITCH + 1 + SLACK
        val SWAY = 0..20

        /** As big as "0%" that can be anywhere in there, and a digit in front of it */
        val NUMBER = UprightCard.Part(6 until 6 + 21 + 35, 108 - LAST_X until 108 + SLACK + 56)

        // Those with a number scored 0.78 or more, those without one up to 0.29
        const val MIN_NUMBER = 0.6
        const val NO_NUMBER = 0.45

        // The right digit scored 0.89 or more, and was ahead by 0.19 or more
        const val MIN_DIGIT = 0.75
        const val DIGIT_LEAD = 0.08

        // The icons are as big as in the details of a servant, which is a little smaller than here
        const val CODE_SIZE = 56
        const val CODE_STEP = 61.0 / CODE_SIZE
        const val CODE_X = 203.0
        const val CODE_Y = 60.0
        const val CODE_SLACK = 10
        val CODE_COLUMNS = CODE_SLACK - 4..CODE_SLACK + 4
        val CODE_ROWS = CODE_SLACK - 4..CODE_SLACK + 10

        /** Only so many of the pixels say which icons to look at in detail */
        const val COARSE = 7
        const val CLOSER_LOOKS = 5

        // All codes were put on real card screens: the right one scored 0.69 or more. On 135 cards without one, others scored up
        // to 0.52
        const val MIN_CODE = 0.64
        const val NO_CODE = 0.57

        // On 80 small cards without one, others scored up to 0.61
        const val MIN_SMALL_CODE = 0.65
    }
}
