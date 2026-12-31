package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.CE_MAX_LEVELS
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.ListScroller
import io.github.fate_grand_automata.scripts.fgagent.account.MapScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CancelChanges
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.ConfirmCancel
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseServant
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleParty
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.Side
import io.github.fate_grand_automata.scripts.fgagent.account.Tile
import io.github.fate_grand_automata.scripts.hud.round
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/** Why the party can't be put into the game. Nothing was changed there. */
enum class PartyProblem {
    /** Nobody has asked for a party. */
    NoParty,

    /** It isn't clear which place the support has. */
    NoSupportPlace,

    /** The account has too few servants for the front line. */
    TooFewServants,
    TooExpensive,

    /** A servant or Craft Essence that should be there isn't in the list. */
    NotInList,
}

/** @param number of the servant or Craft Essence that it is about */
class PartyException(val problem: PartyProblem, val number: Int? = null) : Exception("$problem ${number ?: ""}".trim())

/**
 * Puts servants and Craft Essences into a party of the game, on the party screen of the menu or on the one before a battle.
 *
 * After the first change that screen shows Cancel and OK, and the party is only saved with OK. Until then everything can be
 * taken back, and it is if anything looks different from what was expected. OK is only ever tapped while Cancel is there:
 * before a battle, the button that starts it is in the same place.
 *
 * @param say how far it is
 */
