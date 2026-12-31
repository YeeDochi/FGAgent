package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo.Kind

/** What was read can't be trusted, so nothing of it is saved. A few cards that are not certain are no reason for that. */
open class ScanException(message: String) : Exception(message)

/** The game shows another account than the saved one. The two would be mixed up. */
class OtherAccountException : ScanException("The game shows another account than the saved one")

/** The list leaves cards out, and only the user knows why. It is seen at once, and not after everything was read twice. */
class FilterException : ScanException("A filter is on in the list of the game")

/** The details of no servant so far could be read, so those of the others can't be either. The lists still can. */
class DetailsUnreadableException(message: String) : ScanException(message)

/** Place in the list, from 0, -> card */
typealias Cards = Map<Int, Tile>

/**
 * Tiles of one screen.
 *
 * @param firstRow the row of the whole list, from 0, that tiles with row 0 stand in
 */
class ListPage(val firstRow: Int, val tiles: List<Tile>)

/*
 * Turns the pages of the lists into an account. This is a port of `harness/account_scan.py` in FGAgent, but that one refuses
 * them if anything is missing or was read in two ways. Here a few cards may be unclear, which the user is asked about later.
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

    return (tiles.firstOrNull { it.card != null } ?: tiles.maxBy { it.score }).copy(
        level = level.second as Int?,
        maxLevel = maxLevel.second as Int?,
        skills = skills.second,
        className = className.second,
        look = tiles.firstNotNullOfOrNull { it.look },
    )
}

/** The same, but what was read in two ways is left open */
internal fun settled(tiles: List<Tile>): Tile {
    agreed(tiles)?.let { return it }
    fun <T : Any> only(value: (Tile) -> T?) = tiles.mapNotNull(value).distinct().singleOrNull()
    val who = only { tile -> tile.card?.let { it to tile.isNpUp } }

    return tiles.maxBy { it.score }.copy(
        card = who?.first,
        isNpUp = who?.second ?: false,
        level = only { it.level },
        maxLevel = only { it.maxLevel },
        skills = only { it.skills },
        className = only { it.className },
        look = tiles.firstNotNullOfOrNull { it.look },
    )
}

/** Whether it may be a card that counts, but nobody knows for certain which one. Embers and the like have the level 1/1. */
internal val Tile.isDoubt get() = card == null && maxLevel != 1

/** The collection number, or that of the card that it looks like. 0 = nobody knows */
private val Tile.number get() = (card ?: likely)?.number ?: 0

/** Whether something is missing that every card of the list shows */
internal fun Tile.isUnclear(layout: ListLayout, isDated: Boolean = false) = card == null ||
    (level == null && !isDated) ||
    (layout.skills > 0 && skills == null) ||
    (card.kind != Kind.Card && className == null)

internal fun describe(place: Int, tile: Tile, columns: Int) =
    "row ${place / columns + 1}, column ${place % columns + 1}: ${tile.card ?: "not certain (${tile.likely}?)"}, " +
        "${tile.level}/${tile.maxLevel}"

/**
 * The cards of the whole list from all its pages. A few of them may be [unclear][isUnclear].
 *
 * @param servantsOnly for a scan that stops after the last servant: the materials behind it may be unreadable
 */
