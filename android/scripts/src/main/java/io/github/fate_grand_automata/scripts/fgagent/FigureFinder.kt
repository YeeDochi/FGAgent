package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.FaceBook.Companion.CHANNELS
import io.github.fate_grand_automata.scripts.hud.AreaAxis
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import java.util.stream.IntStream
import kotlin.math.sqrt

/**
 * Recognizes a servant by the picture on a card of the party screen, or by the figure behind the skills in a battle.
 *
 * Both show the art of the faces in [faces], but larger, and every servant's at a slightly different size and place. So a
 * face is looked for in a window that is a little larger than itself: first roughly among all of them, then closely among
 * those that came out best.
 *
 * This is a port of `harness/figures.py` in FGAgent. All sizes are pixels of the game area at 720p.
 */
class FigureFinder(private val faces: FaceBook, private val window: Window) {
    /**
     * Where the upper left corner of the whole portrait can be, and how large it can be.
     *
     * @param scales to try roughly
     * @param minLead over the best other servant
     * @param columns of the pictures in the [FaceBook] that count, `null` = all
     */
    class Window(
        val left: ClosedFloatingPointRange<Double>,
        val top: ClosedFloatingPointRange<Double>,
        val scales: List<Double>,
        val minScore: Double,
        val minLead: Double,
        val columns: IntRange? = null,
    )

    /** @param name for [io.github.fate_grand_automata.scripts.ai.ServantTables.find] */
    class Match(val name: String, val score: Double, val lead: Double, val isSure: Boolean)

    private val cells = (0 until faces.rows)
        .flatMap { row -> (window.columns ?: 0 until faces.columns).map { row * faces.columns + it } }
    private val all = values(cells)
    private val some = values(cells.filterIndexed { i, _ -> i % SPARSE == 0 })

    /** [some] of every face one after the other, so that the product with others like them is their correlation */
    private val rough = FloatArray(faces.count * some.size).also { rough ->
        val row = FloatArray(some.size)
        for (face in 0 until faces.count) {
            for (i in some.indices) row[i] = faces.value(face, some[i])
            normalize(row)
            row.copyInto(rough, face * some.size)
        }
    }

    private fun values(cells: List<Int>) = cells.flatMap { cell ->
        (0 until CHANNELS).map { cell * CHANNELS + it }
    }.toIntArray()

    private class Candidate(val face: Int, val score: Float, val scale: Double, val left: Double, val top: Double)

    /**
     * Who is on the card at [x] and [y]. There is always somebody who looks the most like it, but then [Match.isSure] is
     * `false`.
     */
    fun find(screen: Pixels, x: Double, y: Double): Match {
        val views = mutableMapOf<Int, View>()
        fun view(scale: Double) = views.getOrPut((scale * 100).round()) {
            View(
                screen,
                x,
                y,
                (scale * 100).round() / 100.0,
            )
        }

        val best = window.scales.flatMap { roughLook(view(it)) }
            .groupBy { faces.numbers[it.face] }
            .map { (_, candidates) -> candidates.maxBy { it.score } }
            .sortedByDescending { it.score }
            .take(CANDIDATES)
        val close = best.map { it to closeLook(it, ::view) }.sortedByDescending { it.second }
        val (first, score) = close.first()
        val lead = score - (close.getOrNull(1)?.second ?: -1.0)

        return Match(faces.name(first.face), score, lead, score >= window.minScore && lead >= window.minLead)
    }

    private fun roughLook(view: View): List<Candidate> {
        val places = (0 until view.rows step ROUGH_STEP)
            .flatMap { row -> (0 until view.columns step ROUGH_STEP).map { it to row } }
        val looks = places.map { (column, row) -> view.look(column, row, some) }
        val scores = FloatArray(faces.count)
        val at = IntArray(faces.count)
        IntStream.range(0, faces.count).parallel().forEach { face ->
            val start = face * some.size
            var best = -1f
            for ((place, look) in looks.withIndex()) {
                var product = 0f
                for (i in look.indices) product += rough[start + i] * look[i]
                if (product > best) {
                    best = product
                    at[face] = place
                }
            }
            scores[face] = best
        }

        return scores.indices.sortedByDescending { scores[it] }.take(CANDIDATES * PER_SERVANT).map { face ->
            val (column, row) = places[at[face]]
            Candidate(face, scores[face], view.scale, column * view.cell, row * view.cell)
        }
    }

