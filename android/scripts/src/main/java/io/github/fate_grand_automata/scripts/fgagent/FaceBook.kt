package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.AreaAxis
import io.github.lib_automata.Pixels
import java.nio.ByteBuffer
import kotlin.math.max
import kotlin.math.sqrt

/**
 * The faces of all servants, small enough to compare one with every other.
 *
 * `python -m harness.port_menus faces` in FGAgent makes the file. This is a port of `FaceMatcher` in
 * `harness/spirit_list.py`.
 */
class FaceBook(private val data: ByteArray) {
    private val width: Int
    private val height: Int

    /** Bytes of one picture */
    private val size: Int

    /** Collection numbers. A servant has several faces. */
    internal val numbers: IntArray

    /** Mash fights with other skills since the second part of the story. These are her faces from before. */
    private val isFirstForm: BooleanArray

    /** The same, to look whether the file fits to others */
    val places get() = numbers.clone()

    internal val count get() = numbers.size

    /** Rows of the pictures, from the top */
    internal val rows get() = height
    internal val columns get() = width

    init {
        require(data.size > HEADER && data.copyOf(MAGIC.length).decodeToString() == MAGIC) {
            "This is no file with faces"
        }
        val header = ByteBuffer.wrap(data, MAGIC.length, HEADER - MAGIC.length)
        val count = header.short.toInt() and 0xFFFF
        width = header.get().toInt() and 0xFF
        height = header.get().toInt() and 0xFF
        size = width * height * CHANNELS
        require(count > 0 && data.size == HEADER + count * (NUMBER + size)) {
            "The file with the faces is not complete"
        }
        val marks = IntArray(count) { ByteBuffer.wrap(data).getShort(HEADER + it * (NUMBER + size)).toInt() and 0xFFFF }
        numbers = IntArray(count) { marks[it] and FIRST_FORM.inv() }
        isFirstForm = BooleanArray(count) { marks[it] and FIRST_FORM != 0 }
    }

    /** For [io.github.fate_grand_automata.scripts.ai.ServantTables.find] */
    internal fun name(face: Int) = if (isFirstForm[face]) "mash_base" else numbers[face].toString()

    /** @param i which of the values, that are blue, green and red from the upper left corner on */
    internal fun value(face: Int, i: Int) = (data[start(face) + i].toInt() and 0xFF).toFloat()

    private val all = Comparison(IntArray(size) { it })

    /** About a seventh of the pixels, spread over the whole picture */
    private val some =
        Comparison(IntArray(size / SPARSE) { it / CHANNELS * CHANNELS * SPARSE + it % CHANNELS }, isPacked = true)

    /** The same without some rows. The first are the rows, the second all of their pixels and the third some of them. */
    private var uncovered: Triple<List<Int>, Comparison, Comparison>? = null

    @Synchronized
    private fun without(covered: ClosedRange<Double>): Pair<Comparison, Comparison> {
        // A row counts if no part of it is covered
        val open = (0 until height).filter {
            (it + 1.0) / height <= covered.start ||
                it.toDouble() / height >= covered.endInclusive
        }
        uncovered?.takeIf { it.first == open }?.let { return it.second to it.third }
        val at = IntArray(open.size * width * CHANNELS) {
            open[it / (width * CHANNELS)] * width * CHANNELS +
                it % (width * CHANNELS)
        }
        val few = IntArray(at.size / SPARSE) { at[it / CHANNELS * CHANNELS * SPARSE + it % CHANNELS] }

        return (Comparison(at) to Comparison(few, isPacked = true)).also { (all, some) ->
            uncovered =
                Triple(open, all, some)
        }
    }

    /**
     * Correlates the pixels [at] of a picture with those of the faces.
     *
     * @param isPacked keeps a copy of only these pixels, which is much faster to go through
     */
    private inner class Comparison(private val at: IntArray, isPacked: Boolean = false) {
        private val packed =
            if (isPacked) ByteArray(numbers.size * at.size) { data[start(it / at.size) + at[it % at.size]] } else null
        private val norms = FloatArray(numbers.size) { face ->
            val start = start(face)
            var sum = 0.0
            var squares = 0.0
            for (i in at) {
                val value = (data[start + i].toInt() and 0xFF).toDouble()
                sum += value
                squares += value * value
            }

            sqrt(squares - sum * sum / at.size).toFloat()
        }

        /** @param faces which of them. The others get the lowest score there is. */
        fun scores(picture: FloatArray, faces: IntArray? = null): FloatArray {
            val mean = at.sumOf { picture[it].toDouble() } / at.size
            val norm = sqrt(at.sumOf { (picture[it] - mean) * (picture[it] - mean) }) + 1e-6
            val kernel = FloatArray(at.size) { ((picture[at[it]] - mean) / norm).toFloat() }
            if (faces == null) return FloatArray(numbers.size) { score(kernel, it) }

            return FloatArray(numbers.size) { -1f }.also { scores ->
                for (face in faces) scores[face] = score(kernel, face)
            }
        }

        private fun score(kernel: FloatArray, face: Int): Float {
            var product = 0f
            if (packed != null) {
                val start = face * kernel.size
                for (i in kernel.indices) product += (packed[start + i].toInt() and 0xFF) * kernel[i]
            } else {
                val start = start(face)
                for (i in kernel.indices) product += (data[start + at[i]].toInt() and 0xFF) * kernel[i]
            }

            return product / (norms[face] + 1e-6f)
        }
    }

