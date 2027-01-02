package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.hud.CubicSample
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import java.util.stream.Collectors
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Where a list of cards is on a screen of 1920x1080.
 *
 * @param zoom size of the cards compared to the Spirit Origin List with eight in a row, where all else was measured
 * @param left of the first card
 * @param view rows of the screen that show the list
 * @param besideList where to swipe if that is not between the last two columns. If the scroll bar is close to it, it would be
 * dragged instead
 * @param barX inside the groove of the scroll bar
 * @param barY upper end of its handle at the top of the list, and lower end of it at the bottom
 * @param covered rows of a card with text on the portrait
 * @param skills how many skill levels the cards show
 * @param isParty whether it is there to change a party. Its members have no metal on their cards then
 */
enum class ListLayout(
    val columns: Int,
    val zoom: Double,
    val left: Int,
    val view: IntRange,
    val barX: IntRange,
    val barY: IntRange,
    val covered: IntRange? = null,
    val skills: Int = 0,
    private val barSide: Side = Side.Middle,
    val isParty: Boolean = false,
    besideList: Int? = null,
) {
    /** The Spirit Origin List with eight in a row */
    Origins(8, 1.0, 125, 262..1062, 1850..1871, 267..1057, barSide = Side.Right, besideList = 1809),

    /** To choose a servant for skill enhancement, with the largest cards */
    Skills(5, 1.3418, 113, 292..1080, 1509..1528, 312..1027, covered = 82..114, skills = 3),

    /** The same to raise the level. A bonus of the day is written over the portrait, in two lines from 75 to 123. */
    Levels(5, 1.3418, 113, 292..1080, 1509..1528, 312..1027, covered = 74..124),

    /** The same for append skills */
    Appends(6, 1.3418, 141, 292..1080, 1852..1871, 312..1027, covered = 82..114, skills = 5),

    /**
     * To choose a servant for a place of a party, with eight in a row. It had the largest cards at first, which took more than twice
     * as many pages, and showed less than two rows of the Craft Essences.
     */
    PartyServants(
        8, 1.0, 141, 270..1080, 1852..1871, 283..1059,
        covered = 114..140, barSide = Side.Right, isParty = true,
    ),

    /** The same for its Craft Essence */
    PartyCraftEssences(
        8, 1.0, 145, 538..1080, 1852..1871, 548..1057,
        covered = 100..180, barSide = Side.Right, isParty = true,
    ),
    ;

    /**
     * Where to swipe: in the middle between the last two columns. The game takes a touch up to 8 pixels beside a card for one on
     * the card, and shows that dark until the finger is gone. In the list for a party that looks like a member of it.
     */
    val swipeX = besideList
        ?: (left + zoom * (PITCH_X * (columns - 2) + CARD_WIDTH + PITCH_X * (columns - 1)) / 2).round()

    /** Where the cards of a column begin if they go with the middle of the screen, at the size at which they were measured */
    internal fun columnX(stage: MenuStage, column: Int) =
        (stage.width / 2.0 + left - MenuStage.WIDTH / 2) / zoom + PITCH_X * column

    /** How far the cards that were found are to the right of where a screen of 1920x1080 has them */
    internal fun shift(stage: MenuStage, tiles: List<Tile>) =
        stage.shift(Side.Middle) + tiles.map { it.x - columnX(stage, it.column) }.average() * zoom

    /** The scroll bar's handle. A short list has none. */
    fun barHandle(picture: MenuPicture): IntRange? {
        val shift = picture.stage.shift(barSide)

        return picture.barHandle(barX.first + shift..barX.last + shift, view.first - 6..view.last + 6)
    }

    /** The column of the scroll bar on the screen */
    fun barMiddle(stage: MenuStage) = (barX.first + barX.last) / 2 + stage.shift(barSide)

    /** How much of the whole list is above the lower end of the screen. `null` if it is short, or the bar is elsewhere. */
    fun shareSeen(picture: MenuPicture): Double? {
        val bar = barHandle(picture) ?: return null

        return ((bar.last - barY.first) / (barY.last - barY.first).toDouble()).coerceIn(0.0, 1.0)
    }
}

