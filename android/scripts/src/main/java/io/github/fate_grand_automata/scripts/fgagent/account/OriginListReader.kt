package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.hud.CubicSample
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import java.util.stream.Collectors
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Where a list of cards is on a screen of 1920x1080.
 *
 * @param zoom size of the cards compared to the Spirit Origin List with eight in a row, where all else was measured
 * @param left of the first card
 * @param view rows of the screen that show the list
 * @param swipeX beside the cards. If the scroll bar is close to it, it would be dragged instead
 * @param barX inside the groove of the scroll bar
 * @param barY upper end of its handle at the top of the list, and lower end of it at the bottom
 * @param covered rows of a card with text on the portrait
 * @param skills how many skill levels the cards show
 * @param wideShift how far the cards are off the middle on a long screen
 * @param isParty whether it is there to change a party. Its members have no metal on their cards then
 */
enum class ListLayout(
    val columns: Int,
    val zoom: Double,
    val left: Int,
    val view: IntRange,
    val swipeX: Int,
    val barX: IntRange,
    val barY: IntRange,
    val covered: IntRange? = null,
    val skills: Int = 0,
    private val wideShift: Double = 0.0,
    private val barSide: Side = Side.Middle,
    val isParty: Boolean = false,
) {
    /** The Spirit Origin List with eight in a row */
    Origins(8, 1.0, 125, 262..1062, 1809, 1850..1871, 267..1057, wideShift = 26.5, barSide = Side.Right),

    /** To choose a servant for skill enhancement, with the largest cards */
    Skills(5, 1.3418, 113, 292..1080, 1210, 1509..1528, 312..1027, covered = 82..114, skills = 3),

    /** The same to raise the level. A bonus of the day is written over the portrait. */
    Levels(5, 1.3418, 113, 292..1080, 1210, 1509..1528, 312..1027, covered = 60..114),

    /** The same for append skills */
    Appends(6, 1.3418, 141, 292..1080, 1520, 1852..1871, 312..1027, covered = 82..114, skills = 5),

    /** To choose a servant for a place of a party, with the largest cards */
    PartyServants(
        6, 1.3418, 141, 270..1080, 1520, 1852..1871, 283..1059,
        covered = 114..140, wideShift = 7.0, barSide = Side.Right, isParty = true,
    ),

    /** The same for its Craft Essence */
    PartyCraftEssences(
        6, 1.3418, 145, 538..1080, 1520, 1852..1871, 548..1057,
        covered = 100..180, wideShift = 3.0, barSide = Side.Right, isParty = true,
    ),
    ;

    fun shift(stage: MenuStage) = stage.shift(Side.Middle) + if (stage.isWide) wideShift else 0.0

    /** The scroll bar's handle. A short list has none. */
    fun barHandle(picture: MenuPicture): IntRange? {
        val shift = picture.stage.shift(barSide)

        return picture.barHandle(barX.first + shift..barX.last + shift, view.first - 6..view.last + 6)
    }

    /** How much of the whole list is above the lower end of the screen. `null` if it is short, or the bar is elsewhere. */
    fun shareSeen(picture: MenuPicture): Double? {
        val bar = barHandle(picture) ?: return null

        return ((bar.last - barY.first) / (barY.last - barY.first).toDouble()).coerceIn(0.0, 1.0)
    }
}

enum class Metal(vararg val color: Int) {
    Gold(44, 178, 219),
    Silver(175, 175, 175),
    Bronze(99, 127, 142),
    ;

    companion object {
        fun of(rarity: Int) = when (rarity) {
            4, 5 -> Gold
            3 -> Silver
            else -> Bronze
        }
    }
}

/**
 * A card in a list.
 *
 * @param x and [y] its upper left corner at the size at which the cards were measured
 * @param metal `null` for members of the party in a list that is there to change it, and for other cards of the same servants
 * @param level and [maxLevel] `null` if they could not be read
 * @param skills of three skills or five append skills, 0 = not unlocked yet. `null` if they could not be read
 * @param card `null` if it isn't certain which one it is
 * @param guess for the log, if [card] is not certain
 * @param isNpUp a card that only raises the Noble Phantasm of the servant
 * @param className of an ember or Fou, "ALL" = for every class. `null` if it isn't certain
 */
