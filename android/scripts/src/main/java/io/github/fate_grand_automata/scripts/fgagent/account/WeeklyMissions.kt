package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.findTops
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlin.math.max
import kotlin.math.min

/** What a master mission asks for */
sealed interface MissionGoal {
    /**
     * To defeat enemies with this trait. @param id of Atlas Academy, or one of `harness/missions.py` for all enemies and for
     * servants who have a trait. @param word what the game calls it
     */
    data class EnemyTrait(val id: Int, val word: String) : MissionGoal

    /** To defeat enemies of these classes. @param word what the game calls them */
    data class EnemyClass(val classes: Set<String>, val word: String) : MissionGoal

    /** To clear quests with a servant in the party who has this trait */
    data class Servant(val id: Int, val word: String) : MissionGoal

    /** To get gems or pieces */
    data object Drops : MissionGoal

    /** To clear all others, so there is nothing to do for it */
    data object All : MissionGoal
}

/**
 * A mission, and what the game counts for it.
 *
 * @param goal `null` if it can't be read, which is so for a sentence that wasn't there before
 * @param wanted 0 if the numbers can't be read
 */
data class WeeklyMission(val goal: MissionGoal?, val wanted: Int, val done: Int) {
    val left get() = max(wanted - done, 0)
    val isDone get() = wanted > 0 && left == 0
}

/**
 * How the missions are written, from `quests/missions.json`, which `python -m harness.missions update` makes.
 *
 * @throws IllegalArgumentException if it is something else
 */
class MissionBook(json: String) {
    @Serializable
    internal class Sentence(val kind: String, val text: String)

    @Serializable
    private class Book(
        val sentences: List<Sentence>,
        val classes: Map<String, String>,
        val traits: Map<String, Int>,
        val daily: List<Daily>,
        val names: Map<String, String> = emptyMap(),
        val size: Double = 27.5,
        val isDark: Boolean = false,
        val start: Double? = null,
    )

    private val book = Json { ignoreUnknownKeys = true }.decodeFromString<Book>(json)
    internal val sentences get() = book.sentences
    internal val classes get() = book.classes
    internal val traits get() = book.traits

    /** What the player reads for a word of the game */
    internal val names get() = book.names

    /** Of the letters, on a screen of 1080 pixels */
    internal val size get() = book.size

    /** Whether the letters are dark and have a white edge. Otherwise they are white and the edge is dark. */
    internal val isDark get() = book.isDark

    /**
     * Where the first letter of every line has its place, from the left end of the part with the sentence, on a screen of 1080
     * pixels. `null` if it is told by the letter itself. That fails for a “「”, which leaves more free than that of the font.
     */
    internal val start get() = book.start

    @Serializable
    internal class Daily(
        val kind: DailyQuest.Kind,
        val className: String?,
        val level: Int,
        val ap: Int,
        val classes: Map<String, Int>,
        val traits: Map<Int, Int>,
        val drops: Map<String, Double> = emptyMap(),
    )

    /** The daily quests that have something for the missions */
    val daily = book.daily.map {
        FarmQuest.Daily(it.kind, it.className, it.level, it.ap, it.classes, it.traits, it.drops)
    }
}

/**
 * Reads what a mission asks for. There are only a few sentences and a few words in them, so this doesn't read letters: it asks
 * how well each of them fits.
 *
 * @param letters of these sentences, from `quests/mission_letters.bin`. They have a dark edge, as on the screen
 */
internal class MissionTextReader(private val letters: QuestLetters, private val book: MissionBook) {
    private class Found(val goal: MissionGoal, val score: Double)

    /**
     * @param text the part with the sentence, at the size that it has on a screen of 720 pixels
     * @param wanted the number in it
     * @return `null` if no sentence fits
     */
    fun read(text: GrayImage, wanted: Int): MissionGoal? {
        val lines = lines(text).ifEmpty { return null }
        val found = book.sentences.mapNotNull { sentence ->
            Reading(lines).read(sentence.kind, sentence.text.replace("{n}", "$wanted"))
        }.sortedByDescending { it.score }
        val best = found.firstOrNull()?.takeIf { it.score >= MIN_SCORE } ?: return null
        val other = found.firstOrNull { it.goal != best.goal }?.score ?: 0.0

        return best.goal.takeIf { best.score - other >= MIN_LEAD }
    }

    private val size = book.size * 2 / 3

    /** How far the dark part of a letter goes beyond the letter */
    private val stroke = if (book.isDark) 0.0 else STROKE

