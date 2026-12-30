package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.account.AiAccount.ExitReason
import io.mockk.every
import io.mockk.just
import io.mockk.mockk
import io.mockk.runs
import io.mockk.verify
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs

/** A run that reads the account, and what it says in the end */
class AiAccountTest {
    private var server: GameServer = GameServer.Kr
    private var taps = 0
    private val screens = FakeScreens(mockk(relaxed = true) { every { gameServer } answers { server } })
        .apply { onTap = { taps++ } }

    private val scanner = mockk<AccountScanner> {
        every { showing<Any?>(any(), any()) } answers { secondArg<() -> Any?>()() }
        every { readServants(any(), any()) } just runs
        every { read(any(), any(), any()) } just runs
    }
    private val scans = ScanMemory()
    private val files = mockk<AccountFiles> {
        every { scan } returns AccountScan.Everything
        every { account() } returns Account()
        every { memory } returns scans
        every { values } returns AccountValue.ALL - AccountValue.MysticCodes
    }

    private fun run() = assertFailsWith<AiAccount.ExitException> {
        AiAccount(mockk(), screens, scanner, files, button = mockk(relaxed = true)).script()
    }

    /** The lists look different there. */
    @Test
    fun `only the Korean server is read`() {
        for (other in listOf(GameServer.Jp.Original, GameServer.En.Original, GameServer.Cn, GameServer.Tw)) {
            server = other

            assertEquals(ExitReason.OtherServer, run().reason, "$other")
        }
        assertEquals(0, taps)
        verify(exactly = 0) { scanner.showing<Any?>(any(), any()) }
    }

    @Test
    fun `what was complete before it broke off is not read again`() {
        every { scanner.read(AccountPart.CraftEssences, any(), any()) } throws ScanException("") andThen Unit
        val first = run()
        assertIs<ExitReason.Unreadable>(first.reason)
        assertEquals(listOf(AccountPart.Servants), first.saved)

        val second = run()
        assertEquals(ExitReason.Done, second.reason)
        assertEquals(listOf(AccountPart.CraftEssences, AccountPart.Items), second.saved)
        verify(exactly = 1) { scanner.readServants(any(), any()) }
    }

    @Test
    fun `another account ends it before the next part`() {
        every { scanner.readServants(any(), any()) } throws OtherAccountException()
        val end = run()

        assertEquals(ExitReason.OtherAccount, end.reason)
        assertEquals(emptyList(), end.saved)
        verify(exactly = 0) { scanner.read(any(), any(), any()) }
    }
}
