package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class LiveBattleGameTest {
    private val cards = setOf(Images.Buster)
    private val battle = setOf(Images.BattleScreen)
    private var taps = 0
    private val back = Location(2795, 1310)
    private val screens = FakeScreens().apply {
        every { locations.attack.backClick } returns back
        every { locations.attack.typeRegion(any()) } returns Region(0, 0, 10, 10)
    }
    private val game = LiveBattleGame(
        api = screens,
        hud = mockk(),
        frontLine = mockk(),
        caster = mockk { every { waitForBattle(any()) } answers { Images.BattleScreen in screens.shown() } },
        swipe = mockk(),
        reads = BattleReads(),
    )

    /** @param needed how many taps it takes, because the game is busy */
    private fun open(needed: Int, afterwards: Set<Enum<*>> = battle, before: Set<Enum<*>> = cards) {
        screens.shown = { if (taps < needed) before else afterwards }
        screens.onTap = {
            assertEquals(back, it)
            taps++
        }
    }

    @Test
    fun `the cards are closed with one tap`() {
        open(needed = 1)
        game.closeCards()

        assertEquals(1, taps)
    }

    @Test
    fun `a tap that the game missed is done again`() {
        open(needed = 2)
        game.closeCards()

        assertEquals(2, taps)
    }

    /** The second tap would be on whatever is there now */
    @Test
    fun `only cards are closed again`() {
        open(needed = 2, before = emptySet())

        assertFailsWith<ScreenLostException> { game.closeCards() }
        assertEquals(1, taps)
    }

    @Test
    fun `cards that stay are an unknown screen`() {
        open(needed = 9)

        assertFailsWith<ScreenLostException> { game.closeCards() }
        assertEquals(2, taps)
    }
}
