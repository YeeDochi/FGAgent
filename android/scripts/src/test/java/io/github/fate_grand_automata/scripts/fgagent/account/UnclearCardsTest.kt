package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.lib_automata.Pixels
import java.io.ByteArrayInputStream
import javax.imageio.ImageIO
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A few cards that are not certain don't stop the scan. The user says in the app what they are. */
class UnclearCardsTest {
    private val infos = mutableMapOf<Pair<Int, Int>, CardInfo>()

    /** There is only one of each, as in the catalog */
    private fun info(number: Int, rarity: Int = 5) =
        infos.getOrPut(number to rarity) { CardInfo(number, "No.$number", rarity, "saber") }
    private val look = Pixels(1, 1, ByteArray(3))

    /** Of the servant [number]. @param isSure whether that is certain */
    private fun card(
        number: Int,
        level: Int? = 90,
        most: Int? = 90,
        skills: List<Int>? = null,
        isSure: Boolean = true,
        rarity: Int = 5,
    ) = Tile(
        0, 0, 0, 0, Metal.Gold, level, most, skills,
        card = info(number, rarity).takeIf { isSure },
        likely = info(number, rarity),
        look = look.takeIf { !isSure || level == null },
    )

    private val ember = Tile(
        0, 0, 0, 0, Metal.Gold, 1, 1,
        card = CardInfo(0, "Ember", 5, kind = CardInfo.Kind.Ember), className = "ALL",
    )

    private fun listOf(cards: List<Tile>): Cards = cards.withIndex().associate { (i, tile) -> i to tile }

    /** Everybody is at level 90 with the same skills */
    private fun lists(
        numbers: List<Int> = (1..10).toList(),
        levels: (Int) -> Tile = { card(it) },
        nps: (Int) -> Tile = { card(it, 2, 5) },
        skills: (Int) -> Tile = { card(it, skills = listOf(10, 6, 0)) },
        appends: (Int) -> Tile = { card(it, skills = listOf(0, 10, 0, 0, 0)) },
    ) = ServantLists(
        listOf(numbers.map(levels) + ember),
        listOf(numbers.map(nps)),
        listOf(numbers.map(skills)),
        listOf(numbers.map(appends)),
        listOf(numbers.map(skills)),
    )

    private fun usual(number: Int) = OwnedServant(
        number,
        90,
        90,
        2,
        listOf(10, 6, 1),
        lockedSkills = listOf(3),
        appends = listOf(0, 10, 0, 0, 0),
    )

    @Test
    fun `nothing is asked if all is certain`() {
        val account = Account().with(lists())

        assertEquals((1..10).map(::usual), account.servants)
        assertEquals(emptyList(), account.unclear)
        assertEquals(mapOf("5*/ALL" to 1), account.materials.embers)
    }

    @Test
    fun `what the details said stays when the lists are read again`() {
        val details = ServantDetails(1000, 980, listOf(0, 1, 0), npUpgrades = 1, codes = listOf(0, 122, 0, 0, 0))
        val lists = lists()
        val before = Account(listOf(OwnedServant(3, 80, 90, details = details)))
        val changes = ServantChanges(emptyMap(), lists.bySkill, lists.byAppend, lists.byNp)
        val known = Account().with(lists).copy(servants = (1..10).map { usual(it).copy(level = 80, details = details) })

        assertEquals(details, before.with(lists).servants.single { it.number == 3 }.details)
        assertEquals(List(10) { details }, known.with(changes).servants.map { it.details })
        assertEquals(List(10) { 90 }, known.with(changes).servants.map { it.level })
        val card = UnclearCard(AccountPart.Servants, 3, isKnown = true)
        assertEquals(details, before.copy(unclear = listOf(card)).with(card, usual(3)).servants.single().details)
    }

    @Test
    fun `after the details of all, the lists say the rest`() {
        val details = ServantDetails(1000, 980, listOf(0, 1, 0), npUpgrades = 1, codes = listOf(0, 122, 0, 0, 0))
        val asked = UnclearCard(AccountPart.Servants, 2, isKnown = true, level = 90)
        val account = Account(
            listOf(usual(1).copy(details = details), usual(9)),
            opened = listOf(1),
            unclear = listOf(asked),
        )
        val cards = listOf(
            listOf(
                card(1),
                card(2),
                card(1),
                card(3, level = null),
                card(4, isSure = false),
                card(5, 1, 80),
                card(6, 1, 80),
            ) +
                ember,
        )
        val byNp: Cards = listOf(listOf(card(1, 2, 5), card(5, 3, 5)))
        val now = account.withOpened(cards, byNp)
        val young = OwnedServant(6, 1, 80, lockedSkills = listOf(2, 3))
        val seen = listOf(usual(1).copy(details = details, cards = 2), young.copy(number = 5, np = 3), young)

        // The card that looks like 4 could be 9
        assertEquals(seen + usual(9), now.servants)
        assertEquals(listOf(2 to true, 4 to false, 3 to true), now.unclear.map { it.guess to it.isKnown })
        assertEquals(emptyList(), now.opened)
        // Otherwise 9 isn't in the list any more, unless some cards of the game were not seen
        val certain = cards.filterValues { it.card != null }
        assertEquals(seen, account.withOpened(certain, byNp).servants)
        assertEquals(seen + usual(9), account.withOpened(certain, byNp, isWhole = false).servants)
    }

