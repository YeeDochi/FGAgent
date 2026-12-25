package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.account.AccountReaders
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuStage
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.fgagent.account.OriginListReader
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Side
import io.github.fate_grand_automata.scripts.fgagent.account.Tile
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.connectedParts
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels
import kotlin.math.abs

/** What a party costs, and how much it may cost */
data class PartyCost(val used: Int, val limit: Int)

/** What has to be known about the pictures of the party screen and its lists */
class PartyReaders(
    val menus: MenuFinder,
    val lists: OriginListReader,
    /** Who is on the cards of a list */
    val cards: (picture: MenuPicture, layout: ListLayout) -> List<Tile>,
    /** The cost above a list, `null` if it can't be read */
    val cost: (picture: MenuPicture) -> PartyCost?,
    /** `null` = only the party screen of the menu is known */
    val beforeBattle: BattlePartyReader? = null,
    /** Who is in the party. `null` = nobody can tell, so everybody is taken out for another party */
    val shown: ((picture: MenuPicture) -> ShownParty)? = null,
) {
    companion object {
        /** @param digits those of item counts */
        fun of(
            readers: AccountReaders,
            digits: Map<String, Pixels>,
            beforeBattle: BattlePartyReader? = null,
            shown: ShownPartyReader? = null,
        ) = PartyReaders(
            readers.menus,
            readers.lists,
            cards = { picture, layout ->
                if (layout == ListLayout.PartyCraftEssences) {
                    readers.lists.read(picture, layout, readers.craftEssences)
                } else {
                    readers.lists.read(picture, layout)
                }
            },
            cost = PartyCostReader(digits)::read,
            beforeBattle,
            shown = shown?.let { reader -> { reader.read(it.screen) } },
        )
    }
}

/** The party screen before a battle. It looks like that of the menu, but the support is there already. */
interface BattlePartyReader {
    /** Whether this is it, with the button that starts the battle. While there are changes, another button is in its place. */
    fun isShown(picture: MenuPicture): Boolean

    /** The place of the support, `null` if it can't be told */
    fun support(picture: MenuPicture): Int?
}

/**
 * All pictures have to be 720 pixels high.
 *
 * @param buttons what the one that starts the battle can look like
 */
internal class LiveBattlePartyReader(buttons: List<Pixels>, private val reader: PartyScreenReader) : BattlePartyReader {
    private val buttons = buttons.map { GrayImage.of(it) }

    override fun isShown(picture: MenuPicture): Boolean {
        val screen = picture.screen
        val area = GrayImage.of(screen, screen.width - WIDTH, screen.height - HEIGHT, WIDTH, HEIGHT)

        return buttons.any { (it.findFast(area, 1)?.score ?: 0.0) >= MIN_BUTTON }
    }

    override fun support(picture: MenuPicture) = reader.supportPlace(picture.screen, centerX = picture.screen.width)

    private companion object {
        /** Of the lower right corner */
        const val WIDTH = 450
        const val HEIGHT = 150
        const val MIN_BUTTON = 0.8
    }
}

/** Reads "TOTAL COST: 44 / 58" above the lists. A port of `read_total_cost` in `harness/party_setup.py` in FGAgent. */
internal class PartyCostReader(digits: Map<String, Pixels>) {
    private val digits = Glyphs(List(10) { GrayImage.of(digits.getValue(it.toString())) })

    private class Box(val left: Int, val top: Int, val right: Int, val bottom: Int) {
        val height get() = bottom - top + 1
        val x get() = (left + right + 1) / 2.0
        val y get() = (top + bottom + 1) / 2.0
    }

