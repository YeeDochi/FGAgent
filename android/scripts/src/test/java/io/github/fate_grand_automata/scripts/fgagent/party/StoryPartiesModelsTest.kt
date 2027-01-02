package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.PartyNews
import io.github.fate_grand_automata.scripts.fgagent.PartyTooSmallException
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEnemy
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckStoryBattle
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.every
import io.mockk.mockk
import io.mockk.mockkConstructor
import io.mockk.unmockkConstructor
import io.mockk.verify
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

/** What [StoryParties] does with the answers of any model, also with wrong ones. No real model is needed for that. */
class StoryPartiesModelsTest {
    private val log = mutableListOf<String>()
    private val news = mutableListOf<PartyNews>()
    private val before = members(1, 2, 3)
    private var account = Account(
        servants = (1..6).map { OwnedServant(it, LEVEL) },
        partyLimit = LIMIT,
    ).withStoryParty(STORY_PARTY, before)
    private var pick: PartyPick = PartyPick.Ai

    /** What the party screen shows */
    private var inGame = shown(before)

    /** What the game says there */
    private var limit = LIMIT

    /** Who was put into the game */
    private var put: List<PartyMember>? = null

    private val api = mockk<HarnessApi>(relaxUnitFun = true) {
        every { prefs } returns mockk<IPreferences> {
            every { parties[any()] } answers { pick }
            every { scriptMode } returns ScriptModeEnum.AiDaily
            every { recommendedParty } returns STORY_PARTY
            every { gameServer } returns GameServer.Kr
            every { storyMysticCodes } returns false
        }
        every { talk } returns mockk<RunTalk> {
            every { say(any()) } answers
                { this@StoryPartiesModelsTest.log += firstArg<String>() }
        }
        val picture = mockk<Pattern>(relaxUnitFun = true) { every { pixels() } returns Pixels(1, 1, ByteArray(1)) }
        every { images } returns mockk<IImageLoader> {
            every { get(any(), any()) } returns picture
        }
        every { pictures } returns mockk<Pictures> pictures@{
            every { this@pictures.has(any()) } returns true
            every { this@pictures[any()] } returns picture
            every { folder(any(), any()) } returns (0..9).associate { "$it" to picture }
        }
    }

    /** Each servant costs 7. Only No.1 is free. */
    private val accounts = mockk<AccountFiles> {
        every { account() } answers { account }
        every { catalog } returns Catalog(
            servants = (1..7).associateWith { CardInfo(it, "Servant $it", rarity = 3) },
            craftEssences = mapOf(CE to CardInfo(CE, "A Craft Essence", rarity = 3)),
            materials = emptyList(),
            items = emptyMap(),
        )
        every { setPartyLimit(any()) } answers { account = account.copy(partyLimit = firstArg()) }
        every { setOwnParty(any(), any()) } returns Unit
        every { setStoryParty(any(), any()) } answers { account = account.withStoryParty(firstArg(), secondArg()) }
    }
    private var missing = MissingServants(accounts)
    private val button = object : RunButton {
        override var status: RunStatus? = RunStatus(RunActivity.Party)
            set(value) {
                field = value
                value?.party?.let { news += it }
            }
        override var scan: ScanReport? = null
    }
    private val battle = DeckStoryBattle(KEY, "The battle", waves = listOf(listOf(0)))

    private fun members(vararg servants: Int, level: Int = LEVEL) = servants.map { PartyMember(it, level) }

    private fun shown(members: List<PartyMember>): ShownParty =
        members.withIndex().associate { (i, who) -> (if (i < SUPPORT) i else i + 1) to ShownMember(who.servant) } +
            (SUPPORT to ShownMember(FRIEND.servant))

    private fun parties(models: FakeModels) = StoryParties(
        api,
        hud = mockk { every { screenshot() } returns mockk { every { width } returns 1280 } },
        screen = mockk(),
        accounts,
        files = mockk { every { lastParty() } returns null },
        decks = mockk {
            every { sideQuests.quests } returns emptyList()
            every { sideQuests.quest(battle) } returns
                DeckQuest(KEY, emptySet(), listOf(listOf(DeckEnemy("saber", hp = 1, atk = 1))))
        },
        scanner = mockk { every { readers } returns mockk(relaxed = true) },
        finder = mockk { every { partyScreen.supportPlace(any(), any()) } returns SUPPORT },
        shown = mockk {
            every { read(any()) } answers { inGame }
            every { readable } returns emptySet()
        },
        button = button,
        models = CheckedModels(models),
        missing = missing,
    )