    /** How far below its upper end the picture of a letter begins to be dark. With a dark edge it does at once. */
    private val above = if (book.isDark) 3 else 0

    private class Line(val ink: GrayImage, val left: Double, val right: Double) {
        val fits = HashMap<Pair<Char, Int>, Double>()
    }

    /** Lines of the text, by the dark edges of its letters. They may touch the line below. */
    private fun lines(text: GrayImage): List<Line> {
        val isUsed = (0 until text.height).map { y -> (0 until text.width).count { text[it, y] < DARK } >= MIN_DARK }
        val rows = isUsed.indices.filter { isUsed[it] }.ifEmpty { return emptyList() }
        val count = max(((rows.last() - rows.first() + 1) / LINE.toDouble()).round(), 1)

        return (0 until count).mapNotNull { i ->
            val top = max(rows.first() + i * LINE - AROUND - above, 0)
            val bottom = min(top + CELL + 2 * AROUND, text.height)
            // Without the ends of the letters in the lines above and below
            val own = top + 2 * AROUND until bottom - 2 * AROUND
            val columns = (0 until text.width).filter { x ->
                own.any { text[x, it] < DARK }
            }.ifEmpty { return@mapNotNull null }
            val ink = GrayImage(
                text.width,
                bottom - top,
                text.values.copyOfRange(top * text.width, bottom * text.width),
            )

            Line(ink, columns.first() + stroke, columns.last() + 1 - stroke)
        }
    }

    /** Where the next letter begins */
    private class Place(val line: Int, val x: Double)

    /** @param sum of how well the letters fit, each times its width. All widths together are [ink]. */
    private class Fit(val sum: Double, val ink: Double, val end: Place) {
        val score get() = sum / ink
    }

    private inner class Reading(private val lines: List<Line>) {
        private var at = Place(0, Double.NaN)
        private var sum = 0.0
        private var ink = 0.0

        private fun take(fit: Fit) {
            sum += fit.sum
            ink += fit.ink
            at = fit.end
        }

        fun read(kind: String, sentence: String): Found? {
            val parts = PLACEHOLDER.split(sentence)
            val names = PLACEHOLDER.findAll(sentence).map { it.groupValues[1] }.toList()
            val words = mutableListOf<String>()
            if (parts.first().isNotEmpty()) take(fit(parts.first(), at) ?: return null)
            names.forEachIndexed { i, name ->
                val next = parts[i + 1]
                when (name) {
                    "trait" -> words += choose(book.traits.keys, next) ?: return null

                    "class" -> words += choose(book.classes.keys, next) ?: return null

                    "classes" -> do {
                        words += choose(book.classes.keys, CLOSE) ?: return null
                        val more = fit(AND, at)
                        val goesOn = more != null && more.score > (fit(next.take(AND.length + 1), at)?.score ?: 0.0)
                        if (goesOn) take(more)
                    } while (goesOn && words.size < book.classes.size)

                    // How many servants of a kind have to be in the party
                    else -> choose(PARTY_SIZES, next) ?: return null
                }
                if (next.isNotEmpty()) take(fit(next, at) ?: return null)
            }

            return goal(kind, words)?.let { Found(it, sum / ink) }
        }

        private fun goal(kind: String, words: List<String>): MissionGoal? = when (kind) {
            "EnemyTrait" -> trait(words.single()).let { (id, word) -> MissionGoal.EnemyTrait(id, word) }

            "EnemyServant" -> trait(words.single())
                .let { (id, word) -> MissionGoal.EnemyTrait(SERVANT_WITH + id, "$word 서번트") }

            "Servants" -> MissionGoal.EnemyTrait(SERVANT, "서번트")

            "Anybody" -> MissionGoal.EnemyTrait(ANYBODY, "모든 적")

            "EnemyClass" -> MissionGoal.EnemyClass(words.map(book.classes::getValue).toSet(), words.joinToString("·"))

            "Servant" -> trait(words.single()).let { (id, word) -> MissionGoal.Servant(id, word) }

            "Drops" -> MissionGoal.Drops

            "All" -> MissionGoal.All

            else -> null
        }

        private fun trait(word: String) = book.traits.getValue(word) to (book.names[word] ?: word)

        /** The word that fits best together with the beginning of what comes after it, and goes on behind it */
        private fun choose(words: Collection<String>, next: String): String? {
            val (word, _) = words.mapNotNull { word -> fit(word + next.take(LOOK_AHEAD), at)?.let { word to it.score } }
                .maxByOrNull { it.second } ?: return null
            take(fit(word, at) ?: return null)

            return word
        }

        /** `null` if the text ends before */
        private fun fit(text: String, from: Place): Fit? {
            if (!letters.hasAll(text)) return null
            var line = from.line
            var x = from.x
            var best = DoubleArray(2 * SLACK + 1)
            var total = 0.0
            for (char in text) {
                if (char == ' ') {
                    x += SPACE * size
                    continue
                }
                val letter = letters[char]
                if (x.isNaN()) x = startOf(line, letter)
                if (x + (letter.left + letter.ink / 2) * size > lines[line].right) {
                    if (++line > lines.lastIndex) return null
                    x = startOf(line, letter)
                    best = DoubleArray(best.size) { best.max() }
                }
                val left = (x + letter.left * size).round() - EDGE
                val before = best
                best = DoubleArray(before.size) { i ->
                    (max(i - 1, 0)..min(i + 1, before.size - 1)).maxOf(before::get) +
                        fit(lines[line], char, left + i - SLACK) * letter.ink
                }
                total += letter.ink
                x += letter.advance * size
            }
            if (total == 0.0) return Fit(0.0, 0.0, Place(line, x))

            return Fit(best.max(), total, Place(line, x + best.indices.maxBy { best[it] } - SLACK))
        }

        private fun startOf(line: Int, letter: QuestLetters.Letter) =
            book.start?.let { it * 2 / 3 } ?: (lines[line].left - letter.left * size)

        /** How well a letter fits at [x], at any height */
        private fun fit(line: Line, char: Char, x: Int) = line.fits.getOrPut(char to x) {
            templates.getOrPut(char) { MatchTemplate(letters[char].picture) }.findIn(line.ink, x..x)?.score ?: 0.0
        }
    }

