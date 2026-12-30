package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * A daily quest in the list.
 *
 * @param level the recommended one. `null` if it isn't certain
 * @param y the upper end of its banner
 * @param className of a training ground, in small letters. `null` if it isn't certain
 */
data class DailyQuest(val kind: Kind, val level: Int?, val y: Int, val className: String? = null) {
    /** @param hues the colour of its banner */
    enum class Kind(internal val hues: IntRange) {
        Embers(0..6),

        /** Gems and pieces */
        Training(33..45),
        Qp(14..30),
    }

    companion object {
        val LEVELS = listOf(5, 10, 25, 40, 60, 80)
        val CLASSES = listOf("saber", "archer", "lancer", "rider", "caster", "assassin", "berserker")
    }
}

/**
 * Reads the list of daily quests. The banner tells the kind by its colour, the class by its icon and the difficulty by the
 * recommended level, so the titles, which change with every campaign, don't matter.
 *
 * @param pictures of the levels, "level_5" and so on, and of the classes, "class_saber" and so on
 */
class DailyQuestReader(pictures: Map<String, Pixels>) {
    private val levels = DailyQuest.LEVELS.map { it to MatchTemplate(GrayImage.of(pictures.getValue("level_$it"))) }
    private val icons = DailyQuest.CLASSES.map { it to GrayImage.of(pictures.getValue("class_$it")) }

    /** The quests whose level is in view, from the top */
    fun read(picture: MenuPicture): List<DailyQuest> = DailyQuest.Kind.entries
        .flatMap { kind ->
            banners(picture, kind).map { top ->
                val className = if (kind == DailyQuest.Kind.Training) className(picture, top) else null
                DailyQuest(kind, level(picture, top), top, className)
            }
        }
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
        val looks = listOf(area, area.moved(1, 0), area.moved(0, 1), area.moved(1, 1))
        val (first, second) = levels.map { (level, sample) -> level to looks.maxOf { sample.findIn(it)?.score ?: 0.0 } }
            .sortedByDescending { it.second }

        return first.first.takeIf { first.second >= MIN_LEVEL && first.second - second.second >= MIN_LEVEL_LEAD }
    }

    /**
     * As it looks half a pixel further [right] or [down], if these are 1. The list may stop between two pixels, and on a longer
     * screen it always is between two of them from the left.
     */
    private fun GrayImage.moved(right: Int, down: Int) = GrayImage(
        width,
        height,
        FloatArray(width * height) { i ->
            val (x, y) = i % width to i / width
            val (left, top) = maxOf(x - right, 0) to maxOf(y - down, 0)

            (this[x, y] + this[left, y] + this[x, top] + this[left, top]) / 4
        },
    )

    private fun className(picture: MenuPicture, top: Int): String? {
        val x = ICON_X.first + picture.stage.shift(Side.Right)
        val area = picture.crop(x, top + ICON_Y.first, ICON_X.last - ICON_X.first, ICON_Y.last - ICON_Y.first)
        val (first, second) = icons.map { (name, sample) -> name to (sample.findFast(area)?.score ?: 0.0) }
            .sortedByDescending { it.second }

        return first.first.takeIf { first.second >= MIN_ICON && first.second - second.second >= MIN_ICON_LEAD }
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

        // 0.99 and 0.58
        val ICON_X = 975..1125
        val ICON_Y = 50..190
        const val MIN_ICON = 0.80
        const val MIN_ICON_LEAD = 0.20
    }
}

/**
 * Finds a quest in the daily quests of the Chaldea Gate and opens it. That costs nothing: AP is spent when it starts.
 *
 * @param isOpen whether the support screen is there, or the list that comes instead if there is too little AP
 */
class DailyWalk(
    screen: MenuScreen,
    menus: MenuFinder,
    private val reader: DailyQuestReader,
    private val isOpen: () -> Boolean,
) : MenuWalk(screen, menus) {
    /** The row that was tapped last, which has the name of the quest */
    var row: QuestRow? = null
        private set

    /**
     * Opens the hardest quest of this kind up to [level].
     *
     * @param className of a training ground, or `null` for any
     * @return `null` if there is none today
     */
    fun open(kind: DailyQuest.Kind, level: Int, className: String? = null): DailyQuest? {
        toDaily()
        val quest = find(kind, level, className) ?: return null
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
     * Scrolls until the quest is in view. In each group they are listed from the easiest to the hardest. The groups are those for
     * embers, the training grounds and those for QP. On some days there are fifty for embers, so the search for all others begins
     * at the end.
     */
    private fun find(kind: DailyQuest.Kind, level: Int, className: String?): DailyQuest? {
        waitFor(MenuMark.TitleDaily)
        val isUp = kind != DailyQuest.Kind.Embers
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
            val picture = shot()
            val quests = reader.read(picture)
            if (quests != reader.read(shot())) {
                // It is still moving
                screen.wait(LOOK_WAIT)
                return@repeat
            }
            val found = quests.filter { it.kind == kind && (className == null || it.className == className) }
            if (found.any { it.level == null }) throw ScreenLostException("The level of a quest cannot be read")
            found.firstOrNull { it.level == level }?.let {
                row = QuestRow(picture, screen.stage.x(Point(NAME_X, 0, Side.Right)), it.y + NAME_Y)
                return it
            }
            easier += found.mapNotNull { it.level }.filter { it < level }
            isSeen = isSeen || found.isNotEmpty()
            // A group stands together, so there are no more of it once something else follows
            val next = if (isUp) quests.firstOrNull() else quests.lastOrNull()
            val isPast = isSeen && next != null && next !in found
            // It may have been scrolled out of view
            if (quests == before || isPast) return easier.maxOrNull()?.let { find(kind, it, className) }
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

        // The name, from the upper end of the banner. It is as in the list of the interludes
        const val NAME_X = 1160
        const val NAME_Y = 18

        // Two banners. More than two and a half are in view
        const val SWIPE_FROM = 850
        const val SWIPE_TO = 330
        val AFTER_SWIPE = 1100.milliseconds
        const val MAX_PAGES = 60
        const val OPEN_LOOKS = 25
    }
}