    /** @return who was chosen at the end of the support list */
    private fun StoryParties.pickFriend(): StoryFriend? {
        note(listOf(battle))
        val chooser = assertNotNull(chooser())
        assertEquals(listOf(SupportClass.All), chooser.tabs(emptyList()))

        return chooser.choose(FRIENDS)
    }

    private fun answering(members: List<PartyMember>, win: Float? = null) =
        FakeModels(party = { PartyAnswer(FRIEND, members, win) })

    private val FakeModels.questions get() = asked.filterIsInstance<PartyQuestion>()
    private val PartyQuestion.servants get() = account.servants.map { it.number }

    private fun assertPartyStays() {
        assertNull(put)
        assertEquals(before, account.storyParty)
        verify(exactly = 0) {
            anyConstructed<PartyWalk>().putHere(any(), any(), any(), any())
            anyConstructed<PartyWalk>().bringSupportToFront(any())
            accounts.setStoryParty(any(), any())
            accounts.setOwnParty(any(), any())
        }
    }

    @BeforeEach
    fun replaceScreens() {
        mockkConstructor(PartyWalk::class)
        every { anyConstructed<PartyWalk>().number() } returns STORY_PARTY
        every { anyConstructed<PartyWalk>().show(any()) } returns Unit
        every { anyConstructed<PartyWalk>().bringSupportToFront(any()) } returns Unit
        every { anyConstructed<PartyWalk>().putHere(any(), any(), any(), any()) } answers {
            put = lastArg<(Int) -> List<PartyMember>>()(limit)

            PartyCost(0, limit)
        }
    }

    @AfterEach
    fun restoreScreens() = unmockkConstructor(PartyWalk::class)

    @Test
    fun `without members the party stays`() {
        for (isLost in listOf(false, true)) {
            val models = FakeModels()
            val parties = parties(models)
            if (isLost) parties.onLost(KEY)

            assertEquals(FRIENDS.first(), parties.pickFriend())
            val question = models.questions.last()
            assertTrue(question.mayChange)
            assertEquals(isLost, question.wasLost)
            assertEquals(before, question.current?.members)
            assertFalse(parties.put(canGoBack = true))
            assertEquals(PartyNews.Fixed(STORY_PARTY, win = null), news.last())
            assertPartyStays()
        }
    }

    /** The friend has to be chosen for the party that goes, also for the battles after that. */
    @Test
    fun `without members another party stays`() {
        val changed = members(1, 6)
        for (known in listOf(before, emptyList())) {
            account = account.withStoryParty(STORY_PARTY, known)
            inGame = shown(changed)
            val models = FakeModels()
            val parties = parties(models)

            assertEquals(FRIENDS.first(), parties.pickFriend())
            assertEquals(known, models.questions.last().current?.members.orEmpty())
            assertTrue(parties.put(canGoBack = true))
            repeat(2) {
                assertEquals(FRIENDS.first(), parties.pickFriend())
                val question = models.questions.last()
                assertTrue(question.mayChange)
                assertEquals(changed, question.current?.members)
                assertFalse(parties.put(canGoBack = true))
            }
            assertNull(put)
            assertEquals(known, account.storyParty)
        }
    }

    /** Otherwise it would go back before every battle. */
    @Test
    fun `without members a party with somebody unknown stays`() {
        inGame = shown(members(1, 6)) + (3 to null)
        val parties = parties(FakeModels())

        parties.pickFriend()
        assertTrue(parties.put(canGoBack = true))
        parties.pickFriend()
        assertFalse(parties.put(canGoBack = true))
    }

    /** It is asked about all friends in the end, and then the strongest one goes with the party that is there. */
    @Test
    fun `a wrong answer is no answer`() {
        fun answer(members: List<PartyMember>, friend: StoryFriend = FRIEND) = PartyAnswer(friend, members)
        val wrong = mapOf(
            answer(members(4, 5), StoryFriend(99, 90)) to "is not in the list",
            answer(members(4, 7)) to "No.7 Lv.$LEVEL is not there",
            answer(members(4, 5, level = LEVEL + 1)) to "No.4 Lv.${LEVEL + 1} is not there",
            answer(members(2, 3, 4, 5, 6)) to "It costs 35 of $LIMIT",
        )
        for ((answer, reason) in wrong) {
            val parties = parties(FakeModels(party = { answer }))

            assertNull(parties.pickFriend(), reason)
            assertTrue(log.last().startsWith("No party was chosen for The battle: "), log.last())
            assertTrue(reason in log.last(), log.last())
            assertFalse(parties.put(canGoBack = true))
            assertPartyStays()
        }
    }

