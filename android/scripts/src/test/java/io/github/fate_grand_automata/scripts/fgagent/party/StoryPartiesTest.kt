package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.ai.BundledModel
import io.github.fate_grand_automata.scripts.ai.CurrentModels
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetup
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.PartyNews
import io.github.fate_grand_automata.scripts.fgagent.PartyTooSmallException
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.QuestNotes
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.RunTalk
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.growth.MissingServants
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.mockk.every
import io.mockk.mockk
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Who is chosen for quests outside the story. Only the game itself is missing. */
class StoryPartiesTest {
    private val log = mutableListOf<String>()
    private var account =
        Account(listOf(MASH, ARASH, 64, 17, 26, 12).map { OwnedServant(it, 50) } + OwnedServant(ARCUEID, 90))
    private var pick: PartyPick = PartyPick.Ai
    private var lastParty: BattleSetup? = null

    private val api = mockk<HarnessApi>(relaxUnitFun = true) {
        every { prefs } returns mockk<IPreferences> {
            every { parties[any()] } answers { pick }
            every { scriptMode } returns ScriptModeEnum.AiDaily
            every { recommendedParty } returns 15
            every { gameServer } returns GameServer.Kr
        }
        every { talk } returns mockk<RunTalk> {
            every { say(any()) } answers
                { this@StoryPartiesTest.log += firstArg<String>() }
        }
    }
    private val accounts = mockk<AccountFiles> {
        every { account() } answers { account }
        every { catalog } returns AccountSamples.catalog
        every { setOwnParty(any(), any()) } answers { kept[firstArg()] = secondArg() }
    }
    private val kept = mutableMapOf<Int, SeenParty>()
    private val button = object : RunButton {
        override var status: RunStatus? = RunStatus(RunActivity.Party)
        override var scan: ScanReport? = null
    }

    private var supportPlace = SUPPORT

    /** What the party screen shows */
    private var inGame: ShownParty = emptyMap()
    private val files = mockk<AiFiles> {
        every { tables } returns TABLES
        every { questLetters } returns LETTERS
        every { lastParty() } answers { lastParty }
    }
    private val decks = mockk<DeckFiles> {
        every { deckBook } returns Decks.book
        every { sideQuests } returns Decks.sideQuests
        every { deckStories } returns Decks.stories
    }
    private val models = CurrentModels(
        nets = mockk {
            every { formatOf(any()) } answers { BundledModel.usual(firstArg()).format }
            every { openDeckNet() } answers { Decks.newNet() }
        },
        files,
        decks,
        accounts,
    )

    /** The last one about where to look for a friend */
    private var asked: PartyQuestion? = null
    private val watched = object : Models by models {
        override fun lookFor(question: PartyQuestion) = models.lookFor(question.also { asked = it })
    }
    private val parties = StoryParties(
        api,
        hud = mockk { every { screenshot() } returns mockk { every { width } returns 1280 } },
        screen = mockk(),
        accounts,
        files,
        decks,
        scanner = mockk(),
        finder = mockk { every { partyScreen.supportPlace(any(), any()) } answers { supportPlace } },
        shown = mockk {
            every { read(any()) } answers { inGame }
            every { readable } returns Decks.readable
        },
        button = button,
        models = CheckedModels(watched),
        missing = MissingServants(accounts),
    )
    private val notes = QuestNotes(files, decks, parties)

    private fun daily(level: Int) = notes.daily(DailyQuest(DailyQuest.Kind.Qp, level, 200), row = null)

    /** `null` if nobody knows whom to look for */
    private fun chooser() = parties.chooser()?.takeIf { it.tabs(emptyList()) != null }

    /** One that only looks for a supporter, as nothing is known about the battle */
    private fun supporterChooser() = assertNotNull(chooser()).also { assertNull(assertNotNull(asked).battle) }

    /** Artoria, Koyanskaya of Light, Oberon and Emiya */
    private val friends = listOf(2, KOYANSKAYA, 316, 11).map { StoryFriend(it, 90) }

    @Test
    fun `the party model chooses for a daily quest`() {
        daily(40)
        val chooser = assertNotNull(chooser())
        val tabs = assertNotNull(chooser.tabs(emptyList()))

        assertEquals(SupportClass.All, tabs.first())
        assertEquals(3, tabs.size)
        assertTrue(chooser.choose(friends) in friends)
        assertTrue(log.any { "보물창고의 문을 열어라《초월급》" in it }, "$log")
        assertTrue(log.any { it.startsWith("프렌드:") }, "$log")
    }

    /** The weekly missions know which quest it is. Of its battles, it gets ready for the hardest. */
    @Test
    fun `the hardest battle of a free quest`() {
        val quest = Decks.sideQuests.quests.first { it.name == "예술의 도시" }
        val id = quest.battles.first().key.substringBefore('/').toInt()
        notes.free(FarmQuest.Free(100, mockk(), QuestAtlas.Quest(id, quest.name, 13, 30, emptyMap(), emptyMap())))
        val hardest = quest.battles.maxBy { battle -> Decks.sideQuests.quest(battle).enemies.sumOf { it.totalHp } }

        assertNotNull(chooser())
        assertTrue(log.any { hardest.key in it }, "$log")
    }

