package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.PartyFinder
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import kotlinx.serialization.Serializable
import javax.inject.Inject

/**
 * A servant on the party screen.
 *
 * @param craftEssence `null` if there is none, or one that the simulator doesn't have
 */
data class ShownMember(val servant: Int, val craftEssence: Int? = null)

/** Who is on the party screen, by place, with the support. `null` = somebody who isn't known. Empty places are left out. */
typealias ShownParty = Map<Int, ShownMember?>

/**
 * A party of the game as it was seen, without the support.
 *
 * @param members who was recognised, from the left
 * @param front how many of them are in the front line
 * @param isComplete whether that is everybody
 */
@Serializable
data class SeenParty(val members: List<PartyMember>, val front: Int, val isComplete: Boolean) {
    companion object {
        /** The support is in the front line then. */
        fun put(members: List<PartyMember>) = SeenParty(members, minOf(members.size, FRONT - 1), isComplete = true)

        val UNKNOWN = SeenParty(emptyList(), front = 0, isComplete = false)
    }
}

/** So many places are in the front line. */
internal const val FRONT = 3

internal val PartyMember.shown get() = ShownMember(servant, craftEssence)

/**
 * Which of these members are in the party already, by place. Any place in the front line is as good as another, and so is any in
 * the reserve. The screen doesn't tell levels: of several cards of a servant, the one that is there stays.
 *
 * @param known the party that was put in last. The screen doesn't tell limit breaks for certain
 * @param mixed see [mixedCraftEssences]
 */
internal fun List<PartyMember>.staying(
    shown: ShownParty,
    support: Int,
    known: List<PartyMember>,
    mixed: Set<Int> = emptySet(),
): Map<Int, PartyMember> {
    val front = if (support < FRONT) FRONT - 1 else FRONT

    return (shown - support).mapNotNull { (place, who) ->
        val group = if (place < FRONT) take(front) else drop(front)

        group.firstOrNull { who?.isRight(it, known, mixed) == true }?.let { place to it }
    }.toMap()
}

/**
 * The Craft Essences of which the account has copies with all limit breaks and others. If somebody else has put one of them in,
 * nobody knows which kind it is.
 */
internal val Account.mixedCraftEssences
    get() = craftEssences.filter { it.fullCopies in 1 until it.copies }.map { it.number }.toSet()

/** Whether this is the [member] with the same Craft Essence. See [staying] for [known] and [mixed] */
internal fun ShownMember.isRight(
    member: PartyMember,
    known: List<PartyMember>,
    mixed: Set<Int> = emptySet(),
): Boolean {
    val wasFull = known.lastOrNull { it.shown == this }?.isFull
    val isSameKind = if (wasFull == null) craftEssence !in mixed else wasFull == member.isFull

    return this == member.shown && (craftEssence == null || isSameKind)
}

/**
 * Fills in those who weren't recognised, if everybody else is still where they were put in last: then nothing says that the
 * party was changed, and putting it in again takes more than a minute. Otherwise it stays as it is.
 *
 * @param known the party that was put in last
 */
internal fun ShownParty.filledFrom(known: List<PartyMember>, support: Int): ShownParty {
    val own = this - support
    val (frontStrangers, reserveStrangers) = own.filterValues { it == null }.keys.sorted().partition { it < FRONT }
    val strangers = frontStrangers.size + reserveStrangers.size
    val seen = known.staying(this, support, known)
    // Without most of the others, this may be another party, or a screen that is still loading
    if (strangers == 0 || seen.size <= strangers || seen.size + strangers != own.size) return this

    val front = if (support < FRONT) FRONT - 1 else FRONT
    val missingFront = known.take(front) - seen.values.toSet()
    val missingReserve = known.drop(front) - seen.values.toSet()
    if (missingFront.size != frontStrangers.size || missingReserve.size != reserveStrangers.size) return this

    return this + (frontStrangers.zip(missingFront) + reserveStrangers.zip(missingReserve))
        .associate { (place, who) -> place to who.shown }
}

/**
 * Fills in the Craft Essences that the screen can't be read for: who was put in with one and is still in the same part of the party
 * counts as wearing it. If the player has taken it off by hand, nobody notices.
 *
 * @param known the party that was put in last
 * @param readable those that the reader knows, by whether they have all limit breaks
 * @param isAnywhere also if they have gone to the other part of the party, where the game takes the Craft Essence along. That is a
 * guess, which needs the cost to prove it
 */