    @Test
    fun `a party that may not be changed`() {
        pick = PartyPick.Own(STORY_PARTY)
        val models = answering(members(4, 5))
        val parties = parties(models)

        assertNull(parties.pickFriend())
        assertFalse(models.questions.last().mayChange)
        assertTrue("This party is not to be changed" in log.last(), log.last())
        assertFalse(parties.put(canGoBack = true))
        assertPartyStays()
    }

    /** Each question is simpler than the one before, and what isn't about the battle is no news. */
    @Test
    fun `nobody has an answer`() {
        val models = FakeModels(lookFor = { throw IllegalArgumentException("Nobody knows") })
        val parties = parties(models)
        parties.note(listOf(battle))

        assertNull(assertNotNull(parties.chooser()).tabs(emptyList()))
        assertEquals(
            listOf(true to true, true to false, false to false),
            models.questions.map { (it.battle != null) to it.mayChange },
        )
        assertEquals(
            List(2) { "No party was chosen for The battle: Nobody knows" } + "Nobody to look for: Nobody knows",
            log,
        )
    }

    @Test
    fun `a party without a win chance`() {
        val parties = parties(answering(members(4, 5)))

        assertEquals(FRIEND, parties.pickFriend())
        assertFalse(parties.put(canGoBack = true))
        assertEquals(members(4, 5), put)
        assertEquals(PartyNews.Changed(STORY_PARTY, before = null, win = null), news.last())
        assertEquals(members(4, 5), account.storyParty)
    }

    /** They have another level now, but nobody has to be put in again. */
    @Test
    fun `whoever was raised is still the same party`() {
        account = account.copy(servants = account.servants.map { it.copy(level = LEVEL + 1) })
        for (win in listOf(.5f, null)) {
            val parties = parties(answering(members(1, 2, 3, level = LEVEL + 1), win))

            assertEquals(FRIEND, parties.pickFriend())
            assertFalse(parties.put(canGoBack = true))
            val expected = win?.let { PartyNews.Kept(STORY_PARTY, it) } ?: PartyNews.Fixed(STORY_PARTY, win = null)
            assertEquals(expected, news.last())
            assertNull(put)
        }
    }

    /** The party screen has no picture of most of them, so it looks as if they were gone. */
    @Test
    fun `whoever wears a Craft Essence that can not be read is still the same party`() {
        val dressed = before.mapIndexed { i, who -> if (i == 1) who.copy(craftEssence = CE) else who }
        account =
            account.copy(craftEssences = listOf(OwnedCraftEssence(CE, 1, limitBreaks = 0, level = 1, fullCopies = 0)))
                .withStoryParty(STORY_PARTY, dressed)
        val parties = parties(answering(dressed))

        assertEquals(FRIEND, parties.pickFriend())
        assertFalse(parties.put(canGoBack = true))
        assertNull(put, "$log")
        assertTrue(log.none { "Somebody has changed" in it }, "$log")
    }

    /** With members, only that friend and the party that is there now count. Without them, that party goes. */
    @Test
    fun `somebody has changed the party`() {
        val changed = members(1, 6)
        val seen = mutableListOf<PartyQuestion>()
        for (new in listOf(members(4, 5), emptyList())) {
            put = null
            account = account.withStoryParty(STORY_PARTY, before)
            inGame = shown(changed)
            val models = FakeModels(
                party = {
                    seen += it
                    PartyAnswer(FRIEND, if (it.current?.members == changed) new else members(2, 3))
                },
            )
            val parties = parties(models)

            assertEquals(FRIEND, parties.pickFriend())
            assertFalse(parties.put(canGoBack = true))
            assertEquals(changed to listOf(FRIEND), seen.last().run { current?.members to friends })
            assertEquals(new.ifEmpty { null }, put)
            assertEquals(new.ifEmpty { before }, account.storyParty)

            if (new.isEmpty()) {
                assertEquals(PartyNews.Fixed(STORY_PARTY, win = null), news.last())
                // The same battle again, without its party screen
                parties.noteAgain()
                assertNotNull(assertNotNull(parties.chooser()).tabs(emptyList()))
                val again = models.questions.last()
                assertEquals(false to changed, again.mayChange to again.current?.members)
            }
            // And another one
            parties.pickFriend()
            assertEquals(new.ifEmpty { changed }, seen.last().current?.members)
        }
    }

