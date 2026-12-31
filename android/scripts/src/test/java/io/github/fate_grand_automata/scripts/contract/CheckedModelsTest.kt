package io.github.fate_grand_automata.scripts.contract

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEnemy
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertSame
import kotlin.test.assertTrue

class CheckedModelsTest {
    private val account = Account(
        servants = (1..5).map { OwnedServant(it, level = LEVEL) } +
            OwnedServant(6, LEVEL, maxLevel = 90, skills = listOf(9, 8, 1), lockedSkills = listOf(3)),
        craftEssences = listOf(
            OwnedCraftEssence(SEVERAL, copies = 3, limitBreaks = 4, level = 20, fullCopies = 1),
            OwnedCraftEssence(ONLY_FULL, copies = 1, limitBreaks = 4, level = 20, fullCopies = 1),
        ),
    )

    /** Each servant costs 7, and each Craft Essence 5. Only No.1 is free. */
    private val costs = PartyCosts(
        Catalog(
            servants = (1..6).associateWith { CardInfo(it, "Servant $it", rarity = 3) },
            craftEssences = listOf(SEVERAL, ONLY_FULL).associateWith { CardInfo(it, "Craft Essence $it", rarity = 3) },
            materials = emptyList(),
            items = emptyMap(),
        ),
    )
    private val friend = StoryFriend(2, 90)
    private val partyQuestion = PartyQuestion(
        account,
        battle = null,
        current = null,
        mayChange = true,
        wasLost = false,
        friends = listOf(StoryFriend(37, 80), friend),
    )

    /** After a defeat, and the player has allowed nothing */
    private val nextQuestion = NextQuestion(
        account,
        DeckQuest("battle", emptySet(), listOf(listOf(DeckEnemy("saber", hp = 1, atk = 1)))),
        wonIn = null,
        losses = 1,
        wasLost = true,
        friends = emptyList(),
        mayRaise = false,
        mayUseMaterials = false,
    )
    private val state = AiBattleState(
        front = emptyList(),
        reserve = emptyList(),
        enemies = emptyList(),
        target = 0,
        hand = emptyList(),
        turn = 1,
        wave = 1,
        waves = 1,
        mysticCode = null,
        masterCooldowns = emptyList(),
    )
    private val legal = listOf(AiAction.CommandCard(0), AiAction.CommandCard(1))

    /** @param reason part of the message, as another check may refuse it too */
    private fun assertRefused(reason: String, ask: () -> Any?) =
        assertContains(assertFailsWith<NoAnswerException> { ask() }.message!!, reason)

    private fun members(vararg servants: Int) = servants.map { PartyMember(it, LEVEL) }

    private fun party(members: List<PartyMember>, question: PartyQuestion = partyQuestion) =
        CheckedModels(FakeModels(party = { PartyAnswer(friend, members) })).party(question, costs)

    private fun assertAccepted(members: List<PartyMember>, question: PartyQuestion = partyQuestion) =
        assertEquals(members, party(members, question)?.members)

    private fun next(step: NextStep, question: NextQuestion) =
        CheckedModels(FakeModels(next = { step })).next(question).step

    private fun assertAccepted(step: NextStep, question: NextQuestion) = assertEquals(step, next(step, question))

    private fun assertRefused(step: NextStep, question: NextQuestion) =
        assertRefused("$step is not possible") { next(step, question) }

    @Test
    fun `an action has to be legal`() {
        fun act(action: AiAction) = CheckedModels(FakeModels(act = { _, _ -> action })).act(state, legal).action

        assertEquals(legal[1], act(legal[1]))
        assertRefused("is not legal") { act(AiAction.CommandCard(2)) }
    }

    @Test
    fun `no model is asked if nothing is legal`() {
        val models = FakeModels()

        assertRefused("Nothing is legal") { CheckedModels(models).act(state, emptyList()) }
        assertTrue(models.asked.isEmpty())
    }

