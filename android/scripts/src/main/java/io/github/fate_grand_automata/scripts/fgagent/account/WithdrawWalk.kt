package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.seconds

/**
 * Leaves a battle that was lost, without anything that would revive the party.
 *
 * On that screen, other buttons offer to go on for Command Spells or Saint Quartz, and their dialogs have OK where the one to
 * withdraw has it. So OK is only tapped after Withdraw was tapped here, and only while the dialog has its [title] or lies over
 * that button. With no Command Spells left, the button is higher, and Cancel hides it.
 *
 * @param button what the button says, from a screen that is 720 pixels high
 * @param title of the dialog, from such a screen too. `null` on a server where nobody has seen it
 * @param isLeft whether the game is back in its menus
 */
class WithdrawWalk(
    private val screen: MenuScreen,
    button: Pixels,
    title: Pixels? = null,
    private val isLeft: () -> Boolean,
) {
    private val button = MenuLabel(button, AREA_X, AREA_Y, MIN_SCORE)
    private val question = title?.let { MenuLabel(it, TITLE_X, TITLE_Y, MIN_TITLE_SCORE) }

    fun leave() {
        repeat(MAX_TAPS) { tries ->
            val picture = screen.look()
            if (tries > 0 && picture.asks()) {
                screen.tap(ACCEPT)
                return waitForMenus()
            }
            val button =
                find(picture) ?: throw ScreenLostException("The button to withdraw is not there any more")
            if (button.isCovered) {
                if (tries ==
                    0
                ) {
                    throw ScreenLostException(
                        "Another dialog is open on the screen of the defeat, so nothing is tapped",
                    )
                }

                screen.tap(ACCEPT)
                return waitForMenus()
            }
            screen.tap(button.x, button.y)
            screen.wait(AFTER_TAP)
        }
        val last = screen.look()
        if (!last.asks() &&
            find(last)?.isCovered != true
        ) {
            throw ScreenLostException("The dialog to withdraw did not open")
        }

        screen.tap(ACCEPT)
        waitForMenus()
    }

    /** A message follows, which has to be closed. */
    private fun waitForMenus() {
        var closed = 0
        repeat(LOOKS) {
            screen.wait(LOOK_WAIT)
            if (isLeft()) return
            val picture = screen.look()
            // An almost black screen is loading
            if (closed < MAX_CLOSES && picture.brightness() >= MIN_BRIGHTNESS && find(picture) == null) {
                screen.tap(CLOSE)
                closed++
            }
        }

        throw ScreenLostException("The battle was not left")
    }

    private fun MenuPicture.brightness() = crop(AREA_X.first + stage.shift(Side.Middle), 100, 1300, 880).mean()

    /** Whether this is the dialog to withdraw. The one of the menu in a battle has the same title a little lower. */
    private fun MenuPicture.asks() = question?.find(this) != null

    private fun find(picture: MenuPicture) = button.find(picture)

    private companion object {
        const val MIN_SCORE = 0.8

        /** 0..255 */
        const val MIN_BRIGHTNESS = 12.0

        /** The buttons stand elsewhere if there are Command Spells left. */
        val AREA_X = 300..1650
        val AREA_Y = 405..655
        val TITLE_X = 800..1120
        val TITLE_Y = 190..320

        /** 1.00 and 0.98 in the two dialogs that ask for it, and at most 0.73 on 289 other screens */
        const val MIN_TITLE_SCORE = 0.86
        val ACCEPT = Point(1324, 540)
        val CLOSE = Point(952, 855)
        val AFTER_TAP = 1.seconds
        val LOOK_WAIT = 2.seconds
        const val LOOKS = 30
        const val MAX_TAPS = 3
        const val MAX_CLOSES = 3
    }
}
