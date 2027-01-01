package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What gets into the file of the account, and what counts as read there */
internal class AccountScannerTest : ScannerTest() {
    @Test
    fun `everybody is read the first time, and then only what changed`() {
        val first = AccountPhone(servants)
        scanner(first).readChanges()
        assertEquals("Origins Level", first.seen.first())
        assertEquals(setOf(AccountPart.Servants), account.readAt.keys)

        val raised = AccountPhone(servants.map { it.copy(level = 90) })
        scanner(raised).readChanges()
        assertEquals("SkillList Level", raised.seen.first())
        assertEquals(mapOf(5 to 90, 77 to 90, 2 to 90), account.servants.associate { it.number to it.level })
    }

    @Test
    fun `a part is saved when it is complete, and one that broke off is not`() {
        val scanner = scanner(AccountPhone(servants), AccountValue.ALL)
        scanner.read(AccountPart.Items, { Account(qp = 5) })
        val read = account.readAt
        assertEquals(setOf(AccountPart.Items), read.keys)

        assertFailsWith<ScanException> { scanner.read(AccountPart.CraftEssences, { throw ScanException("") }) }
        assertEquals(Account(qp = 5, readAt = read, server = "Kr"), saves.single())
        assertNull(button.scan)
    }

    /** The details of the third one don't close any more. Who was read before that is kept, for the next time. */
    @Test
    fun `half of the servants are not taken for all of them`() {
        val phone = AccountPhone(servants, opens = 2)
        val scanner = scanner(phone)
        assertFailsWith<ScreenLostException> {
            scanner.read(AccountPart.Servants, { details { account = it } })
        }
        assertEquals(AccountPhone.At.Lost, phone.at)
        assertTrue(account.servants.any { it.number == 5 && it.level == 90 })
        assertEquals(emptyMap(), account.readAt)

        val next = AccountPhone(servants)
        scanner(next).readChanges()
        assertEquals("Origins Level", next.seen.first())
        assertEquals(3, account.servants.size)
    }

    /** Otherwise everybody would be opened twice, for nothing. */
    @Test
    fun `if nobody's details can be read, the lists are read instead`() {
        val phone = AccountPhone(servants)
        scanner(phone, setOf(AccountValue.RankUps)).readServants()

        assertEquals(mapOf(5 to 90, 77 to 60, 2 to 40), account.servants.associate { it.number to it.level })
        assertEquals(emptyList(), account.unclear)
        assertEquals(setOf(AccountPart.Servants), account.readAt.keys)
        // Nobody knows about the upgrades, so the details are tried again the next time
        assertTrue(account.servants.all { AccountValue.RankUps !in (it.details?.unread ?: emptySet()) })
        assertNull(button.scan)
    }

    @Test
    fun `nothing is saved while the game shows another account`() {
        account = Account(
            listOf(OwnedServant(17, 90, 90), OwnedServant(37, 90, 90)),
            readAt = mapOf(AccountPart.Servants to 1),
        )

        assertFailsWith<OtherAccountException> { scanner(AccountPhone(servants)).readChanges() }
        assertEquals(emptyList(), saves)
    }
}
