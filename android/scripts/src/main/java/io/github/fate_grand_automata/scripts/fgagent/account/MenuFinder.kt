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

    /** To raise a Craft Essence */
    TitleEssences(
        1370,
        listOf(12..65, 70..121, 129..183, 185..247, 257..316, 317..370, 371..417, 419..470, 474..539),
    ),
    TitleMyRoom(1610, listOf(9..86, 109..170, 191..274), y = 8),
    TitleTerminal(1650, listOf(7..67, 99..160, 191..252), y = 8),
    TitleItems(1270, listOf(8..83, 92..154, 198..273, 281..341, 361..423, 464..539, 544..619)),

    /** The Chaldea Gate, and its daily quests */
    TitleGate(1405, listOf(10..84, 89..152, 166..240, 271..334, 350..410, 424..497)),
    TitleDaily(1490, listOf(4..78, 89..151, 192..254, 265..338, 344..412)),
    TitleInterludes(1470, listOf(6..81, 84..141, 144..208, 230..290, 298..366, 370..428)),
    TitleRankUps(1475, listOf(11..87, 89..168, 194..260, 270..345, 348..422)),
    TitleParty(1490, listOf(8..84, 102..162, 232..297, 319..383), y = 12),

    /** Where the Mystic Code of a party is chosen */
    TitleEquipment(1410, listOf(13..89, 100..173, 190..248, 303..377, 393..453)),
    TitleChooseServant(1460, listOf(18..80, 99..158, 182..246, 277..340, 358..419)),
    TitleChooseCraftEssence(1370, listOf(14..77, 94..154, 176..240, 255..325, 361..424, 442..503)),

    SortedByLevel(Point(1590, 168, Side.Right)),
    SortedByNp(Point(1590, 168, Side.Right)),

    /** The marks over the arrow for the direction: the highest level first, or the newest */
    HighestFirst(Point(1828, 142, Side.Right)),
    HighestOriginFirst(Point(1828, 142, Side.Right)),
    NewestFirst(Point(1828, 142, Side.Right)),
    SortDialog(Point(700, 65)),

    /** Which cards the list shows */
    FilterDialog(Point(850, 66)),

    /** Which Craft Essences the game may choose to raise another one */
    EssenceDialog(Point(816, 64)),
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

    /** The word on that button on the maps of the Ordeal Call, on its globe, and where a party is chosen for a battle */
    GoBack(Point(105, 42, Side.Left)),

    /** The word on that button on the Terminal. During an event, the points for its rewards are where the title was. */
    News(Point(122, 36, Side.Left)),

    /** The button below [CloseList] if an interlude led to this place. It goes straight back to the list of them. */
    ToInterludes(Point(75, 180, Side.Left)),

    EntrySkills,
    EntryAppends,
    EntryItems,
    EntryLevels,
    EntryAscension,
    EntryGate,
    EntryDaily,
    EntryInterludes,
    EntryRankUps,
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
            TitleEssences -> "title_ce"
            TitleMyRoom -> "title_my_room"
            TitleTerminal -> "title_terminal"
            TitleItems -> "title_items"
            TitleGate -> "title_gate"
            TitleDaily -> "title_daily"
            TitleInterludes -> "title_interludes"
            TitleRankUps -> "title_rank_ups"
            TitleParty -> "title_party"
            TitleEquipment -> "title_equipment"
            TitleChooseServant -> "title_choose_servant"
            TitleChooseCraftEssence -> "title_choose_ce"
            SortedByLevel -> "sort_level"
            SortedByNp -> "sort_np"
            HighestFirst -> "order_down"
            HighestOriginFirst -> "order_down_card"
            NewestFirst -> "order_newest"
            SortDialog -> "sort_dialog"
            FilterDialog -> "filter_dialog"
            EssenceDialog -> "material_dialog"
            CloseHelp -> "help_close"
            CloseNews -> "news_close"
            CloseNotice -> "notice_close"
            CloseMenu -> "menu_close"
            CancelChanges -> "party_cancel"
            ConfirmCancel -> "cancel_party"
            ToTerminal -> "to_terminal"
            CloseList -> "close_list"
            GoBack -> "go_back"
            News -> "news_button"
            ToInterludes -> "to_interludes"
            EntrySkills -> "entry_skill"
            EntryAppends -> "entry_append"
            EntryItems -> "entry_items"
            EntryLevels -> "entry_level"
            EntryAscension -> "entry_ascension"
            EntryGate -> "entry_gate"
            EntryDaily -> "entry_daily"
            EntryInterludes -> "entry_interludes"
            EntryRankUps -> "entry_rank_ups"
        }

    /** Where the upper end of it can be, if a longer screen has it further up */
    internal val rows get() = if (this == CancelChanges) 940..1040 else null

    companion object {
        val titles = entries.filter { it.isTitle }
    }
}