    /** Both have no other card, or 77 has one that looks like 5 in another outfit. */
    @Test
    fun `nobody is removed while it is open whose card one of them is`() {
        val lost = usual(77).copy(level = 80, details = ServantDetails(1000), others = listOf(OwnedServant(77, 60)))
        val account = Account(listOf(usual(5), lost))
        val doubt = card(5, isSure = false)
        val now = account.withOpened(listOf(listOf(card(5), doubt)), emptyMap())

        assertEquals(account.servants, now.servants)
        assertEquals(UnclearCard(AccountPart.Servants, 5, level = 90, maxLevel = 90, look = look), now.unclear.single())
        assertEquals(account.servants, account.withOpened(listOf(listOf(doubt, doubt)), emptyMap()).servants)
        // The whole lists of a build without the details
        val lists = lists(listOf(5))
        val levels = listOf(lists.byLevel.values.toList().dropLast(1) + doubt)
        val listed = account.with(ServantLists(levels, lists.byNp, lists.bySkill, lists.byAppend, lists.newest))
        assertEquals(setOf(usual(5), lost), listed.servants.toSet())
        assertEquals(listOf(5 to false), listed.unclear.map { it.guess to it.isKnown })

        // 5 stays too if the card of 5 is the one that is not certain the next time. The answer makes it that of 77
        val answered = now.with(now.unclear.single(), usual(77))
        assertEquals(mapOf(5 to 77), answered.answers[AccountPart.Servants])
        val taken = doubt.copy(card = info(77))
        val next = answered.withOpened(listOf(listOf(taken, taken)), emptyMap())
        assertEquals(setOf(5, 77), next.servants.map { it.number }.toSet())
        assertEquals(emptyList(), next.unclear)
        // Without such a card, whoever is not in the list is gone
        assertEquals(listOf(77), answered.withOpened(listOf(listOf(card(77))), emptyMap()).servants.map { it.number })
    }

    @Test
    fun `a servant at level 1 behind the embers who is not certain is asked about`() {
        val account = Account(listOf(usual(1), low(77)))
        fun behind(tile: Tile) = account.withOpened(listOf(listOf(card(1), ember, tile, ember)), emptyMap())
        val asked = behind(lowCard(5).copy(card = null))

        assertTrue(low(77) in asked.servants)
        assertEquals(listOf(5, false, 1), asked.unclear.single().run { listOf(guess, isKnown, level) })
        // It could be an ember as well. Then nobody can answer, but 77 stays
        val unread = behind(card(5, null, null, isSure = false))
        assertTrue(low(77) in unread.servants)
        assertEquals(emptyList(), unread.unclear)
    }

    /** Nobody opens them, so the user is the only one who knows. */
    @Test
    fun `what the user said about a servant at level 1 stays`() {
        val raised = OwnedServant(5, 1, 80, 3, listOf(6, 4, 1), listOf(3), details = ServantDetails(1000))
        val now = Account(listOf(raised)).withOpened(listOf(listOf(card(5, 1, 80))), listOf(listOf(card(5, 3, 5))))

        assertEquals(listOf(raised), now.servants)
    }

    /** Of servants at level 1 who were not opened. The list by NP level shows that level instead. */
    private fun Account.withLow(levels: List<Tile>, nps: List<Tile>, values: Set<AccountValue> = AccountValue.ALL) =
        withOpened(listOf(levels), listOf(nps), values)

    private fun low(number: Int, np: Int = 1) = OwnedServant(number, 1, 50, np, lockedSkills = listOf(2, 3))
    private fun lowCard(number: Int) = card(number, 1, 50)

    @Test
    fun `an NP level that is not certain changes nothing and is asked about`() {
        val before = Account(listOf(low(5, np = 5), low(6, np = 2), low(7, np = 3), low(8)))
        val levels = (5..8).map(::lowCard)
        val nps = listOf(card(5, 4, 5, isSure = false), card(7, null, 5), card(8, 2, 5, isSure = false))
        val now = before.withLow(levels, nps)

        assertEquals(before.servants, now.servants)
        // The two that are not certain may be somebody else, so only what the picture shows is in the question
        val (first, second) = now.unclear
        assertEquals(UnclearCard(AccountPart.Servants, 5, np = 4, look = look), first)
        assertEquals(UnclearCard(AccountPart.Servants, 8, np = 2, look = look), second)
        // No. 6 is not in the list, though the NP level never falls, and that of No. 7 is not readable
        val locked = UnclearCard(AccountPart.Servants, 6, isKnown = true, 1, 50, null, listOf(1, 0, 0), List(5) { 0 })
        assertEquals(listOf(locked, locked.copy(guess = 7, look = look)), now.unclear.drop(2))
        assertEquals(low(6, np = 3), now.with(now.unclear[2], low(6, np = 3)).servants[1])

        // The next time all is certain, so it wins and nobody has to answer any more
        val later = now.withLow(levels, listOf(card(5, 4, 5), card(6, 2, 5), card(7, 3, 5)))
        assertEquals(listOf(4, 2, 3, 1), later.servants.map { it.np })
        assertEquals(emptyList(), later.unclear)
    }

