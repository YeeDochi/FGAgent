package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.ScriptLog
import io.github.fate_grand_automata.scripts.fgagent.account.ChapterReader
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.MenuPicture
import io.github.fate_grand_automata.scripts.fgagent.account.MenuStage
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.Swiper
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds

/**
 * The way to the next quest of the main story: from the Terminal to the map of its chapter, to the quests of a place, to the
 * quest. All of them are menu screens and have the same mark.
 *
 * It doesn't go into a chapter after the one that the player has chosen as the last one. The banners on the Terminal tell that. A
 * quest doesn't always: the first ones of a chapter are often scenes, and nobody knows those by their names.
 */
@ScriptScope
class StoryMenu @Inject constructor(
    api: IFgoAutomataApi,
    private val hud: BattleHudReader,
    private val swipe: Swiper,
    private val parties: StoryParties,
    private val files: AiFiles,
) : IFgoAutomataApi by api {
    enum class Step {
        /** It goes on */
        Going,

        /** There is no next quest */
        NoQuest,

        /** There are only quests in chapters after the [last] one */
        PastLast,
    }

    private val reader by lazy {
        val marks = images.loadPictures("marks").mapValues { (_, picture) -> picture.use(Pattern::pixels) }

        StoryMenuReader(marks.getValue("next"), marks.getValue("close_list"), marks.getValue("to_terminal"))
    }

    private val chapters by lazy { StoryChapters(files.storyBattles) }
    private val menus by lazy { MenuFinder(images.loadPictures("account").pixels()) }
    private val banners by lazy { ChapterReader(images.loadPictures("banners").pixels()) }

    /** The chapter with which the story ends for the player. `null` if it goes on as far as it can */
    val last get() = prefs.storyLastChapter.takeIf { it > 0 }?.let { chapters.nameOf(it) ?: "$it" }

    /** Looks in a row at the Terminal without a banner that is known below the mark */
    private var unnamed = 0

    /** Whether the chapter that is open was chosen on the Terminal, and so isn't after the last one */
    private var isChosen = false

    /** Whether there is a next quest in a chapter after the last one */
    private var isPastLast = false

    /** Whether such a chapter was behind a banner that is not known. Then none of these is opened any more. */
    private var isUnknownPast = false

    /** Steps in a row back to the Terminal */
    private var stepsBack = 0

    /** Screens in a row without the mark */
    private var unmarked = 0

    /** Looks in a row at a quest whose name couldn't be read */
    private var unread = 0

    /** One step on this way */
    fun step(): Step {
        val screen = hud.screenshot()
        val back = reader.wayBack(screen)
        val hasEnd = prefs.storyLastChapter > 0
        // Only the Terminal has no way back
        val isTerminal = hasEnd && back == null && !isAtGlobe(screen)
        if (hasEnd && !isTerminal && !isChosen) return backToTerminal()
        stepsBack = 0

        val marks = reader.nextQuests(screen)
        val chapters = if (hasEnd && back == null && marks.isNotEmpty()) chaptersAt(screen, marks) else emptyMap()
        val open = marks.filterNot { mark ->
            chapters[mark]?.let(::isAfterLast) ?: (isTerminal && isUnknownPast)
        }
        isPastLast = isPastLast || open.size < marks.size
        val inReach = open.filter { it.y <= LOWEST }
        val quest = inReach.find { it in chapters } ?: inReach.firstOrNull() ?: open.firstOrNull()
        if (quest != null && quest.y <= LOWEST) {
            unmarked = 0
            val isQuest = back == StoryMenuReader.WayBack.CloseList
            if (isTerminal && quest !in chapters && ++unnamed < BANNER_LOOKS) {
                BETWEEN_LOOKS.wait()
                return Step.Going
            }
            unnamed = 0
            // The list may still be opening
            if (isQuest && !parties.note(screen, quest) && ++unread < NAME_LOOKS) {
                BETWEEN_LOOKS.wait()
                return Step.Going
            }
            if (isQuest && unread >= NAME_LOOKS) parties.warnOfUnknown()
            unread = 0
            // Some chapters have no picture of their banner
            if (isQuest && parties.place?.let { this.chapters.warOf(it.chapter) }?.let(::isAfterLast) == true) {
                isUnknownPast = true
                isPastLast = true
                return backToTerminal()
            }
            if (isTerminal) {
                isChosen = true
                isPastLast = false
            }
            quest.click()
            prefs.waitBeforeTurn.wait()
            return Step.Going
        }

        unnamed = 0
        unmarked++
        when {
            unmarked > MAX_UNMARKED -> {
                unmarked = 0
                return if (isPastLast) Step.PastLast else Step.NoQuest
            }

            // The screen may still be opening
            quest == null && unmarked <= LOOKS -> Unit

            quest == null && (back != null || isAtGlobe(screen)) -> {
                messages.log(ScriptLog.FgAgent("No quest is marked as the next one here; going back"))
                locations.menuBackClick.click()
            }

            // The Terminal opens at the chapter that was left last. The next quest can also be further up.
            unmarked <= LOOKS + SWIPES_UP -> swipeList(UP_FROM, UP_TO)

            else -> swipeList(DOWN_FROM, DOWN_TO)
        }

        return Step.Going
    }

    /** On the globe of the Ordeal Call or one of its maps. The button at the top left has another label there. */
    private fun isAtGlobe(screen: Pixels) = menus.find(MenuPicture(screen), MenuMark.GoBack) != null

    /** From a map or a quest list whose chapter may be after the last one */
    private fun backToTerminal(): Step {
        isChosen = false
        if (++stepsBack > MAX_STEPS_BACK) return if (isPastLast) Step.PastLast else Step.NoQuest
        messages.log(ScriptLog.FgAgent("Back to the Terminal, to see which chapter is the next one"))
        locations.menuBackClick.click()
        prefs.waitBeforeTurn.wait()

        return Step.Going
    }

    private fun isAfterLast(war: Int) = prefs.storyLastChapter in 1 until war

    /** The numbers of the chapters whose banners are at these [places] on the Terminal, without those that can't be read */
    private fun chaptersAt(screen: Pixels, places: List<Location>): Map<Location, Int> {
        val seen = banners.read(MenuPicture(screen))

        return places.mapNotNull { place ->
            val y = place.y * MenuStage.HEIGHT / SCRIPT_HEIGHT

            seen.minByOrNull { (_, middle) -> abs(middle - y) }
                ?.takeIf { (_, middle) -> abs(middle - y) < BANNER_ROW / 2 }?.let { place to it.key }
        }.toMap()
    }

    private fun swipeList(from: Int, to: Int) {
        val list = locations.menuSelectQuestClick
        swipe(list.copy(y = from), list.copy(y = to))
    }

    /** Goes back from a quest list or a map. On other screens it does nothing. */
    fun goBack() {
        val screen = hud.screenshot()
        if (reader.wayBack(screen) != null || isAtGlobe(screen)) locations.menuBackClick.click()
    }

    companion object {
        /** What is further down is under the MENU button, or cut off */
        private const val LOWEST = 1130

        /**
         * How many screens without the mark to look at again, how often to go up in a list then, and after how many screens to
         * give up. After a quest is cleared, the map takes some seconds to open the way to the next place.
         */
        private const val LOOKS = 6
        private const val SWIPES_UP = 5
        private const val MAX_UNMARKED = 25

        /** How many looks a name gets before the quest is opened without knowing which it is */
        private const val NAME_LOOKS = 4
        private val BETWEEN_LOOKS = 700.milliseconds

        /** The same for the banner of a chapter. It may still be moving */
        private const val BANNER_LOOKS = 3

        /** There are a quest list, a map and sometimes a globe, and a tap can be too early for the game */
        private const val MAX_STEPS_BACK = 10

        /**
         * How many steps there can be without anything but menus: a chapter that turns out to be after the last one is opened, and
         * then the whole Terminal is searched again. Each search, and the way back, has its own end.
         */
        const val LONGEST_WAY = 3 * (MAX_UNMARKED + 1) + BANNER_LOOKS + NAME_LOOKS + MAX_STEPS_BACK

        /** From one banner to the next, on a screen that is 1080 pixels high */
        private const val BANNER_ROW = 252
        private const val SCRIPT_HEIGHT = 1440

        // In the list of the Terminal
        private const val UP_FROM = 450
        private const val UP_TO = 1050
        private const val DOWN_FROM = 1050
        private const val DOWN_TO = 650
    }
}
