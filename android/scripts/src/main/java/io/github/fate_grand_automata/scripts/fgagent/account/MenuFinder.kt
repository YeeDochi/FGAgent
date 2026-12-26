package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.lib_automata.Pixels
import kotlin.math.floor
import kotlin.math.roundToInt
import kotlin.math.sqrt

/**
 * The titles, buttons and menu entries that show which screen this is.
 *
 * @param at the upper left corner of its sample, `null` = anywhere in the list of a menu
 * @param letters the first and last column of every letter in the sample of a title. The menus look different in the first
 * part of the story: another background, and the letters stand closer. So each letter is looked for on its own.
 */
enum class MenuMark(internal val at: Point? = null, internal val letters: List<IntRange> = emptyList()) {
    TitleOrigins(1500, listOf(56..115, 141..201, 229..291, 308..383)),
    TitleFormation(1300, listOf(438..504, 515..579)),
    TitleEnhance(1300, listOf(438..513, 525..602)),
    TitleSkills(1300, listOf(224..298, 313..376, 427..501, 509..587)),
    TitleAppends(1300, listOf(14..75, 89..159, 166..240, 269..343, 353..416, 452..527, 528..602)),
    TitleLevels(1430, listOf(23..86, 106..166, 183..256, 291..365, 370..448)),
    TitleAscension(1530, listOf(25..83, 113..173, 203..267, 295..355)),
    TitleMyRoom(1610, listOf(9..86, 109..170, 191..274), y = 8),
    TitleTerminal(1650, listOf(7..67, 99..160, 191..252), y = 8),
    TitleItems(1270, listOf(8..83, 92..154, 198..273, 281..341, 361..423, 464..539, 544..619)),

    /** The Chaldea Gate, and its daily quests */
    TitleGate(1405, listOf(10..84, 89..152, 166..240, 271..334, 350..410, 424..497)),
    TitleDaily(1490, listOf(4..78, 89..151, 192..254, 265..338, 344..412)),
    TitleParty(1490, listOf(8..84, 102..162, 232..297, 319..383), y = 12),
    TitleChooseServant(1460, listOf(18..80, 99..158, 182..246, 277..340, 358..419)),
    TitleChooseCraftEssence(1370, listOf(14..77, 94..154, 176..240, 255..325, 361..424, 442..503)),

    SortedByLevel(Point(1590, 168, Side.Right)),
    SortedByNp(Point(1590, 168, Side.Right)),

    /** The marks over the arrow for the direction: the highest level first, or the newest */
    HighestFirst(Point(1828, 142, Side.Right)),
    HighestOriginFirst(Point(1828, 142, Side.Right)),
    NewestFirst(Point(1828, 142, Side.Right)),
    SortDialog(Point(700, 65)),
    CloseHelp(Point(1845, 27, Side.Right)),

    /** The news open by themselves once a day */
    CloseNews(Point(1696, 42, Side.Right)),
    CloseNotice(Point(860, 805)),
    CloseMenu(Point(1690, 680, Side.Right)),

    /** Only there while a party has changes that aren't saved */
    CancelChanges(Point(150, 1022, Side.Left)),

    /** The question that follows */
    ConfirmCancel(Point(790, 60)),

    /** The button at the top left of a map of the story, and of the list of quests of a place on it */
    ToTerminal(Point(37, 28, Side.Left)),
    CloseList(Point(37, 28, Side.Left)),

    EntrySkills,
    EntryAppends,
    EntryItems,
    EntryLevels,
    EntryAscension,
    EntryGate,
    EntryDaily,
    ;

    constructor(x: Int, letters: List<IntRange>, y: Int = 5) : this(Point(x, y, Side.Right), letters)

    val isTitle get() = letters.isNotEmpty()

