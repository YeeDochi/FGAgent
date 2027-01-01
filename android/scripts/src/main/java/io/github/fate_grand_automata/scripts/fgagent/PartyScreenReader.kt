package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces.Card
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Side
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HsvCrop
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.connectedParts
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.gray
import io.github.fate_grand_automata.scripts.hud.median
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.max

/** Levels of a servant, as the party screen shows them. `null` = can't be told */
data class ServantLevels(
    /** 1 for a skill that is still locked */
    val skills: List<Int>? = null,
    val np: Int? = null,
    /** Of the second and the fifth append skill, 0 = locked. Only the account knows them. */
    val append2: Int? = null,
    val append5: Int? = null,
    /** Of the command codes on the five cards. Only the account knows them, too. */
    val codes: List<Int>? = null,
    /** How many Rank Up quests are done for each skill, then for the NP. Only the account knows that, too. */
    val rankUps: List<Int>? = null,
    /** Of the servant. This and the next two are only read from the party screen, see [PartyNumberReader]. */
    val level: Int? = null,
    /** With Fous and the Craft Essence */
    val hp: Int? = null,
    val atk: Int? = null,
) {
    /** Whether everything is known that the bar on the party screen shows */
    val isComplete get() = skills != null && np != null

    /** What this one doesn't know comes from [other]. */
    fun orElse(other: ServantLevels?) = ServantLevels(
        skills ?: other?.skills,
        np ?: other?.np,
        append2 ?: other?.append2,
        append5 ?: other?.append5,
        codes ?: other?.codes,
        rankUps ?: other?.rankUps,
        level ?: other?.level,
        hp ?: other?.hp,
        atk ?: other?.atk,
    )

    companion object {
        // Skills are unlocked in this order
        private val LOCKED = Regex("(10|[1-9])/(10|[1-9]|-)/- ([1-5])")
        private val NUMBER = Regex("[0-9]{1,2}")

        /** "7/10/1 2" are the levels of the skills and the NP. "4/-/- 2" has locked skills. */
        fun parse(bar: String): ServantLevels {
            val text = bar.replace(Regex("[^0-9/\\-$UNREADABLE]+"), " ").replace(Regex("\\s*/\\s*"), "/").trim()
            LOCKED.matchEntire(text)?.destructured?.let { (first, second, np) ->
                return ServantLevels(listOf(first.toInt(), second.toIntOrNull() ?: 1, 1), np.toInt())
            }

            val levels = text.replace('-', ' ').trim()
            var fields = levels.split('/')
            if (fields.size != 3) {
                // A slash was lost, but the numbers may still be apart
                fields = levels.replace('/', ' ').split(' ').filter { it.isNotEmpty() }
                if (fields.size != 4) return ServantLevels()
                fields = fields.take(2) + "${fields[2]} ${fields[3]}"
            }

            val last = fields[2]
            var third = last.substringBeforeLast(' ', "")
            var np = last.substringAfterLast(' ')
            if (third.isEmpty()) {
                // No gap before the level of the NP: "10/10/105"
                val isBoth = last.isNotEmpty() && last.all { it.isDigit() } && last.toInt() > MAX_SKILL
                third = if (isBoth) last.dropLast(1) else last
                np = if (isBoth) last.takeLast(1) else ""
            }
            val skills = (fields.take(2) + third).map { level(it.replace(" ", ""), MAX_SKILL) }

            return ServantLevels(skills.filterNotNull().takeIf { it.size == skills.size }, level(np, MAX_NP))
        }

        private fun level(text: String, most: Int) =
            text.takeIf { NUMBER.matches(it) }?.toInt()?.takeIf { it in 1..most }

        private const val MAX_SKILL = 10
        private const val MAX_NP = 5
    }
}

/** Stands for something in a status bar that is not a known character */
internal const val UNREADABLE = '\uFFFD'

/**
 * What the party screen shows before a quest. A "place" is one of the six cards, 0-based from the left.
 *
 * @param places those with a servant. Everywhere else, a party has no gaps.
 * @param support the place of the support, `null` if it can't be told
 * @param levels by place. The bar with the levels of the skills changes about every two seconds, so those may be missing.
 */
class PartyScreen(val places: List<Int>, val support: Int?, val levels: Map<Int, ServantLevels>) {
    /** The position of the support in a party without gaps */
    val supportMember get() = places.indexOf(support).takeIf { it >= 0 }

    /** By the position in a party without gaps */
    val memberLevels get() = places.withIndex().mapNotNull { (i, place) -> levels[place]?.let { i to it } }.toMap()
}