fun collect(pages: List<ListPage>, layout: ListLayout, servantsOnly: Boolean = false): Cards {
    val columns = layout.columns
    val seen = pages.flatMap { page -> page.tiles.map { (page.firstRow + it.row) * columns + it.column to it } }
        .groupBy({ it.first }, { it.second })
        .toSortedMap()
    if (seen.isEmpty()) throw ScanException("The scan is empty")

    val cards = seen.mapValues { (_, tiles) -> settled(tiles) }
    (0 until cards.keys.max()).firstOrNull { it !in cards }?.let {
        throw ScanException("A card in row ${it / columns + 1} was not seen")
    }
    // The light behind the end of the list can look like the strip of a card, but it has nothing else
    val end = cards.entries.lastOrNull { (_, tile) -> tile.card != null || tile.level != null }?.key
        ?: throw ScanException("No card is certain, e.g. ${describe(0, cards.getValue(0), columns)}")
    val real = cards.filterKeys { it <= end }
    if (!servantsOnly) return real
    val last = real.entries.lastOrNull { (_, tile) -> tile.card != null && !tile.isMaterial }?.key ?: -1

    return real.filter { (place, tile) ->
        !tile.isMaterial && (tile.card != null || (tile.isDoubt && (tile.level != null || place < last)))
    }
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

/** With those that the cards look like, if they are not certain */
fun numbersOf(cards: Cards) = cards.toSortedMap().values.map { it.number }

private fun newestOf(account: Account, newest: Cards): List<Int> {
    val numbers = numbersOf(newest)
    val meet = newerThan(numbers, account.newest) ?: return numbers.take(NEWEST)
    // What was not read this time follows from the last time
    return (numbers + account.newest.drop(meet.second + numbers.size - meet.first)).take(NEWEST)
}

/**
 * The cards of a list that can be servants, in its order. Behind the first ember are those at level 1, among more
 * materials. There the level has to tell that a card that is not certain is no material.
 */
private fun servantCards(cards: Cards): List<Tile> {
    val end = cards.entries.filter { (_, tile) -> tile.isMaterial }.minOfOrNull { it.key } ?: Int.MAX_VALUE

    return cards.toSortedMap().filter { (place, tile) ->
        if (tile.card == null) tile.isDoubt && (place < end || tile.maxLevel != null) else !tile.isMaterial
    }.values.toList()
}

/** Whether the list has a card that could be a servant or a material */
private fun hasStray(cards: Cards) = cards.values.count { it.isDoubt } > servantCards(cards).count { it.card == null }

/**
 * The cards that got their number from what the user has said. Such a card looks like somebody else or has a picture for the
 * user. So has one that is certain without a readable level, which does no harm here.
 */
private fun answered(cards: Cards) =
    servantCards(cards).filter { it.card != null && (it.card != it.likely || it.look != null) }

/**
 * Whether a servant of the account may be gone or lower now. The better card could be one that is not certain, so that
 * takes a reading without any doubt.
 *
 * @param lists all that were read and show levels
 * @param isCertain whether every card that matters was seen, and nobody has to be asked whose it is
 * @return the answer for a collection number
 */
private fun whoMayFall(lists: List<Cards>, isCertain: Boolean): (Int) -> Boolean {
    val answered = lists.map(::answered)
    // The user has said that a card like that is somebody else. This time it could be the one whom it looks like.
    // A card whose level nobody could read is among them too, and may be the best one
    val lookalikes = answered.flatten().mapNotNull { it.likely?.number }.toSet()
    // The user has seen one of them. Another one that looks the same may be that of somebody who seems to be gone
    val isShared = answered.any { cards -> cards.groupBy { it.likely }.any { (_, same) -> same.size > 1 } }
    val isClear = isCertain && !isShared && lists.none(::hasStray)

    return { number -> isClear && number !in lookalikes }
}

/** The servants who stay in the account though no card is theirs. @param seen those who have a card */
private fun Account.unseen(seen: Set<Int>, mayFall: (Int) -> Boolean) =
    servants.filter { it.number !in seen && !mayFall(it.number) }

/**
 * What a scan has read of a servant, or [before] if that was better. Every scan has to ask this before it replaces anybody.
 *
 * Levels never fall, so a lower card is only another copy, and nothing of it counts. The NP level can be that of any
 * copy, so it is kept on its own, and so is the number of cards.
 *
 * @param mayFall whether the account can be wrong instead, see [whoMayFall]
 */
internal fun OwnedServant.notBelow(before: OwnedServant?, mayFall: Boolean = false) = when {
    before == null || mayFall -> this
    isLowerCard(before) -> before
    else -> copy(np = maxOf(np, before.np), cards = maxOf(cards, before.cards))
}

private fun OwnedServant.isLowerCard(than: OwnedServant): Boolean {
    if (level != than.level) return level < than.level
    val (now, then) = listOf(this, than).map { listOf(it.maxLevel) + it.shownSkills + it.appends }

    return now.zip(then).any { (a, b) -> a < b }
}

/**
 * The servants of several lists, by their collection numbers.
 *
 * What covers a card in one list isn't there in another one. So a card that is not certain counts as the servant that it looks
 * like, if another list has more cards of that servant for certain.
 *
 * @param sure for each list
 * @param doubts the cards that are left, by the number of the servant that they look like
 */
private class ServantCards(lists: List<Cards>) {
    val sure: List<Map<Int, List<Tile>>>
    val doubts: List<Map<Int, List<Tile>>>

    init {
        val cards = lists.map(::servantCards)
        val certain = cards.map { list -> list.filter { it.card != null }.groupBy { it.number } }
        fun most(number: Int) = certain.maxOf { it[number].orEmpty().size }
        val open = cards.map { list -> list.filter { it.card == null }.sortedByDescending { it.score } }
        val vouched = open.mapIndexed { i, list ->
            list.groupBy { it.number }.flatMap { (number, tiles) ->
                tiles.take(most(number) - certain[i][number].orEmpty().size.coerceAtMost(most(number)))
            }
        }
        sure = certain.mapIndexed { i, list ->
            val more = vouched[i].groupBy { it.number }

            list.mapValues { (number, tiles) -> tiles + more[number].orEmpty() } + (more - list.keys)
        }
        doubts = open.mapIndexed { i, list -> (list - vouched[i].toSet()).groupBy { it.number } }
    }

    val doubtCount get() = doubts.sumOf { list -> list.values.sumOf { it.size } }
    val doubtful get() = doubts.flatMap { it.keys }.toSet()

    /**
     * Those that don't have as many cards in one of these lists as in another one
     *
     * @throws ScanException if there are more than the doubts can explain
     */
    fun differing(vararg lists: Int): Set<Int> {
        val counts = lists.map { sure[it] }
        val numbers = counts.flatMap { it.keys }.distinct()
            .filter { number -> counts.map { it[number].orEmpty().size }.distinct().size > 1 }
        if (numbers.size > 2 * doubtCount + FEW_OTHERS) {
            throw ScanException(
                "The lists do not show the same cards of ${numbers.size} servants, e.g. No.${numbers.min()}",
            )
        }

        return numbers.toSet()
    }

    /**
     * The cards of a servant in each list, or those that only look like that servant. They are never mixed, because the
     * others may be somebody else with other levels.
     */
    fun of(number: Int, isSure: Boolean) = (if (isSure) sure else doubts).map { it[number].orEmpty() }
}

/** So many servants may be in one list and not in the other, though nothing was unclear. */
private const val FEW_OTHERS = 6

/** More questions than this are too many for the user. Then something else is wrong. */
internal const val MOST_UNCLEAR = 60

private fun List<UnclearCard>.checked() = also {
    if (size > MOST_UNCLEAR) throw ScanException("$size cards are not certain")
}

private val byGrowth = compareBy<Tile>({ it.level }, { it.maxLevel })

/** The card with the highest level. `null` if a level is missing, so that nobody can tell */
private fun best(tiles: List<Tile>) = tiles.takeIf { all -> all.none { it.level == null || it.maxLevel == null } }
    ?.maxWithOrNull(byGrowth)

private fun highest(tiles: List<Tile>) = tiles.takeIf { all ->
    all.none { it.level == null }
}?.maxOfOrNull { it.level!! }

/** `null` if a level is missing */
private fun bestSkills(tiles: List<Tile>): List<Int>? = when {
    tiles.isEmpty() || tiles.any { it.skills == null } -> null
    tiles.size == 1 -> tiles[0].skills
    best(tiles) == null -> null
    else -> tiles.maxWith(byGrowth.then { a, b -> compareLists(a.skills!!, b.skills!!) }).skills
}

private fun compareLists(a: List<Int>, b: List<Int>) =
    a.zip(b).map { (x, y) -> x.compareTo(y) }.firstOrNull { it != 0 } ?: 0

/** What was read of a servant, if that is all */
private fun UnclearCard.toServant(): OwnedServant? {
    return OwnedServant(
        guess,
        level ?: return null,
        maxLevel ?: return null,
        np ?: return null,
        appends = appends ?: return null,
        cards = cards,
    ).withSkills(skills ?: return null)
}

/** @param shown as the game does, 0 = not unlocked yet */
fun OwnedServant.withSkills(shown: List<Int>) = copy(
    skills = shown.map { maxOf(it, 1) },
    lockedSkills = shown.indices.filter { shown[it] == 0 }.map { it + 1 },
)

/**
 * Whether these cards, at least all above level 1, belong to somebody else than the account. Levels never fall and hardly
 * anybody sells a servant with levels, so more than a third of them can't be missing or lower.
 */
fun isOtherAccount(account: Account, cards: Cards): Boolean {
    val grown = account.servants.filter { it.level > 1 }
    val now = servantCards(cards).groupBy { it.number }.mapValues { (_, tiles) -> tiles.maxOf { it.level ?: 1 } }

    return 3 * grown.count { (now[it.number] ?: 0) < it.level } > grown.size
}

/** All servants, from the whole lists by level, by NP level, for skills and for append skills. One that is not read is empty. */
class ServantLists(val byLevel: Cards, val byNp: Cards, val bySkill: Cards, val byAppend: Cards, val newest: Cards)

/** Replaces all servants. What isn't clear about one stays as it was, and goes to [Account.unclear]. @param values what was read */
fun Account.with(lists: ServantLists, values: Set<AccountValue> = AccountValue.ALL): Account {
    val before = servants.associateBy { it.number }
    val cards = ServantCards(listOf(lists.byLevel, lists.byNp, lists.bySkill, lists.byAppend))
    val wereRead = listOf(null, AccountValue.NpLevels, AccountValue.Skills, AccountValue.AppendSkills)
        .withIndex().filter { (_, value) -> value == null || value in values }.map { it.index }
    val differ = cards.differing(*wereRead.toIntArray())
    fun read(number: Int, isSure: Boolean): UnclearCard {
        val found = cards.of(number, isSure)
        val (levels, nps, skills, appends) = found
        val best = best(levels) ?: best(skills) ?: best(appends)
        val old = before[number] ?: OwnedServant(number)

        return UnclearCard(
            AccountPart.Servants,
            number,
            isKnown = isSure && 2 * cards.sure.count { number in it } > wereRead.size,
            level = best?.level,
            maxLevel = best?.maxLevel,
            np = if (AccountValue.NpLevels in values) highest(nps) else old.np,
            skills = if (AccountValue.Skills in values) bestSkills(skills) else old.shownSkills,
            appends = if (AccountValue.AppendSkills in values) bestSkills(appends) else old.appends,
            cards = found.maxOf { it.size },
            look = found.flatten().firstNotNullOfOrNull { it.look },
        )
    }

    val mayFall = whoMayFall(
        listOf(lists.byLevel, lists.byNp, lists.bySkill, lists.byAppend),
        isCertain = cards.doubtCount == 0,
    )
    val known = cards.sure.flatMap { it.keys }.distinct()
    val certain = known.filter { it !in differ }.mapNotNull { read(it, isSure = true).toServant() }
        .map { it.withOpened(before[it.number]).keeping(before[it.number], values) }
        .map { it.notBelow(before[it.number], mayFall(it.number)) }
    val settled = certain.map { it.number }.toSet()
    val open = known.filter { it !in settled } + (cards.doubtful - known.filter { it !in settled }.toSet())
    val unseen = unseen(seen = settled + open, mayFall)

    return copy(
        servants = certain + servants.filter { it.number in open && it.number !in settled } + unseen,
        materials = countMaterials(lists.byLevel).copy(ceExp = materials.ceExp),
        newest = newestOf(this, lists.newest),
        opened = emptyList(),
        unclear = unclear.filter { it.part != AccountPart.Servants } +
            open.map { read(it, isSure = it !in cards.doubtful) }.checked(),
    )
}

/**
 * The tops of the lists.
 *
 * @param newest the servants that came since the last time, and perhaps some more
 * @param bySkill the cards above level 1, like the others
 * @param byNp the cards above NP level 1
 */
class ServantChanges(val newest: Cards, val bySkill: Cards, val byAppend: Cards, val byNp: Cards)

/**
 * Brings the servants up to date. Embers and other materials stay as they were. What isn't clear about a servant stays as it was
 * too, and goes to [Account.unclear].
 *
 * Nobody is removed. These are only the tops of the lists, and nothing tells whether all of them were seen. Whoever
 * is not in the game any more goes with the next scan of all servants, which knows how many cards there are. But a list
 * begins with the highest level, so without any doubt nothing better is above a card, and a level can be corrected.
 *
 * @param values what was read. The list for skills is needed for the levels too
 */
fun Account.with(changes: ServantChanges, values: Set<AccountValue> = AccountValue.ALL): Account {
    val known = servants.associateBy { it.number }
    val cards = ServantCards(listOf(changes.newest, changes.bySkill, changes.byAppend, changes.byNp))
    val (new, skills, appends, nps) = cards.sure
    val differ = if (AccountValue.AppendSkills in values) cards.differing(1, 2) else emptySet()
    val strangers = (skills.keys + nps.keys) - known.keys - new.keys
    if (strangers.size > cards.doubtCount + unclear.count { it.part == AccountPart.Servants }) {
        throw ScanException(
            "No.${strangers.min()} is new, but not among the newest servants. Read all servants again",
        )
    }

    fun read(number: Int, isSure: Boolean): UnclearCard {
        val found = cards.of(number, isSure)
        val (newest, developed, appended, raised) = found
        val before = known[number].takeIf { isSure }
        val isFirst = developed.isEmpty() && appended.isEmpty()
        // Whoever it is may have been certain in the other lists, with any level
        val hasOnlyNp = !isSure && isFirst && newest.isEmpty()
        val best = best(developed) ?: best(appended)
        val old = known[number] ?: OwnedServant(number)
        // All others are at level 1
        val rarity = found.flatten().firstNotNullOfOrNull { it.card ?: it.likely }?.rarity

        return UnclearCard(
            AccountPart.Servants,
            number,
            isKnown = isSure,
            level = if (isFirst) before?.level ?: 1.takeIf { !hasOnlyNp } else best?.level,
            maxLevel = when {
                hasOnlyNp -> null
                isFirst -> before?.maxLevel ?: FIRST_MAX_LEVEL[rarity]
                else -> best?.maxLevel
            },
            np = if (raised.isEmpty()) before?.np ?: 1 else highest(raised),
            skills = when {
                AccountValue.Skills !in values -> old.shownSkills
                isFirst -> before?.shownSkills ?: firstSkills(newest)
                else -> bestSkills(developed)
            },
            appends = when {
                AccountValue.AppendSkills !in values -> old.appends
                hasOnlyNp -> null
                isFirst -> before?.appends ?: List(5) { 0 }
                else -> bestSkills(appended)
            },
            cards = before?.cards ?: newest.size.coerceAtLeast(1),
            look = found.flatten().firstNotNullOfOrNull { it.look },
        )
    }

    val mayFall = whoMayFall(listOf(changes.bySkill, changes.byAppend, changes.byNp), isCertain = cards.doubtCount == 0)
    val seen = (skills.keys + appends.keys + nps.keys + (new.keys - known.keys)).toList()
    val updated = seen.filter { it !in differ }.mapNotNull { read(it, isSure = true).toServant() }
        .map { it.withOpened(known[it.number]).keeping(known[it.number], values) }
        .map { it.notBelow(known[it.number], mayFall(it.number)) }
        .associateBy { it.number }
    val open = seen.filter { it !in updated } + (cards.doubtful - seen.filter { it !in updated }.toSet())
    val questions = open.map { read(it, isSure = it !in cards.doubtful) }.checked()
    val asked = questions.map { it.guess }

    return copy(
        servants = servants.map { updated[it.number] ?: it } + (updated - known.keys).values,
        newest = newestOf(this, changes.newest),
        unclear = unclear.filter {
            it.part != AccountPart.Servants || (it.guess !in asked && !(it.isKnown && it.guess in updated))
        } + questions,
    )
}

/** Servants at level 1 don't have to be read again to know that the others are locked. */
private fun firstSkills(tiles: List<Tile>) = tiles.takeIf { all ->
    all.isNotEmpty() && all.none { it.skills == null }
}?.map { it.skills!! }?.maxWith(::compareLists)

private val OwnedServant.shownSkills get() = skills.mapIndexed { i, level -> if (i + 1 in lockedSkills) 0 else level }

/** Rarity -> the highest level before the first ascension */
private val FIRST_MAX_LEVEL = mapOf(5 to 50, 4 to 40, 3 to 30, 2 to 25, 1 to 20, 0 to 25)

/** With what only shows if somebody is opened. The other cards are only kept if there still are as many. */
private fun OwnedServant.withOpened(before: OwnedServant?) =
    copy(details = before?.details, others = before?.others.orEmpty().takeIf { it.size < cards }.orEmpty())

/**
 * After the details of all above level 1 were read: the rest of what the lists say about the servants.
 *
 * It asks two kinds of questions. A card that nobody can attribute is shown with what was read of it, and the user says
 * which one it is. If something is missing of a servant who is certain, the user fills it in. There is one question for
 * a servant, and the first kind goes before the other, because the answer can explain both.
 *
 * @param cards the whole list by level
 * @param byNp the cards above NP level 1
 * @param values what was read
 * @param isWhole whether [cards] are as many as the game has. If not, or if that can't be read, nobody is gone who
 * wasn't seen. The same goes for as long as it is open whose card one of them is
 * @param latest the newest servants, if they were read
 * @param before the servants before anybody was opened. Those of this account are as they were read, even if that is lower
 */
internal fun Account.withOpened(
    cards: Cards,
    byNp: Cards,
    values: Set<AccountValue> = AccountValue.ALL,
    isWhole: Boolean = true,
    latest: Cards = emptyMap(),
    before: List<OwnedServant> = servants,
): Account {
    val tiles = servantCards(cards)
    val certain = tiles.filter { it.card != null }.groupBy { it.number }
    val known = servants.associateBy { it.number }
    val (sureNps, doubtfulNps) = servantCards(byNp).partition { it.card != null }
        .let { (sure, doubtful) -> sure.groupBy { it.number } to doubtful.groupBy { it.number } }
    val doubts = tiles.filter { it.card == null }.groupBy { it.number }
    // Nobody could open a card whose level was never readable
    val missed = certain.filter { (number, copies) -> number !in known && copies.first().level != 1 }
    val low = certain.filterValues { it.first().level == 1 }

    /** Whether the NP cards that look like a servant are not more than all cards of that servant */
    fun fits(number: Int) = sureNps[number].orEmpty().size + doubtfulNps[number].orEmpty().size <=
        certain[number].orEmpty().size

    /**
     * The NP level of a servant, `null` if nobody can tell. Those above level 1 were opened. Whoever else is not in the
     * list is at 1, but the levels never fall, so one that was higher has to be there. A card that only looks like this
     * servant can confirm what is known, but not change it.
     */
    fun npOf(number: Int): Int? {
        val before = known[number]?.np ?: 1
        val sure = sureNps[number].orEmpty()
        val doubtful = doubtfulNps[number].orEmpty()

        return when {
            AccountValue.NpLevels !in values || number !in low -> before
            sure.isEmpty() && doubtful.isEmpty() -> before.takeIf { it == 1 }
            fits(number) && highest(sure + doubtful) == before -> before
            else -> highest(sure)
        }
    }

    fun atFirstLevel(number: Int, copies: List<Tile>): OwnedServant? {
        val np = npOf(number) ?: return null
        val old = known[number]?.takeIf { it.level == 1 }
            ?: OwnedServant(number, 1, copies.first().maxLevel ?: return null).withSkills(listOf(1, 0, 0))

        return old.copy(np = np, cards = copies.size).keeping(known[number], values)
    }

    val read = low.mapNotNull { (number, copies) -> atFirstLevel(number, copies) }.associateBy { it.number }
    // Who could not be read stays as they were, and the user is asked
    val now = certain.mapNotNull { (number, copies) -> read[number] ?: known[number]?.copy(cards = copies.size) }

    // Somebody else, whose Noble Phantasm would count as level 1 without a word
    val strange = doubtfulNps.filterNot { (number, copies) ->
        fits(number) && highest(copies).let { it != null && it == npOf(number) }
    }
    val who = (doubts.keys + strange.keys).map { number ->
        val copies = doubts[number].orEmpty()
        val nps = strange[number].orEmpty()

        UnclearCard(
            AccountPart.Servants,
            number,
            level = highest(copies),
            maxLevel = best(copies)?.maxLevel,
            np = highest(nps),
            cards = copies.ifEmpty { nps }.size,
            look = (copies + nps).firstNotNullOfOrNull { it.look },
        )
    }
    val isCertain = isWhole && doubts.isEmpty() && strange.isEmpty()
    val mayFall = whoMayFall(listOf(cards, byNp), isCertain)
    val incomplete = missed.map { (number, copies) ->
        UnclearCard(
            AccountPart.Servants,
            number,
            isKnown = true,
            level = highest(copies),
            maxLevel = best(copies)?.maxLevel,
            cards = copies.size,
            look = copies.firstNotNullOfOrNull { it.look },
        )
    } + (low - read.keys).filterKeys { (known[it]?.level ?: 1) == 1 || mayFall(it) }.map { (number, copies) ->
        val old = known[number]?.takeIf { it.level == 1 }

        UnclearCard(
            AccountPart.Servants,
            number,
            isKnown = true,
            level = 1,
            maxLevel = old?.maxLevel ?: copies.first().maxLevel,
            np = npOf(number),
            skills = old?.shownSkills ?: listOf(1, 0, 0),
            appends = old?.appends ?: List(5) { 0 },
            cards = copies.size,
            look = (sureNps[number].orEmpty() + copies).firstNotNullOfOrNull { it.look },
        )
    }

    /**
     * What is still open from before. What was asked because of the Noble Phantasm or the highest level is known now,
     * but skills are not read here. Which card it is was asked again if it is still not certain.
     */
    fun isOpen(card: UnclearCard) = when {
        card.guess in doubts || card.guess in strange -> false
        card.isKnown -> card.guess !in read || card.skills == null || card.appends == null
        else -> !isWhole && (card.level != null || card.np == null)
    }
    val left = unclear.filter { it.part != AccountPart.Servants || isOpen(it) }
    val asked = (left.filter { it.part == AccountPart.Servants } + who).map { it.guess }.toSet()
    val saved = before.associateBy { it.number }

    return copy(
        servants = (now + unseen(certain.keys, mayFall)).map { it.notBelow(saved[it.number], mayFall(it.number)) },
        newest = if (latest.isEmpty()) newest else newestOf(this, latest),
        opened = emptyList(),
        unclear = left + (who + incomplete.filter { it.guess !in asked }).checked(),
    )
}

/** Counts the embers and Fous again. */
internal fun Account.withMaterials(cards: Cards) = copy(materials = countMaterials(cards).copy(ceExp = materials.ceExp))

private fun countMaterials(cards: Cards): OwnedMaterials {
    fun <K> count(keys: List<K>) = keys.groupingBy { it }.eachCount().entries.sortedByDescending { it.value }
        .associate { it.key to it.value }
    val materials = cards.values.filter { it.isNpUp || (it.isMaterial && it.className != null) }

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

/** Replaces all Craft Essences. Cards that aren't clear go to [Account.unclear] instead. */
fun Account.withCraftEssences(cards: Cards): Account {
    // The lowest highest level of any other is 10
    val (exp, usual) = cards.values.partition { it.maxLevel == 1 }
    fun breaks(tile: Tile) =
        CE_MAX_LEVELS[(tile.card ?: tile.likely)?.rarity]?.indexOf(tile.maxLevel)?.takeIf { it >= 0 }
    val (certain, open) = usual.partition { it.card != null && it.level != null && breaks(it) != null }

    return copy(
        craftEssences = certain.groupBy { it.number }.map { (number, tiles) ->
            val copies = tiles.map { breaks(it)!! to it.level!! }
            val (breaks, level) = copies.maxWith(compareBy({ it.first }, { it.second }))

            tiles[0].card!!.rarity to
                OwnedCraftEssence(number, copies.size, breaks, level, fullCopies = copies.count { it.first == 4 })
        }.sortedWith(compareBy({ -it.first }, { -it.second.limitBreaks }, { it.second.number })).map { it.second },
        materials = materials.copy(
            ceExp = exp.mapNotNull { it.card }.groupingBy { "${it.rarity}*" }.eachCount(),
        ),
        unclear = unclear.filter { it.part != AccountPart.CraftEssences } +
            open.groupBy { it.number }.map { (number, tiles) ->
                UnclearCard(
                    AccountPart.CraftEssences,
                    number,
                    isKnown = tiles.all { it.card != null },
                    level = highest(tiles),
                    limitBreaks = tiles.map(::breaks).takeIf { null !in it }?.maxOf { it!! },
                    cards = tiles.size,
                    look = tiles.firstNotNullOfOrNull { it.look },
                )
            }.checked(),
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
