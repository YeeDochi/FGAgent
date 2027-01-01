package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.fgagent.growth.Comeback
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Lets the model play the main story from wherever the game is: it finds the next quest, picks a support, plays the battles and
 * skips the talks, one quest after the other.
 *
 * After a battle that was won, it raises servants who are too weak without a friend. After a defeat it withdraws, raises servants or
 * farms for that, and tries again, as far as the player allows. See [StoryComeback].
 *
 * It ends when there is something to decide for the player: a battle is too hard, the AP or the space for new cards have run
 * out, there is no next quest, or that is after the last chapter that the player wants. For AP it eats as many apples as the
 * player has allowed for the story, and never uses Saint Quartz.
 */
@ScriptScope
class AiStory @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    private val parts: AiParts,
    private val menu: StoryMenu,
    private val comeback: StoryComeback,
    private val parties: StoryParties,
    private val help: QuestHelp,
) : AiScript(exitManager, api, parts, Screen.entries.toSet()) {
    /** How many [battles] had begun in the menus the last time */
    private var menuAt: Int? = null

    /** Battles that were won when a quest could be repeated the last time */
    private var repeatable: Int? = null

    private val progress by lazy { StoryProgress(parts.files.storyBattles) }

    /** Where the story was after the last battle that was won, and which one that was */
    private var reached: StoryBattle.Place? = null
    private var won: StoryBattle? = null

    /** After a chapter there is a movie. That of Fuyuki takes 1:57. */
    override val patience get() = super.patience * 3

    /** The waves that somebody has written down are those of another quest. */
    override fun firstSetup() = super.firstSetup().copy(waves = emptyList(), field = emptySet())

    override fun maxVisits(screen: Screen) =
        if (screen == Screen.Menu) maxOf(StoryMenu.LONGEST_WAY, screen.maxVisits) else screen.maxVisits

    override fun on(screen: Screen): ExitReason? {
        when (screen) {
            // Afterwards the game may be back where the quest was chosen, or go on with it
            Screen.OutOfAp -> if (!help.eat(prefs.storyApples)) return ExitReason.OutOfAp

            Screen.InventoryFull -> return ExitReason.InventoryFull

            Screen.Menu -> return onMenu()

            Screen.Repeat -> return onRepeat()

            else -> pass(screen)
        }

        return null
    }

    private fun onMenu(): ExitReason? {
        if (menuAt == battles) comeback.onNotBegun()
        menuAt = battles
        if (comeback.isUnderway) return comeback.prepare()?.let(::reason)
        if (comeback.isGrowing) {
            comeback.grow()
            return null
        }
        // On the way to the next quest. After the last battle of a chapter, that is in the next one
        reached = reached?.let(progress::goOn)

        return when (menu.step()) {
            StoryMenu.Step.Going -> null
            StoryMenu.Step.NoQuest -> ExitReason.NoStoryQuest
            StoryMenu.Step.PastLast -> ExitReason.LastChapterDone(menu.last.orEmpty())
        }
    }

    override fun activity(screen: Screen) = super.activity(screen).let {
        when {
            it != RunActivity.NextQuest -> it
            comeback.isUnderway -> RunActivity.Comeback
            comeback.isGrowing && screen == Screen.Menu -> RunActivity.Growing
            else -> it
        }
    }

    override val apples get() = help.apples
    override val comebacks get() = comeback.report
    override val rewards get() = comeback.rewards

    /** If the quest list doesn't tell, the battle does, and after that what comes next. */
    override val isStory get() = true

    override val place get() = parties.place ?: storyBattle?.takeIf { it != won }?.place ?: reached

    override fun onWin(turns: Int) {
        // A daily quest says nothing about the story
        if (comeback.isUnderway) return
        comeback.onWin(storyBattle, turns)
        reached = place?.let(progress::after)
        won = storyBattle
        parties.forgetPlace()
    }

    override fun revives(last: AiBattleState?) = comeback.revives(storyBattle, last)

    override fun onDefeat() = comeback.onDefeat(storyBattle)?.let(::reason)

    private fun reason(end: Comeback.End) = when (end) {
        Comeback.End.Stays -> ExitReason.Defeated
        Comeback.End.TooHard -> ExitReason.TooHard
        Comeback.End.NotAllowed -> ExitReason.RaisingNotAllowed
        Comeback.End.RaiseFailed -> ExitReason.RaisingFailed
        Comeback.End.NoDailyQuest -> ExitReason.NoDailyQuest
    }

    /** Quests of the story can't be repeated. Two others in a row mean that there is no next one. */
    private fun onRepeat(): ExitReason? {
        if (!closeRepeat()) return null
        // A daily quest that was farmed for the next try
        if (comeback.isUnderway) return null

        val before = repeatable
        repeatable = wins

        return ExitReason.NoStoryQuest.takeIf { before == wins - 1 }
    }
}
