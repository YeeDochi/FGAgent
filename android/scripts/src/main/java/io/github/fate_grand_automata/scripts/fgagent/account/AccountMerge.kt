package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo.Kind

/** What was read can't be trusted, so nothing of it is saved. */
open class ScanException(message: String) : Exception(message)

/** The game shows another account than the saved one. The two would be mixed up. */
class OtherAccountException : ScanException("The game shows another account than the saved one")

/** Place in the list, from 0, -> card */
typealias Cards = Map<Int, Tile>

/**
 * Tiles of one screen.
 *
 * @param firstRow the row of the whole list, from 0, that tiles with row 0 stand in
 */
class ListPage(val firstRow: Int, val tiles: List<Tile>)

/*
 * Turns the pages of the lists into an account, and refuses them if anything is missing or was read in two ways. This is a
 * port of `harness/account_scan.py` in FGAgent.
 */

/** One card from all its readings. What one page left open, e.g. because an animation covered it, comes from another. */
internal fun agreed(tiles: List<Tile>): Tile? {
    fun <T : Any> only(value: (Tile) -> T?): Pair<Boolean, T?> {
        val values = tiles.mapNotNull(value).distinct()

        return (values.size <= 1) to values.firstOrNull()
    }
    val (metal, level, maxLevel) = listOf(only { it.metal }, only { it.level }, only { it.maxLevel })
    val skills = only { it.skills }
    val className = only { it.className }
    val who = only { tile -> tile.card?.let { it to tile.isNpUp } }
    if (!(metal.first && level.first && maxLevel.first && skills.first && className.first && who.first)) return null

    return (tiles.firstOrNull { it.card != null } ?: tiles[0]).copy(
        level = level.second as Int?,
        maxLevel = maxLevel.second as Int?,
        skills = skills.second,
        className = className.second,
    )
}

/** Whether something is missing that every card of the list shows */
internal fun Tile.isUnclear(layout: ListLayout, isDated: Boolean = false) = card == null ||
    (level == null && !isDated) ||
    (layout.skills > 0 && skills == null) ||
    (card.kind != Kind.Card && className == null)

internal fun describe(place: Int, tile: Tile, columns: Int) =
    "row ${place / columns + 1}, column ${place % columns + 1}: ${tile.card ?: "not certain (${tile.guess})"}, " +
        "${tile.level}/${tile.maxLevel}"

/**
 * The cards of the whole list from all its pages.
 *
 * @param servantsOnly for a scan that stops after the last servant: the materials behind it may be unreadable
 * @param isDated for a list that shows dates instead of levels
 */
fun collect(pages: List<ListPage>, layout: ListLayout, servantsOnly: Boolean = false, isDated: Boolean = false): Cards {
    val columns = layout.columns
    val seen = pages.flatMap { page -> page.tiles.map { (page.firstRow + it.row) * columns + it.column to it } }
        .groupBy({ it.first }, { it.second })
        .toSortedMap()
    if (seen.isEmpty()) throw ScanException("The scan is empty")

    var cards = seen.mapValues { (place, tiles) ->
        agreed(tiles) ?: throw ScanException("A card was read in two ways: ${describe(place, tiles[0], columns)}")
    }
    (0 until cards.keys.max()).firstOrNull { it !in cards }?.let {
        throw ScanException("A card in row ${it / columns + 1} was not seen")
    }
    if (servantsOnly) cards = cards.filterValues { it.card != null && !it.isMaterial }
    val unclear = cards.entries.filter { (_, tile) -> tile.isUnclear(layout, isDated) }
    if (unclear.isNotEmpty()) {
        val (place, tile) = unclear[0]
        throw ScanException("${unclear.size} cards are not certain, e.g. ${describe(place, tile, columns)}")
    }

    return cards
}

/**
 * The cards above level 1 from the first pages of a list that begins with the highest level. All behind them are at level 1,
 * so nobody has to look at them.
 */
fun collectTop(pages: List<ListPage>, layout: ListLayout): Cards {
    fun place(page: ListPage, tile: Tile) = (page.firstRow + tile.row) * layout.columns + tile.column
    val places = pages.flatMap { page -> page.tiles.map { place(page, it) to it } }.toMap().toSortedMap()
    val end = places.entries.firstOrNull { (_, tile) -> tile.isMaterial || tile.level == 1 }?.key
        ?: ((places.keys.maxOrNull() ?: 0) + 1)
    val levels = places.filterKeys { it < end }.values.mapNotNull { it.level }
    if (levels != levels.sortedDescending()) throw ScanException("The list does not begin with the highest level")
    if (end == 0) return emptyMap()

    return collect(
        pages.map { page -> ListPage(page.firstRow, page.tiles.filter { place(page, it) < end }) },
        layout,
    )
}

/** So many cards in the same order are the same cards. */
private const val SAME_CARDS = 8

