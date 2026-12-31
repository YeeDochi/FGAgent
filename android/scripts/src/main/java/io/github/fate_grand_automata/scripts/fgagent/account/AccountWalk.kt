package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntryAppends
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntryItems
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntrySkills
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.FilterDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.HighestFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.HighestOriginFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.NewestFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortedByLevel
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortedByNp
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleAppends
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEnhance
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleItems
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleMyRoom
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleOrigins
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleSkills
import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.system.measureTimeMillis
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/** What the scan has to know about the pictures of the lists */
class AccountReaders(
    val catalog: Catalog,
    val menus: MenuFinder,
    val lists: OriginListReader,
    val items: ItemListReader,
    val craftEssences: CardBook,
    val details: DetailReader,
    loadCodes: () -> CodeReader,
) {
    internal val enhance = EnhancePlaces(menus)

    /** The icons are many, and only needed for the details */
    val codes by lazy(loadCodes)

    /** The QP on one of the screens of the Enhance menu */
    fun qp(picture: MenuPicture) = enhance.qp(picture)?.let { items.count(picture, it.x, it.y, QP_SIZE) }

    /**
     * The first number of "371 / 900" on a [tab] of the Spirit Origin List. The text is in the middle, so the place of the number
     * depends on how long it is.
     */
    internal fun total(picture: MenuPicture, tab: Point): Int? {
        val left = picture.stage.x(tab)
        fun number(x: Double) = items.count(picture, left + x, tab.y + TAB_NUMBER_Y, QP_SIZE, picture.whites)

        return (1..4).firstNotNullOfOrNull { digits ->
            TAB_SHIFTS.firstNotNullOfOrNull { shift ->
                val more = (digits - 3) * TAB_DIGIT / 2 + shift
                val total = number(TAB_TOTAL + more)?.takeIf { it.toString().length == digits }
                val most = total?.let { number(TAB_MOST + more) }

                total?.takeIf { most != null && most >= it }
            }
        }
    }

    /** What the skill or the ascension on the screen takes */
    fun neededQp(picture: MenuPicture) = enhance.neededQp(picture)?.let { items.count(picture, it.x, it.y, QP_SIZE) }

    companion object {
        /** How much smaller its digits are than in the list of items */
        private const val QP_SIZE = 1.23

        // The last digits of both numbers, right of the middle of the tab, if the first has three digits
        private const val TAB_NUMBER_Y = 21.5
        private const val TAB_TOTAL = -23.5
        private const val TAB_MOST = 58.5
        private const val TAB_DIGIT = 16.5

        /** The game puts the text on whole pixels */
        private val TAB_SHIFTS = listOf(0.0, -1.5, 1.5, -3.0, 3.0)

        /**
         * @param pictures all in a folder for the Korean server, in gray
         * @param itemPictures by their keys in the catalog, in colour
         * @param codes the icons of the command codes by their collection numbers, in colour
         */
        fun of(
            catalog: Catalog,
            servants: FaceBook,
            craftEssences: FaceBook,
            materials: FaceBook,
            pictures: (folder: String) -> Map<String, Pixels>,
            itemPictures: Map<String, Pixels>,
            codes: () -> Map<String, Pixels>,
        ): AccountReaders {
            // These have no collection numbers of their own, or too large ones, so the file has their places in the catalog
            val essences = catalog.craftEssences.values.toList()
            val menus = pictures("account")
            val finder = MenuFinder(menus)

            return AccountReaders(
                catalog,
                finder,
                OriginListReader(
                    CardBook(servants, catalog.servants::get),
                    CardBook(materials) { catalog.materials.getOrNull(it - 1) },
                    pictures("list_digits"),
                    pictures("list_badges"),
                ),
                ItemListReader(itemPictures, menus.getValue("item_label"), pictures("item_digits")),
                CardBook(craftEssences) { essences.getOrNull(it - 1) },
                DetailReader(finder, menus.getValue("detail_skill"), pictures("detail_digits")),
                loadCodes = { CodeReader(finder, codes()) },
            )
        }
    }
}

/**
 * Goes through the menus that show what the account has, and reads them.
 *
 * The way never comes near the buttons that enhance, sell or burn something: it only opens lists, sorts them, scrolls and
 * closes them.
 *
 * @param saved the account that will be updated
 * @param report hears what is being read now
 * @param memory has the lists of servants that were read by a scan that was stopped
 * @param values what is read at all. A list that is only for others is not opened
 */
