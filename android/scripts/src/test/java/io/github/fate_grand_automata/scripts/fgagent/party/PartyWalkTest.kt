package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.Drawing
import io.github.fate_grand_automata.scripts.fgagent.account.ListWalk
import io.github.fate_grand_automata.scripts.fgagent.account.MenuStage
import io.github.fate_grand_automata.scripts.fgagent.account.MenuWord
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.party.PartyPhone.Screen
import io.github.fate_grand_automata.scripts.fgagent.party.PartyPhone.Worn
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotEquals

/** The same as `tests/test_party_setup.py` of FGAgent */
class PartyWalkTest {
    private val costs = PartyCosts(AccountSamples.catalog)

    private fun phone(
        party: Map<Int, Worn> = emptyMap(),
        limit: Int = 75,
        start: Screen = Screen.Party,
        support: Int? = 2,
        grid: Int = 6,
        isBattle: Boolean = false,
        width: Int = Drawing.WIDTH,
    ) = PartyPhone(party, limit, start, support, grid, costs, isBattle, width)

    private fun PartyPhone.put(members: List<PartyMember>, party: Int = PARTIES) = PartyWalk(this, readers, costs) {
    }.put(party) { members }

    private fun assertUntouched(phone: PartyPhone, before: Map<Int, PartyMember>) {
        assertEquals(before, phone.members())
        assertEquals(0, phone.saved)
        assertFalse(phone.isChanged)
        assertEquals(Screen.Party, phone.screen)
    }

    @Test
    fun `five servants fill the places around the support`() {
        val phone = phone(start = Screen.Terminal, grid = 8)
        val mine = phone.members(1)

        assertEquals(PartyCost(58, 75), phone.put(FIVE))
        assertEquals(listOf(0, 1, 3, 4, 5).zip(FIVE).toMap(), phone.members())
        assertEquals(1, phone.saved)
        assertEquals(mine, phone.members(1))
    }

    /** Everything is measured from what is found on the screen */
    @TestFactory
    fun `a party is changed on a longer screen`() = listOf(2340, 2400).flatMap { width ->
        listOf(false, true).map { isBattle ->
            dynamicTest("$width${if (isBattle) " before a battle" else ""}") {
                val before = mapOf(0 to Worn(0, 0), 1 to Worn(1), 3 to Worn(2))
                val phone = phone(before, grid = 8, isBattle = isBattle, width = width)
                if (isBattle) phone.putHere(FIVE) else phone.put(FIVE)

                assertEquals(FIVE.toSet(), phone.members().values.toSet())
                assertEquals(1, phone.saved)
            }
        }
    }

    /** The party model counts on the friend from the first turn on. */
    @TestFactory
    fun `the support comes from the reserve to the front line`() = listOf(1920, 2340).flatMap { width ->
        listOf(false, true).map { isBattle ->
            dynamicTest("$width${if (isBattle) " before a battle" else ""}") {
                val before = mapOf(0 to Worn(0, 0), 1 to Worn(1), 2 to Worn(2), 3 to Worn(24))
                val phone = phone(before, support = 4, isBattle = isBattle, width = width).apply { deadDrags = 1 }
                if (isBattle) phone.putHere(FIVE) else phone.put(FIVE)

                assertEquals(2, phone.support)
                assertEquals(FIVE.toSet(), phone.members().values.toSet())
                assertEquals(FIVE.take(2).toSet(), phone.members().filterKeys { it < 2 }.values.toSet())
                assertEquals(2, phone.saved)
            }
        }
    }

    @Test
    fun `the support stays in the reserve if it can't be moved`() {
        val phone = phone(FULL.filterKeys { it != 4 } + (2 to Worn(24)), support = 4, isBattle = true).apply {
            deadDrags =
                9
        }
        val before = phone.members()
        PartyWalk(phone, phone.readers, costs) {}.run {
            show(PARTIES)
            bringSupportToFront(PARTIES)
        }

        assertEquals(4, phone.support)
        assertUntouched(phone, before)
    }

