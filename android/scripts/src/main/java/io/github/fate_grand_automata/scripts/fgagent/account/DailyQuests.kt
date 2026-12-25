package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * A daily quest in the list.
 *
 * @param level the recommended one. `null` if it isn't certain
 * @param y the upper end of its banner
 */
data class DailyQuest(val kind: Kind, val level: Int?, val y: Int) {
    /** @param hues the colour of its banner */
    enum class Kind(internal val hues: IntRange) {
        Embers(0..6),

        /** Gems and pieces */
        Training(33..45),
        Qp(14..30),
    }

    companion object {
        val LEVELS = listOf(5, 10, 25, 40, 60, 80)
    }
}

/**
 * Reads the list of daily quests. The banner tells the kind by its colour and the difficulty by the recommended level, so the
 * titles, which change with every campaign, don't matter.
 *
 * This is a port of `read_quests` in `harness/daily_quests.py` in FGAgent, without the classes of the training grounds.
 *
 * @param pictures of the levels, "level_5" and so on
 */
class DailyQuestReader(pictures: Map<String, Pixels>) {
    private val levels = DailyQuest.LEVELS.map { it to MatchTemplate(GrayImage.of(pictures.getValue("level_$it"))) }

    /** The quests whose level is in view, from the top */
    fun read(picture: MenuPicture): List<DailyQuest> = DailyQuest.Kind.entries
        .flatMap { kind -> banners(picture, kind).map { DailyQuest(kind, level(picture, it), it) } }
        .sortedBy { it.y }

    /** Upper ends of the banners. In part of the title line the background has the plain colour. */
    private fun banners(picture: MenuPicture, kind: DailyQuest.Kind): List<Int> {
        val screen = picture.screen
        val shift = picture.stage.shift(Side.Right)
        val columns = ((TITLE.first + shift) * picture.scale).toInt()..((TITLE.last + shift) * picture.scale).toInt()
        val isPlain = (0 until screen.height).map { y ->
            columns.count { x ->
                val (h, s, v) = toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])
                h in kind.hues && s > 150 && v > 80
            } > MIN_PLAIN * columns.count()
        }

        // The letters leave gaps in it
        val rows = isPlain.indices.filter { isPlain[it] }
        val parts = mutableListOf<IntRange>()
        for (row in rows) {
            val last = parts.lastOrNull()
            if (last != null && row - last.last - 1 < MAX_GAP * picture.scale) {
                parts[parts.lastIndex] = last.first..row
            } else {
                parts += row..row
            }
        }

        return parts.filter { (it.last - it.first + 1) / picture.scale in HEIGHT }
            .map { (it.first / picture.scale).toInt() }
            .filter { it in VIEW }
    }

    private fun level(picture: MenuPicture, top: Int): Int? {
        val x = LEVEL_X.first + picture.stage.shift(Side.Right)
        val area = picture.crop(x, top + LEVEL_Y.first, LEVEL_X.last - LEVEL_X.first, LEVEL_Y.last - LEVEL_Y.first)
        val (first, second) = levels.map { (level, sample) -> level to (sample.findIn(area)?.score ?: 0.0) }
            .sortedByDescending { it.second }

        return first.first.takeIf { first.second >= MIN_LEVEL && first.second - second.second >= MIN_LEVEL_LEAD }
    }

    private companion object {
        val TITLE = 1480..1679
        const val MIN_PLAIN = 0.35
        const val MAX_GAP = 25

        /** Of the coloured part above the grey one */
        val HEIGHT = 91.0..107.0

        /** Where a banner may start: the level must not be under the title bar or the MENU button. */
        val VIEW = 140..850

        // Only the digits, from the upper end of the banner
        val LEVEL_X = 1714..1776
        val LEVEL_Y = 26..74

        // Right ones score 0.95 or more, and 0.12 more than the next
        const val MIN_LEVEL = 0.88
        const val MIN_LEVEL_LEAD = 0.06
    }
}