    @Test
    fun `tabs of the support list`() {
        fun lookFor(vararg tabs: SupportClass) =
            CheckedModels(FakeModels(lookFor = { tabs.toList() })).lookFor(partyQuestion).tabs

        assertEquals(
            listOf(SupportClass.Saber, SupportClass.All),
            lookFor(SupportClass.Saber, SupportClass.All),
        )
        assertRefused("no such tabs") { lookFor() }
        assertRefused("no such tabs") { lookFor(SupportClass.Saber, SupportClass.None) }
        assertRefused("no such tabs") { lookFor(SupportClass.Saber, SupportClass.All, SupportClass.Saber) }
    }

    @Test
    fun `nobody is only an answer while there are others to look at`() {
        val models = CheckedModels(FakeModels(party = { null }))

        assertNull(models.party(partyQuestion.copy(canLookOn = true), costs))
        assertRefused("Nobody was chosen") { models.party(partyQuestion, costs) }
    }

    @Test
    fun `the friend has to be in the list`() {
        val models = CheckedModels(FakeModels(party = { PartyAnswer(friend.copy(level = 91)) }))

        assertRefused("is not in the list") { models.party(partyQuestion, costs) }
    }

    @Test
    fun `a fixed party only gets a friend`() {
        val question = partyQuestion.copy(mayChange = false)

        assertAccepted(emptyList(), question)
        assertRefused("not to be changed") { party(members(1, 2), question) }
    }

    @Test
    fun `the party may stay though it may be changed`() = assertAccepted(emptyList())

    @Test
    fun `two to five own servants`() {
        assertAccepted(members(1, 2))
        assertAccepted(members(1, 2, 3, 4, 5))
        assertRefused("1 own servants") { party(members(1)) }
        assertRefused("6 own servants") { party(members(1, 2, 3, 4, 5, 6)) }
    }

    @Test
    fun `nobody is in a party twice`() = assertRefused("twice") { party(members(1, 2, 1)) }

    @Test
    fun `an own servant may be the same one as the friend`() = assertAccepted(members(1, friend.servant))

    @Test
    fun `servants have to be there with exactly that level`() {
        assertRefused("No.7") { party(members(1, 7)) }
        // Raised since then
        assertRefused("No.2 Lv.${LEVEL - 1}") { party(members(1) + PartyMember(2, LEVEL - 1)) }
    }

    @Test
    fun `there have to be enough copies of a Craft Essence`() {
        fun wearing(number: Int, vararg isFull: Boolean) =
            isFull.mapIndexed { i, full -> PartyMember(i + 1, LEVEL, number, full) }
        val without = members(5)

        assertAccepted(wearing(SEVERAL, true, false, false))
        assertRefused("too few") { party(wearing(SEVERAL, false, false, false)) }
        assertRefused("too few") { party(wearing(SEVERAL, true, true)) }
        assertRefused("too few") { party(wearing(99, false) + without) }

        assertAccepted(wearing(ONLY_FULL, true) + without)
        // The only copy is fully limit broken, and the screen would look for another one
        assertRefused("too few") { party(wearing(ONLY_FULL, false) + without) }
    }

    @Test
    fun `the cost has to be within the limit if that is known`() {
        val members = members(1, 2) + PartyMember(3, LEVEL, SEVERAL)
        fun limit(limit: Int?) = partyQuestion.copy(account = account.copy(partyLimit = limit))

        assertAccepted(members, limit(19))
        assertAccepted(members, limit(null))
        assertRefused("It costs 19 of 18") { party(members, limit(18)) }
    }

    @Test
    fun `raising and farming need the switch of the player`() {
        val ofLevels = listOf(NextStep.RaiseLevel(6), NextStep.Farm(Kind.Embers, 40), NextStep.Farm(Kind.Qp, 40))
        val ofMaterials = listOf(NextStep.Ascend(6), NextStep.RaiseSkill(6, 2), NextStep.Farm(Kind.Training, 40))
        val mayRaise = nextQuestion.copy(mayRaise = true)
        val mayUseMaterials = nextQuestion.copy(mayUseMaterials = true)

        for (step in ofLevels) {
            assertAccepted(step, mayRaise)
            assertRefused(step, mayUseMaterials)
        }
        for (step in ofMaterials) {
            assertAccepted(step, mayUseMaterials)
            assertRefused(step, mayRaise)
        }
    }