    /** Its picture is named as in FGAgent. */
    internal val file
        get() = when (this) {
            TitleOrigins -> "title_card"
            TitleFormation -> "title_formation"
            TitleEnhance -> "title_enhance"
            TitleSkills -> "title_skill"
            TitleAppends -> "title_append"
            TitleLevels -> "title_level"
            TitleAscension -> "title_ascension"
            TitleMyRoom -> "title_my_room"
            TitleTerminal -> "title_terminal"
            TitleItems -> "title_items"
            TitleGate -> "title_gate"
            TitleDaily -> "title_daily"
            TitleParty -> "title_party"
            TitleChooseServant -> "title_choose_servant"
            TitleChooseCraftEssence -> "title_choose_ce"
            SortedByLevel -> "sort_level"
            SortedByNp -> "sort_np"
            HighestFirst -> "order_down"
            HighestOriginFirst -> "order_down_card"
            NewestFirst -> "order_newest"
            SortDialog -> "sort_dialog"
            CloseHelp -> "help_close"
            CloseNews -> "news_close"
            CloseNotice -> "notice_close"
            CloseMenu -> "menu_close"
            CancelChanges -> "party_cancel"
            ConfirmCancel -> "cancel_party"
            ToTerminal -> "to_terminal"
            CloseList -> "close_list"
            EntrySkills -> "entry_skill"
            EntryAppends -> "entry_append"
            EntryItems -> "entry_items"
            EntryLevels -> "entry_level"
            EntryAscension -> "entry_ascension"
            EntryGate -> "entry_gate"
            EntryDaily -> "entry_daily"
        }

    companion object {
        val titles = entries.filter { it.isTitle }
    }
}

/** What can stand in more than one place. @param file the name of its picture */
enum class MenuWord(internal val file: String) {
    /** A place of a party without a servant */
    Select("slot_select"),

    /** The place of a party that is kept for the support */
    Support("slot_support"),

    /** The button on the card that is in the place now */
    TakeOut("take_out"),

    /** The button at the bottom left of a list, while it shows six cards in a row */
    SixInRow("grid_six"),

    /** The plus where the servant to raise will be */
    NoServant("no_servant"),

    /** The button of an explanation with several pages. Only the last one has an X. */
    NextPage("help_next"),
}

/**
 * Looks for a [MenuMark] on the screen. This is a port of `find` in `harness/account_walk.py` in FGAgent.
 *
 * @param pictures the samples by the names of their files
 */
class MenuFinder(pictures: Map<String, Pixels>) {
    private val samples = MenuMark.entries.associateWith { GrayImage.of(pictures.getValue(it.file)) }
    private val words = MenuWord.entries.associateWith { GrayImage.of(pictures.getValue(it.file)) }
    private val letters = MenuMark.titles.associateWith { mark ->
        val sample = samples.getValue(mark)
        mark.letters.map {
            sample.part(firstColumn(it), LETTER_TOP, it.last + 3 - firstColumn(it), letterHeight(sample))
        }
    }

    /** The middle of it on the screen, from the left end of the screen. `null` if it isn't there. */
    fun find(picture: MenuPicture, mark: MenuMark): Point? = when {
        // The thin word in front of it isn't always seen as one
        mark == MenuMark.TitleFormation -> findTitle(picture, mark)?.takeIf {
            findTitle(picture, MenuMark.TitleParty) ==
                null
        }

        mark.isTitle -> findTitle(picture, mark)

        mark == MenuMark.CloseHelp && picture.stage.isWide -> Side.entries.firstNotNullOfOrNull {
            findAt(picture, mark, it)
        }

        else -> findAt(picture, mark, mark.at?.side ?: Side.Right)
    }

    /**
     * What closes a window that nobody expected: an X at any place and of any size, because every window has its own and each
     * shape of screen moves them. An explanation of several pages only has it on the last one, and a button on the others.
     * This takes much longer than [find].
     *
     * @param withButton also a button that says 닫기
     */
    fun findClose(picture: MenuPicture, withButton: Boolean): Point? {
        val middle = picture.stage.width / 2
        val corner = picture.crop(middle - 100, 0, picture.stage.width, CROSS_BOTTOM)
        crosses.firstNotNullOfOrNull {
            it.findSurely(corner)
        }?.let { return Point(middle - 100 + it.x, it.y, Side.Left) }
        val right = picture.crop(middle + NEXT_X, NEXT_Y, middle - NEXT_X, MenuStage.HEIGHT - NEXT_Y)
        nextButtons.firstNotNullOfOrNull {
            it.findSurely(right)
        }?.let { return Point(middle + NEXT_X + it.x, NEXT_Y + it.y, Side.Left) }
        if (!withButton) return null
        val below = picture.crop(middle - BUTTON_X, BUTTON_Y.first, 2 * BUTTON_X, BUTTON_Y.last - BUTTON_Y.first)

        return samples.getValue(MenuMark.CloseNotice).findSurely(below)
            ?.let { Point(middle - BUTTON_X + it.x, BUTTON_Y.first + it.y, Side.Left) }
    }

