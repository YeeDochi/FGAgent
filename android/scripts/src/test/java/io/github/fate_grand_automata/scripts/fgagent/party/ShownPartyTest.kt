package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Same cases as in `tests/test_story_party.py` and `tests/test_party_setup.py` in FGAgent */
class ShownPartyTest {
    private val party = listOf(PartyMember(12, 50, 34), PartyMember(351, 90), PartyMember(15, 1), PartyMember(64, 1))
    private val friend = 2 to ShownMember(2)
    private val front = mapOf(0 to ShownMember(351), 1 to ShownMember(12, 34), friend)
    private val reserve = mapOf(3 to ShownMember(64), 5 to ShownMember(15))

    @Test
    fun `a party is told apart from others by who is in front`() {
        assertTrue(party.areIn(front + reserve, support = 2))
        assertFalse(party.areIn(front + mapOf(1 to ShownMember(15), 3 to ShownMember(64), 5 to ShownMember(12, 34)), 2))
        assertFalse(party.areIn(front + reserve + (1 to ShownMember(12, 48)), 2))
        assertFalse(party.areIn(front + (3 to ShownMember(64)), 2))
        assertFalse(party.areIn(front + reserve + (4 to ShownMember(17)), 2))
        assertFalse(party.areIn(front + reserve + (1 to null), 2))
    }

    @Test
    fun `those who are in the right group stay`() {
        val shown = front + mapOf(0 to ShownMember(15), 3 to ShownMember(64), 4 to null, 5 to ShownMember(351))

        assertEquals(mapOf(1 to party[0], 3 to party[3]), party.staying(shown, support = 2, known = emptyList()))
        // With the support behind them there is place for three in front
        val behind = mapOf(0 to ShownMember(15), 1 to ShownMember(64), 4 to ShownMember(2), 5 to ShownMember(351))
        assertEquals(mapOf(0 to party[2]), party.staying(behind, support = 4, known = emptyList()))
    }

    @Test
    fun `a party that the player has changed`() {
        val account = Account(
            listOf(OwnedServant(17, 80), OwnedServant(12, 60)),
            listOf(OwnedCraftEssence(34, copies = 2, limitBreaks = 4, level = 20, fullCopies = 1)),
        )
        fun changed(shown: ShownParty) = shown.changedFrom(party, support = 2, account)

        assertNull(changed(front + reserve))
        // Somebody who isn't recognised is no sign of a change, unless another one is
        assertNull(changed(front + reserve + (1 to null)))
        assertEquals(emptyList(), changed(front + reserve + mapOf(1 to null, 3 to ShownMember(17))))
        // The front line first, with what the account knows of them. Which of the two copies it is, nobody knows
        assertEquals(
            listOf(
                PartyMember(17, 80, 34),
                PartyMember(12, 60, 34),
                PartyMember(64, 1),
                PartyMember(15, 1),
            ),
            changed(front + reserve + (0 to ShownMember(17, 34)))?.map {
                if (it.servant ==
                    64
                ) {
                    it.copy(level = 1)
                } else {
                    it
                }
            },
        )
        assertEquals(listOf(351, 12, 64), changed(front + (3 to ShownMember(64)))?.map { it.servant })
        assertEquals(emptyList(), changed(mapOf(friend)))
        assertNull(mapOf(friend).changedFrom(emptyList(), support = 2, account))
    }

    /** Some have a picture on the card that is too different from their portrait. */
    @Test
    fun `somebody who is not recognised is the one from before if the others are still there`() {
        fun isIn(shown: ShownParty, support: Int = 2, known: List<PartyMember> = party) =
            party.areIn(shown.filledFrom(known, support), support, known)

        val all = front + reserve
        assertTrue(isIn(all + (5 to null)))
        assertTrue(isIn(all + (1 to null)))
        assertTrue(
            isIn(
                mapOf(0 to ShownMember(351), 1 to ShownMember(12, 34), 2 to null, 4 to null, 5 to ShownMember(9)),
                support = 5,
            ).not(),
        )
        // Another one was put in, somebody is missing, or it's one more
        assertFalse(isIn(all + mapOf(3 to ShownMember(17), 5 to null)))
        assertFalse(isIn(front + (3 to null)))
        assertFalse(isIn(all + (4 to null)))
        // In the other group, or nobody remembers the party
        assertFalse(isIn(mapOf(0 to ShownMember(351), 1 to ShownMember(15), friend, 3 to ShownMember(64), 5 to null)))
        assertFalse(isIn(all + (5 to null), known = emptyList()))
        // Too few others to tell
        assertFalse(isIn(all + mapOf(0 to null, 1 to null)))
        assertEquals(all, all.filledFrom(party, support = 2))
    }

    /** The reader has pictures of a few only, but a party can wear all that the account has. */
    @Test
    fun `a Craft Essence that can not be read is the one from before`() {
        val party =
            listOf(PartyMember(12, 50, 771), PartyMember(351, 90, 34), PartyMember(15, 1, 900), PartyMember(64, 1))
        val shown = mapOf(
            0 to ShownMember(351, 34),
            1 to ShownMember(12),
            friend,
            3 to ShownMember(64),
            5 to ShownMember(15),
        )
        fun ShownParty.dressed() = wearing(party, support = 2, READABLE)

        assertFalse(party.areIn(shown, support = 2, party))
        assertTrue(party.areIn(shown.dressed(), support = 2, party))
        assertNull(shown.dressed().changedFrom(party, support = 2, Account()))
        // One that could be read is not there, somebody else is, or the same servant in another part of the party
        assertFalse(party.areIn((shown + (0 to ShownMember(351))).dressed(), support = 2, party))
        assertEquals(ShownMember(17), (shown + (1 to ShownMember(17))).dressed()[1])
        assertEquals(ShownMember(12), (shown + (4 to ShownMember(12)) - 1).dressed()[4])
        // What was read counts more, and nobody knows about the support
        assertEquals(ShownMember(12, 48), (shown + (1 to ShownMember(12, 48))).dressed()[1])
        assertEquals(ShownMember(15), (shown + (2 to ShownMember(15))).dressed()[2])
    }

