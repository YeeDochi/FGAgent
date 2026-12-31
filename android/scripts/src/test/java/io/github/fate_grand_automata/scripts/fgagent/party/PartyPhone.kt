package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.CardListPhone
import io.github.fate_grand_automata.scripts.fgagent.account.Drawing
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.ListWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MapScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuStage
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Side
import io.github.fate_grand_automata.scripts.fgagent.account.SortDialog
import io.github.fate_grand_automata.scripts.fgagent.account.Tile
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.time.Duration

/**
 * The party screen of the menu and the way there, as far as [PartyWalk] looks at them. It fails the test if anything is
 * tapped that must not be.
 *
 * @param limit how much a party may cost
 * @param start which screen is open
 * @param support its place. In the game, every party has one of its own
 * @param grid how many cards the lists show in a row
 * @param isBattle whether this is the party screen before a battle
 * @param width of the screen. Those of 1920 and 2340 are as in the game, nobody has seen another one
 */
class PartyPhone(
    party: Map<Int, Worn> = emptyMap(),
    private val limit: Int = 75,
    start: Screen = Screen.Terminal,
    support: Int? = 2,
    private var grid: Int = 8,
    private val costs: PartyCosts,
    private val isBattle: Boolean = false,
    width: Int = Drawing.WIDTH,
) : MapScreen {
    enum class Screen { Terminal, Menu, Formation, Party, Order, Cancel, Servants, CraftEssences }

    /** @param servant and [craftEssence] their places in the lists */
    data class Worn(val servant: Int, val craftEssence: Int? = null)

    private class Card(val number: Int, val level: Int, val maxLevel: Int)

    override val stage = MenuStage(width)

    /** The middle of what goes neither with the upper nor with the lower end, from the left end of the screen */
    private class Places(val ok: Point, val cancel: Point, val grid: Point, val dots: Int, val up: Int, val off: Int)

    private val at = when (width) {
        Drawing.WIDTH -> Places(
            Point(1753, if (isBattle) 1050 else 1006),
            Point(207, 1048),
            Point(48, 1008),
            dots = 74,
            up = 0,
            off = 0,
        )

        2340 -> Places(Point(2087, 961), Point(334, 1003), Point(185, 946), dots = 70, up = 37, off = 7)

        else -> Places(Point(2140, 950), Point(334, 990), Point(190, 930), dots = 68, up = 44, off = 14)
    }

    /** What is saved, by the number of the party. The first one is what the player uses. */
    val parties = MutableList(PARTIES) { emptyMap<Int, Worn>() }.also {
        it[0] = mapOf(0 to Worn(0), 1 to Worn(1), 3 to Worn(2))
        it[PARTIES - 1] = party
    }
    var support = support
        private set

    /** Where the support was before the order was changed */
    private var savedSupport = support

    /** How many drags do nothing */
    var deadDrags = 0
    private var shown = 0
    private var changed: Map<Int, Worn>? = null
    private var place = 0
    private var picked: Int? = null
    private var list: CardListPhone? = null
    var screen = start
        private set
    var saved = 0
        private set
    var taps = 0
        private set

    /** From this tap on nothing happens any more */
    var dead = Int.MAX_VALUE

    /** Whether the news cover the screen, as they do once a day on the Terminal */
    var hasNews = false

    /** What the player has chosen for both lists: their order, whether they begin with the lowest, and whether a filter hides cards */
    internal var sorting = ListWalk.Sorting(ListWalk.BY_LEVEL)
    var isUp = false
    var isFiltered = false
    private val orders = mutableMapOf<Screen, ListWalk.Sorting>()
    private val turned = mutableMapOf<Screen, Boolean>()
    private var dialog: SortDialog? = null
    private var hasFilters = false

    /** How often the settings for the order were opened */
    var sortings = 0
        private set

    /** The place of somebody whom nobody recognises */
    var stranger: Int? = null

    /** Whether nobody recognises the Craft Essences that are shown */
    var hidesCraftEssences = false

    /** Those that the reader of the party screen knows */
    var readable = emptySet<DeckCeKey>()

    /** The places that somebody was taken out of, in this order */
    val emptied = mutableListOf<Int>()

    /** What the game shows instead of the real cost */
    var wrongCost: Int? = null

    val isChanged get() = changed != null
    private val members get() = changed ?: parties[shown]
    private val cards get() = if (screen == Screen.Servants) SERVANTS else CRAFT_ESSENCES

    /** What is in a party: the servant, its level, its Craft Essence, and whether that one is full */
    fun members(party: Int = PARTIES) = parties[party - 1].toSortedMap().mapValues { (_, worn) -> worn.toMember() }

    private fun Worn.toMember(): PartyMember {
        val servant = SERVANTS[servant]
        val craftEssence = craftEssence?.let { CRAFT_ESSENCES[it] }

        return PartyMember(servant.number, servant.level, craftEssence?.number, craftEssence?.maxLevel == 100)
    }

    val readers = PartyReaders(
        AccountSamples.readers.menus,
        AccountSamples.readers.lists,
        cards = { picture, layout -> AccountSamples.readers.lists.findTiles(picture, layout).map { it.read(layout) } },
        cost = {
            val cost = costs.of(members.values.map { it.toMember() })
            check(cost <= limit) { "A cost of $cost is shown in red" }
            PartyCost(wrongCost ?: cost, limit)
        },
        beforeBattle = object : BattlePartyReader {
            override fun isShown(picture: MenuPicture) = isBattle && screen == Screen.Party && !isChanged
            override fun support(picture: MenuPicture) = this@PartyPhone.support
        },
        shown = {
            check(screen == Screen.Party && !isChanged)
            members.mapValues { (place, worn) ->
                worn.toMember().takeIf {
                    place != stranger
                }?.let { ShownMember(it.servant, it.craftEssence.takeUnless { hidesCraftEssences }) }
            } + listOfNotNull(support?.let { it to ShownMember(2) })
        },
        readable = { readable },
    )

    private fun Tile.read(layout: ListLayout): Tile {
        val list = list!!
        val (index, card) = cards.withIndex().first { (i, _) ->
            val (left, top) = list.corner(i)
            abs(left - x * layout.zoom) < 9 && abs(top - y * layout.zoom) < 9
        }
        val about = AccountSamples.catalog.run { if (screen == Screen.Servants) servants else craftEssences }

        check(isInParty == isTaken(index)) { "Card $index" }
        return copy(
            card = about.getValue(card.number),
            level = card.level.takeIf { isByLevel },
            maxLevel = card.maxLevel.takeIf { isByLevel },
        )
    }

    /** Members, and other cards of the same servants */
    private fun isTaken(card: Int) = if (screen == Screen.CraftEssences) {
        members.values.any { it.craftEssence == card }
    } else {
        members.values.any { SERVANTS[it.servant].number == SERVANTS[card].number }
    }

    // -- drawing ----------------------------------------------------------------------------------

    override fun look(): MenuPicture {
        dialog?.let { return it.look() }
        if (hasFilters) return Drawing(intArrayOf(90, 90, 90), stage).apply { paste(MenuMark.FilterDialog) }.toPicture()
        list?.let { return it.look() }
        val drawing = Drawing(intArrayOf(120, 90, 40), stage)
        when (screen) {
            Screen.Terminal -> drawing.paste(MenuMark.TitleTerminal)

            Screen.Menu -> {
                drawing.paste(MenuMark.TitleTerminal)
                drawing.paste(MenuMark.CloseMenu)
            }

            Screen.Formation -> drawing.paste(MenuMark.TitleFormation)

            else -> drawing.party()
        }
        if (hasNews) drawing.paste(MenuMark.CloseNews)

        return drawing.toPicture()
    }

    private fun Drawing.party() {
        for ((place, worn) in members) {
            paste(MenuWord.PartyCost, placed(place, 907).let { it.copy(x = it.x - 99) })
            if (worn.craftEssence == null) paste(MenuWord.NoCraftEssence, placed(place, 710))
        }
        for (place in PLACES) {
            if (place == support) {
                if (!isBattle) paste(MenuWord.Support, placed(place, 457))
            } else if (place !in members) {
                paste(MenuWord.Select, placed(place, 457))
            }
        }
        if (isChanged || screen == Screen.Order) {
            // The title and the dots are dark then
            paste(MenuMark.CancelChanges, at.cancel)
            paste(MenuWord.PartyOk, at.ok)
            if (screen == Screen.Cancel) paste(MenuMark.ConfirmCancel)
        } else {
            if (!isBattle) paste(MenuMark.TitleParty)
            paste(MenuWord.ChangeOrder, order)
            val (x, y) = dot(shown)
            fill(x - 7..x + 7, y - 7..y + 7, 0, 200, 250)
        }
    }

    /** The button for the order goes with the lower end, and with the left one */
    private val order get() = Point(stage.x(Point(333, 0, Side.Left)), 1019 - at.up)

    /** The middle of the screen has the places. @param y on a screen of 1920x1080 */
    private fun placed(place: Int, y: Int) = Point(stage.x(Point(PLACE_X[place], y)), y - at.up)

    private fun Drawing.paste(mark: MenuMark) = paste(PICTURES.getValue(mark.file), mark.at!!)
    private fun Drawing.paste(mark: MenuMark, middle: Point) = paste(mark.file, middle)
    private fun Drawing.paste(word: MenuWord, middle: Point) = paste(word.file, middle)

    /** @param middle from the left end of the screen */
    private fun Drawing.paste(file: String, middle: Point) = PICTURES.getValue(file).let {
        paste(it, middle.x - it.width / 2, middle.y - it.height / 2)
    }

    private fun open(screen: Screen) {
        this.screen = screen
        val layout = if (screen == Screen.Servants) ListLayout.PartyServants else ListLayout.PartyCraftEssences
        val count = if (isFiltered) 2 else cards.size
        val own = parties[shown].takeIf { !isChanged }?.get(place) ?: changed?.get(place)
        list = CardListPhone(
            layout,
            rows = (count + layout.columns - 1) / layout.columns,
            cards = count,
            isTaken = ::isTaken,
            width = stage.width,
            off = at.off,
            extra = { corner ->
                if (screen == Screen.Servants && own != null) {
                    val (x, y) = corner(own.servant)
                    if (y in 200..870) paste(MenuWord.TakeOut, Point(x + 92, y + 168))
                }
                paste(if (screen == Screen.Servants) MenuMark.TitleChooseServant else MenuMark.TitleChooseCraftEssence)
                paste(listOf(MenuWord.SixInRow, MenuWord.SevenInRow, MenuWord.EightInRow)[grid - 6], at.grid)
                if (isByLevel) paste(MenuMark.SortedByLevel)
                if (turned[screen] ?: !isUp) paste(MenuMark.HighestOriginFirst)
                val filter = ListWalk.FILTER
                val left = stage.x(filter)
                if (isFiltered) fill(left - 50..left + 50, filter.y - 34..filter.y + 34, 20, 120, 230)
            },
        )
    }

    private val places
        get() = if (screen == Screen.Servants) ListWalk.SERVANT_SORTING else ListWalk.CRAFT_ESSENCE_SORTING

    /** [sorting] is given as in the dialog for servants */
    private val shownOrder
        get() = orders[screen]
            ?: sorting.copy(key = if (sorting.key == ListWalk.BY_LEVEL) places.byLevel else places.keys[1])
    private val isByLevel get() = shownOrder.key == places.byLevel

    private fun close() {
        screen = Screen.Party
        list = null
    }

    // -- touching ---------------------------------------------------------------------------------

    override fun wait(duration: Duration) = Unit
    override fun swipe(x: Int, fromY: Int, toY: Int) = list!!.swipe(x, fromY, toY)

    override fun tap(x: Int, y: Int) {
        if (++taps > dead) return
        fun isOn(point: Point, dx: Int = 60, dy: Int = 30) = abs(x - point.x) < dx && abs(y - point.y) < dy
        fun isAt(point: Point) = isOn(point.copy(x = stage.x(point)))
        if (hasNews) {
            check(isAt(NEWS_X)) { "News: $x, $y" }
            hasNews = false
            return
        }
        when (screen) {
            Screen.Terminal -> if (isAt(MENU)) screen = Screen.Menu else error("Terminal: $x, $y")

            Screen.Menu -> if (isAt(FORMATION)) screen = Screen.Formation else error("Menu: $x, $y")

            Screen.Formation -> if (isAt(PARTY)) screen = Screen.Party else error("Formation: $x, $y")

            Screen.Party -> when {
                isOn(at.ok, 200, 60) -> {
                    check(isChanged) { "OK without a change, which starts the battle if there is one" }
                    parties[shown] = changed!!
                    changed = null
                    saved++
                }

                isChanged && isOn(at.cancel) -> screen = Screen.Cancel

                !isChanged && isOn(order) -> screen = Screen.Order

                !isChanged && isAt(CLOSE) -> screen = Screen.Formation

                y < 100 -> {
                    check(!isChanged)
                    shown = (0 until PARTIES).first { isOn(dot(it), 15, 15) }
                }

                else -> {
                    place = PLACES.first { abs(x - placed(it, 0).x) < 120 }
                    check(place != support && y + at.up in 300..850) { "Party: $x, $y" }
                    picked = null
                    open(if (y + at.up < 600) Screen.Servants else Screen.CraftEssences)
                }
            }

            Screen.Order -> when {
                isOn(at.ok, 200, 60) -> {
                    if (isChanged) parties[shown] = changed!!
                    if (support != savedSupport) saved++
                    savedSupport = support
                    changed = null
                    screen = Screen.Party
                }

                isOn(at.cancel) -> screen = if (support == savedSupport) Screen.Party else Screen.Cancel

                else -> error("Order: $x, $y")
            }

            Screen.Cancel -> {
                check(isAt(CONFIRM)) { "Cancel: $x, $y" }
                screen = Screen.Party
                support = savedSupport
                changed = null
            }

            Screen.Servants, Screen.CraftEssences -> when {
                dialog != null -> dialog!!.tap(x, y)?.let {
                    orders[screen] = it
                    dialog = null
                    open(screen)
                }

                hasFilters -> when {
                    isAt(ListWalk.FILTER_RESET) -> isFiltered = false

                    isAt(ListWalk.FILTER_OK) -> {
                        hasFilters = false
                        open(screen)
                    }

                    else -> error("Filter: $x, $y")
                }

                isAt(ListWalk.FILTER) -> hasFilters = true

                isAt(ListWalk.SORT) -> {
                    sortings++
                    dialog = SortDialog(stage, places).apply { open(shownOrder) }
                }

                isAt(ListWalk.DIRECTION) -> {
                    turned[screen] = !(turned[screen] ?: !isUp)
                    open(screen)
                }

                isAt(CLOSE) -> close()

                isOn(at.grid) -> {
                    grid = if (grid == 8) 6 else grid + 1
                    open(screen)
                }

                picked != null && isAt(CHOOSE) -> {
                    change(members + (place to members.getValue(place).copy(craftEssence = picked)))
                    close()
                }

                else -> {
                    check(grid == 8)
                    pick(cards.indices.first { i -> list!!.corner(i).let { x - it.x in 1..184 && y - it.y in 1..201 } })
                }
            }
        }
    }

    override fun drag(fromX: Int, fromY: Int, toX: Int, toY: Int) {
        check(screen == Screen.Order && fromY + at.up in 300..850 && toY == fromY)
        if (deadDrags-- > 0) return
        val (from, to) = listOf(fromX, toX).map { x -> PLACES.first { abs(x - placed(it, 0).x) < 120 } }
        fun swap(place: Int) = when (place) {
            from -> to
            to -> from
            else -> place
        }
        change(members.mapKeys { (place, _) -> swap(place) })
        support = support?.let(::swap)
    }

    private fun pick(card: Int) {
        if (screen == Screen.CraftEssences) {
            check(!isTaken(card))
            picked = card
            return
        }
        if (members[place]?.servant == card) {
            change(members - place)
            emptied += place
        } else {
            val from = members.entries.find { it.value.servant == card }?.key
            check(from != null || !isTaken(card)) { "Another card of servant $card is in the party" }
            // Two members change their places with their Craft Essences. That of somebody who leaves stays there for the new one
            change(
                if (from == null) {
                    members + (place to Worn(card, members[place]?.craftEssence))
                } else {
                    members - from + listOfNotNull(members[place]?.let { from to it }) +
                        (place to members.getValue(from))
                },
            )
        }
        close()
    }

    /** What is as it was needs no OK. */
    private fun change(new: Map<Int, Worn>) {
        changed = new.takeIf { it != parties[shown] }
    }

    private fun dot(party: Int) = Point(stage.width / 2 + (DOT_PITCH * (party - PARTIES / 2)).roundToInt(), at.dots)

    companion object {
        /** In the order of the lists. Two cards of No. 15, and two of the Craft Essence 34 */
        private val SERVANTS =
            listOf(Card(351, 90, 90), Card(12, 50, 50), Card(47, 15, 40), Card(15, 5, 30), Card(15, 1, 30)) +
                listOf(17, 20, 23, 26, 29, 31, 32, 35, 36, 38, 44, 48, 49, 53, 55, 56, 57, 63, 64, 1).map {
                    Card(it, 1, 30)
                }
        private val CRAFT_ESSENCES = listOf(Card(34, 20, 20), Card(34, 1, 100), Card(48, 1, 20), Card(28, 1, 20))

        private val PICTURES: Map<String, Pixels> by lazy { AccountSamples.pictures("account") }
        private val NEWS_X = Point(1726, 72, Side.Right)
        private val MENU = Point(1845, 975, Side.Right)
        private val FORMATION = Point(454, 890)
        private val PARTY = Point(1430, 260, Side.Right)
        private val CLOSE = Point(137, 63, Side.Left)
        private val CONFIRM = Point(1256, 950)
        private val CHOOSE = Point(1700, 454)
    }
}