    @Test
    fun `an NP card is asked about until the user says whose it is`() {
        val before = Account(listOf(low(5), usual(77)))
        val levels = listOf(card(77), lowCard(5))
        val doubt = card(5, 3, 5, isSure = false)
        val now = before.withLow(levels, listOf(doubt))
        val asked = now.unclear.single()

        assertEquals(listOf(5, false, null, 3), asked.run { listOf(guess, isKnown, level, np) })
        assertEquals(before.servants.toSet(), now.servants.toSet())
        // The same screens again. Now the answer says who it is
        val answered = now.with(asked, usual(77).copy(np = 3))
        val again = answered.withLow(levels, listOf(doubt.copy(card = info(77))))
        assertEquals(listOf(usual(77).copy(np = 3), low(5)), again.servants)
        assertEquals(emptyList(), again.unclear)
        // Or it really was 5
        val same = now.with(asked, low(5, np = 3)).withLow(levels, listOf(doubt.copy(card = info(5))))
        assertEquals(listOf(usual(77), low(5, np = 3)), same.servants)
        assertEquals(emptyList(), same.unclear)
    }

    /** The one whose card it is would count as NP level 1. */
    @Test
    fun `an NP card is asked about if the servant whom it looks like has none left`() {
        val doubt = card(5, 3, 5, isSure = false)
        fun asked(account: Account) = account.unclear.map { listOf(it.guess, it.isKnown, it.np) }
        val question = listOf(listOf(5, false, 3))
        val opened = Account(listOf(usual(5)))

        assertEquals(question, asked(opened.withLow(listOf(card(5), lowCard(6)), listOf(card(5, 2, 5), doubt))))
        // The details of 5 have said another level
        assertEquals(question, asked(opened.withLow(listOf(card(5), lowCard(6)), listOf(doubt))))
        // 5 is at level 1 as well, with a higher level that is certain
        val low = Account().withLow(listOf(lowCard(5), lowCard(6)), listOf(card(5, 4, 5), doubt))
        assertEquals(question, asked(low))
        assertEquals(listOf(4, 1), low.servants.map { it.np })
        // Nobody can read the level, but it isn't that of 5
        val dark = card(5, null, 5, isSure = false)
        assertEquals(listOf(listOf(5, false, null)), asked(opened.withLow(listOf(card(5)), listOf(dark))))
    }

    @Test
    fun `what still can't be read is asked for again, and what the user has filled in stays until then`() {
        val levels = listOf(lowCard(5), lowCard(7))
        // Nobody can read the level of 5, and 7 is missing in the list
        val nps = listOf(card(5, null, 5))
        val now = Account(listOf(low(5), low(7, np = 2))).withLow(levels, nps)
        assertEquals(listOf(5 to true, 7 to true), now.unclear.map { it.guess to it.isKnown })

        val answered = now.with(now.unclear[0], low(5, np = 3)).with(now.unclear[1], low(7, np = 2))
        assertEquals(emptyMap(), answered.answers)
        val again = Account.parse(answered.toJson()).withLow(levels, nps)
        assertEquals(listOf(low(5, np = 3), low(7, np = 2)), again.servants)
        assertEquals(now.unclear, again.unclear)
    }

    /** Two questions are about 77: the card that looks like 5, and the skills that no scan could read. */
    @Test
    fun `what the user says about a card always counts`() {
        val old = OwnedServant(77, 80, 80).copy(cards = 2, details = ServantDetails(1000))
        val who = UnclearCard(AccountPart.Servants, 5, np = 3)
        val skills = UnclearCard(AccountPart.Servants, 77, isKnown = true, 80, 80, 1, null, List(5) { 0 })
        val account = Account(listOf(low(5), old), unclear = listOf(who, skills))
        val said = OwnedServant(77, 80, 80, 3, listOf(10, 10, 10))
        val now = account.with(who, said)

        assertEquals(said.copy(cards = 2, details = old.details), now.servants[1])
        assertEquals(emptyList(), now.unclear)
        // Even if the account had something higher, because that may have been wrong
        assertEquals(60, account.with(who, said.copy(level = 60, maxLevel = 60)).servants[1].level)
    }

    /** The user has seen one of the two cards that look like 5, and it was that of 77. */
    @Test
    fun `nobody is removed if one answer is used for two cards`() {
        for (who in listOf(77, 5)) {
            val account = Account(listOf(usual(5), usual(77), usual(88)))
            fun taken(card: Tile) = card.copy(card = info(who))
            val doubt = taken(card(5, isSure = false))

            val one = account.withOpened(listOf(listOf(card(5), card(77), doubt)), emptyMap())
            assertEquals(setOf(5, 77), one.servants.map { it.number }.toSet())
            val two = account.withOpened(listOf(listOf(card(5), doubt, doubt)), emptyMap())
            assertEquals(setOf(5, 77, 88), two.servants.map { it.number }.toSet())
            // The whole lists of a build without the details
            val lists = lists(listOf(5, 100, 101), levels = { if (it == 5) card(it) else doubt })
            val levels = AccountValue.allBut("npLevels,skills,appendSkills")
            val few = ServantLists(lists.byLevel, emptyMap(), emptyMap(), emptyMap(), lists.newest)
            assertEquals(setOf(5, 77, 88), account.with(few, levels).servants.map { it.number }.toSet())
        }
    }