    @Test
    fun `only own servants are raised`() {
        val question = nextQuestion.copy(mayRaise = true, mayUseMaterials = true)

        for (step in listOf(NextStep.RaiseLevel(7), NextStep.Ascend(7), NextStep.RaiseSkill(7, 1))) {
            assertRefused(step, question)
        }
    }

    @Test
    fun `embers only below the highest level`() {
        // No.1 is above it, as after the account was read badly
        assertRefused(NextStep.RaiseLevel(1), nextQuestion.copy(mayRaise = true))
        val done = account.copy(servants = listOf(OwnedServant(6, 90, 90)))
        assertRefused(NextStep.RaiseLevel(6), nextQuestion.copy(account = done, mayRaise = true))
    }

    @Test
    fun `only training grounds have classes`() {
        val question = nextQuestion.copy(mayRaise = true, mayUseMaterials = true)

        assertAccepted(NextStep.Farm(Kind.Training, 40, listOf("rider", "saber")), question)
        assertRefused(NextStep.Farm(Kind.Training, 40, listOf("rider", "rider")), question)
        assertRefused(NextStep.Farm(Kind.Training, 40, listOf("rider", "ruler")), question)
        for (kind in listOf(Kind.Embers, Kind.Qp)) {
            assertRefused(NextStep.Farm(kind, 40, listOf("rider")), question)
        }
    }

    @Test
    fun `only skills that are open and below 9 are raised`() {
        val question = nextQuestion.copy(mayUseMaterials = true)

        assertAccepted(NextStep.RaiseSkill(6, 2), question)
        // At 9, where the next level takes Crystallized Lore
        assertRefused(NextStep.RaiseSkill(6, 1), question)
        // Locked
        assertRefused(NextStep.RaiseSkill(6, 3), question)
        // There are no such skills
        assertRefused(NextStep.RaiseSkill(6, 0), question)
        assertRefused(NextStep.RaiseSkill(6, 4), question)
    }

    @Test
    fun `summons only if one comes next`() {
        assertRefused(NextStep.Summon(), nextQuestion)
        for (kind in SummonKind.entries) assertAccepted(NextStep.Summon(), nextQuestion.copy(summon = kind))
        // Nobody has seen any banner yet
        assertRefused(NextStep.Summon(listOf(2)), nextQuestion.copy(summon = SummonKind.SaintQuartz))
    }

    @Test
    fun `the only steps that are always possible after a defeat`() {
        assertAccepted(NextStep.Fight, nextQuestion)
        assertAccepted(NextStep.GiveUp(isForbidden = true), nextQuestion)
    }

    @Test
    fun `after a win somebody is raised at most`() {
        val question = nextQuestion.copy(
            wonIn = 9,
            mayRaise = true,
            mayUseMaterials = true,
            summon = SummonKind.FriendPoints,
        )

        for (step in listOf(NextStep.Fight, NextStep.RaiseLevel(6), NextStep.Ascend(6), NextStep.RaiseSkill(6, 2))) {
            assertAccepted(step, question)
        }
        for (kind in Kind.entries) assertRefused(NextStep.Farm(kind, 40), question)
        assertRefused(NextStep.Summon(), question)
        assertRefused(NextStep.GiveUp(isForbidden = false), question)
    }

    @Test
    fun `ahead of a battle only what is there is farmed`() {
        val quest = FarmQuest.Daily(Kind.Training, "saber", 10, 10, emptyMap(), emptyMap())
        val other = FarmQuest.Daily(Kind.Training, "saber", 25, 20, emptyMap(), emptyMap())
        val question = nextQuestion.copy(
            mayRaise = true,
            mayUseMaterials = true,
            ahead = Ahead(listOf(quest), setOf(Kind.Qp)),
        )

        assertAccepted(NextStep.Collect(quest, 10), question)
        assertAccepted(NextStep.Farm(Kind.Qp, 40), question)
        assertRefused(NextStep.Collect(other, 1), question)
        for (times in listOf(0, 11)) assertRefused(NextStep.Collect(quest, times), question)
        for (kind in listOf(Kind.Embers, Kind.Training)) assertRefused(NextStep.Farm(kind, 40), question)
        assertRefused(NextStep.Collect(quest, 1), question.copy(mayUseMaterials = false))
        assertRefused(NextStep.Collect(quest, 1), question.copy(ahead = null))
    }

