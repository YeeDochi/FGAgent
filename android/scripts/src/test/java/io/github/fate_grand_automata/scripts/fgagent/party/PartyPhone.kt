package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.CardListPhone
import io.github.fate_grand_automata.scripts.fgagent.account.Drawing
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuStage
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Tile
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
 * @param grid how many cards the lists show in a row
 * @param isBattle whether this is the party screen before a battle
 */
class PartyPhone(
    party: Map<Int, Worn> = emptyMap(),
    private val limit: Int = 75,
    start: Screen = Screen.Terminal,
    private val support: Int? = 2,
    private var grid: Int = 6,
    private val costs: PartyCosts,
    private val isBattle: Boolean = false,
) : MenuScreen {
    enum class Screen { Terminal, Menu, Formation, Party, Cancel, Servants, CraftEssences }

    /** @param servant and [craftEssence] their places in the lists */
    data class Worn(val servant: Int, val craftEssence: Int? = null)

    private class Card(val number: Int, val level: Int, val maxLevel: Int)

    override val stage = MenuStage(Drawing.WIDTH)

    /** What is saved, by the number of the party. The first one is what the player uses. */
    val parties = MutableList(PARTIES) { emptyMap<Int, Worn>() }.also {
        it[0] = mapOf(0 to Worn(0), 1 to Worn(1), 3 to Worn(2))
        it[PARTIES - 1] = party
    }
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

    /** The place of somebody whom nobody recognises */
    var stranger: Int? = null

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
        cost = { PartyCost(wrongCost ?: costs.of(members.values.map { it.toMember() }), limit) },
        beforeBattle = object : BattlePartyReader {
            override fun isShown(picture: MenuPicture) = isBattle && screen == Screen.Party && !isChanged
            override fun support(picture: MenuPicture) = this@PartyPhone.support
        },
        shown = {
            check(screen == Screen.Party && !isChanged)
            members.mapValues { (place, worn) ->
                worn.toMember().takeIf { place != stranger }?.let { ShownMember(it.servant, it.craftEssence) }
            } + listOfNotNull(support?.let { it to ShownMember(2) })
        },
    )

    private fun Tile.read(layout: ListLayout): Tile {
        val list = list!!
        val (index, card) = cards.withIndex().first { (i, _) ->
            val (left, top) = list.corner(i)
            abs(left - x * layout.zoom) < 9 && abs(top - y * layout.zoom) < 9
        }
        val about = AccountSamples.catalog.run { if (screen == Screen.Servants) servants else craftEssences }

        check(isInParty == isTaken(index)) { "Card $index" }
        return copy(card = about.getValue(card.number), level = card.level, maxLevel = card.maxLevel)
    }

    /** Members, and other cards of the same servants */
    private fun isTaken(card: Int) = if (screen == Screen.CraftEssences) {
        members.values.any { it.craftEssence == card }
    } else {
        members.values.any { SERVANTS[it.servant].number == SERVANTS[card].number }
    }

    // -- drawing ----------------------------------------------------------------------------------

    override fun look(): MenuPicture {
        list?.let { return it.look() }
        val drawing = Drawing(intArrayOf(120, 90, 40))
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
        for (place in PLACES) {
            if (place == support) {
                if (!isBattle) paste(MenuWord.Support, Point(PLACE_X[place], 457))
            } else if (place !in members) {
                paste(MenuWord.Select, Point(PLACE_X[place], 457))
            }
        }
        if (isChanged) {
            // The title and the dots are dark then
            paste(MenuMark.CancelChanges)
            if (screen == Screen.Cancel) paste(MenuMark.ConfirmCancel)
        } else {
            if (!isBattle) paste(MenuMark.TitleParty)
            val (x, y) = dot(shown)
            fill(x - 7..x + 7, y - 7..y + 7, 0, 200, 250)
        }
    }

    private fun Drawing.paste(mark: MenuMark) = PICTURES.getValue(mark.file).let { paste(it, mark.at!!.x, mark.at!!.y) }

    private fun Drawing.paste(word: MenuWord, middle: Point) = PICTURES.getValue(word.file).let {
        paste(it, middle.x - it.width / 2, middle.y - it.height / 2)
    }

    private fun open(screen: Screen) {
        this.screen = screen
        val layout = if (screen == Screen.Servants) ListLayout.PartyServants else ListLayout.PartyCraftEssences
        val own = parties[shown].takeIf { !isChanged }?.get(place) ?: changed?.get(place)
        list = CardListPhone(
            layout,
            rows = (cards.size + layout.columns - 1) / layout.columns,
            cards = cards.size,
            isTaken = ::isTaken,
            extra = { corner ->
                if (screen == Screen.Servants && own != null) {
                    val (x, y) = corner(own.servant)
                    if (y in 200..800) paste(MenuWord.TakeOut, Point(x + 123, y + 135 + 90))
                }
                paste(if (screen == Screen.Servants) MenuMark.TitleChooseServant else MenuMark.TitleChooseCraftEssence)
                if (grid == 6) paste(MenuWord.SixInRow, GRID)
            },
        )
    }

    private fun close() {
        screen = Screen.Party
        list = null
    }

    // -- touching ---------------------------------------------------------------------------------

    override fun wait(duration: Duration) = Unit
    override fun swipe(x: Int, fromY: Int, toY: Int) = list!!.swipe(x, fromY, toY)

    override fun tap(x: Int, y: Int) {
        if (++taps > dead) return
        fun isAt(point: Point, dx: Int = 60, dy: Int = 30) = abs(x - point.x) < dx && abs(y - point.y) < dy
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
                isAt(if (isBattle) BATTLE_OK else OK, 200, 70) -> {
                    check(isChanged) { "OK without a change, which starts the battle if there is one" }
                    parties[shown] = changed!!
                    changed = null
                    saved++
                }

                isChanged && isAt(CANCEL) -> screen = Screen.Cancel

                !isChanged && isAt(CLOSE) -> screen = Screen.Formation

                y < 100 -> {
                    check(!isChanged)
                    shown = (0 until PARTIES).first { isAt(dot(it), 15, 15) }
                }

                else -> {
                    place = PLACES.first { abs(x - PLACE_X[it]) < 120 }
                    check(place != support && y in 300..850) { "Party: $x, $y" }
                    picked = null
                    open(if (y < 600) Screen.Servants else Screen.CraftEssences)
                }
            }

            Screen.Cancel -> {
                check(isAt(CONFIRM)) { "Cancel: $x, $y" }
                screen = Screen.Party
                changed = null
            }

            Screen.Servants, Screen.CraftEssences -> when {
                isAt(CLOSE) -> close()

                isAt(GRID) -> {
                    grid = if (grid == 8) 5 else grid + 1
                    open(screen)
                }

                picked != null && isAt(CHOOSE) -> {
                    change(members + (place to members.getValue(place).copy(craftEssence = picked)))
                    close()
                }

                else -> {
                    check(grid == 6)
                    pick(cards.indices.first { i -> list!!.corner(i).let { x - it.x in 1..245 && y - it.y in 1..270 } })
                }
            }
        }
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
            check(!isTaken(card)) { "Servant $card is in the party" }
            change(members + (place to Worn(card)))
        }
        close()
    }

    /** What is as it was needs no OK. */
    private fun change(new: Map<Int, Worn>) {
        changed = new.takeIf { it != parties[shown] }
    }

    companion object {
        /** In the order of the lists. Two cards of No. 15, and two of the Craft Essence 34 */
        private val SERVANTS =
            listOf(Card(351, 90, 90), Card(12, 50, 50), Card(47, 15, 40), Card(15, 5, 30), Card(15, 1, 30)) +
                listOf(17, 20, 23, 26, 29, 31, 32, 35, 36, 38, 44, 48, 49, 53, 55, 56, 57, 63, 64, 1).map {
                    Card(it, 1, 30)
                }
        private val CRAFT_ESSENCES = listOf(Card(34, 20, 20), Card(34, 1, 100), Card(48, 1, 20), Card(28, 1, 20))

        private val PICTURES: Map<String, Pixels> by lazy { AccountSamples.pictures("account") }
        private val NEWS_X = Point(1726, 72)
        private val MENU = Point(1845, 975)
        private val FORMATION = Point(454, 890)
        private val PARTY = Point(1430, 260)
        private val CLOSE = Point(137, 63)
        private val OK = Point(1750, 1004)
        private val BATTLE_OK = Point(1750, 1048)
        private val CANCEL = Point(206, 1048)
        private val CONFIRM = Point(1256, 950)
        private val CHOOSE = Point(1700, 454)
        private val GRID = Point(48, 1008)

        private fun dot(party: Int) = Point(960 + (DOT_PITCH * (party - PARTIES / 2)).roundToInt(), 74)
    }
}
