package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.gray
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels

/**
 * Who is in a party, front line first and without gaps.
 *
 * @param mysticCode key of [io.github.fate_grand_automata.scripts.ai.ServantTables.mysticCodes], `null` if it is another one
 */
data class PartyCards(val members: List<Member>, val mysticCode: String?) {
    /**
     * @param servant for [io.github.fate_grand_automata.scripts.ai.ServantTables.find], `null` if it isn't certain who it is
     * @param craftEssence key of [io.github.fate_grand_automata.scripts.ai.ServantTables.craftEssences], `null` = none, or
     * one that isn't in there
     */
    data class Member(val servant: String?, val craftEssence: String?)

    /** What isn't certain here comes from [other], which shows the same party. */
    fun orElse(other: PartyCards?) = if (other?.members?.size != members.size) {
        this
    } else {
        PartyCards(
            members.zip(other.members) { mine, others ->
                Member(mine.servant ?: others.servant, mine.craftEssence ?: others.craftEssence)
            },
            mysticCode ?: other.mysticCode,
        )
    }
}

/**
 * Reads from the party screen who fights: the servants, their Craft Essences and the Mystic Code.
 *
 * This is a port of `harness/party_cards.py` in FGAgent. Both have to read the same from the same picture. The pictures come
 * from there too, see `python -m harness.port_menus`.
 *
 * @param craftEssences portraits by their keys before and after all limit breaks, with a "+" between them. A part is empty if
 * nothing is known about that one.
 * @param mysticCodes by key
 * @param limitBreak the star of a Craft Essence with all limit breaks. Black pixels don't count.
 */
class PartyCardReader(
    faces: FaceBook,
    craftEssences: Map<String, Pixels>,
    mysticCodes: Map<String, Pixels>,
    limitBreak: Pixels,
) {
    private val figures = FigureFinder(faces, FigureFinder.CARD)
    private val mysticCodes = mysticCodes.mapValues { (_, picture) -> withoutBlack(picture) }
    private val star = withoutBlack(limitBreak)
    private val portraits = craftEssences.map { (keys, picture) ->
        val portrait = GrayImage.of(picture)
        val sizes = CE_SCALES.map { (PORTRAIT * it / 100.0 * CE_WIDTH / (CE.width * SCRIPT_TO_IMAGE)).round() }

        keys.split('+').map { key -> key.ifEmpty { null } } to sizes.distinct().map { portrait.resizeArea(it, it) }
    }

    private fun withoutBlack(picture: Pixels) = GrayImage.of(picture).let { gray ->
        MatchTemplate(gray) { x, y ->
            gray[x, y] >
                0
        }
    }

    /**
     * @param screen the game area at 720p, in color
     * @param centerX the middle of the screen in script coordinates
     * @param places those with a servant, see [PartyScreen.places]
     */
    fun read(screen: Pixels, centerX: Int, places: List<Int>): PartyCards {
        val cards = PartyScreenReader.cards(screen, centerX)

        return PartyCards(
            places.map { place ->
                val corner = cards[place].part(CORNER)
                val figure = figures.find(screen, corner.x * SCRIPT_TO_IMAGE, corner.y * SCRIPT_TO_IMAGE)

                PartyCards.Member(figure.name.takeIf { figure.isSure }, craftEssence(screen, cards[place]))
            },
            mysticCode(screen),
        )
    }

    private fun craftEssence(screen: Pixels, card: PartyScreenReader.Card): String? {
        val strip = MatchTemplate(screen.gray(card.part(CE)).resizeArea(CE_WIDTH, CE_HEIGHT))
        val (keys, score) = portraits.parallelStream()
            .map { (keys, sizes) -> keys to sizes.maxOf { strip.findIn(it)?.score ?: 0.0 } }
            .max(compareBy { it.second })
            .orElse(null)
            ?: return null
        if (score < MIN_CE) return null

        val hasStar = (star.findIn(screen.gray(card.part(STAR)))?.score ?: 0.0) >= MIN_STAR

        return if (hasStar) keys.last() else keys.first()
    }

    private fun mysticCode(screen: Pixels): String? {
        val area = screen.gray(if (PartyScreenReader.isLong(screen)) LONG_MYSTIC_CODE else MYSTIC_CODE)

        return mysticCodes.mapValues { (_, picture) -> picture.findIn(area)?.score ?: 0.0 }
            .maxByOrNull { it.value }
            ?.takeIf { it.value >= MIN_MYSTIC_CODE }
            ?.key
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5

        /** Where the picture of the servant starts */
        val CORNER = HudArea(0.0, 290.0, 0.0, 0.0)

        /** From the left end of a card. It shows a strip of the portrait, which is 128 pixels wide at a scale of 100%. */
        val CE = HudArea(82.0, 888.0, 208.0, 128.0)
        const val PORTRAIT = 128
        val CE_SCALES = 120 until 195 step 5

        /** A quarter of its size is enough to compare it. */
        const val CE_WIDTH = 26
        const val CE_HEIGHT = 16
        const val MIN_CE = 0.88

        val STAR = HudArea(318.0, 976.0, 60.0, 64.0)
        const val MIN_STAR = 0.75

        val MYSTIC_CODE = HudArea(40.0, 1288.0, 140.0, 140.0)
        val LONG_MYSTIC_CODE = HudArea(211.0, 1228.0, 140.0, 140.0)
        const val MIN_MYSTIC_CODE = 0.90
    }
}
