package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HsvCrop
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import java.nio.ByteBuffer
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.max
import kotlin.math.min

/**
 * What the row of the next quest says.
 *
 * @param battles that can come now, usually one. Empty if the story goes on without a battle
 * @param phase from 1. `null` if it isn't clear how many battles of the quest are won
 * @param place where in the story that is, as far as the battles tell
 */
class NextQuest(
    val name: String,
    val battles: List<StoryBattle>,
    val phase: Int?,
    /** `null` if there are quests with this name in several chapters */
    val place: StoryBattle.Place? = null,
) {
    override fun toString() = listOfNotNull(name, phase).joinToString(" ")
}

/**
 * Small pictures of all letters in the names of the story quests, from `python -m harness.port_menus letters` in FGAgent.
 *
 * @throws IllegalArgumentException if the file is something else
 */
class QuestLetters(file: ByteArray) {
    /**
     * @param left from the start of the letter to that of its ink, in parts of its size
     * @param ink the width of the ink
     */
    internal class Letter(val picture: GrayImage, val left: Double, val ink: Double, val advance: Double)

    private val letters: Map<Char, Letter>

    init {
        val data = ByteBuffer.wrap(file)
        require(
            file.size > MAGIC.length + 3 && MAGIC.all {
                data.get().toInt() == it.code
            },
        ) { "This is no file with letters" }
        val count = data.short.toInt()
        val height = data.get().toInt() and 0xFF
        letters = (0 until count).associate {
            val char = data.char
            val (left, ink, advance) = List(3) { data.float.toDouble() }
            val width = data.get().toInt()

            char to
                Letter(
                    GrayImage(
                        width,
                        height,
                        FloatArray(width * height) {
                            (data.get().toInt() and 0xFF).toFloat()
                        },
                    ),
                    left,
                    ink,
                    advance,
                )
        }
    }

    internal operator fun get(char: Char) = letters.getValue(char)

    internal fun hasAll(name: String) = name.all { it == ' ' || it in letters }

    /** All of a name in one picture. Only for those that have to be found somewhere, as it can't be squeezed a bit */
    internal fun compose(name: String): GrayImage = names.getOrPut(name) {
        var x = 0.0
        val parts = name.mapNotNull { char ->
            if (char == ' ') {
                x += NameLine.SPACE * NameLine.SIZE
                return@mapNotNull null
            }
            val letter = get(char)
            val left = x + letter.left * NameLine.SIZE
            x += letter.advance * NameLine.SIZE

            left to letter.picture
        }
        val start = parts.first().first
        val places = parts.map { (left, picture) -> (left - start).round() to picture }
        val width = places.maxOf { (left, picture) -> left + picture.width }
        val height = places.first().second.height
        val values = FloatArray(width * height)
        for ((left, picture) in places) {
            for (y in 0 until height) {
                for (i in 0 until picture.width) {
                    val at = y * width + left + i
                    values[at] = max(values[at], picture[i, y])
                }
            }
        }

        GrayImage(width, height, values)
    }

    private val names = ConcurrentHashMap<String, GrayImage>()

    private companion object {
        const val MAGIC = "LTRS"
    }
}

/**
 * Reads which story quest is the next one: its name in the quest list, and how many of its battles are won already.
 *
 * There are only as many names as the story has, so this doesn't read letters: it asks for each name how well it fits, letter
 * by letter. This is a port of `harness/quest_row.py` in FGAgent, and both have to read the same. All screens are the game
 * area at 720p, in color.
 */
class QuestRowReader(private val letters: QuestLetters, battles: List<StoryBattle>) {
    private val quests = battles.groupBy { it.name }

    /**
     * @param at where to tap for the quest
     * @return `null` if it isn't one of those that are known
     */
    fun read(screen: Pixels, at: Location): NextQuest? {
        val row = steady(screen, at) ?: return null
        val names = names(screen, row).ifEmpty { return null }
        val battles = names.flatMap(quests::getValue)
        val phases = battles.map { it.phases }.distinct().singleOrNull()
        val won = phases?.let { won(screen, row, it) }?.takeIf { it < phases }
        val name = names.joinToString(" / ")

        return if (won != null) {
            NextQuest(name, battles.filter { it.phase == won + 1 }, won + 1, place(battles, won + 1))
        } else {
            NextQuest(name, battles, null, place(battles, 1))
        }
    }