    /** Its name in the simulator only says what it does with all limit breaks. */
    @Test
    fun `golden sumo can only be read with all limit breaks`() {
        val readable = Decks.readable
        assertTrue(DeckCeKey(261, full = true) in readable)
        assertFalse(DeckCeKey(261, full = false) in readable)
        assertTrue(DeckCeKey(34, full = false) in readable)

        val shown = mapOf(0 to ShownMember(351), friend)
        fun dressed(isFull: Boolean) =
            shown.wearing(listOf(PartyMember(351, 90, 261, isFull)), support = 2, readable)[0]?.craftEssence
        assertEquals(261, dressed(isFull = false))
        assertNull(dressed(isFull = true))
    }

    @Test
    fun `the log says what is different`() {
        val all = front + reserve
        fun difference(shown: ShownParty, support: Int? = 2) = party.differenceTo(shown, support, party)

        assertEquals("the place of the support is not clear", difference(all, support = null))
        assertEquals(
            "place 6 has somebody who is not recognised; missing: No.15",
            difference(all + (5 to null)),
        )
        assertEquals(
            "place 2 has No.12 + CE 48; missing: No.12 + CE 34",
            difference(all + (1 to ShownMember(12, 48))),
        )
        assertEquals("missing: No.15", difference(front + (3 to ShownMember(64))))
    }

    /** The looks at the screen, one after the other. The last one stays. */
    private fun check(vararg looks: Pair<ShownParty, Int?>) = check(*looks) { insteadOf(party, known = party) }

    private fun <T> check(
        vararg looks: Pair<ShownParty, Int?>,
        ask: PartyCheck.() -> T,
    ): Triple<T, Int, List<String>> {
        var count = 0
        val log = mutableListOf<String>()
        val check = PartyCheck(
            look = {
                looks[minOf(count++, looks.lastIndex)].let { (party, support) -> PartyCheck.Seen(party, support) }
            },
            wait = { },
            log = { log += it },
            readable = { READABLE },
        )

        return Triple(check.ask(), count, log)
    }

    @Test
    fun `a party that nobody knows is read once it has loaded`() {
        val all = front + reserve
        val loading = all + (5 to null)
        fun read(vararg looks: Pair<ShownParty, Int?>) =
            check(*looks) { settled().run { party to support } }.run { first to second }

        assertEquals((all to 2) to 1, read(all to 2))
        assertEquals((all to 2) to 2, read(loading to 2, all to 2))
        assertEquals((loading to 2) to 2, read(loading to 2))
        assertEquals((all to null) to 3, read(all to null))
    }

    @Test
    fun `the same party is not put in again`() {
        val all = front + reserve
        assertEquals(Triple(null, 1, emptyList()), check(all to 2))
        // The pictures were still loading
        assertEquals(Triple(null, 2, emptyList()), check(all + (5 to null) to 2, all to 2))
        assertEquals(Triple(null, 3, emptyList()), check(emptyMap<Int, ShownMember?>() to null, all to null, all to 2))

        val (seen, looks, log) = check(all + (5 to null) to 2)
        assertNull(seen)
        assertEquals(2, looks)
        assertEquals(listOf("Place 6 is not recognised, but everybody else is where they were put in last"), log)
    }

    @Test
    fun `another party comes with the reason`() {
        val all = front + reserve
        val (seen, looks, log) = check(all + (5 to ShownMember(17)) to 2)
        assertEquals(17, seen?.party?.get(5)?.servant)
        assertEquals(2, looks)
        assertEquals(listOf("The party in the game is another one: place 6 has No.17; missing: No.15"), log)

        assertEquals(
            listOf("The party in the game is another one: the place of the support is not clear"),
            check(all to null).third,
        )
    }

    @Test
    fun `limit breaks are those of the last party`() {
        val full = party.map { it.copy(isFull = it.craftEssence != null) }

        assertTrue(full.areIn(front + reserve, 2, known = full))
        assertFalse(full.areIn(front + reserve, 2, known = party))
    }

    /** The user had a party with a usual Kaleidoscope, and the app took it for the one with all limit breaks. */
    @Test
    fun `of two kinds of copies, nobody knows which one the player has put in`() {
        val full = party.map { it.copy(isFull = it.craftEssence != null) }
        fun account(copies: Int) = Account(
            craftEssences = party.mapNotNull {
                it.craftEssence
            }.distinct().map { OwnedCraftEssence(it, copies, 4, 100, 1) },
        )
        val mixed = account(copies = 2).mixedCraftEssences

        assertFalse(full.areIn(front + reserve, 2, mixed = mixed))
        assertTrue(full.areIn(front + reserve, 2, known = full, mixed))
        assertTrue((front + reserve).seen(2, account(copies = 2), emptyList()).members.none { it.isFull })

        assertEquals(emptySet(), account(copies = 1).mixedCraftEssences)
        assertTrue((front + reserve).seen(2, account(copies = 1), emptyList()).members.any { it.isFull })
    }

    private companion object {
        /** Craft Essences that the reader has a picture of */
        val READABLE = setOf(34, 48).flatMap { listOf(DeckCeKey(it, full = false), DeckCeKey(it, full = true)) }.toSet()
    }
}
