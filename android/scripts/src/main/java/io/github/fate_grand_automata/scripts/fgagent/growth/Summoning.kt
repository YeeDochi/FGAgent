package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind

/** What [Summoning] needs of the game. All of it is on the screen for summons, except for the way there and back. */
interface SummonGame {
    fun openSummons()
    fun leaveSummons()

    /** How many times ten can be summoned with Friend Points, with the free ones of the day */
    fun tens(): Int
    fun summonTens(times: Int)

    /** `null` if it can't be read */
    fun quartz(): Int?

    /** Collection numbers of those whom each banner picks up */
    fun pickups(): List<List<Int>>

    /** What a summon on these banners would be worth for a battle. Only those that would help */
    fun ratePickups(battle: String, pickups: List<List<Int>>): Map<List<Int>, Double>

    /** Where these are picked up. @return how much quartz is left */
    fun summonEleven(pickup: List<Int>): Int?

    fun log(text: String)
}

/**
 * Summons between two tries of a battle. Trismegistus doesn't know about that, so it only happens when nothing else that is
 * allowed would help: somebody new may, and so may the embers among what is summoned.
 *
 * @param allowed what the player has switched on, in the order in which it is used
 */
internal class Summoning(private val allowed: List<SummonKind>, private val game: SummonGame) {
    private val outOf = mutableSetOf<SummonKind>()

    /** How often for each battle */
    private val times = mutableMapOf<String, Int>()

    /** For the report: how many times ten, and how many times eleven */
    var tens = 0
        private set
    var elevens = 0
        private set

    /** What could be done next. `null` = nothing any more */
    fun next(battle: String) = allowed.firstOrNull { it !in outOf }.takeIf { (times[battle] ?: 0) < MAX_TIMES }

    /** From the Terminal and back. @return whether anything was summoned */
    fun summon(kind: SummonKind, battle: String): Boolean {
        times[battle] = (times[battle] ?: 0) + 1
        game.openSummons()
        val isDone = if (kind == SummonKind.FriendPoints) summonTens() else summonEleven(battle)
        game.leaveSummons()

        return isDone
    }

    private fun summonTens(): Boolean {
        val times = minOf(game.tens(), TENS)
        if (times < TENS) outOf += SummonKind.FriendPoints
        game.log("Before the next try: $times times ten summons with Friend Points")
        if (times > 0) game.summonTens(times)
        tens += times

        return times > 0
    }

    private fun summonEleven(battle: String): Boolean {
        val has = game.quartz()
        val isEnough = has != null && has >= ELEVEN_COST
        val best = if (isEnough) {
            game.ratePickups(battle, game.pickups().filter { it.isNotEmpty() }).maxByOrNull { it.value }?.key
        } else {
            null
        }
        if (best == null) {
            val why = if (isEnough) "nobody who is picked up would help" else "${ELEVEN_COST} are needed"
            game.log("No summon with Saint Quartz: there are $has, and $why")
            outOf += SummonKind.SaintQuartz
            return false
        }

        game.log("Before the next try: eleven summons with Saint Quartz, where No.${best.joinToString()} is picked up")
        val left = game.summonEleven(best)
        elevens++
        if (left == null || left < ELEVEN_COST) outOf += SummonKind.SaintQuartz

        return true
    }

    private companion object {
        val ELEVEN_COST = SummonKind.SaintQuartz.cost

        /** For one battle */
        const val MAX_TIMES = 3

        /** How many times ten at once */
        const val TENS = 5
    }
}
