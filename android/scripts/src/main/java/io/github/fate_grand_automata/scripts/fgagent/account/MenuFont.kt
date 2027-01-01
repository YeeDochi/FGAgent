package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.GameServer

/**
 * How the words and numbers of the menus stand on a server. The menus themselves are the same everywhere, but each server has
 * letters of its own, and so others are wide.
 *
 * All lengths are in pixels of a screen of 1920x1080.
 *
 * @param titles those of which there is a picture. The others can't be found
 * @param closeNews the upper left corner of the X of the news
 */
class MenuFont internal constructor(
    internal val titles: Map<MenuMark, Title>,
    internal val counts: Counts,
    internal val levels: Levels,
    internal val missionCounts: MissionCounts,
    internal val closeNews: Point,
) {
    /**
     * @param at the upper left corner of its picture
     * @param letters the first and last column of each letter in the picture
     * @param hasMore whether something else can be in front of these letters: more of the title, because what our button says about the
     * run covers it, or the servant of My Room, whose armour can look like letters. No other title may end like that, as what is in
     * front of it isn't looked at
     */
    internal class Title(val at: Point, val letters: List<IntRange>, val hasMore: Boolean = false)

    /**
     * The numbers on the cards of the items, and those like them.
     *
     * @param x the middle of the last digit, from the corner of a card, and [y]
     * @param pitch from one digit to the next, and [comma] more after every third one
     * @param tabTotal from the middle of a tab of the Spirit Origin List to the last digit of "371 / 900", and [tabMost] to the
     * last one of the other number
     * @param smaller how much smaller the digits of those and of the QP are
     */
    internal class Counts(
        val x: Int,
        val y: Int,
        val pitch: Double,
        val comma: Double,
        val tabTotal: Double,
        val tabMost: Double,
        val tabDigit: Double,
        val smaller: Double,
        val missions: Number,
        val shop: Number,
        val summons: Number,
        val price: Number,
    )

    /**
     * A number that stands somewhere else.
     *
     * @param shift how much further right its last digit is than on the Korean server
     * @param size how much smaller its digits are than on the cards
     * @param pitch from one digit to the next. `null` if it is smaller like the digits
     */
    internal class Number(val size: Double, val shift: Int = 0, val pitch: Double? = null)

    /**
     * The numbers below the bar of a mission, such as 7/10, in pixels of a screen that is 720 high.
     *
     * @param x the left end of the first digit in the part that is looked at, and [y] the upper end
     * @param letter from one digit to what follows, and [slash] from the slash to the digit behind it
     * @param width of that part
     */
    internal class MissionCounts(val x: Int, val y: Int, val letter: Int, val slash: Int, val width: Int)

    /** From the left end of "Lv." to the middle of the [digit] behind it, and on to that of the next one */
    internal class Levels(val digit: Int, val pitch: Int)

    companion object {
        private val BESIDE_SERVANT =
            listOf(MenuMark.TitleGate, MenuMark.TitleDaily, MenuMark.TitleInterludes, MenuMark.TitleRankUps)
        val KOREAN = MenuFont(
            MenuMark.titles.associateWith { Title(it.at!!, it.letters, hasMore = it in BESIDE_SERVANT) },
            Counts(
                551,
                137,
                pitch = 20.25,
                comma = 11.0,
                tabTotal = -23.5,
                tabMost = 58.5,
                tabDigit = 16.5,
                smaller = 1.23,
                missions = Number(1.2),
                shop = Number(0.88),
                summons = Number(1.33),
                price = Number(0.98),
            ),
            Levels(digit = 65, pitch = 23),
            MissionCounts(x = 9, y = 11, letter = 10, slash = 9, width = 70),
            closeNews = MenuMark.CloseNews.at!!,
        )

        /**
         * Measured at 1920x1080 on 2027-01-01, on a new account. It had no skill above level 1, so the other levels are made of
         * the numbers of the battles, which have the same font.
         */
        val JAPANESE = MenuFont(
            mapOf(
                MenuMark.TitleOrigins to title(1532, 10..94, 105..181, 200..273, 293..368),
                MenuMark.TitleFormation to title(1300, 430..515, 520..599),
                MenuMark.TitleEnhance to title(1300, 439..515, 530..603),
                MenuMark.TitleItems to
                    title(1252, 10..93, 100..181, 194..266, 268..323, 339..403, 411..470, 485..558, 571..650),
                MenuMark.TitleMyRoom to title(1500, 8..79, 82..150, 150..238, 250..317, 324..387, y = 8),
                MenuMark.TitleSkills to title(
                    1040,
                    187..258, 262..314, 327..391, 407..447, 458..518, 539..605, 607..685, 692..772, 783..860,
                    hasMore = true,
                ),
                MenuMark.TitleAppends to title(
                    1170,
                    95..164, 182..248, 268..318, 321..385, 405..469, 473..557, 565..642, 653..730,
                    hasMore = true,
                ),
                MenuMark.TitleLevels to title(
                    1260,
                    11..87, 102..165, 188..259, 265..315, 330..394, 416..456, 474..552, 563..640,
                ),
                MenuMark.TitleAscension to title(1500, 53..137, 145..223, 233..316, 321..404),
                MenuMark.TitleGate to title(
                    1340,
                    20..93, 92..181, 190..274, 265..342, 344..425, 432..497, 518..563,
                    hasMore = true,
                ),
                MenuMark.TitleDaily to title(
                    1340,
                    97..183,
                    191..262,
                    263..338,
                    345..418,
                    422..492,
                    518..563,
                    hasMore = true,
                ),
                MenuMark.TitleInterludes to title(
                    1440,
                    37..116,
                    123..205,
                    213..281,
                    297..375,
                    385..465,
                    hasMore = true,
                ),
                MenuMark.TitleRankUps to title(
                    1400,
                    33..108,
                    118..197,
                    202..277,
                    283..356,
                    361..430,
                    458..502,
                    hasMore = true,
                ),
                MenuMark.TitleEssences to title(
                    1190,
                    7..92, 95..171, 183..268, 275..355, 363..444, 456..525, 541..623, 632..710,
                    hasMore = true,
                ),
                MenuMark.TitleEquipment to title(1380, 21..89, 94..158, 180..251, 267..330, 353..431, 441..522),
                MenuMark.TitleChooseServant to title(
                    1230,
                    115..179, 206..276, 285..336, 357..419, 444..485, 503..584, 597..677,
                    hasMore = true,
                ),
                MenuMark.TitleChooseCraftEssence to
                    title(1350, 16..99, 108..191, 204..274, 295..375, 383..464, 477..557),
                MenuMark.TitleParty to title(1410, 8..83, 99..162, 181..245, 261..302, 320..404, 409..489),
            ),
            Counts(
                544,
                136,
                pitch = 25.9,
                comma = 11.6,
                tabTotal = -27.7,
                tabMost = 68.5,
                tabDigit = 20.4,
                smaller = 1.25,
                missions = Number(1.19, shift = -2, pitch = 23.0),
                shop = Number(0.94, shift = -4),
                summons = Number(1.35, shift = -3, pitch = 20.6),
                // In another font, see `price_digits`
                price = Number(1.233, pitch = 21.0),
            ),
            Levels(digit = 83, pitch = 29),
            MissionCounts(x = 10, y = 8, letter = 14, slash = 7, width = 93),
            closeNews = Point(1837, 22, Side.Right),
        )

        /** Whether the menus of this [server] can be read at all */
        fun isKnown(server: GameServer) = server is GameServer.Kr || server is GameServer.Jp

        fun of(server: GameServer) = if (server is GameServer.Jp) JAPANESE else KOREAN

        private fun title(x: Int, vararg letters: IntRange, y: Int = 5, hasMore: Boolean = false) =
            Title(Point(x, y, Side.Right), letters.toList(), hasMore)
    }
}
