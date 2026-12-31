package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/**
 * Whatever the scan reads about a servant or a Craft Essence has to change the numbers that the party model gets, or be in the
 * list of what doesn't, with the reason. Most of it was once read, saved and then lost on the way, and nothing said so.
 */
class AccountReachesShebaTest {
    private val details = ServantDetails(fouHp = 1000, fouAtk = 1000)

    /** Emiya: there are upgrades for all of his skills, two for the last one, and for his Noble Phantasm */
    private val servant = OwnedServant(
        EMIYA,
        level = 80,
        maxLevel = 80,
        skills = listOf(5, 5, 5),
        details = details,
    )
    private val ce = OwnedCraftEssence(KALEIDOSCOPE, copies = 1, limitBreaks = 0, level = 20, fullCopies = 0)

    /** With somebody against whom the third append skill of Emiya helps */
    private val quest = Decks.stories.wars.flatMap { it.battles }.map(Decks.stories::quest)
        .first { quest -> quest.enemies.any { it.className == "caster" } }

    private fun numbers(who: OwnedServant = servant, craftEssence: OwnedCraftEssence = ce): FloatArray {
        val roster = DeckRoster.of(Account(servants = listOf(who), craftEssences = listOf(craftEssence)), Decks.book)

        return DeckEncoder(Decks.book, quest)
            .encode(Deck(roster.servants, listOf(roster.craftEssences.firstOrNull())))
    }

    private fun appends(number: Int) = List(5) { if (it + 1 == number) 10 else 0 }

    private val servantChanges = mapOf(
        "number" to listOf(servant.copy(number = 2)),
        "level" to listOf(servant.copy(level = 81)),
        "np" to listOf(servant.copy(np = 2)),
        "skills" to (0..2).map { i -> servant.copy(skills = List(3) { if (it == i) 10 else 5 }) },
        "lockedSkills" to listOf(servant.copy(lockedSkills = listOf(3))),
        "appends" to (2..5).map { servant.copy(appends = appends(it)) },
    )

    private val detailChanges = mapOf(
        "fouHp" to listOf(details.copy(fouHp = 1010)),
        "fouAtk" to listOf(details.copy(fouAtk = 1010)),
        "skillUpgrades" to listOf(listOf(1, 0, 0), listOf(0, 1, 0), listOf(0, 0, 1), listOf(0, 0, 2))
            .map { details.copy(skillUpgrades = it) },
        "npUpgrades" to listOf(details.copy(npUpgrades = 1)),
        "unread" to listOf(details.copy(unread = setOf(AccountValue.RankUps))),
    )

    private val ceChanges = mapOf(
        "number" to listOf(ce.copy(number = BLACK_GRAIL)),
        "level" to listOf(ce.copy(level = 60)),
        "fullCopies" to listOf(ce.copy(limitBreaks = 4, fullCopies = 1)),
        "copies" to listOf(ce.copy(copies = 0)),
    )

    /** Names of all that is saved, from the class itself: whoever adds something has to say here where it goes. */
    private fun fields(type: Class<*>) =
        type.declaredFields.filter { !it.isSynthetic && it.name !in IGNORED }.map { it.name }.toSet()

    @Test
    fun `everything about a servant reaches the model`() {
        assertEquals(fields(OwnedServant::class.java), servantChanges.keys + NOT_FOR_SHEBA.getValue("servant").keys)
        val before = numbers()
        for ((name, changed) in servantChanges) {
            changed.forEachIndexed { i, it ->
                assertFalse(before.contentEquals(numbers(it)), "$name $i makes no difference")
            }
        }
    }

    @Test
    fun `everything about the details reaches the model`() {
        assertEquals(fields(ServantDetails::class.java), detailChanges.keys + NOT_FOR_SHEBA.getValue("details").keys)
        val before = numbers()
        for ((name, changed) in detailChanges) {
            changed.forEachIndexed { i, it ->
                assertFalse(before.contentEquals(numbers(servant.copy(details = it))), "$name $i makes no difference")
            }
        }
    }

    @Test
    fun `everything about a Craft Essence reaches the model`() {
        assertEquals(fields(OwnedCraftEssence::class.java), ceChanges.keys + NOT_FOR_SHEBA.getValue("ce").keys)
        val before = numbers()
        for ((name, changed) in ceChanges) {
            changed.forEachIndexed { i, it ->
                assertFalse(before.contentEquals(numbers(craftEssence = it)), "$name $i makes no difference")
            }
        }
    }

    @Test
    fun `nobody has read the upgrades`() {
        // As many as Korea has
        val all = servant.copy(details = details.copy(skillUpgrades = listOf(1, 1, 2), npUpgrades = 1))

        assertContentEquals(
            numbers(all),
            numbers(servant.copy(details = details.copy(unread = setOf(AccountValue.RankUps)))),
        )
    }

    @Test
    fun `a Craft Essence of a bond is only good for its servant`() {
        val bond = Decks.book.craftEssence(DeckCeKey(BOND_OF_HERACLES, full = true))!!

        assertTrue(bond.effects(HERACLES).isNotEmpty())
        assertTrue(bond.effects(EMIYA).isEmpty() && bond.np(EMIYA) == 0.0)
    }

    private companion object {
        const val EMIYA = 11
        const val HERACLES = 47
        const val KALEIDOSCOPE = 34
        const val BLACK_GRAIL = 48
        const val BOND_OF_HERACLES = 197

        /** Fields that Kotlin adds, for the serializer */
        val IGNORED = setOf("Companion", "\$childSerializers", "\$stable", "MOST_FOUS")

        val NOT_FOR_SHEBA = mapOf(
            "servant" to mapOf(
                "maxLevel" to "What the servant can do now depends on the level. Trismegistus asks for this",
                "cards" to "More cards are for more NP levels, and the best one fights",
                "details" to "Has a test of its own",
                "others" to "A party can only have a servant once, and the best card is the first one",
                "unread" to "What was not read is as if it was not raised",
            ),
            "details" to mapOf("codes" to "On the cards in the battle, so Laplace gets them"),
            "ce" to mapOf("limitBreaks" to "Only all four change what it does, which is in fullCopies"),
        )
    }
}