    /** That of the last battle up to [phase], as not every phase has one */
    internal fun place(battles: List<StoryBattle>, phase: Int): StoryBattle.Place? {
        if (battles.distinctBy { it.place?.chapter }.size != 1) return null
        val battle = battles.filter { it.phase <= phase }.maxByOrNull { it.phase } ?: battles.minBy { it.phase }

        return battle.place
    }

    /**
     * Where the mark says to tap when it is in the middle of its way, by the line with the name. It swings up and down by a
     * third of the row, and everything else here is measured from where the row is.
     *
     * @return `null` if there is no line
     */
    internal fun steady(screen: Pixels, at: Location): Location? {
        val ink = ink(screen, at, AROUND) ?: return null
        val isUsed = (0..ink.height).map { y -> y < ink.height && (0 until ink.width).any { ink[it, y] >= MIN_INK } }
        val rows = isUsed.indices.filter { isUsed[it] }.ifEmpty { return null }
        val lines = mutableListOf(rows.first()..rows.first())
        for (row in rows.drop(1)) {
            if (row - lines.last().last >
                ROW_GAP
            ) {
                lines += row..row
            } else {
                lines += lines.removeAt(lines.lastIndex).first..row
            }
        }
        // What touches the upper end is a label above the row
        val line = lines.firstOrNull { it.first > 0 && it.count() in ROWS } ?: return null
        val middle = at.y + AROUND.y + (line.first + line.last + 1) / 2.0 / SCRIPT_TO_IMAGE

        return Location(at.x, (middle - NAME.y - NAME.height / 2).round())
    }

    // -- the name ---------------------------------------------------------------------------------

    /** More than one if they look too much alike */
    private fun names(screen: Pixels, at: Location) = best(scores(screen, at))

    /** How well each name fits, the best first */
    internal fun scores(screen: Pixels, at: Location): List<Pair<String, Double>> {
        val part = ink(screen, at, NAME)?.withoutLabel() ?: return emptyList()

        return scores(letters, part, quests.keys)
    }

    /**
     * The quest that was played last has a label so close above its name that the lower end of it can be in view. It begins further to
     * the left than the name, so no name would fit.
     */
    private fun GrayImage.withoutLabel(): GrayImage {
        val end = (0 until height).firstOrNull { y -> (0 until width).none { this[it, y] >= MIN_INK } } ?: return this

        return GrayImage(width, height, FloatArray(width * height) { if (it / width < end) 0f else values[it] })
    }

    /** The letters are white and the row has a strong color, so its darkest channel shows only them. */
    private fun ink(screen: Pixels, at: Location, area: HudArea): GrayImage? {
        val x = ((at.x + area.x) * SCRIPT_TO_IMAGE).round()
        val y = ((at.y + area.y) * SCRIPT_TO_IMAGE).round()
        val left = max(x, 0)
        val top = max(y, 0)
        val width = min(x + (area.width * SCRIPT_TO_IMAGE).round(), screen.width) - left
        val height = min(y + (area.height * SCRIPT_TO_IMAGE).round(), screen.height) - top
        if (width <= 0 || height <= 0) return null

        return GrayImage(
            width,
            height,
            FloatArray(width * height) { i ->
                max((0..2).minOf { c -> screen[left + i % width, top + i / width, c] } - FLOOR, 0).toFloat()
            },
        )
    }