    /**
     * These faces and those of [more], which come after them. Both files need pictures of the same size.
     *
     * @param numberOf the number that a face of [more] gets instead of its own, `null` = it is left out
     */
    fun plus(more: FaceBook, numberOf: (number: Int) -> Int? = { it }): FaceBook {
        require(more.width == width && more.height == height) { "The faces have another size" }
        val added = more.numbers.indices.mapNotNull { face -> numberOf(more.numbers[face])?.let { face to it } }
        val total = count + added.size
        require(total <= 0xFFFF) { "There are too many faces" }
        val all = ByteBuffer.allocate(HEADER + total * (NUMBER + size))
        all.put(data, 0, MAGIC.length).putShort(total.toShort()).put(width.toByte()).put(height.toByte())
        all.put(data, HEADER, data.size - HEADER)
        for ((face, number) in added) {
            all.putShort((if (more.isFirstForm[face]) number or FIRST_FORM else number).toShort())
            all.put(more.data, more.start(face), size)
        }

        return FaceBook(all.array())
    }

    private fun start(face: Int) = HEADER + face * (NUMBER + size) + NUMBER

    /** A part of the screen in pixels, with fractions */
    class Area(val left: Double, val top: Double, val width: Double, val height: Double)

    /**
     * @param name of the servant who looks the most like it, see [name]
     * @param number the collection number of the same one
     * @param lead by how much the best other servant scores less
     * @param area the index of the area that shows the face the best
     */
    class Match(val name: String, val number: Int, val score: Double, val lead: Double, val area: Int)

    /**
     * Whose face is in one of [areas], which are guesses for the same face.
     *
     * @param covered the part of its height that something else covers, from 0 to 1
     * @param areClose whether all areas are at most a pixel away from the one in the middle of the list. Then nobody has to be
     * looked for in the others who looks quite different there.
     */
    fun find(
        screen: Pixels,
        areas: List<Area>,
        covered: ClosedRange<Double>? = null,
        areClose: Boolean = false,
    ): Match {
        val (all, some) = if (covered == null) all to some else without(covered)
        val pictures = areas.map { picture(screen, it) }
        val middle = pictures.size / 2
        val first = if (areClose) some.scores(pictures[middle]) else null
        val likely = first?.highest(CLOSE_FACES)?.toIntArray()
        val rough = pictures.mapIndexed { i, picture ->
            if (first != null && i == middle) first else some.scores(picture, likely)
        }
        val best = rough.indices.sortedByDescending { rough[it].max() }.take(CLOSER_LOOKS)
        // Somebody who looks this much different with some of the pixels is not among the best two with all of them
        val worth = best.flatMap { look -> rough[look].highest(CLOSER_FACES) }.distinct().toIntArray()
        val scores = best.map { all.scores(pictures[it], worth) }

        val look = scores.indices.maxBy { scores[it].max() }
        val face = numbers.indices.maxBy { scores[look][it] }
        val other = scores.maxOf { of -> numbers.indices.maxOf { if (numbers[it] == numbers[face]) -1f else of[it] } }
        val score = scores[look][face].toDouble()

        return Match(name(face), numbers[face], score, score - other, best[look])
    }

    private fun FloatArray.highest(count: Int): List<Int> {
        val least = sortedArray().let { it[max(size - count, 0)] }

        return indices.filter { this[it] >= least }
    }

    private fun picture(screen: Pixels, area: Area): FloatArray {
        val columns = AreaAxis(width, area.left, area.width / width, screen.width)
        val rows = AreaAxis(height, area.top, area.height / height, screen.height)

        return FloatArray(size) { i ->
            val cell = i / CHANNELS
            rows.mean(cell / width) { y ->
                columns.mean(cell % width) { x -> screen[x, y, i % CHANNELS].toDouble() }
            }.toFloat()
        }
    }

    internal companion object {
        /** Blue, green and red */
        const val CHANNELS = 3

        private const val MAGIC = "FACE"
        private const val HEADER = 8

        /** Bytes of the collection number before each picture */
        private const val NUMBER = 2

        private const val FIRST_FORM = 0x8000
        private const val SPARSE = 7

        /** How many areas are compared with all pixels */
        private const val CLOSER_LOOKS = 3

        /** How many faces are compared with all pixels, for each of these areas */
        private const val CLOSER_FACES = 60

        /** How many faces are looked for a pixel further */
        private const val CLOSE_FACES = 200
    }
}
