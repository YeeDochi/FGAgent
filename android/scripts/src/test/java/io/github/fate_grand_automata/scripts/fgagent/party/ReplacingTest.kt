package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class ReplacingTest {
    private val costs = PartyCosts(
        Catalog(
            servants = (1..20).associateWith { CardInfo(it, "$it", rarity = 1 + it % 5) },
            craftEssences = (1..9).associateWith { CardInfo(it, "$it", rarity = 1 + it % 5) },
            materials = emptyList(),
            items = emptyMap(),
        ),
    )

    /** @param there servant to Craft Essence, by place. The support is in the third one */
    private fun replacing(
        members: List<PartyMember>,
        there: Map<Int, Pair<Int, Int?>>,
        isCertain: Boolean = true,
        bare: Set<Int> = emptySet(),
        readable: Set<DeckCeKey> = emptySet(),
        known: List<PartyMember> = emptyList(),
        mixed: Set<Int> = emptySet(),
    ) = Replacing(
        members,
        support = 2,
        stay = emptyMap(),
        others = there.mapValues { (_, who) -> ShownMember(who.first, who.second) },
        known,
        isCertain,
        bare,
        readable,
        costs,
        mixed,
    )

    private fun member(servant: Int, craftEssence: Int? = null) = PartyMember(servant, 1, craftEssence)
    private val Replacing.places get() = steps.associate { it.place to it.member.servant }

    @Test
    fun `nobody is taken out for a party of others`() {
        val plan = replacing(
            listOf(6, 7, 8, 9, 10).map { member(it, it - 5) },
            mapOf(0 to (1 to 6), 1 to (2 to null), 3 to (3 to 7), 4 to (4 to null), 5 to (5 to null)),
        )

        assertEquals(emptySet(), plan.emptied)
        assertEquals(mapOf(0 to 6, 1 to 7, 3 to 8, 4 to 9, 5 to 10), plan.places)
    }

    @Test
    fun `two change their places with their Craft Essences`() {
        val plan = replacing(
            listOf(member(3), member(2, 5), member(1, 4)),
            mapOf(0 to (1 to 4), 1 to (2 to 5), 3 to (3 to null)),
        )

        assertEquals(emptySet(), plan.emptied)
        assertEquals(mapOf(0 to 3, 1 to 2, 3 to 1), plan.places)
        assertEquals(1, plan.steps.count { it.isMoving })
        assertTrue(plan.steps.all { it.isWearing })
    }

    @Test
    fun `the same Craft Essence with other limit breaks is not the right one`() {
        val there = mapOf(0 to (1 to 4), 1 to (2 to null))
        val full = PartyMember(1, 1, 4, isFull = true)

        assertTrue(replacing(listOf(full, member(2)), there, known = listOf(full)).steps.all { it.isWearing })
        val plan = replacing(listOf(full, member(2)), there, known = listOf(member(1, 4)))
        assertEquals(setOf(0), plan.emptied)
        assertEquals(listOf(0), plan.steps.filter { !it.isWearing }.map { it.place })
    }

    @Test
    fun `nobody knows which copy is worn, so the right one is put on`() {
        val there = mapOf(0 to (1 to 4), 1 to (2 to null))
        val plan = replacing(listOf(PartyMember(1, 1, 4, isFull = true), member(2)), there, mixed = setOf(4))

        assertEquals(listOf(0), plan.steps.filter { !it.isWearing }.map { it.place })
    }

    @Test
    fun `somebody new gets the place with the right Craft Essence`() {
        val known = listOf(member(1, 4), member(2, 5), member(3, 6))
        val plan = replacing(
            listOf(member(6, 5), member(7, 4), member(8, 6)),
            mapOf(0 to (1 to 4), 1 to (2 to 5), 3 to (3 to 6)),
            known = known,
        )

        assertEquals(emptySet(), plan.emptied)
        assertEquals(mapOf(0 to 7, 1 to 6, 3 to 8), plan.places)
        assertTrue(plan.steps.all { it.isWearing })
        // Nobody knows the limit breaks
        val other = replacing(listOf(member(6, 5), member(7, 4)), mapOf(0 to (1 to 4), 1 to (2 to 5)))
        assertTrue(other.steps.none { it.isWearing })
    }

    @Test
    fun `a Craft Essence is waited for`() {
        val plan = replacing(listOf(member(6, 5), member(7, 4)), mapOf(0 to (1 to null), 1 to (2 to 5)))

        assertEquals(emptySet(), plan.emptied)
        assertEquals(listOf(1, 0), plan.steps.map { it.place })
    }

    @Test
    fun `one is taken out if two wait for the Craft Essences of each other`() {
        val plan = replacing(listOf(member(1, 5), member(2, 4)), mapOf(0 to (1 to 4), 1 to (2 to 5)))

        assertEquals(1, plan.emptied.size)
    }

    @Test
    fun `two may have the same Craft Essence`() {
        val plan = replacing(listOf(member(6, 5), member(7, 5)), mapOf(0 to (1 to null), 1 to (2 to 4)))

        assertEquals(emptySet(), plan.emptied)
        assertEquals(2, plan.steps.size)
    }

    @Test
    fun `a Craft Essence that nobody recognises may be the wanted one`() {
        val members = listOf(member(6, 5), member(7, 4))
        val there = mapOf(0 to (1 to null), 1 to (2 to null))

        val both = setOf(DeckCeKey(4, false), DeckCeKey(5, false))
        assertEquals(emptySet(), replacing(members, there, isCertain = false, readable = both).emptied)
        // No.1 or No.2 may have the one of No.6
        val plan = replacing(members, there, isCertain = false, readable = setOf(DeckCeKey(4, false)))
        assertEquals(setOf(0), plan.emptied)
        assertEquals(listOf(1, 0), plan.steps.map { it.place })
        // It would stay with somebody who should have none
        val bare = listOf(member(6), member(7))
        assertEquals(setOf(0, 1), replacing(bare, there, isCertain = false).emptied)
        // The mark in the place says that there is none
        assertEquals(setOf(1), replacing(bare, there, isCertain = false, bare = setOf(0)).emptied)
    }

    /** Played through as the game does it. A Craft Essence is only taken if nobody else has it, and there is one of each. */
    @Test
    fun `every party can be made from every other one`() {
        val random = Random(1)
        var emptied = 0
        repeat(3000) {
            fun craftEssences() = (1..9).shuffled(random).take(5).map { it.takeIf { random.nextInt(3) > 0 } }
            fun party(size: Int) = (1..8).shuffled(random).take(size).zip(craftEssences())
            val members = party(2 + random.nextInt(4)).map { (servant, craftEssence) -> member(servant, craftEssence) }
            val there = listOf(0, 1, 3, 4, 5).shuffled(random).zip(party(random.nextInt(6))).toMap()
            val before = there.values.map { (servant, craftEssence) -> member(servant, craftEssence) }
            val plan = replacing(members, there, known = if (random.nextBoolean()) before else emptyList())
            val name = "$there -> $members: ${plan.emptied}, ${plan.places}"
            if (members.size == 5) emptied += plan.emptied.size

            val now = there.filterKeys { it !in plan.emptied }.toMutableMap()
            for (step in plan.steps) {
                val (place, member) = step.place to step.member
                assertEquals(now.values.sumOf { costs.of(it.first, it.second) }, step.costBefore, name)
                val from = now.entries.find { it.value.first == member.servant }?.key
                assertEquals(from == place, step.isThere, name)
                assertEquals(from != null && from != place, step.isMoving, name)
                if (step.isMoving) {
                    val other = now[place]
                    now[place] = now.remove(from)!!
                    if (other != null) now[from!!] = other
                } else {
                    now[place] = member.servant to now[place]?.second
                }
                if (!step.isWearing) {
                    assertTrue(now.values.none { it.second == member.craftEssence }, name)
                    now[place] = member.servant to member.craftEssence
                }
            }
            assertEquals(members.map { it.servant to it.craftEssence }.toSet(), now.values.toSet(), name)
            assertEquals(
                members.take(2).map {
                    it.servant
                }.toSet(),
                now.filterKeys { it < 2 }.values.map { it.first }.toSet(),
            )
        }
        println("Taken out for ${emptied / 750.0} of 5")
    }
}
