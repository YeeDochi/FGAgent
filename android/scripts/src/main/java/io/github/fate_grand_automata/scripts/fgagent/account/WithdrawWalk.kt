package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.seconds

/**
 * Leaves a battle that was lost, without anything that would revive the party.
 *
 * On that screen, other buttons offer to go on for Command Spells or Saint Quartz, and their dialogs have OK where the one to
 * withdraw has it. So OK is only tapped after Withdraw was tapped here, and only while a dialog lies over that button.
 *
 * It is `_withdraw` of `harness/story_run.py` in FGAgent, with the rules of `harness/policy.py`.
 *
 * @param button what the button says, from a screen that is 720 pixels high
 * @param isLeft whether the game is back in its menus
 */
class WithdrawWalk(private val screen: MenuScreen, button: Pixels, private val isLeft: () -> Boolean) {
    private val sample = GrayImage.of(button).let {
        it.resizeCubic((it.width * SAMPLE_SCALE).round(), (it.height * SAMPLE_SCALE).round())
    }

    /** @param x and [y] its middle, from the left end of the screen. @param isCovered whether it lies under a dialog */
    private class Button(val x: Int, val y: Int, val isCovered: Boolean)

    fun leave() {
        repeat(MAX_TAPS) { tries ->
            val button =
                find(screen.look()) ?: throw ScreenLostException("The button to withdraw is not there any more")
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
        if (find(screen.look())?.isCovered != true) throw ScreenLostException("The dialog to withdraw did not open")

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

    private fun find(picture: MenuPicture): Button? {
        val left = AREA_X.first + picture.stage.shift(Side.Middle)
        val area = picture.crop(left, AREA_Y.first, AREA_X.last - AREA_X.first, AREA_Y.last - AREA_Y.first)
        val match = sample.findFast(area, 1)?.takeIf { it.score >= MIN_SCORE } ?: return null
        val brightness = area.part(match.x, match.y, sample.width, sample.height).mean()

        return Button(
            left + match.x + sample.width / 2,
            AREA_Y.first + match.y + sample.height / 2,
            isCovered = brightness < MIN_IN_FRONT * sample.mean(),
        )
    }

    private companion object {
        const val SAMPLE_SCALE = 1.5
        const val MIN_SCORE = 0.8

        /** Of the brightness of the button. What lies under a dialog has 0.4. */
        const val MIN_IN_FRONT = 0.7

        /** 0..255 */
        const val MIN_BRIGHTNESS = 12.0

        /** The buttons stand elsewhere if there are Command Spells left. */
        val AREA_X = 300..1650
        val AREA_Y = 405..655
        val ACCEPT = Point(1324, 540)
        val CLOSE = Point(952, 855)
        val AFTER_TAP = 1.seconds
        val LOOK_WAIT = 2.seconds
        const val LOOKS = 30
        const val MAX_TAPS = 3
        const val MAX_CLOSES = 3
    }
}
