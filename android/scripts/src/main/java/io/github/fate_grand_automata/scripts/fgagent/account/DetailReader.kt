package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findTops
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlin.math.roundToInt

/**
 * Where [columns] of the box with the details of a servant can be on this screen, which are those of 16:9. On a longer screen
 * only the right end of the box goes with that of the screen: at 2340x1080 its text stands 251 further to the right, which is
 * between the middle and the right end.
 */
internal fun MenuPicture.inBox(columns: IntRange) =
    columns.first + stage.shift(Side.Middle)..columns.last + stage.shift(Side.Right)

/**
 * Reads the details of a servant, which a tap on a card in the Spirit Origin List opens.
 *
 * All places are measured from words beside them, as in [EnhancePlaces].
 *
 * @param label "SKILL" in front of the number of a skill
 * @param digits "0" to "9" and "slash" of the applied Fous, and "skill_1" to "skill_5" behind [label],
 * "level" in front of the level of a skill, and "level_0" to "level_9" behind that
 * @param font that of the server which these are from
 */
class DetailReader(
    private val menus: MenuFinder,
    label: Pixels,
    digits: Map<String, Pixels>,
    private val font: MenuFont = MenuFont.KOREAN,
) {
    private val label = GrayImage.of(label)
    private val glyphs = (List(10) { "$it" } + "slash").map { MatchTemplate(GrayImage.of(digits.getValue(it))) }
    private val numbers = (1..5).map { MatchTemplate(GrayImage.of(digits.getValue("skill_$it"))) }
    private val levelWord = MatchTemplate(GrayImage.of(digits.getValue("level")))
    private val levels = (1..9).map { MatchTemplate(GrayImage.of(digits.getValue("level_$it"))) }
    private val zero = MatchTemplate(GrayImage.of(digits.getValue("level_0")))

    /**
     * The box at the top.
     *
     * @param doneNp how many Rank Up quests for the Noble Phantasm were cleared
     * @param doneSkills the same for all skills together
     */
    data class Head(val fouHp: Int, val fouAtk: Int, val doneNp: Int, val doneSkills: Int)

    /** `null` if it isn't in view, or not all of it can be read */
    fun head(picture: MenuPicture): Head? {
        val np = menus.find(picture, MenuWord.DetailNp, HEAD_ROWS, picture.stage.width / 2..picture.stage.width)
            ?: return null

        // The Fous of a Grand Servant are in a row between them. They have no slash, so they can't be taken for the others
        val (hp, atk) = listOf(FOU_Y, FOU_Y - GRAND_ROW).firstNotNullOfOrNull { y ->
            fou(picture, np.x + FOU_HP_X, np.y + y)?.let { hp ->
                fou(picture, np.x + FOU_ATK_X, np.y + y)?.let { atk -> hp to atk }
            }
        } ?: return null

        return Head(
            hp,
            atk,
            done(picture, np.x + NP_QUEST_X, np.y, MOST_NP_QUESTS),
            done(picture, np.x + SKILL_QUEST_X, np.y, MOST_QUESTS),
        )
    }

    /** A quest that was cleared is a coin of gold. One that is still to do is gray, and without a quest there is nothing. */
    private fun done(picture: MenuPicture, first: Int, y: Int, most: Int) = (0 until most).count {
        val x = first + (it * QUEST_PITCH).round()
        val (blue, _, red) = picture.color(x - 8..x + 8, y - 8..y + 8)

        red - blue > MIN_GOLD
    }

    /** The number in front of the slash in "1,380/2,000". @param x the middle of its first digit */
    private fun fou(picture: MenuPicture, x: Double, y: Double): Int? {
        var middle = x
        val seen = mutableListOf<Int?>()
        // Only a number of four digits has a comma, so its places are different from the second one on
        for (hasComma in listOf(false, true)) {
            middle = x
            seen.clear()
            while (seen.size <= 4) {
                val glyph = glyphAt(picture, middle, y) ?: break
                if (glyph == SLASH) {
                    return seen.takeIf { it.isNotEmpty() && (it.size == 4) == hasComma }
                        ?.joinToString("")?.toInt()?.takeIf { it <= ServantDetails.MOST_FOUS }
                }
                seen += glyph
                middle += DIGIT_PITCH + if (hasComma && seen.size == 1) COMMA else 0.0
            }
        }

        return null
    }

    private fun glyphAt(picture: MenuPicture, x: Double, y: Double): Int? {
        val (width, height) = glyphs[0].width to glyphs[0].height
        val area = picture.crop(
            (x - (width - 1) / 2.0).round() - SLACK,
            (y - (height - 1) / 2.0).round() - SLACK,
            width + 2 * SLACK,
            height + 2 * SLACK,
        )

        return best(glyphs, area)
    }

    /** Which of [templates] is in [area], if that is certain */
    private fun best(templates: List<MatchTemplate>, area: GrayImage): Int? {
        val (first, second) = templates.map {
            it.findIn(area)?.score ?: 0.0
        }.withIndex().sortedByDescending { it.value }

        return first.index.takeIf { first.value >= MIN_GLYPH && first.value - second.value >= MIN_LEAD }
    }

    /**
     * A skill whose name is in view.
     *
     * @param y its place on the screen
     * @param number from 1, as the game counts
     * @param isOwn one of the three that are used in battle. The others are class skills and append skills
     * @param level 0 = not unlocked yet. `null` if it can't be read, which class skills never can
     * @param upgrades how many Rank Up quests have upgraded it
     */
    data class Skill(val y: Int, val number: Int, val isOwn: Boolean, val level: Int?, val upgrades: Int)

    /**
     * What is in view of the box that scrolls.
     *
     * @param appendsFrom where the append skills begin, if their title is in view
     * @param np the level of the Noble Phantasm, if it is in view
     */
    data class Page(val skills: List<Skill>, val appendsFrom: Int?, val np: Int?)

    fun page(picture: MenuPicture): Page {
        val np = menus.find(picture, MenuWord.DetailNpLevel, VIEW, picture.inBox(NP_LEVEL_X))

        return Page(
            skills(picture),
            menus.find(picture, MenuWord.DetailAppends, VIEW, picture.inBox(APPENDS_X))?.y,
            np?.let { best(levels.take(MOST_NP), picture.around(levels[0], it.x + NP_DIGIT_X, it.y + NP_DIGIT_Y)) }
                ?.let { it + 1 },
        )
    }

    /** With some room around it. @param x and [y] where the middle of the [template] should be */
    private fun MenuPicture.around(template: MatchTemplate, x: Int, y: Int) = crop(
        x - template.width / 2 - SLACK,
        y - template.height / 2 - SLACK,
        template.width + 2 * SLACK,
        template.height + 2 * SLACK,
    )

    /** The same in a part of the picture */
    private fun GrayImage.around(template: MatchTemplate, x: Int, y: Int): GrayImage {
        val left = (x - template.width / 2 - SLACK).coerceIn(0, width)
        val top = (y - template.height / 2 - SLACK).coerceIn(0, height)

        return part(left, top, template.width + 2 * SLACK, template.height + 2 * SLACK)
    }

    /** For each upgrade there is a red triangle behind the name. Those in the text below it say which effects are new. */
    private fun skills(picture: MenuPicture): List<Skill> {
        val columns = picture.inBox(LABEL_X)
        val left = columns.first
        val column = picture.crop(left, VIEW.first, columns.count(), VIEW.count())
        val template = MatchTemplate(label)

        return column.findTops(label, MIN_LABEL, LABEL_GAP).sorted().mapNotNull { top ->
            val x = left + (template.findIn(column, tops = top..top) ?: return@mapNotNull null).x
            val y = VIEW.first + top
            // The end of the view may cut the name
            if (y + label.height + SLACK > VIEW.last) return@mapNotNull null
            val area = picture.crop(
                x + NUMBER_X - SLACK,
                y - SLACK,
                numbers[0].width + 2 * SLACK,
                numbers[0].height + 2 * SLACK,
            )
            val number = best(numbers, area) ?: return@mapNotNull null
            val middle = y + label.height / 2

            Skill(
                y,
                number + 1,
                isBlue(picture, x, y),
                level(picture, x, y),
                triangles(picture, x + NAME_X.first..x + NAME_X.last, middle),
            )
        }
    }

    /** The word in front of the skills for battle is blue, that of all others is green. */
    private fun isBlue(picture: MenuPicture, x: Int, y: Int): Boolean {
        val (blue, green, _) = picture.color(x until x + label.width, y until y + label.height)

        return blue > green
    }

    /** What stands behind "Lv." at the end of the name. The name of a skill that isn't unlocked is dark, and has no level. */
    private fun level(picture: MenuPicture, x: Int, y: Int): Int? {
        val left = x + LEVEL_X.first
        val top = y - SLACK - 1
        val name = picture.crop(left, top, LEVEL_X.count(), label.height + 2 * SLACK + 2 + LEVEL_EXTRA)
        if (name.values.isEmpty()) return null
        val light = name.values.sorted()[name.values.size * 995 / 1000]
        if (light < DARK_NAME) return 0
        levelWord.findIn(name)?.takeIf { it.score >= MIN_GLYPH }?.let { word ->
            // A name that is only a little narrower still has the word, but not the digits at their places
            levelBehind(left + word.x, top + word.y) { template, x, y -> picture.around(template, x, y) }
                ?.let { return it }
        }
        // The game makes a name narrower that would be too long, so that it ends where the longest others do
        val end = picture.crop(
            x + LONG_NAME_END,
            top - SLACK,
            LEVEL_X.last - LONG_NAME_END + 1,
            name.height + 2 * SLACK,
        )
        if (end.width == 0) return null
        val (wide, word) = NARROW.map { end.resizeCubic((end.width / it).roundToInt(), end.height) }
            .mapNotNull { wide -> levelWord.findIn(wide)?.let { wide to it } }
            .maxByOrNull { (_, word) -> word.score } ?: return null

        if (word.score < MIN_GLYPH) return null

        return levelBehind(word.x, word.y) { template, x, y -> wide.around(template, x, y) }
    }

    /** @param x and [y] the upper left corner of "Lv." @param around the picture where a template should have its middle */
    private fun levelBehind(x: Int, y: Int, around: (MatchTemplate, Int, Int) -> GrayImage): Int? {
        val digitX = x + font.levels.digit
        val digitY = y + levels[0].height / 2
        val first = best(levels, around(levels[0], digitX, digitY))?.let { it + 1 } ?: return null
        val hasZero = (zero.findIn(around(zero, digitX + font.levels.pitch, digitY))?.score ?: 0.0) >= MIN_GLYPH

        return when {
            !hasZero -> first
            first == 1 -> 10
            else -> null
        }
    }

    /** They stand side by side, and halfway up there is a gap between them. */
    private fun triangles(picture: MenuPicture, xs: IntRange, middle: Int): Int {
        var count = 0
        var width = 0
        for (x in xs step 2) {
            val column = picture.hsv(x..x + 1, middle - NAME_HEIGHT..middle + NAME_HEIGHT)
            val red = column.count { (hue, saturation, value) -> hue in RED && saturation > 110 && value > 200 }
            width = if (red >= MIN_RED * column.size) width + 2 else 0
            if (width == TRIANGLE_WIDTH) count++
        }

        return count
    }

    private companion object {
        /** It scrolls, so the word is only there while the box at the top is. A Grand Servant has one row more above it. */
        val HEAD_ROWS = 540..670
        const val GRAND_ROW = 47

        // From the middle of "보구"
        const val FOU_HP_X = 48.75
        const val FOU_ATK_X = 342.0
        const val FOU_Y = -49.6
        const val NP_QUEST_X = 72
        const val SKILL_QUEST_X = 375
        const val QUEST_PITCH = 52.5

        /** Where a fifth one of the Noble Phantasm would be is the word in front of those of the skills, which is yellow too */
        const val MOST_NP_QUESTS = 4
        const val MOST_QUESTS = 5

        /** Gold had 128 or more, gray and nothing up to 5 */
        const val MIN_GOLD = 60

        const val DIGIT_PITCH = 21.15
        const val COMMA = 6.6
        const val SLASH = 10
        const val SLACK = 3

        // Right ones scored 0.93 or more, others at least 0.15 less
        const val MIN_GLYPH = 0.85
        const val MIN_LEAD = 0.08

        /** What scrolls */
        val VIEW = 275..1070

        /** Where the labels are, on a screen of 16:9 */
        val LABEL_X = 730..940

        // Blue ones scored 0.97 or more, green ones 0.83
        const val MIN_LABEL = 0.78
        const val LABEL_GAP = 120

        // From the left upper corner of a label
        const val NUMBER_X = 84
        val NAME_X = 340..1050

        // The longest name that was seen ended at 1030. Of the others 99.5% are no brighter than 125 when they are locked, and
        // more than 225 when they aren't
        val LEVEL_X = 330..1062
        const val LEVEL_EXTRA = 6

        // A name of 23 letters was 0.94 times as wide as its letters are elsewhere, and ended at 1030. "Lv.10" is 100 wide, and up to two
        // triangles for upgrades stand between it and that end. Each of them is 40 wide.
        const val LONG_NAME_END = 820
        val NARROW = (1..10).map { 1 - 0.03 * it }
        const val DARK_NAME = 170

        /** Where the title of the append skills and "보구Lv." are, on a screen of 16:9 */
        val APPENDS_X = 760..980
        val NP_LEVEL_X = 1120..1290
        const val MOST_NP = 5

        // From the middle of "보구Lv."
        const val NP_DIGIT_X = 180
        const val NP_DIGIT_Y = 2

        /** Of a name, up and down from its middle. The text below begins further down. */
        const val NAME_HEIGHT = 9
        val RED = 0..32

        /** The share of a column that is red inside a triangle, and at least so many columns. It is about 25 wide there. */
        const val MIN_RED = 0.4
        const val TRIANGLE_WIDTH = 10
    }
}
