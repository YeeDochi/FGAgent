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

/** In a class of its own: every test keeps the pictures of its phones until its process ends. */
internal class ScannerLostTest : ScannerTest() {
    /** On a phone the list was lost after 215 servants and 78 minutes, and nobody was there to start it again. */
    @Test
    fun `it goes on by itself after the list was lost`() {
        val lost = AccountPhone(servants, opens = 2)
        val again = AccountPhone(servants)
        val phone = object : MenuScreen {
            private val now get() = if (app.log.any { "이어서 읽습니다" in it }) again else lost
            override val stage get() = now.stage
            override fun look() = now.look()
            override fun tap(x: Int, y: Int) = now.tap(x, y)
            override fun swipe(x: Int, fromY: Int, toY: Int) = now.swipe(x, fromY, toY)
            override fun wait(duration: kotlin.time.Duration) = Unit
        }
        scanner(phone).readDetails()

        assertEquals(1, app.log.count { "이어서 읽습니다" in it })
        assertEquals(mapOf(5 to 90, 77 to 60, 2 to 40), account.servants.associate { it.number to it.level })
        assertEquals(setOf(AccountPart.Servants), account.readAt.keys)
    }

    /** On a phone only the Craft Essences with four stars were shown, 193 of 710. */
    @Test
    fun `it switches a filter off`() {
        scanner(AccountPhone(servants, isFiltered = true)).readDetails()

        assertEquals(mapOf(5 to 90, 77 to 60, 2 to 40), account.servants.associate { it.number to it.level })
        assertEquals(1, app.log.count { "필터를 초기화" in it })
    }

    /** It took 90 minutes until somebody was told, and nothing of it could be saved. */
    @Test
    fun `it says at once that a filter stays on`() {
        val phone = AccountPhone(servants, isFiltered = true, keepsFilter = true)
        assertFailsWith<FilterException> { scanner(phone).readDetails() }

        assertEquals(emptyList(), saves)
        assertTrue("Details" !in phone.seen.joinToString())
    }
}
