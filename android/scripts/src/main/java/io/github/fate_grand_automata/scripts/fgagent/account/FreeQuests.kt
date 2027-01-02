package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.round
import io.github.fate_grand_automata.scripts.hud.toHsv
import io.github.lib_automata.Pixels
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import kotlin.time.Duration.Companion.seconds

/** Something on a map or in a list, which can be told from others by how it looks */
class Look internal constructor(private val picture: GrayImage) {
    private val sample by lazy {
        MatchTemplate(picture.part(EDGE, EDGE, picture.width - 2 * EDGE, picture.height - 2 * EDGE))
    }

    /** Whether it is the same thing. It may be a few pixels off. */
    fun isLike(other: Look) = picture.width == other.picture.width && picture.height == other.picture.height &&
        (sample.findIn(other.picture)?.score ?: 0.0) >= MIN_SCORE

    private companion object {
        const val EDGE = 5

        /** The same place scored 0.87 or more, with a moving light behind it, and others up to 0.70 */
        const val MIN_SCORE = 0.80
    }
}

/**
 * A free quest in the list of a place, with a reward for the first time.
 *
 * @param x where to tap for it, and [y]
 * @param name what is written on it
 */
class FreeQuest(val x: Int, val y: Int, val name: Look, val row: QuestRow)

/**
 * Finds the free quests of the story that were not cleared yet.
 *
 * The game puts an orange number on every chapter and on every place of a map where something is left to do. That can also be
 * the story itself, or an interlude, so the list of the place decides: there a free quest is green and says so, and the label
 * for the reward of the first time goes away with the reward.
 *
 * @param pictures "logo", "first_reward", "clear" and the names of the main records, from a screen that is 720 pixels high
 */
class FreeQuestReader(pictures: Map<String, Pixels>) {
    private val logo = sample(pictures.getValue("logo"))
    private val reward = sample(pictures.getValue("first_reward"))
    private val ribbon = sample(pictures.getValue("clear"))
    private val records = pictures.filterKeys {
        it.startsWith("record")
    }.mapValues { (_, picture) -> Look(sample(picture)) }

    private fun sample(picture: Pixels) = GrayImage.of(picture).let {
        it.resizeCubic((it.width * SAMPLE_SCALE).round(), (it.height * SAMPLE_SCALE).round())
    }

    /** The middle of an orange number */
    data class Badge(val x: Int, val y: Int)

    /** All orange numbers, whatever they are for */
    fun badges(picture: MenuPicture): List<Badge> {
        val screen = picture.screen
        val scale = picture.scale
        val half = (INSIDE * scale).round()
        val sums = orange(screen)
        val rings = RINGS.map { r -> ANGLES.map { (r * scale * cos(it)).round() to (r * scale * sin(it)).round() } }

        class Spot(val x: Int, val y: Int, val ring: Double, val share: Double)
        val spots = mutableListOf<Spot>()
        for (y in half until screen.height - half) {
            for (x in half until screen.width - half) {
                val share = sums.share(x - half, y - half, 2 * half + 1)
                if (share < MIN_ORANGE) continue
                val ring = rings.maxOf { ring -> ring.count { (dx, dy) -> screen.isWhite(x + dx, y + dy) } } /
                    ANGLES.size.toDouble()
                if (ring >= MIN_RING) spots += Spot(x, y, ring, share)
            }
        }

        val best = mutableListOf<Spot>()
        for (spot in spots.sortedWith(compareByDescending<Spot> { it.ring }.thenByDescending { it.share })) {
            if (best.none { abs(it.x - spot.x) + abs(it.y - spot.y) <= APART * scale }) best += spot
        }

        return best.map {
            Badge((it.x / scale).round(), (it.y / scale).round())
        }.sortedWith(compareBy({ it.y }, { it.x }))
    }

    /** How many orange pixels there are in any square, from sums of all pixels above and to the left */
    private class Sums(private val width: Int, private val sums: IntArray) {
        fun share(x: Int, y: Int, size: Int): Double {
            fun at(x: Int, y: Int) = sums[y * (width + 1) + x]

            return (at(x + size, y + size) - at(x, y + size) - at(x + size, y) + at(x, y)) / (size * size).toDouble()
        }
    }

    private fun orange(screen: Pixels): Sums {
        val row = screen.width + 1
        val sums = IntArray(row * (screen.height + 1))
        for (y in 0 until screen.height) {
            var line = 0
            for (x in 0 until screen.width) {
                if (screen.isOrange(x, y)) line++
                sums[(y + 1) * row + x + 1] = sums[y * row + x + 1] + line
            }
        }

        return Sums(screen.width, sums)
    }