    /** The question shows the levels of the one whom the scan took it for. The page fills in those of the other one. */
    @Test
    fun `somebody else than the scan believed keeps what is known`() {
        val strong = OwnedServant(77, 90, 90, 1, List(3) { 10 })
            .copy(details = ServantDetails(1000), others = listOf(OwnedServant(77, 60)))
        val asked = UnclearCard(AccountPart.Servants, 5, isKnown = true, 1, 50, null, listOf(1, 0, 0), List(5) { 0 })
        val account = Account(listOf(low(5), strong), unclear = listOf(asked))

        val said = OwnedServant(77, 90, 90, 3, List(3) { 10 })
        assertEquals(listOf(low(5), strong.copy(np = 3)), account.with(asked, said).servants)
        // The servant whom it asks about gets just what the user says
        assertEquals(low(5, np = 2), account.with(asked, low(5, np = 2)).servants[0])
    }

    @Test
    fun `a card that is not certain can confirm the NP level that is known`() {
        // The user has corrected it, or a list has said so
        val before = Account(listOf(low(5, np = 5)))
        val now = before.withLow(listOf(lowCard(5)), listOf(card(5, 5, 5, isSure = false)))

        assertEquals(before.servants, now.servants)
        assertEquals(emptyList(), now.unclear)
    }

    @Test
    fun `nothing is made up for a new servant at level 1`() {
        val levels = listOf(lowCard(5), card(6, 1, null), lowCard(7))
        val now = Account().withLow(levels, listOf(card(5, 3, 5, isSure = false)))

        assertEquals(listOf(low(7)), now.servants)
        assertEquals(
            listOf(listOf(5, false, null, null, 3), listOf(6, true, 1, null, 1)),
            now.unclear.map { listOf(it.guess, it.isKnown, it.level, it.maxLevel, it.np) },
        )
    }

    @Test
    fun `an NP card that looks like nobody of the list is asked about`() {
        val now = Account().withLow(listOf(lowCard(5)), listOf(card(77, 4, 5, isSure = false)))
        val asked = now.unclear.single()

        assertEquals(listOf(77, false, null, 4), listOf(asked.guess, asked.isKnown, asked.level, asked.np))
        // Those above level 1 were opened, so their cards in this list say nothing new
        val raised = Account(listOf(usual(1))).withLow(listOf(card(1)), listOf(card(1, 2, 5, isSure = false)))
        assertEquals(listOf(usual(1)), raised.servants)
        assertEquals(emptyList(), raised.unclear)
    }

    @Test
    fun `NP levels that are left out are not asked about`() {
        val values = AccountValue.allBut("npLevels")
        val now = Account(listOf(low(5, np = 5))).withLow(listOf(lowCard(5), lowCard(6)), emptyList(), values)

        assertEquals(listOf(low(5, np = 5), low(6).copy(unread = setOf(AccountValue.NpLevels))), now.servants)
        assertEquals(emptyList(), now.unclear)
    }

    @Test
    fun `another list tells who it is`() {
        // The text over the portrait hides much of it in the list of skills
        val account = Account().with(lists(skills = { card(it, skills = listOf(10, 6, 0), isSure = it != 4) }))

        assertEquals((1..10).map(::usual), account.servants)
        assertEquals(emptyList(), account.unclear)
    }

    @Test
    fun `somebody who is not certain in any list is left out and asked about`() {
        fun isSure(number: Int) = number != 4
        val account = Account().with(
            lists(
                levels = { card(it, isSure = isSure(it)) },
                nps = { card(it, 2, 5, isSure = isSure(it)) },
                skills = { card(it, skills = listOf(10, 6, 0), isSure = isSure(it)) },
                appends = { card(it, skills = listOf(0, 10, 0, 0, 0), isSure = isSure(it)) },
            ),
        )

        assertEquals((1..10).filter(::isSure).map(::usual), account.servants)
        val asked = account.unclear.single()
        assertEquals(
            UnclearCard(
                AccountPart.Servants, 4, isKnown = false, 90, 90, 2,
                listOf(
                    10,
                    6,
                    0,
                ),
                listOf(0, 10, 0, 0, 0), look = look,
            ),
            asked,
        )

        // It is somebody else, and stays that
        val answered = account.with(asked, usual(40))
        assertEquals(usual(40), answered.servants.last())
        assertEquals(emptyList(), answered.unclear)
        assertEquals(mapOf(4 to 40), answered.answers[AccountPart.Servants])
    }

    @Test
    fun `a card like that of another servant is not mixed up with them`() {
        fun list(tile: Tile, doubt: Tile) =
            listOf((1..10).map { tile.copy(card = info(it), likely = info(it)) } + doubt)
        fun list(skills: List<Int>) =
            list(card(1, skills = skills), card(4, 100, 100, skills = List(skills.size) { 10 }, isSure = false))
        val account = Account().with(
            ServantLists(
                list(card(1), card(4, 100, 100, isSure = false)),
                list(card(1, 2, 5), card(4, 5, 5, isSure = false)),
                list(listOf(10, 6, 0)),
                list(listOf(0, 10, 0, 0, 0)),
                list(listOf(10, 6, 0)),
            ),
        )

        assertEquals((1..10).map(::usual), account.servants)
        val asked = account.unclear.single()
        assertEquals(listOf(4, 100, 5, listOf(10, 10, 10)), listOf(asked.guess, asked.level, asked.np, asked.skills))
        assertEquals(false, asked.isKnown)
        // It is a second card of the same servant, and the page has filled in the best of both
        assertEquals(OwnedServant(4, 100, 100, 5), account.with(asked, OwnedServant(4, 100, 100, 5)).servants[3])
    }