    @Test
    fun `the news on the Terminal are closed first`() {
        val phone = phone(start = Screen.Terminal, grid = 8).apply { hasNews = true }
        phone.put(FIVE)

        assertEquals(listOf(0, 1, 3, 4, 5).zip(FIVE).toMap(), phone.members())
    }

    @TestFactory
    fun `who was there before is taken out`() = mapOf(
        "a full party" to mapOf(0 to Worn(0, 0), 1 to Worn(1), 3 to Worn(2), 4 to Worn(24), 5 to Worn(23)),
        "the same servants elsewhere" to mapOf(0 to Worn(4), 3 to Worn(1, 1), 5 to Worn(0)),
        "only the reserve" to mapOf(4 to Worn(24)),
    ).map { (name, party) ->
        dynamicTest(name) {
            val phone = phone(party)
            phone.put(FIVE.take(3))

            assertEquals(FIVE.take(3).toSet(), phone.members().values.toSet())
            // Any place in the front line is as good as another
            assertEquals(FIVE.take(2).toSet(), phone.members().filterKeys { it < 3 }.values.toSet())
        }
    }

    // Mostly the first three of FIVE and No. 47 behind them
    @TestFactory
    fun `only what is different is changed`() = listOf(
        Change("a servant", FULL + (5 to Worn(2)), FIVE, emptyList(), mapOf(5 to 1)),
        Change(
            "their order",
            mapOf(0 to Worn(0), 1 to Worn(1, 1), 3 to Worn(24), 4 to Worn(4), 5 to Worn(23)),
            FIVE,
            emptyList(),
            mapOf(0 to 351, 1 to 12, 3 to 1, 4 to 15, 5 to 64),
        ),
        Change(
            "front and back",
            mapOf(0 to Worn(1, 1), 1 to Worn(4), 3 to Worn(0), 4 to Worn(23)),
            FIVE,
            emptyList(),
            mapOf(0 to 12, 1 to 351, 3 to 15, 4 to 64, 5 to 1),
        ),
        Change("a craft essence", FULL + (0 to Worn(1)), FIVE.take(3), listOf(4), mapOf(0 to 12, 1 to 351, 3 to 15)),
        Change(
            "somebody with a craft essence",
            FULL + (5 to Worn(11, 2)),
            FIVE,
            listOf(5),
            mapOf(5 to 1),
        ),
        Change("one too many", FULL, FIVE.take(3), listOf(4), mapOf(0 to 12, 1 to 351, 3 to 15)),
    ).map { (name, party, members, emptied, wanted) ->
        dynamicTest(name) {
            val phone = phone(party, limit = 90, isBattle = true)
            phone.putHere(members)

            assertEquals(emptied, phone.emptied)
            assertEquals(wanted, phone.members().mapValues { it.value.servant }.filterKeys { it in wanted })
            assertEquals(members.toSet(), phone.members().values.toSet())
        }
    }

    /** 12-31 19:18: the player had the servants by bond. Their cards don't show the level then, and nobody was found. */
    @TestFactory
    fun `the lists are arranged before somebody is looked for`() = listOf(1920, 2340).flatMap { width ->
        listOf<Pair<String, PartyPhone.() -> Unit>>(
            "by bond" to { sorting = ListWalk.Sorting(ListWalk.SERVANT_SORTING.keys[1]) },
            "some of them first" to { sorting = sorting.copy(switches = ListWalk.SERVANT_SORTING.switches.toSet()) },
            "the lowest first" to { isUp = true },
            "a filter" to { isFiltered = true },
        ).map { (name, change) ->
            dynamicTest("$name $width") {
                val phone = phone(mapOf(0 to Worn(0, 0)), width = width).apply(change)
                phone.put(FIVE)

                assertEquals(FIVE.toSet(), phone.members().values.toSet())
                // Once for each list
                assertEquals(2, phone.sortings)
            }
        }
    }