    /** What the rows of all lists have in common */
    internal companion object {
        /** How well each of [names] fits what is written in [part], the best first */
        fun scores(
            letters: QuestLetters,
            part: GrayImage,
            names: Set<String>,
            minInk: Float = MIN_INK,
        ): List<Pair<String, Double>> {
            val lines = names.map(::gap).distinct().associateWith { gap ->
                NameLine.of(letters, part, gap, minInk) ?: return emptyList()
            }

            return names.filter(letters::hasAll).map { it to lines.getValue(gap(it)).score(it) }
                .sortedWith(compareByDescending<Pair<String, Double>> { it.second }.thenByDescending { it.first })
        }

        /** Whom the row can be, of the [scores]. More than one if they look too much alike */
        fun best(scores: List<Pair<String, Double>>): List<String> {
            val best = scores.firstOrNull()?.second ?: return emptyList()

            return scores.filter { (_, score) -> score >= max(MIN_SCORE, best - MIN_LEAD) }.map { it.first }
        }

        /** Where to tap in a row, by the upper left corner of its name on a screen of 1080 pixels */
        fun tap(nameX: Int, nameY: Int) =
            Location((nameX * TO_SCRIPT - NAME.x).round(), (nameY * TO_SCRIPT - NAME.y).round())

        /** How many of the battles are won, or `null` if there are not [total] arrows */
        fun won(screen: Pixels, at: Location, total: Int): Int? {
            val area = HsvCrop(screen, HudArea(at.x + PROGRESS.x, at.y + PROGRESS.y, PROGRESS.width, PROGRESS.height))
            if (area.width <= 0 || area.height <= 0) return null
            val isBlue = area.columns { if (area.h[it] in WON_HUE && area.s[it] >= WON_SATURATION) 1 else 0 }
            val isGray = area.columns {
                if (area.v[it] < DARK &&
                    !(area.h[it] in WON_HUE && area.s[it] >= WON_SATURATION)
                ) {
                    1
                } else {
                    0
                }
            }
            val (won, left) = listOf(isBlue, isGray).map { columns ->
                arrows(columns.map { column -> column.all { it == 1 } })
            }

            return won.size.takeIf {
                it + left.size == min(total, ROOM) &&
                    (won.isEmpty() || left.isEmpty() || won.last() < left.first())
            }
        }

        /** Where they start */
        private fun arrows(columns: List<Boolean>): List<Int> {
            val found = mutableListOf<Int>()
            var start = 0
            for (i in 0..columns.size) {
                if (columns.getOrElse(i) { false }) continue
                if (i - start >= MIN_ARROW) found += start
                start = i + 1
            }

            return found
        }

        /** The widest space inside this name. One has a blank in place of a word: "설령, 그것이       라고 해도". */
        fun gap(name: String): Int {
            val spaces = SPACES.findAll(name).maxOfOrNull { it.value.length } ?: 0

            return max(GAP, (spaces * NameLine.SPACE * NameLine.SIZE).round() + BESIDE)
        }

        private val SPACES = Regex(" +")

        private const val SCRIPT_TO_IMAGE = 0.5
        private const val TO_SCRIPT = 4 / 3.0

        /** In pixels, of the screens here */
        const val HEIGHT = 720

        // From where to tap for the quest, in script coordinates. See [steady]
        private val NAME = HudArea(155.0, -157.0, 706.0, 56.0)

        /** Through the points of the arrows. There is one for each battle of the quest. */
        private val PROGRESS = HudArea(436.0, 10.0, 372.0, 10.0)

        /** Has all of the name wherever the mark is, and the end of a label above it */
        private val AROUND = HudArea(155.0, -175.0, 706.0, 85.0)

        private const val FLOOR = 50
        private const val MIN_INK = NameLine.MIN_INK

        /** Pixels of a line of letters, and of a gap inside of it */
        private val ROWS = 10..25
        private const val ROW_GAP = 3

        /** The widest space inside of a usual name, and how much wider than its spaces a gap may be */
        const val GAP = 27
        private const val BESIDE = 10

        // See `quest_row.py`
        private const val MIN_SCORE = 0.70
        private const val MIN_LEAD = 0.008

        private const val MIN_ARROW = 6

        /** A chest covers the arrows after them. */
        private const val ROOM = 7
        private val WON_HUE = 95..115
        private const val WON_SATURATION = 110
        private const val DARK = 150
    }
}
