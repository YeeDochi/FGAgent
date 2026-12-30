package io.github.fate_grand_automata.accessibility

import kotlinx.coroutines.runBlocking
import kotlin.concurrent.thread
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TestTimeSource

class AnswerTest {
    private fun await(send: (answer: (Boolean) -> Unit) -> Boolean) =
        runBlocking { awaitAnswer(300.milliseconds, send) }

    @Test
    fun `what Android says`() {
        for (isDone in listOf(true, false)) {
            val seen = runBlocking {
                awaitAnswer(5.seconds) { answer ->
                    thread {
                        Thread.sleep(20)
                        answer(isDone)
                    }
                    true
                }
            }

            assertEquals(if (isDone) Answer.Done else Answer.Cancelled, seen)
        }
    }

    @Test
    fun `a gesture that is refused has no answer`() = assertEquals(Answer.Refused, await { false })

    /** The service was cut off during the gesture. The run stood still for good then. */
    @Test
    fun `an answer that never comes`() = assertEquals(Answer.Missing, await { true })

    @Test
    fun `an answer that comes too late does no harm`() {
        var late: ((Boolean) -> Unit)? = null

        assertEquals(
            Answer.Missing,
            await {
                late = it
                true
            },
        )
        late!!(true)
    }

    @Test
    fun `other apps that may touch the screen`() {
        val own = "io.github.fate_grand_automata.debug"

        assertEquals(emptyList(), otherServices(null, own))
        assertEquals(emptyList(), otherServices("$own/io.github.app.Tapper", own))
        assertEquals(
            listOf("FGA (io.github.fate_grand_automata)", "other"),
            otherServices("io.github.fate_grand_automata/.Tapper:$own/io.github.app.Tapper:other/.A:other/.B", own),
        )
    }

    @Test
    fun `an FGA beside ours is told from other apps and from ours`() {
        val own = "io.github.fate_grand_automata.test"
        val ours = "$own/io.github.fate_grand_automata.accessibility.TapperService"

        assertEquals(false, isFgaOn(null, own))
        assertEquals(false, isFgaOn("$ours:other/.A", own))
        assertEquals(true, isFgaOn("$ours:io.github.fate_grand_automata/.accessibility.TapperService", own))
    }

    private val clock = TestTimeSource()
    private val refusals = Refusals(clock)

    private fun refuse(times: Int, each: Duration) = List(times) {
        refusals.add(isDone = false).also { clock += each }
    }

    /** That cancels all of our taps that come in this moment. */
    @Test
    fun `the player touches the screen`() = assertFalse(refuse(times = 25, each = 100.milliseconds).any { it })

    @Test
    fun `a phone that takes no touches`() =
        assertEquals(listOf(false, false, false, false, false, true), refuse(times = 6, each = 3.seconds))

    @Test
    fun `one that is done starts it anew`() {
        refuse(times = 5, each = 5.seconds)
        refusals.add(isDone = true)

        assertFalse(refuse(times = 5, each = 5.seconds).any { it })
    }
}