/**
 * Finds a quest in the daily quests of the Chaldea Gate and opens it. That costs nothing: AP is spent when it starts.
 *
 * This is a port of `DailyWalk` in `harness/daily_quests.py` in FGAgent.
 *
 * @param isOpen whether the support screen is there, or the list that comes instead if there is too little AP
 */
class DailyWalk(
    screen: MenuScreen,
    menus: MenuFinder,
    private val reader: DailyQuestReader,
    private val isOpen: () -> Boolean,
) : MenuWalk(screen, menus) {
    /**
     * Opens the hardest quest of this kind up to [level].
     *
     * @return `null` if there is none today
     */
    fun open(kind: DailyQuest.Kind, level: Int): DailyQuest? {
        toDaily()
        val quest = find(kind, level) ?: return null
        tap(Point(BANNER_X, quest.y + 50, Side.Right))
        repeat(OPEN_LOOKS) {
            if (isOpen()) return quest
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The quest was tapped, but the support screen did not open")
    }

    private fun toDaily() {
        if (shot().shows(MenuMark.TitleDaily)) return

        toMenu(MenuMark.TitleTerminal, TERMINAL)
        toTop()
        openEntry(MenuMark.EntryGate, MenuMark.TitleTerminal)
        waitFor(MenuMark.TitleGate)
        toTop()
        openEntry(MenuMark.EntryDaily, MenuMark.TitleGate)
    }

    private fun toTop() {
        tap(LIST_TOP)
        screen.wait(1.seconds)
    }

    /**
     * Scrolls until the quest is in view. In each group they are listed from the easiest to the hardest. Those for QP are the
     * last group, and on some days there are fifty others before them, so the search for them begins at the end.
     */
    private fun find(kind: DailyQuest.Kind, level: Int): DailyQuest? {
        waitFor(MenuMark.TitleDaily)
        val isUp = kind == DailyQuest.Kind.Qp
        if (isUp) {
            tap(LIST_END)
            screen.wait(1.seconds)
        } else {
            toTop()
        }
        var before: List<DailyQuest>? = null
        val easier = mutableSetOf<Int>()
        var isSeen = false
        repeat(MAX_PAGES) {
            val quests = reader.read(shot())
            if (quests != reader.read(shot())) {
                // It is still moving
                screen.wait(LOOK_WAIT)
                return@repeat
            }
            val found = quests.filter { it.kind == kind }
            if (found.any { it.level == null }) throw ScreenLostException("The level of a quest cannot be read")
            found.firstOrNull { it.level == level }?.let { return it }
            easier += found.mapNotNull { it.level }.filter { it < level }
            isSeen = isSeen || found.isNotEmpty()
            // A group stands together, so there are no more of it once something else follows
            val next = if (isUp) quests.firstOrNull() else quests.lastOrNull()
            val isPast = isSeen && next != null && next.kind != kind
            // It may have been scrolled out of view
            if (quests == before || isPast) return easier.maxOrNull()?.let { find(kind, it) }
            before = quests
            val x = screen.stage.x(Point(BANNER_X, 0, Side.Right))
            if (isUp) screen.swipe(x, SWIPE_TO, SWIPE_FROM) else screen.swipe(x, SWIPE_FROM, SWIPE_TO)
            screen.wait(AFTER_SWIPE)
        }

        throw ScreenLostException("The list of daily quests has no end")
    }

    private companion object {
        // Both ends of the scroll bar
        val LIST_TOP = Point(1886, 150, Side.Right)
        val LIST_END = Point(1886, 870, Side.Right)
        const val BANNER_X = 1400

        // Two banners. More than two and a half are in view
        const val SWIPE_FROM = 850
        const val SWIPE_TO = 330
        val AFTER_SWIPE = 1100.milliseconds
        const val MAX_PAGES = 60
        const val OPEN_LOOKS = 25
    }
}