    /** The game would refuse one quest after the other. */
    @Test
    fun `a party that is too small does not stay`() {
        inGame = shown(members(6))
        val change = FakeModels(
            party = { PartyAnswer(FRIEND, if (it.current?.members == before) members(2, 3) else emptyList()) },
        )
        for (models in listOf(FakeModels(), change)) {
            val parties = parties(models)
            parties.pickFriend()
            assertFailsWith<PartyTooSmallException> { parties.put(canGoBack = true) }
        }
    }

    @Test
    fun `the game allows less than before`() {
        for (new in listOf(members(4), members(1, 4), emptyList())) {
            limit = LOW_LIMIT
            put = null
            account = account.copy(partyLimit = LIMIT).withStoryParty(STORY_PARTY, before)
            val parties = parties(
                FakeModels(
                    party = { PartyAnswer(FRIEND, if (it.account.partyLimit == LOW_LIMIT) new else members(4, 5)) },
                ),
            )

            assertEquals(FRIEND, parties.pickFriend())
            assertFalse(parties.put(canGoBack = true))
            val isRight = new.size == 2
            assertEquals(new.takeIf { isRight }, put)
            assertEquals(if (isRight) new else before, account.storyParty)
            if (!isRight) assertEquals(PartyNews.Fixed(STORY_PARTY, win = null), news.last())
        }
    }

    /** The list of the party screen would be searched in vain, and the party that has lost would go again. */
    @Test
    fun `whoever is not in the game is not offered for a party`() {
        missing.note(OwnedServant(4, LEVEL))
        // So that it also asks again on the party screen, and once more when the limit is known
        inGame = shown(members(1, 6))
        limit = LOW_LIMIT
        val models = answering(members(1, 5))
        val parties = parties(models)

        parties.pickFriend()
        assertFalse(parties.put(canGoBack = true))
        assertEquals(members(1, 5), put)
        assertEquals(listOf(before, before, members(1, 6), members(1, 6)), models.questions.map { it.current?.members })
        for (asked in models.questions) {
            assertEquals(listOf(1, 2, 3, 5, 6), asked.account.servants.map { it.number })
        }
        assertEquals((1..6).toList(), account.servants.map { it.number })

        // Read anew
        account = account.copy(servants = account.servants.map { it.copy(level = LEVEL + 1) })
        parties.pickFriend()
        assertEquals((1..6).toList(), models.questions.last().account.servants.map { it.number })
    }

    /** The list is not searched for them. Without them in the account, their party would not even be compared with others. */
    @Test
    fun `whoever is in the party already may stay`() {
        val stays = answering(before)
        parties(stays).run {
            pickFriend()
            assertFalse(put(canGoBack = true))
            for (number in listOf(2, 6)) missing.note(OwnedServant(number, LEVEL))
            pickFriend()
            assertEquals(listOf(1, 2, 3, 4, 5), stays.questions.last().servants)

            // Not recognised this time, but nothing says that the party is another one
            inGame = inGame + (1 to null)
            assertFalse(put(canGoBack = true))
            pickFriend()
            assertEquals(listOf(1, 2, 3, 4, 5), stays.questions.last().servants)
        }
        assertNull(put)

        // The same for the party that is really there, and once more when the limit is known
        inGame = shown(members(1, 6))
        limit = LOW_LIMIT
        val changes = answering(members(1, 5))
        parties(changes).run {
            pickFriend()
            assertFalse(put(canGoBack = true))
        }
        assertEquals(members(1, 5), put)
        assertEquals(
            List(2) { listOf(1, 3, 4, 5) } + List(2) { listOf(1, 3, 4, 5, 6) },
            changes.questions.map { it.servants },
        )
    }