/**
 * The strip under a portrait.
 *
 * @param color blue, green and red
 * @param noise how much it may vary. More than that of a flat colour is a pattern
 */
enum class Metal(vararg val color: Int, val noise: Int = Metal.FLAT) {
    Gold(44, 178, 219),
    Silver(175, 175, 175),
    Bronze(99, 127, 142),

    /** Above level 100 */
    GoldRed(43, 186, 230, noise = 30),

    /** A Grand Servant */
    Grand(237, 116, 12, noise = 20),
    ;

    val isFlat get() = noise == FLAT

    companion object {
        fun of(rarity: Int) = when (rarity) {
            4, 5 -> Gold
            3 -> Silver
            else -> Bronze
        }

        private const val FLAT = 12

        // Grails change the metal of one to three stars: from which highest level on (`NiceSvtGrailCost.json` of Atlas
        // Academy)
        private const val SILVER_FROM = 70
        private const val GOLD_FROM = 80
        private const val GOLD_RED_FROM = 101

        /** The lowest one of a servant. Lists in the order of the Noble Phantasms show the level of that instead. */
        private const val LOWEST_TOP = 20

        /** Whether a servant of this [rarity] may have the metal of the [tile]. One that isn't known says nothing. */
        fun isRight(rarity: Int, tile: Tile): Boolean {
            val usual = of(rarity)
            val top = tile.maxLevel

            return when {
                tile.metal == null || tile.metal == Grand -> true

                rarity == 0 -> tile.metal == usual

                top == null || top < LOWEST_TOP || top >= GOLD_RED_FROM ->
                    tile.metal in setOf(usual, Gold, GoldRed) || (rarity < 3 && tile.metal == Silver)

                top >= GOLD_FROM -> tile.metal == Gold

                top >= SILVER_FROM && rarity < 3 -> tile.metal == Silver

                else -> tile.metal == usual
            }
        }
    }
}

