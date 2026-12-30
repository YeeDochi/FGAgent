package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalkTest.SummonPhone
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** A question or an animation that doesn't go away. Behind the wrong tap would be a summon. */
class SummonLeaveTest {
    @Test
    fun `a summon screen that can not be left ends it`() {
        for (at in listOf("dialog", "full", "page", "animation")) {
            for (isOnPoints in listOf(true, false)) {
                val phone = SummonPhone(at, animation = 999)
                if (!isOnPoints) phone.banner = 0

                assertFailsWith<ScreenLostException>(at) { phone.walk().leave() }
                assertEquals(at, phone.at)
                assertEquals(emptySet(), phone.taps.toSet() - CLOSE, at)
                assertEquals(emptyList(), phone.rolls, at)
            }
        }
    }

    private companion object {
        /** It leads back, and does nothing while something else is in front. */
        val CLOSE = Point(137, 63)
    }
}
