package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.MaskedTemplate
import io.github.lib_automata.Pixels
import kotlin.math.roundToInt

/**
 * Reads the command codes on the five cards in the details of a servant, by their icons.
 *
 * shortcut: a code that is newer than [icons] looks like no code at all, until `python -m harness.port_codes` adds it.
 *
 * @param icons by collection number, in colour, as large as on the cards. What is transparent is black
 */
class CodeReader(private val menus: MenuFinder, icons: Map<String, Pixels>) {
    private class Icon(val number: Int, picture: Pixels) {
        val coarse = MaskedTemplate(picture, COARSE)
        val exact by lazy { MaskedTemplate(picture) }
    }

    private val icons = icons.map { (number, picture) -> Icon(number.toInt(), picture) }

    /** Where the cards are, `null` if they aren't all in view */
    fun find(picture: MenuPicture) =
        menus.find(picture, MenuWord.DetailCards, ROWS, picture.stage.width / 3..picture.stage.width)

    /** The collection numbers of the codes on the five cards, 0 = none. @param title what [find] has found */
    fun read(picture: MenuPicture, title: Point): List<Int> = List(CARDS) { i ->
        val card = picture.colors(
            title.x + (LAST_X - CARD_PITCH * (CARDS - 1 - i)).roundToInt() - SIZE / 2 - SLACK,
            title.y + CODE_Y - SIZE / 2 - SLACK,
            SIZE + 2 * SLACK,
        )

        icons.map { it to it.coarse.find(card, PLACES, PLACES).score }
            .sortedByDescending { it.second }
            .take(CLOSER_LOOKS)
            .map { (icon, _) -> icon.number to icon.exact.find(card, PLACES, PLACES).score }
            .maxByOrNull { it.second }
            ?.takeIf { (_, score) -> score >= MIN_CODE }?.first ?: 0
    }

    private companion object {
        const val CARDS = 5
        const val SIZE = 56
        const val SLACK = 4
        val PLACES = 0..2 * SLACK

        /** The cards are below their title, so they are in view as well */
        val ROWS = 280..1000

        // From the middle of "커맨드 카드" to that of the code on the last card
        const val LAST_X = 912.5
        const val CARD_PITCH = 207.0
        const val CODE_Y = 67

        /** Only so many of the pixels say which icons to look at in detail */
        const val COARSE = 7
        const val CLOSER_LOOKS = 5

        // Right ones scored 0.89 or more, and other ones up to 0.47, also where there is no code
        const val MIN_CODE = 0.70
    }
}
