package io.github.fate_grand_automata.scripts.fgagent

import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Clears the free quests of the story that were not cleared yet, for the Saint Quartz that each of them gives once. It looks for
 * them on the maps of all chapters.
 */
@ScriptScope
class AiFreeQuests @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    help: QuestHelp,
    hunt: FreeQuestHunt,
) : AiQuestHunt(exitManager, api, parts, help, hunt) {
    /** It begins with the oldest chapter. */
    override val maxDefeats = 3

    override fun none() = ExitReason.NoFreeQuest
}