class PartyWalk(
    private val map: MapScreen,
    private val readers: PartyReaders,
    private val costs: PartyCosts,
    private val say: (String) -> Unit,
) : MenuWalk(map, readers.menus) {
    /** The party screen before a battle has no title that is known. */
    override fun isKnown(picture: MenuPicture) = super.isKnown(picture) || picture.shows(CancelChanges) ||
        picture.shows(ConfirmCancel) || readers.beforeBattle?.isShown(picture) == true

    /** Whether the party screen that was seen last is the one before a battle */
    private var isBeforeBattle = false

    /** Opens the party screen of the menu from any screen that is known here, and replaces a party there. See [putHere]. */
    fun put(party: Int, membersFor: (limit: Int) -> List<PartyMember>): PartyCost {
        requireParty(party)
        toMenu(TitleFormation, FORMATION)
        tap(PARTY)

        return putHere(party, membersFor = membersFor)
    }

    /**
     * Replaces the servants of a party on the party screen that is open. The support comes to the front line, see
     * [bringSupportToFront], and the others fill the places around it. Those who are there already stay where they are.
     *
     * @param party from 1
     * @param known the party that was put in last, see [staying]
     * @param membersFor chooses them once it is known how much a party may cost
     * @throws PartyException if nothing was changed for a reason that the user can do something about
     */
    fun putHere(
        party: Int,
        known: List<PartyMember> = emptyList(),
        membersFor: (limit: Int) -> List<PartyMember>,
    ): PartyCost {
        requireParty(party)
        show(party)
        bringSupportToFront(party)
        val before = unchanged()
        val support = support(before) ?: throw PartyException(PartyProblem.NoSupportPlace)
        val free = PLACES - support
        val taken = free.filterNot { before.has(MenuWord.Select, it) }
        val now = lookAtCost(free.firstOrNull { it !in taken } ?: free[0])

        val members = membersFor(now.limit)
        val servants = members.distinctBy { it.servant }
        require(members.size <= free.size && servants.size == members.size) { "This is no party: $members" }
        if (members.size < FRONT - (if (support < FRONT) 1 else 0)) throw PartyException(PartyProblem.TooFewServants)
        if (costs.of(members) > now.limit) throw PartyException(PartyProblem.TooExpensive)

        val there = if (taken.isEmpty()) There() else whoIsThere(members, support, known, now.used)
        val stay = there.stay
        if (stay.isNotEmpty()) say("그대로 둘 서번트 ${stay.size}명, 바꿀 서번트 ${members.size - stay.size}명")
        var cost = orTakeBack(party) { replace(members, support, taken, there) }
        if (cost.isFailure && there.isKnown) {
            say("파티를 처음부터 다시 넣음: ${cost.exceptionOrNull()?.message}")
            cost = orTakeBack(party) { replace(members, support, taken, There()) }
        }

        return cost.getOrThrow().also { save(party) }
    }

    /**
     * The party model counts on the friend from the first turn on. If the support waits in the reserve of the [party] that is shown,
     * it changes places with the last one of the front line. If that doesn't work, it stays where it is.
     */
    fun bringSupportToFront(party: Int) {
        val support = support(unchanged()) ?: return
        if (support < FRONT) return
        say("프렌드를 ${support + 1}번 자리에서 전열로 옮기는 중")
        orTakeBack(party) {
            tapFound(
                seen("The button for the order of the party") { picture ->
                    menus.find(picture, MenuWord.ChangeOrder, OK_ROWS, 0..picture.stage.width / 2)
                },
            )
            waitFor(CancelChanges)
            move(support, FRONT - 1)
            save(party)
        }.onFailure { say("프렌드가 ${support + 1}번 자리에 남음: ${it.message}") }
    }

    /** On the screen for the order. Two cards change their places when one is dragged onto the other. */
    private fun move(from: Int, to: Int) {
        repeat(DRAGS) {
            val y = seen("Place ${to + 1}") { menus.findPlace(it, to) }.y
            fun x(place: Int) = screen.stage.x(Point(PLACE_X[place], 0))
            map.drag(x(from), y, x(to), y)
            repeat(DRAG_LOOKS) {
                screen.wait(LOOK_WAIT)
                if (support(shot()) == to) return
            }
        }

        throw ScreenLostException("The support does not go to place ${to + 1}")
    }

    /** If anything looks different from what was expected, all changes are cancelled. */
    private fun <T> orTakeBack(party: Int, step: () -> T): Result<T> {
        val problem = try {
            return Result.success(step())
        } catch (e: ScreenLostException) {
            e
        } catch (e: PartyException) {
            e
        }
        takeBack(party)

        return Result.failure(problem)
    }

    /**
     * The own servants of the party that is shown, by place. Empty if they are not known.
     *
     * @param stay those who are also in the new party
     * @param others those who are not, or who have to go to another place
     */
    private class There(val stay: Map<Int, PartyMember> = emptyMap(), val others: Map<Int, ShownMember> = emptyMap()) {
        val isKnown get() = stay.isNotEmpty() || others.isNotEmpty()
    }

    /** Nobody if the game shows another cost than that of the servants and Craft Essences that were recognised. */
    private fun whoIsThere(members: List<PartyMember>, support: Int, known: List<PartyMember>, cost: Int): There {
        val read = readers.shown ?: return There()
        repeat(SHOWN_LOOKS) { look ->
            // The pictures of the servants may still be loading
            if (look > 0) screen.wait(1.seconds)
            // The cost tells whether those who aren't recognised are the ones from before
            val shown = read(unchanged()).wearing(known, support, readers.readable()).filledFrom(known, support)
            val own = (shown - support).mapNotNull { (place, who) -> who?.let { place to it } }.toMap()
            if (own.size == (shown - support).size && own.values.sumOf(::costOf) == cost) {
                val stay = members.staying(shown, support, known)
                return There(stay, own - stay.keys)
            }
        }

        return There()
    }

    private fun costOf(who: ShownMember) = costs.of(who.servant, who.craftEssence)

    /**
     * Takes out who doesn't stay, and puts in who is missing. Somebody new can go right to the place of another one, which saves
     * half of the way. Not if the old one is needed elsewhere, or has a Craft Essence: that would stay in the place.
     *
     * @param taken the places where somebody is
     */
    private fun replace(members: List<PartyMember>, support: Int, taken: List<Int>, there: There): PartyCost {
        val stay = there.stay
        val front = if (support < FRONT) FRONT - 1 else FRONT
        val (freeFront, freeReserve) = (PLACES - support - stay.keys).partition { it < FRONT }
        val new = freeFront.zip(members.take(front) - stay.values.toSet()) +
            freeReserve.zip(members.drop(front) - stay.values.toSet())
        val servants = members.map { it.servant }
        val left = there.others.filter { (place, who) ->
            who.craftEssence == null && who.servant !in servants && new.any { it.first == place }
        }.toMutableMap()
        val inside = stay.values.toMutableList()

        takeOut(taken - stay.keys - left.keys)
        // Whoever makes the party cheaper goes first. So it never costs more on the way than before or after, which the game would
        // allow until OK, but show in red.
        val order = new.sortedBy { (place, member) -> costs.of(listOf(member)) - (left[place]?.let(::costOf) ?: 0) }
        order.forEachIndexed { i, (place, member) ->
            say("편성 ${i + 1}/${new.size}")
            open(place, ListLayout.PartyServants)
            checkCost(costs.of(inside) + left.values.sumOf(::costOf))
            put(place, member)
            left -= place
            inside += member
        }
        // The list shows the cost of all of them
        open((stay.keys + new.map { it.first }).max(), ListLayout.PartyServants)

        return checkCost(costs.of(members)).also { tap(CLOSE) }
    }

    private fun takeOut(places: List<Int>) = places.forEachIndexed { i, place ->
        say("비우기 ${i + 1}/${places.size}")
        takeOut(place)
    }

    // -- the party screen -------------------------------------------------------------------------

    private fun MenuPicture.has(word: MenuWord, place: Int) = menus.isInPlace(this, word, place)

    private fun requireParty(party: Int) = require(party in 1..PARTIES) { "There is no party $party" }

    private fun MenuPicture.isUnchanged(): Boolean {
        val isMenu = shows(TitleParty)
        val isShown = (isMenu || readers.beforeBattle?.isShown(this) == true) && !shows(CancelChanges)
        if (isShown) isBeforeBattle = !isMenu

        return isShown
    }

    /** In the menu, its place says so. Before a battle, somebody is there already. */
    private fun support(party: MenuPicture) = if (isBeforeBattle) {
        readers.beforeBattle?.support(party)
    } else {
        PLACES.singleOrNull { party.has(MenuWord.Support, it) }
    }

    /** Which party is shown on the party screen, `null` if that isn't clear */
    fun number() = unchanged().partyNumber()

    /** The party screen without any changes */
    private fun unchanged(): MenuPicture {
        repeat(LOOKS) {
            shot().let { if (it.isUnchanged()) return it }
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("This is not the party screen, or it has changes that are not saved")
    }

    /**
     * The party screen after a change. It comes back from a list a moment after the tap.
     *
     * @return whether it differs from what is saved
     */
    private fun afterChange(): Pair<MenuPicture, Boolean> {
        var same = 0
        repeat(LOOKS) {
            val picture = shot()
            if (picture.shows(CancelChanges)) {
                screen.wait(500.milliseconds)
                return shot() to true
            }
            // It may be the party that was there before
            same = if (picture.isUnchanged()) same + 1 else 0
            if (same == 4) return picture to false
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The party screen did not come back")
    }

    /** Switches to a saved party on the party screen. */
    fun show(party: Int) {
        repeat(3) { tries ->
            val dot = unchanged().partyDot()
            if (dot?.party == party) return
            if (tries < 2) {
                dot?.let { tapFound(it.of(party)) }
                screen.wait(1.5.seconds)
            }
        }

        throw ScreenLostException("Party $party does not open")
    }

    /** Nothing happens without changes. @param party the one that is shown */
    fun save(party: Int) {
        // Without Cancel, it is the party that was there before
        if (!afterChange().second) return
        tapFound(
            seen("OK") { picture ->
                menus.find(picture, MenuWord.PartyOk, OK_ROWS).takeIf { picture.shows(CancelChanges) }
            },
        )
        repeat(LOOKS) {
            val picture = shot()
            if (picture.isUnchanged() && picture.partyNumber() == party) return
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The party was not saved: the game shows something else after OK")
    }

    /** Cancels all changes, from any screen of the way. */
    private fun takeBack(party: Int) {
        repeat(MAX_WAY) {
            val picture = shot()
            when {
                picture.shows(ConfirmCancel) -> tap(CONFIRM_CANCEL)
                picture.shows(CancelChanges) -> menus.find(picture, CancelChanges)?.let(::tapFound)
                picture.shows(TitleChooseServant) || picture.shows(TitleChooseCraftEssence) -> tap(CLOSE)
                picture.isUnchanged() && picture.partyNumber() == party -> return
            }
            screen.wait(1.seconds)
        }

        throw ScreenLostException("The changes of the party were not taken back, but nothing is saved yet")
    }

    // -- one place --------------------------------------------------------------------------------

    /** The list for a place, with six cards in a row */
    private fun open(place: Int, layout: ListLayout) {
        val card = seen("Place ${place + 1}") { menus.findPlace(it, place) }
        tapFound(if (layout == ListLayout.PartyServants) card else card.copy(y = card.y + TO_CRAFT_ESSENCE))
        waitFor(if (layout == ListLayout.PartyServants) TitleChooseServant else TitleChooseCraftEssence)
        repeat(GRID_SIZES + 1) {
            val (isRight, button) = seen("The button for the size of the cards") { picture ->
                menus.findGrid(picture)?.let { menus.isAt(picture, MenuWord.SixInRow, it.x, it.y) to it }
            }
            if (isRight) return
            tapFound(button)
        }

        throw ScreenLostException("The list does not show six cards in a row")
    }

    private fun cost(): PartyCost {
        repeat(LOOKS) {
            readers.cost(shot())?.let { return it }
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The cost of the party cannot be read")
    }

    /** What the party costs, and how much it may. Opens the list for a place, and closes it. */
    private fun lookAtCost(place: Int): PartyCost {
        open(place, ListLayout.PartyServants)
        val cost = cost()
        tap(CLOSE)
        unchanged()

        return cost
    }

    /** It also tells whether the Craft Essences are in. */
    private fun checkCost(expected: Int): PartyCost {
        val cost = cost()
        if (cost.used !=
            expected
        ) {
            throw ScreenLostException("The game shows a cost of ${cost.used} instead of $expected")
        }

        return cost
    }

    private fun Tile.tap(layout: ListLayout) = screen.tap(
        ((x + TILE_WIDTH / 2.0) * layout.zoom).round(),
        ((y + TILE_HEIGHT / 2.0) * layout.zoom).round(),
    )

    /** Whether a Craft Essence has all limit breaks */
    private fun Tile.isFull() = card != null && maxLevel == CE_MAX_LEVELS[card.rarity]?.last()

    /** Taps a card of the open list. Those that are in the party already are not taken again. */
    private fun choose(layout: ListLayout, number: Int, isRight: (Tile) -> Boolean) {
        fun tapIn(picture: MenuPicture): Boolean {
            val tile = readers.cards(picture, layout)
                .firstOrNull { it.card?.number == number && !it.isInParty && !it.isMaterial && isRight(it) }
            tile?.tap(layout)

            return tile != null
        }
        val list = ListScroller(screen, readers.lists, layout, ::uncover)
        // It opens where it was the last time. The way to the top takes seconds, and it may not be needed
        var isFound = tapIn(list.standing())
        if (!isFound) {
            list.forEachPage { _, picture ->
                isFound = tapIn(picture)

                !isFound
            }
        }
        if (!isFound) throw PartyException(PartyProblem.NotInList, number)
        screen.wait(AFTER_TAP)
    }

    /** The list of servants for [place] is open already. */
    private fun put(place: Int, member: PartyMember) {
        choose(ListLayout.PartyServants, member.servant) { it.level == member.level }
        if (afterChange().first.has(
                MenuWord.Select,
                place,
            )
        ) {
            throw ScreenLostException("Place ${place + 1} is still empty")
        }
        val craftEssence = member.craftEssence ?: return
        open(place, ListLayout.PartyCraftEssences)
        choose(ListLayout.PartyCraftEssences, craftEssence) { it.isFull() == member.isFull }
        waitFor(TitleChooseCraftEssence)
        tap(CHOOSE_CRAFT_ESSENCE)
        afterChange()
    }

    /** Takes the servant out of a place, with its Craft Essence. */
    private fun takeOut(place: Int) {
        open(place, ListLayout.PartyServants)
        var button = takeOutButton()
        // It is where the list was the last time
        if (button == null) {
            ListScroller(screen, readers.lists, ListLayout.PartyServants, ::uncover).forEachPage { _, _ ->
                button = takeOutButton()

                button == null
            }
        }
        val (x, y) = button ?: throw ScreenLostException("The servant of place ${place + 1} is not in the list")
        screen.tap(x, y - TAKE_OUT_Y)
        screen.wait(AFTER_TAP)
        if (!afterChange().first.has(
                MenuWord.Select,
                place,
            )
        ) {
            throw ScreenLostException("Place ${place + 1} does not get empty")
        }
    }

    /** Where it stands still */
    private fun takeOutButton(): Point? {
        var before: Point? = null
        repeat(4) {
            val now = menus.find(shot(), MenuWord.TakeOut, ListLayout.PartyServants.view)
            if (now != null && before.let { it != null && abs(it.x - now.x) <= 2 && abs(it.y - now.y) <= 2 }) return now
            before = now
            screen.wait(LOOK_WAIT)
        }

        return null
    }

    private companion object {
        const val SHOWN_LOOKS = 3
        const val DRAGS = 3
        const val DRAG_LOOKS = 5

        /** Entry of the Formation menu */
        val PARTY = Point(1430, 260, Side.Right)

        /** From the middle of a card down to its Craft Essence */
        const val TO_CRAFT_ESSENCE = 259
        val OK_ROWS = 900..1080
        val CONFIRM_CANCEL = Point(1256, 950)
        val CHOOSE_CRAFT_ESSENCE = Point(1700, 454)

        /** The button that takes a servant out is so far below the middle of the card. */
        const val TAKE_OUT_Y = 90
        const val TILE_WIDTH = 184
        const val TILE_HEIGHT = 201
    }
}
