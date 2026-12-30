package io.github.fate_grand_automata.scripts.fgagent

import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Lets the model play the battle that is on the screen, until it is won or lost. On the support list, it first picks a
 * support and starts the quest.
 */
@ScriptScope
class AiBattle @Inject constructor(exitManager: ExitManager, api: HarnessApi, parts: AiParts) :
    AiScript(
        exitManager,
        api,
        parts,
        setOf(
            Screen.Battle,
            Screen.Defeated,
            Screen.Results,
            Screen.SupportList,
            Screen.PartyRules,
            Screen.AutoParty,
            Screen.AutoPartyDone,
            Screen.Party,
            Screen.Story,
        ),
    ) {
    override val isGimmick get() = prefs.isGimmickBattle

    override val isRehearsal get() = prefs.isRehearsal

    override fun on(screen: Screen): ExitReason? = when (screen) {
        Screen.Results -> ExitReason.Won

        // What the game says about the party
        else -> {
            pass(screen)
            null
        }
    }
}