    private val crosses by lazy {
        CROSS_SCALES.flatMap { scale ->
            listOf(MenuMark.CloseHelp, MenuMark.CloseNews).map { mark ->
                val sample = samples.getValue(mark)
                sample.resizeCubic((sample.width * scale).roundToInt(), (sample.height * scale).roundToInt())
            }
        }
    }

    private val nextButtons by lazy {
        val sample = words.getValue(MenuWord.NextPage)
        NEXT_SCALES.map { sample.resizeCubic((sample.width * it).roundToInt(), (sample.height * it).roundToInt()) }
    }

    /** The middle of it in [area]. What only has a similar shape is much paler. */
    private fun GrayImage.findSurely(area: GrayImage): Point? {
        val match = findFast(area, 2)?.takeIf { it.score >= MIN_LOOK } ?: return null
        val seen = area.part(match.x, match.y, width, height)

        return if (seen.contrast() < MIN_SHARE_CONTRAST * contrast()) {
            null
        } else {
            Point(match.x + width / 2, match.y + height / 2, Side.Left)
        }
    }

    private fun GrayImage.contrast(): Double {
        val mean = values.average()

        return sqrt(values.sumOf { (it - mean) * (it - mean) } / values.size)
    }

    /** @param x and [y] where the middle of it should be, from the left end of the screen */
    fun isAt(picture: MenuPicture, word: MenuWord, x: Int, y: Int): Boolean {
        val sample = words.getValue(word)
        val area = picture.crop(
            x - sample.width / 2 - WORD_SLACK,
            y - sample.height / 2 - WORD_SLACK,
            sample.width + 2 * WORD_SLACK,
            sample.height + 2 * WORD_SLACK,
        )

        return (sample.findFast(area, 1)?.score ?: 0.0) >= MIN_WORD
    }

    /** The middle of it, anywhere in these rows of the screen. `null` if it isn't there. */
    fun find(picture: MenuPicture, word: MenuWord, rows: IntRange): Point? {
        val sample = words.getValue(word)
        val match = sample.findFast(picture.crop(0, rows.first, picture.stage.width, rows.last - rows.first), 2)
            ?.takeIf { it.score >= MIN_WORD } ?: return null

        return Point(match.x + sample.width / 2, rows.first + match.y + sample.height / 2, Side.Left)
    }

    private fun findAt(picture: MenuPicture, mark: MenuMark, side: Side): Point? {
        val sample = samples.getValue(mark)
        val shift = picture.stage.shift(side)
        val left = (mark.at?.x?.minus(SLACK) ?: ENTRIES_X.first) + shift
        val top =
            mark.at?.let { it.y - SLACK - if (picture.stage.isWide && mark == MenuMark.CancelChanges) WIDE_FOOT else 0 }
                ?: ENTRIES_Y.first
        val area = if (mark.at == null) {
            picture.crop(left, top, ENTRIES_X.last - ENTRIES_X.first, ENTRIES_Y.last - ENTRIES_Y.first)
        } else {
            picture.crop(left, top, sample.width + 2 * SLACK, sample.height + 2 * SLACK)
        }
        val match = sample.findFast(area, if (mark.at == null) 2 else 0) ?: return null
        val seen = area.part(match.x, match.y, sample.width, sample.height)
        if (match.score < MIN_LOOK || seen.mean() < MIN_SHARE_BRIGHT * sample.mean()) return null

        return Point(left + match.x + sample.width / 2, top + match.y + sample.height / 2, Side.Left)
    }

    /** Letter by letter from the right end, where all titles stop at about the same place. */
    private fun findTitle(picture: MenuPicture, mark: MenuMark): Point? {
        val at = mark.at!!
        val start = picture.stage.x(at)
        var shift = 0
        val scores = mutableListOf<Double>()
        for ((letter, columns) in letters.getValue(mark).zip(mark.letters).asReversed()) {
            val area = picture.crop(
                start + firstColumn(columns) + shift - LETTER_SLACK,
                at.y + LETTER_TOP - SLACK,
                letter.width + 2 * LETTER_SLACK,
                letter.height + 2 * SLACK,
            )
            val match = letter.findFast(area, 1) ?: return null
            if (match.score < MIN_LETTER) return null
            if (area.part(match.x, match.y, letter.width, letter.height).quantile(0.95) < MIN_BRIGHT) return null
            scores += match.score
            shift += match.x - LETTER_SLACK
        }
        val left = start + mark.letters[0].first + shift
        val before = picture.crop(
            left - WORD_BEFORE.last,
            at.y + WORD_ROWS.first,
            WORD_BEFORE.last - WORD_BEFORE.first,
            WORD_ROWS.count(),
        )
        // For example the title of another screen that ends with the same word
        if (scores.average() < MIN_LETTERS || before.hasText()) return null

        return Point((left + start + mark.letters.last().last) / 2, at.y + samples.getValue(mark).height / 2, Side.Left)
    }

