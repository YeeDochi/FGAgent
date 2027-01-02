package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * Goes over the maps of the chapters and through the quests of their places.
 *
 * Their banners are on the Terminal. Once a part of the story is finished, its chapters move into a list of their own, the main record,
 * which has a banner there. Those of the Ordeal Call lead to a globe first, where the same banner is beside their place.
 *
 * @param isOpen whether the support screen is there, or the list that comes instead if there is too little AP
 */
abstract class MapWalk(private val map: MapScreen, menus: MenuFinder, private val isOpen: () -> Boolean) :
    MenuWalk(map, menus) {
    protected enum class Here { Quests, Map, Other }

    /** The banner of a list with the chapters of a part that is finished. [y] is its middle. */
    protected class Record(val y: Int, val look: Look)

    /** Whether the map belongs to the Ordeal Call. These have another button below the one that leaves them. */
    private var isOrdeal = false

    /** What the Terminal and the open record looked like when a chapter was found there last, to go on from the same place */
    private var terminalList: Look? = null
    private var recordList: Look? = null

    /** The record with the chapter that was found last, if it is in one */
    private var openRecord: Record? = null

    /** The lists of the Chaldea Gate and the main records have the same button as those of a place, but another title. */
    protected fun here(): Here = steady { picture ->
        when {
            LISTS.any { picture.shows(it) } || picture.isRecord() || picture.isGlobe() -> Here.Other

            // Others that open from the menu, like the parties, have the button too
            picture.shows(MenuMark.CloseList) -> if (MenuMark.titles.any {
                    picture.shows(it)
                }
            ) {
                Here.Other
            } else {
                Here.Quests
            }

            isMap(picture) -> Here.Map

            else -> null
        }
    } ?: Here.Other

    private fun isMap(picture: MenuPicture): Boolean {
        val isBesideGlobe = picture.shows(MenuMark.GoBack)
        if (!isBesideGlobe && !picture.shows(MenuMark.ToTerminal)) return false
        isOrdeal = isBesideGlobe

        return true
    }

    private fun MenuPicture.isRecord() = hasTitle(MenuWord.RecordTitle)
    private fun MenuPicture.isGlobe() = hasTitle(MenuWord.OrdealTitle)

    private fun MenuPicture.hasTitle(word: MenuWord) =
        menus.find(this, word, TITLE_ROWS, TITLE_X + stage.shift(Side.Right)..stage.width) != null

    protected fun back(to: Here) {
        repeat(MAX_BACK) {
            tap(CLOSE)
            screen.wait(1.seconds)
            if (here() == to) return
        }

        throw ScreenLostException("The way back to the $to did not open")
    }

    /** Taps a quest in the list of a place. */
    protected fun start(x: Int, y: Int) {
        screen.tap(x, y)
        repeat(OPEN_LOOKS) {
            screen.wait(LOOK_WAIT)
            if (isOpen()) return
        }

        throw ScreenLostException("The quest was tapped, but the support screen did not open")
    }

    protected fun scrollQuests() {
        screen.swipe(screen.stage.x(Point(1400, 0, Side.Right)), 850, 330)
        screen.wait(AFTER_MOVE)
    }

    // -- the chapters -----------------------------------------------------------------------------

    /**
     * Goes over the chapters, from the oldest one on, until [find] has found something. It is on the screen then, either on the Terminal
     * or in a main record.
     *
     * @param records those that may have something, on this part of the Terminal
     * @param done records where nothing was found. They are not opened again.
     * @param goesOn whether there is nothing in the chapters before the one that was found last. If the game still shows the same place
     * of the list, it goes on from there.
     */
    protected fun <T : Any> findChapter(
        records: (MenuPicture) -> List<Record>,
        done: MutableList<Look>,
        goesOn: Boolean = false,
        find: (MenuPicture) -> T?,
    ): T? {
        openRecord?.takeIf { goesOn && isAt(recordList) }?.let { record ->
            overList(isRecord = true, fromEnd = false, find)?.let { return it }
            closeRecord()
            done += record.look
        }
        openRecord = null
        toMenu(MenuMark.TitleTerminal, TERMINAL)

        return overList(isRecord = false, fromEnd = !(goesOn && isAt(terminalList))) { picture ->
            find(picture)?.let { return@overList it }
            for (record in records(picture)) {
                if (done.any(record.look::isLike)) continue
                tapBanner(record.y)
                screen.wait(1.seconds)
                openRecord = record
                overList(isRecord = true, fromEnd = true, find)?.let { return@overList it }
                openRecord = null
                closeRecord()
                done += record.look
            }
            null
        }
    }

    /** Back to the same part of the Terminal */
    private fun closeRecord() {
        if (!shot().shows(MenuMark.TitleTerminal)) tap(CLOSE)
        waitFor(MenuMark.TitleTerminal)
        screen.wait(1.seconds)
    }

    private fun isAt(list: Look?) = list != null && steady { picture -> picture.banners().isLike(list) } == true

    /** The part of a list that is in view, without the numbers */
    private fun MenuPicture.banners() = Look(crop(BANNER_LEFT + stage.shift(Side.Right), 150, BANNER_WIDTH, 700))

    /** The list does not listen while it still opens. Then the gate would be in view, and there is nothing else to look at above it. */
    private fun toEnd(isRecord: Boolean) {
        repeat(MAX_END_TAPS) {
            tap(LIST_END)
            screen.wait(1.seconds)
            if (isRecord || !shot().shows(MenuMark.EntryGate)) return
        }
    }

    private fun <T : Any> overList(isRecord: Boolean, fromEnd: Boolean, find: (MenuPicture) -> T?): T? {
        if (fromEnd) toEnd(isRecord)
        var before: Look? = null
        repeat(MAX_SCROLLS) {
            if (!isRecord) waitFor(MenuMark.TitleTerminal)
            // A record may not have opened
            val picture = if (isRecord) look { it.takeIf { _ -> it.isRecord() } } ?: return null else shot()
            val now = picture.banners()
            if (isRecord) {
                if (before?.isLike(now) == true) return null
                before = now
                recordList = now
            } else {
                terminalList = now
            }
            find(picture)?.let { return it }
            // Everything above the Chaldea Gate is no chapter of the story
            if (!isRecord && picture.shows(MenuMark.EntryGate)) return null
            screen.swipe(screen.stage.x(Point(BANNER_X, 0, Side.Right)), 400, 760)
            screen.wait(AFTER_MOVE)
        }

        return null
    }

    /** The main records on this part of the Terminal, the oldest one first */
    protected fun records(picture: MenuPicture): List<Record> = records(picture, BANNERS).map { y ->
        Record(y, Look(picture.crop(RECORD_X + picture.stage.shift(Side.Right), y - 30, 168, 60)))
    }

    private fun records(picture: MenuPicture, rows: IntRange): List<Int> {
        val y = RECORDS.firstNotNullOfOrNull { bannerWord(picture, it, rows) } ?: return emptyList()

        return records(picture, y + BANNER_HEIGHT / 2..rows.last) + y +
            records(picture, rows.first..y - BANNER_HEIGHT / 2)
    }

    /** The middle of this word on a banner between these [rows], or `null` */
    protected fun bannerWord(picture: MenuPicture, word: MenuWord, rows: IntRange): Int? {
        if (rows.last <= rows.first) return null
        val left = BANNER_LEFT + picture.stage.shift(Side.Right)

        return menus.find(picture, word, rows, left..left + BANNER_WIDTH)?.y
    }

    private fun tapBanner(y: Int) = screen.tap(screen.stage.x(Point(BANNER_X, 0, Side.Right)), y)

    /**
     * Opens the map of a chapter.
     *
     * @param y the middle of its banner
     * @param onGlobe and where it is beside the globe, `null` if that can't be told
     * @return `false` if there is no map, but anything else
     */
    protected fun openMap(y: Int, onGlobe: (MenuPicture) -> Int?): Boolean {
        tapBanner(y)
        screen.wait(2.seconds)
        repeat(OPEN_LOOKS) {
            val picture = shot()
            if (picture.isGlobe()) {
                // From the whole globe, there would be another button
                if (picture.shows(MenuMark.GoBack)) {
                    tapBanner(onGlobe(picture) ?: GLOBE_BANNER_Y)
                    screen.wait(2.seconds)
                }
            } else if (isMap(picture)) {
                // It moves to the last place
                screen.wait(2.seconds)
                return true
            }
            screen.wait(LOOK_WAIT)
        }

        return false
    }

    /** Whether nothing of the game or of this app lies over the map here */
    protected fun isFree(x: Int, y: Int) = x in 20..screen.stage.width - 20 && y in 140..1050 &&
        // The chronicle
        !(isOrdeal && x < 280 + screen.stage.shift(Side.Left) && y < 260) &&
        !(x < 730 + screen.stage.shift(Side.Left) && y > 640) &&
        // The missions
        !(x < 900 + screen.stage.shift(Side.Left) && y > 800) &&
        !(x > 1480 + screen.stage.shift(Side.Right) && y > 850)

    /** @return whether it moved, as it doesn't at its end */
    protected fun move(dx: Int, dy: Int): Boolean {
        val before = screen.look()
        val x = screen.stage.width / 2 - dx / 2
        val y = MIDDLE_Y - dy / 2
        map.drag(x, y, x + dx, y + dy)
        screen.wait(AFTER_MOVE)

        return difference(before, screen.look()) >= MIN_MOVED
    }

    private fun difference(before: MenuPicture, after: MenuPicture): Double {
        val left = screen.stage.width / 2 - 480
        val (a, b) = listOf(before, after).map { it.crop(left, 200, 960, 440).values }

        return a.indices.sumOf { abs(a[it] - b[it]).toDouble() } / a.size
    }

    protected companion object {
        private val LISTS = listOf(
            MenuMark.TitleTerminal,
            MenuMark.TitleGate,
            MenuMark.TitleDaily,
            MenuMark.TitleInterludes,
            MenuMark.TitleRankUps,
        )
        const val MAX_BACK = 4

        /** Of a list with chapters */
        private const val MAX_SCROLLS = 40
        const val OPEN_LOOKS = 25
        const val MIDDLE_Y = 420
        val AFTER_MOVE = 900.milliseconds

        /** A short list shows the gate at its end, too. */
        private const val MAX_END_TAPS = 3

        /** The lower end of the scroll bar */
        private val LIST_END = Point(1886, 870, Side.Right)

        private val TITLE_ROWS = 0..110

        /** The longest Japanese ones begin at 1225, those of "1.5" and of the Ordeal Call. */
        private const val TITLE_X = 1200

        // The banners of the chapters are all at the same place
        private const val BANNER_X = 1395
        private const val BANNER_LEFT = 1035
        private const val BANNER_WIDTH = 720
        private const val BANNER_HEIGHT = 200

        /** Where a banner can be tapped */
        val BANNERS = 170..860

        /** If there is only one beside the globe */
        private const val GLOBE_BANNER_Y = 300

        /** The number of the part, at the end of the name */
        private const val RECORD_X = 1530

        /** The banners of the lists with the chapters of a part that is finished */
        val RECORDS = listOf(MenuWord.RecordBanner, MenuWord.BrightRecordBanner)

        /** 0..255. A map that stays has 6, from the lights that move over it, and one that moves has 40. */
        const val MIN_MOVED = 14.0
    }
}
