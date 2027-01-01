package io.github.fate_grand_automata.scripts.fgagent

import io.github.lib_automata.ExitManager

/**
 * A run through quests outside the main story, one after the other. As in the story, the party model chooses the friend and the party
 * for the enemies of each quest, see [QuestNotes]. The battle model gets to know them too, see [KnownBattles].
 *
 * AP is refilled with as many apples as the player has allowed, and never with Saint Quartz. In the end it takes the rewards of the
 * master missions, if the player wants that.
 */
abstract class AiQuests(exitManager: ExitManager, api: HarnessApi, parts: AiParts, private val help: QuestHelp) :
    AiScript(exitManager, api, parts, Screen.entries.toSet()) {
    /** Why no other quest is started. `null` while there may be one */
    private var end: ExitReason? = null

    protected val isOver get() = end != null

    override val apples get() = help.apples
    override val rewards get() = help.rewards

    override fun firstSetup() = super.firstSetup().copy(waves = emptyList(), field = emptySet())

    override fun on(screen: Screen): ExitReason? {
        when (screen) {
            Screen.OutOfAp -> if (isOver || !help.eat()) {
                stop(ExitReason.OutOfAp)
                help.closeRefill()
            }

            Screen.InventoryFull -> return ExitReason.InventoryFull

            // The end is in the next look, so that the line over the game says what is done then
            Screen.Menu -> if (isOver) {
                help.receiveRewards()
                return end
            } else {
                openNext()?.let(::stop)
            }

            Screen.Repeat -> onRepeat()

            else -> pass(screen)
        }

        return null
    }

    /** From any menu. @return why there is no other quest, or `null` if one was opened */
    protected abstract fun openNext(): ExitReason?

    /** The game asks whether to start the same quest again. */
    protected abstract fun onRepeat()

    /** Another quest is not started. The run ends in the menus. */
    protected fun stop(reason: ExitReason) {
        end = end ?: reason
    }

    override fun activity(screen: Screen) = if (screen == Screen.Menu && isOver &&
        prefs.receivesMissionRewards
    ) {
        RunActivity.Rewards
    } else {
        super.activity(screen)
    }
}
