package io.github.fate_grand_automata.scripts.fgagent.party

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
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
    fun `limit breaks are those of the last party`() {
        val full = party.map { it.copy(isFull = it.craftEssence != null) }

        assertTrue(full.areIn(front + reserve, 2, known = full))
        assertFalse(full.areIn(front + reserve, 2, known = party))
    }
}