/**
 * What can stand in more than one place.
 *
 * @param file the name of its picture
 * @param sizes in which it is looked for, the usual ones first
 * @param halvings how much smaller the picture may get for the first look, see [findFast]. Fewer if something like it is near.
 * @param isOptional whether a server may have no picture of it. It is never found there.
 */
enum class MenuWord(
    internal val file: String,
    internal val sizes: List<Double> = listOf(1.0),
    internal val halvings: Int = 2,
    internal val isOptional: Boolean = false,
) {
    /** A place of a party without a servant */
    Select("slot_select"),

    /** The place of a party that is kept for the support */
    Support("slot_support"),

    /** The mark in the place for the Craft Essence of somebody who wears none, on the party screen */
    NoCraftEssence("slot_bare"),

    /** The button on the card that is in the place now */
    TakeOut("take_out"),

    /** The button at the bottom left of a list, while it shows six cards in a row or five beside a servant, seven, or eight */
    SixInRow("grid_six"),
    SevenInRow("grid_seven"),
    EightInRow("grid_eight"),

    /** On the button that saves a party, also before a battle. The one that starts the battle says something else. */
    PartyOk("party_ok"),

    /**
     * On the button for the order of a party, below it. It is not there while the order is changed. The one beside it looks the
     * same on a picture of a quarter of the size.
     */
    ChangeOrder("change_order", halvings = 1),

    /** At the lower end of the card of everybody in a party */
    PartyCost("party_cost"),

    /** The title of the list with the chapters of a part that is finished, without its number, and that of the globe */
    RecordTitle("title_record"),
    OrdealTitle("title_ordeal"),

    /** On the banners of the Terminal that open one of these lists, the interludes of the story, and the globe */
    RecordBanner("banner_record"),

    /** The one of the second part is so bright that its letters look different. Not every server has it yet. */
    BrightRecordBanner("banner_record_2", isOptional = true),
    InterludeBanner("banner_interlude"),
    OrdealBanner("banner_ordeal"),

    /** The notepad on the Terminal that opens the missions. It is beside the present box. */
    Missions("missions_button"),

    /** In front of the price of a summon */
    SummonPrice("summon_price"),

    /** On the button for the page about the servants who are picked up */
    SummonOwned("summon_owned"),

    /** The plus where the servant to raise will be */
    NoServant("no_servant"),

    /** The button of an explanation with several pages. Only the last one has an X. */
    NextPage("help_next"),

    /** The button that takes the rewards which a window has listed */
    Receive("receive"),

    /** What the shop says about Saint Quartz: seven fragments for one */
    FragmentOffer("fragment_offer"),

    /** On the button that raises a servant, a skill or a Craft Essence. It grows and shrinks as long as the button can be tapped. */
    Enhance("enhance", listOf(0.91, 1.0, 0.97, 0.94)),

    /** On the button that puts in the embers or Craft Essences that the game recommends */
    Recommended("recommended"),

    /** Above the three skills of a servant */
    OwnedSkills("owned_skills"),

    /** In front of the two numbers at the bottom of these screens: what the account has, and what is taken from it */
    OwnedQp("owned_qp"),
    NeededQp("needed_qp"),

    /** In front of the Rank Up quests for the Noble Phantasm, in the details of a servant */
    DetailNp("detail_np"),

    /** Above the five cards of a servant there */
    DetailCards("detail_cards"),

    /** The title above the append skills there, and what is in front of the level of the Noble Phantasm */
    DetailAppends("detail_appends"),
    DetailNpLevel("detail_np_level"),
}

