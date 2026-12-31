package io.github.fate_grand_automata.scripts.fgagent

import kotlin.test.Test
import kotlin.test.assertEquals

class CardDeckTest {
    private val deck = CardDeck()

    @Test
    fun `fifteen cards are three hands`() {
        val left = (1..5).map { deck.left(it, listOf(0, 1, 2)) }

        assertEquals(listOf(10, 5, 0, 10, 5), left)
        // It can be asked for often in a turn
        assertEquals(5, deck.left(5, listOf(0, 1, 2)))
    }

    @Test
    fun `somebody else in front brings all cards back`() {
        assertEquals(10, deck.left(1, listOf(0, 1, 2)))
        assertEquals(5, deck.left(2, listOf(0, 1, 2)))
        assertEquals(10, deck.left(2, listOf(0, 3, 2)))
        assertEquals(5, deck.left(3, listOf(0, 2)))
        assertEquals(0, deck.left(4, listOf(0, 2)))
        assertEquals(5, deck.left(5, listOf(0, 2)))
        assertEquals(0, deck.left(6, listOf(2)))
    }

    @Test
    fun `Command Shuffle brings all cards back`() {
        assertEquals(listOf(10, 5), (1..2).map { deck.left(it, listOf(0, 1, 2)) })
        deck.shuffled()

        assertEquals(10, deck.left(2, listOf(0, 1, 2)))
        assertEquals(5, deck.left(3, listOf(0, 1, 2)))
    }

    @Test
    fun `nobody knows after a late start`() {
        assertEquals(0, deck.left(3, listOf(0, 1, 2)))
        assertEquals(0, deck.left(4, listOf(0, 1, 2)))
        assertEquals(10, deck.left(4, listOf(0, 1, 3)))
        assertEquals(5, deck.left(5, listOf(0, 1, 3)))
    }
}
