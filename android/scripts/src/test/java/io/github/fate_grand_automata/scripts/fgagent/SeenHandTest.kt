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

    private fun stars(total: Int?, vararg shown: Int?) =
        hand("A1 B1 Q2 B3 A3").forModel(total, shown.toList()).map { it.stars }

    @Test
    fun `every card has the stars that it shows`() {
        assertEquals(listOf(1, 2, 0, 0, 2), stars(5, 1, 2, 0, 0, 2))
        assertEquals(listOf(10, 6, 4, 8, 9), stars(60, 10, 6, 4, 8, 9))
        // A card whose servant can't act takes none, so some are left over
        assertEquals(listOf(1, 2, 0, 0, 2), stars(9, 1, 2, 0, 0, 2))
        // The total is hidden
        assertEquals(listOf(1, 2, 0, 0, 2), stars(null, 1, 2, null, 0, 2))
    }

    @Test
    fun `one card that is unclear has what is missing`() {
        assertEquals(listOf(1, 2, 3, 0, 2), stars(8, 1, 2, null, 0, 2))
        // That would be too many for one card
        assertEquals(listOf(6, 5, 5, 5, 5), stars(26, 1, 2, null, 0, 2))
    }

    @Test
    fun `cards that do not fit the total share it`() {
        assertEquals(listOf(1, 1, 1, 1, 0), stars(4, 1, 2, 0, 0, 2))
        assertEquals(listOf(2, 2, 2, 1, 1), stars(8, 1, null, null, 0, 2))
    }

    /** The small ones were read before the skills were used. */
    @Test
    fun `what the open card says counts`() {
        val open = SeenHand(hand("A1 B1 Q2 B3 A3").cards.map { it.copy(stars = 2) })

        assertEquals(List(5) { 2 }, open.forModel(10, listOf(9, 0, 0, 0, 1)).map { it.stars })
        assertEquals(listOf(9, 0, 0, 0, 1), open.withoutStars().forModel(10, listOf(9, 0, 0, 0, 1)).map { it.stars })
    }

    private fun SeenHand.withCodes(vararg codes: Int?) =
        SeenHand(cards.zip(codes) { card, code -> card.copy(code = code) })

    @Test
    fun `a code that only the small card shows is kept`() {
        val small = hand("A1 B1 Q2 B3 A3").withCodes(6, 7, 8, null, 9)

        assertEquals(
            listOf(6, 0, 5, null, 9),
            hand("A1 B1 Q2 B3 A?").withCodes(null, 0, 5, null, null).withOwnersFrom(small).cards.map { it.code },
        )
        // These are other cards by now
        assertEquals(
            listOf<Int?>(null, null, 8, null, 9),
            hand("A2 Q1 Q2 B3 A3").withOwnersFrom(small).cards.map { it.code },
        )
    }

    @Test
    fun `the log says what is on the cards`() {
        val hand = SeenHand(
            hand("A1 B? Q2").cards.zip(listOf(2 to 6, 0 to 0, null to null)) { card, (stars, code) ->
                card.copy(stars = stars, code = code)
            },
        )

        assertEquals("Arts(1) 20% #6 Buster(?) Quick(2)", "$hand")
    }

    @Test
    fun ownersComeFromTheSameCardOnly() {
        val hand = hand("A? B? Q2 ?? A3").withOwnersFrom(hand("A1 Q1 Q1 B3 A2"))

        assertEquals("Arts(1) Buster(?) Quick(2) stunned-Buster(3) Arts(3)", hand.toString())
        assertFalse(hand.isComplete)
        assertTrue(hand("A1 B1 Q2 B3 A3").isComplete)
    }

    @Test
    fun aStunnedCardIsClearIfItsColorIs() {
        val small = hand("A1 B1 Q2 B3 A3")

        assertTrue(hand("A1! B1! Q2 B3 A3").isComplete)
        assertEquals(setOf(0), hand("A1! B1! Q2 B3 A3").stunned)
        // The big card hides its color, the small one doesn't
        val hand = hand("?1 B1! Q2 B3 ??").withOwnersFrom(small)
        assertEquals("stunned-Arts(1) stunned-Buster(1) Quick(2) Buster(3) stunned-Arts(3)", hand.toString())
        // The hand is another one now
        assertFalse(hand("?2 B1 Q2 B3 A3").withOwnersFrom(small).isComplete)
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
