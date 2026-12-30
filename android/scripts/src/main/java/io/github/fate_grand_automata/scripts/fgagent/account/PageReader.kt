package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds

/**
 * Reads one page of a list after the other. What isn't certain is looked at again right away, because light that moves over a
 * card or a phone that is behind with drawing is gone a moment later. Otherwise a single card could spoil minutes of work.
 *
 * @param isDated for a list that shows dates instead of levels
 * @param servantsOnly the materials behind the servants don't matter. Not every order of the list shows their level.
 * @param servants how many there are before the first material, if somebody knows that
 * @param look a picture of one card, for the user if it stays unclear
 * @param read what a picture shows
 */
internal class PageReader(
    private val screen: MenuScreen,
    private val layout: ListLayout,
    private val isDated: Boolean = false,
    private val servantsOnly: Boolean = false,
    private val servants: Int? = null,
    private val uncover: (MenuPicture) -> Boolean = { false },
    private val look: (MenuPicture, Tile) -> Pixels? = { _, _ -> null },
    private val read: (MenuPicture) -> List<Tile>,
) {
    val pages = mutableListOf<ListPage>()

    /** Place in the list -> all readings of the card there */
    private val seen = sortedMapOf<Int, MutableList<Tile>>()

    val cards get() = seen.size

    /** The places of the cards that no look so far could read */
    val unclear get() = seen.headMap(servants ?: Int.MAX_VALUE).filterValues(::isUnclear).keys.toList()

    private fun isUnclear(tiles: List<Tile>) = when {
        servantsOnly && tiles.any { it.isMaterial } -> false
        else -> agreed(tiles)?.isUnclear(layout, isDated) ?: true
    }

    private fun place(firstRow: Int, tile: Tile) = (firstRow + tile.row) * layout.columns + tile.column

    fun add(firstRow: Int, picture: MenuPicture) {
        val tiles = read(picture)
        val page = pages.size
        add(ListPage(firstRow, tiles))
        lookAgain(firstRow, tiles)

        // Whoever is asked about a card wants to see it
        val left = unclear.toSet()
        if (tiles.none { place(firstRow, it) in left }) return
        pages[page] = ListPage(
            firstRow,
            tiles.map {
                val isAsked = place(firstRow, it) in left && it.maxLevel != 1
                if (isAsked) it.copy(look = look(picture, it)) else it
            },
        )
    }

    private fun lookAgain(firstRow: Int, tiles: List<Tile>) {
        val places = tiles.map { place(firstRow, it) }.toSet()
        repeat(MORE_LOOKS) {
            if (unclear.none { it in places }) return
            screen.wait(LOOK_WAIT)
            val now = screen.look()
            if (uncover(now)) return@repeat
            val again = read(now)
            if (!isSamePage(tiles, again)) return
            add(ListPage(firstRow, again))
        }
    }

    private fun add(page: ListPage) {
        pages += page
        for (tile in page.tiles) {
            seen.getOrPut(place(page.firstRow, tile)) { mutableListOf() } += tile
        }
    }

    private fun isSamePage(some: List<Tile>, others: List<Tile>) = some.size == others.size && some.zip(others)
        .all { (a, b) -> a.row == b.row && a.column == b.column && abs(a.y - b.y) <= STILL }

    /**
     * To stop right away, rather than at the end of the list. A few unclear cards don't matter, as the user is asked about them.
     *
     * @throws ScanException if there are too many above this row, where nobody will see them again
     */
    fun checkAbove(row: Int) {
        val end = row * layout.columns
        val lost = unclear.filter { it < end }
        val isUsual =
            lost.size <= FEW || (lost.size <= MOST_UNCLEAR && lost.size * USUAL_SHARE <= seen.headMap(end).size)
        if (isUsual) return

        throw ScanException(
            "${lost.size} cards are not certain, e.g. " +
                describe(lost[0], seen.getValue(lost[0]).last(), layout.columns),
        )
    }

    private companion object {
        const val MORE_LOOKS = 3

        /** So many unclear cards are nothing special, and above that one of so many cards */
        const val FEW = 12
        const val USUAL_SHARE = 4
        val LOOK_WAIT = 400.milliseconds

        /** Pixels that the list may seem to move while it stands still */
        const val STILL = 2
    }
}
