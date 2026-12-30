package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.InterludeWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Clears the interludes and the Rank Up Quests that are open, for Saint Quartz and for better skills and Noble Phantasms. Which of
 * them are open is up to the game: it takes a bond, an ascension, or a chapter of the story.
 */
@ScriptScope
class AiInterludes @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    parts: AiParts,
    help: QuestHelp,
    private val hunt: InterludeHunt,
) : AiQuestHunt(exitManager, api, parts, help, hunt) {
    override fun none() = ExitReason.NoInterlude(hunt.leftOut)
}

/** What [AiInterludes] does in the menus of the game */
@ScriptScope
class InterludeHunt @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val scanner: AccountScanner,
    private val help: QuestHelp,
    private val notes: QuestNotes,
) : HarnessApi by api,
    QuestHunt {
    private val quests by lazy { InterludeWalk(screen, scanner.readers.menus, help::log, help::isQuestUnderway) }

    val leftOut get() = quests.leftOut

    override fun open() = quests.open().also { if (it) notes.ofServant(quests.row) }
    override fun leaveOut() = quests.leaveOut()
}