    private fun Pixels.isOrange(x: Int, y: Int): Boolean {
        val red = this[x, y, 2]
        // Most of the screen is no orange, which is told faster this way
        if (red < MIN_VALUE || red <= this[x, y, 1] || this[x, y, 1] <= this[x, y, 0]) return false
        val (h, s, _) = toHsv(this[x, y, 0], this[x, y, 1], red)

        return h in HUE && s >= MIN_SATURATION
    }

    private fun Pixels.isWhite(x: Int, y: Int) = x in 0 until width && y in 0 until height &&
        minOf(this[x, y, 0], this[x, y, 1], this[x, y, 2]) >= MIN_WHITE

    /** What stands around the number of a place: its picture, its name and the map behind them */
    fun place(picture: MenuPicture, badge: Badge) = Look(picture.crop(badge.x - 189, badge.y - 18, 249, 207))

    /** Whether the story of the chapter with this number is finished, so that nothing new comes up in it */
    fun isCleared(picture: MenuPicture, badge: Badge): Boolean {
        val area = picture.crop(
            BANNERS.first + picture.stage.shift(Side.Right),
            badge.y + 125,
            BANNERS.last - BANNERS.first,
            80,
        )

        return (ribbon.findFast(area)?.score ?: 0.0) >= MIN_RIBBON
    }

    /** Which main record this is. `null` if it is a new one */
    fun nameOf(record: Look) = records.entries.firstOrNull { it.value.isLike(record) }?.key

    /** The banner of a chapter on the Terminal, without the number */
    fun chapter(picture: MenuPicture, badge: Badge) = Look(picture.crop(badge.x - 660, badge.y + 24, 420, 105))

    /**
     * A free quest in the list of a place.
     *
     * @param x where to tap for it, and [y]
     * @param nameX the upper left corner of the part with its name, and [nameY]
     */
    data class Row(val x: Int, val y: Int, val nameX: Int, val nameY: Int, val hasReward: Boolean)

    /** The free quests with a reward that is still there, from the top */
    fun quests(picture: MenuPicture): List<FreeQuest> = rows(picture).filter { it.hasReward }.map {
        val name = Look(picture.crop(it.nameX, it.nameY, NAME_WIDTH, NAME_HEIGHT))

        FreeQuest(it.x, it.y, name, QuestRow(picture, it.nameX, it.nameY))
    }

    /** All free quests in view, from the top. Those that can't be chosen are darker, and left out. */
    fun rows(picture: MenuPicture): List<Row> {
        val left = LOGO_X.first + picture.stage.shift(Side.Right)
        val area = picture.crop(left, LIST.first, LOGO_X.last - LOGO_X.first, LIST.last - LIST.first)
        val tops = mutableListOf<Pair<Int, Int>>()
        var from = 0
        while (from + ROW <= area.height + ROW / 2) {
            val part = area.part(0, from, area.width, minOf(ROW, area.height - from))
            logo.findFast(part)?.takeIf { it.score >= MIN_LOGO }?.let { match ->
                val at = match.x to from + match.y
                if (tops.none { abs(it.second - at.second) < logo.height }) tops += at
            }
            from += ROW / 2
        }

        return tops.sortedBy { it.second }.mapNotNull { (x, y) ->
            val isBright = area.part(x, y, logo.width, logo.height).brightest() >= MIN_BRIGHT
            val label = picture.crop(
                left + x + REWARD_X,
                LIST.first + y + REWARD_Y,
                reward.width + 24,
                reward.height + 24,
            )
            val hasReward = (reward.findFast(label)?.score ?: 0.0) >= MIN_REWARD

            Row(
                left + x + logo.width / 2,
                LIST.first + y + logo.height / 2,
                left + x + NAME_X,
                LIST.first + y + NAME_Y,
                hasReward,
            ).takeIf { isBright }
        }
    }

    private fun GrayImage.brightest() = values.sortedArray().let { it[(it.size * 0.95).toInt()] }

    internal companion object {
        private const val SAMPLE_SCALE = 1.5

        // From the logo to the name of the quest
        private const val NAME_X = 185
        private const val NAME_Y = -27
        const val NAME_WIDTH = 420
        const val NAME_HEIGHT = 51

        // The number stands on a disc with a white edge
        private const val INSIDE = 20
        private val RINGS = listOf(30.0, 31.5, 33.0)
        private val ANGLES = List(32) { it * 2 * PI / 32 }
        private const val APART = 45
        private val HUE = 4..14
        private const val MIN_SATURATION = 160
        private const val MIN_VALUE = 190
        private const val MIN_WHITE = 170

        // Real ones have 0.74 and 0.81 or more, the letters of campaigns at most 0.54 and 0.59
        private const val MIN_ORANGE = 0.65
        private const val MIN_RING = 0.75

        /** Where the logo of a row can be, and between which heights */
        private val LOGO_X = 960..1155
        private val LIST = 130..1060

        /** From the top of one row to the next, there are 282 pixels. */
        private const val ROW = 240

        // 1.00 and 0.98 on two places
        private const val MIN_LOGO = 0.85
        private const val MIN_REWARD = 0.70

        /** The banners of the chapters, with the ribbon at either end */
        private val BANNERS = 985..1820

        /** 0.98 or more, and up to 0.43 without one */
        private const val MIN_RIBBON = 0.75

        /** 0..255, of the letters */
        private const val MIN_BRIGHT = 190

        // From the logo to the label of the reward, with 12 pixels around it
        private const val REWARD_X = 675
        private const val REWARD_Y = 6
    }
}

