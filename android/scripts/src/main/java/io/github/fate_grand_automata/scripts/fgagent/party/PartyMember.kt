package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import kotlinx.serialization.Serializable

/**
 * An own servant for a party of the game.
 *
 * @param servant the collection number
 * @param level of the card, as there can be several of one servant
 * @param craftEssence its collection number
 * @param isFull whether that is one with all limit breaks
 */
@Serializable
data class PartyMember(val servant: Int, val level: Int, val craftEssence: Int? = null, val isFull: Boolean = false)

/** What the game counts for a party, up to a limit that grows with the level of the Master. The support is free. */
class PartyCosts(private val catalog: Catalog) {
    fun of(members: List<PartyMember>) = members.sumOf { of(it.servant, it.craftEssence) }

    fun of(servant: Int, craftEssence: Int?): Int {
        val ofServant = if (servant == MASH) 0 else SERVANT_COST[catalog.servants[servant]?.rarity] ?: 0

        return ofServant + (CE_COST[catalog.craftEssences[craftEssence]?.rarity] ?: 0)
    }

    private companion object {
        /** Costs nothing */
        const val MASH = 1

        /** By rarity, as in `harness/party_setup.py` */
        val SERVANT_COST = mapOf(0 to 4, 1 to 3, 2 to 4, 3 to 7, 4 to 12, 5 to 16)
        val CE_COST = mapOf(1 to 1, 2 to 3, 3 to 5, 4 to 9, 5 to 12)
    }
}

/** The party that the user wants to have in the game */
interface PartyRequest {
    /** Which of the parties of the game gets it, from 1. All others stay as they are. */
    val number: Int

    /**
     * @param limit how much a party may cost
     * @return in the order of the party, without the support. `null` if there is none
     */
    fun members(limit: Int): List<PartyMember>?
}