/** How many of the newest cards the account remembers */
const val NEWEST = 30

/**
 * Where [numbers] (servants, the newest first) meets [known], the beginning of the same list at an earlier time: the place in
 * both. All before it came later. Cards that are gone since then only break one place of [known].
 *
 * @return `null` if they don't meet yet, so that more has to be read
 */
fun newerThan(numbers: List<Int>, known: List<Int>): Pair<Int, Int>? {
    val runs = known.windowed(SAME_CARDS).withIndex().reversed().associate { (i, run) -> run to i }

    return numbers.windowed(SAME_CARDS).withIndex().firstNotNullOfOrNull { (i, run) -> runs[run]?.let { i to it } }
}

fun numbersOf(cards: Cards) = cards.toSortedMap().values.map { it.card!!.number }

private fun newestOf(account: Account, newest: Cards): List<Int> {
    val numbers = numbersOf(newest)
    val meet = newerThan(numbers, account.newest) ?: return numbers.take(NEWEST)
    // What was not read this time follows from the last time
    return (numbers + account.newest.drop(meet.second + numbers.size - meet.first)).take(NEWEST)
}

/** Collection number -> its cards, in the order of the list */
private fun servantsOf(cards: Cards) = cards.toSortedMap().values.filter { !it.isMaterial }.groupBy { it.card!!.number }

private val byGrowth = compareBy<Tile>({ it.level }, { it.maxLevel })

private fun bestSkills(tiles: List<Tile>) = tiles.maxWith(
    byGrowth.then { a, b ->
        compareLists(a.skills!!, b.skills!!)
    },
).skills!!

private fun compareLists(a: List<Int>, b: List<Int>) =
    a.zip(b).map { (x, y) -> x.compareTo(y) }.firstOrNull { it != 0 } ?: 0

private fun OwnedServant.withSkills(shown: List<Int>) = copy(
    skills = shown.map { maxOf(it, 1) },
    lockedSkills = shown.indices.filter { shown[it] == 0 }.map { it + 1 },
)

/**
 * Whether these cards, at least all above level 1, belong to somebody else than the account. Levels never fall and hardly
 * anybody sells a servant with levels, so more than a third of them can't be missing or lower.
 */
fun isOtherAccount(account: Account, cards: Cards): Boolean {
    val grown = account.servants.filter { it.level > 1 }
    val now = servantsOf(cards).mapValues { (_, tiles) -> tiles.maxOf { it.level ?: 1 } }

    return 3 * grown.count { (now[it.number] ?: 0) < it.level } > grown.size
}

/** All servants, from the whole lists by level, by NP level, for skills and for append skills */
class ServantLists(val byLevel: Cards, val byNp: Cards, val bySkill: Cards, val byAppend: Cards, val newest: Cards)

/** Replaces all servants. */
fun Account.with(lists: ServantLists): Account {
    val levels = servantsOf(lists.byLevel)
    val (nps, skills, appends) = listOf(lists.byNp, lists.bySkill, lists.byAppend).map(::servantsOf)
    for (other in listOf(nps, skills, appends)) checkSameCards(levels, other)

    return copy(
        servants = levels.map { (number, tiles) ->
            val best = tiles.maxWith(byGrowth)

            OwnedServant(
                number,
                level = best.level!!,
                maxLevel = best.maxLevel!!,
                np = nps.getValue(number).maxOf { it.level!! },
                appends = bestSkills(appends.getValue(number)),
                cards = tiles.size,
            ).withSkills(bestSkills(skills.getValue(number)))
        },
        materials = countMaterials(lists.byLevel).copy(ceExp = materials.ceExp),
        newest = newestOf(this, lists.newest),
    )
}

private fun checkSameCards(some: Map<Int, List<Tile>>, others: Map<Int, List<Tile>>) {
    val differ = (some.keys + others.keys).filter { some[it].orEmpty().size != others[it].orEmpty().size }
    if (differ.isNotEmpty()) {
        throw ScanException("The lists do not show the same cards of ${differ.size} servants, e.g. No.${differ.min()}")
    }
}

/**
 * The tops of the lists.
 *
 * @param newest the servants that came since the last time, and perhaps some more
 * @param bySkill the cards above level 1, like the others
 * @param byNp the cards above NP level 1
 */
class ServantChanges(val newest: Cards, val bySkill: Cards, val byAppend: Cards, val byNp: Cards)