    /** `null` if a digit is not certain */
    fun read(picture: MenuPicture): PartyCost? {
        val area = picture.crop(
            COLUMNS.first + picture.stage.shift(Side.Left) - MARGIN,
            ROWS.first - MARGIN,
            COLUMNS.count() + 2 * MARGIN,
            ROWS.count() + 2 * MARGIN,
        )
        val inside = MARGIN until area.width - MARGIN
        val isInk = BooleanArray(area.values.size) {
            area.values[it] > INK && it % area.width in inside && it / area.width in MARGIN until area.height - MARGIN
        }
        val boxes = connectedParts(isInk, area.width).map { part ->
            Box(
                left = part.minOf { it % area.width },
                top = part.minOf { it / area.width },
                right = part.maxOf { it % area.width },
                bottom = part.maxOf { it / area.width },
            )
        }.filter { it.height > MIN_HEIGHT }.sortedBy { it.left }
        if (boxes.size !in 3..7) return null

        // It is taller than the digits
        val slash = boxes.indices.maxBy { boxes[it].height }
        val small = area.resizeArea((area.width * SIZE).round(), (area.height * SIZE).round())
        val texts = listOf(boxes.take(slash), boxes.drop(slash + 1)).map { part ->
            part.map { digit(small, it) ?: return null }.joinToString("")
        }

        return PartyCost(texts[0].toIntOrNull() ?: return null, texts[1].toIntOrNull() ?: return null)
    }

    private fun digit(small: GrayImage, box: Box): Int? {
        val (first, second) = digits.match(small, box.x * SIZE, box.y * SIZE).map { it.score }.withIndex()
            .sortedByDescending { it.value }

        return first.index.takeIf { first.value >= MIN_DIGIT && first.value - second.value >= MIN_DIGIT_LEAD }
    }

    private companion object {
        val ROWS = 165..224
        val COLUMNS = 360..639
        const val MARGIN = 20
        const val INK = 150
        const val MIN_HEIGHT = 25

        /** Of the digits of item counts, compared to these */
        const val SIZE = 0.65
        const val MIN_DIGIT = 0.8
        const val MIN_DIGIT_LEAD = 0.08
    }
}

internal val PLACES = (0..5).toList()

/** The middle of each place of a party */
internal val PLACE_X = listOf(200, 500, 800, 1122, 1422, 1722)

/** Where it says SELECT or SUPPORT */
private const val WORD_Y = 457

/** How much higher the places are on a long screen */
internal const val WIDE_CARDS = 37

/** @param place of the party screen, from 0 */
internal fun MenuFinder.isInPlace(picture: MenuPicture, word: MenuWord, place: Int): Boolean {
    val stage = picture.stage

    return isAt(picture, word, stage.x(Point(PLACE_X[place], 0)), if (stage.isWide) WORD_Y - WIDE_CARDS else WORD_Y)
}

/**
 * Which party is on the party screen, from 1, by the row of dots above its name. `null` if that isn't clear.
 *
 * This is a port of `party_dot` in `harness/vision.py` in FGAgent.
 */
internal fun MenuPicture.partyNumber(): Int? {
    val left = MenuStage.WIDTH / 2 + stage.shift(Side.Middle) - DOTS_WIDTH / 2
    val columns = DOTS_WIDTH
    val isYellow = BooleanArray(columns * DOT_ROWS.count()) { i ->
        val x = ((left + i % columns + 0.5) * scale).toInt().coerceIn(0, screen.width - 1)
        val y = ((DOT_ROWS.first + i / columns + 0.5) * scale).toInt().coerceIn(0, screen.height - 1)
        val (h, s, v) = toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])

        h in 18..32 && s > 150 && v > 140
    }
    val dot = connectedParts(isYellow, columns).filter { it.size >= MIN_DOT }.singleOrNull() ?: return null
    val xs = dot.map { it % columns }
    val ys = dot.map { it / columns }
    val sides = listOf(xs, ys).map { it.max() - it.min() + 1 }
    if (sides.any { it !in DOT_SIDE } || dot.size < sides[0] * sides[1] / 2) return null

    val fromMiddle = xs.average() + 0.5 - DOTS_WIDTH / 2
    val index = (fromMiddle / DOT_PITCH).round()

    return (index + PARTIES / 2 + 1).takeIf { it in 1..PARTIES && abs(fromMiddle - DOT_PITCH * index) <= 9 }
}

/** The game has so many */
internal const val PARTIES = 15

/** From one dot to the next */
internal const val DOT_PITCH = 37.5
private const val DOTS_WIDTH = 580
private val DOT_ROWS = 46..100
private val DOT_SIDE = 10..24
private const val MIN_DOT = 30