/**
 * Looks for a [MenuMark] on the screen.
 *
 * @param pictures the samples by the names of their files
 * @param font that of the server which they are from
 */
class MenuFinder(pictures: Map<String, Pixels>, private val font: MenuFont = MenuFont.KOREAN) {
    private val samples = MenuMark.entries.associateWith { GrayImage.of(pictures.getValue(it.file)) }
    private val words = MenuWord.entries.associateWith { word ->
        if (word.isOptional && word.file !in pictures) return@associateWith emptyList()
        val sample = GrayImage.of(pictures.getValue(word.file))
        word.sizes.map { sample.resizeCubic((sample.width * it).roundToInt(), (sample.height * it).roundToInt()) }
    }
    private val letters = font.titles.mapValues { (mark, title) ->
        val sample = samples.getValue(mark)
        title.letters.map {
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

        mark == MenuMark.TitleTerminal -> findTitle(picture, mark) ?: find(picture, MenuMark.News)

        // The player can choose what is behind it, and on some days the game does: at New Year it was a red and white curtain
        mark == MenuMark.TitleMyRoom -> findTitle(picture, mark) ?: findTitle(picture, mark, onlyWhite = true)

        mark.isTitle -> findTitle(picture, mark)

        // A window can go with any side of the screen
        mark == MenuMark.CloseHelp -> Side.entries.distinctBy(picture.stage::shift).firstNotNullOfOrNull {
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

        return if (withButton) findCloseButton(picture) else null
    }

    /** The button of a window that says 닫기. Not the one that leaves a menu */
    fun findCloseButton(picture: MenuPicture): Point? {
        val middle = picture.stage.width / 2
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
        val sample = words.getValue(MenuWord.NextPage).first()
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
        val sample = words.getValue(word).first()
        val area = picture.crop(
            x - sample.width / 2 - WORD_SLACK,
            y - sample.height / 2 - WORD_SLACK,
            sample.width + 2 * WORD_SLACK,
            sample.height + 2 * WORD_SLACK,
        )

        return (sample.findFast(area, 1)?.score ?: 0.0) >= MIN_WORD
    }

    /** The button that changes how many cards a list has in a row */
    fun findGrid(picture: MenuPicture) = listOf(MenuWord.SixInRow, MenuWord.SevenInRow, MenuWord.EightInRow)
        .firstNotNullOfOrNull { find(picture, it, GRID_ROWS, 0..picture.stage.width / 4) }

    /** The middle of it, anywhere in this part of the screen. `null` if it isn't there. */
    fun find(
        picture: MenuPicture,
        word: MenuWord,
        rows: IntRange,
        columns: IntRange = 0..picture.stage.width,
    ): Point? {
        val left = maxOf(columns.first, 0)
        val area = picture.crop(left, rows.first, columns.last - left, rows.last - rows.first)
        var least = MIN_WORD
        var middle: Point? = null
        for (sample in words.getValue(word)) {
            val match = sample.findFast(area, word.halvings)?.takeIf { it.score >= least } ?: continue
            least = match.score
            middle = Point(left + match.x + sample.width / 2, rows.first + match.y + sample.height / 2, Side.Left)
            if (match.score >= SURE_WORD) break
        }

        return middle
    }

    private fun findAt(picture: MenuPicture, mark: MenuMark, side: Side): Point? {
        val at = if (mark == MenuMark.CloseNews) font.closeNews else mark.at
        val sample = samples.getValue(mark)
        val shift = picture.stage.shift(side)
        val left = (at?.x?.minus(SLACK) ?: ENTRIES_X.first) + shift
        val top = mark.rows?.first ?: at?.let { it.y - SLACK } ?: ENTRIES_Y.first
        val area = if (at == null) {
            picture.crop(left, top, ENTRIES_X.last - ENTRIES_X.first, ENTRIES_Y.last - ENTRIES_Y.first)
        } else {
            val height = mark.rows?.let { it.last - it.first } ?: (2 * SLACK)
            picture.crop(left, top, sample.width + 2 * SLACK, sample.height + height)
        }
        val match = sample.findFast(
            area,
            if (at == null) {
                2
            } else if (mark.rows != null) {
                1
            } else {
                0
            },
        ) ?: return null
        val seen = area.part(match.x, match.y, sample.width, sample.height)
        val min = if (mark == MenuMark.CloseList) MIN_CLOSE_LIST else MIN_LOOK
        if (match.score < min || seen.mean() < MIN_SHARE_BRIGHT * sample.mean()) return null

        return Point(left + match.x + sample.width / 2, top + match.y + sample.height / 2, Side.Left)
    }

    /**
     * Letter by letter from the right end, where all titles stop at about the same place.
     *
     * @param onlyWhite looks at nothing but the white of the letters. No other title may end like this one, because what is in
     * front of it isn't looked at then
     */
    private fun findTitle(picture: MenuPicture, mark: MenuMark, onlyWhite: Boolean = false): Point? {
        val title = font.titles[mark] ?: return null
        val at = title.at
        val start = picture.stage.x(at)
        var shift = 0
        val scores = mutableListOf<Double>()
        for ((sample, columns) in letters.getValue(mark).zip(title.letters).asReversed()) {
            val letter = if (onlyWhite) sample.whites() else sample
            val seen = picture.crop(
                start + firstColumn(columns) + shift - LETTER_SLACK,
                at.y + LETTER_TOP - SLACK,
                letter.width + 2 * LETTER_SLACK,
                letter.height + 2 * SLACK,
            )
            val area = if (onlyWhite) seen.whites() else seen
            val match = letter.findFast(area, 1) ?: return null
            if (match.score < MIN_LETTER) return null
            if (area.part(match.x, match.y, letter.width, letter.height).quantile(WHITE) < MIN_BRIGHT) return null
            scores += match.score
            shift += match.x - LETTER_SLACK
        }
        val left = start + title.letters[0].first + shift
        val before = picture.crop(
            left - WORD_BEFORE.last,
            at.y + WORD_ROWS.first,
            WORD_BEFORE.last - WORD_BEFORE.first,
            WORD_ROWS.count(),
        )
        // For example the title of another screen that ends with the same word
        if (scores.average() < MIN_LETTERS || (!title.hasMore && !onlyWhite && before.hasText())) return null

        return Point(
            (left + start + title.letters.last().last) / 2,
            at.y + samples.getValue(mark).height / 2,
            Side.Left,
        )
    }

    private fun GrayImage.whites() = GrayImage(width, height, FloatArray(values.size) { maxOf(values[it], DARKER) })

    /**
     * White strokes with a dark outline. Bright parts of the background fade out slowly.
     *
     * The letters are not equally white everywhere, and on a long screen darker parts of them are in here. With 200, words had
     * 261 or more such pixels and screens without one up to 104. With 228, a word had only 15.
     */
    private fun GrayImage.hasText(): Boolean {
        var count = 0
        for (y in 0 until height) {
            for (x in 0 until width) {
                val value = this[x, y]
                if (value < 200) continue
                var dark = value
                for (y2 in maxOf(y - 4, 0)..minOf(y + 4, height - 1)) {
                    for (x2 in maxOf(x - 4, 0)..minOf(x + 4, width - 1)) dark = minOf(dark, this[x2, y2])
                }
                if (dark <= value - 45) count++
            }
        }

        return count > 180
    }

    private companion object {
        // What is there scores 0.95 or more, others up to 0.42
        const val MIN_LOOK = 0.85

        /** 0.99 or more, but the button for the news on the Terminal has 0.86: only the word on it differs. */
        const val MIN_CLOSE_LIST = 0.93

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

        /** Titles are white. Under a dialog they are dimmed to 77. The thinnest letter, a 一, fills only a little of its place. */
        const val WHITE = 0.98
        const val MIN_BRIGHT = 200.0

        /** What is behind white letters is darker. At New Year all letters scored 0.84 or more, and another title had one below 0.45. */
        const val DARKER = 215f
        const val SLACK = 3
        const val WORD_SLACK = 12

        /** Where the button for the size of the cards can be */
        val GRID_ROWS = 880..1080

        // What is there scores 0.94 or more, others up to 0.14
        const val MIN_WORD = 0.8

        /** Another size of it can't be much better. */
        const val SURE_WORD = 0.93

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
