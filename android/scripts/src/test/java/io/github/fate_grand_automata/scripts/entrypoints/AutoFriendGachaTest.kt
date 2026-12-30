package io.github.fate_grand_automata.scripts.entrypoints

import io.github.fate_grand_automata.scripts.entrypoints.AutoFriendGacha.ExitReason
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.Point
import io.github.fate_grand_automata.scripts.fgagent.account.SummonScreens
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalkTest.SummonPhone
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.ExitManager
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs

/** On the drawn screens of [SummonPhone]. Only what the player has set is made up here. */
class AutoFriendGachaTest {
    /** @param limit `null` if there is none */
    private fun tool(phone: SummonPhone, limit: Int? = null): AutoFriendGacha {
        val prefs = mockk<IPreferences>(relaxed = true) {
            every { shouldLimitFP } returns (limit != null)
            every { limitFP } returns (limit ?: 1)
        }
        val game = SummonScreens(phone, prefs)

        return AutoFriendGacha(ExitManager(), game, game.screen)
    }

    private fun AutoFriendGacha.end() = assertFailsWith<AutoFriendGacha.ExitException> { script() }.reason

    @Test
    fun `nothing is tapped where Friend Points are not what is taken`() {
        val quartz = listOf("banner", "result", "page", "dialog").map { SummonPhone(it).apply { banner = 0 } }
        for (phone in quartz + SummonPhone("terminal") + SummonPhone(showsPoints = false)) {
            assertEquals(ExitReason.WrongScreen, tool(phone).end(), phone.at)
            assertEquals(emptyList(), phone.taps, phone.at)
            assertEquals(93, phone.quartz)
        }
    }

    @Test
    fun `OK is not tapped if the dialog asks for something else`() {
        for (phone in listOf(SummonPhone(offers = 2_000), SummonPhone(points = 9_000, offers = 9_000))) {
            assertFailsWith<ScreenLostException> { tool(phone).script() }
            assertEquals(emptyList(), phone.rolls)
            assertEquals("banner", phone.at)
        }
    }

    @Test
    fun `the free ones, then a hundred as long as there are points for it, then ten`() {
        val phone = SummonPhone(isFree = true)

        val reason = assertIs<ExitReason.NoPoints>(tool(phone).end())
        assertEquals(listOf(0, 20_000, 20_000, 2_000, 2_000), phone.rolls.map { it.second })
        assertEquals(5, reason.count)
        assertEquals(listOf(210, 93), listOf(phone.points, phone.quartz))
    }

    @Test
    fun `it can start on a result, and keeps the limit`() {
        val phone = SummonPhone("result", hasHundred = false)

        assertEquals(3, assertIs<ExitReason.Limit>(tool(phone, limit = 3).end()).count)
        assertEquals(List(3) { 2_000 }, phone.rolls.map { it.second })
    }

    @Test
    fun `it ends when the inventory is full`() {
        val phone = SummonPhone(fullAfter = 1)

        assertEquals(ExitReason.InventoryFull, tool(phone).end())
        assertEquals(listOf(20_000), phone.rolls.map { it.second })
        // Neither OK nor anything else after the button
        assertEquals(Point(1320, 780), phone.taps.last())

        val before = SummonPhone("full")
        assertEquals(ExitReason.InventoryFull, tool(before).end())
        assertEquals(emptyList(), before.taps)
    }
}