    @Test
    fun `somebody new goes right to the place although a Craft Essence is not known`() {
        // The game shows 12 for a Craft Essence that nobody recognises
        val phone = phone(mapOf(0 to Worn(4, 0), 3 to Worn(24)), isBattle = true)
        val members = listOf(PartyMember(12, 50, 48), PartyMember(351, 90))
        phone.hidesCraftEssences = true
        phone.readable = setOf(DeckCeKey(48, full = false))
        phone.putHere(members)

        assertEquals(members.toSet(), phone.members().values.toSet())
        // Only the one whose place gets no new Craft Essence: it could have one that isn't seen
        assertEquals(listOf(3), phone.emptied)
    }

    /** The list says who wears a Craft Essence, right over its picture. */
    @Test
    fun `members of the party change their places`() {
        // Both in the front line go to the reserve, and the other way round
        val phone = phone(mapOf(0 to Worn(4), 1 to Worn(23), 3 to Worn(1, 1), 4 to Worn(0)), isBattle = true)
        phone.putHere(FIVE.take(4))

        assertEquals(FIVE.take(4).toSet(), phone.members().values.toSet())
        assertEquals(FIVE.take(2).toSet(), phone.members().filterKeys { it < 3 }.values.toSet())
        assertEquals(emptyList(), phone.emptied)
    }

    /** The game takes them along. That they are still the same is proved by the cost. */
    @Test
    fun `the Craft Essences from before are known although the player has changed the places`() {
        val before = listOf(PartyMember(12, 50, 48), PartyMember(351, 90), PartyMember(15, 1, 28), PartyMember(64, 1))
        val phone = phone(mapOf(0 to Worn(4, 3), 1 to Worn(23), 3 to Worn(1, 2), 4 to Worn(0)), isBattle = true)
        phone.hidesCraftEssences = true
        PartyWalk(phone, phone.readers, costs) {}.putHere(PARTIES, before) { before }

        assertEquals(before.toSet(), phone.members().values.toSet())
        assertEquals(emptyList(), phone.emptied)
    }

    @Test
    fun `whoever wears a Craft Essence that is wanted is taken out first`() {
        val members = listOf(PartyMember(12, 50, 48), PartyMember(351, 90))
        for (isHidden in listOf(false, true)) {
            val phone = phone(mapOf(0 to Worn(4, 2), 3 to Worn(24)), isBattle = true)
            phone.hidesCraftEssences = isHidden
            phone.putHere(members)

            assertEquals(members.toSet(), phone.members().values.toSet())
            assertEquals(listOf(0, 3), phone.emptied)
        }
    }

    @Test
    fun `whoever is known and wears the right thing stays although somebody is not known`() {
        val phone = phone(FULL).apply { stranger = 4 }
        phone.put(FIVE.take(3))

        assertEquals(listOf(4), phone.emptied)
        assertEquals(listOf(0, 1, 3).zip(FIVE).toMap(), phone.members())
    }

    /** The game would show the cost in red, and the drawn one fails then. */
    @Test
    fun `a party never costs too much on the way`() {
        val before = mapOf(0 to Worn(24), 1 to Worn(1, 1), 3 to Worn(2), 4 to Worn(6))
        val members = listOf(FIVE[1], FIVE[0], FIVE[2], FIVE[3])
        val phone = phone(before, limit = costs.of(members), isBattle = true)
        phone.putHere(members)

        assertEquals(emptyList(), phone.emptied)
        assertEquals(members.toSet(), phone.members().values.toSet())
    }

    @Test
    fun `somebody who is not known stays if the party costs the same as before`() {
        val before = listOf(FIVE[0], FIVE[1], FIVE[2], FIVE[3])
        val phone = phone(FULL, isBattle = true).apply { stranger = 4 }
        fun put(members: List<PartyMember>) =
            PartyWalk(phone, phone.readers, costs) {}.putHere(PARTIES, before) { members }

        put(before.take(3) + FIVE[4])
        // Somebody new goes right to the place
        assertEquals(emptyList(), phone.emptied)
        assertEquals(FIVE[4], phone.members()[4])
        assertEquals(1, phone.saved)

        // The game shows the cost of another one
        val other = phone(FULL + (4 to Worn(2)), isBattle = true).apply { stranger = 4 }
        PartyWalk(other, other.readers, costs) {}.putHere(PARTIES, before) { before }
        assertEquals(listOf(4), other.emptied)
        assertEquals(before.toSet(), other.members().values.toSet())
    }

