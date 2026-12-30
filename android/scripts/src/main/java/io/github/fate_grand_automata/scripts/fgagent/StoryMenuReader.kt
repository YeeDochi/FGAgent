package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.gray
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import java.util.stream.IntStream
import kotlin.math.abs

/**
 * Finds the next quest of the main story on the Terminal, the map of a chapter and the quest list of a place.
 *
 * The game itself marks it everywhere with the same golden NEXT, which stands above the banner, the place or the quest. All
 * screens are the game area at 720p.
 *
 * @param next the mark. Black pixels don't count.
 * @param closeList what the button at the top left says on a quest list
 * @param toTerminal and on a map
 */
class StoryMenuReader(next: Pixels, closeList: Pixels, toTerminal: Pixels) {
    /** What the button at the top left does. On the Terminal, it opens the news instead. */
    enum class WayBack { CloseList, ToTerminal }

    private val mark = GrayImage.of(next)
    private val used = mark.values.indices.filter { mark.values[it] > 0 }
    private val brightness = used.sumOf { mark.values[it].toDouble() } / used.size
    private val whole = MatchTemplate(mark) { x, y -> mark[x, y] > 0 }
    private val some = used.filterIndexed { i, _ -> i % SPARSE == 0 }.toSet()
        .let { some -> MatchTemplate(mark) { x, y -> y * mark.width + x in some } }
    private val labels = mapOf(WayBack.CloseList to closeList, WayBack.ToTerminal to toTerminal)
        .mapValues { (_, label) -> MatchTemplate(GrayImage.of(label)) }

    private class Place(val x: Int, val y: Int, val score: Double)

    /** Where to tap for the next quest in script coordinates, or `null` if there is no mark in view */
    fun nextQuest(screen: Pixels) = nextQuests(screen).firstOrNull()

    /** The same for every mark, the clearest one first. More than one chapter can have one. */
    fun nextQuests(screen: Pixels): List<Location> {
        val gray = GrayImage.of(screen)
        if (gray.width < mark.width || gray.height < mark.height) return emptyList()

        // First a rough look at every second pixel, then a close one around the best places
        val rows = IntStream.rangeClosed(0, (gray.height - mark.height) / STEP).parallel().mapToObj { row ->
            (0..gray.width - mark.width step STEP)
                .map { x -> Place(x, row * STEP, some.scoreAt(gray, x, row * STEP)) }
                .filter { it.score >= MIN_ROUGH }
        }.toArray().flatMap {
            @Suppress("UNCHECKED_CAST")
            (it as List<Place>)
        }
        val best = mutableListOf<Place>()
        for (place in rows.sortedByDescending { it.score }) {
            if (best.none { abs(it.x - place.x) < mark.width && abs(it.y - place.y) < mark.height }) best += place
            if (best.size == PLACES) break
        }

        // Behind the quest list, the map with its own mark is still visible, but dark
        val found = best.mapNotNull { whole.findIn(gray, it.x - STEP..it.x + STEP, it.y - STEP..it.y + STEP) }
            .filter { it.score >= MIN_SCORE && brightnessAt(gray, it.x, it.y) >= MIN_BRIGHT * brightness }
            .sortedByDescending { it.score }

        return found.map {
            Location(
                ((it.x + mark.width / 2.0) / SCRIPT_TO_IMAGE).round(),
                ((it.y + mark.height / 2.0) / SCRIPT_TO_IMAGE).round() + BELOW,
            )
        }
    }

    private fun brightnessAt(gray: GrayImage, x: Int, y: Int) =
        used.sumOf { gray[x + it % mark.width, y + it / mark.width].toDouble() } / used.size

    /** @return `null` if it is neither a quest list nor a map */
    fun wayBack(screen: Pixels): WayBack? {
        val area = screen.gray(TOP_LEFT)
        val (back, score) = labels.mapValues { (_, label) -> label.findIn(area)?.score ?: 0.0 }.maxBy { it.value }

        return back.takeIf { score >= MIN_LABEL }
    }

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5

        /** From the middle of the mark to where to tap, in script coordinates */
        const val BELOW = 187

        const val SPARSE = 7
        const val STEP = 2
        const val PLACES = 8
        const val MIN_ROUGH = 0.45

        // It swings up and down, and gets a bit dark at the upper end
        const val MIN_SCORE = 0.65
        const val MIN_BRIGHT = 0.60

        val TOP_LEFT = HudArea(0.0, 30.0, 480.0, 110.0)
        const val MIN_LABEL = 0.85
    }
}
