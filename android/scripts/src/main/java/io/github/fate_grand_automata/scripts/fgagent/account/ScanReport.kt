package io.github.fate_grand_automata.scripts.fgagent.account

import java.util.Locale
import kotlin.math.roundToInt

/**
 * How far the reading of the account is, for whoever waits for it. A large account takes minutes, and without this nobody can
 * tell whether it still goes on.
 *
 * @param steps how many lists there are to read, 0 = nobody has counted them
 * @param say gets a line for the log
 * @param now a clock in milliseconds
 */
class ScanReport(
    private val steps: Int = 0,
    private val say: (String) -> Unit = {},
    private val now: () -> Long = { System.nanoTime() / 1_000_000 },
) {
    /** @param share of the list, from 0 to 1. `null` if nobody can tell */
    private class Look(val at: Long, val share: Double?)

    private val start = now()
    private var step = 0
    private var isBetween = true
    private var changed = start
    private var pages = 0
    private var cards = 0
    private var unclear = 0
    private var reading = 0L

    /** The first page of the open list, and the last one */
    private var first: Look? = null
    private var last: Look? = null

    private var list = ""

    /** What is going on, e.g. "2/6 서번트 보구 단계" */
    val title
        @Synchronized get() = when {
            !isBetween -> list
            step == 0 -> "목록 여는 중"
            step == steps -> "마무리하는 중"
            steps > 1 -> "다음 목록 여는 중 ($step/$steps)"
            else -> "다음 목록 여는 중"
        }

    /** The way to the next list is over. */
    @Synchronized
    fun begin(what: String) {
        step++
        list = if (steps > 1) "$step/$steps $what" else what
        restart()
        say(list)
    }

    /** The same list again, from its top */
    @Synchronized
    fun restart() {
        isBetween = false
        pages = 0
        cards = 0
        unclear = 0
        reading = 0
        first = null
        last = null
        changed = now()
    }

    /**
     * One more page.
     *
     * @param share how much of the list was on the pages so far
     * @param cards how many there were
     * @param unclear how many of them could not be read yet
     * @param took how many milliseconds it took to read this page
     */
    @Synchronized
    fun read(share: Double?, cards: Int, unclear: Int = 0, took: Long = 0) {
        val look = Look(now(), share?.coerceIn(0.0, 1.0))
        pages++
        this.cards = cards
        this.unclear = unclear
        reading += took
        changed = look.at
        first = first ?: look
        last = look
    }

    /** The end of the list */
    @Synchronized
    fun end() {
        log()
        restart()
        isBetween = true
    }

    /** What became of the open list, for the log */
    @Synchronized
    fun log() {
        val since = first?.at ?: return
        val each = "%.1f".format(Locale.ROOT, reading / 1000.0 / pages)

        say("$list: 화면 ${pages}개에서 ${cards}개, ${clock(now() - since)} (화면마다 읽기 ${each}초)")
    }

    /**
     * The end of the line may be cut off on the screen, so what tells whether it goes on comes first.
     *
     * @param isShort leaves out what doesn't fit on a screen of 16:9
     * @param isOver nothing more will be read
     */
    @Synchronized
    fun text(isShort: Boolean = false, isOver: Boolean = false): String {
        val now = now()
        val still = now - changed
        val percent = last?.share?.let { "${(it * 100).roundToInt()}%" }
        val left = if (isOver || still >= STILL) null else left(now)?.let { "(약 $it 남음)" }

        return listOfNotNull(
            listOfNotNull(title, percent, left).joinToString(" "),
            "${still / 1000}초째 그대로".takeIf { still >= STILL },
            clock(now - start),
            "${cards}개".takeIf { cards > 0 && !isShort },
            "불확실 ${unclear}개".takeIf { unclear > 0 },
        ).joinToString(" · ")
    }

    /** Of the open list, or `null` if there is nothing to tell it from yet */
    val share @Synchronized get() = last?.share

    private fun left(now: Long): String? {
        val (from, to) = (first ?: return null) to (last ?: return null)
        val done = (to.share ?: return null) - (from.share ?: return null)
        if (done < MIN_DONE || to.share >= 1) return null
        val left = (to.at - from.at) * (1 - to.share) / done - (now - to.at)

        return if (left <
            60_000
        ) {
            "${(left / 10_000).roundToInt().coerceAtLeast(1) * 10}초"
        } else {
            "${(left / 60_000).roundToInt()}분"
        }
    }

    private fun clock(time: Long) = "%d:%02d".format(Locale.ROOT, time / 60_000, time / 1000 % 60)

    private companion object {
        /** Nothing takes this long while all is well. */
        const val STILL = 20_000

        /** The share of the list after which the rest of the time can be told */
        const val MIN_DONE = 0.05
    }
}
