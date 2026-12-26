package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport

/** Our own button over the game, which pauses the run. */
interface RunButton {
    /** Whether it goes to the top of the screen, where it covers nothing of the lists of cards */
    var isAside: Boolean

    /** What is being read from the game right now, to show it next to the button. `null` = nothing */
    var scan: ScanReport?

    /** Sizes at the top of a screen that is 1080 pixels high. What is there may not cover the titles of the menus. */
    companion object {
        /** Where the button goes, from the left end. A long screen is one that is longer than 16:9. */
        fun asideX(isLongScreen: Boolean) = if (isLongScreen) 430 else 305

        /** The longest line behind the button that says how far [scan] is */
        fun lineWidth(isLongScreen: Boolean) = if (isLongScreen) 760 else 590
        const val LINE_TEXT = 26
        const val LINE_HEIGHT = 50
    }
}
