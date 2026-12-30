package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.CardAffinityEnum
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.At
import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.Card
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.unmockkAll
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.seconds

/** What [LiveBattleGame] sees and taps on the card screen. How it is closed is in [LiveBattleGameTest]. */
class CardScreenTest {
    @AfterTest
    fun realTime() = unmockkAll()

    private fun card(type: CardTypeEnum, slot: Int) = Card(type, mapOf(slot to 0.9))

    /** The fifth card lies where the Attack button was. */
    @Test
    fun `Attack is tapped once, and again only if that closed something else`() = BattlePhone.SIZES.forEach { size ->
        for (menus in 0..1) {
            val phone = BattlePhone(size).start().apply { this.menus = menus }
            phone.game.openCards()

            assertEquals(At.Cards, phone.at)
            assertEquals(1 + menus, phone.attackTaps)
        }
    }

    @Test
    fun `cards that do not open end the run`() {
        val phone = BattlePhone().start().apply { menus = 9 }

        assertFailsWith<ScreenLostException> { phone.game.openCards() }
        assertEquals(2, phone.attackTaps)
    }

    /** While they fly in, they are clear, but at other places. */
    @Test
    fun `cards are read once they lie still`() {
        val phone = BattlePhone().start().apply {
            hand = listOf(
                card(CardTypeEnum.Buster, 0),
                card(CardTypeEnum.Arts, 0),
                card(CardTypeEnum.Quick, 1),
                card(CardTypeEnum.Arts, 1),
                card(CardTypeEnum.Buster, 2),
            )
            cardsFlyFor = 2.seconds
        }
        val start = phone.now

        assertEquals("Buster(1) Arts(1) Quick(2) Arts(2) Buster(3)", "${phone.game.openCards()}")
        assertTrue(phone.now - start < 3.seconds, "${phone.now - start}")
    }

    @Test
    fun `cards that stay unclear are only waited for as long as the player has set`() {
        val phone = BattlePhone().start().apply { hand = hand.take(4) + card(CardTypeEnum.Unknown, 1) }
        val start = phone.now

        assertFalse(phone.game.openCards().isComplete)
        assertTrue(phone.now - start in 5.seconds..6.seconds, "${phone.now - start}")
    }

    @Test
    fun `everything on the cards is read`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start().apply {
            hand = listOf(
                Card(CardTypeEnum.Buster, mapOf(2 to 0.9), CardAffinityEnum.Weak),
                Card(CardTypeEnum.Arts, mapOf(0 to 0.9), CardAffinityEnum.Resist),
                Card(CardTypeEnum.Quick, mapOf(1 to 0.9), isStunned = true),
                // Two of them look alike
                Card(CardTypeEnum.Arts, mapOf(0 to 0.6, 1 to 0.7)),
                Card(CardTypeEnum.Buster, emptyMap()),
            )
        }

