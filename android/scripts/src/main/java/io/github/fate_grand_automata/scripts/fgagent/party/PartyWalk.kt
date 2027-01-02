package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.CE_MAX_LEVELS
import io.github.fate_grand_automata.scripts.fgagent.account.ListLayout
import io.github.fate_grand_automata.scripts.fgagent.account.ListScroller
import io.github.fate_grand_automata.scripts.fgagent.account.ListWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MapScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CancelChanges
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.ConfirmCancel
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.HighestOriginFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleChooseServant
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleParty
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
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

/**
 * @param number of the servant or Craft Essence that it is about
 * @param isCraftEssence which of both
 */
class PartyException(val problem: PartyProblem, val number: Int? = null, val isCraftEssence: Boolean = false) :
    Exception("$problem ${if (isCraftEssence) "CE " else ""}${number ?: ""}".trim())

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
) : ListWalk(map, readers.menus) {
    /** The party screen before a battle has no title that is known. */
    override fun isKnown(picture: MenuPicture) = super.isKnown(picture) || picture.shows(CancelChanges) ||
        picture.shows(ConfirmCancel) || readers.beforeBattle?.isShown(picture) == true

    /** Whether the party screen that was seen last is the one before a battle */
    private var isBeforeBattle = false

    /** The lists that were arranged since the party screen was opened. The player may have changed them before. */
    private val arranged = mutableSetOf<ListLayout>()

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
     * @param mixed see [mixedCraftEssences]
     * @param membersFor chooses them once it is known how much a party may cost
     * @throws PartyException if nothing was changed for a reason that the user can do something about
     */
    fun putHere(
        party: Int,
        known: List<PartyMember> = emptyList(),
        mixed: Set<Int> = emptySet(),
        membersFor: (limit: Int) -> List<PartyMember>,
    ): PartyCost {
        requireParty(party)
        arranged.clear()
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

        val there = if (taken.isEmpty()) There() else whoIsThere(members, support, known, now, mixed)
        val stay = there.stay
        if (stay.isNotEmpty()) say("그대로 둘 서번트 ${stay.size}명, 바꿀 서번트 ${members.size - stay.size}명")
        var cost = orTakeBack(party) { replace(members, support, taken, there, known, now.limit, mixed) }
        if (cost.isFailure && there.isKnown) {
            say("파티를 처음부터 다시 넣음: ${cost.exceptionOrNull()?.message}")
            cost = orTakeBack(party) { replace(members, support, taken, There(), known, now.limit, mixed) }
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
     * @param isCertain whether they cost what the game shows. If not, [others] may wear Craft Essences that aren't recognised
     * @param bare the places of those who surely wear none
     */
    private class There(
        val stay: Map<Int, PartyMember> = emptyMap(),
        val others: Map<Int, ShownMember> = emptyMap(),
        val isCertain: Boolean = true,
        val bare: Set<Int> = emptySet(),
    ) {
        val isKnown get() = stay.isNotEmpty() || others.isNotEmpty()
    }

    /** Nobody stays if the game shows another cost than that of the servants and Craft Essences that were recognised. */
    private fun whoIsThere(
        members: List<PartyMember>,
        support: Int,
        known: List<PartyMember>,
        cost: PartyCost,
        mixed: Set<Int>,
    ): There {
        val read = readers.shown ?: return There()
        var others = emptyMap<Int, ShownMember>()
        var bare = emptySet<Int>()
        repeat(SHOWN_LOOKS) { look ->
            // The pictures of the servants may still be loading
            if (look > 0) screen.wait(1.seconds)
            val picture = unchanged()
            bare = PLACES.filter { picture.has(MenuWord.NoCraftEssence, it) }.toSet()
            fun ShownParty.withoutBare() =
                mapValues { (place, who) -> if (place in bare) who?.copy(craftEssence = null) else who } - support
            val seen = read(picture)
            // The cost tells whether those who aren't recognised are the ones from before
            val shown = seen.wearing(known, support, readers.readable(), isAnywhere = true)
                .filledFrom(known, support)
                .withoutBare()
            val own = shown.mapNotNull { (place, who) -> who?.let { place to it } }.toMap()
            if (own.size == shown.size && own.values.sumOf(::costOf) == cost.used) {
                val stay = members.staying(shown, support, known, mixed)
                return There(stay, own - stay.keys)
            }
            // Only what is on the screen counts then
            others = seen.withoutBare().mapNotNull { (place, who) -> who?.let { place to it } }.toMap()
        }

        return There(others = others, isCertain = false, bare = bare)
    }

    private fun costOf(who: ShownMember) = costs.of(who.servant, who.craftEssence)

    /**
     * Puts in who is missing. Somebody new goes right to the place of another one, and members of the party change their places. Only
     * those with whom that isn't possible are taken out before, see [Replacing].
     *
     * @param taken the places where somebody is
     */
    private fun replace(
        members: List<PartyMember>,
        support: Int,
        taken: List<Int>,
        there: There,
        known: List<PartyMember>,
        limit: Int,
        mixed: Set<Int>,
    ): PartyCost {
        val stay = there.stay
        val plan = Replacing(
            members,
            support,
            stay,
            there.others,
            known,
            there.isCertain,
            there.bare,
            readers.readable(),
            costs,
            mixed,
        )

        // Also those whom nobody recognised
        takeOut(taken - stay.keys - (there.others.keys - plan.emptied))
        plan.steps.forEachIndexed { i, step ->
            val (place, member) = step.place to step.member
            say("편성 ${i + 1}/${plan.steps.size}")
            // The same servant only gets another Craft Essence
            if (!step.isThere) {
                open(place, ListLayout.PartyServants)
                val expected = costs.of(stay.values.toList()) + step.costBefore
                // The game shows too much in red, which the reader doesn't know, and allows it until OK
                if (there.isCertain && expected <= limit) checkCost(expected)
                choose(ListLayout.PartyServants, member.servant, member.level, step.isMoving) {
                    it.level == member.level
                }
                if (afterChange().first.has(MenuWord.Select, place)) {
                    throw ScreenLostException("Place ${place + 1} is still empty")
                }
            }
            if (!step.isWearing) wear(place, member)
        }
        // The list shows the cost of all of them
        open((stay.keys + plan.steps.map { it.place }).max(), ListLayout.PartyServants)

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

    /** The list for a place, with eight cards in a row and always in the same order */
    private fun open(place: Int, layout: ListLayout) {
        val card = seen("Place ${place + 1}") { menus.findPlace(it, place) }
        tapFound(if (layout == ListLayout.PartyServants) card else card.copy(y = card.y + TO_CRAFT_ESSENCE))
        waitFor(if (layout == ListLayout.PartyServants) TitleChooseServant else TitleChooseCraftEssence)
        repeat(GRID_SIZES + 1) {
            val (isRight, button) = seen("The button for the size of the cards") { picture ->
                menus.findGrid(picture)?.let { menus.isAt(picture, MenuWord.EightInRow, it.x, it.y) to it }
            }
            if (isRight) {
                if (layout !in arranged) arrange(layout)
                arranged += layout
                return
            }
            tapFound(button)
        }

        throw ScreenLostException("The list does not show eight cards in a row")
    }

    private fun arrange(layout: ListLayout) = if (layout == ListLayout.PartyServants) {
        arrange(TitleChooseServant, SERVANT_SORTING, HighestOriginFirst)
    } else {
        arrange(TitleChooseCraftEssence, CRAFT_ESSENCE_SORTING, HighestOriginFirst)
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

    private fun Tile.light(picture: MenuPicture, layout: ListLayout): Double {
        fun part(from: Int, length: Int) = (from * layout.zoom).round()..((from + length) * layout.zoom).round()

        return picture.color(part(x, TILE_WIDTH), part(y, TILE_HEIGHT)).average()
    }

    /** Whether a Craft Essence has all limit breaks */
    private fun Tile.isFull() = card != null && maxLevel == CE_MAX_LEVELS[card.rarity]?.last()

    /**
     * Taps a card of the open list.
     *
     * @param level that it has, if that is known. The list goes down from the highest one, so it needn't be looked at to its end
     * @param isMember whether it is one that is in the party already
     */
    private fun choose(
        layout: ListLayout,
        number: Int,
        level: Int? = null,
        isMember: Boolean = false,
        isRight: (Tile) -> Boolean,
    ) {
        var isBelow = false
        fun tapIn(picture: MenuPicture): Boolean {
            val cards = readers.cards(picture, layout)
            val levels = cards.map { it.level }
            // One that was read wrong is not enough
            isBelow = level != null && levels.size >= layout.columns && levels.all { it != null && it < level }
            // Other cards of a member can't be chosen, and the game shows them dark
            val tile = cards
                .filter { it.card?.number == number && it.isInParty == isMember && !it.isMaterial && isRight(it) }
                .let { found -> if (isMember) found.maxByOrNull { it.light(picture, layout) } else found.firstOrNull() }
            tile?.tap(layout)

            return tile != null
        }
        val list = ListScroller(screen, readers.lists, layout, ::uncover)
        // It opens where it was the last time. The way to the top takes seconds, and it may not be needed
        var isFound = tapIn(list.standing())
        if (!isFound) {
            list.forEachPage { _, picture ->
                isFound = tapIn(picture)

                !isFound && !isBelow
            }
        }
        if (!isFound) {
            throw PartyException(
                PartyProblem.NotInList,
                number,
                isCraftEssence =
                layout == ListLayout.PartyCraftEssences,
            )
        }
        screen.wait(AFTER_TAP)
    }

    /** The list of servants for [place] is open already. */
    private fun wear(place: Int, member: PartyMember) {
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
            val picture = shot()
            val view = ListLayout.PartyServants.view
            // The first look goes over a quarter of the pixels, and misses so small a button right between two of them
            val now = listOf(0, 2).firstNotNullOfOrNull {
                menus.find(picture, MenuWord.TakeOut, view.first + it..view.last)
            }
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
        const val TAKE_OUT_Y = 66
        const val TILE_WIDTH = 184
        const val TILE_HEIGHT = 201
    }
}
