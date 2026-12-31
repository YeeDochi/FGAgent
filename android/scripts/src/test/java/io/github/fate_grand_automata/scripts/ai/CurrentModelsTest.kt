package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.NetAdviser
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.contract.Revival
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty
import io.mockk.every
import io.mockk.mockk
import org.junit.jupiter.api.Test
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * How the nets of now answer the questions about the party and what to do next. `StoryPartiesRecordingTest` and
 * `ComebackRecordingTest` have many more of them.
 */
class CurrentModelsTest {
    private val models = CurrentModels(
        nets = mockk {
            every { formatOf(any()) } answers { BundledModel.usual(firstArg()).format }
            every { openDeckNet() } answers { Decks.newNet() }
            every { openGrowthNet() } answers
                { GrowthNet(File("../app/src/main/assets/ai/trismegistus_mlp_v2.onnx").readBytes()) }
        },
        files = mockk { every { storyBattles } returns emptyList() },
        decks = mockk {
            every { deckBook } returns Decks.book
            every { deckStories } returns Decks.stories
            every { growthCosts } returns
                GrowthCosts.parse(File("../app/src/main/assets/account/costs.json").readText())
        },
        accounts = mockk { every { catalog } returns AccountSamples.catalog },
    )
    private val party = listOf(PartyMember(MASH, 50), PartyMember(ARCUEID, 90), PartyMember(ARASH, 50))
    private val question = PartyQuestion(
        Account(listOf(MASH, ARASH, 64, 17, 26, 12).map { OwnedServant(it, 50) } + OwnedServant(ARCUEID, 90)),
        Decks.stories.run { quest(wars.first().battles.first()) },
        SeenParty.put(party),
        mayChange = true,
        wasLost = false,
        friends = listOf(2, KOYANSKAYA, 11).map { StoryFriend(it, 90) },
    )

    /** What goes now doesn't count any more, but only if somebody else can go. */
    @Test
    fun `after a defeat`() {
        val changed = assertNotNull(models.party(question.copy(wasLost = true)))
        assertTrue(changed.members.isNotEmpty())
        assertNull(changed.winNow)

        val fixed = assertNotNull(models.party(question.copy(wasLost = true, mayChange = false)))
        assertTrue(fixed.members.isEmpty())
        assertNotNull(fixed.win)
        assertEquals(fixed.win, fixed.winNow)
    }

    /** They come from the question alone, whatever was asked before. */
    @Test
    fun `whom to look for`() {
        val weak = question.copy(friends = listOf(StoryFriend(ARASH, 1)), canLookOn = true)
        assertNull(models.party(weak))
        assertNotNull(models.party(weak.copy(canLookOn = false)))

        val tabs = models.lookFor(question).tabs
        models.lookFor(question.copy(battle = null))
        assertEquals(SupportClass.All, tabs.first())
        assertEquals(tabs, models.lookFor(question).tabs)
    }

    @Test
    fun `a supporter for a battle that nobody knows`() {
        val unknown = question.copy(battle = null, mayChange = false)

        assertEquals(StoryFriend(KOYANSKAYA, 90), models.party(unknown)?.friend)
        val others = unknown.copy(friends = listOf(StoryFriend(11, 90)))
        assertNull(models.party(others.copy(canLookOn = true)))
        assertFailsWith<IllegalArgumentException> { models.party(others) }
        // Nobody strong is in front, or nobody knows who is
        for (party in listOf(SeenParty.put(party.filter { it.servant != ARCUEID }), null)) {
            assertFailsWith<IllegalArgumentException> { models.lookFor(unknown.copy(current = party)) }
        }
    }

    private fun next(account: Account, wonIn: Int? = null) = NextQuestion(
        account,
        checkNotNull(question.battle),
        wonIn,
        losses = 0,
        wasLost = wonIn == null,
        friends = question.friends,
        mayRaise = true,
        mayUseMaterials = false,
    )

    @Test
    fun `what to do next`() {
        // It has none
        assertEquals(NextStep.Farm(DailyQuest.Kind.Qp, 40), models.next(next(question.account)).step)
        assertFailsWith<IllegalArgumentException> { models.next(next(Account())) }
        // Nothing is left to do after a win
        val over = models.next(next(question.account, wonIn = 3).copy(mayRaise = false))
        assertEquals(NextStep.Fight, over.step)
        assertEquals("", over.note)
    }

    /** A new one can come for each of them, while the others stay. */
    @Test
    fun `each question goes to the model that it is for`() {
        val calls = mutableListOf<String>()
        val fakes = FakeModels()
        val battles = object : BattleModel {
            override fun prepare() = calls.plusAssign("prepare")
            override fun begin() = calls.plusAssign("begin")
            override fun act(state: AiBattleState, legal: List<AiAction>) = fakes.act(state, legal)
            override fun close() = calls.plusAssign("close")
        }
        val parties = object : PartyModel {
            override fun lookFor(question: PartyQuestion) = fakes.lookFor(question)
            override fun party(question: PartyQuestion) = fakes.party(question)
        }
        val growth = object : GrowthModel {
            override fun next(question: NextQuestion) = fakes.next(question)
        }
        val state = mockk<AiBattleState>()
        val asked = next(question.account)

        CurrentModels({ battles }, { parties }, { growth }).use {
            it.prepare()
            it.begin()
            assertEquals(CARD, it.act(state, listOf(CARD)).action)
            it.lookFor(question)
            assertEquals(question.friends.first(), it.party(question)?.friend)
            assertEquals(NextStep.Fight, it.next(asked).step)
        }
        assertEquals(listOf("prepare", "begin", "close"), calls)
        assertEquals(listOf<Any>(state, question, question, asked), fakes.asked)
    }

    /** They were never taught that. So the harness withdraws, whatever the player allows. */
    @Test
    fun `whether to go on with a lost battle is not known`() {
        val asked = next(question.account).copy(revival = Revival(left = 3, state = null))

        assertFailsWith<IllegalArgumentException> { models.next(asked) }
    }

    /** Those who are there already are worth nothing, and nobody knows the last one. */
    @Test
    fun `whether a summon is worth it`() {
        val asked = next(Account(listOf(OwnedServant(MASH, 1), OwnedServant(ARASH, 1))))
            .copy(summon = SummonKind.SaintQuartz)

        val none = models.next(asked.copy(banners = listOf(listOf(MASH, ARASH), listOf(99_999))))
        assertEquals(NextStep.GiveUp(isForbidden = false), none.step)
        val some = models.next(asked.copy(banners = listOf(listOf(ARASH), listOf(ARCUEID))))
        assertEquals(NextStep.Summon(listOf(ARCUEID)), some.step)
    }

    /** What counts is what the player sees, and the model has other waves for some battles. */
    @Test
    fun `whether a battle was slow`() {
        val battle = checkNotNull(question.battle)
        val waves = battle.waves.size + 1
        val seen = StoryBattle(battle.key, "", emptySet(), List(waves) { StoryBattle.Wave(emptyMap()) })
        val adviser = NetAdviser(
            nets = mockk(),
            files = mockk { every { storyBattles } returns listOf(seen) },
            decks = mockk(),
            limit = { null },
        )

        assertFalse(adviser.isSlow(next(question.account, wonIn = 3 * waves)))
        assertTrue(adviser.isSlow(next(question.account, wonIn = 3 * waves + 1)))
    }

    private companion object {
        val CARD = AiAction.CommandCard(0)
        const val MASH = 1
        const val ARASH = 16
        const val ARCUEID = 351
        const val KOYANSKAYA = 314
    }
}