    private val templates = HashMap<Char, MatchTemplate>()

    private companion object {
        val PLACEHOLDER = Regex("""\{(\w+)\}""")
        val PARTY_SIZES = (1..6).map { it.toString() }
        const val CLOSE = "”"
        const val AND = "”, “"

        /** How many letters after a word tell where it ends */
        const val LOOK_AHEAD = 3

        // See `harness/missions.py`. In pixels, and the space in parts of the size
        const val ANYBODY = 0
        const val SERVANT = 1000
        const val SERVANT_WITH = 1_000_000
        const val SPACE = 0.4
        const val EDGE = 3
        const val CELL = 24
        const val STROKE = 1.7

        /** From one line to the next */
        const val LINE = 22

        /** How far the letters may be off, up and down and to the sides */
        const val AROUND = 3
        const val SLACK = 2

        /** 0..255. The ground has 150 or more and the edges of the letters have 40. */
        const val DARK = 80
        const val MIN_DARK = 4

        const val MIN_SCORE = 0.50
        const val MIN_LEAD = 0.08
    }
}

/**
 * Reads how much of a mission is done, such as 7/10 below its bar. The letters stand partly on the bar, which may end behind them,
 * so what is left and right of them is taken away from each row.
 *
 * @param pictures of the digits and "slash" at 720 pixels, without what was behind them
 */
