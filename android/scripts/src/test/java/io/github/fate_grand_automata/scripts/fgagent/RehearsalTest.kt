package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.ScreenChange
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.contract.BattleAnswer
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiScript.ExitReason
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.safety.RehearsalException
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertTrue

class RehearsalTest {
    /** Wants these, then the first cards that it may play */
    private class Wants(vararg actions: AiAction) : Models by FakeModels() {
        val left = actions.toMutableList()
        val states = mutableListOf<AiBattleState>()

        override fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer {
            states += state
            val action = left.removeFirstOrNull()
                ?: legal.first { it is AiAction.CommandCard || it is AiAction.NoblePhantasm }
            check(action in legal) { "$action is not legal" }

            return BattleAnswer(action)
        }
    }

    private val battle = FakeBattle()

    private fun rehearse(models: Models, isBattle: Boolean = true): ExitReason {
        val screens = FakeScreens()
        every { screens.prefs.isRehearsal } returns true
        screens.onTap = { error("A tap in a rehearsal") }
        val live = mockk<LiveBattleGame>(relaxUnitFun = true) {
            every { look() } answers { battle.look() }
            every { members() } answers { battle.members() }
            every { atk() } answers { battle.atk() }
            every { isSameWave() } returns true
            every { smallHand() } answers { battle.smallHand() }
            every { openCards() } answers { battle.openCards() }
            every { closeCards() } answers { battle.closeCards() }
            every { readyNps() } answers { battle.readyNps() }
            every { buffIcons() } returns null
        }
        val setup = BattleSetup(PARTY, mysticCode = "combat_uniform")
        val parts = AiParts(
            files = mockk {
                every { checkAccount() } returns Unit
                every { setup() } returns setup
                every { tables } returns RehearsalTest.tables
                every { faces } returns mockk()
                every { storyBattles } returns emptyList()
            },
            models = CheckedModels(models),
            game = live,
            caster = mockk { every { isIdle() } returns isBattle },
            questStart = mockk {
                every { isSupportList() } returns !isBattle
                every { isParty() } returns false
                every { support } returns null
                every { pickSupport() } throws RehearsalException("A tap on a support")
            },
            party = mockk { every { inBattle(any(), any()) } returns setup },
            connectionRetry = mockk { every { needsToRetry() } returns false },
            button = mockk(relaxed = true),
            windows = mockk { every { close() } returns false },
            loading = mockk { every { isShown() } returns false },
            battles = mockk { every { finder(any(), any()) } answers { StoryFinder(firstArg()) } },
        )

        val end = assertFailsWith<AiScript.ExitException> { AiBattle(mockk(), screens, parts).script() }
        if (end.reason is ExitReason.Unexpected) throw end
        assertEquals(0, end.wins)

        return end.reason
    }

    private fun who(number: String) = tables.find(number)!!.let { RehearsedStep.Who(it.collectionNo, it.name) }

    @Test
    fun `says what it would do, and does nothing`() {
        val models = Wants(AiAction.ServantSkill(0, 1, 1), AiAction.MasterSkill(0, 0), AiAction.SetTarget(0))
        val steps = assertIs<ExitReason.Rehearsed>(rehearse(models)).steps

        val skill = assertIs<RehearsedStep.Skill>(steps[0])
        assertEquals(who(PARTY[0]) to 1, skill.who to skill.skill)
        assertEquals(0, assertIs<RehearsedStep.MasterSkill>(steps[1]).skill)
        assertIs<RehearsedStep.Target>(steps[2])
        val cards = assertIs<RehearsedStep.Attack>(steps[3]).cards
        assertEquals(3, cards.size)
        assertTrue(cards.all { it.who != null && (it.isNp || it.type != CardTypeEnum.Unknown) })
        assertEquals(4, steps.size)

        // The card screen was looked at and closed again
        assertEquals(listOf("open", "close"), battle.done)
    }

    /** The screen does not show it, and without it the model would not play a Noble Phantasm that would be ready. */
    @Test
    fun `counts the NP that skills give`() {
        battle.allyNp = listOf(0, 60, 99)
        val models = Wants(AiAction.ServantSkill(0, 1, 1))
        rehearse(models)

        fun np(state: AiBattleState) = state.front.map { it!!.np }
        assertEquals(listOf(0.0, 60.0, 99.0), np(models.states[0]))
        assertTrue(np(models.states[1])[1] > 60.0, "${np(models.states[1])}")
    }

    @Test
    fun `uses up no Command Spell, but counts it`() {
        battle.allyNp = listOf(0, 60, 99)
        battle.facts = BattleFacts(commandSpells = 1)
        val models = Wants(AiAction.CommandSpell(AiAction.Spell.NobleGauge, 1))
        val steps = assertIs<ExitReason.Rehearsed>(rehearse(models)).steps

        assertEquals(RehearsedStep.CommandSpell(AiAction.Spell.NobleGauge, who(PARTY[1])), steps[0])
        assertEquals(listOf(1, 0), models.states.take(2).map { it.commandSpells })
        assertEquals(listOf(0.0, 100.0, 99.0), models.states[1].front.map { it!!.np })
        assertEquals(listOf("open", "close"), battle.done)
    }

    @Test
    fun `fills the gauge as the game does`() {
        assertEquals(100, NobleGauge.filled(99.0, NobleGauge.most(npLevel = 1)))
        assertEquals(100, NobleGauge.filled(130.0, NobleGauge.most(npLevel = 1)))
        assertEquals(130, NobleGauge.filled(130.0, NobleGauge.most(npLevel = 2)))
        assertEquals(300, NobleGauge.filled(999.0, NobleGauge.most(npLevel = 5)))
        assertEquals(0, NobleGauge.filled(-20.0, NobleGauge.most(npLevel = 1)))
    }

    /** The screen still shows how the old ones are shared, and nobody knows where the others would go. */
    @Test
    fun `stars that skills give are shared by all cards`() {
        battle.cardStars = listOf(10, 2, 0, 0, 0)
        battle.facts = BattleFacts(turn = 3)
        battle.hand = SeenHand(battle.hand.cards.map { it.copy(stars = 2) })
        val rehearsal = Rehearsal(battle, BattlePlan(BattleSetup(PARTY), tables))
        assertEquals(battle.cardStars, rehearsal.look().cardStars)
        assertEquals(battle.hand, rehearsal.openCards())
        battle.closeCards()

        rehearsal.expect(ScreenChange(List(3) { 0.0 }, stars = 5))
        assertEquals(17, rehearsal.look().hud.stars)
        assertEquals(battle.facts, rehearsal.look().facts)
        assertEquals(emptyList(), rehearsal.look().cardStars)
        assertTrue(rehearsal.openCards().cards.all { it.stars == null })
    }

    @Test
    fun `ends at an Order Change`() {
        val models = Wants(AiAction.OrderChange(0, 1))
        val steps = assertIs<ExitReason.Rehearsed>(rehearse(models)).steps

        assertEquals(listOf<RehearsedStep>(RehearsedStep.OrderChange(who(PARTY[0]), who(PARTY[4]))), steps)
        assertEquals(emptyList(), battle.done)
    }

    @Test
    fun `there is nothing to rehearse outside of a battle`() {
        assertEquals(ExitReason.NotRehearsable, rehearse(FakeModels(), isBattle = false))
        assertEquals(emptyList(), battle.done)
    }

    private companion object {
        val PARTY = listOf("castoria", "2", "17", "3", "428", "11")
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    }
}
