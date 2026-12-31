package io.github.fate_grand_automata.scripts.fgagent.account

import java.util.concurrent.Callable
import java.util.concurrent.ForkJoinPool

/**
 * Does [work] in the background.
 *
 * What it throws comes out of [value] as it was. A Future would wrap it, on some versions of Java more than once, and then nobody
 * would know a [ScanException] any more.
 */
internal class Later<T>(work: () -> T) {
    private val task = ForkJoinPool.commonPool().submit(Callable { runCatching(work) })

    val isReady get() = task.isDone

    /** Waits for it */
    fun value(): T = task.get().getOrThrow()

    fun cancel() {
        task.cancel(true)
    }
}

/**
 * Reads a picture in the background, while the next one shows whether the list stands still. If it does, that is the page, and most
 * of it is read already. The list never goes on before its page is read, so a card that isn't certain can still be looked at again.
 */
internal class EarlyReading<T>(private val read: (MenuPicture) -> T) {
    private var begun: Pair<MenuPicture, Later<T>>? = null

    /** Only the last picture matters. */
    fun begin(picture: MenuPicture) {
        begun?.second?.cancel()
        begun = picture to Later { read(picture) }
    }

    /** Waits for it if it was begun with this very picture */
    fun of(picture: MenuPicture): T {
        val reading = begun?.takeIf { it.first === picture }?.second ?: return read(picture)

        return reading.value()
    }
}
