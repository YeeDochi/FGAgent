package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Lets the model play the battle that is on the screen, until it is won or lost. On the support list, it first picks a
 * support and starts the quest.
 */
@ScriptScope
class AiBattle @Inject constructor(exitManager: ExitManager, api: IFgoAutomataApi, parts: AiParts) :
    AiScript(
        exitManager,
        api,
        parts,
        setOf(Screen.Battle, Screen.Defeated, Screen.Results, Screen.SupportList, Screen.Party, Screen.Story),
    ) {
    /** Only [Screen.Results] are left. */
    override fun on(screen: Screen) = ExitReason.Won
}