/** Brings the servants up to date. Embers and other materials stay as they were. */
fun Account.with(changes: ServantChanges): Account {
    val known = servants.associateBy { it.number }
    val (new, skills, appends, nps) =
        listOf(changes.newest, changes.bySkill, changes.byAppend, changes.byNp).map(::servantsOf)
    checkSameCards(skills, appends)
    ((skills.keys + nps.keys) - known.keys - new.keys).minOrNull()?.let {
        throw ScanException("No.$it is new, but not among the newest servants. Read all servants again")
    }

    val updated = (skills.keys + nps.keys + (new.keys - known.keys)).associateWith { number ->
        var servant = known[number] ?: OwnedServant(number, cards = new.getValue(number).size)
        val developed = skills[number]
        if (developed != null) {
            val best = developed.maxWith(byGrowth)
            servant = servant.copy(
                level = best.level!!,
                maxLevel = best.maxLevel!!,
                appends = bestSkills(appends.getValue(number)),
            ).withSkills(bestSkills(developed))
        } else if (number !in known) {
            // All others are at level 1
            val card = new.getValue(number)[0].card!!
            servant = servant.copy(maxLevel = FIRST_MAX_LEVEL.getValue(card.rarity))
                .withSkills(new.getValue(number).map { it.skills!! }.maxWith(::compareLists))
        }
        nps[number]?.let { tiles -> servant = servant.copy(np = tiles.maxOf { it.level!! }) }

        servant
    }
    // Levels never fall, so somebody who was above level 1 and is not there any more is gone
    val gone = known.values.filter { it.level > 1 && it.number !in skills }.map { it.number }.toSet()

    return copy(
        servants =
        servants.filter { it.number !in gone }.map { updated[it.number] ?: it } + (updated - known.keys).values,
        newest = newestOf(this, changes.newest),
    )
}

/** Rarity -> the highest level before the first ascension */
private val FIRST_MAX_LEVEL = mapOf(5 to 50, 4 to 40, 3 to 30, 2 to 25, 1 to 20, 0 to 25)

/** Counts the embers and Fous again. */
internal fun Account.withMaterials(cards: Cards) = copy(materials = countMaterials(cards).copy(ceExp = materials.ceExp))

private fun countMaterials(cards: Cards): OwnedMaterials {
    fun <K> count(keys: List<K>) = keys.groupingBy { it }.eachCount().entries.sortedByDescending { it.value }
        .associate { it.key to it.value }
    val materials = cards.values.filter { it.isMaterial }

    return OwnedMaterials(
        embers = count(
            materials.filter {
                it.card!!.kind == Kind.Ember
            }.map { "${it.card!!.rarity}*/${it.className}" },
        ),
        fous = count(materials.filter { it.card!!.kind == Kind.Fou }.map { "${it.card!!.name}/${it.className}" }),
        npUp = count(materials.filter { it.isNpUp }.map { it.card!!.number }),
    )
}

/** Rarity -> the highest level after 0 to 4 limit breaks */
val CE_MAX_LEVELS = mapOf(
    5 to listOf(20, 40, 60, 80, 100),
    4 to listOf(20, 35, 50, 65, 80),
    3 to listOf(20, 30, 40, 50, 60),
    2 to listOf(15, 25, 35, 45, 55),
    1 to listOf(10, 20, 30, 40, 50),
)

/** Replaces all Craft Essences. */
fun Account.withCraftEssences(cards: Cards): Account {
    // The lowest highest level of any other is 10
    val (exp, usual) = cards.values.partition { it.maxLevel == 1 }

    return copy(
        craftEssences = usual.groupBy { it.card!!.number }.map { (number, tiles) ->
            val levels = CE_MAX_LEVELS.getValue(tiles[0].card!!.rarity)
            val copies = tiles.map { tile ->
                val breaks = levels.indexOf(tile.maxLevel)
                if (breaks <
                    0
                ) {
                    throw ScanException("${tile.card} has a highest level that does not exist: ${tile.maxLevel}")
                }
                breaks to tile.level!!
            }
            val (breaks, level) = copies.maxWith(compareBy({ it.first }, { it.second }))

            tiles[0].card!!.rarity to
                OwnedCraftEssence(number, copies.size, breaks, level, fullCopies = copies.count { it.first == 4 })
        }.sortedWith(compareBy({ -it.first }, { -it.second.limitBreaks }, { it.second.number })).map { it.second },
        materials = materials.copy(ceExp = exp.groupingBy { "${it.card!!.rarity}*" }.eachCount()),
    )
}

/**
 * @return the list so far, and a page that overlaps with its end. `null` if something may lie between them
 * @throws ScanException if they contradict each other
 */
internal fun join(items: List<ItemCard>, page: List<ItemCard>): List<ItemCard>? {
    if (items.isEmpty()) return page
    val starts = items.indices.filter { page.isNotEmpty() && items[it].isSame(page[0]) }
    if (starts.isEmpty()) return null
    // One item can be there twice, with different dates until it expires
    val start = starts.firstOrNull { start ->
        items.drop(start).zip(page).all { (a, b) -> a.isSame(b) && a.count == b.count }
    } ?: throw ScanException("An item was read in two ways")

    return items + page.drop(items.size - start)
}
