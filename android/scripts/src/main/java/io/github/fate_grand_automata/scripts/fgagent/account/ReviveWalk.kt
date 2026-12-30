package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.seconds

/**
 * Goes on with a battle of the story that was lost, for one Spirit Vein Stone. The party comes back with full HP and NP, and
 * the enemies stay as they were.
 *
 * The buttons beside it offer the same for Command Spells and Saint Quartz, and they move if there is no such stone. So only
 * the word on the button is tapped, and OK only while the dialog names one stone.
 *
 * @param button the first two letters of the stone, as the rest is the same on the button for Saint Quartz
 * @param question the stone and how many of them, in the dialog. Both are from a screen that is 720 pixels high
 */
class ReviveWalk(private val screen: MenuScreen, button: Pixels, question: Pixels) {
    private val button = MenuLabel(button, AREA_X, BUTTON_Y, MIN_SCORE)
    private val question = MenuLabel(question, AREA_X, QUESTION_Y, MIN_QUESTION_SCORE)

    /** The buttons may still be on their way. */
    fun isOffered(): Boolean {
        repeat(OFFER_LOOKS) { i ->
            if (i > 0) screen.wait(LOOK_WAIT)
            button.find(screen.look())?.let { return !it.isCovered }
        }

        return false
    }

    /** @param onPaid right before the tap that uses the stone. After that nothing is tapped any more */
    fun revive(onPaid: () -> Unit) {
        repeat(LOOKS) {
            val picture = screen.look()
            if (question.find(picture) != null) {
                onPaid()
                screen.tap(ACCEPT)
                return waitForBattle()
            }
            button.find(picture)?.takeUnless { it.isCovered }?.let { screen.tap(it.x, it.y) }
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The question about a Spirit Vein Stone did not come up, so none was used")
    }

    private fun waitForBattle() {
        repeat(BATTLE_LOOKS) {
            screen.wait(LOOK_WAIT)
            val picture = screen.look()
            if (question.find(picture) == null && button.find(picture) == null) return
        }

        throw ScreenLostException("The battle did not go on after a Spirit Vein Stone was used")
    }

    private companion object {
        val AREA_X = 300..1650
        val BUTTON_Y = 405..655
        val QUESTION_Y = 375..525

        /** 1.00 on the button, and at most 0.62 on those beside it and on 494 other screens */
        const val MIN_SCORE = 0.8

        /** 1.00 in the dialog, at most 0.93 with another sign instead of the 1, and 0.66 with another word before it */
        const val MIN_QUESTION_SCORE = 0.95
        val ACCEPT = Point(1320, 640)
        val LOOK_WAIT = 1.seconds
        const val OFFER_LOOKS = 2
        const val LOOKS = 8

        /** It took 1 second. */
        const val BATTLE_LOOKS = 30
    }
}