/**
 * Where everything is on the party screen before a battle. A longer screen has it further up, so it is measured from the word for
 * the cost at the lower end of each card, and the Mystic Code from the text beside it.
 *
 * Both pictures were cut from a screen that is 720 pixels high.
 */
class PartyPlaces(cost: Pixels, mysticCode: Pixels) {
    private val cost = GrayImage.of(cost)
    private val mysticCode = GrayImage.of(mysticCode)

    /** Where a card stands, in script coordinates. @param up how much higher than on a screen of 1920x1080 */
    internal class Card(val left: Int, private val up: Int) {
        /** Of the word for the cost, on a screen 720 pixels high */
        val costTop get() = (COST_Y - up) / 2

        /** @param area from the left end of the card, and from the top of a screen of 1920x1080 */
        fun part(area: HudArea) = area.copy(x = left + area.x, y = area.y - up)
    }

    /**
     * All six, also those without a servant. Empty if nobody is there or something covers them.
     *
     * @param screen the game area at 720p
     * @param centerX the middle of the screen in script coordinates
     */
    internal fun cards(screen: Pixels, centerX: Int): List<Card> {
        val lefts = CARDS.map { centerX + it }
        val best = lefts.mapNotNull { left ->
            val area =
                HudArea(
                    left + COST_X - SLACK,
                    COST_ROWS.first.toDouble(),
                    cost.width * 2 + 2 * SLACK,
                    COST_ROWS.count().toDouble(),
                )

            cost.findFast(screen.gray(area), 1)
        }.maxByOrNull { it.score }?.takeIf { it.score >= MIN_SCORE } ?: return emptyList()
        val up = COST_Y - (COST_ROWS.first + best.y * 2)

        return lefts.map { Card(it, up) }
    }

    /** Where the picture of the Mystic Code is. `null` if the button isn't there, as in a party with changes */
    internal fun mysticCode(screen: Pixels): HudArea? {
        val rows =
            HudArea(
                0.0,
                MYSTIC_CODE_ROWS.first.toDouble(),
                screen.width.toDouble(),
                MYSTIC_CODE_ROWS.count().toDouble(),
            )
        val text = mysticCode.findFast(screen.gray(rows), 2)?.takeIf { it.score >= MIN_SCORE } ?: return null

        return HudArea(
            text.x * 2 + MYSTIC_CODE.x,
            MYSTIC_CODE_ROWS.first + text.y * 2 + MYSTIC_CODE.y,
            MYSTIC_CODE.width,
            MYSTIC_CODE.height,
        )
    }

    /** The middle of the button with the Mystic Code, which opens the Master Equipment. @param picture 720 pixels high */
    internal fun equipmentButton(picture: MenuPicture) = mysticCode(picture.screen)?.let {
        Point(((it.x + it.width / 2) * TO_MENU).round(), ((it.y + it.height / 2) * TO_MENU).round(), Side.Left)
    }

    private companion object {
        /** From script coordinates to those of the menus */
        const val TO_MENU = 0.75

        /** Left ends of the cards from the middle of the screen */
        val CARDS = listOf(-1200, -800, -400, 29, 430, 829)

        // The upper left corner of the word on a card, from its left end and on a screen of 1920x1080
        const val COST_X = 6.0
        const val COST_Y = 1190
        val COST_ROWS = 1110..1240
        const val SLACK = 12.0

        /** From the upper left corner of the text, which is to the right of the picture */
        val MYSTIC_CODE = HudArea(-170.0, -16.0, 140.0, 140.0)
        val MYSTIC_CODE_ROWS = 1160..1439

        // What is there scores 0.92 or more, others up to 0.57
        const val MIN_SCORE = 0.8
    }
}

/**
 * Reads the party screen.
 *
 * This is a port of `harness/party_reader.py` in FGAgent, without the append skills. Both have to read the same from the
 * same picture. Only this one has [numbers].
 *
 * @param digits pictures of digits, by names that start with the digit
 * @param numbers for level, HP and ATK. Without it, they aren't read.
 */
