package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class DeckPlannerTest {
    private val book get() = Decks.book
    private val quest get() = Decks.quest(FIRST_BATTLE)

    private fun roster(vararg servants: OwnedServant, craftEssences: List<OwnedCraftEssence> = emptyList()) =
        DeckRoster.of(Account(servants = servants.toList(), craftEssences = craftEssences), book)

    private val many = (2..13).map { OwnedServant(it, level = 60, maxLevel = 90) }.toTypedArray()

    /** Says what the parties are worth, in the order in which they come */
    private class Rating(private val worth: (Int) -> Float) : DeckRating {
        var rated = 0

        override fun rate(parties: List<FloatArray>) = parties.map { worth(rated++).let { DeckForecast(it, it) } }
    }

    // -- the roster ---------------------------------------------------------------------------------

    @Test
    fun `every copy of a Craft Essence can be worn once`() {
        val ces = listOf(OwnedCraftEssence(KALEIDOSCOPE, copies = 3, limitBreaks = 4, level = 100, fullCopies = 1))

        assertEquals(
            listOf(true, false, false).map { DeckCeKey(KALEIDOSCOPE, it, level = 100) },
            roster(craftEssences = ces).craftEssences,
        )
    }

    @Test
    fun `new servants and Craft Essences are left out`() {
        val ces = listOf(OwnedCraftEssence(UNKNOWN, copies = 1, limitBreaks = 0, level = 1, fullCopies = 0))
        val roster = roster(OwnedServant(2), OwnedServant(UNKNOWN), craftEssences = ces)

        assertEquals(listOf(2), roster.servants.map { it.number })
        assertEquals(listOf(UNKNOWN), roster.unknown)
        assertTrue(roster.craftEssences.isEmpty())
    }

    @Test
    fun `a locked skill does nothing`() {
        val (open, locked) = listOf(emptyList(), listOf(1, 2, 3)).map {
            roster(OwnedServant(150, lockedSkills = it)).servants[0]
        }
        val builder = DeckBuilder(book, quest, listOf(open, locked), emptyList())

        assertTrue(builder.supportScore(locked) < builder.supportScore(open))
    }

    // -- the plan -----------------------------------------------------------------------------------

    @Test
    fun `a new account with less than six servants gets a party`() {
        for (count in 1..5) {
            val roster = roster(*many.take(count).toTypedArray())
            val deck = DeckPlanner(book, Decks.net).plan(roster, quest).deck

            assertEquals(roster.servants.toSet(), deck.members.toSet())
        }
        assertFailsWith<IllegalArgumentException> { DeckPlanner(book, Decks.net).plan(roster(), quest) }
    }

    @Test
    fun `the party that the model likes best is chosen`() {
        val roster = roster(*many)
        val parties = DeckBuilder(book, quest, roster.servants, roster.craftEssences).parties()
        assertTrue(parties.size > 1)

        for (best in parties.indices) {
            val rating = Rating { if (it == best) .9f else .1f }
            val plan = DeckPlanner(book, rating).plan(roster, quest)

            assertEquals(parties[best].members, plan.deck.members)
            assertTrue(plan.isReady && plan.upgrades.isEmpty())
            assertEquals(parties.size, rating.rated)
        }
    }

    @Test
    fun `the upgrade that helps most comes first`() {
        val roster = roster(*many)
        val seeds = DeckBuilder(book, quest, roster.servants, roster.craftEssences).parties().size
        // Each further way is better than the one before
        val plan = DeckPlanner(book, Rating { if (it < seeds) .1f else .1f + (it - seeds) * .01f }).plan(roster, quest)

        assertFalse(plan.isReady)
        assertEquals(DeckPlanner.MAX_UPGRADES, plan.upgrades.size)
        assertEquals(plan.upgrades.sortedByDescending { it.forecast.win }, plan.upgrades)
        for (up in plan.upgrades) {
            assertEquals(up.before.number, up.after.number)
            assertEquals(80 to List(3) { 10 }, up.after.growth.level to up.after.growth.skills)
            assertEquals(up.before in plan.deck.members, up.isInParty)
        }
    }

    @Test
    fun `what does not help is not recommended`() {
        assertTrue(DeckPlanner(book, Rating { .1f }).plan(roster(*many), quest).upgrades.isEmpty())
    }

    @Test
    fun `raising unlocks the skills, and Holy Grails are counted`() {
        val hassan = OwnedServant(40, level = 20, maxLevel = 25, lockedSkills = listOf(2, 3))
        val roster = roster(hassan)
        val candidates = DeckPlanner(book, Rating { .1f })
            .candidates(roster.servants, DeckBuilder(book, quest, roster.servants, emptyList()), quest, 8)

        val up = candidates.single()
        assertTrue(up.after.growth.lockedSkills.isEmpty())
        assertEquals(65, book.naturalLevel(up.before.rarity))
        // To 70, 75 and 80
        assertEquals(3, up.grails)
    }

    // -- the cost of a party ------------------------------------------------------------------------

    private val expensive = listOf(12, 351, 47, 15, 17, 20, 23, 64, 1).map {
        OwnedServant(it, level = 60, maxLevel = 90)
    }.toTypedArray()
    private val costs = PartyCosts(AccountSamples.catalog)
    private fun limit(limit: Int) = DeckLimit(limit) { servant, ce -> costs.of(servant.number, ce?.number) }

    @Test
    fun `only parties within the cost are recommended`() {
        val ces = listOf(OwnedCraftEssence(KALEIDOSCOPE, copies = 3, limitBreaks = 4, level = 100, fullCopies = 1))
        val roster = roster(*expensive, craftEssences = ces)

        for (highest in listOf(28, 35, 50, 64)) {
            val limit = limit(highest)
            val parties = DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit).parties()
            assertTrue(parties.isNotEmpty())
            for (party in parties) {
                assertEquals(6, party.members.map { it.number }.toSet().size)
                // The support takes the place of the last one
                val five = party.members.zip(party.ces).take(5).sumOf { (servant, ce) ->
                    costs.of(servant.number, ce?.number)
                }
                assertTrue(five <= highest, "$five of $highest")
            }

            val plan = DeckPlanner(book, Rating { .1f + it * .001f }).plan(roster, quest, limit)
            assertTrue(limit.fits(plan.deck.members, plan.deck.ces))
        }
    }

    @Test
    fun `a party that fits stays as it is`() {
        val roster = roster(*expensive)
        fun parties(limit: DeckLimit?) =
            DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit).parties()
                .map { it.members to it.ces }

        assertEquals(parties(null), parties(limit(200)))
    }

    @Test
    fun `an account whose servants all cost too much is told`() {
        assertFailsWith<IllegalArgumentException> {
            DeckPlanner(book, Rating { .1f }).plan(roster(*expensive), quest, limit(20))
        }
    }

    private companion object {
        const val FIRST_BATTLE = "camelot_gawain"
        const val KALEIDOSCOPE = 34
        const val UNKNOWN = 9_999
    }
}