    private fun closeLook(candidate: Candidate, view: (Double) -> View): Double {
        val face = FloatArray(all.size) { faces.value(candidate.face, all[it]) }
        normalize(face)

        return CLOSER.maxOf { step ->
            val seen = view(candidate.scale + step)
            seen.placesNear(candidate.left, candidate.top).maxOfOrNull { (column, row) ->
                val look = seen.look(column, row, all)
                var product = 0.0
                for (i in look.indices) product += face[i] * look[i]
                product
            } ?: -1.0
        }
    }

    /** The window at the size where a portrait of this [scale] is as large as the pictures in the [FaceBook] */
    private inner class View(screen: Pixels, x: Double, y: Double, val scale: Double) {
        val cell = CELL * scale

        /** Places to try */
        val columns = (window.left.run { endInclusive - start } / cell).toInt() + 1
        val rows = (window.top.run { endInclusive - start } / cell).toInt() + 1

        private val width = columns - 1 + faces.columns
        private val height = rows - 1 + faces.rows
        private val picture = run {
            val across = AreaAxis(width, x + window.left.start + FACE_LEFT * scale, cell, screen.width)
            val down = AreaAxis(height, y + window.top.start + FACE_TOP * scale, cell, screen.height)

            FloatArray(width * height * CHANNELS) { i ->
                val at = i / CHANNELS
                down.mean(at / width) { y ->
                    across.mean(at % width) { x -> screen[x, y, i % CHANNELS].toDouble() }
                }.toFloat()
            }
        }

        /** The values [at] of what a portrait at this place would cover, ready to multiply */
        fun look(column: Int, row: Int, at: IntArray): FloatArray {
            val look = FloatArray(at.size) {
                val cell = at[it] / CHANNELS
                val place = (row + cell / faces.columns) * width + column + cell % faces.columns
                picture[place * CHANNELS + at[it] % CHANNELS]
            }
            normalize(look)

            return look
        }

        fun placesNear(left: Double, top: Double): List<Pair<Int, Int>> {
            val column = (left / cell).round()
            val row = (top / cell).round()

            return (row - 1..row + 1).filter { it in 0 until rows }
                .flatMap { r -> (column - 1..column + 1).filter { it in 0 until columns }.map { it to r } }
        }
    }

    companion object {
        /** The upper left corner of what the [FaceBook] has of a portrait, and pixels of the portrait per pixel there */
        private const val FACE_LEFT = 24
        private const val FACE_TOP = 34
        private const val CELL = 2.0
        private const val SPARSE = 7

        /** Places between two of the rough look */
        private const val ROUGH_STEP = 2

        /** Servants that get a closer look, and how many faces each of them may have among the best */
        private const val CANDIDATES = 12
        private const val PER_SERVANT = 4

        /** Added to the scale of the rough look */
        private val CLOSER = listOf(-0.05, 0.0, 0.05)

        /** From the left end of a card on the party screen, and where the picture of the servant starts */
        val CARD = Window(-26.0..22.0, 12.0..54.0, listOf(1.35, 1.45, 1.55, 1.65), minScore = 0.80, minLead = 0.06)

        /** From where the first skill is tapped. The battlefield is behind the figure, so the sides don't count. */
        val BATTLE =
            Window(
                0.0..48.0,
                -189.0..-153.0,
                listOf(1.05, 1.15, 1.25),
                minScore = 0.65,
                minLead = 0.08,
                columns =
                5..34,
            )

        private fun normalize(values: FloatArray) {
            var sum = 0.0
            for (value in values) sum += value
            val mean = (sum / values.size).toFloat()
            var squares = 0.0
            for (i in values.indices) {
                values[i] -= mean
                squares += values[i] * values[i]
            }
            val norm = sqrt(squares).toFloat() + 1e-6f
            for (i in values.indices) values[i] /= norm
        }
    }
}
