package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Clears daily quests of the Chaldea Gate as often as the player wants, for embers, QP, and gems and pieces. After a defeat it goes
 * on with an easier one, see [DailyPlan].
 *
 * Then it fills the weekly missions, if the player wants that: many of them were brought on by the daily quests already. See
 * [WeeklyRun].
 */
@ScriptScope
class AiDaily @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    help: QuestHelp,
    private val round: DailyRound,
    private val weekly: WeeklyRun,
    private val notes: QuestNotes,
) : AiQuests(exitManager, api, parts, help) {
    private val plan get() = round.plan

    /** Of the battles, how many the plan knows about */
    private var counted = 0

    override fun openNext(): ExitReason? {
        count()
        while (true) {
            val step = plan.next ?: return openForMissions()
            if (round.open(step)) return null
            plan.leaveOut()
        }
    }

    private fun openForMissions(): ExitReason? {
        val givenUp = plan.givenUp.takeIf { plan.isNeeded }
        if (!prefs.daily.fillsWeekly) return ExitReason.DailyDone(givenUp, weekly = null)

        return if (weekly.openNext()) null else ExitReason.DailyDone(givenUp, weekly.left)
    }

    /** To start the same quest again from here saves the way through the menus. */
    override fun onRepeat() {
        val isWeekly = weekly.isUnderway
        count()
        val goesOn = if (isWeekly) weekly.isSameNext else round.isSame(plan.next)
        if (!isOver && goesOn) {
            notes.again()
            tap(images[Images.Repeat], locations.continueRegion)
            2.seconds.wait()
        } else {
            closeRepeat()
        }
    }

    /** Not every end of a battle is on the screen for long enough, so all count that were not lost. */
    private fun count() {
        if (battles > counted) {
            if (weekly.isUnderway) weekly.onWon() else plan.onWon()
        }
        counted = battles
    }

    override fun onDefeat(): ExitReason? {
        counted = battles
        if (weekly.isUnderway) weekly.onLost() else round.onLost()

        return null
    }
}
