package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Plays the quest that the player has opened again and again, as often as `battleTimes` of the settings
 * says. It begins at the support list or in the battle.
 *
 * Only the button of the game that starts the same quest again leads to the next one. If that does not come, the run is over: in a
 * list of quests nobody can tell which one it was. It also ends after a defeat, which it leaves on the screen, and after a new Craft
 * Essence or a reward for the first time, if the player wants to see those.
 */
@ScriptScope
class AiFarm @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    help: QuestHelp,
    private val notes: QuestNotes,
) : AiQuests(exitManager, api, parts, help) {
    /** How often the quest was cleared. One can have several battles. */
    private var times = 0

    /** Of the battles, how many belong to those */
    private var counted = 0

    override val isGimmick get() = prefs.isGimmickBattle

    override fun on(screen: Screen): ExitReason? {
        // All that the game has to show is passed first
        when (screen) {
            Screen.CraftEssenceDetails -> if (prefs.stopOnCEGet) stop(ExitReason.NewCraftEssence)

            Screen.Results -> if (prefs.stopOnFirstClearRewards &&
                images[Images.QuestReward] in locations.resultQuestRewardRegion
            ) {
                stop(ExitReason.FirstReward)
            }

            else -> Unit
        }

        return super.on(screen)
    }

    /** The question comes up over the list, which can be there first. */
    override fun openNext(): ExitReason? {
        repeat(LOOKS) {
            if (images[Images.Repeat] in locations.continueRegion) return null
            1.seconds.wait()
        }

        return ExitReason.NotRepeatable
    }

    override fun onRepeat() {
        // The button is still there if the game has missed a tap
        if (battles > counted) {
            counted = battles
            times++
            log("The quest was cleared ${times}x${prefs.battleTimes.takeIf { it > 0 }?.let { " of $it" }.orEmpty()}")
        }
        if (prefs.battleTimes in 1..times) stop(ExitReason.Repeated(times))
        if (isOver) {
            closeRepeat()
        } else {
            notes.again()
            tap(images[Images.Repeat], locations.continueRegion)
            2.seconds.wait()
        }
    }

    private companion object {
        const val LOOKS = 5
    }
}