class PartyScreenReader(
    digits: Map<String, Pixels>,
    private val places: PartyPlaces,
    private val numbers: PartyNumberReader? = null,
) {
    private val digits = digits.map { (name, picture) -> name.first() to MatchTemplate(GrayImage.of(picture)) }

    /**
     * @param screen the game area at 720p, in color
     * @param centerX the middle of the screen in script coordinates
     */
    fun read(screen: Pixels, centerX: Int): PartyScreen {
        val cards = places.cards(screen, centerX)
        val taken = cards.indices.filterNot { isEmpty(screen, cards[it]) }

        return PartyScreen(
            taken,
            supportPlace(screen, cards),
            taken.mapNotNull { place ->
                val card = cards[place]
                val bar = card.takeIf { showsLevels(HsvCrop(screen, it.part(ICON))) }
                    ?.let { ServantLevels.parse(text(screen, it.part(STATUS))) }

                (numbers?.read(screen, card)?.orElse(bar) ?: bar)?.let { place to it }
            }.toMap(),
        )
    }

    /** Whether level, HP and ATK are known, as far as they are read */
    fun hasNumbers(seen: ServantLevels?) = numbers?.isComplete(seen) ?: true

    /** The place of the support, `null` if it can't be told */
    fun supportPlace(screen: Pixels, centerX: Int) = supportPlace(screen, places.cards(screen, centerX))

    private fun supportPlace(screen: Pixels, cards: List<Card>) =
        cards.indices.filter { hasSupportRibbon(screen, cards[it]) }.singleOrNull()

    /** A gray card that says "SELECT" has no color at all. */
    private fun isEmpty(screen: Pixels, card: Card) = listOf(RIBBON, STATUS).all {
        val crop = HsvCrop(screen, card.part(it))

        crop.s.average() < 8 && crop.v.average() > 60 && crop.v.average() < 235
    }

    /** It is red and white. */
    private fun hasSupportRibbon(screen: Pixels, card: Card): Boolean {
        val crop = HsvCrop(screen, card.part(RIBBON))
        val white = crop.h.indices.count { crop.s[it] < 40 && crop.v[it] > 215 }
        val red = crop.h.indices.count { (crop.h[it] < 8 || crop.h[it] > 170) && crop.s[it] > 110 }

        return white > 0.45 * crop.h.size && red > 0.06 * crop.h.size
    }

    /** The bar has a yellow icon while it shows the levels of the skills, and a blue one for the append skills. */
    private fun showsLevels(icon: HsvCrop): Boolean {
        fun isIn(hues: IntRange) =
            BooleanArray(icon.h.size) { icon.h[it] in hues && icon.s[it] > 90 && icon.v[it] > 120 }

        val masks = listOf(isIn(18..36), isIn(82..125))
        // The picture around the icon can have either color, but it goes on past the edge
        val counts = listOf(
            masks.map { mask -> innerParts(mask, icon.width, icon.height).sumOf { it.size } },
            masks.map { mask -> mask.count { it } },
        )
        val (yellow, blue) = counts.firstOrNull { it.max() >= 0.04 * icon.h.size } ?: return false

        return yellow > blue
    }

    /** Parts that don't touch the edge */
    private fun innerParts(mask: BooleanArray, width: Int, height: Int) = connectedParts(mask, width)
        .filter { part ->
            part.none {
                it % width == 0 || it % width == width - 1 || it < width ||
                    it >= width * (height - 1)
            }
        }

    private class Character(val left: Int, val right: Int, val value: Char)

    private fun text(screen: Pixels, area: HudArea): String {
        val text = StringBuilder()
        var end = 0
        for (character in characters(screen, area)) {
            val gap = character.left - end
            when {
                // The icon of the NP
                text.isNotEmpty() && gap in 42..64 -> text.append(' ')

                // Characters are at most 12 apart, so one is missing here
                gap > 15 -> text.append(UNREADABLE)
            }
            text.append(character.value)
            end = character.right
        }

        return text.toString()
    }

    /** White or yellow characters have a black outline, which keeps each apart from the art behind it. */
    private fun characters(screen: Pixels, area: HudArea): List<Character> {
        val bar = Bar(screen, area)
        val ink = BooleanArray(bar.pixels.size) {
            val (h, s, v) = bar.pixels[it]

            (s < 60 && v > 170) || (h in 20..34 && s > 90 && v > 200)
        }

        return connectedParts(ink, bar.width).mapNotNull { part ->
            val glyph = Glyph(part, bar.width)
            val middle = glyph.top + glyph.height / 2.0
            val fits = when {
                glyph.height >= DIGIT_HEIGHT -> glyph.height <= 26 && glyph.width in 6..20 && glyph.top in 8..15

                glyph.height >= SLASH_HEIGHT ->
                    glyph.width in 7..14 &&
                        glyph.top in 10..17 &&
                        part.size < 0.42 * glyph.width * glyph.height

                // A dash is at 23. The bar across the icon of the NP is as wide, at 17
                else -> glyph.height in 2..6 && glyph.width in 5..15 && middle in 20.0..28.0
            }
            if (!fits || bar.outline(glyph) > MAX_OUTLINE) return@mapNotNull null

            val value = when {
                glyph.height >= DIGIT_HEIGHT -> digit(glyph) ?: UNREADABLE
                glyph.height >= SLASH_HEIGHT -> '/'
                else -> '-'
            }
            Character(glyph.left, glyph.left + glyph.width, value)
        }.sortedBy { it.left }
    }

    /** Hue, saturation and value of a status bar, always at the same size */
    private class Bar(screen: Pixels, area: HudArea) {
        val pixels: List<Triple<Int, Int, Int>>
        val width: Int

        init {
            val left = (area.x * SCRIPT_TO_IMAGE).round()
            val top = (area.y * SCRIPT_TO_IMAGE).round()
            val oldWidth = (area.width * SCRIPT_TO_IMAGE).round()
            val oldHeight = (area.height * SCRIPT_TO_IMAGE).round()
            width = (oldWidth * HEIGHT / oldHeight.toDouble()).round()

            val (blue, green, red) = (0..2).map { channel ->
                GrayImage(
                    oldWidth,
                    oldHeight,
                    FloatArray(oldWidth * oldHeight) {
                        val x = (left + it % oldWidth).coerceIn(0, screen.width - 1)
                        val y = (top + it / oldWidth).coerceIn(0, screen.height - 1)
                        screen[x, y, channel].toFloat()
                    },
                ).resizeCubic(width, HEIGHT).values
            }
            pixels = List(width * HEIGHT) { toHsv(blue[it].toInt(), green[it].toInt(), red[it].toInt()) }
        }

        /** How bright it is two pixels away from [glyph] */
        fun outline(glyph: Glyph): Double {
            val around = mutableListOf<Int>()
            for (y in max(glyph.top - 2, 0)..minOf(glyph.top + glyph.height + 1, HEIGHT - 1)) {
                for (x in max(glyph.left - 2, 0)..minOf(glyph.left + glyph.width + 1, width - 1)) {
                    if (glyph.distance(x, y) == 2) around += pixels[y * width + x].third
                }
            }

            return if (around.isEmpty()) 255.0 else around.median()
        }
    }

    private class Glyph(part: List<Int>, barWidth: Int) {
        val left = part.minOf { it % barWidth }
        val top = part.minOf { it / barWidth }
        val width = part.maxOf { it % barWidth } - left + 1
        val height = part.maxOf { it / barWidth } - top + 1
        private val ink = BooleanArray(width * height).also { ink ->
            part.forEach { ink[(it / barWidth - top) * width + it % barWidth - left] = true }
        }

        fun isInk(x: Int, y: Int) =
            x in left until left + width && y in top until top + height && ink[(y - top) * width + x - left]

        /** To the nearest pixel of this glyph, 3 if it is further than 2 */
        fun distance(x: Int, y: Int): Int {
            var nearest = 3
            for (dy in -2..2) {
                for (dx in -2..2) {
                    if (isInk(x + dx, y + dy)) nearest = minOf(nearest, max(abs(dx), abs(dy)))
                }
            }

            return nearest
        }
    }

    private fun digit(glyph: Glyph): Char? {
        // Keep the shape, so that "1" is not stretched into a solid block
        val side = max(glyph.width, (glyph.height * SAMPLE_WIDTH / SAMPLE_HEIGHT.toDouble()).round())
        val before = (side - glyph.width) / 2
        val picture = GrayImage(
            side,
            glyph.height,
            FloatArray(side * glyph.height) {
                if (glyph.isInk(glyph.left - before + it % side, glyph.top + it / side)) 255f else 0f
            },
        ).resizeArea(SAMPLE_WIDTH, SAMPLE_HEIGHT)
        val (digit, score) = digits.map { (digit, sample) ->
            digit to sample.scoreAt(picture, 0, 0)
        }.maxBy { it.second }

        return digit.takeIf { score >= MIN_SCORE }
    }

    private companion object {
        private const val SCRIPT_TO_IMAGE = 0.5

        // Parts of a card
        private val RIBBON = HudArea(147.0, 367.0, 220.0, 49.0)
        private val ICON = HudArea(4.0, 814.0, 50.0, 54.0)
        private val STATUS = HudArea(55.0, 814.0, 312.0, 54.0)

        /** Of a status bar on a 1080p screenshot. The sizes of the characters are for that. */
        private const val HEIGHT = 40
        private const val DIGIT_HEIGHT = 21
        private const val SLASH_HEIGHT = 15
        private const val MAX_OUTLINE = 90

        private const val SAMPLE_WIDTH = 16
        private const val SAMPLE_HEIGHT = 24
        private const val MIN_SCORE = 0.75
    }
}