    @Test
    fun `a banner has to be one of those that were read`() {
        val question = nextQuestion.copy(summon = SummonKind.SaintQuartz, banners = listOf(listOf(2, 3), listOf(4)))

        assertAccepted(NextStep.Summon(listOf(4)), question)
        assertRefused(NextStep.Summon(listOf(2)), question)
        assertRefused(NextStep.Summon(), question)
    }

    @Test
    fun `with banners every other step only means that none is worth it`() {
        val question = nextQuestion.copy(summon = SummonKind.SaintQuartz, banners = listOf(listOf(2, 3)))
        val steps = listOf(
            NextStep.Fight,
            NextStep.RaiseLevel(7),
            NextStep.Ascend(7),
            NextStep.RaiseSkill(6, 1),
            NextStep.Farm(Kind.Embers, 40),
            NextStep.GiveUp(isForbidden = false),
        )

        for (step in steps) assertAccepted(step, question)
    }

    @Test
    fun `the party is only revived where that is offered`() {
        val question = nextQuestion.copy(revival = Revival(left = 1, state))

        assertAccepted(NextStep.Revive, question)
        // It means no, and is not carried out
        for (step in listOf(NextStep.Fight, NextStep.RaiseLevel(7), NextStep.GiveUp(isForbidden = false))) {
            assertAccepted(step, question)
        }
        assertRefused(NextStep.Revive, nextQuestion)
        assertRefused(NextStep.Revive, nextQuestion.copy(wonIn = 3))
    }

    private fun failing(e: Exception) = CheckedModels(
        FakeModels(act = { _, _ -> throw e }, lookFor = { throw e }, party = { throw e }, next = { throw e }),
    )

    @Test
    fun `an IllegalArgumentException is no answer`() {
        val models = failing(IllegalArgumentException("Nobody is known"))

        assertRefused("Nobody is known") { models.act(state, legal) }
        assertRefused("Nobody is known") { models.lookFor(partyQuestion) }
        assertRefused("Nobody is known") { models.party(partyQuestion, costs) }
        assertRefused("Nobody is known") { models.next(nextQuestion) }
    }

    /** The app must not go on without its party model unnoticed, but a battle can't wait. */
    @Test
    fun `a broken model only counts as no answer during a battle`() {
        val broken = IllegalStateException("The file is broken")
        val models = failing(broken)

        assertSame(broken, assertFailsWith<NoAnswerException> { models.act(state, legal) }.cause)
        assertSame(broken, assertFailsWith<IllegalStateException> { models.lookFor(partyQuestion) })
        assertSame(broken, assertFailsWith<IllegalStateException> { models.party(partyQuestion, costs) })
        assertSame(broken, assertFailsWith<IllegalStateException> { models.next(nextQuestion) })
    }

    @Test
    fun `the model hears of every battle`() {
        val models = FakeModels()
        CheckedModels(models).run {
            begin()
            begin()
        }

        assertEquals(listOf(0, 0), models.begun)
    }

    /** Without it, a model that is not ready would only be noticed as turns without an answer. */
    @Test
    fun `the model is prepared and closed`() {
        val calls = mutableListOf<String>()
        val broken = IllegalArgumentException("The file is broken")
        val models = object : Models by FakeModels() {
            override fun prepare() {
                calls += "prepare"
                throw broken
            }

            override fun close() {
                calls += "close"
            }
        }

        assertSame(broken, assertFailsWith<IllegalArgumentException> { CheckedModels(models).use { it.prepare() } })
        assertEquals(listOf("prepare", "close"), calls)
    }

    private companion object {
        const val LEVEL = 80

        /** Three copies, one of them with all limit breaks */
        const val SEVERAL = 10

        /** One copy with all limit breaks */
        const val ONLY_FULL = 11
    }
}
