package io.github.fate_grand_automata.scripts.fgagent.account

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertSame

/** The scripts tell from the kind of an error what to do, also if it happened on another thread. */
class LaterTest {
    private val error = ScanException("This number cannot be read")

    @Test
    fun `an error in the background comes out as it was`() {
        assertEquals(5, Later { 5 }.value())
        assertSame(error, assertFailsWith<ScanException> { Later<Int> { throw error }.value() })
        assertSame(error, assertFailsWith<ScanException> { Later { Later<Int> { throw error }.value() }.value() })
    }

    @Test
    fun `an error in one of many comes out as it was`() {
        assertEquals((0..99).map { it * 2 }, (0..99).toList().mapAtOnce { it * 2 })
        // Last, so that another thread is likely to have it
        assertSame(
            error,
            assertFailsWith<ScanException> {
                (0..99).toList().mapAtOnce {
                    if (it ==
                        99
                    ) {
                        throw error
                    } else {
                        it
                    }
                }
            },
        )
    }
}