    @Test
    fun `a level that nobody can read is asked for, and the old one stays until then`() {
        val old = usual(4).copy(level = 80)
        val account = Account(listOf(old)).with(
            lists(
                levels = { card(it, level = 90.takeIf { _ -> it != 4 }, most = 90.takeIf { _ -> it != 4 }) },
                skills = { number ->
                    val level = 90.takeIf { number != 4 }
                    card(number, level, level, skills = listOf(10, 6, 0))
                },
                nps = { card(it, 2.takeIf { _ -> it != 5 }, 5) },
            ),
        )

        // The list of append skills shows the level of number 4 too
        assertEquals(usual(4), account.servants.first { it.number == 4 })
        val asked = account.unclear.single()
        assertEquals(listOf(5, true, 90, null), listOf(asked.guess, asked.isKnown, asked.level, asked.np))
        assertTrue(account.servants.none { it.number == 5 })

        val answered = account.with(asked, usual(5).copy(np = 5))
        assertEquals(5, answered.servants.last().np)
        assertEquals(emptyMap(), answered.answers)
        assertEquals(
            listOf(usual(5)),
            Account(listOf(usual(5))).with(
                lists(listOf(5), nps = {
                    card(it, null, 5)
                }),
            ).servants,
        )
    }

    @Test
    fun `a servant who is taken for another one in one list`() {
        val account = Account().with(lists(nps = { card(if (it == 4) 77 else it, 2, 5) }))

        assertEquals(listOf(4 to true, 77 to false), account.unclear.map { it.guess to it.isKnown })
        // Whoever corrects one of them doesn't have to do the other one too
        val (known, wrong) = account.unclear
        assertEquals(listOf(wrong), account.with(known, usual(4)).unclear)
        assertEquals(emptyList(), account.with(wrong, usual(4)).unclear)
        assertEquals(listOf(known), account.without(wrong).unclear)
    }

    // -- what the build leaves out ----------------------------------------------------------------

    private val noAppends = AccountValue.allBut("appendSkills")

    private fun ServantLists.withoutAppends() = ServantLists(byLevel, byNp, bySkill, emptyMap(), newest)

    @Test
    fun `append skills that are left out are not asked about, and it shows`() {
        val account = Account().with(lists().withoutAppends(), noAppends)
        val unknown = setOf(AccountValue.AppendSkills)

        assertEquals(emptyList(), account.unclear)
        assertEquals((1..10).map { usual(it).copy(appends = List(5) { 0 }, unread = unknown) }, account.servants)
        // A battle looks at the party on the screen instead
        assertNull(account.levels(1)!!.append2)
        assertEquals(10, Account(listOf(usual(1))).levels(1)!!.append2)
    }

    @Test
    fun `a battle knows the command codes only if they were read`() {
        fun codes(details: ServantDetails?) = Account(listOf(usual(1).copy(details = details))).levels(1)!!.codes
        val read = ServantDetails(codes = listOf(0, 6, 0, 0, 0))

        assertEquals(read.codes, codes(read))
        assertNull(codes(null))
        assertNull(codes(read.copy(unread = setOf(AccountValue.CommandCodes))))
    }

    @Test
    fun `what is left out stays as it was`() {
        val before = Account((1..10).map(::usual))
        val account = before.with(lists(skills = { card(it, skills = listOf(10, 9, 9)) }).withoutAppends(), noAppends)

        assertEquals(listOf(0, 10, 0, 0, 0), account.servants[0].appends)
        assertEquals(listOf(10, 9, 9), account.servants[0].skills)
        assertEquals(emptySet(), account.servants[0].unread)
        // The other way round, and only with the level
        val levels = AccountValue.allBut("npLevels,skills,appendSkills")
        val few = ServantLists(lists().byLevel, emptyMap(), emptyMap(), emptyMap(), lists().newest)
        assertEquals(before.servants, before.with(few, levels).servants)
        assertEquals(AccountValue.inLists, Account().with(few, levels).servants[0].unread)
    }

    @Test
    fun `only what changed, without append skills`() {
        val top = listOf(card(11, 70, 70, listOf(4, 4, 4))) + (1..10).map { card(it, skills = listOf(10, 6, 0)) }
        val changes = ServantChanges(emptyMap(), listOf(top), emptyMap(), listOf((1..10).map { card(it, 2, 5) }))
        val account = before.with(changes, noAppends)

        assertEquals(emptyList(), account.unclear)
        assertEquals(before.servants.take(10), account.servants.take(10))
        assertEquals(70 to listOf(4, 4, 4), account.servants[10].run { level to skills })
    }

    @Test
    fun `if it is read again later, all servants are read once`() {
        val read = mapOf(AccountPart.Servants to 1L)
        val account = Account(readAt = read).with(lists().withoutAppends(), noAppends)

        assertTrue(account.isComplete(noAppends))
        assertFalse(account.isComplete())
        val now = account.with(lists())
        assertTrue(now.isComplete())
        // Nobody has grown, they were only not known
        assertEquals(emptyList(), now.changesSince(account))
        assertFalse(Account().isComplete(noAppends))
    }

    @Test
    fun `lists that hardly fit together are still refused`() {
        assertFailsWith<ScanException> { Account().with(lists(nps = { card(it + 100, 2, 5) })) }
        val all = (1..70).toList()
        assertFailsWith<ScanException> {
            Account().with(
                lists(
                    all,
                    { card(it, isSure = false) },
                    { card(it, 1, 5, isSure = false) },
                    { card(it, skills = listOf(1, 0, 0), isSure = false) },
                    { card(it, skills = List(5) { 0 }, isSure = false) },
                ),
            )
        }
    }