    /** White strokes with a dark outline. Bright parts of the background fade out slowly. */
    private fun GrayImage.hasText(): Boolean {
        var count = 0
        for (y in 0 until height) {
            for (x in 0 until width) {
                val value = this[x, y]
                if (value < 228) continue
                var dark = value
                for (y2 in maxOf(y - 4, 0)..minOf(y + 4, height - 1)) {
                    for (x2 in maxOf(x - 4, 0)..minOf(x + 4, width - 1)) dark = minOf(dark, this[x2, y2])
                }
                if (dark <= value - 45) count++
            }
        }

        return count > 80
    }

    private companion object {
        // What is there scores 0.95 or more, others up to 0.42
        const val MIN_LOOK = 0.85

        /** Of the contrast of a sample. An X has 0.94 or more, what looks a little like one up to 0.2. */
        const val MIN_SHARE_CONTRAST = 0.6

        /** The usual sizes first. The news are drawn by the phone, not by the game, so nobody knows how large they are. */
        val CROSS_SCALES = listOf(1.0, 0.9, 1.12, 1.25, 0.8, 1.4, 0.7, 1.57)
        const val CROSS_BOTTOM = 560

        /** The explanations are as wide as the screen allows. */
        val NEXT_SCALES = listOf(1.0, 0.92, 0.82, 0.75, 1.1)

        /** Right of the middle of the screen */
        const val NEXT_X = 300
        const val NEXT_Y = 600

        /** From the middle of the screen to both sides. The button that leaves a menu says the same at the top. */
        const val BUTTON_X = 560
        val BUTTON_Y = 480..1020

        /** Of the brightness of a sample. What lies under a dialog has 0.3. */
        const val MIN_SHARE_BRIGHT = 0.6

        // Right letters score 0.75 or more. A wrong title always has one below 0.5
        const val MIN_LETTER = 0.6
        const val MIN_LETTERS = 0.75

        /** How far a letter may stand from its place next to the letter after it */
        const val LETTER_SLACK = 20

        /** Titles are white. Under a dialog they are dimmed to 77. */
        const val MIN_BRIGHT = 200.0
        const val SLACK = 3
        const val WORD_SLACK = 12

        // What is there scores 0.94 or more, others up to 0.14
        const val MIN_WORD = 0.8

        /** Where the end of another word would be, left of the first letter */
        val WORD_BEFORE = 15..110
        val WORD_ROWS = 8..37
        const val LETTER_TOP = 4

        /** Not under the MENU button */
        val ENTRIES_X = 1060..1720
        val ENTRIES_Y = 150..890

        fun firstColumn(letter: IntRange) = maxOf(letter.first - 3, 0)
        fun letterHeight(sample: GrayImage) = minOf(sample.height, 88) - 2 * LETTER_TOP
    }
}

/** How much higher the buttons at the lower end of the party screen are on a long screen */
internal const val WIDE_FOOT = 45

internal fun GrayImage.part(left: Int, top: Int, width: Int, height: Int): GrayImage {
    val right = minOf(left + width, this.width)
    val bottom = minOf(top + height, this.height)
    val columns = right - left

    return GrayImage(
        columns,
        bottom - top,
        FloatArray(columns * (bottom - top)) {
            this[
                left + it % columns, top +
                    it / columns,
            ]
        },
    )
}

/** Like that of numpy, between the two values next to it */
private fun GrayImage.quantile(share: Double): Double {
    val sorted = values.sortedArray()
    val place = share * (sorted.size - 1)
    val before = floor(place).toInt()
    val after = minOf(before + 1, sorted.lastIndex)

    return sorted[before] + (sorted[after] - sorted[before]) * (place - before)
}