    /** A filter of the list hides them, but nobody has to look for them there. */
    @Test
    fun `whoever was put in or left in this run may stay`() {
        val puts = answering(members(4, 5))
        parties(puts).run {
            pickFriend()
            assertFalse(put(canGoBack = true))
            missing.note(OwnedServant(4, LEVEL))
            pickFriend()
        }
        assertEquals((1..6).toList(), puts.questions.last().servants)

        // The model leaves the party that is there
        inGame = shown(members(4, 5))
        val leaves = FakeModels()
        parties(leaves).run {
            pickFriend()
            assertEquals(listOf(1, 2, 3, 5, 6), leaves.questions.last().servants)
            assertFalse(put(canGoBack = true))
            pickFriend()
        }
        assertEquals((1..6).toList(), leaves.questions.last().servants)
    }

    /**
     * The player has taken them out of the party since the last run, and maybe burned them. The model chooses again without them. Before,
     * the party went that was shown first, and that was one of the player.
     */
    @Test
    fun `another party is chosen if somebody is not in the list`() {
        every { anyConstructed<PartyWalk>().putHere(any(), any(), any(), any()) } answers {
            val members = lastArg<(Int) -> List<PartyMember>>()(limit)
            if (members.any { it.servant == 2 }) throw PartyException(PartyProblem.NotInList, 2)
            put = members

            PartyCost(0, limit)
        }
        inGame = shown(members(1, 6))
        val models = FakeModels(
            party = { asked ->
                PartyAnswer(FRIEND, if (asked.account.servants.any { it.number == 2 }) before else members(1, 5))
            },
        )
        parties(models).run {
            pickFriend()
            assertFalse(put(canGoBack = true))
            assertEquals(listOf(1, 3, 4, 5, 6), models.questions.last().servants)
            assertEquals(members(1, 5), put)
            assertEquals(members(1, 5), account.storyParty)

            onLost(KEY)
            pickFriend()
        }
        assertEquals(listOf(1, 3, 4, 5, 6), models.questions.last().servants)
    }

    /** Each search goes through the whole list, so it ends after a few. The player reads that another party goes. */
    @Test
    fun `the party of before goes if nobody is ever in the list`() {
        var searches = 0
        every { anyConstructed<PartyWalk>().number() } returns 13
        every { anyConstructed<PartyWalk>().putHere(any(), any(), any(), any()) } answers {
            searches++
            throw PartyException(PartyProblem.NotInList, lastArg<(Int) -> List<PartyMember>>()(limit).last().servant)
        }
        inGame = shown(members(1, 6))
        val models = FakeModels(
            party = { asked ->
                PartyAnswer(FRIEND, members(*asked.account.servants.take(2).map { it.number }.toIntArray()))
            },
        )
        parties(models).run {
            pickFriend()
            assertFalse(put(canGoBack = true))
        }

        assertEquals(3, searches)
        assertEquals(PartyNews.Instead(13, STORY_PARTY), news.last())
        assertEquals(before, account.storyParty)
    }

    /** Nobody is put in by the answer, and without them there would be none about their own party. */
    @Test
    fun `everybody is in the questions about a party that stays`() {
        for (number in listOf(2, 4)) missing.note(OwnedServant(number, LEVEL))
        val all = (1..6).toList()
        val expected = mapOf(
            PartyPick.Own(STORY_PARTY) to listOf(all, all),
            PartyPick.Ai to listOf(listOf(1, 3, 5, 6), all, all),
        )
        for ((picked, accounts) in expected) {
            pick = picked
            val models = FakeModels(lookFor = { throw IllegalArgumentException("Nobody knows") })
            val parties = parties(models)
            parties.note(listOf(battle))

            assertNull(assertNotNull(parties.chooser()).tabs(emptyList()))
            assertEquals(accounts, models.questions.map { it.servants })
        }
    }

    /** The app must not go on without its model unnoticed. */
    @Test
    fun `a broken model ends the run`() {
        val broken = IllegalStateException("broken")
        val searching = parties(FakeModels(lookFor = { throw broken }))
        searching.note(listOf(battle))

        assertSame(broken, assertFailsWith { assertNotNull(searching.chooser()).tabs(emptyList()) })
        assertSame(broken, assertFailsWith { parties(FakeModels(party = { throw broken })).pickFriend() })
    }

    private companion object {
        const val STORY_PARTY = 15

        /** The place of the support */
        const val SUPPORT = 2
        const val CE = 771
        const val LEVEL = 50
        const val LIMIT = 30
        const val LOW_LIMIT = 10
        const val KEY = "1/1"
        val FRIEND = StoryFriend(2, 90)
        val FRIENDS = listOf(StoryFriend(11, 80), FRIEND)
    }
}
