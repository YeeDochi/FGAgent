package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import io.github.lib_automata.Region
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import io.mockk.verifyOrder
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class QuestStartTest {
    private var shown = setOf<Images>()
    private val taps = mutableListOf<Location>()
    private var onTap = {}
    private val screens = FakeScreens().also {
        every { it.locations.support.screenCheckRegion } returns Region(0, 0, 200, 400)
        every { it.locations.support.firstSupportClick } returns FIRST
        it.shown = { shown }
        it.onTap = { place ->
            taps += place
            onTap()
        }
    }
    private val list = mockk<LiveSupportList>(relaxUnitFun = true)

    /** Whether the party wants another friend, as long as it can go back for one */
    private var wantsAnother = false
    private val parties = mockk<StoryParties> {
        every { isUnseen() } returns false
        every { chooser() } returns null
        every { put(any()) } answers { firstArg<Boolean>() && wantsAnother }
    }
    private val hud = mockk<BattleHudReader> {
        every { screenshot() } returns Pixels(1, 1, ByteArray(3))
    }
    private val start = QuestStart(
        screens,
        hud,
        list,
        files = mockk(relaxUnitFun = true) { every { tables } returns mockk() },
        finder = mockk {
            every { partyScreen } returns mockk {
                every { read(any(), any()) } returns PartyScreen(emptyList(), null, emptyMap())
            }
            every { onPartyScreen(any(), any()) } returns PartyCards(emptyList(), null)
        },
        parties,
        accounts = mockk(),
        LiveMenuScreen(screens, hud, swiper = mockk()),
    )
    private val setup = BattleSetup(emptyList())

    /** The friends are there, but none of them can be read. */
    private fun pickFirst() {
        shown = setOf(Images.SupportScreen)
        onTap = { shown = setOf(Images.StartQuest) }
        every { list.open(any()) } returns true
        every { list.look() } returns emptyList()

        assertTrue(start.pickSupport())
    }

    @Test
    fun `without any friends nothing is tapped`() {
        shown = setOf(Images.SupportScreen)
        every { list.open(any()) } returns false

        assertFalse(start.pickSupport())
        verify(exactly = 3) { list.refresh() }
        assertEquals(emptyList(), taps)
    }

    /** They would be about what the window asks. The party can be seen behind it. */
    @Test
    fun `nothing is tapped if there is a window over the party`() {
        for (window in listOf(Images.NoticeClose, Images.AutoParty)) {
            shown = setOf(Images.StartQuest, window)

            assertNull(start.start(setup))
        }
        assertEquals(emptyList(), taps)
        verify(exactly = 0) { parties.put(any()) }
    }

    @Test
    fun `it goes back for another friend only once`() {
        wantsAnother = true
        pickFirst()
        onTap = { shown = setOf(Images.SupportScreen) }
        assertNull(start.start(setup))

        pickFirst()
        onTap = { shown = emptySet() }
        assertNotNull(start.start(setup))

        verifyOrder {
            parties.put(true)
            parties.put(false)
        }
        assertEquals(listOf(FIRST, BACK, FIRST, screens.locations.startQuestRegion.center), taps)
    }

    /** The way back would leave the quest. */
    @Test
    fun `it does not go back after a scene`() {
        wantsAnother = true
        pickFirst()
        shown = setOf(Images.StartBattle)
        onTap = { shown = emptySet() }

        assertNotNull(start.start(setup))
        assertEquals(listOf(FIRST, screens.locations.startQuestRegion.center), taps)
    }

    private companion object {
        val FIRST = Location(1280, 500)

        /** [QuestHelp.BACK] in script coordinates */
        val BACK = QuestHelp.BACK.run { Location((x * 4 / 3.0).roundToInt(), (y * 4 / 3.0).roundToInt()) }
    }
}
