package io.github.fate_grand_automata.accessibility

import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume
import kotlin.time.Duration
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeMark
import kotlin.time.TimeSource

/** What became of a gesture. @param text why it was not done, for the log that the player reads */
internal enum class Answer(val text: String) {
    Done(""),

    /** Nothing was sent at all. */
    Refused("안드로이드가 보내지 않음"),

    /** By another touch, or because the system has nothing that could do it */
    Cancelled("안드로이드가 취소함"),
    Missing("응답 없음"),
}

/**
 * Sends a gesture and waits until Android says what became of it. That answer never comes if the service was cut off in the
 * meantime, and the run would stand still for good.
 *
 * @param send gets what takes the answer. It returns `false` if Android refuses the gesture, and then there is no answer either
 */
internal suspend fun awaitAnswer(limit: Duration, send: (answer: (Boolean) -> Unit) -> Boolean): Answer =
    withTimeoutOrNull(limit) {
        suspendCancellableCoroutine { waiting ->
            if (!send { waiting.resume(if (it) Answer.Done else Answer.Cancelled) }) waiting.resume(Answer.Refused)
        }
    } ?: Answer.Missing

/**
 * Other services that are on, for the log: one of them may touch the screen too.
 *
 * @param enabled the setting of Android, like "one.app/.Service:other.app/.Service"
 */
internal fun otherServices(enabled: String?, own: String) = enabled.orEmpty().split(':')
    .map { it.substringBefore('/').trim() }
    .filter { it.isNotEmpty() && it != own }
    .map { if (it.startsWith(FGA)) "FGA ($it)" else it }
    .distinct()

/** Whether an FGA beside ours may touch the screen, see [otherServices] */
internal fun isFgaOn(enabled: String?, own: String) = otherServices(enabled, own).any { it.startsWith("FGA (") }

/** Ours start with it too, but only one of them is ours. */
private const val FGA = "io.github.fate_grand_automata"

/**
 * Tells a phone that takes none of our touches from a player who touches the screen: that cancels ours too, and many of them in a
 * moment if there are several taps in a row.
 */
internal class Refusals(private val clock: TimeSource = TimeSource.Monotonic) {
    private var since: TimeMark? = null

    /** In a row */
    var count = 0
        private set

    /** @return whether there is no hope left */
    fun add(isDone: Boolean): Boolean {
        if (isDone) {
            count = 0
            since = null
            return false
        }
        count++
        val first = since ?: clock.markNow().also { since = it }

        return count >= MIN_COUNT && first.elapsedNow() >= MIN_TIME
    }

    private companion object {
        const val MIN_COUNT = 6
        val MIN_TIME = 15.seconds
    }
}
