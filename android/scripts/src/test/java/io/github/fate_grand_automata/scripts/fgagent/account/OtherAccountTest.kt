package io.github.fate_grand_automata.scripts.fgagent.account

import kotlin.test.Test
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The player has two accounts, and the servants of one must not get into the other. See [isOtherAccount] */
class OtherAccountTest {
    private fun cards(levels: Map<Int, Int>): Cards = levels.entries.withIndex().associate { (i, servant) ->
        val (number, level) = servant

        i to Tile(0, 0, 0, 0, Metal.Gold, level, 90, card = CardInfo(number, "No.$number", 5, "saber"))
    }

    private fun account(levels: Map<Int, Int>) =
        Account(levels.map { (number, level) -> OwnedServant(number, level, 90) })

    private val nine = (1..9).associateWith { 50 }

    @Test
    fun `more than a third are missing or lower`() {
        assertFalse(isOtherAccount(account(nine), cards(nine - 1 - 2 + (3 to 49))))
        assertTrue(isOtherAccount(account(nine), cards(nine - 1 - 2 + (3 to 49) + (4 to 1))))
        assertTrue(isOtherAccount(account(nine), emptyMap()))
    }

    @Test
    fun `raised and new servants belong to it`() {
        assertFalse(isOtherAccount(account(nine), cards(nine.mapValues { 80 } + (10..40).associateWith { 90 })))
    }

    /** The scan of what changed doesn't come to them. */
    @Test
    fun `those at level 1 say nothing`() {
        val young = (10..40).associateWith { 1 }

        assertFalse(isOtherAccount(account(nine + young), cards(nine)))
        assertTrue(isOtherAccount(account(nine + young), cards(young)))
    }

    @Test
    fun `an empty account can be anybody's`() = assertFalse(isOtherAccount(Account(), cards(nine)))
}
