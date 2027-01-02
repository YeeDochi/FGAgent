package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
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
    private var shown = setOf<Enum<*>>()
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
    private var isLimited = false
    private val parties = mockk<StoryParties>(relaxUnitFun = true) {
        every { isUnseen() } returns false
        every { chooser() } returns null
        every { isLimited } answers { this@QuestStartTest.isLimited }
        every { put(any()) } answers { firstArg<Boolean>() && wantsAnother }
    }
    private var screenshots = 0
    private var party = PartyScreen(emptyList(), null, emptyMap())
    private val hud = mockk<BattleHudReader> {
        every { screenshot() } answers { Pixels(1, 1, ByteArray(3)).also { screenshots++ } }
    }
    private val finder = mockk<PartyFinder>(relaxUnitFun = true) {
        every { partyScreen } returns mockk {
            every { read(any(), any()) } answers { party }
            every { hasNumbers(any()) } answers { firstArg<ServantLevels?>()?.hp != null }
        }
        every { onPartyScreen(any(), any()) } returns PartyCards(emptyList(), null)
    }
    private val accounts = mockk<AccountFiles>()
    private val start = QuestStart(
        screens,
        hud,
        list,
        files = mockk(relaxUnitFun = true) { every { tables } returns mockk { every { find(any()) } returns null } },
        finder,
        parties,
        accounts,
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
        for (window in listOf(Marks.NoticeClose, Marks.AutoParty, Marks.AutoPartyYes)) {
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
        assertEquals(listOf(FIRST, BACK, FIRST, screens.places.startQuestRegion.center), taps)
    }

    /** The way back would leave the quest. */
    @Test
    fun `it does not go back after a scene`() {
        wantsAnother = true
        pickFirst()
        shown = setOf(Marks.StartBattle)
        onTap = { shown = emptySet() }

        assertNotNull(start.start(setup))
        assertEquals(listOf(FIRST, screens.places.startQuestRegion.center), taps)
    }

    /** The screen may have been moving at the first look. If they can't be read at all, it goes on without them. */
    @Test
    fun `it looks at most once more for level, HP and ATK`() {
        shown = setOf(Marks.StartBattle)
        onTap = { shown = emptySet() }
        fun looks(levels: ServantLevels): Int {
            shown = setOf(Marks.StartBattle)
            party = PartyScreen(listOf(0), null, mapOf(0 to levels))
            screenshots = 0
            assertNotNull(start.start(setup))

            return screenshots
        }
        val bar = ServantLevels(listOf(1, 2, 3), 4)

        assertEquals(1, looks(bar.copy(hp = 1_854)))
        assertEquals(2, looks(bar))
    }

    /** That is a party of the quest, and it would not start without the servant whom the quest wants. */
    @Test
    fun `the game fills an empty party if only certain servants may go`() {
        isLimited = true
        shown = setOf(Marks.StartBattle, Marks.AutoPartyButton)

        assertNull(start.start(setup))
        verify { parties.leaveToGame() }
        // The quest is not known any more when the party is there
        isLimited = false
        onTap = { shown = emptySet() }
        assertNotNull(start.start(setup))

        assertEquals(listOf(screens.places.autoPartyButtonRegion.center, screens.places.startQuestRegion.center), taps)
    }

    @Test
    fun `the game does not fill other parties`() {
        shown = setOf(Marks.StartBattle, Marks.AutoPartyButton)
        onTap = { shown = emptySet() }
        assertNotNull(start.start(setup))

        isLimited = true
        shown = setOf(Marks.StartBattle, Marks.AutoPartyButton)
        party = PartyScreen(listOf(0, 1), 1, mapOf(0 to FULL, 1 to FULL))
        every { finder.onPartyScreen(any(), any()) } returns
            PartyCards(List(2) { PartyCards.Member(BattlePlan.UNKNOWN, null) }, null)
        every { accounts.account() } returns mockk(relaxed = true)
        assertNotNull(start.start(setup))

        verify(exactly = 0) { parties.leaveToGame() }
    }

    private companion object {
        val FULL = ServantLevels(listOf(1, 2, 3), 4, hp = 1_854)
        val FIRST = Location(1280, 500)

        /** [QuestHelp.BACK] in script coordinates */
        val BACK = QuestHelp.BACK.run { Location((x * 4 / 3.0).roundToInt(), (y * 4 / 3.0).roundToInt()) }
    }
}
