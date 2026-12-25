package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.CardAffinityEnum
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class SeenHandTest {
    private fun SeenHand.with(card: Int, affinity: CardAffinityEnum) =
        SeenHand(cards.mapIndexed { i, it -> if (i == card - 1) it.copy(affinity = affinity) else it })

    @Test
    fun starsAreSharedByAllCards() {
        val hand = hand("A1 B1 Q2 B3 A3")

        assertEquals(listOf(3, 3, 2, 2, 2), hand.forModel(12).map { it.stars })
        assertEquals(listOf(0, 0, 0, 0, 0), hand.forModel(0).map { it.stars })
        assertEquals(listOf(10, 10, 10, 10, 10), hand.forModel(99).map { it.stars })
    }

    @Test
    fun ownersComeFromTheSameCardOnly() {
        val hand = hand("A? B? Q2 ?? A3").withOwnersFrom(hand("A1 Q1 Q1 B3 A2"))

        assertEquals("Arts(1) Buster(?) Quick(2) stunned(?) Arts(3)", hand.toString())
        assertFalse(hand.isComplete)
        assertTrue(hand("A1 B1 Q2 B3 A3").isComplete)
    }

    @Test
    fun weakEnemiesFirstThenTheCardType() {
        val hand = hand("A1 B1 Q2 B3 ??").with(card = 3, CardAffinityEnum.Weak).with(card = 2, CardAffinityEnum.Resist)
        val (a, _, c, d) = CommandCard.Face.list

        assertEquals(listOf(c, d, a), hand.byPriority(emptySet()))
        assertEquals(
            listOf(CommandCard.NP.A, CommandCard.NP.C, c),
            hand.byPriority(setOf(CommandCard.NP.C, CommandCard.NP.A)),
        )
    }
}
