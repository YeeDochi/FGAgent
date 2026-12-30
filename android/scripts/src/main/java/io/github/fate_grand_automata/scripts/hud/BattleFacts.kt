package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels

/**
 * What else is written on the battle screen, beside the gauges of [BattleHud]. Lists are by screen slot, from the left.
 *
 * `null` always means "could not tell", also where nobody stands.
 */
data class BattleFacts(
    val allyLevels: List<Int?> = NOBODY,
    val enemyLevels: List<Int?> = NOBODY,
    /** Atlas names, e.g. "moonCancer" */
    val enemyClasses: List<String?> = NOBODY,
    /** The number next to "ENEMY": those of this wave who still stand, also behind the ones that are in view */
    val enemiesLeft: Int? = null,
    /** The number next to "TURN". It goes on from one wave to the next. */
    val turn: Int? = null,
    /** 0 to 3 */
    val commandSpells: Int? = null,
) {
    companion object {
        val NOBODY = List(3) { null }
    }
}

/**
 * Reads the class of an enemy from the icon next to its HP.
 *
 * @param icons by the name of the class, as big as they are at 720p, in gray. What the text below or the scenery can cover is black
 */
class ClassIconReader(icons: Map<String, Pixels>) {
    private class Icon(val name: String, picture: Pixels) {
        val rough = MaskedTemplate(picture, step = 7)
        val whole = MaskedTemplate(picture)
    }

    private val icons = icons.map { (name, picture) -> Icon(name, picture) }
    private val width = icons.values.maxOfOrNull { it.width } ?: 0
    private val height = icons.values.maxOfOrNull { it.height } ?: 0

    /** @param screen the game area at 720p */
    fun read(screen: Pixels, place: HudArea): String? {
        if (icons.size < 2) return null
        val left = (place.x * SCRIPT_TO_IMAGE).round() - SLACK
        val top = (place.y * SCRIPT_TO_IMAGE).round() - SLACK
        val image = listOf(GrayImage.of(screen, left, top, width + 2 * SLACK, height + 2 * SLACK))

        val places = 0..2 * SLACK
        val (first, second) = icons.map { it to it.rough.find(image, places, places) }
            .sortedByDescending { (_, found) -> found.score }
            .take(LIKELY)
            .map { (icon, at) ->
                fun near(x: Int) = maxOf(x - 1, places.first)..minOf(x + 1, places.last)
                icon.name to icon.whole.find(image, near(at.x), near(at.y)).score
            }
            .sortedByDescending { it.second }

        return first.first.takeIf { first.second >= MIN_ICON && first.second - second.second >= LEAD }
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5
        const val SLACK = 3

        /** How many are compared in full */
        const val LIKELY = 3

        // On 23 screenshots, the right one of 52 icons scored 0.90 or more and was ahead by 0.50. Where nobody stood, the best
        // one reached 0.34
        const val MIN_ICON = 0.75
        const val LEAD = 0.2
    }
}

/** Counts the strokes of the Command Spells that still glow. The used ones are dark. */
object CommandSpellReader {
    /** @param screen the game area at 720p, in color */
    fun read(screen: Pixels, layout: BattleHudLayout): Int? {
        val strokes = STROKES.map { spots -> isLit(screen, layout, spots) ?: return null }

        // They go out from the last one to the first
        return strokes.count { it }.takeIf { strokes == STROKES.indices.map { i -> i < it } }
    }

    /** White is the core of a stroke, its edges are red. `null` if its parts don't agree */
    private fun isLit(screen: Pixels, layout: BattleHudLayout, spots: List<Pair<Int, Int>>): Boolean? {
        val whites = spots.map { (x, y) ->
            val at = layout.commandSpell(x, y)
            val (column, row) = at.x.round() to at.y.round()
            if (column !in 0 until screen.width || row !in 0 until screen.height) return null

            (0..2).minOf { screen[column, row, it] }
        }

        return when {
            whites.all { it >= LIT } -> true
            whites.all { it <= DARK } -> false
            else -> null
        }
    }

    // In the middle of the strokes, on a 1280x720 screenshot. The first one is used last.
    private val STROKES = listOf(
        listOf(1060 to 46, 1060 to 48),
        listOf(1050 to 72, 1074 to 73, 1061 to 104),
        listOf(1035 to 86, 1088 to 84, 1042 to 108, 1080 to 106, 1061 to 125),
    )

    // On 28 screenshots, also one pixel beside these places, those that glow had 195 or more in every color, the others up to 61
    private const val LIT = 150
    private const val DARK = 110
}