    @Test
    fun `embers that are not certain are not counted and not asked about`() {
        val odd = ember.copy(card = null, className = null, likely = info(3), level = null, maxLevel = null)
        val lists = lists()
        val levels = lists.byLevel + mapOf(20 to odd, 21 to ember, 22 to ember.copy(className = null))
        val account = Account().with(ServantLists(levels, lists.byNp, lists.bySkill, lists.byAppend, lists.newest))

        assertEquals(emptyList(), account.unclear)
        assertEquals(mapOf("5*/ALL" to 2), account.materials.embers)
    }

    // -- only what is new -------------------------------------------------------------------------

    private val before = Account(
        (1..10).map(::usual) + (11..30).map { OwnedServant(it, 1, 50, lockedSkills = listOf(2, 3)) },
        newest = (30 downTo 1).toList(),
    )

    private fun changes(newest: List<Tile> = emptyList(), top: List<Tile> = emptyList(), isUnread: Boolean = false) =
        ServantChanges(
            listOf(newest + (30 downTo 1).map { card(it, skills = listOf(1, 0, 0)) }),
            listOf((1..10).map { card(it, skills = listOf(10, 6, 0)) } + top.map { it.copy(skills = listOf(4, 4, 4)) }),
            listOf(
                (1..10).map { card(it, skills = listOf(0, 10, 0, 0, 0)) } +
                    top.map { it.copy(skills = List(5) { 0 }.takeIf { !isUnread }) },
            ),
            listOf((1..10).map { card(it, 2, 5) }),
        )

    @Test
    fun `a new servant who is not certain is asked about after a short scan too`() {
        val known = before.with(changes())
        assertEquals(before.servants, known.servants)
        assertEquals(emptyList(), known.unclear)

        val account = before.with(
            changes(
                listOf(card(50, null, null, listOf(1, 0, 0), isSure = false, rarity = 4)),
                listOf(card(51, 60, isSure = false)),
            ),
        )
        assertEquals(before.servants, account.servants)
        val (raised, new) = account.unclear.sortedByDescending { it.guess }
        assertEquals(
            listOf(50, 1, 40, 1, listOf(1, 0, 0)),
            listOf(new.guess, new.level, new.maxLevel, new.np, new.skills),
        )
        assertEquals(
            listOf(51, 60, 90, 1, listOf(4, 4, 4)),
            with(raised) {
                listOf(guess, level, maxLevel, np, skills)
            },
        )
        assertEquals(50, account.newest[0])

        // The questions stay until they are answered
        assertEquals(account.unclear, account.with(changes()).unclear)
    }

    @Test
    fun `only an NP level says nothing about the rest of a card`() {
        val changes = changes()
        val byNp = listOf(changes.byNp.values.toList() + card(40, 3, 5, isSure = false))
        val account = before.with(ServantChanges(changes.newest, changes.bySkill, changes.byAppend, byNp))

        assertEquals(before.servants, account.servants)
        assertEquals(UnclearCard(AccountPart.Servants, 40, np = 3, look = look), account.unclear.single())
    }

    /** 5 can't be read in one list, and somebody who looks like 5 is in all of them. */
    @Test
    fun `the levels of somebody else are not filled in for a servant who is certain`() {
        val lists = lists(nps = { card(it, 2.takeIf { _ -> it != 5 }, 5) })
        fun joined(cards: Cards, skills: List<Int>?, level: Int = 100, most: Int = 100) =
            listOf(cards.values.filter { it !== ember } + card(5, level, most, skills, isSure = false))
        val account = Account().with(
            ServantLists(
                joined(lists.byLevel, null),
                joined(lists.byNp, null, 5, 5),
                joined(lists.bySkill, listOf(10, 10, 10)),
                joined(lists.byAppend, List(5) { 10 }),
                lists.newest,
            ),
        )

        assertEquals(listOf(5, false, 100, 5), account.unclear.single().run { listOf(guess, isKnown, level, np) })
    }

    /**
     * Such a servant was removed once. But a list that ended too early looks the same, and only a scan that knows how
     * many cards the game has can tell.
     */
    @Test
    fun `a short scan removes nobody`() {
        val whole = changes()
        val changes = ServantChanges(
            whole.newest,
            whole.bySkill.filterKeys { it < 8 },
            whole.byAppend.filterKeys { it < 8 },
            whole.byNp.filterKeys { it < 8 },
        )
        val now = before.with(changes)

        assertEquals(before.servants, now.servants)
        assertEquals(emptyList(), now.unclear)
        // The whole lists do
        assertEquals((1..8).toList(), before.with(lists((1..8).toList())).servants.map { it.number })
    }

    @Test
    fun `append skills that nobody can read don't change what is known`() {
        val account = before.with(changes(top = listOf(card(11, 60)), isUnread = true))

        assertEquals(before.servants, account.servants)
        val asked = account.unclear.single()
        assertEquals(listOf(11, true, 60, null), listOf(asked.guess, asked.isKnown, asked.level, asked.appends))
        assertEquals(60, account.with(asked, OwnedServant(11, 60, 90)).servants.first { it.number == 11 }.level)
    }