        assertEquals(
            listOf(
                SeenHand.Card(CardTypeEnum.Buster, 2, CardAffinityEnum.Weak),
                SeenHand.Card(CardTypeEnum.Arts, 0, CardAffinityEnum.Resist),
                SeenHand.Card(CardTypeEnum.Quick, 1, isStunned = true),
                SeenHand.Card(CardTypeEnum.Arts, 1),
                SeenHand.Card(CardTypeEnum.Buster, null),
            ),
            phone.game.openCards().cards,
        )
    }

    /** The support is often the same servant as one of the player's own. */
    @Test
    fun `cards of the support are known by their ribbon, or by the face if buffs hide it`() {
        fun owners(party: List<String>, vararg cards: Card) =
            BattlePhone(party = party).apply { support = 0 }.start().apply { hand = cards.toList() }
                .game.openCards().cards.map { it.slot }

        val own = card(CardTypeEnum.Arts, 2)
        val other = card(CardTypeEnum.Buster, 1)
        val withRibbon = Card(CardTypeEnum.Arts, mapOf(2 to 0.9), hasRibbon = true)
        assertEquals(
            listOf<Int?>(2, 0, 1, 0, 2),
            owners(listOf("Koyan", "Cu", "Koyan"), own, withRibbon, other, withRibbon, own),
        )
        val hidden = card(CardTypeEnum.Arts, 0)
        assertEquals(
            listOf<Int?>(2, 0, 1, 0, 2),
            owners(listOf("Koyan", "Cu", "Mash"), own, hidden, other, hidden, own),
        )
    }

    /** @return the stars and the codes */
    private fun marks(
        size: Size = BattlePhone.SIZES[0],
        reads: BattleReads = BattleReads(),
    ): Pair<List<Int?>, List<Int?>> {
        val phone = BattlePhone(size, reads = reads).apply { support = 1 }.start().apply {
            hand = listOf(0, 1, 2, 1, 0).map { card(CardTypeEnum.Arts, it) }
            val width = size.width * 2 / 3
            screenshot = CardMarkTest.Drawing(width, center = width).apply {
                code(0, 6)
                code(1, 109)
                number(1, 70)
                number(4, 100)
            }.pixels
        }

        return phone.game.openCards().cards.let { cards -> cards.map { it.stars } to cards.map { it.code } }
    }

    private val stars = listOf<Int?>(0, 7, 0, 0, 10)

    // The ribbon of the support may hide one
    private val codes = listOf(6, 109, 0, null, 0)

    @Test
    fun `the critical chance and the command code are on the open cards`() = BattlePhone.SIZES.forEach { size ->
        assertEquals(stars to codes, marks(size))
    }

    @Test
    fun `what the build leaves out is not read`() {
        val unknown = List<Int?>(5) { null }

        assertEquals(unknown to codes, marks(reads = BattleReads.allBut("cardStars")))
        assertEquals(stars to unknown, marks(reads = BattleReads.allBut("cardCodes")))
        assertEquals(unknown to unknown, marks(reads = BattleReads.allBut("cardStars,cardCodes")))
        assertFailsWith<IllegalArgumentException> { BattleReads.allBut("cardStar") }
    }

    @Test
    fun `only Noble Phantasms that have a card are ready`() = BattlePhone.SIZES.forEach { size ->
        for ((slot, np) in CommandCard.NP.list.withIndex()) {
            val phone = BattlePhone(size).start().apply { nps = mapOf(slot to 0.9, (slot + 1) % 3 to 0.5) }
            phone.game.openCards()

            assertEquals(setOf(np), phone.game.readyNps())
        }
    }

    @Test
    fun `a battle at the normal speed is made faster, but not by a rehearsal`() {
        for (isRehearsal in listOf(false, true)) {
            val phone = BattlePhone().start().apply { isFast = false }
            every { phone.prefs.isRehearsal } returns isRehearsal
            phone.game.openCards()

            assertEquals(!isRehearsal, phone.isFast)
        }
    }

    private fun attack(vararg cards: CommandCard, change: BattlePhone.() -> Unit = {}): BattlePhone {
        val phone = BattlePhone().start().apply { nps = mapOf(0 to 0.9, 1 to 0.9) }.apply(change)
        phone.game.openCards()
        phone.game.attack(cards.toList())

        return phone
    }

    @Test
    fun `the cards are played in their order`() {
        assertEquals(
            listOf("attack 5 1 3"),
            attack(CommandCard.Face.E, CommandCard.Face.A, CommandCard.Face.C).done,
        )
        assertEquals(
            listOf("attack np2 4 1"),
            attack(CommandCard.NP.B, CommandCard.Face.D, CommandCard.Face.A).done,
        )
    }

    @Test
    fun `another card is played for a Noble Phantasm that the game refuses`() {
        val phone = attack(CommandCard.NP.A, CommandCard.Face.A, CommandCard.Face.B) { refusedNp = 0 }

        assertEquals(listOf("attack 1 2 3"), phone.done)
        assertFalse(phone.log.any { "still open" in it })
    }

    @Test
    fun `three cards are played even if the game missed taps`() {
        for (missed in listOf(setOf(0), setOf(1), setOf(2), setOf(0, 1, 2))) {
            val phone = attack(CommandCard.Face.A, CommandCard.Face.B, CommandCard.Face.C) { missing += missed }

            assertEquals(1, phone.done.size, "$missed: ${phone.done}")
        }
    }
}
