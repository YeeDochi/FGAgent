package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuestReader
import io.github.fate_grand_automata.scripts.fgagent.account.DailyWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** What [AiDaily] does in the menus of the game */
@ScriptScope
class DailyRound @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val scanner: AccountScanner,
    private val help: QuestHelp,
    private val notes: QuestNotes,
) : HarnessApi by api {
    private val quests by lazy {
        val reader = DailyQuestReader(pictures.folder("daily").pixels())
        DailyWalk(screen, scanner.readers.menus, reader, help::isQuestOpen)
    }

    val plan by lazy { DailyPlan(DailyQuest.Kind.entries.associateWith(prefs.daily::get), prefs.daily.level) }

    /** The last one that was opened */
    private var quest: DailyQuest? = null

    /** Opens the hardest one that [step] allows. @return `false` if there is none today */
    fun open(step: DailyPlan.Step): Boolean {
        quest = quests.open(step.kind, step.level)?.also { notes.daily(it, quests.row) }
        help.log("Daily quest: ${step.kind.name} ${quest?.level?.let { "Lv.$it" } ?: "is not there today"}")

        return quest != null
    }

    /** Whether the game would offer the same one again after it was won */
    fun isSame(step: DailyPlan.Step?) = step != null && step.kind == quest?.kind

    fun onLost() {
        help.withdraw()
        plan.onLost(quest?.level)
    }
}
