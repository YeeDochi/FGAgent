package io.github.fate_grand_automata.scripts.modules

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.prefs.IPerServerConfigPrefs
import io.github.lib_automata.Location
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** While the game asks what to refill the AP with */
class RefillTest {
    private val taps = mutableListOf<Location>()

    private fun refill(vararg chosen: RefillResourceEnum, count: Int = 1, waits: Boolean = false): Refill {
        val settings = mockk<IPerServerConfigPrefs> {
            every { resources } returns chosen.toList()
            every { currentAppleCount } returns count
            every { waitForAPRegen } returns waits
        }
        val screens = FakeScreens(
            mockk {
                every { gameServer } returns GameServer.Kr
                every { selectedServerConfigPref } returns settings
            },
        ).apply {
            shown = { setOf(Images.Stamina) }
            onTap = { taps += it }
        }

        return Refill(
            object : IFgoAutomataApi by screens {
                override fun Duration.wait(applyMultiplier: Boolean) = Unit
            },
        )
    }

    private val places = FakeScreens().locations

    private fun Refill.end() = assertFailsWith<AutoBattle.BattleExitException> { refill() }.reason

    @Test
    fun `only the chosen apples are taken, and not more of them than allowed`() {
        val refill = refill(RefillResourceEnum.Gold, RefillResourceEnum.Bronze, count = 2)
        repeat(2) { refill.refill() }

        val once =
            listOf(RefillResourceEnum.Gold, RefillResourceEnum.Bronze).flatMap(places::locate) + places.staminaOkClick
        assertEquals(once + once, taps)
        assertEquals(AutoBattle.ExitReason.APRanOut, refill.end())
        assertEquals(once + once, taps)
    }

    /** The settings leave it out already. This is what happens if they ever don't. */
    @Test
    fun `nothing is tapped if Saint Quartz is among them, not even OK`() {
        assertFailsWith<IllegalStateException> { refill(RefillResourceEnum.Gold, RefillResourceEnum.SQ).refill() }

        assertEquals(emptyList(), taps)
    }

    @Test
    fun `without apples the run ends, or closes the window and waits`() {
        assertEquals(AutoBattle.ExitReason.APRanOut, refill(count = 5).end())
        assertEquals(emptyList(), taps)

        refill(count = 5, waits = true).refill()
        assertEquals(listOf(places.staminaCloseClick), taps)
    }
}
