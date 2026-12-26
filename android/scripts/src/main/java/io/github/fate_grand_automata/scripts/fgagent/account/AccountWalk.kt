package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntryAppends
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntryItems
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntrySkills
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
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/** What the scan has to know about the pictures of the lists */
class AccountReaders(
    val menus: MenuFinder,
    val lists: OriginListReader,
    val items: ItemListReader,
    val craftEssences: CardBook,
) {
    companion object {
        /**
         * @param pictures all in a folder for the Korean server, in gray
         * @param itemPictures by their keys in the catalog, in colour
         */
        fun of(
            catalog: Catalog,
            servants: FaceBook,
            craftEssences: FaceBook,
            materials: FaceBook,
            pictures: (folder: String) -> Map<String, Pixels>,
            itemPictures: Map<String, Pixels>,
        ): AccountReaders {
            // These have no collection numbers of their own, or too large ones, so the file has their places in the catalog
            val essences = catalog.craftEssences.values.toList()
            val menus = pictures("account")

            return AccountReaders(
                MenuFinder(menus),
                OriginListReader(
                    CardBook(servants, catalog.servants::get),
                    CardBook(materials) { catalog.materials.getOrNull(it - 1) },
                    pictures("list_digits"),
                    pictures("list_badges"),
                ),
                ItemListReader(itemPictures, menus.getValue("item_label"), pictures("item_digits")),
                CardBook(craftEssences) { essences.getOrNull(it - 1) },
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
 * This is a port of `harness/account_walk.py` in FGAgent.
 *
 * @param saved the account that will be updated
 * @param say what is being read now
 */
open class AccountWalk(
    screen: MenuScreen,
    protected val readers: AccountReaders,
    private val saved: Account,
    private val say: (String) -> Unit,
) : MenuWalk(screen, readers.menus) {
    // -- the lists of cards -----------------------------------------------------------------------

    private fun toOrigins() {
        if (!shot().shows(TitleOrigins)) {
            toMenu(TitleFormation, FORMATION)
            tap(SPIRIT_ORIGINS)
        }
        waitFor(TitleOrigins)
    }

    /** A tab of the Spirit Origin List, with eight cards in a row. Each tab remembers its own size. */
    private fun openTab(tab: Point) {
        waitFor(TitleOrigins)
        tap(tab)
        repeat(GRID_SIZES) { tries ->
            val picture = (0 until LOOKS).firstNotNullOfOrNull {
                shot().takeIf { it.shows(TitleOrigins) && it.isOpen(tab) } ?: null.also { screen.wait(LOOK_WAIT) }
            } ?: throw ScreenLostException("The tab did not open")
            if (readers.lists.findTiles(picture, ListLayout.Origins).isNotEmpty()) return
            if (tries < GRID_SIZES - 1) tap(if (screen.stage.isWide) WIDE_GRID else GRID)
        }

        throw ScreenLostException("The list does not show eight cards in a row")
    }

    /** The open tab is red and yellow, the others are blue. */
    private fun MenuPicture.isOpen(tab: Point): Boolean {
        val x = stage.x(tab)
        val (blue, _, red) = color(x - 115..x - 86, tab.y - 35..tab.y + 34)

        return red > blue
    }

    /** The list to choose a servant from, on one of the screens of the Enhance menu */
    protected fun openServants(title: MenuMark, layout: ListLayout) {
        waitFor(title)
        tap(CHOOSE_SERVANT)
        repeat(LOOKS) {
            val before = helps
            var picture = shot()
            if (helps != before) {
                // It came up after the title, and perhaps the tap went to it
                screen.wait(1.seconds)
                picture = shot()
            }
            if (readers.lists.findTiles(picture, layout).isNotEmpty()) return
            if (helps != before && picture.shows(title)) tap(CHOOSE_SERVANT)
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The list of servants did not open")
    }

    // -- sorting ----------------------------------------------------------------------------------

    /** @param switches those that are on */
    private data class Sorting(val key: Point, val switches: Set<Point> = emptySet())

    /** What is chosen in the sort dialog. Two equal looks, as it fades in, or one that shows what is [wanted] */
    private fun sorting(switches: List<Point>, wanted: Sorting? = null): Sorting {
        var before: Sorting? = null
        repeat(LOOKS) {
            val picture = shot()
            if (!picture.shows(SortDialog)) {
                screen.wait(LOOK_WAIT)
                return@repeat
            }
            val keys = SORT_KEYS.filter { key ->
                val x = picture.stage.x(key)
                picture.whiteness(x - 100..x - 71, key.y - 15..key.y + 14) > 170
            }
            val on = switches.filter { switch ->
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
    private fun sort(title: MenuMark, wanted: Sorting): Sorting {
        val switches = if (title == TitleOrigins) ORIGIN_SWITCHES else ENHANCE_SWITCHES
        waitFor(title)
        tap(SORT)
        val before = sorting(switches)
        for (switch in (before.switches - wanted.switches) + (wanted.switches - before.switches)) tap(switch)
        if (before.key != wanted.key) tap(wanted.key)
        if (sorting(switches, wanted) != wanted) throw ScreenLostException("The list cannot be sorted")
        tap(SORT_OK)
        waitFor(title)
        // The list behind it is put in order
        screen.wait(1.seconds)

        return before
    }

    /** Lets the list begin with the highest level or the newest card. @return whether it began with the others */
    private fun direct(first: MenuMark): Boolean {
        for (isTurned in listOf(false, true)) {
            if (appears(listOf(first), if (isTurned) LOOKS else 4) != null) return isTurned
            if (!isTurned) tap(DIRECTION)
        }

        throw ScreenLostException("The direction of the list is not clear")
    }

    /** Sorts the open list while [read] goes through it, and puts it back afterwards. */
    private fun <T> sorted(title: MenuMark, key: Point, first: MenuMark, read: () -> T): T {
        val before = sort(title, Sorting(key))
        val isTurned = direct(first)
        val result = read()
        if (isTurned) tap(DIRECTION)
        if (before != Sorting(key)) sort(title, before)

        return result
    }

    // -- the lists --------------------------------------------------------------------------------

    /** @param isEnough whether the pages so far are, so that the rest of the list isn't looked at */
    private fun pages(
        layout: ListLayout,
        cards: CardBook? = null,
        isEnough: (List<ListPage>) -> Boolean = { false },
    ): List<ListPage> {
        val pages = mutableListOf<ListPage>()
        ListScroller(screen, readers.lists, layout).forEachPage { firstRow, picture ->
            val tiles = if (cards ==
                null
            ) {
                readers.lists.read(picture, layout)
            } else {
                readers.lists.read(picture, layout, cards)
            }
            pages += ListPage(firstRow, tiles)

            !isEnough(pages)
        }

        return pages
    }

    /** The cards of the open list that are above level 1, or NP level 1 */
    private fun top(title: MenuMark, key: Point, layout: ListLayout) =
        sorted(title, key, if (title == TitleOrigins) HighestOriginFirst else HighestFirst) {
            collectTop(pages(layout) { it.last().tiles.any { tile -> tile.isMaterial || tile.level == 1 } }, layout)
        }

    /**
     * The servants of the open list, from the newest to those that were already there the last time. All of them if nothing is
     * known from then.
     *
     * @param enough this many cards are enough
     */
    private fun newest(known: List<Int>, enough: Int = Int.MAX_VALUE): Cards {
        fun cards(pages: List<ListPage>) = collect(pages, ListLayout.Skills, isDated = true)

        return sorted(TitleSkills, BY_DATE, NewestFirst) {
            cards(
                pages(ListLayout.Skills) { pages ->
                    cards(pages).let { it.size >= enough || newerThan(numbersOf(it), known) != null }
                },
            )
        }
    }

    // -- all of it --------------------------------------------------------------------------------

    /**
     * The servants that came since the last time, and all that are above level 1. The lists begin with them, so most of each
     * list isn't looked at.
     */
    fun changes(): Account {
        toMenu(TitleEnhance, ENHANCE)
        openEntry(EntrySkills)
        openServants(TitleSkills, ListLayout.Skills)
        say("1/4 레벨과 스킬")
        val bySkill = top(TitleSkills, BY_LEVEL, ListLayout.Skills)
        check(bySkill)
        say("2/4 새로 생긴 서번트")
        val newest = newest(saved.newest)
        toMenu(TitleEnhance, ENHANCE)
        openEntry(EntryAppends)
        openServants(TitleAppends, ListLayout.Appends)
        say("3/4 어펜드 스킬")
        val byAppend = top(TitleAppends, BY_LEVEL, ListLayout.Appends)
        toOrigins()
        openTab(SERVANT_TAB)
        say("4/4 보구 단계")
        val byNp = top(TitleOrigins, BY_NP, ListLayout.Origins)

        return saved.with(ServantChanges(newest, bySkill, byAppend, byNp))
    }

    /** All servants */
    fun servants(): Account {
        toOrigins()
        openTab(SERVANT_TAB)
        val byLevel = originsSorted(BY_LEVEL, SortedByLevel) {
            say("1/4 레벨과 강화 재료")
            collect(pages(ListLayout.Origins), ListLayout.Origins)
        }
        check(byLevel)
        val byNp = originsSorted(BY_NP, SortedByNp) {
            say("2/4 보구 단계")
            val pages =
                pages(ListLayout.Origins) { it.last().tiles.all { tile -> tile.isMaterial || tile.card == null } }
            collect(pages, ListLayout.Origins, servantsOnly = true)
        }

        toMenu(TitleEnhance, ENHANCE)
        openEntry(EntrySkills)
        openServants(TitleSkills, ListLayout.Skills)
        say("3/4 스킬")
        val newest = newest(emptyList(), NEWEST)
        val bySkill = collect(pages(ListLayout.Skills), ListLayout.Skills)
        toMenu(TitleEnhance, ENHANCE)
        openEntry(EntryAppends)
        openServants(TitleAppends, ListLayout.Appends)
        say("4/4 어펜드 스킬")
        val byAppend = collect(pages(ListLayout.Appends), ListLayout.Appends)
        toMenu(TitleEnhance, ENHANCE)

        return saved.with(ServantLists(byLevel, byNp, bySkill, byAppend, newest))
    }

    /** Only the list by level, for the embers. The quests for them and most summons change nothing else. */
    fun embers(): Account {
        toOrigins()
        openTab(SERVANT_TAB)
        val cards = originsSorted(BY_LEVEL, SortedByLevel) {
            say("강화 재료")
            collect(pages(ListLayout.Origins), ListLayout.Origins)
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

    private fun check(cards: Cards) {
        if (isOtherAccount(saved, cards)) throw OtherAccountException()
    }

    /** All Craft Essences, in whatever order the list is */
    fun craftEssences(): Account {
        toOrigins()
        openTab(CE_TAB)
        say("개념예장")

        return saved.withCraftEssences(collect(pages(ListLayout.Origins, readers.craftEssences), ListLayout.Origins))
    }

    /** QP and the items of My Room */
    fun items(): Account {
        toMenu(TitleEnhance, ENHANCE)
        openEntry(EntrySkills)
        waitFor(TitleSkills)
        say("QP")
        val qp = qp()
        toMenu(TitleMyRoom, MY_ROOM)
        openEntry(EntryItems, TitleMyRoom)
        waitFor(TitleItems)
        say("소지 아이템")
        val items = ItemScroller(screen, readers.items).items()
        toMenu(TitleMyRoom, MY_ROOM)

        return saved.copy(qp = qp, items = items.map { OwnedItem(it.key, it.count) })
    }

    /** Two equal looks, because the screen may still be fading in */
    protected fun qp() = steady { readers.items.qp(it) } ?: throw ScanException("QP cannot be read")

    private companion object {
        val MY_ROOM = Point(1713, 895)

        val SPIRIT_ORIGINS = Point(1430, 705, Side.Right)
        val SERVANT_TAB = Point(148, 193, Side.Left)
        val CE_TAB = Point(430, 193, Side.Left)
        val CHOOSE_SERVANT = Point(295, 600)

        val SORT = Point(1687, 194, Side.Right)
        val DIRECTION = Point(1869, 200, Side.Right)

        // The dialog of the sort button
        val SORT_OK = Point(1280, 952)
        val SORT_KEYS = listOf(286, 428, 574).flatMap { y -> listOf(480, 798, 1116, 1434).map { x -> Point(x, y) } }
        val BY_LEVEL = Point(480, 286)
        val BY_NP = Point(1116, 286)
        val BY_DATE = Point(1116, 574)

        // Smart sorting (only in the Enhance menu) and select sorting put some cards first
        val ENHANCE_SWITCHES = listOf(Point(866, 706), Point(1530, 706))
        val ORIGIN_SWITCHES = listOf(Point(1200, 706))
    }
}

/** Goes through the list of items. */
internal class ItemScroller(private val screen: MenuScreen, private val reader: ItemListReader) {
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
        repeat(SETTLE_LOOKS) {
            val picture = screen.look()
            val cards = reader.cards(picture)
            if (cards.isNotEmpty() && cards == before) {
                val shift = picture.stage.shift(Side.Middle)
                val bar = picture.barHandle(
                    BAR_X.first + shift..BAR_X.last + shift,
                    ItemListReader.VIEW.first - 6..ItemListReader.VIEW.last + 5,
                )

                return Look(picture, cards, bar)
            }
            before = cards
            screen.wait(SETTLE_WAIT)
        }

        throw ScanException("The list of items is not there, or it does not stand still")
    }

    private fun swipe(isDown: Boolean, by: Int = SWIPE_FROM - SWIPE_TO) {
        val x = SWIPE_X + screen.stage.shift(Side.Middle)
        if (isDown) screen.swipe(x, SWIPE_FROM, SWIPE_FROM - by) else screen.swipe(x, SWIPE_FROM - by, SWIPE_FROM)
    }

    /**
     * Pushes the list up a little and moves it down again. If it comes back to the same place, that is its end, wherever this
     * phone shows the scroll bar.
     *
     * @return the list afterwards, and whether this is the end
     */
    private fun checkEnd(bottom: Look): Pair<Look, Boolean> {
        swipe(isDown = false, by = PUSH_UP)
        var look = lookAfter(bottom)
        val takesSwipes = !look.isSame(bottom)
        if (!takesSwipes) {
            dragBar(bottom.bar ?: return look to false, -barWay(bottom.bar))
            look = lookAfter(bottom)
            if (look.isSame(bottom)) return look to false
        }
        repeat(2) {
            val bar = look.bar
            if (takesSwipes || bar == null) swipe(isDown = true) else dragBar(bar, 2 * barWay(bar))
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
        if (ignored < BAR_AFTER || look.bar == null) return swipe(isDown)

        dragBar(look.bar, if (isDown) barWay(look.bar) else -barWay(look.bar))
    }

    private fun toTop(): Look {
        var look = look()
        var ignored = 0
        repeat(MAX_PAGES) {
            val bar = look.bar
            if (bar == null || bar.first <= BAR_Y.first + BAR_SLACK) return look
            if (ignored < BAR_AFTER) swipe(isDown = false) else dragBar(bar, BAR_Y.first - bar.first - 10)
            val next = lookAfter(look)
            ignored = if (next.isSame(look)) ignored + 1 else 0
            look = next
        }

        throw ScanException("The top of the list of items was not reached")
    }

    fun items(): List<ItemCard> {
        var look = toTop()
        var items = reader.read(look.picture)
        var ignored = 0
        var skips = 0
        var hasMoved = false
        var isTooFar = false
        repeat(MAX_PAGES) {
            val bar = look.bar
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
                join(items, reader.read(look.picture))?.let { items = it }
                return@repeat
            }
            ignored = 0
            hasMoved = true
            look = next
            val longer = join(items, reader.read(look.picture))
            isTooFar = longer == null
            if (longer == null && ++skips > MAX_SKIPS) throw ScanException("Some items were skipped while scrolling")
            items = longer ?: items
        }

        throw ScanException("The list of items has no end")
    }

    private companion object {
        const val SETTLE_LOOKS = 12
        val SETTLE_WAIT = 250.milliseconds

        // Less than two rows, because only three are always complete
        const val SWIPE_X = 1700
        const val SWIPE_FROM = 900
        const val SWIPE_TO = 500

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
