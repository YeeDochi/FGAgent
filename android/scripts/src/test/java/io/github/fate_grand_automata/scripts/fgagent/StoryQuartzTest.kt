package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.AccountReaders
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.ItemListReader
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.SummonScreens
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalkTest.SummonPhone
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** Whether the switch of the player for Saint Quartz reaches the last tap, through everything that is between them. */
class StoryQuartzTest {
    private var summons = 0

    /** @param isOn the switch */
    private fun story(phone: SummonPhone, isOn: () -> Boolean): StoryComeback {
        val prefs = mockk<IPreferences>(relaxed = true) { every { storyQuartzSummons } answers { isOn() } }
        val game = SummonScreens(phone, prefs)
        val scanner = mockk<AccountScanner> {
            every { readers } returns mockk<AccountReaders> {
                every { menus } returns MENUS
                every { items } returns ITEMS
            }
        }

        return StoryComeback(
            game,
            game.screen,
            accounts = mockk(),
            scanner,
            decks = mockk(),
            parties = mockk(),
            menu = mockk(),
            help = mockk(),
            notes = mockk(),
            models = mockk(),
            missing = mockk(),
        )
    }

    @Test
    fun `the switch allows it`() {
        val phone = SummonPhone()

        assertEquals(63, story(phone) { true }.summonEleven(phone.banners[0]) { summons++ })
        assertEquals(listOf(30), phone.rolls.map { it.second })
        assertEquals(1, summons)
    }

    @Test
    fun `nothing is tapped if it is off`() {
        val phone = SummonPhone()

        assertFailsWith<IllegalStateException> { story(phone) { false }.summonEleven(phone.banners[0]) { summons++ } }
        assertEquals(emptyList(), phone.taps)
        assertEquals(0, summons)
    }

    /** The way to the banner takes a while, so it is on when that begins. */
    @Test
    fun `OK is not tapped if it was switched off on the way`() {
        val phone = SummonPhone()

        assertFailsWith<ScreenLostException> {
            story(phone) { phone.at != "dialog" }.summonEleven(phone.banners[0]) { summons++ }
        }
        assertEquals(emptyList(), phone.rolls)
        assertEquals(listOf(93, 0), listOf(phone.quartz, summons))
        assertEquals("banner", phone.at)
    }

    private companion object {
        val MARKS by lazy { AccountSamples.pictures("account") }
        val MENUS by lazy { MenuFinder(MARKS) }
        val ITEMS by lazy {
            ItemListReader(emptyMap(), MARKS.getValue("item_label"), AccountSamples.pictures("item_digits"))
        }
    }
}
