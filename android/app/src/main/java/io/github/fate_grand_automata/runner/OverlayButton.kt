package io.github.fate_grand_automata.runner

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.lib_automata.GestureService
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import javax.inject.Inject
import javax.inject.Singleton

/**
 * Keeps the gestures of the run away from the button of the run, which lies over the game: otherwise a tap on something below it
 * would pause the run.
 */
@Singleton
class OverlayButton @Inject constructor() : RunButton {
    /** The window of the button */
    interface Window {
        /** Where it is on the screen */
        val area: Region

        /** Without touches it can't be seen either: Android blocks touches that go through a window. */
        fun letTouchesThrough(isOn: Boolean)
    }

    override var isAside by mutableStateOf(false)
    override var scan by mutableStateOf<ScanReport?>(null)

    /** `null` while there is no button */
    @Volatile
    var window: Window? = null

    /** Whatever the [gestures] touch, it is the game. */
    fun around(gestures: GestureService) = object : GestureService by gestures {
        override fun swipe(start: Location, end: Location) = letThrough(start) { gestures.swipe(start, end) }

        override fun click(location: Location, times: Int) = letThrough(location) { gestures.click(location, times) }
    }

    /** @param start decides who gets the whole gesture */
    private fun letThrough(start: Location, gesture: () -> Unit) {
        val covering = window?.takeIf { start in it.area } ?: return gesture()
        covering.letTouchesThrough(true)
        try {
            Thread.sleep(TAKES_EFFECT_MS)
            gesture()
        } finally {
            covering.letTouchesThrough(false)
        }
    }

    private operator fun Region.contains(at: Location) =
        at.x in x - MARGIN..x + width + MARGIN && at.y in y - MARGIN..y + height + MARGIN

    private companion object {
        /** So long the system needs until a changed window counts */
        const val TAKES_EFFECT_MS = 150L

        /** In pixels of the screen */
        const val MARGIN = 10
    }
}