/**
 * A card in a list.
 *
 * @param x and [y] its upper left corner at the size at which the cards were measured
 * @param metal `null` if it is none of those that are known
 * @param level and [maxLevel] `null` if they could not be read
 * @param skills of three skills or five append skills, 0 = not unlocked yet. `null` if they could not be read
 * @param card `null` if it isn't certain which one it is
 * @param likely the one that it looks like most, whether that is certain or not
 * @param isNpUp a card that only raises the Noble Phantasm of the servant
 * @param className of an ember or Fou, "ALL" = for every class. `null` if it isn't certain
 * @param look a picture of the card, for the user. Only if something about it is not certain
 * @param isDark the game shows a card darker if it can't be chosen, e.g. as all of its skills are at the highest level
 * @param isInParty a member of the party in a list that is there to change it, or another card of the same servant. Can't be
 * chosen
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
    val likely: CardInfo? = card,
    val score: Double = 0.0,
    val isNpUp: Boolean = false,
    val className: String? = null,
    val isInParty: Boolean = false,
    val look: Pixels? = null,
    val isDark: Boolean = false,
) {
    /** Embers, Fous and cards for a Noble Phantasm: nothing that fights */
    val isMaterial get() = isNpUp || (card != null && card.kind != CardInfo.Kind.Card)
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

    /** Without the upper edge, which the Japanese label of a Craft Essence that somebody wears (装備中) covers */
    private val coveredGlyphs =
        Glyphs((DIGITS + "slash").map { GrayImage.of(digits.getValue(it)) }, rows = COVERED until GLYPH_HEIGHT)
    private val skillGlyphs = Glyphs((DIGITS + "slash" + "dash").map { GrayImage.of(digits.getValue(it)) })
    private val badges = badges.mapValues { (_, picture) -> badgeSignature(GrayImage.of(picture)) }

    /** The screen at the size where a card has its usual measures */
    private class View(val picture: MenuPicture, layout: ListLayout) {
        val scale = picture.scale * layout.zoom
        private val screen = picture.screen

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

    /**
     * The same, also with a first row whose upper end is above the view. In a list that shows less than two rows, no row may be there
     * as a whole. These cards only tell that it is the list, and where it stands.
     */
    fun findCutTiles(picture: MenuPicture, layout: ListLayout): List<Tile> {
        val height = (layout.view.last - layout.view.first) / layout.zoom
        val above = ceil(PITCH_Y + TILE_HEIGHT - height).toInt()

        return if (above <= ABOVE) emptyList() else findTiles(View(picture, layout), layout, above)
    }

    /** @param above how far a card may start above the view */
    private fun findTiles(view: View, layout: ListLayout, above: Int = ABOVE): List<Tile> {
        val start = (layout.view.first / layout.zoom).round()
        val end = (layout.view.last / layout.zoom).round()
        val columns = List(layout.columns) { layout.columnX(view.picture.stage, it) }
        val known = mutableMapOf<List<Int>, List<Bands>>()
        fun bandsAt(off: Double) = columns.map { (it + off).round() }
            .let { xs ->
                xs to
                    known.getOrPut(xs) { xs.map { Bands(view, it, start - above + NEAR.min(), end, !layout.isParty) } }
            }

        /** Those of the height that shows the most */
        fun tops(phase: Int) = (0..3).map { (start + phase + PITCH_Y * it).round() }.filter { it + TILE_HEIGHT <= end }
        fun find(
            off: Double,
            step: Int = 1,
            isRight: (Bands, Int, Strip) -> Boolean = { _, _, _ -> true },
        ): List<Tile> {
            val (xs, bands) = bandsAt(off)
            val found = (-above until PITCH_Y.round() - above step step).map { phase ->
                tops(phase).flatMapIndexed { row, top ->
                    xs.indices.mapNotNull { column ->
                        bands[column].metal(top)?.takeIf { isRight(bands[column], top, it) }
                            ?.let { Tile(row, column, xs[column], top, it.metal, isDark = it.isDark) }
                    }
                }
            }
            val count = found.maxOf { it.size }

            // The strip is a little higher than what is looked at
            return if (count == 0) emptyList() else found.filter { it.size == count }.let { it[it.size / 2] }
        }

        val off = columnOffset(view, layout) { find(it, step = 2) { bands, top, strip -> bands.startsAt(top, strip) } }
        val (xs, bands) = bandsAt(off)
        val flat = find(off).ifEmpty { return emptyList() }
        val tops = tops(flat[0].let { it.y - (start + PITCH_Y * it.row).round() })

        // Those with a pattern say too little to find the rows, so they are looked for when the rows are known
        val places = flat.map { it.row to it.column }.toSet()
        val tiles = flat + tops.flatMapIndexed { row, top ->
            xs.indices.filter { (row to it) !in places }.mapNotNull { column ->
                // The flat ones tell the row to about a pixel. That is enough for them, but a pattern ends sooner
                NEAR.firstNotNullOfOrNull { bands[column].pattern(top + it) }
                    ?.takeIf { bands[column].startsAt(top, it, PATTERN_EDGE) }
                    ?.let { Tile(row, column, xs[column], top, it.metal, isDark = it.isDark) }
            }
        }
        fun isStart(tile: Tile) = bands[tile.column].startsAt(tile.y, Strip(tile.metal!!, tile.isDark))
        if (layout.isParty) return withMembers(tiles.filter(::isStart), xs, tops, layout)

        val starts = tiles.filter(::isStart)
        var firstRow = starts.filter { it.row == 0 }.map { it.column }.sorted()
        // The rows below tell it of columns whose first card has no metal that is known
        val inFirst = tiles.filter { it.row == 0 }.map { it.column }
        val whole = starts.filter { it.row == 0 || it.column !in inFirst }.map { it.column }.distinct().sorted()
        if (whole.size >= layout.columns * MIN_COLUMN_SHARE) firstRow = whole
        val isShort = firstRow == firstRow.indices.toList()

        // The whole list may be one short row
        return if (firstRow.size < layout.columns * MIN_COLUMN_SHARE && (tiles.size > firstRow.size || !isShort)) {
            emptyList()
        } else {
            everyPlace(
                tiles + listOfNotNull(lastUnknown(view, tiles, xs, tops, layout)),
                xs,
                tops,
                layout,
                isInParty = false,
            )
        }
    }

    /**
     * The last card of the last row, if it is none of the [tiles] because its metal isn't known, but it shows a level. The strip of
     * Angra Mainyu, who has no stars, is black. He was the last one on a page, and then a card was missing in the whole list.
     */
    private fun lastUnknown(view: View, tiles: List<Tile>, xs: List<Int>, tops: List<Int>, layout: ListLayout): Tile? {
        val last = tiles.maxOf { it.row * layout.columns + it.column }
        val row = last / layout.columns

        return (layout.columns - 1 downTo last % layout.columns + 1)
            .map { Tile(row, it, xs[it], tops[row], metal = null) }
            .firstOrNull { tile -> atAnyHeight(tile) { level(view, it) } != null }
    }

    /** There is a card in every place before the last one, whatever its metal. */
    private fun everyPlace(
        tiles: List<Tile>,
        xs: List<Int>,
        tops: List<Int>,
        layout: ListLayout,
        isInParty: Boolean,
    ): List<Tile> {
        val byPlace = tiles.associateBy { it.row to it.column }

        return (0..tiles.maxOf { it.row * layout.columns + it.column }).map { place ->
            val (row, column) = place / layout.columns to place % layout.columns

            byPlace[row to column] ?: Tile(row, column, xs[column], tops[row], metal = null, isInParty = isInParty)
        }
    }

    /**
     * How far the cards are to the right of [ListLayout.columnX]. Every list has its own way to stand on a longer screen, so it is
     * looked for: first about, and then to the pixel by the left ends of the strips under the portraits.
     *
     * From too far away these ends are measured wrong, although all cards seem to be there: a golden strip gets lighter to the
     * right. So a place only counts for as many cards as are found at it once it is measured. A phone lost its list at the first
     * silver cards. The wide frame of one of them made the place 2 pixels away show 15 of 16, and the one 10 pixels away all.
     *
     * @param find the cards that begin that far to the right, or nearly
     */
    private fun columnOffset(view: View, layout: ListLayout, find: (Double) -> List<Tile>): Double {
        var best = 0.0
        var most = 0
        for (off in OFFSETS) {
            val offset = measuredOffset(view, layout, find(off / layout.zoom)) ?: continue
            val tiles = find(offset)
            if (tiles.size > most) {
                best = offset
                most = tiles.size
            }
            // There can't be more
            if (tiles.isNotEmpty() && tiles.size == (tiles.maxOf { it.row } + 1) * layout.columns) break
        }

        return best
    }

    /** By the left ends of these [tiles]. `null` if none of them is clear */
    private fun measuredOffset(view: View, layout: ListLayout, tiles: List<Tile>): Double? {
        val offsets = tiles.mapNotNull { tile ->
            leftEnd(view, tile)?.minus(layout.columnX(view.picture.stage, tile.column))
        }.sorted().ifEmpty { return null }
        val middle = (offsets[(offsets.size - 1) / 2] + offsets[offsets.size / 2]) / 2

        return if (abs(middle * layout.zoom) <= EDGE_NOISE) 0.0 else middle
    }

    /**
     * Where a card begins, from where its strip meets the darker frame around it. That doesn't depend on what is behind the
     * card. The frame of a golden one is like the strip, so there it is the end of the card. `null` if it isn't clear
     */
    private fun leftEnd(view: View, tile: Tile): Double? {
        val colors = view.colors(tile.x + EDGE.first, tile.y + BAND_ROWS.first, EDGE.count(), BAND_ROWS.count())
        fun mean(color: Int, columns: IntRange) = colors[color].let { picture ->
            (0 until BAND_ROWS.count()).sumOf { y -> columns.sumOf { picture[it - EDGE.first, y].toDouble() } }
        } / (BAND_ROWS.count() * columns.count())
        val strip = List(3) { mean(it, STRIP) }
        fun difference(x: Int) = sqrt((0..2).sumOf { color -> (mean(color, x..x) - strip[color]).let { it * it } })

        val least = MIN_EDGE * lightOf(tile.isDark)
        val before =
            (STRIP.first - 1 downTo EDGE.first + INTO_FRAME).firstOrNull { difference(it) >= least } ?: return null
        val half = difference(before - INTO_FRAME) / 2
        val x = (STRIP.first - 1 downTo EDGE.first).firstOrNull { difference(it) >= half } ?: return null
        val inside = difference(x + 1)

        // The middle of a pixel is half a pixel from its end
        val end = x + 0.5 + (difference(x) - half) / (difference(x) - inside)

        return tile.x + end - if (tile.metal == Metal.Gold) 0 else FRAME
    }

    /**
     * Every place without metal before the last card is a member of the party, or another card of the same servant. How many
     * are in a row can't be told from so few strips. The button below the list shows that.
     */
    private fun withMembers(others: List<Tile>, xs: List<Int>, tops: List<Int>, layout: ListLayout): List<Tile> {
        val isList =
            others.map { it.column }.distinct().size >= layout.columns / 2.0 ||
                others.map { it.row }.distinct().size == 1
        if (others.isEmpty() || !isList) return emptyList()

        return everyPlace(others, xs, tops, layout, isInParty = true)
    }

    private class Strip(val metal: Metal, val isDark: Boolean) {
        val light = lightOf(isDark)
        val tolerance = if (isDark) DARK_TOLERANCE else METAL_TOLERANCE
        val noise = metal.noise * light
        private val color = metal.color.map { it * light }

        fun off(means: DoubleArray) = (0..2).maxOf { abs(means[it] - color[it]) }
    }

    /**
     * The left ends of all strips under the portraits of a column. Each has one flat colour.
     *
     * @param mayBeDark in the list for a party dark cards are its members, which are told by not having a metal
     */
    private class Bands(view: View, x: Int, private val top: Int, end: Int, mayBeDark: Boolean) {
        private val strips = if (mayBeDark) BRIGHT + DARK else BRIGHT
        private val colors = view.colors(
            x + GAP.first,
            top + BAND_ROWS.first,
            BAND_COLUMNS.last + 1 - GAP.first,
            end - top,
        )

        fun metal(y: Int): Strip? {
            val (means, noise) = strip(y)

            return strips.filter { it.metal.isFlat }.minBy { it.off(means) }
                .takeIf { it.off(means) <= it.tolerance && noise <= it.noise }
        }

        /** The same for the strips with a pattern */
        fun pattern(y: Int): Strip? {
            val (means, noise) = strip(y)

            return strips.firstOrNull { !it.metal.isFlat && it.off(means) <= it.tolerance && noise <= it.noise }
        }

        /** Its colour, and how much that varies */
        private fun strip(y: Int): Pair<DoubleArray, Double> {
            val means = DoubleArray(3)
            var noise = 0.0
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
                noise = max(noise, sqrt(max(squares / BAND_SIZE - means[c] * means[c], 0.0)))
            }

            return means to noise
        }

        /**
         * Whether a card starts here, rather than going on from the left as in a list with fewer columns. The moving light of
         * the background can have the colour of the metal, so this says something about a row and not about one card.
         */
        fun startsAt(y: Int, strip: Strip, edge: Double = METAL_TOLERANCE): Boolean {
            val means = DoubleArray(3) { c ->
                BAND_ROWS.sumOf { row -> GAP.sumOf { at(c, it, y, row) } } / (BAND_ROWS.count() * GAP.count())
            }

            return strip.off(means) > edge * strip.light
        }

        private fun at(color: Int, x: Int, y: Int, row: Int) =
            colors[color][x - GAP.first, y - top + row - BAND_ROWS.first].toDouble()

        private companion object {
            val BRIGHT = Metal.entries.map { Strip(it, isDark = false) }
            val DARK = Metal.entries.map { Strip(it, isDark = true) }
        }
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
        NEAR.firstNotNullOfOrNull { read(tile.copy(y = tile.y + it)) }

    /** (level, highest level) of "90/90" */
    private fun level(view: View, tile: Tile, glyphs: Glyphs = levelGlyphs): Pair<Int, Int>? {
        val parts = text(view, tile, LEVEL_X, LEVEL_Y, LEVEL_PITCH, glyphs, MAX_LEVEL_TEXT)?.split('/')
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
            val level = atAnyHeight(found) { level(view, it) } ?: atAnyHeight(found) { level(view, it, coveredGlyphs) }
            val tile = found.copy(
                level = level?.first,
                maxLevel = level?.second,
                skills = if (layout.skills > 0) atAnyHeight(found) { skills(view, it, layout.skills) } else null,
            )
            val who = match(view, tile, cards, if (tile.isDark) DARK_TEXT else layout.covered)
            val isSure = who.isSure() && who.lead >= MIN_LEAD &&
                (
                    tile.isInParty || hasRightMetal(who.card!!, tile, isServant = cards === servants) ||
                        (who.card.number == MASH && who.card.className.isNotEmpty())
                    )

            // Craft Essences at level 1/1 are there to level others, and have collection numbers like those
            if (tile.maxLevel == 1 && cards === servants) {
                val material = match(view, tile, materials)
                if (material.isSure() && material.score > who.score && Metal.of(material.card!!.rarity) == tile.metal) {
                    return@mapAtOnce tile.copy(
                        card = material.card,
                        likely = material.card,
                        score = material.score,
                        className = className(view, tile),
                    )
                }
            }

            tile.copy(
                card = who.card.takeIf { isSure },
                likely = who.card,
                score = who.score,
                isNpUp = isSure && tile.maxLevel == 1 && cards === servants,
            )
        }
    }

    /** What the game shows there, for the user */
    fun look(picture: MenuPicture, layout: ListLayout, tile: Tile) =
        pixelsOf(View(picture, layout).colors(tile.x, tile.y, TILE_WIDTH, TILE_HEIGHT))

    private fun hasRightMetal(card: CardInfo, tile: Tile, isServant: Boolean) =
        if (isServant) Metal.isRight(card.rarity, tile) else Metal.of(card.rarity) == tile.metal

    private fun Found.isSure() = card != null && score >= MIN_SCORE

    private companion object {
        const val TILE_WIDTH = CARD_WIDTH
        const val TILE_HEIGHT = 201

        /** The place of a card can be one pixel off */
        val NEAR = listOf(0, -1, 1)

        /** A card may start this much above the view: only its frame is cut off. */
        const val ABOVE = 6

        // The strip under the portrait, left of its longest text "Noble Phantasm UP" and of the PARTY mark, and the gap to
        // the card on the left
        val BAND_ROWS = 182..196
        val BAND_COLUMNS = 6..20
        val GAP = -14..-5

        /** What is looked at to find the left end of a card, and a part of that which is on its strip even if it is 7 pixels off */
        val EDGE = -24..20
        val STRIP = 13..20

        /** The width of the frame, a place that is in the middle of it, and how different it is from the strip */
        const val FRAME = 4
        const val INTO_FRAME = 2
        const val MIN_EDGE = 20.0

        /** It can be told to so many pixels. */
        const val EDGE_NOISE = 1.5

        /** Cards of a longer screen may begin about so far to the right of the usual place. One is close enough up to 7 pixels away */
        val OFFSETS = listOf(0, 12, 24, 36)
        val BAND_SIZE = (BAND_ROWS.count() * BAND_COLUMNS.count()).toDouble()
        const val METAL_TOLERANCE = 16.0

        /** What is left of the colours of a dark card */
        const val DARK_LIGHT = 0.41
        const val DARK_TOLERANCE = 8.0
        fun lightOf(isDark: Boolean) = if (isDark) DARK_LIGHT else 1.0

        /** Over the portrait it says why, e.g. "Skill Lv.MAX", in two lines, and the skill levels below are too bright to compare it. */
        val DARK_TEXT = 71..132

        /** How different the gap is beside a strip with a pattern. The blue light of the background is like one. */
        const val PATTERN_EDGE = 40.0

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

        /** So many rows of a character can be below the label */
        const val COVERED = 5
        const val GLYPH_HEIGHT = 23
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

/** Of a card, at the same size */
internal const val CARD_WIDTH = 184

/**
 * With all cores, because a phone needs seconds for a page otherwise.
 *
 * What [transform] throws arrives here as it was. The stream would wrap it on some versions of Java, and then nobody would know a
 * [ScanException] any more.
 */
internal fun <T, R> List<T>.mapAtOnce(transform: (T) -> R): List<R> =
    parallelStream().map { runCatching { transform(it) } }.collect(Collectors.toList()).map { it.getOrThrow() }
