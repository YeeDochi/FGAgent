package io.github.fate_grand_automata.scripts.fgagent

import io.github.lib_automata.ExitManager

/** Finds quests that give something only once, in the menus of the game */
interface QuestHunt {
    /** Opens the next one, from any menu. @return `false` if there is none left */
    fun open(): Boolean

    /** The quest that was opened last is not tried again in this run. The game is in the menus then. */
    fun leaveOut()
}

/**
 * Clears what a [QuestHunt] finds, one quest after the other.
 *
 * A quest that was lost is left out, and one that the game does not start with this party too. The run ends when there are no more,
 * when the AP or the space for new cards have run out, or after [maxDefeats].
 */
abstract class AiQuestHunt(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    private val help: QuestHelp,
    private val hunt: QuestHunt,
) : AiQuests(exitManager, api, parts, help) {
    /** In a row. Only if the easy quests come first: otherwise the next one may be easier, and a new run would begin with the same */
    protected open val maxDefeats = Int.MAX_VALUE

    private var defeats = 0
    private var winsBefore = 0

    /** Why the run is over if there are no more */
    protected abstract fun none(): ExitReason

    override fun openNext() = if (hunt.open()) null else none()

    /** Whether something is still left to do is only seen in the list. */
    override fun onRepeat() {
        closeRepeat()
    }

    override fun onDefeat(): ExitReason? {
        if (wins > winsBefore) defeats = 0
        winsBefore = wins
        help.withdraw()
        hunt.leaveOut()
        if (++defeats >= maxDefeats) stop(ExitReason.TooManyDefeats)

        return null
    }

    override fun onRefused(): ExitReason? {
        log("The game does not start this quest with the party")
        help.leaveParty()
        hunt.leaveOut()

        return null
    }
}
