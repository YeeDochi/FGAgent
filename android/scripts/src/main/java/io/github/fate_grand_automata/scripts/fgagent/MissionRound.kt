package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.AccountScanner
import io.github.fate_grand_automata.scripts.fgagent.account.ChapterReader
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuestReader
import io.github.fate_grand_automata.scripts.fgagent.account.DailyWalk
import io.github.fate_grand_automata.scripts.fgagent.account.FarmWalk
import io.github.fate_grand_automata.scripts.fgagent.account.FreeQuestReader
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.MissionReader
import io.github.fate_grand_automata.scripts.fgagent.account.MissionWalk
import io.github.fate_grand_automata.scripts.fgagent.account.PlaceReader
import io.github.fate_grand_automata.scripts.fgagent.account.WeeklyMission
import io.github.fate_grand_automata.scripts.fgagent.account.WeeklyReader
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** What [WeeklyRun] does in the menus of the game */
@ScriptScope
class MissionRound @Inject constructor(
    api: HarnessApi,
    private val screen: LiveMenuScreen,
    private val scanner: AccountScanner,
    private val files: AiFiles,
    private val help: QuestHelp,
    private val notes: QuestNotes,
) : HarnessApi by api {
    private val missions by lazy {
        MissionWalk(
            screen,
            scanner.readers.menus,
            MissionReader(scanner.readers.items),
            TouchWords(pictures[Marks.TouchScreen].pixels()),
        )
    }
    private val weekly by lazy {
        WeeklyReader(
            files.missions.letters,
            files.missions.book,
            pictures.folder("missions").pixels(),
            pictures.folder("mission_digits").pixels(),
            MenuFont.of(prefs.gameServer),
        )
    }
    private val daily by lazy {
        DailyWalk(
            screen,
            scanner.readers.menus,
            DailyQuestReader(pictures.folder("daily").pixels()),
            help::isQuestOpen,
        )
    }
    private val maps by lazy {
        FarmWalk(
            screen,
            scanner.readers.menus,
            ChapterReader(pictures.folder("banners").pixels()),
            PlaceReader(files.questLetters),
            FreeQuestReader(pictures.folder("free_quests").pixels()),
            files.missions.atlas,
            help::isQuestOpen,
        )
    }

    /** Those that are open. This looks at the Terminal. */
    val chapters by lazy {
        maps.chapters().also { help.log("Chapters on the Terminal: ${it.sorted().joinToString()}") }
    }

    val plan by lazy {
        MissionPlan(files.missions.book.daily, files.missions.atlas.quests(chapters), prefs.daily.level)
    }

    /** The weekly missions that are still open. `null` if this account has none yet */
    fun read(): List<WeeklyMission>? = missions.weekly(weekly)?.also { found ->
        help.log("Weekly missions that are open: ${found.joinToString { "${it.goal ?: "?"} ${it.done}/${it.wanted}" }}")
    }

    /** @return `false` if this quest isn't there now */
    fun open(quest: FarmQuest): Boolean {
        val isOpen = when (quest) {
            is FarmQuest.Daily -> daily.open(quest.kind, quest.level, quest.className)
                ?.also { notes.daily(it, daily.row) }?.level == quest.level

            is FarmQuest.Free -> maps.open(quest).also { if (it) notes.free(quest) }
        }
        help.log("Quest to farm: ${quest.label}${if (isOpen) "" else " is not there"}")

        return isOpen
    }

    fun onLost(quest: FarmQuest) {
        help.withdraw()
        plan.onLost(quest)
    }
}