    /** All lists with a copy of 77 at level 60. Its best card may be the one that looks like 5. */
    private fun withCopy(vararg more: Tile): ServantLists {
        val all = listOf(card(5), card(77, 60)) + more

        return ServantLists(
            listOf(all + ember),
            listOf(all.map { it.copy(level = 1, maxLevel = 5) }),
            listOf(all.map { it.copy(skills = listOf(4, 4, 4)) }),
            listOf(all.map { it.copy(skills = List(5) { 0 }) }),
            emptyMap(),
        )
    }

    private val best = usual(77).copy(cards = 2, details = ServantDetails(1000))
    private val withBest = Account(listOf(usual(5), best))
    private fun Account.of77() = servants.single { it.number == 77 }

    @Test
    fun `a lower copy replaces nobody while a card is not certain`() {
        val doubt = card(5, isSure = false)
        val lists = withCopy(doubt)
        val changes = ServantChanges(emptyMap(), lists.bySkill, lists.byAppend, emptyMap())
        val copy = OwnedServant(77, 60, 90)
        for (now in listOf(
            withBest.with(lists),
            withBest.with(changes),
            withBest.withOpened(lists.byLevel, emptyMap()),
            // Those above level 1 were opened before
            withBest.copy(servants = listOf(usual(5), copy))
                .withOpened(lists.byLevel, emptyMap(), before = withBest.servants),
            // Its NP level is not in question either
            withBest.withOpened(listOf(listOf(card(5), doubt, card(77, 1, 50))), emptyMap()),
        )) {
            assertEquals(best, now.of77())
            assertEquals(listOf(5 to false), now.unclear.map { it.guess to it.isKnown })
        }
    }

    @Test
    fun `without any doubt a level can get lower`() {
        val lists = withCopy()
        val changes = ServantChanges(emptyMap(), lists.bySkill, lists.byAppend, emptyMap())

        assertEquals(60, withBest.with(lists).of77().level)
        assertEquals(60, withBest.with(changes).of77().level)
        val opened = withBest.copy(servants = listOf(usual(5), OwnedServant(77, 60, 90)))
        assertEquals(60, opened.withOpened(lists.byLevel, emptyMap(), before = withBest.servants).of77().level)
        // The best card has no level that anybody could read
        val levels = listOf(listOf(card(5), card(77, null), card(77, 60)))
        assertEquals(90, opened.withOpened(levels, emptyMap(), before = withBest.servants).of77().level)
    }

    @Test
    fun `a copy at the same level does not take the skills or the NP level away`() {
        val now = OwnedServant(77, 90, 90, 1, listOf(4, 4, 4))

        assertEquals(best, now.notBelow(best))
        assertEquals(now, now.notBelow(best, mayFall = true))
        // The best card was raised, but the Noble Phantasm is that of another one
        val raised = usual(77).copy(level = 100, maxLevel = 100, np = 1)
        assertEquals(raised.copy(np = 2, cards = 2), raised.notBelow(best))
        // Unlocked skills count as level 1 as well
        val young = OwnedServant(77, 1, 50, skills = listOf(1, 1, 1), lockedSkills = listOf(3))
        assertEquals(young, young.copy(lockedSkills = listOf(2, 3)).notBelow(young))
    }

    // -- Craft Essences ---------------------------------------------------------------------------

    @Test
    fun `Craft Essences that are not certain`() {
        val exp = card(9, 1, 1, rarity = 3)
        val account = Account().withCraftEssences(
            listOf(
                listOf(
                    card(34, 20, 100),
                    card(34, 20, 20),
                    card(35, 20, 33),
                    card(36, 100, 100, isSure = false),
                    card(37, null, null, isSure = false),
                    exp,
                    exp.copy(card = null),
                ),
            ),
        )

        assertEquals(listOf(OwnedCraftEssence(34, 2, 4, 20, 1)), account.craftEssences)
        assertEquals(mapOf("3*" to 1), account.materials.ceExp)
        assertEquals(
            listOf(listOf(35, true, 20, null), listOf(36, false, 100, 4), listOf(37, false, null, null)),
            account.unclear.map { listOf(it.guess, it.isKnown, it.level, it.limitBreaks) },
        )
        val more = account.with(account.unclear[1], 34, limitBreaks = 4, level = 100)
        assertEquals(listOf(OwnedCraftEssence(34, 3, 4, 100, 2)), more.craftEssences)
        assertEquals(mapOf(36 to 34), more.answers[AccountPart.CraftEssences])
    }

    // -- the pages of a list ----------------------------------------------------------------------

    private fun page(vararg cards: Tile) =
        ListPage(0, cards.mapIndexed { i, tile -> tile.copy(row = i / 8, column = i % 8) })

    @Test
    fun `what was read in two ways is not certain`() {
        val cards = collect(
            listOf(page(card(1), card(2), card(3)), page(card(1), card(9), card(3, 80))),
            ListLayout.Origins,
        )

        assertEquals(listOf(1, null, 3), cards.values.map { it.card?.number })
        assertEquals(listOf(90, 90, null), cards.values.map { it.level })
    }

