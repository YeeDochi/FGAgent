package io.github.fate_grand_automata.runner

import io.github.lib_automata.GestureService
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class OverlayButtonTest {
    private val done = mutableListOf<String>()
    private val button = OverlayButton()
    private val gestures = button.around(
        object : GestureService {
            override fun swipe(start: Location, end: Location) {
                done += "swipe"
            }

            override fun click(location: Location, times: Int) {
                done += "click $times"
                check(times < 9)
            }

            override fun close() {
                done += "close"
            }
        },
    )

    private fun show() {
        button.window = object : OverlayButton.Window {
            override val area = Region(16, 925, 178, 135)
            override fun letTouchesThrough(isOn: Boolean) {
                done += if (isOn) "through" else "back"
            }
        }
    }

    @Test
    fun `a tap on the button goes to the game below it`() {
        show()
        gestures.click(Location(48, 1008), 3)
        gestures.swipe(Location(100, 1000), Location(100, 300))

        assertEquals(listOf("through", "click 3", "back", "through", "swipe", "back"), done)
    }

    @Test
    fun `the button comes back if the gesture fails`() {
        show()
        assertFailsWith<IllegalStateException> { gestures.click(Location(48, 1008), 9) }

        assertEquals("back", done.last())
    }

    @Test
    fun `other gestures leave it alone`() {
        gestures.click(Location(48, 1008))
        show()
        gestures.click(Location(960, 540))
        gestures.close()

        assertEquals(listOf("click 1", "click 1", "close"), done)
    }
}
