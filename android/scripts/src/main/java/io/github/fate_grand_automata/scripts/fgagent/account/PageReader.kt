package io.github.fate_grand_automata.scripts.fgagent.account

import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds

/**
 * Reads one page of a list after the other. What isn't certain is looked at again right away, because light that moves over a
 * card or a phone that is behind with drawing is gone a moment later. Otherwise a single card could spoil minutes of work.
 *
 * This is a port of `PageReader` in `harness/account_walk.py` in FGAgent.
 *
 * @param isDated for a list that shows dates instead of levels
 * @param servantsOnly the materials behind the servants don't matter. Not every order of the list shows their level.
 * @param read what a picture shows
 */
internal class PageReader(
    private val screen: MenuScreen,
    private val layout: ListLayout,
    private val isDated: Boolean = false,
    private val servantsOnly: Boolean = false,
    private val uncover: (MenuPicture) -> Boolean = { false },
    private val read: (MenuPicture) -> List<Tile>,
) {
    val pages = mutableListOf<ListPage>()

    /** Place in the list -> all readings of the card there */
    private val seen = sortedMapOf<Int, MutableList<Tile>>()

    val cards get() = seen.size

    /** The places of the cards that no look so far could read */
    val unclear get() = seen.filterValues(::isUnclear).keys.toList()

    private fun isUnclear(tiles: List<Tile>) = when {
        servantsOnly && tiles.any { it.isMaterial } -> false
        else -> agreed(tiles)?.isUnclear(layout, isDated) ?: true
    }

    fun add(firstRow: Int, picture: MenuPicture) {
        val tiles = read(picture)
        add(ListPage(firstRow, tiles))
        val places = tiles.map { firstRow * layout.columns + it.row * layout.columns + it.column }.toSet()
        repeat(MORE_LOOKS) {
            if (unclear.none { it in places }) return
            screen.wait(LOOK_WAIT)
            val look = screen.look()
            if (uncover(look)) return@repeat
            val again = read(look)
            if (!isSamePage(tiles, again)) return
            add(ListPage(firstRow, again))
        }
    }

    private fun add(page: ListPage) {
        pages += page
        for (tile in page.tiles) {
            seen.getOrPut((page.firstRow + tile.row) * layout.columns + tile.column) { mutableListOf() } += tile
        }
    }

    private fun isSamePage(some: List<Tile>, others: List<Tile>) = some.size == others.size && some.zip(others)
        .all { (a, b) -> a.row == b.row && a.column == b.column && abs(a.y - b.y) <= STILL }

    /**
     * To stop right away, rather than at the end of the list.
     *
     * @throws ScanException if a card above this row is not certain, so that nobody will see it again
     */
    fun checkAbove(row: Int) {
        val lost = unclear.firstOrNull { it / layout.columns < row } ?: return

        throw ScanException("A card is not certain: ${describe(lost, seen.getValue(lost).last(), layout.columns)}")
    }

    private companion object {
        const val MORE_LOOKS = 3
        val LOOK_WAIT = 400.milliseconds

        /** Pixels that the list may seem to move while it stands still */
        const val STILL = 2
    }
}
