package io.github.fate_grand_automata.scripts.fgagent

/**
 * Counts the command cards. All cards of the servants in front are dealt before one of them comes again, and all of them are dealt anew
 * when somebody else stands there.
 */
class CardDeck {
    private var turn = 0
    private var members = emptyList<Int>()
    private var left: Int? = null

    /**
     * Ask for it in each turn.
     *
     * @param turn 1-based
     * @param members who is in front now
     * @return how many are left after the hand of this turn, 0 if that isn't known, because the beginning was missed
     */
    fun left(turn: Int, members: List<Int>): Int {
        val all = CARDS * members.size
        if (members != this.members) {
            val isKnown = turn == 1 || this.members.isNotEmpty()
            left = (all - HAND).coerceAtLeast(0).takeIf { isKnown }
        } else if (turn != this.turn) {
            val passed = turn - this.turn
            left = left?.let { before ->
                (0 until passed).fold(before) { now, _ -> (if (now == 0) all else now).minus(HAND).coerceAtLeast(0) }
            }
        }
        this.turn = turn
        this.members = members

        return left ?: 0
    }

    /** All cards came back in this turn, and there is a new hand. Ask for [left] in this turn before it happens. */
    fun shuffled() {
        left = (CARDS * members.size - HAND).coerceAtLeast(0)
    }

    private companion object {
        /** Of each servant */
        const val CARDS = 5
        const val HAND = 5
    }
}