open class AccountWalk(
    screen: MenuScreen,
    protected val readers: AccountReaders,
    private val saved: Account,
    private val report: ScanReport,
    private val memory: ScanMemory = ScanMemory(),
    private val values: Set<AccountValue> = AccountValue.ALL,
) : MenuWalk(screen, readers.menus) {
    override val closesDialogs = true

    // -- the lists of cards -----------------------------------------------------------------------

    private fun toOrigins() {
        if (shot().shows(TitleOrigins)) return
        toMenu(TitleFormation, FORMATION)
        follow({
            waitFor(TitleFormation)
            tap(SPIRIT_ORIGINS)
        }) { appears(listOf(TitleOrigins)) } ?: throw ScreenLostException("The Spirit Origin List did not open")
    }

    /** From a menu that is open to a screen behind it */
    private fun enter(entry: MenuMark, opens: MenuMark, menu: MenuMark = TitleEnhance) {
        follow({ openEntry(entry, menu) }) { appears(listOf(opens)) }
            ?: throw ScreenLostException("$entry did not open $opens")
    }

    /** A tab of the Spirit Origin List, with eight cards in a row. Each tab remembers its own size. */
    private fun openTab(tab: Point) {
        var picture = follow({
            waitFor(TitleOrigins)
            tap(tab)
        }) { opened(tab) }
        if (picture?.isFiltered() == true) picture = unfiltered(tab)
        repeat(GRID_SIZES) { tries ->
            val list = picture ?: throw ScreenLostException("The tab did not open")
            if (readers.lists.findTiles(list, ListLayout.Origins).isNotEmpty()) return
            if (tries < GRID_SIZES - 1) {
                tapFound(seen("The button for the size of the cards", menus::findGrid))
                picture = opened(tab)
            }
        }

        throw ScreenLostException("The list does not show eight cards in a row")
    }

    private fun opened(tab: Point) = (0 until LOOKS).firstNotNullOfOrNull {
        shot().takeIf { it.shows(TitleOrigins) && it.isOpen(tab) } ?: null.also { screen.wait(LOOK_WAIT) }
    }

    /** Lets the list of the open [tab] show all cards. A filter hides cards from the list and changes nothing about them. */
    private fun unfiltered(tab: Point): MenuPicture {
        follow({ tap(FILTER) }) { appears(listOf(FilterDialog)) } ?: throw FilterException()
        follow({
            waitFor(FilterDialog)
            tap(FILTER_RESET)
            tap(FILTER_OK)
        }) { opened(tab) }
        repeat(LOOKS) {
            val list = opened(tab) ?: throw FilterException()
            if (!list.isFiltered()) {
                report.note("켜져 있던 필터를 초기화했습니다")
                return list
            }
            screen.wait(LOOK_WAIT)
        }

        throw FilterException()
    }

    /** The button for the filter is blue, and orange while the list doesn't show all cards. */
    private fun MenuPicture.isFiltered(): Boolean {
        val x = stage.x(FILTER)
        // Above and below its name
        return listOf(FILTER.y - 28..FILTER.y - 20, FILTER.y + 24..FILTER.y + 32).all { rows ->
            val (blue, _, red) = color(x - 40..x + 40, rows)

            red - blue > FILTER_RED
        }
    }

    /** The open tab is red and yellow, the others are blue. */
    private fun MenuPicture.isOpen(tab: Point): Boolean {
        val x = stage.x(tab)
        val (blue, _, red) = color(x - 115..x - 86, tab.y - 35..tab.y + 34)

        return red > blue
    }

    /**
     * The list to choose a servant from, on one of the screens of the Enhance menu, with cards as large as [layout] has them.
     * Each of these lists remembers its own size.
     */
    protected fun openServants(title: MenuMark, layout: ListLayout) {
        waitFor(title)
        tap(CHOOSE_SERVANT)
        var others = 0
        repeat(GRID_SIZES * LOOKS) {
            val before = helps
            var picture = shot()
            if (helps != before) {
                // It came up after the title, and perhaps the tap went to it
                screen.wait(1.seconds)
                picture = shot()
            }
            if (readers.lists.findTiles(picture, layout).isNotEmpty()) return
            others = if (helps == before && isOtherSize(picture, title)) others + 1 else 0
            if (helps != before && picture.shows(title)) tap(CHOOSE_SERVANT)
            // The list may still be coming in
            if (others == SIZE_LOOKS) {
                menus.findGrid(picture)?.let(::tapFound)
                others = 0
            }
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The list of servants did not open")
    }

    /** Whether a list may be open, though none with the cards that were expected */
    private fun isOtherSize(picture: MenuPicture, title: MenuMark) = picture.shows(title) &&
        !menus.isAt(picture, MenuWord.NoServant, screen.stage.x(NO_SERVANT), NO_SERVANT.y)

    // -- sorting ----------------------------------------------------------------------------------

    /** @param switches those that are on */
    internal data class Sorting(val key: Point, val switches: Set<Point> = emptySet())

    /** What a sort dialog has to offer, and where. The first key is the level. */
    internal class SortPlaces(val keys: List<Point>, val switches: List<Point>)

    private fun sortPlaces(title: MenuMark) = if (title == TitleOrigins) SERVANT_SORTING else ENHANCE_SORTING

    /** What is chosen in the sort dialog. Two equal looks, as it fades in, or one that shows what is [wanted] */
    private fun sorting(places: SortPlaces, wanted: Sorting? = null): Sorting {
        var before: Sorting? = null
        repeat(LOOKS) {
            val picture = shot()
            if (!picture.shows(SortDialog)) {
                screen.wait(LOOK_WAIT)
                return@repeat
            }
            val keys = places.keys.filter { key ->
                val x = picture.stage.x(key)
                picture.whiteness(x - 100..x - 71, key.y - 15..key.y + 14) > 170
            }
            val on = places.switches.filter { switch ->
                val x = picture.stage.x(switch)
                val color = picture.color(x - 42..x + 41, switch.y - 30..switch.y + 29)
                color.max() - color.min() > 90
            }
            val now = if (keys.size == 1) Sorting(keys[0], on.toSet()) else null
            if (now != null && (now == before || now == wanted)) return now
            before = now
            screen.wait(200.milliseconds)
        }

        throw ScreenLostException("The sort settings cannot be read")
    }

    /** @return what was chosen before, to set it again afterwards */
    internal fun sort(title: MenuMark, wanted: Sorting, places: SortPlaces = sortPlaces(title)): Sorting {
        follow({
            waitFor(title)
            tap(SORT)
        }) { appears(listOf(SortDialog)) } ?: throw ScreenLostException("The sort settings did not open")
        val before = sorting(places)
        var now = before
        var seen = -1
        // Again if a window came up that took the taps
        while (now != wanted && helps != seen) {
            seen = helps
            for (switch in (now.switches - wanted.switches) + (wanted.switches - now.switches)) tap(switch)
            if (now.key != wanted.key) tap(wanted.key)
            now = sorting(places, wanted)
        }
        if (now != wanted) throw ScreenLostException("The list cannot be sorted")
        follow({ tap(SORT_OK) }) { appears(listOf(title)) }
            ?: throw ScreenLostException("The sort settings did not close")
        // The list behind it is put in order
        screen.wait(1.seconds)

        return before
    }

    /** Lets the list begin with the highest level or the newest card. @return whether it began with the others */
    private fun direct(first: MenuMark): Boolean {
        if (appears(listOf(first), 4) != null) return false
        follow({ tap(DIRECTION) }) { appears(listOf(first)) }
            ?: throw ScreenLostException("The direction of the list is not clear")

        return true
    }

    /**
     * Sorts the open list while [read] goes through it, and puts it back afterwards. That is also done if the list is that of
     * another account, because the player goes on with it, and if the lists are read instead. After any other error nobody knows what a tap would hit.
     *
     * @param first what the list has to begin with. `null` if that doesn't matter, because all of it is read
     */
    private fun <T> sorted(
        title: MenuMark,
        key: Point,
        first: MenuMark?,
        places: SortPlaces = sortPlaces(title),
        read: () -> T,
    ): T {
        val before = sort(title, Sorting(key), places)
        val isTurned = first != null && direct(first)
        fun putBack() {
            if (isTurned) tap(DIRECTION)
            if (before != Sorting(key)) sort(title, before, places)
        }
        val result = try {
            read()
        } catch (e: OtherAccountException) {
            putBack()
            throw e
        } catch (e: DetailsUnreadableException) {
            putBack()
            throw e
        }

        return result.also { putBack() }
    }

    // -- the lists --------------------------------------------------------------------------------

    /**
     * @param expected how many cards will be read, if somebody knows that
     * @param servants how many cards are before the first material, if somebody knows that
     * @param isEnough whether the pages so far are, so that the rest of the list isn't looked at. `null` = the whole list
     */
    private fun pages(
        layout: ListLayout,
        cards: CardBook? = null,
        isDated: Boolean = false,
        expected: Int? = null,
        servants: Int? = null,
        isEnough: ((List<ListPage>) -> Boolean)? = null,
    ): List<ListPage> {
        val early = EarlyReading {
            if (cards == null) readers.lists.read(it, layout) else readers.lists.read(it, layout, cards)
        }
        val reader = PageReader(
            screen,
            layout,
            isDated,
            servantsOnly = isEnough != null,
            servants = servants,
            ::uncover,
            look = { picture, tile -> readers.lists.look(picture, layout, tile) },
            read = early::of,
        )
        report.restart()
        ListScroller(screen, readers.lists, layout, ::uncover, early::begin).forEachPage { firstRow, picture ->
            val took = measureTimeMillis { reader.add(firstRow, picture) }
            val share = when {
                expected != null -> reader.cards / expected.coerceAtLeast(1).toDouble()
                isEnough == null -> layout.shareSeen(picture)
                else -> null
            }
            report.read(share, reader.cards, reader.unclear.size, took)
            // Where the list may end early, what comes last doesn't have to be readable
            if (isEnough == null) reader.checkAbove(firstRow)

            isEnough == null || !isEnough(reader.pages)
        }
        report.end()

        return reader.pages
    }

    /**
     * With what the user said about unclear cards after the last scans. The user has seen one card. If the servant would get more
     * cards than that, and one that is not certain has levels, it may be somebody else's, so the user is asked again.
     */
    private fun Cards.answered(part: AccountPart = AccountPart.Servants): Cards {
        val all = mapValues { (_, tile) -> tile.answered(part) }
        if (part != AccountPart.Servants) return all
        val shared = keys.filter { !getValue(it).isMaterial }.groupBy({ all.getValue(it).card?.number }, ::getValue)
            .filterValues { same -> same.size > 1 && same.any { it.isDoubt && (it.level ?: 1) > 1 } }.keys

        return mapValues { (place, tile) -> all.getValue(place).takeIf { it.card?.number !in shared } ?: tile }
    }

    /** [Tile.likely] still says whom it looks like. */
    private fun Tile.answered(part: AccountPart = AccountPart.Servants): Tile {
        val answers = saved.answers[part] ?: return this
        val known = if (part == AccountPart.Servants) readers.catalog.servants else readers.catalog.craftEssences
        val answer = if (isDoubt) known[answers[likely?.number]] else null

        return if (answer == null) this else copy(card = answer)
    }

    /**
     * All cards of the open tab of the Spirit Origin List. Rows of embers look the same, so a row can be missed or read twice. The
     * game says on the tab how many cards there are, without those that servants give at bond level 10: 712 on a list of 727, 15 of
     * which were such ones.
     *
     * @throws ScanException if it was another number twice, for example because the player has set a filter
     */
    private fun wholeTab(tab: Point, cards: CardBook? = null): Cards {
        repeat(TAB_READS) {
            val seen = collect(pages(ListLayout.Origins, cards), ListLayout.Origins)
            if (isWhole(seen.values.count { it.likely?.isBond != true }, tab) != false) return seen
        }

        throw ScanException("The game has another number of cards than were read. Is a filter on?")
    }

    /** Whether the game has as many cards on the open [tab]. `null` if that can't be read */
    private fun isWhole(size: Int, tab: Point): Boolean? {
        val total = steady { readers.total(it, tab) }
        if (total == null) report.note("게임에 적힌 카드 수를 읽지 못했습니다")
        if (total == null || total == size) return total?.let { true }
        report.note("${size}장을 읽었는데 게임에는 ${total}장이 있습니다")

        return false
    }

    /**
     * All cards of the open list. It may be in any order, and the cards show what they are sorted by: a date or the ATK instead
     * of the level. So the order can't stay as it is.
     */
    internal fun all(
        title: MenuMark,
        layout: ListLayout,
        cards: CardBook? = null,
        places: SortPlaces = sortPlaces(title),
    ) = sorted(title, places.keys.first(), first = null, places) {
        val seen = if (title == TitleOrigins) {
            wholeTab(if (cards == null) SERVANT_TAB else CE_TAB, cards)
        } else {
            collect(pages(layout, cards), layout)
        }

        seen.answered(if (cards == null) AccountPart.Servants else AccountPart.CraftEssences)
    }

    /** The cards of the open list that are above level 1, or NP level 1 */
    private fun top(title: MenuMark, key: Point, layout: ListLayout, expected: Int? = null) =
        sorted(title, key, if (title == TitleOrigins) HighestOriginFirst else HighestFirst) {
            val pages = pages(layout, expected = expected) {
                it.last().tiles.any { tile -> tile.isMaterial || tile.level == 1 }
            }

            collectTop(pages, layout).answered()
        }

    /**
     * The servants of the open list, from the newest to those that were already there the last time. All of them if nothing is
     * known from then.
     *
     * @param enough this many cards are enough
     */
    private fun newest(known: List<Int>, enough: Int = Int.MAX_VALUE): Cards {
        fun cards(pages: List<ListPage>) = collect(pages, ListLayout.Skills).answered()

        return sorted(TitleSkills, BY_DATE, NewestFirst) {
            cards(
                pages(ListLayout.Skills, isDated = true) { pages ->
                    cards(pages).let { it.size >= enough || newerThan(numbersOf(it), known) != null }
                },
            )
        }
    }

    // -- all of it --------------------------------------------------------------------------------

    /**
     * The servants that came since the last time, and all that are above level 1. The lists begin with them, so most of each
     * list isn't looked at. So whoever is missing stays in the account, and is only named in the log.
     */
    fun changes(): Account {
        openSkills()
        report.begin(if (AccountValue.Skills in values) "서번트 레벨과 스킬" else "서번트 레벨")
        val bySkill = top(TitleSkills, BY_LEVEL, ListLayout.Skills)
        check(bySkill)
        report.begin("새로 생긴 서번트")
        val newest = newest(saved.newest)
        val byAppend = ifRead(AccountValue.AppendSkills) {
            openAppends()
            report.begin("서번트 어펜드 스킬")
            top(TitleAppends, BY_LEVEL, ListLayout.Appends, bySkill.size)
        }
        val byNp = ifRead(AccountValue.NpLevels) {
            openServantTab()
            report.begin("서번트 보구 단계")
            top(TitleOrigins, BY_NP, ListLayout.Origins)
        }
        val seen = (numbersOf(bySkill) + numbersOf(byAppend)).toSet()
        val missing = saved.servants.filter { it.level > 1 && it.number !in seen }
        if (missing.isNotEmpty()) {
            val names = missing.joinToString { "${readers.catalog.servants[it.number] ?: "No.${it.number}"}" }
            report.note("목록에서 못 본 서번트는 그대로 둡니다. 게임에서 없앴다면 전부 다시 읽을 때 빠집니다: $names")
        }

        return saved.with(ServantChanges(newest, bySkill, byAppend, byNp), values)
    }

    /** All servants. A list that a stopped scan has read is not even opened. */
    fun servants(): Account {
        val byLevel = once("서번트 레벨, 재료") { name ->
            openServantTab()
            originsSorted(BY_LEVEL, SortedByLevel) {
                report.begin(name)
                wholeTab(SERVANT_TAB).answered()
            }
        }
        check(byLevel)
        val byNp = ifRead(AccountValue.NpLevels) {
            once("서번트 보구 단계") { name ->
                openServantTab()
                originsSorted(BY_NP, SortedByNp) {
                    report.begin(name)
                    val servants = byLevel.values.count { !it.isMaterial }
                    val pages = pages(ListLayout.Origins, expected = servants, servants = servants) {
                        it.last().tiles.all { tile -> tile.isMaterial || tile.card == null }
                    }
                    collect(pages, ListLayout.Origins, servantsOnly = true).answered()
                }
            }
        }

        // Two orders of one list. They are read again together. The next scan needs the newest cards even without the skills
        var newest = memory.list(NEWEST_LIST).orEmpty()
        val bySkill = once(if (AccountValue.Skills in values) "서번트 스킬" else "새로 생긴 서번트") { name ->
            openSkills()
            report.begin(name)
            newest = newest(emptyList(), NEWEST).also { memory.add(NEWEST_LIST, it) }
            ifRead(AccountValue.Skills) { all(TitleSkills, ListLayout.Skills) }
        }
        val byAppend = ifRead(AccountValue.AppendSkills) {
            once("서번트 어펜드 스킬") { name ->
                openAppends()
                report.begin(name)
                all(TitleAppends, ListLayout.Appends)
            }
        }
        toMenu(TitleEnhance, ENHANCE)

        return saved.with(ServantLists(byLevel, byNp, bySkill, byAppend, newest), values)
    }

    private fun ifRead(value: AccountValue, read: () -> Cards): Cards = if (value in values) read() else emptyMap()

    private fun openSkills() {
        toMenu(TitleEnhance, ENHANCE)
        enter(EntrySkills, TitleSkills)
        openServants(TitleSkills, ListLayout.Skills)
    }

    private fun openAppends() {
        toMenu(TitleEnhance, ENHANCE)
        enter(EntryAppends, TitleAppends)
        openServants(TitleAppends, ListLayout.Appends)
    }

    private fun openServantTab() {
        // Whoever was open when the last scan stopped. The way to the list doesn't know the details
        if (isDetails(screen.look())) closeDetails()
        toOrigins()
        openTab(SERVANT_TAB)
    }

    /** @param read begins the report on the list with its [name], once the list is open */
    private fun once(name: String, read: (String) -> Cards): Cards {
        memory.list(name)?.let { cards ->
            report.skip(name)

            return cards
        }

        return read(name).also { memory.add(name, it) }
    }

    /** Only the list by level, for the embers. The quests for them and most summons change nothing else. */
    fun embers(): Account {
        toOrigins()
        openTab(SERVANT_TAB)
        val cards = originsSorted(BY_LEVEL, SortedByLevel) {
            report.begin("강화 재료")
            wholeTab(SERVANT_TAB)
        }
        check(cards)

        return saved.withMaterials(cards)
    }

    /** The whole Spirit Origin List in one order, highest first, so that the materials are at its end */
    private fun <T> originsSorted(key: Point, sorted: MenuMark, read: () -> T) =
        sorted(TitleOrigins, key, HighestOriginFirst) {
            waitFor(sorted)
            read()
        }

    // -- the details of servants ------------------------------------------------------------------

    /**
     * Everything about the servants from the Spirit Origin List: opens each one above level 1. The lists of the Enhance menu
     * would say nothing that isn't there as well. Nothing that was read is lost if it stops.
     *
     * shortcut: a servant at level 1 isn't opened, so a skill that was raised at level 1 counts as level 1.
     *
     * @param withCopies opens every card above level 1, and not only the first one of each servant, which is the best
     * @param save gets the account after every servant. The next time goes on after the servants of [Account.opened]
     * @throws DetailsUnreadableException if not even one of the first few can be read
     */
    fun details(withCopies: Boolean = false, save: (Account) -> Unit): Account {
        val opened = saved.opened.toMutableSet()
        val old = saved.servants.associateBy { it.number }
        // As they were read, even if that is lower than before
        val servants = old.toMutableMap()
        // Servants of whom something was not certain, for the user to look at
        val open = mutableMapOf<Int, UnclearCard>()
        val seen = mutableSetOf<Int>()
        // Going on after the list was lost begins with those who could not be read before
        var hasRead = opened.isNotEmpty()
        // Two pages have some rows in common
        val places = mutableSetOf<Int>()
        val copies = mutableMapOf<Int, List<OwnedServant>>()
        // Of cards that only the user has recognized, by their places. The next page may still show for certain who it is
        val guesses = mutableMapOf<Int, ServantSheet>()
        val early = EarlyReading { readers.lists.read(it, ListLayout.Origins) }
        val look = { picture: MenuPicture, tile: Tile -> readers.lists.look(picture, ListLayout.Origins, tile) }
        val reader = PageReader(screen, ListLayout.Origins, uncover = ::uncover, look = look, read = early::of)
        fun account(servants: Map<Int, OwnedServant>, opened: Collection<Int>) = saved.copy(
            servants = servants.values.toList(),
            opened = opened.toList(),
            unclear = saved.unclear.filter {
                it.part != AccountPart.Servants || (it.guess !in open && !(it.isKnown && it.guess in opened))
            } + open.values,
        )

        /** Which cards are not certain is only known at the end. Until then nobody gets lower, and is opened again the next time. */
        fun saveSoFar() {
            val best = servants.mapValues { (number, servant) -> servant.notBelow(old[number]) }
            save(account(best, opened.filter { best[it] == servants[it] }))
        }

        val pace = Pace()
        openServantTab()
        originsSorted(BY_LEVEL, SortedByLevel) {
            report.begin("서번트 상세 화면")
            ListScroller(screen, readers.lists, ListLayout.Origins, ::uncover, early::begin).forEachPage {
                    firstRow,
                    picture,
                ->
                val from = reader.pages.size
                reader.add(firstRow, picture)
                val tiles = reader.pages.drop(from).flatMap { it.tiles }.groupBy { it.row to it.column }
                    .values.map(::settled)
                if (from == 0) checkFirst(tiles.map { it.answered() })
                val share = ListLayout.Origins.shareSeen(picture)
                val waiting = ArrayDeque<() -> Unit>()
                for (tile in tiles) {
                    val number = tile.answered().card?.number?.takeIf { !tile.isMaterial } ?: continue
                    val (level, maxLevel) = (tile.level ?: continue) to (tile.maxLevel ?: continue)
                    val place = (firstRow + tile.row) * ListLayout.Origins.columns + tile.column
                    if (level == 1 || !places.add(place)) continue
                    if (tile.isDoubt) {
                        val reading = pace.shot { photograph(tile) }
                        waiting += {
                            val sheet = reading.get()
                            val isRead = sheet.servant(number, level, maxLevel, null, values) != null
                            guesses[place] = if (isRead) sheet else open(tile)
                        }
                        if (waiting.size > 1) pace.reading(waiting.removeFirst())
                        continue
                    }
                    // The first card of a servant is the best one
                    if (!seen.add(number)) {
                        if (!withCopies) continue
                        val reading = pace.shot { photograph(tile) }
                        waiting += {
                            val copy = reading.get().servant(number, level, maxLevel, null, values)
                                ?: open(tile).servant(number, level, maxLevel, null, values)
                            if (copy == null) report.note("No.$number Lv.$level: 다른 장을 읽지 못했습니다")
                            copies[number] = copies[number].orEmpty() + listOfNotNull(copy)
                            servants[number]?.let { servants[number] = it.copy(others = copies.getValue(number)) }
                            saveSoFar()
                            report.read(share, places.size, open.size)
                        }
                        if (waiting.size > 1) pace.reading(waiting.removeFirst())
                        continue
                    }
                    if (number in opened && servants[number]?.level == level) continue
                    val before = servants[number]
                    val reading = pace.shot { photograph(tile) }
                    waiting += {
                        val photographed = reading.get()
                        photographed.missing(values).takeIf { it.isNotEmpty() }?.let {
                            report.note("No.$number: 찍은 것에 없어 다시 엽니다: ${it.joinToString()} (${reading.pages}쪽)")
                        }
                        val servant = photographed.servant(number, level, maxLevel, before, values)
                            // Slower, but it looks twice at everything
                            ?: open(tile).let { sheet ->
                                sheet.servant(number, level, maxLevel, before, values).also {
                                    if (it == null) {
                                        open[number] = sheet.unclear(number, level, maxLevel)
                                            .copy(look = look(picture, tile))
                                    }
                                }
                            }
                        if (servant != null) {
                            servants[number] =
                                servant.copy(cards = before?.cards ?: 1, others = before?.others.orEmpty())
                            opened += number
                            hasRead = true
                        } else if (!hasRead && open.size == HOPELESS) {
                            throw DetailsUnreadableException("상세 화면에서 ${open.size}명을 모두 읽지 못했습니다")
                        }
                        saveSoFar()
                        report.read(share, seen.size, open.size)
                    }
                    // This one is read while the next one is open
                    if (waiting.size > 1) pace.reading(waiting.removeFirst())
                }
                while (waiting.isNotEmpty()) pace.reading(waiting.removeFirst())
                // Nobody has to be opened on most pages
                report.read(share, seen.size, open.size)

                // Embers are at level 1 as well, so there are servants behind them
                true
            }
            report.end()
        }
        val cards = collect(reader.pages, ListLayout.Origins).answered()
        for ((place, sheet) in guesses) {
            val tile = cards[place] ?: continue
            val number = tile.card?.number ?: continue
            val (level, maxLevel) = (tile.level ?: continue) to (tile.maxLevel ?: continue)
            val before = servants[number]
            // The next page has shown for certain that this servant has two cards, or a better one is known. The best one counts,
            // as levels never fall
            val other = before?.takeIf { (number in seen && number !in open) || it.level > level }
            if ((open[number]?.level ?: 0) >= level) continue
            val servant = sheet.servant(number, level, maxLevel, before, values)
            if (servant == null) {
                if (other == null || other.level < level) open[number] = sheet.unclear(number, level, maxLevel)
                continue
            }
            val all = (listOfNotNull(other, servant) + copies[number].orEmpty()).sortedByDescending { it.level }
            if (withCopies) copies[number] = all.drop(1).map { it.copy(cards = 1, others = emptyList()) }
            val others = copies[number] ?: before?.others.orEmpty()
            servants[number] = all[0].copy(cards = before?.cards ?: 1, others = others)
            seen += number
            if (all[0] === servant) {
                open -= number
                opened += number
            }
            saveSoFar()
        }
        // The number on the tab is only seen while the list is open
        val isWhole = isWhole(cards.size, SERVANT_TAB)
        val byNp = ifRead(AccountValue.NpLevels) {
            report.begin("레벨 1 서번트의 보구 단계")
            top(TitleOrigins, BY_NP, ListLayout.Origins)
        }
        // For [changes], the next time
        openSkills()
        report.begin("새로 생긴 서번트")
        val newest = newest(emptyList(), NEWEST)
        toMenu(TitleEnhance, ENHANCE)

        return account(servants, opened).withOpened(cards, byNp, values, isWhole == true, newest, saved.servants).let {
            if (isWhole != false) it.withMaterials(cards) else it
        }
    }

    /** The list begins with the highest level, so whoever was above the last one of the first page has to be on it. */
    private fun checkFirst(tiles: List<Tile>) {
        val last = tiles.mapNotNull { it.level }.minOrNull() ?: return
        val best = saved.copy(servants = saved.servants.filter { it.level > last })
        if (isOtherAccount(best, tiles.withIndex().associate { (i, tile) -> i to tile })) throw OtherAccountException()
    }

    /** Where the time goes. It says so while it goes on, because a long scan may not come to its end. */
    private inner class Pace {
        private var shots = 0
        private var shooting = 0L
        private var waiting = 0L

        fun <T> shot(shoot: () -> T): T {
            val result: T
            shooting += measureTimeMillis { result = shoot() }
            if (++shots % PACE_EVERY == 0) {
                val (each, late) = listOf(shooting, waiting).map { "%.1f".format(it / 1000.0 / shots) }
                report.note("${shots}명: 한 명에 찍기 ${each}초, 읽기를 기다림 ${late}초")
            }

            return result
        }

        fun reading(read: () -> Unit) {
            waiting += measureTimeMillis(read)
        }
    }

    private val camera by lazy { SheetCamera(screen, readers.details, { readers.codes }, values) }

    /** What the details of the servant on this card say, or an incomplete sheet. The list is open again afterwards. */
    private fun photograph(tile: Tile) = inDetails(tile) { camera.shoot() }

    /** The same, step by step */
    private fun open(tile: Tile) = inDetails(tile) { readSheet() }

    private fun <T> inDetails(tile: Tile, read: () -> T): T {
        waitFor(TitleOrigins)
        screen.tap(tile.x + CARD_MIDDLE, tile.y + CARD_MIDDLE)
        // Windows aren't looked for here, because the screen would be taken for one
        var picture = screen.look()
        repeat(LOOKS) {
            if (!picture.shows(TitleOrigins)) return@repeat
            screen.wait(LOOK_WAIT)
            picture = screen.look()
        }
        if (picture.shows(TitleOrigins)) throw ScreenLostException("The details of a servant did not open")
        val result = read()
        closeDetails()

        return result
    }

    /**
     * Back to the list. The game doesn't take the tap while it is still loading the servant. It is only tapped again where the
     * details are certain, because the same place on the list leaves the list.
     */
    private fun closeDetails() {
        tap(CLOSE_DETAILS)
        repeat(CLOSE_TAPS) {
            repeat(CLOSE_LOOKS) {
                if (screen.look().shows(TitleOrigins)) return
                screen.wait(LOOK_WAIT)
            }
            if (isDetails(screen.look())) tap(CLOSE_DETAILS)
        }
        waitFor(TitleOrigins)
    }

    /** Whether something of the details of a servant is on the screen for certain */
    private fun isDetails(picture: MenuPicture): Boolean {
        if (picture.shows(TitleOrigins)) return false
        if (readers.details.head(picture) != null) return true
        val page = readers.details.page(picture)

        return page.skills.isNotEmpty() || page.np != null || page.appendsFrom != null ||
            readers.codes.find(picture) != null
    }

    /** From the top to the cards, which are the last part that matters. How far down they are depends on the skills. */
    private fun readSheet(): ServantSheet {
        val sheet = ServantSheet()
        sheet.head = still(readers.details::head) ?: run {
            // It may still be where somebody else was left
            repeat(DETAIL_SWIPES) { swipeDetails(isDown = false) }
            still(readers.details::head)
        }
        repeat(SHEET_PAGES) {
            still { picture -> readers.details.page(picture) to readers.codes.find(picture) }?.let { (page, cards) ->
                sheet.add(page)
                if (sheet.isComplete(values)) return sheet
                if (cards != null) {
                    if (AccountValue.CommandCodes !in values) return sheet
                    sheet.codes = still { picture ->
                        readers.codes.find(picture)?.let { readers.codes.read(picture, it) }
                    }.orEmpty()

                    return sheet
                }
            }
            swipeDetails(isDown = true)
        }

        return sheet
    }

    /** What two looks in a row have in common, without looking for windows */
    private fun <T : Any> still(read: (MenuPicture) -> T?): T? {
        var before: T? = null
        repeat(LOOKS) {
            val now = read(screen.look())
            if (now != null && now == before) return now
            before = now
            screen.wait(DETAIL_WAIT)
        }

        return null
    }

    private fun swipeDetails(isDown: Boolean) {
        val (low, high) = DETAIL_ROWS.last to DETAIL_ROWS.first
        val x = screen.stage.x(IN_DETAILS)
        if (isDown) screen.swipe(x, low, high) else screen.swipe(x, high, low)
        screen.wait(DETAIL_WAIT)
    }

    private fun check(cards: Cards) {
        if (isOtherAccount(saved, cards)) throw OtherAccountException()
    }

    /** All Craft Essences */
    fun craftEssences(): Account {
        toOrigins()
        openTab(CE_TAB)
        report.begin("개념예장")

        return saved.withCraftEssences(
            all(TitleOrigins, ListLayout.Origins, readers.craftEssences, CRAFT_ESSENCE_SORTING),
        )
    }

    /** QP and the items of My Room */
    fun items(): Account {
        toMenu(TitleEnhance, ENHANCE)
        enter(EntrySkills, TitleSkills)
        report.begin("아이템과 QP")
        val qp = qp()
        toMenu(TitleMyRoom, MY_ROOM)
        enter(EntryItems, TitleItems, TitleMyRoom)
        report.restart()
        val items = ItemScroller(screen, readers.items, ::uncover) { items, share -> report.read(share, items) }.items()
        report.end()
        toMenu(TitleMyRoom, MY_ROOM)

        return saved.copy(qp = qp, items = items.map { OwnedItem(it.key, it.count) })
    }

    /** Two equal looks, because the screen may still be fading in */
    protected fun qp() = steady { readers.qp(it) } ?: throw ScanException("QP cannot be read")

    companion object {
        /** How many lists [servants] and [changes] read: two always, for the levels and the newest */
        fun servantLists(values: Set<AccountValue>) =
            2 + listOf(AccountValue.NpLevels, AccountValue.AppendSkills).count { it in values }

        /** The same for all servants: their details have what is in the lists as well, so either these or those are read */
        fun wholeLists(values: Set<AccountValue>) = if (values.needDetails) 3 else servantLists(values)

        /** The middle of a card in the Spirit Origin List, from its corner */
        private const val CARD_MIDDLE = 85

        // The details of a servant, which have the box with everything on the right

        /** Narrower than on the lists. Right beside it is the picture of the servant, which opens on the whole screen */
        private val CLOSE_DETAILS = Point(57, 63, Side.Left)

        /** The list was there again after 1 second. One of 100 times the tap had no effect. */
        private const val CLOSE_TAPS = 4
        private const val CLOSE_LOOKS = 6
        private val IN_DETAILS = Point(1300, 660, Side.Right)

        /** As far as the name of a skill can go without being skipped */
        private val DETAIL_ROWS = 380..1040
        private const val DETAIL_SWIPES = 4
        private const val SHEET_PAGES = 13

        /** One alone may have something new. Three in a row at the start have only the screen in common. */
        private const val HOPELESS = 3
        private val DETAIL_WAIT = 200.milliseconds

        /** Where the plus is, on a screen without a servant */
        val NO_SERVANT = Point(296, 610)
        private const val SIZE_LOOKS = 3
        private const val TAB_READS = 2
        private const val NEWEST_LIST = "newest"

        private val MY_ROOM = Point(1713, 895)

        private val SPIRIT_ORIGINS = Point(1430, 705, Side.Right)
        private val SERVANT_TAB = Point(148, 193, Side.Left)
        private val CE_TAB = Point(430, 193, Side.Left)
        private val CHOOSE_SERVANT = Point(295, 600)

        private const val PACE_EVERY = 8
        internal val SORT = Point(1687, 194, Side.Right)

        /** Measured at 2340x1080, where red is about 200 above blue with a filter and 200 below it without one */
        internal val FILTER = Point(1462, 194, Side.Right)
        private const val FILTER_RED = 60

        // The dialog of that button
        internal val FILTER_RESET = Point(337, 954)
        internal val FILTER_OK = Point(1581, 954)
        private val DIRECTION = Point(1869, 200, Side.Right)

        // The dialog of the sort button
        internal val SORT_OK = Point(1280, 952)
        private val SORT_KEYS = listOf(286, 428, 574).flatMap { y ->
            listOf(480, 798, 1116, 1434).map { x -> Point(x, y) }
        }
        internal val BY_LEVEL = Point(480, 286)
        private val BY_NP = Point(1116, 286)
        internal val BY_DATE = Point(1116, 574)

        // Smart sorting (only in the Enhance menu) and select sorting put some cards first
        internal val ENHANCE_SORTING = SortPlaces(SORT_KEYS, listOf(Point(866, 706), Point(1530, 706)))
        private val SERVANT_SORTING = SortPlaces(SORT_KEYS, listOf(Point(1200, 706)))

        /** Craft Essences have fewer keys, and all of them are elsewhere */
        internal val CRAFT_ESSENCE_SORTING = SortPlaces(
            listOf(480, 798, 1116, 1434).map { x -> Point(x, 350) } + listOf(642, 960, 1280).map { x -> Point(x, 481) },
            listOf(Point(1200, 634)),
        )
    }
}

/**
 * Goes through the list of items.
 *
 * @param onRead hears how many there are so far, and how much of the list that is
 */
internal class ItemScroller(
    private val screen: MenuScreen,
    private val reader: ItemListReader,
    private val uncover: (picture: MenuPicture, isList: Boolean) -> Boolean = { _, _ -> false },
    private val onRead: (items: Int, share: Double?) -> Unit = { _, _ -> },
) {
    private val early = EarlyReading(reader::read)

    private class Look(val picture: MenuPicture, val cards: List<Point>, val bar: IntRange?) {
        fun isSame(other: Look) = cards.size == other.cards.size && isNear(bar?.first, other.bar?.first) &&
            cards.zip(other.cards).all { (a, b) -> a.x == b.x && isNear(a.y, b.y) } &&
            // Without a bar it could have gone on by whole rows
            (bar != null || looksLike(other))

        private fun looksLike(other: Look): Boolean {
            val rows = ItemListReader.VIEW.first + 8 until ItemListReader.VIEW.last - 8 step 12
            val columns = cards.minOf { it.x } until cards.maxOf { it.x } + 600 step 12
            val equal = rows.sumOf { y ->
                columns.count { x ->
                    abs(picture.brightness(x, y) - other.picture.brightness(x, y)) <
                        25
                }
            }

            return equal > 0.9 * rows.count() * columns.count()
        }

        private fun isNear(a: Int?, b: Int?) = if (a == null || b == null) a == b else abs(a - b) <= STILL
    }

    /** The list once it has moved, or stands still for longer than the game ever hangs */
    private fun lookAfter(before: Look): Look {
        val look = look()
        if (!look.isSame(before)) return look
        screen.wait(LATE)

        return look()
    }

    private fun look(): Look {
        var before = emptyList<Point>()
        var first: MenuPicture? = null
        repeat(SETTLE_LOOKS) {
            val now = screen.look()
            val cards = reader.cards(now)
            if (uncover(now, cards.isNotEmpty())) {
                before = emptyList()
                return@repeat
            }
            if (cards.isNotEmpty() && cards == before) {
                // The first of the two, because it is already being read
                val picture = first ?: now
                val shift = picture.stage.shift(Side.Middle)
                val bar = picture.barHandle(
                    BAR_X.first + shift..BAR_X.last + shift,
                    ItemListReader.VIEW.first - 6..ItemListReader.VIEW.last + 5,
                )

                return Look(picture, cards, bar)
            }
            before = cards
            first = now
            if (cards.isNotEmpty()) early.begin(now)
            screen.wait(SETTLE_WAIT)
        }

        throw ScanException("The list of items is not there, or it does not stand still")
    }

    /** From the middle of a card, because the game takes no swipe that begins between two rows, and seldom one beside them. */
    private fun swipe(look: Look, isDown: Boolean, by: Int = SWIPE) {
        val card = if (isDown) look.cards.last() else look.cards.first()
        val from = card.y + ItemListReader.CARD_HEIGHT / 2
        val to = if (isDown) from - by else from + by

        screen.swipe(
            card.x + CARD_MIDDLE,
            from,
            to.coerceIn(ItemListReader.VIEW.first + 10..ItemListReader.VIEW.last - 10),
        )
    }

    /**
     * Pushes the list up a little and moves it down again. If it comes back to the same place, that is its end, wherever this
     * phone shows the scroll bar.
     *
     * @return the list afterwards, and whether this is the end
     */
    private fun checkEnd(bottom: Look): Pair<Look, Boolean> {
        swipe(bottom, isDown = false, by = PUSH_UP)
        var look = lookAfter(bottom)
        val takesSwipes = !look.isSame(bottom)
        if (!takesSwipes) {
            dragBar(bottom.bar ?: return look to false, -barWay(bottom.bar))
            look = lookAfter(bottom)
            if (look.isSame(bottom)) return look to false
        }
        repeat(2) {
            val bar = look.bar
            if (takesSwipes || bar == null) swipe(look, isDown = true) else dragBar(bar, 2 * barWay(bar))
            val next = lookAfter(look)
            if (!next.isSame(look)) return next to next.isSame(bottom)
        }

        return look to false
    }

    /** How far the handle goes while the list goes on by [BAR_MOVE] */
    private fun barWay(bar: IntRange): Int {
        val size = bar.last - bar.first + 1.0

        return (BAR_MOVE * size / (ItemListReader.VIEW.last - ItemListReader.VIEW.first)).roundToInt().coerceAtLeast(10)
    }

    private fun dragBar(bar: IntRange, by: Int) {
        val x = (BAR_X.first + BAR_X.last) / 2 + screen.stage.shift(Side.Middle)
        val y = (bar.first + bar.last) / 2

        screen.swipe(x, y, y + by)
    }

    private fun move(look: Look, ignored: Int, isDown: Boolean) {
        if (ignored < BAR_AFTER || look.bar == null) return swipe(look, isDown)

        dragBar(look.bar, if (isDown) barWay(look.bar) else -barWay(look.bar))
    }

    private fun toTop(): Look {
        var look = look()
        var ignored = 0
        repeat(MAX_PAGES) {
            val bar = look.bar
            if (bar == null || bar.first <= BAR_Y.first + BAR_SLACK) return look
            if (ignored < BAR_AFTER) swipe(look, isDown = false) else dragBar(bar, BAR_Y.first - bar.first - 10)
            val next = lookAfter(look)
            ignored = if (next.isSame(look)) ignored + 1 else 0
            look = next
        }

        throw ScanException("The top of the list of items was not reached")
    }

    fun items(): List<ItemCard> {
        var look = toTop()
        var items = early.of(look.picture)
        var ignored = 0
        var skips = 0
        var hasMoved = false
        var isTooFar = false
        repeat(MAX_PAGES) {
            val bar = look.bar
            onRead(items.size, bar?.let { (it.last - BAR_Y.first) / (BAR_Y.last - BAR_Y.first).toDouble() })
            // Without a bar it is short, or this phone shows it elsewhere
            if (!isTooFar &&
                if (bar == null) !hasMoved && ignored == 3 else bar.last >= BAR_Y.last - BAR_SLACK
            ) {
                return items
            }
            move(look, ignored, isDown = !isTooFar)
            val next = lookAfter(look)
            // The game ignores a swipe now and then
            if (next.isSame(look)) {
                if (++ignored >
                    MAX_IGNORED
                ) {
                    throw ScanException("The list of items does not move, but this is not its end")
                }
                if (ignored < CHECK_AFTER || isTooFar || (bar == null && !hasMoved)) return@repeat
                val (now, isEnd) = checkEnd(look)
                if (isEnd) return items
                if (now.isSame(look)) return@repeat
                ignored = 0
                look = now
                join(items, early.of(look.picture))?.let { items = it }
                return@repeat
            }
            ignored = 0
            hasMoved = true
            look = next
            val longer = join(items, early.of(look.picture))
            isTooFar = longer == null
            if (longer == null && ++skips > MAX_SKIPS) throw ScanException("Some items were skipped while scrolling")
            items = longer ?: items
        }

        throw ScanException("The list of items has no end")
    }

    private companion object {
        const val SETTLE_LOOKS = 12
        val SETTLE_WAIT = 250.milliseconds

        /** Less than two rows, because only three are always complete */
        const val SWIPE = 400

        /** Half the width of a card */
        const val CARD_MIDDLE = 320

        /** Must be less than a swipe down, to come back to the end */
        const val PUSH_UP = 250

        /** Swipes that did nothing before it is checked whether this is the end */
        const val CHECK_AFTER = 3

        /** Pixels that the list may seem to move while it stands still */
        const val STILL = 2
        val BAR_X = 1868..1887
        val BAR_Y = 176..1025
        const val BAR_SLACK = 5
        const val MAX_IGNORED = 5
        const val MAX_PAGES = 100

        /** The game can hang for a moment. Then the list only moves when it already looks as if a swipe did nothing. */
        val LATE = 1500.milliseconds

        /** It goes back if it came too far, but not forever. */
        const val MAX_SKIPS = 4

        /** Sometimes the game takes no more swipes on this list, but the scroll bar still works. It is used after this many. */
        const val BAR_AFTER = 2

        /** How far that moves the list */
        const val BAR_MOVE = 370
    }
}