    @Test
    fun `if the short way fails everybody is put in again`() {
        val phone = phone(mapOf(0 to Worn(1, 1), 1 to Worn(0), 3 to Worn(2)))
        val said = mutableListOf<String>()
        PartyWalk(phone, phone.readers, costs) {
            said += it
            // It is read once more after that
            phone.wrongCost = if (it == "편성 1/1") 30 else null
        }.put(PARTIES) { FIVE.take(3) }

        assertEquals(listOf(0, 1, 3), phone.emptied)
        assertEquals(listOf(0, 1, 3).zip(FIVE).toMap(), phone.members())
        assertEquals(1, phone.saved)
        assertEquals(1, said.count { "처음부터" in it })
    }

    @Test
    fun `a party that is there already stays as it is`() {
        val phone = phone()
        phone.put(FIVE)
        phone.put(FIVE)

        assertEquals(FIVE, phone.members().values.toList())
        // Without a change the game shows no Cancel, and OK would mean something else
        assertEquals(1, phone.saved)
    }

    @Test
    fun `the places depend on the support`() {
        val phone = phone(support = 0)
        phone.put(FIVE)

        assertEquals(0, phone.support)
        assertEquals(listOf(1, 2, 3, 4, 5), phone.members().keys.toList())
    }

    @Test
    fun `the members are chosen within the limit of the game`() {
        var limit = 0
        val phone = phone(limit = 45)
        PartyWalk(phone, phone.readers, costs) {}.put(PARTIES) {
            limit = it
            FIVE.drop(1)
        }

        assertEquals(45, limit)
        assertEquals(FIVE.drop(1), phone.members().values.toList())
    }

    @TestFactory
    fun `what can't be done is taken back`() = listOf(
        Triple(PartyProblem.TooExpensive, 57, FIVE),
        Triple(PartyProblem.TooFewServants, 75, FIVE.take(1)),
        Triple(PartyProblem.NotInList, 75, FIVE.take(3) + PartyMember(99, 1)),
        Triple(PartyProblem.NotInList, 75, listOf(PartyMember(12, 49)) + FIVE.drop(1)),
        Triple(PartyProblem.NotInList, 75, listOf(PartyMember(12, 50, 48, isFull = true)) + FIVE.drop(1)),
    ).map { (problem, limit, members) ->
        dynamicTest("$problem $members") {
            val phone = phone(mapOf(0 to Worn(0, 0), 1 to Worn(24), 3 to Worn(2)), limit)
            val before = phone.members()

            assertEquals(problem, assertFailsWith<PartyException> { phone.put(members) }.problem)
            assertUntouched(phone, before)
        }
    }

    /** They look alike on a picture that is much smaller. */
    @TestFactory
    fun `the button for the order is told from the one beside it`() = listOf(1920, 2340).flatMap { width ->
        (0..3).map { down ->
            dynamicTest("$width, $down pixels down") {
                val left = if (width == 1920) 272 else 400
                val buttons = BattleSamples.screen(
                    File("src/test/resources/party/order_buttons.png"),
                    RunActivity.Account,
                )
                val picture = Drawing(intArrayOf(60, 20, 20), MenuStage(width)).apply {
                    paste(buttons, left, 924 + down)
                }.toPicture()
                val button = AccountSamples.readers.menus.find(picture, MenuWord.ChangeOrder, 900..1080, 0..width / 2)

                assertEquals(left + 60, button?.x)
            }
        }
    }

    @Test
    fun `without a place for the support nothing is touched`() {
        val phone = phone(support = null)

        assertEquals(PartyProblem.NoSupportPlace, assertFailsWith<PartyException> { phone.put(FIVE) }.problem)
        assertUntouched(phone, emptyMap())
    }

    @Test
    fun `a wrong cost in the game is taken back`() {
        val phone = phone(mapOf(0 to Worn(0)))
        val before = phone.members()
        phone.wrongCost = 30

        assertFailsWith<ScreenLostException> { phone.put(FIVE) }
        assertUntouched(phone, before)
    }