internal fun ShownParty.wearing(
    known: List<PartyMember>,
    support: Int,
    readable: Set<DeckCeKey>,
    isAnywhere: Boolean = false,
): ShownParty {
    val front = if (support < FRONT) FRONT - 1 else FRONT
    val hidden = known.withIndex().filter { (_, who) ->
        who.craftEssence != null && DeckCeKey(who.craftEssence, who.isFull) !in readable
    }.toMutableList()

    return toSortedMap().mapValues { (place, who) ->
        if (place == support || who == null || who.craftEssence != null) return@mapValues who
        val before = hidden.firstOrNull { (i, member) ->
            member.servant == who.servant && (isAnywhere || (i < front) == (place < FRONT))
        }
        hidden.remove(before)

        before?.value?.shown ?: who
    }
}

/** Why these own servants don't count as the ones in the party, for the log. */
internal fun List<PartyMember>.differenceTo(
    shown: ShownParty,
    support: Int?,
    known: List<PartyMember>,
    mixed: Set<Int> = emptySet(),
): String {
    if (support == null) return "the place of the support is not clear"

    val same = staying(shown, support, known, mixed)
    val others = (shown - support - same.keys).toSortedMap().map { (place, who) ->
        "place ${place + 1} has ${who?.text ?: "somebody who is not recognised"}"
    }
    val missing = filter { it !in same.values }.map { it.shown.text + if (it.isFull) " with all limit breaks" else "" }

    return (
        others + listOfNotNull(
            missing.takeIf {
                it.isNotEmpty()
            }?.joinToString(prefix = "missing: "),
        )
        ).joinToString("; ")
}

private val ShownMember.text get() = "No.$servant" + (craftEssence?.let { " + CE $it" } ?: "")

/** Whether exactly these own servants are in the party. See [staying]. */
fun List<PartyMember>.areIn(
    shown: ShownParty,
    support: Int,
    known: List<PartyMember> = emptyList(),
    mixed: Set<Int> = emptySet(),
): Boolean {
    val same = staying(shown, support, known, mixed).size

    return same == size && same == (shown - support).size
}

/**
 * The own servants, if that is another party than the one that was put in last: the player has changed it.
 *
 * @param known the party that was put in last
 * @return `null` if it seems to be the same, and an empty list if not all of them are known
 */
fun ShownParty.changedFrom(known: List<PartyMember>, support: Int, account: Account): List<PartyMember>? {
    val seen = seen(support, account, known)
    if (!seen.isComplete) {
        return emptyList<PartyMember>().takeIf { seen.members.any { who -> known.none { it.shown == who.shown } } }
    }

    return seen.members.takeUnless { known.areIn(this, support, known) }
}

/**
 * The own servants, with what the [account] says about them. Of [mixedCraftEssences] they count as wearing one without all limit
 * breaks: then the model can still give them the better one.
 *
 * @param known the party that was there before
 */
internal fun ShownParty.seen(support: Int, account: Account, known: List<PartyMember>): SeenParty {
    val own = (this - support).toSortedMap()
    val here = own.mapNotNull { (place, who) -> who?.let { place to it } }
    val mixed = account.mixedCraftEssences

    return SeenParty(
        here.map { (_, who) ->
            PartyMember(
                who.servant,
                account.servants.firstOrNull { it.number == who.servant }?.level ?: 1,
                who.craftEssence,
                known.firstOrNull { it.shown == who }?.isFull
                    ?: account.craftEssences.any {
                        it.number == who.craftEssence && it.fullCopies > 0 && it.number !in mixed
                    },
            )
        },
        front = here.count { (place, _) -> place < FRONT },
        isComplete = here.size == own.size,
    )
}

/** Recognises the servants and Craft Essences on the party screen, before a battle as well as in the menu. */
@ScriptScope
class ShownPartyReader @Inject constructor(
    private val finder: PartyFinder,
    private val files: AiFiles,
    private val decks: DeckFiles,
) {
    /** See [wearing] */
    val readable by lazy { decks.deckBook.readableCraftEssences(finder.craftEssenceKeys) }

    /** @param screen 720 pixels high, in color */
    fun read(screen: Pixels): ShownParty {
        val places = finder.partyScreen.read(screen, centerX = screen.width).places

        return places.zip(finder.onPartyScreen(screen, places).members).associate { (place, card) ->
            place to card.servant?.let(files.tables::find)?.let {
                ShownMember(it.collectionNo, card.craftEssence?.let(decks.deckBook::craftEssenceNumber))
            }
        }
    }
}
