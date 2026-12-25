package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Pattern
import io.github.lib_automata.Swiper
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds

/**
 * The way to the next quest of the main story: from the Terminal to the map of its chapter, to the quests of a place, to the
 * quest. All of them are menu screens and have the same mark. This is `_open_story` in `harness/navigator.py` in FGAgent.
 */
@ScriptScope
class StoryMenu @Inject constructor(
    api: IFgoAutomataApi,
    private val hud: BattleHudReader,
    private val swipe: Swiper,
    private val parties: StoryParties,
) : IFgoAutomataApi by api {
    private val reader by lazy {
        val marks = images.loadPictures("marks").mapValues { (_, picture) -> picture.use(Pattern::pixels) }

        StoryMenuReader(marks.getValue("next"), marks.getValue("close_list"), marks.getValue("to_terminal"))
    }

    /** Screens in a row without the mark */
    private var unmarked = 0

    /** Looks in a row at a quest whose name couldn't be read */
    private var unread = 0

    /** One step on this way. @return `false` if there is no next quest */
    fun step(): Boolean {
        val screen = hud.screenshot()
        val quest = reader.nextQuest(screen)
        if (quest != null && quest.y <= LOWEST) {
            unmarked = 0
            val isQuest = reader.wayBack(screen) == StoryMenuReader.WayBack.CloseList
            // The list may still be opening
            if (isQuest && !parties.note(screen, quest) && ++unread < NAME_LOOKS) {
                BETWEEN_LOOKS.wait()
                return true
            }
            if (isQuest && unread >= NAME_LOOKS) parties.warnOfUnknown()
            unread = 0
            quest.click()
            prefs.waitBeforeTurn.wait()
            return true
        }

        unmarked++
        when {
            unmarked > MAX_UNMARKED -> {
                unmarked = 0
                return false
            }

            // The screen may still be opening
            quest == null && unmarked <= LOOKS -> Unit

            quest == null && reader.wayBack(screen) != null -> {
                messages.log(ScriptLog.FgAgent("No quest is marked as the next one here; going back"))
                locations.menuBackClick.click()
            }

            else -> {
                val list = locations.menuSelectQuestClick
                swipe(list.copy(y = SWIPE_FROM), list.copy(y = SWIPE_TO))
            }
        }

        return true
    }

    /** Goes back from a quest list or a map. On other screens it does nothing. */
    fun goBack() {
        if (reader.wayBack(hud.screenshot()) != null) locations.menuBackClick.click()
    }

    private companion object {
        /** What is further down is under the MENU button, or cut off */
        const val LOWEST = 1130

        /**
         * How many screens without the mark to look at again, and after how many to give up. After a quest is cleared, the map
         * takes some seconds to open the way to the next place.
         */
        const val LOOKS = 6
        const val MAX_UNMARKED = 14

        /** How many looks a name gets before the quest is opened without knowing which it is */
        const val NAME_LOOKS = 4
        val BETWEEN_LOOKS = 700.milliseconds

        /** In the list of the Terminal */
        const val SWIPE_FROM = 1050
        const val SWIPE_TO = 650
    }
}