    @Test
    fun `quests with rules are left to the game`() {
        lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
        parties.note(listOf(Decks.sideQuests.quests.flatMap { it.battles }.first { it.restricted }))

        assertNull(chooser())
        assertTrue(log.any { "only allows certain servants" in it })
    }

    @Test
    fun `a supporter for a strong servant if the enemies are not known`() {
        lastParty = BattleSetup(listOf("$MASH", "$ARCUEID", "2", "$ARASH"))
        for (isKnown in listOf(true, false)) {
            // The choice of parties can be switched off, too
            pick = if (isKnown) PartyPick.Shown else PartyPick.Ai
            if (isKnown) daily(40) else parties.note(emptyList())

            assertEquals(StoryFriend(KOYANSKAYA, 90), supporterChooser().chooseAtOnce(friends.take(2)))
        }
        assertTrue(log.any { "BUSTER" in it }, "$log")
    }

    @Test
    fun `an early account takes the strongest friend`() {
        account = Account(servants = listOf(ARCUEID, MASH).map { OwnedServant(it, level = 50) })
        lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
        parties.note(emptyList())
        assertNull(chooser())

        // A strong one who is not in the front line does not help
        account = Account(servants = listOf(OwnedServant(ARCUEID, level = 90)))
        lastParty = BattleSetup(listOf("$MASH", "2", "$ARASH", "$ARCUEID"))
        assertNull(chooser())
        // The one whom the friend was: the account does not have her
        account = Account(servants = listOf(OwnedServant(MASH, level = 90)))
        lastParty = BattleSetup(listOf("$MASH", "$ARASH", "$ARCUEID"))
        assertNull(chooser())
    }

    /** Nobody knows which party the game takes then, as none was put in. */
    @Test
    fun `the same quest again`() {
        daily(40)
        notes.again()
        assertNull(chooser())
        assertTrue(log.any { "The account does not have the servants of this party" in it }, "$log")
    }

    // -- a party that goes as it is -----------------------------------------------------------------

    private fun shown(vararg servants: Int?) =
        (servants.toList().take(SUPPORT) + 2 + servants.drop(SUPPORT)).withIndex()
            .associate { (place, who) -> place to who?.let(::ShownMember) }

    private fun unknownQuest() = parties.note(emptyList())

    /** The support list comes before the party. */
    @Test
    fun `a party that nobody has seen is looked at before a friend is chosen for it`() {
        pick = PartyPick.Shown
        inGame = shown(MASH, ARCUEID, ARASH)
        daily(40)

        assertTrue(parties.isUnseen())
        assertTrue(parties.put(canGoBack = true))
        assertEquals(PartyNews.Looking(null), button.status?.party)

        // Back on the support list, the quest is still known
        assertFalse(parties.isUnseen())
        assertTrue(assertNotNull(chooser()).choose(friends) in friends)
        assertTrue(log.any { "바꾸지 않고 출격" in it }, "$log")
        assertFalse(parties.put(canGoBack = false))
        assertNotNull(assertIs<PartyNews.Fixed>(button.status?.party).win)

        // The next quest of the run, with the same party
        daily(40)
        assertFalse(parties.isUnseen())
        chooser()
        assertFalse(parties.put(canGoBack = true))
    }

    @Test
    fun `somebody has changed the party since then`() {
        pick = PartyPick.Shown
        inGame = shown(MASH, ARCUEID, ARASH)
        daily(40)
        parties.put(canGoBack = true)
        chooser()
        inGame = shown(MASH, ARASH, 64)

        assertTrue(parties.put(canGoBack = true))
        chooser()
        assertFalse(parties.put(canGoBack = false))
    }

    /** The player has opened the quest. Maybe the game starts it again, and then no party screen comes. */
    @Test
    fun `nobody is picked for a look on a support list that was there already`() {
        pick = PartyPick.Shown
        lastParty = BattleSetup(listOf("$ARCUEID", "$MASH", "2"))
        inGame = shown(MASH, ARCUEID, ARASH)

        assertFalse(parties.isUnseen())
        supporterChooser()
        assertTrue(parties.put(canGoBack = true))
        supporterChooser()
        assertFalse(parties.put(canGoBack = false))
    }

    /** Otherwise the game would refuse one quest after the other, and all of them would be left out. */
    @Test
    fun `an empty party stops the run`() {
        pick = PartyPick.Shown
        for (own in listOf(emptyMap(), mapOf(0 to MASH), mapOf(0 to MASH, 4 to ARASH))) {
            inGame = (own + (SUPPORT to 2)).mapValues { ShownMember(it.value) }
            daily(40)
            assertNull(assertFailsWith<PartyTooSmallException> { parties.put(canGoBack = true) }.number)
        }
    }

