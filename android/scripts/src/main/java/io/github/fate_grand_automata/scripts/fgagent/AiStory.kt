package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Lets the model play the main story from wherever the game is: it finds the next quest, picks a support, plays the battles and
 * skips the talks, one quest after the other. This is the story mode of `harness/navigator.py` in FGAgent.
 *
 * After a defeat it withdraws, raises servants or farms for that, and tries again, as far as the player allows. See
 * [StoryComeback].
 *
 * It ends when there is something to decide for the player: a battle is too hard, the AP or the space for new cards have run
 * out, or there is no next quest. Apples stay where they are.
 */
@ScriptScope
class AiStory @Inject constructor(
    exitManager: ExitManager,
    api: IFgoAutomataApi,
    parts: AiParts,
    private val menu: StoryMenu,
    private val comeback: StoryComeback,
) : AiScript(exitManager, api, parts, Screen.entries.toSet()) {
    /** Battles that were won when a quest could be repeated the last time */
    private var repeatable: Int? = null

    /** After a chapter there is a movie. That of Fuyuki takes 1:57. */
    override val patience get() = super.patience * 3

    /** The waves that somebody has written down are those of another quest. */
    override fun firstSetup() = super.firstSetup().copy(waves = emptyList(), field = emptySet())

    override fun on(screen: Screen): ExitReason? {
        when (screen) {
            Screen.OutOfAp -> return ExitReason.OutOfAp

            Screen.InventoryFull -> return ExitReason.InventoryFull

            Screen.Menu -> return onMenu()

            Screen.Repeat -> return closeRepeat()

            Screen.Results -> {
                endBattle(isWon = true)
                // The first taps only finish the animations
                locations.resultClick.click(times = 3)
            }

            Screen.Drops -> locations.resultMatRewardsRegion.click()

            Screen.RankUp, Screen.CraftEssence, Screen.Touch -> locations.middleOfScreenClick.click()

            Screen.CraftEssenceDetails -> locations.resultCeRewardCloseClick.click()

            Screen.FriendRequest -> locations.resultFriendRequestRejectClick.click()

            Screen.InterludeEnd -> locations.interludeCloseClick.click()

            // This costs AP and nothing else
            Screen.StartQuestion -> press(Images.StartYes, locations.startYesRegion)

            Screen.Notice -> press(Images.NoticeClose, locations.noticeCloseRegion)

            Screen.News -> press(Images.NewsClose, locations.newsCloseRegion)

            Screen.Help -> press(Images.HelpClose, locations.helpCloseRegion)

            else -> error("$screen is the same in all runs")
        }

        return null
    }

    private fun onMenu() = when {
        comeback.isUnderway -> comeback.prepare()?.let(::reason)
        menu.step() -> null
        else -> ExitReason.NoStoryQuest
    }

    override val comebacks get() = comeback.report

    override fun onDefeat() = comeback.onDefeat(storyBattle)?.let(::reason)

    private fun reason(end: Comeback.End) = when (end) {
        Comeback.End.Stays -> ExitReason.Defeated
        Comeback.End.TooHard -> ExitReason.TooHard
        Comeback.End.NotAllowed -> ExitReason.RaisingNotAllowed
        Comeback.End.RaiseFailed -> ExitReason.RaisingFailed
        Comeback.End.NoDailyQuest -> ExitReason.NoDailyQuest
    }

    private fun press(button: Images, region: Region) {
        tap(button, region)
        2.seconds.wait()
    }

    /** Quests of the story can't be repeated. Two others in a row mean that there is no next one. */
    private fun closeRepeat(): ExitReason? {
        val repeat = locations.continueRegion.find(images[Images.Repeat]) ?: return null
        locations.continueCloseClick(repeat.region).click()
        2.seconds.wait()
        // A daily quest that was farmed for the next try
        if (comeback.isUnderway) return null

        val before = repeatable
        repeatable = wins

        return ExitReason.NoStoryQuest.takeIf { before == wins - 1 }
    }
}
