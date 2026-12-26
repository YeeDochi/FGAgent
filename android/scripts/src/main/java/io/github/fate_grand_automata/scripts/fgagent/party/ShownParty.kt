package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.PartyFinder
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * A servant on the party screen.
 *
 * @param craftEssence `null` if there is none, or one that the simulator doesn't have
 */
data class ShownMember(val servant: Int, val craftEssence: Int? = null)

/** Who is on the party screen, by place, with the support. `null` = somebody who isn't known. Empty places are left out. */
typealias ShownParty = Map<Int, ShownMember?>

/** So many places are in the front line. */
internal const val FRONT = 3

private val PartyMember.shown get() = ShownMember(servant, craftEssence)

/**
 * Which of these members are in the party already, by place. Any place in the front line is as good as another, and so is any in
 * the reserve. The screen doesn't tell levels: of several cards of a servant, the one that is there stays.
 *
 * @param known the party that was put in last. The screen doesn't tell limit breaks for certain
 */
internal fun List<PartyMember>.staying(
    shown: ShownParty,
    support: Int,
    known: List<PartyMember>,
): Map<Int, PartyMember> {
    val limitBreaks = known.associate { it.shown to it.isFull }
    val front = if (support < FRONT) FRONT - 1 else FRONT

    return (shown - support).mapNotNull { (place, who) ->
        val group = if (place < FRONT) take(front) else drop(front)

        group.firstOrNull {
            it.shown == who && (it.craftEssence == null || limitBreaks[who] in listOf(null, it.isFull))
        }
            ?.let { place to it }
    }.toMap()
}

/** Whether exactly these own servants are in the party. See [staying]. */
fun List<PartyMember>.areIn(shown: ShownParty, support: Int, known: List<PartyMember> = emptyList()): Boolean {
    val same = staying(shown, support, known).size

    return same == size && same == (shown - support).size
}

/** Recognises the servants and Craft Essences on the party screen, before a battle as well as in the menu. */
@ScriptScope
class ShownPartyReader @Inject constructor(
    private val finder: PartyFinder,
    private val files: AiFiles,
    private val decks: DeckFiles,
) {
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