    /** Without a way back it goes with the friend who was picked, but the next one is chosen for the right party. */
    @Test
    fun `no way back`() {
        pick = PartyPick.Shown
        inGame = shown(MASH, ARCUEID, ARASH)
        daily(40)

        assertFalse(parties.put(canGoBack = false))
        daily(40)
        assertFalse(parties.isUnseen())
    }

    /** Otherwise it would go back before every battle. */
    @Test
    fun `somebody in the party is not recognised`() {
        pick = PartyPick.Shown
        inGame = shown(ARCUEID, null, ARASH)
        unknownQuest()
        assertTrue(parties.isUnseen())
        assertTrue(parties.put(canGoBack = true))

        assertFalse(parties.isUnseen())
        assertEquals(
            StoryFriend(KOYANSKAYA, 90),
            supporterChooser().chooseAtOnce(friends.take(2)),
        )
        assertFalse(parties.put(canGoBack = true))
        assertEquals(PartyNews.Fixed(null, win = null), button.status?.party)

        // Now even fewer. That is no other party
        inGame = shown(ARCUEID, null, null)
        unknownQuest()
        assertFalse(parties.put(canGoBack = true))
    }

    /** The party model only knows friends who fight from the first turn on. */
    @Test
    fun `nobody knows how good a party with the support in the reserve is`() {
        pick = PartyPick.Shown
        inGame = mapOf(0 to MASH, 1 to ARCUEID, SUPPORT to 2, 3 to ARASH, 4 to 64).mapValues { ShownMember(it.value) }
        daily(40)
        parties.put(canGoBack = true)
        assertNotNull(chooser())
        assertNotNull(assertNotNull(asked).battle)

        inGame = mapOf(0 to MASH, 1 to ARCUEID, 2 to ARASH, 3 to 2).mapValues { ShownMember(it.value) }
        supportPlace = 3
        parties.put(canGoBack = true)
        supporterChooser()
    }

    @Test
    fun `a party from an earlier run is known`() {
        pick = PartyPick.Own(3)
        daily(40)
        assertTrue(parties.isUnseen())

        val members = listOf(PartyMember(MASH, 50), PartyMember(ARCUEID, 90), PartyMember(ARASH, 50))
        account = account.copy(ownParties = mapOf(3 to SeenParty.put(members)))
        assertFalse(parties.isUnseen())
        assertTrue(assertNotNull(chooser()).choose(friends) in friends)
        assertTrue(log.any { "바꾸지 않고 출격" in it }, "$log")
    }

    /** The party model looks at the account and not at the party. Only where it can't choose, the party has to be known. */
    @Test
    fun `when the party model chooses`() {
        daily(40)
        assertFalse(parties.isUnseen())
        assertTrue(parties.isChosen)

        parties.note(listOf(Decks.sideQuests.quests.flatMap { it.battles }.first { it.restricted }))
        assertFalse(parties.isUnseen())

        unknownQuest()
        assertTrue(parties.isUnseen())
        // Party 15, which it has put in before
        account = account.copy(storyParty = listOf(PartyMember(MASH, 50), PartyMember(ARCUEID, 90)))
        assertFalse(parties.isUnseen())
        supporterChooser()
    }

    @Test
    fun `after a raise the party of now is still compared`() {
        account = account.copy(
            storyParty = listOf(MASH, ARCUEID, ARASH, 64, 17).map { PartyMember(it, 50) },
            isPartyOutdated = true,
        )
        daily(40)
        assertNotNull(chooser()).choose(friends)

        assertTrue(log.any { "지금 파티는" in it }, "$log")
    }

    /** The game has put it together for a quest with rules. */
    @Test
    fun `the party of the game stays`() {
        pick = PartyPick.Shown
        inGame = shown(MASH, ARCUEID, ARASH)
        unknownQuest()
        parties.isUnseen()
        parties.leaveToGame()

        assertFalse(parties.put(canGoBack = true))
        assertNull(button.status?.party)
    }

    @Test
    fun `the same quest again has no party screen`() {
        pick = PartyPick.Shown
        inGame = shown(MASH, ARCUEID, ARASH)
        daily(40)
        parties.put(canGoBack = false)
        notes.again()

        assertFalse(parties.isUnseen())
        assertTrue(assertNotNull(chooser()).choose(friends) in friends)
        assertTrue(log.any { "바꾸지 않고 출격" in it }, "$log")
    }

    private companion object {
        /** The place of the support */
        const val SUPPORT = 2
        const val MASH = 1
        const val ARASH = 16
        const val ARCUEID = 351
        const val KOYANSKAYA = 314
        val TABLES = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        val LETTERS = QuestLetters(File("../app/src/main/assets/quests/letters.bin").readBytes())
    }
}
