package io.github.fate_grand_automata.util

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** What the model did in the last runs, for the log in the settings. It is gone when the app is closed. */
object RunLog {
    private const val SIZE = 120
    private val kept = ArrayDeque<String>()

    val lines @Synchronized get() = kept.toList()

    @Synchronized
    fun add(text: String) {
        if (kept.size == SIZE) kept.removeFirst()
        kept += "${SimpleDateFormat("HH:mm:ss", Locale.ROOT).format(Date())} $text"
    }
}