    /** The drawn game fails the test if OK is tapped without a change. */
    @TestFactory
    fun `a game that stops reacting is never given OK`() = (0..20 step 2).map { dead ->
        dynamicTest("after $dead taps") {
            val phone = phone(mapOf(0 to Worn(2)), start = Screen.Terminal)
            phone.dead = dead

            assertFailsWith<ScreenLostException> { phone.put(FIVE) }
            assertEquals(0, phone.saved)
        }
    }

    private fun PartyPhone.putHere(members: List<PartyMember>) = PartyWalk(this, readers, costs) {
    }.putHere(PARTIES) { members }

    @Test
    fun `before a battle the party goes in without leaving the screen`() {
        val phone = phone(mapOf(0 to Worn(4), 3 to Worn(1, 1)), isBattle = true)
        val mine = phone.members(1)

        assertEquals(1, PartyWalk(phone, phone.readers, costs) {}.number())
        assertEquals(PartyCost(58, 75), phone.putHere(FIVE))
        assertEquals(listOf(0, 1, 3, 4, 5).zip(FIVE).toMap(), phone.members())
        assertEquals(mine, phone.members(1))
        assertEquals(1, phone.saved)
        assertEquals(Screen.Party, phone.screen)

        // The button for OK starts the battle now
        phone.putHere(FIVE)
        assertEquals(1, phone.saved)
    }

    @Test
    fun `before a battle nothing is touched if the support is not clear`() {
        val phone = phone(support = null, isBattle = true)

        assertEquals(PartyProblem.NoSupportPlace, assertFailsWith<PartyException> { phone.putHere(FIVE) }.problem)
        assertUntouched(phone, emptyMap())
    }

    @TestFactory
    fun `a game that stops reacting never starts the battle`() = (0..18 step 2).map { dead ->
        dynamicTest("after $dead taps") {
            val phone = phone(mapOf(0 to Worn(2)), isBattle = true)
            phone.dead = dead

            assertFailsWith<ScreenLostException> { phone.putHere(FIVE) }
            assertEquals(0, phone.saved)
        }
    }

    @Test
    fun `before a battle a party that does not work is taken back`() {
        val phone = phone(mapOf(0 to Worn(0, 0), 1 to Worn(1)), limit = 57, isBattle = true)
        val before = phone.members()

        assertEquals(PartyProblem.TooExpensive, assertFailsWith<PartyException> { phone.putHere(FIVE) }.problem)
        assertUntouched(phone, before)
        PartyWalk(phone, phone.readers, costs) {}.show(1)
        assertEquals(1, PartyWalk(phone, phone.readers, costs) {}.number())
    }

    @Test
    fun `impossible parties are refused`() {
        for (members in listOf(FIVE + PartyMember(17, 1), listOf(FIVE[0], FIVE[1], FIVE[0]))) {
            val phone = phone()
            assertFailsWith<IllegalArgumentException> { phone.put(members) }
            assertUntouched(phone, emptyMap())
        }
        assertFailsWith<IllegalArgumentException> { phone().put(FIVE, party = 16) }
    }

    @Test
    fun `costs are those of the game`() {
        assertEquals(
            16 + 12 + 12 + 7 + 0,
            costs.of(listOf(PartyMember(351, 90), PartyMember(47, 1, 34), PartyMember(64, 1), PartyMember(1, 1))),
        )
        assertNotEquals(0, costs.of(12, null))
    }

    /**
     * @param emptied the places where somebody is taken out
     * @param wanted who has to be where then
     */
    private data class Change(
        val name: String,
        val party: Map<Int, Worn>,
        val members: List<PartyMember>,
        val emptied: List<Int>,
        val wanted: Map<Int, Int>,
    )

    private companion object {
        /** The first four of [FIVE] */
        val FULL = mapOf(0 to Worn(1, 1), 1 to Worn(0), 3 to Worn(4), 4 to Worn(23))

        val FIVE =
            listOf(
                PartyMember(12, 50, 34, isFull = true),
                PartyMember(351, 90),
                PartyMember(15, 1),
                PartyMember(64, 1),
                PartyMember(1, 1),
            )
    }
}
