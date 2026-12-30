package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class AiPartyTest {
    /** The lists look different there. No model is asked for a party either, and none is remembered. */
    @Test
    fun `no party of another server is changed`() {
        for (server in listOf(GameServer.Jp.Original, GameServer.En.Original, GameServer.Cn, GameServer.Tw)) {
            var taps = 0
            val screens = FakeScreens(mockk(relaxed = true) { every { gameServer } returns server })
                .apply { onTap = { taps++ } }
            val end = assertFailsWith<AiParty.ExitException> {
                AiParty(
                    mockk(),
                    screens,
                    screen = mockk(),
                    files = mockk(),
                    aiFiles = mockk(),
                    request = mockk { every { number } returns 15 },
                    shown = mockk(),
                    button = mockk(relaxed = true),
                ).script()
            }

            assertEquals(AiParty.ExitReason.OtherServer, end.reason, "$server")
            assertEquals(0, taps)
        }
    }
}