data class Tile(
    val row: Int,
    val column: Int,
    val x: Int,
    val y: Int,
    val metal: Metal?,
    val level: Int? = null,
    val maxLevel: Int? = null,
    val skills: List<Int>? = null,
    val card: CardInfo? = null,
    val guess: String = "",
    val score: Double = 0.0,
    val isNpUp: Boolean = false,
    val className: String? = null,
) {
    /** Embers, Fous and cards for a Noble Phantasm: nothing that fights */
    val isMaterial get() = isNpUp || (card != null && card.kind != CardInfo.Kind.Card)

    /** Can't be chosen */
    val isInParty get() = metal == null
}

/**
 * Reads the lists of cards: which servant or Craft Essence, its level and its skill levels.
 *
 * This is a port of `harness/spirit_list.py` in FGAgent. Both have to read the same from the same picture.
 *
 * @param digits "0" to "9", "slash" and "dash"
 * @param badges the diamonds with the class icons
 */
class OriginListReader(
    private val servants: CardBook,
    private val materials: CardBook,
    digits: Map<String, Pixels>,
    badges: Map<String, Pixels>,
) {
    private val levelGlyphs = Glyphs((DIGITS + "slash").map { GrayImage.of(digits.getValue(it)) })
    private val skillGlyphs = Glyphs((DIGITS + "slash" + "dash").map { GrayImage.of(digits.getValue(it)) })
    private val badges = badges.mapValues { (_, picture) -> badgeSignature(GrayImage.of(picture)) }

    /** The screen at the size where a card has its usual measures */
    private class View(val picture: MenuPicture, layout: ListLayout) {
        val scale = picture.scale * layout.zoom
        private val screen = picture.screen
        val middle = picture.stage.width / layout.zoom / 2
        val shift = (layout.shift(picture.stage) - picture.stage.shift(Side.Middle)) / layout.zoom

        private fun sample(left: Double, top: Double, width: Int, height: Int) =
            CubicSample((left + 0.5) * scale - 0.5, (top + 0.5) * scale - 0.5, scale, width, height)

        fun gray(centerX: Double, centerY: Double, width: Int, height: Int) =
            sample(centerX - (width - 1) / 2.0, centerY - (height - 1) / 2.0, width, height).of(picture.gray)

        /** Blue, green and red */
        fun colors(left: Int, top: Int, width: Int, height: Int): List<GrayImage> {
            val sample = sample(left.toDouble(), top.toDouble(), width, height)

            return List(3) { sample.of(screen, it) }
        }

        fun area(left: Double, top: Double, width: Double, height: Double) =
            FaceBook.Area(left * scale, top * scale, width * scale, height * scale)
    }

    // -- where the cards are ----------------------------------------------------------------------

    /**
     * The cards whose level, portrait and lower edge are all in view, by row. Empty if this isn't the list, or not with the
     * right number in a row.
     */
    fun findTiles(picture: MenuPicture, layout: ListLayout) = findTiles(View(picture, layout), layout)

    private fun findTiles(view: View, layout: ListLayout): List<Tile> {
        val xs = List(layout.columns) { column ->
            (view.middle + (layout.left - MenuStage.WIDTH / 2) / layout.zoom + view.shift + PITCH_X * column).round()
        }
        val start = (layout.view.first / layout.zoom).round()
        val end = (layout.view.last / layout.zoom).round()
        val bands = xs.map { Bands(view, it, start - ABOVE, end) }

        fun tops(phase: Int) = (0..3).map { (start + phase + PITCH_Y * it).round() }.filter { it + TILE_HEIGHT <= end }
        val phases = -ABOVE until PITCH_Y.round() - ABOVE
        val found = phases.map { phase ->
            tops(phase).flatMapIndexed { row, top ->
                xs.indices.mapNotNull { column ->
                    bands[column].metal(top)?.let { Tile(row, column, xs[column], top, it) }
                }
            }
        }

        val count = found.maxOf { it.size }
        if (count == 0) return emptyList()
        // The strip is a little higher than what is looked at
        val best = found.filter { it.size == count }
        val tiles = best[best.size / 2]
        if (layout.isParty) {
            return withMembers(
                tiles.filter {
                    bands[it.column].startsAt(it.y, it.metal!!)
                },
                tiles[0],
                xs,
                layout,
            )
        }

        val firstRow = tiles.filter { it.row == 0 && bands[it.column].startsAt(it.y, it.metal!!) }.map { it.column }
        val isShort = firstRow == firstRow.indices.toList()

        // The whole list may be one short row
        return if (firstRow.size < layout.columns * MIN_COLUMN_SHARE && (count > firstRow.size || !isShort)) {
            emptyList()
        } else {
            tiles
        }
    }

    /**
     * Every place without metal before the last card is a member of the party, or another card of the same servant. How many
     * are in a row can't be told from so few strips. The button below the list shows that.
     *
     * @param some any card, to know where the rows are
     */
    private fun withMembers(others: List<Tile>, some: Tile, xs: List<Int>, layout: ListLayout): List<Tile> {
        val isList =
            others.map { it.column }.distinct().size >= layout.columns / 2.0 ||
                others.map { it.row }.distinct().size == 1
        if (others.isEmpty() || !isList) return emptyList()
        val byPlace = others.associateBy { it.row to it.column }
        val last = others.maxOf { it.row * layout.columns + it.column }

        return (0..last).map { place ->
            val (row, column) = place / layout.columns to place % layout.columns
            val y = others.firstOrNull { it.row == row }?.y ?: (some.y + PITCH_Y * (row - some.row)).round()

            byPlace[row to column] ?: Tile(row, column, xs[column], y, metal = null)
        }
    }

    /** The left ends of all strips under the portraits of a column. Each has one flat colour. */
    private class Bands(view: View, x: Int, private val top: Int, end: Int) {
        private val colors = view.colors(
            x + GAP.first,
            top + BAND_ROWS.first,
            BAND_COLUMNS.last + 1 - GAP.first,
            end - top,
        )

        fun metal(y: Int): Metal? {
            val means = DoubleArray(3)
            for (c in 0..2) {
                var sum = 0.0
                var squares = 0.0
                for (row in BAND_ROWS) {
                    for (column in BAND_COLUMNS) {
                        val value = at(c, column, y, row)
                        sum += value
                        squares += value * value
                    }
                }
                means[c] = sum / BAND_SIZE
                if (squares / BAND_SIZE - means[c] * means[c] > BAND_NOISE * BAND_NOISE) return null
            }

            return Metal.entries.minBy { off(it, means) }.takeIf { off(it, means) <= METAL_TOLERANCE }
        }

        /**
         * Whether a card starts here, rather than going on from the left as in a list with fewer columns. The moving light of
         * the background can have the colour of the metal, so this says something about a row and not about one card.
         */
        fun startsAt(y: Int, metal: Metal): Boolean {
            val means = DoubleArray(3) { c ->
                BAND_ROWS.sumOf { row -> GAP.sumOf { at(c, it, y, row) } } / (BAND_ROWS.count() * GAP.count())
            }

            return off(metal, means) > METAL_TOLERANCE
        }

        private fun at(color: Int, x: Int, y: Int, row: Int) =
            colors[color][x - GAP.first, y - top + row - BAND_ROWS.first].toDouble()

        private fun off(metal: Metal, means: DoubleArray) = (0..2).maxOf { abs(means[it] - metal.color[it]) }
    }

    // -- who it is --------------------------------------------------------------------------------

    private class Found(val card: CardInfo?, val score: Double, val lead: Double)

    private fun match(view: View, tile: Tile, book: CardBook, covered: IntRange? = null): Found {
        val places = SHIFTS.flatMap { dy -> SHIFTS.map { dx -> dx to dy } }
        val match = book.faces.find(
            view.picture.screen,
            places.map { (dx, dy) -> view.area(tile.x + dx + FACE_X, tile.y + dy + FACE_Y, FACE_WIDTH, FACE_HEIGHT) },
            covered?.let { (it.first - FACE_Y) / FACE_HEIGHT..(it.last - FACE_Y) / FACE_HEIGHT },
            areClose = true,
        )

        return Found(book.cardOf(match.number), match.score, match.lead)
    }

    /** "saber" to "berserker" or "ALL", or `null` if it isn't certain */
    private fun className(view: View, tile: Tile): String? {
        val looks = listOf(-0.5, 0.0, 0.5).flatMap { dx ->
            listOf(-1.0, -0.5, 0.0, 0.5, 1.0).map { dy ->
                badgeSignature(
                    view.gray(
                        tile.x + dx + BADGE_X + (BADGE_WIDTH - 1) / 2.0,
                        tile.y + dy + BADGE_Y + (BADGE_HEIGHT - 1) / 2.0,
                        BADGE_WIDTH,
                        BADGE_HEIGHT,
                    ),
                )
            }
        }
        val scores = badges
            .map { (name, badge) ->
                name to
                    looks.maxOf { look -> look.indices.sumOf { (look[it] * badge[it]).toDouble() } }
            }
            .sortedByDescending { it.second }

        return scores[0].first.takeIf {
            scores[0].second >= MIN_BADGE &&
                scores[0].second - scores[1].second >= MIN_BADGE_LEAD
        }
    }

    // -- the levels -------------------------------------------------------------------------------

    /**
     * The text that ends at a place of the card. `null` if a character could be two.
     *
     * @param x middle of the last character on the card
     * @param pitch the distance to the next one
     */
    private fun text(view: View, tile: Tile, x: Double, y: Double, pitch: Double, glyphs: Glyphs, most: Int): String? {
        var text = ""
        for (i in 0 until most) {
            val scores = DoubleArray(CHARACTERS.length)
            // The list stops scrolling anywhere, also between two pixels
            for (dx in listOf(0.0, 0.5)) {
                for (dy in listOf(0.0, 0.5)) {
                    val look = view.gray(tile.x + x - pitch * i + dx, tile.y + y + dy, LOOK_WIDTH, LOOK_HEIGHT)
                    glyphs.match(look, LOOK_WIDTH / 2 + 0.0, LOOK_HEIGHT / 2 + 0.0)
                        .forEachIndexed { k, match -> scores[k] = max(scores[k], match.score) }
                }
            }
            val (first, second) = scores.withIndex().sortedByDescending { it.value }

            if (first.value < MIN_CHARACTER) break
            if (first.value - second.value < MIN_CHARACTER_LEAD) return null
            text = CHARACTERS[first.index] + text
        }

        return text
    }

    /** The place of a card can be one pixel off, which is too much for the small characters. */
    private fun <T : Any> atAnyHeight(tile: Tile, read: (Tile) -> T?) =
        sequenceOf(0, -1, 1).firstNotNullOfOrNull { read(tile.copy(y = tile.y + it)) }

    /** (level, highest level) of "90/90" */
    private fun level(view: View, tile: Tile): Pair<Int, Int>? {
        val parts = text(view, tile, LEVEL_X, LEVEL_Y, LEVEL_PITCH, levelGlyphs, MAX_LEVEL_TEXT)?.split('/')
        if (parts?.size != 2 || parts.any { it.isEmpty() || it[0] == '0' }) return null
        val (level, most) = parts.map { it.toInt() }
        // Grails raise it by 5, and by 2 above 90
        val isPossible = most == 1 || most % 5 == 0 || (most > 90 && most % 2 == 0)

        return (level to most).takeIf { level <= most && most <= MAX_LEVEL && isPossible }
    }

    /** The levels of "10/1/-", where "-" = 0 is not unlocked yet */
    private fun skills(view: View, tile: Tile, count: Int): List<Int>? {
        val parts =
            text(view, tile, SKILL_X, SKILL_Y, SKILL_PITCH, skillGlyphs, 3 * count - 1)?.split('/') ?: return null
        val levels = parts.map { part ->
            if (part == "-") 0 else part.toIntOrNull()?.takeIf { part[0] != '0' && it <= MAX_SKILL } ?: return null
        }

        return levels.takeIf { it.size == count }
    }

    // -- all together -----------------------------------------------------------------------------

    /**
     * What the screen shows.
     *
     * @param cards of another tab than that of the servants
     */
    fun read(picture: MenuPicture, layout: ListLayout, cards: CardBook = servants): List<Tile> {
        val view = View(picture, layout)

        return findTiles(view, layout).mapAtOnce { found ->
            val level = atAnyHeight(found) { level(view, it) }
            val tile = found.copy(
                level = level?.first,
                maxLevel = level?.second,
                skills = if (layout.skills > 0) atAnyHeight(found) { skills(view, it, layout.skills) } else null,
            )
            val who = match(view, tile, cards, layout.covered)
            val isSure = who.isSure() && who.lead >= MIN_LEAD &&
                (
                    tile.isInParty || Metal.of(who.card!!.rarity) == tile.metal ||
                        (who.card.number == MASH && who.card.className.isNotEmpty())
                    )

            // Craft Essences at level 1/1 are there to level others, and have collection numbers like those
            if (tile.maxLevel == 1 && cards === servants) {
                val material = match(view, tile, materials)
                if (material.isSure() && material.score > who.score && Metal.of(material.card!!.rarity) == tile.metal) {
                    return@mapAtOnce tile.copy(
                        card = material.card,
                        score = material.score,
                        className = className(view, tile),
                    )
                }
            }

            tile.copy(
                card = who.card.takeIf { isSure },
                guess = if (isSure) "" else "${who.card}?",
                score = who.score,
                isNpUp = isSure && tile.maxLevel == 1 && cards === servants,
            )
        }
    }

    /** With all cores, because a phone needs seconds for a page otherwise */
    private fun <T, R> List<T>.mapAtOnce(transform: (T) -> R): List<R> =
        parallelStream().map { transform(it) }.collect(Collectors.toList())

    private fun Found.isSure() = card != null && score >= MIN_SCORE

    private companion object {
        const val TILE_HEIGHT = 201

        /** A card may start this much above the view: only its frame is cut off. */
        const val ABOVE = 6

        // The strip under the portrait, left of its longest text "Noble Phantasm UP" and of the PARTY mark, and the gap to
        // the card on the left
        val BAND_ROWS = 182..196
        val BAND_COLUMNS = 6..20
        val GAP = -14..-5
        val BAND_SIZE = (BAND_ROWS.count() * BAND_COLUMNS.count()).toDouble()
        const val METAL_TOLERANCE = 16.0
        const val BAND_NOISE = 12.0

        /** Of the strips in a row that must be found, except in the last row of the list */
        const val MIN_COLUMN_SHARE = 0.75

        /** Her rarity rises with the story, so her metal says nothing. */
        const val MASH = 1

        // The part of the portrait that no badge, number or star covers
        const val FACE_X = 3.9 + 24 * 1.38
        const val FACE_Y = 4.5 + 34 * 1.38
        const val FACE_WIDTH = 80 * 1.38
        const val FACE_HEIGHT = 58 * 1.38
        val SHIFTS = -1..1

        // The right portrait scored 0.97, another servant at most 0.53
        const val MIN_SCORE = 0.80
        const val MIN_LEAD = 0.08

        // The diamond with the class. The right one scored 0.63 or more, others at most 0.35
        const val BADGE_X = 4
        const val BADGE_Y = 2
        const val BADGE_WIDTH = 44
        const val BADGE_HEIGHT = 48
        const val MIN_BADGE = 0.55
        const val MIN_BADGE_LEAD = 0.15

        val DIGITS = List(10) { it.toString() }
        const val CHARACTERS = "0123456789/-"
        const val MAX_LEVEL = 120
        const val MAX_SKILL = 10

        /** "100/120" */
        const val MAX_LEVEL_TEXT = 7
        const val LEVEL_X = 165.0
        const val LEVEL_Y = 22.8
        const val LEVEL_PITCH = 13.95
        const val SKILL_X = 166.4
        const val SKILL_Y = 136.6
        const val SKILL_PITCH = 14.2

        /** The part around a character that is looked at */
        const val LOOK_WIDTH = 33
        const val LOOK_HEIGHT = 35

        // Right ones scored 0.94 or more; an 8 on a 3 that was drawn differently 0.83
        const val MIN_CHARACTER = 0.88
        const val MIN_CHARACTER_LEAD = 0.08

        /** The diamond without the picture around it, for a product that is the correlation of two of them */
        private fun badgeSignature(gray: GrayImage): FloatArray {
            val middleX = (BADGE_WIDTH - 1) / 2.0
            val middleY = (BADGE_HEIGHT - 1) / 2.0
            val values = gray.values.filterIndexed { i, _ ->
                abs(i / BADGE_WIDTH - middleY) / (BADGE_HEIGHT / 2.0 - 3) +
                    abs(i % BADGE_WIDTH - middleX) / (BADGE_WIDTH / 2.0 - 1) < 0.95
            }
            val mean = values.average()
            val norm = sqrt(values.sumOf { (it - mean) * (it - mean) }) + 1e-6

            return FloatArray(values.size) { ((values[it] - mean) / norm).toFloat() }
        }
    }
}

/** From one row of a list to the next, at the size at which the cards were measured */
internal const val PITCH_X = 209.6
internal const val PITCH_Y = 223.6