    @Test
    fun `light behind the last card is no card`() {
        val light = card(5, null, null, isSure = false)

        assertEquals(2, collect(listOf(page(card(1), card(2), light, light)), ListLayout.Origins).size)
        assertEquals(3, collect(listOf(page(card(1), light, card(2))), ListLayout.Origins).size)
        assertFailsWith<ScanException> { collect(listOf(page(light, light)), ListLayout.Origins) }
        // A list of servants in the order of the Noble Phantasms has the materials at its end
        val odd = card(6, 1, 5, isSure = false)
        val servants = collect(listOf(page(card(1), light, card(2), odd, light, light)), ListLayout.Origins, true)
        assertEquals(listOf(1, 5, 2, 6), numbersOf(servants))
    }

    // -- how it is kept ---------------------------------------------------------------------------

    @Test
    fun `the questions and answers are saved without the pictures`() {
        val card = UnclearCard(AccountPart.Servants, 4, level = 90, picture = "servants-4-1", look = look)
        val account = Account(unclear = listOf(card), answers = mapOf(AccountPart.Servants to mapOf(4 to 40)))
        val saved = Account.parse(account.toJson())

        assertEquals(card.copy(look = null), saved.unclear.single())
        assertEquals(account.answers, saved.answers)
        assertEquals(emptyList(), Account.parse("""{"servants":[{"number":12}]}""").unclear)
    }

    @Test
    fun `a picture that every browser can show`() {
        val pixels = Pixels(3, 2, ByteArray(18) { (it * 10).toByte() })
        val picture = assertNotNull(ImageIO.read(ByteArrayInputStream(pixels.toBmp())))

        assertEquals(3 to 2, picture.width to picture.height)
        for (y in 0..1) {
            for (x in 0..2) {
                val color = picture.getRGB(x, y)
                assertEquals((0..2).map { pixels[x, y, it] }, (0..2).map { color shr (8 * it) and 0xFF })
            }
        }
    }

    @Test
    fun `the picture of a card is the card`() {
        val picture = AccountSamples.picture("lists-bronze-wide.png")
        val lists = AccountSamples.readers.lists
        val tile = lists.read(picture, ListLayout.Skills)[0]
        val look = lists.look(picture, ListLayout.Skills, tile)

        assertEquals(184 to 201, look.width to look.height)
        assertNull(tile.look)
        // The strip under the portrait
        for (c in 0..2) assertTrue(kotlin.math.abs(look[13, 189, c] - Metal.Bronze.color[c]) < 20)
    }

    /** What was opened in another scan doesn't show in the lists, so they can't say that it is gone. */
    @Test
    fun `lists keep the details and the other cards`() {
        val details = ServantDetails(fouHp = 1000)
        val opened = usual(3).copy(cards = 2, details = details, others = listOf(OwnedServant(3, level = 70)))
        val twice = lists((1..10).toList() + 3)
        val account = Account((1..10).map { if (it == 3) opened else usual(it) })

        assertEquals(opened, account.with(twice).servants.single { it.number == 3 })
        val changes = ServantChanges(emptyMap(), twice.bySkill, twice.byAppend, twice.byNp)
        assertEquals(opened, account.with(changes).servants.single { it.number == 3 })

        // One of the two cards was used for something
        val left = account.with(lists()).servants.single { it.number == 3 }
        assertEquals(opened.copy(cards = 1, others = emptyList()), left)
    }

    /** Those above level 1 were opened one by one. The list by level says who else is there, and how many cards. */
    @Test
    fun `the list after everybody was opened`() {
        val raised = usual(1).copy(details = ServantDetails(fouAtk = 500), others = listOf(OwnedServant(1, level = 60)))
        val account = Account(listOf(raised, usual(2)), newest = listOf(2, 1), opened = listOf(1))
        fun low(number: Int) = card(number, level = 1, most = 50)
        val cards = listOf(listOf(card(1), card(1, level = 60), low(1), low(3), ember, low(4), low(4)))
        val byNp = listOf(listOf(card(4, 3, 5)))
        val latest = listOf(listOf(low(4), low(3)))

        val now = account.withOpened(cards, byNp, latest = latest)

        // No. 2 is gone, and there are servants behind the ember
        assertEquals(listOf(raised.copy(cards = 3), 3, 4), now.servants.map { if (it.number == 1) it else it.number })
        assertEquals(listOf(1 to 1, 3 to 2), now.servants.drop(1).map { it.np to it.cards })
        assertEquals(listOf(4, 3), now.newest.take(2))
        assertEquals(emptyList(), now.opened)

        // With fewer cards than the game has, nobody is gone
        val some = account.withOpened(cards, byNp, isWhole = false)
        assertEquals(setOf(1, 2, 3, 4), some.servants.map { it.number }.toSet())
        assertEquals(listOf(2, 1), some.newest)
    }

    @Test
    fun `what a build without some values offers`() {
        val lists = AccountValue.ALL - AccountValue.inDetails

        assertTrue(AccountScan.entries.all { AccountValue.ALL.offers(it) })
        assertEquals(setOf(AccountScan.Copies), AccountScan.entries.filterNot { lists.offers(it) }.toSet())
        assertEquals(
            setOf(AccountScan.Everything, AccountScan.Changes),
            AccountScan.entries.filter { emptySet<AccountValue>().offers(it) }.toSet(),
        )
        // The lists for the levels, the Noble Phantasms and the newest; or without the details, one for the append skills as well
        assertEquals(3, AccountWalk.wholeLists(AccountValue.ALL))
        assertEquals(4, AccountWalk.wholeLists(lists))
        assertEquals(2, AccountWalk.wholeLists(emptySet()))
    }
}
