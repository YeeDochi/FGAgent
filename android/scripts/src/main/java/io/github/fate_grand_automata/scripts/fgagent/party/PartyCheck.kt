package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey

/**
 * Finds out whether a party is in the game already, on the party screen before a battle.
 *
 * @param look what is on the screen now
 * @param wait between two looks
 */
internal class PartyCheck(
    private val look: () -> Seen,
    private val wait: () -> Unit,
    private val log: (String) -> Unit,
    /** See [wearing] */
    private val readable: () -> Set<DeckCeKey>,
) {
    /** @param support its place, `null` if that isn't clear */
    class Seen(val party: ShownParty, val support: Int?) {
        val isClear get() = support != null && party.values.none { it == null }
    }

    /**
     * What is on the screen instead of these [members], `null` if it has the same servants and Craft Essences. If it seems to be
     * another party, the pictures may still be loading: a second look costs much less than to put somebody in again.
     *
     * @param known the party that was put in last
     * @param mixed see [mixedCraftEssences]
     */
    fun insteadOf(members: List<PartyMember>, known: List<PartyMember>, mixed: Set<Int> = emptySet()): Seen? {
        fun look() = this.look().run { support?.let { Seen(party.wearing(known, it, readable()), it) } ?: this }
        var seen = look()
        for (i in 1..LOOKS) {
            val (party, support) = seen.run { party to support }
            if (support != null) {
                if (members.areIn(party, support, known, mixed)) return null
                // Somebody who isn't recognised in the first look may only have been loading
                if (i > 1 && members.areIn(party.filledFrom(known, support), support, known, mixed)) {
                    val strangers = (party - support).filterValues {
                        it == null
                    }.keys.sorted().joinToString { "${it + 1}" }
                    log("Place $strangers is not recognised, but everybody else is where they were put in last")
                    return null
                }
            }
            if (i < LOOKS) {
                wait()
                val next = look()
                val isSettled = next.isClear && next.support == support && next.party == party
                seen = next
                // Everybody is recognised, twice in a row the same: a third look would not change that
                if (isSettled) break
            }
        }
        log("The party in the game is another one: ${members.differenceTo(seen.party, seen.support, known, mixed)}")

        return seen
    }

    /** What is on the screen when nobody knows what to expect there. Once two looks say the same, no picture is loading any more. */
    fun settled(): Seen {
        var seen = look()
        repeat(LOOKS - 1) {
            if (seen.isClear) return seen
            wait()
            val before = seen
            seen = look()
            if (seen.support != null && seen.support == before.support && seen.party == before.party) return seen
        }

        return seen
    }

    private companion object {
        const val LOOKS = 3
    }
}