/**
 * Finds free quests of the story that were not cleared yet, on the maps of all chapters, and opens them. That costs nothing: AP
 * is spent when the quest starts.
 *
 * @param notes chapters that need not be looked at again
 * @param isOpen whether the support screen is there, or the list that comes instead if there is too little AP
 */
class FreeQuestWalk(
    map: MapScreen,
    menus: MenuFinder,
    private val reader: FreeQuestReader,
    private val chapters: ChapterReader,
    private val notes: ChapterNotes,
    private val log: (String) -> Unit,
    isOpen: () -> Boolean,
) : MapWalk(map, menus, isOpen) {
    /** Places and chapters where nothing is left for us */
    private val donePlaces = mutableListOf<Look>()
    private val doneChapters = mutableListOf<Look>()
    private val doneRecords = mutableListOf<Look>()

    /** Chapters where a quest is left that was not won, or that could not be opened. They are for the next run. */
    private val unfinished = mutableListOf<Look>()

    /** Quests that are not opened again */
    private val left = mutableListOf<Look>()

    /** Whether one of them was seen on this map, or a place on it didn't open */
    private var isLeft = false

    /** The one that was opened last */
    private var quest: Look? = null

    /** Its row, which says which one it is */
    var row: QuestRow? = null
        private set

    /** The chapter whose map is open, if it was opened here */
    private var chapter: Look? = null

    /** Leaves out the quest that was opened last. */
    fun leaveOut() {
        quest?.let { left += it }
        // Its place has to be looked at again only for others
    }

    /**
     * Opens the next one. From a map, it begins with that chapter, and otherwise with the oldest one.
     *
     * @return `false` if there is none left
     */
    fun open(): Boolean {
        repeat(MAX_CHAPTERS) {
            if (here() == Here.Quests) {
                if (openQuest()) return true
                back(Here.Map)
            }
            if (here() == Here.Map) {
                if (searchMap()) return true
                log("Nothing is left on this map")
                // First, because a window over the map looks as if nothing was left on it
                back(Here.Other)
                chapter?.let {
                    doneChapters += it
                    if (isLeft) unfinished += it
                }
                chapter = null
                forgetMap()
            }
            if (!openChapter()) return false
        }

        throw ScreenLostException("There are too many chapters")
    }

    private fun forgetMap() {
        donePlaces.clear()
        isLeft = false
    }

    // -- the quests of a place --------------------------------------------------------------------

    /** Opens one of the list that is on the screen. */
    private fun openQuest(): Boolean {
        var before: Look? = null
        repeat(MAX_PAGES) {
            val picture = shot()
            val (others, new) = reader.quests(picture).partition { quest -> left.any(quest.name::isLike) }
            if (others.isNotEmpty()) isLeft = true
            val found = new.firstOrNull()
            if (found != null) {
                quest = found.name
                row = found.row
                log("Free quest at ${found.x}, ${found.y}")
                start(found.x, found.y)
                return true
            }
            val now = Look(picture.crop(screen.stage.x(Point(1100, 0, Side.Right)), 150, 500, 850))
            if (before?.isLike(now) == true) return false
            before = now
            scrollQuests()
        }

        return false
    }

    // -- the map ----------------------------------------------------------------------------------

    /**
     * Goes over the whole map, from the upper left corner on, and opens every place with a number.
     *
     * @return whether a quest is open now
     */
    private fun searchMap(): Boolean {
        // The map opens where the last quest was, and the next one is often close to it
        if (openPlaces()) return true
        for (i in 0 until MAX_MOVES) if (!move(STEP_X, STEP_Y)) break
        var toLeft = -STEP_X
        repeat(MAX_MOVES) {
            if (openPlaces()) return true
            for (i in 0 until MAX_MOVES) {
                if (!move(toLeft, 0)) break
                if (openPlaces()) return true
            }
            if (!move(0, -STEP_Y)) return false
            toLeft = -toLeft
        }

        return false
    }

    /** Opens the places that are in view, one after the other, until there is a quest. */
    private fun openPlaces(): Boolean {
        repeat(MAX_PLACES) {
            val picture = shot()
            val (badge, look) = reader.badges(picture)
                .filter { isFree(it.x + PLACE_X, it.y + PLACE_Y) && isFree(it.x, it.y) }
                .map { it to reader.place(picture, it) }
                .firstOrNull { (_, look) -> donePlaces.none(look::isLike) } ?: return false
            screen.tap(badge.x + PLACE_X, badge.y + PLACE_Y)
            screen.wait(1.seconds)
            if (appears(listOf(MenuMark.CloseList), FEW_PLACE_LOOKS) != null) {
                if (openQuest()) return true
                back(Here.Map)
            } else {
                isLeft = true
            }
            donePlaces += look
        }

        return false
    }

    // -- the Terminal -----------------------------------------------------------------------------

    /** Opens the map of the oldest chapter that has a number. @return `false` if there is none */
    private fun openChapter(): Boolean {
        repeat(MAX_CHAPTERS) {
            val (badge, look) = findChapter(::recordsWithNumber, doneRecords, goesOn = true, ::nextChapter)
                ?: return false
            if (openMap(badge.y + BANNER_Y) { picture -> numbers(picture).firstOrNull()?.let { it.y + BANNER_Y } }) {
                log("Looking for free quests on a map")
                chapter = look
                forgetMap()

                return true
            }
            log("The banner at ${badge.y} opened no map")
            doneChapters += look
            unfinished += look
        }

        return false
    }

    /** The numbers on the banners in a list, from the top */
    private fun numbers(picture: MenuPicture): List<FreeQuestReader.Badge> {
        // Everything above it is no chapter of the story
        val gate = menus.find(picture, MenuMark.EntryGate)?.y
        val columns = CHAPTERS.first + screen.stage.shift(Side.Right)..CHAPTERS.last + screen.stage.shift(Side.Right)

        return reader.badges(picture)
            .filter { it.x in columns && it.y in CHAPTER_VIEW && (gate == null || it.y > gate) }
    }

    private fun nextChapter(picture: MenuPicture): Pair<FreeQuestReader.Badge, Look>? {
        val names by lazy { chapters.read(picture) }

        return numbers(picture).asReversed()
            .filter { badge ->
                NO_CHAPTERS.none { bannerWord(picture, it, badge.y + BANNER_Y - 60..badge.y + BANNER_Y + 60) != null }
            }
            .map { it to reader.chapter(picture, it) }
            .firstOrNull { (badge, look) ->
                val name = names.entries.firstOrNull { badge.isOn(it.value) }?.key?.toString()
                val isDone = doneChapters.any(look::isLike)
                if (isDone && unfinished.none(look::isLike)) note(picture, badge, name)

                !isDone && !isNoted(picture, badge, name)
            }
    }

    private fun recordsWithNumber(picture: MenuPicture): List<Record> {
        val numbers = numbers(picture)

        return records(picture).filter { record ->
            val badge = numbers.firstOrNull { it.isOn(record.y) } ?: return@filter false
            val name = reader.nameOf(record.look)
            val isDone = doneRecords.any(record.look::isLike)
            // It may be one of its chapters that is unfinished
            if (isDone && unfinished.isEmpty()) note(picture, badge, name)

            !isDone && !isNoted(picture, badge, name)
        }
    }

    private fun FreeQuestReader.Badge.isOn(banner: Int) = abs(y + BANNER_Y - banner) < 40

    /** Remembers that the number is for something else. In a chapter that goes on, the same number could soon be for a free quest. */
    private fun note(picture: MenuPicture, badge: FreeQuestReader.Badge, name: String?) {
        if (name == null || isNoted(picture, badge, name) || !reader.isCleared(picture, badge)) return
        notes.save(name, NumberLook(picture, badge.x, badge.y).code)
        log("Nothing is left in $name")
    }

    private fun isNoted(picture: MenuPicture, badge: FreeQuestReader.Badge, name: String?): Boolean {
        val number = name?.let(notes::get) ?: return false

        return NumberLook(picture, badge.x, badge.y).isLike(number)
    }

    private companion object {
        const val MAX_CHAPTERS = 60
        const val MAX_PAGES = 40
        const val FEW_PLACE_LOOKS = 8
        const val MAX_PLACES = 20

        /** From the number of a place to its middle */
        const val PLACE_X = -78
        const val PLACE_Y = 58

        // How far the map goes at once, less than what is in view and free
        const val STEP_X = 800
        const val STEP_Y = 330

        /** The highest map has 17 such steps. */
        const val MAX_MOVES = 20

        /**
         * Banners that can have a number, but have no map with free quests for Saint Quartz. Those on the globe of the Ordeal Call give
         * something else. Its chapters have banners of their own.
         */
        val NO_CHAPTERS = RECORDS + MenuWord.InterludeBanner + MenuWord.OrdealBanner

        /** From the number of a chapter to its banner */
        const val BANNER_Y = 80
        val CHAPTERS = 1770..1850
        val CHAPTER_VIEW = 150..860
    }
}