internal class MissionCountReader(
    pictures: Map<String, Pixels>,
    private val look: MenuFont.MissionCounts = MenuFont.KOREAN.missionCounts,
) {
    /** Where there never is a letter */
    private val right = look.width - 7..look.width - 5

    private class Letter(val char: Char, val template: MatchTemplate)

    private val letters = pictures.map { (name, picture) ->
        Letter(if (name == "slash") '/' else name.single(), MatchTemplate(GrayImage.of(picture)))
    }

    /**
     * @param text the part that begins with the bar, at the size that it has on a screen of 720 pixels
     * @return what is done and what is wanted
     */
    fun read(text: GrayImage): Pair<Int, Int>? {
        val grounds = listOf(LEFT, right).map { without(text, it) }
        var x = look.x
        val found = StringBuilder()
        while (x + look.letter + SLACK <= right.first) {
            val (letter, score) = letters.map { it to fit(it, grounds, x) }.maxBy { it.second }
            if (score < MIN_SCORE) break
            found.append(letter.char)
            x += if (letter.char == '/') look.slash else look.letter
        }
        val (done, wanted) = COUNT.matchEntire(found)?.destructured ?: return null

        return (done.toInt() to wanted.toInt()).takeIf { (done, wanted) -> done <= wanted && wanted > 0 }
    }

    private fun fit(letter: Letter, grounds: List<GrayImage>, x: Int) = grounds.maxOf { ground ->
        (-SLACK..SLACK).maxOf { dy ->
            (-SLACK..SLACK).maxOf { dx -> letter.template.scoreAt(ground, x + dx, look.y + dy) }
        }
    }

    private fun without(text: GrayImage, columns: IntRange): GrayImage {
        val ground = (0 until text.height).map { y -> columns.sumOf { text[it, y].toDouble() } / columns.count() }

        return GrayImage(
            text.width,
            text.height,
            FloatArray(text.values.size) { (text.values[it] - ground[it / text.width]).toFloat() },
        )
    }

    companion object {
        /** From the upper end of the label above the bar, and the size, on a screen of 1080 pixels */
        const val DOWN = 27
        const val LEFT_END = 907
        const val HEIGHT = 45

        // Inside of that part, on a screen of 720 pixels
        private const val SLACK = 1

        /** Where there never is a letter */
        private val LEFT = 4..6

        /** Right ones have 0.75, and the ground has up to 0.45. */
        private const val MIN_SCORE = 0.60
        private val COUNT = Regex("""(\d{1,3})/(\d{1,3})""")
    }
}

/**
 * Reads the list of the weekly missions, on the tab that has them.
 *
 * @param pictures "progress", the label above each bar
 * @param digits for the [MissionCountReader]
 */
class WeeklyReader(
    letters: QuestLetters,
    book: MissionBook,
    pictures: Map<String, Pixels>,
    digits: Map<String, Pixels>,
    font: MenuFont = MenuFont.KOREAN,
) {
    private val text = MissionTextReader(letters, book)
    private val counts = MissionCountReader(digits, font.missionCounts)
    private val countsWidth = (font.missionCounts.width * SAMPLE_SCALE).round()
    private val label = GrayImage.of(pictures.getValue("progress"))
        .let { it.resizeCubic((it.width * SAMPLE_SCALE).round(), (it.height * SAMPLE_SCALE).round()) }

    /** All missions in view, from top to bottom. Those that were taken already are at the end of the list. */
    fun read(picture: MenuPicture): List<WeeklyMission> {
        val left = LABEL_X.first + picture.stage.shift(Side.Right)
        val area = picture.crop(left, LIST.first, LABEL_X.last - LABEL_X.first, LIST.last - LIST.first)

        return area.findTops(label, MIN_LABEL, CARD).sorted().map { LIST.first + it }
            .filter { it - TEXT_UP >= LIST.first && it + COUNT_END <= LIST.last }
            .map { mission(picture, it) }
    }

    /** @param top of the label above the bar */
    private fun mission(picture: MenuPicture, top: Int): WeeklyMission {
        val (done, wanted) = MissionCountReader.run {
            counts.read(part(picture, LEFT_END, top + DOWN, countsWidth, HEIGHT))
        } ?: return WeeklyMission(null, 0, 0)

        return WeeklyMission(
            text.read(part(picture, TEXT_X, top - TEXT_UP, TEXT_WIDTH, TEXT_HEIGHT), wanted),
            wanted,
            done,
        )
    }

    /** At the size that it has on a screen of 720 pixels, whatever the real one has */
    private fun part(picture: MenuPicture, x: Int, y: Int, width: Int, height: Int): GrayImage {
        val scale = picture.scale
        val part = GrayImage.of(
            picture.screen,
            ((x + picture.stage.shift(Side.Right)) * scale).round(),
            (y * scale).round(),
            (width * scale).round(),
            (height * scale).round(),
        )

        return part.resizeCubic((width / SAMPLE_SCALE).round(), (height / SAMPLE_SCALE).round())
    }

    private companion object {
        const val SAMPLE_SCALE = 1.5

        /** Between the tabs and the lower end of the screen */
        val LIST = 372..1075

        /** At most so near is one card to the next */
        const val CARD = 180
        val LABEL_X = 905..1105

        /** Right ones have 0.9 */
        const val MIN_LABEL = 0.70

        // From the upper end of the label to that of the sentence, and its place
        const val TEXT_UP = 96
        const val TEXT_X = 905
        const val TEXT_WIDTH = 741
        const val TEXT_HEIGHT = 90

        /** From the upper end of the label to the lower end of the numbers */
        const val COUNT_END = 72
    }
}
