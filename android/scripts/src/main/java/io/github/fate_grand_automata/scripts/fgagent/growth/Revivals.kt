package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.NoAnswerException

/** What [Revivals] needs of the screen of a defeat. */
interface RevivalGame {
    /** Whether the game offers it for a Spirit Vein Stone, and nothing lies over that button */
    fun canRevive(): Boolean

    /**
     * Asks a model whether to go on with this battle.
     *
     * @param left how many stones the player still allows
     * @throws NoAnswerException if there is no valid answer
     */
    fun askRevival(battle: String, left: Int): NextAnswer

    /** Uses one stone. @param onPaid right before the tap that does it */
    fun revive(onPaid: () -> Unit)

    fun log(text: String)
}

/**
 * Goes on with a battle of the story that was lost, for Spirit Vein Stones. A model decides whether it is worth one.
 *
 * Saint Quartz and Command Spells would do the same, but are never used for it.
 *
 * @param most how many the player allows in a run. 0 = none. It is asked again each time
 */
class Revivals(private val most: () -> Int, private val game: RevivalGame) {
    /** Stones that were used in this run */
    var count = 0
        private set

    /** @param battle that was lost, while the screen of that is still there. @return whether it goes on */
    fun goesOn(battle: String): Boolean {
        val left = most() - count
        if (left <= 0 || !game.canRevive()) return false
        val answer = try {
            game.askRevival(battle, left)
        } catch (e: NoAnswerException) {
            game.log("No Spirit Vein Stone is used: ${e.message}")
            return false
        }
        answer.notes.forEach(game::log)
        if (answer.step != NextStep.Revive) return false
        if (answer.note.isNotEmpty()) game.log(answer.note)
        game.log("Lost $battle, and goes on with it for a Spirit Vein Stone, ${count + 1} of ${most()}")
        game.revive { count++ }

        return true
    }
}
