package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.At
import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.Question
import io.mockk.unmockkAll
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.seconds

class SkillCasterTest {
    @AfterTest
    fun realTime() = unmockkAll()

    private fun phone(change: BattlePhone.() -> Unit = {}) = BattlePhone().apply(change).start()

    private fun BattlePhone.use(target: Int? = null, choice: SkillChoice? = null) =
        game.useSkill(slot = 0, skill = 2, target, choice)

    private fun choice(kind: SkillChoice.Kind, option: Int = 0) = SkillChoice(kind, option)

    /** As long as they are dark, all skills look like used ones, and the next one would never be tried. */
    @Test
    fun `a skill is over once the buttons are bright again`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start()

        assertTrue(phone.use())
        assertEquals(listOf("skill 1 3"), phone.done)
        assertEquals(At.Battle, phone.at)
        assertTrue(phone.isBright)
    }

    @Test
    fun `the question whether to use a skill gets an answer if the game asks`() {
        for (asks in listOf(true, false)) {
            val phone = phone { asksToConfirm = asks }

            assertTrue(phone.use() && phone.use())
            assertEquals(listOf("skill 1 3", "skill 1 3"), phone.done)
            assertEquals(if (asks) 2 else 0, phone.okTaps)
        }
    }

    /** For example if the first tap was lost */
    @Test
    fun `a question that the first skill did not get is still answered`() {
        val phone = phone()

        assertTrue(phone.use())
        phone.asksToConfirm = true
        assertTrue(phone.use())
        assertEquals(listOf("skill 1 3", "skill 1 3"), phone.done)
        assertEquals(1, phone.okTaps)
    }

    /** Their portraits move to the middle if somebody is missing. */
    @Test
    fun `the ally who was meant gets the skill`() {
        val standing = mapOf(
            listOf(0, 1, 2) to Question.ThreePortraits,
            listOf(0, 1) to Question.TwoPortraits,
            listOf(0, 2) to Question.TwoPortraits,
            listOf(1, 2) to Question.TwoPortraits,
            listOf(2) to Question.OnePortrait,
        )
        for ((slots, question) in standing) {
            for (target in slots) {
                val phone = phone { for (slot in 0..2) if (slot !in slots) front[slot] = null }
                phone.questions = listOf(question)

                assertTrue(phone.game.useSkill(slots.last(), 0, target, choice = null))
                assertEquals("answer ${slots.indexOf(target) + 1}", phone.done.first(), "$target of $slots")
                assertEquals(2, phone.done.size)
            }
        }
    }

    @Test
    fun `the option that was meant is chosen`() {
        val kinds = mapOf(
            SkillChoice.Kind.np2 to Question.TwoPortraits,
            SkillChoice.Kind.np3 to Question.ThreePortraits,
            SkillChoice.Kind.choice2 to Question.TwoButtons,
            SkillChoice.Kind.choice3 to Question.ThreeButtons,
        )
        for ((kind, question) in kinds) {
            for (option in question.options.indices) {
                val phone = phone { questions = listOf(question) }

                assertTrue(phone.use(choice = choice(kind, option)))
                assertEquals(listOf("answer ${option + 1}", "skill 1 3"), phone.done, "$kind")
            }
        }
    }

    @Test
    fun `an ally is chosen after the option`() {
        val phone = phone { questions = listOf(Question.TwoButtons, Question.ThreePortraits) }

        assertTrue(phone.use(target = 2, choice(SkillChoice.Kind.choice2, 1)))
        assertEquals(listOf("answer 2", "answer 3", "skill 1 3"), phone.done)
    }

    /** For example "Spend 10 stars" without any */
    @Test
    fun `the first option is taken if the other one can't be chosen`() {
        val phone = phone {
            questions = listOf(Question.TwoButtons, Question.ThreePortraits)
            greyed = setOf(1)
        }

        assertTrue(phone.use(target = 1, choice(SkillChoice.Kind.choice2, 1)))
        assertEquals(listOf("answer 1", "answer 2", "skill 1 3"), phone.done)
    }

    /** Some need an upgrade before they ask for anything. */
    @Test
    fun `a skill that asks for nothing is used without an answer`() {
        for (kind in listOf(SkillChoice.Kind.np2, SkillChoice.Kind.choice3)) {
            val phone = phone()

            assertTrue(phone.use(choice = choice(kind)))
            assertEquals(listOf("skill 1 3"), phone.done)
        }
    }

    @Test
    fun `an unknown question with portraits is cancelled`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start().apply { questions = listOf(Question.TwoPortraits) }

        assertFalse(phone.use())
        assertEquals(listOf("cancel"), phone.done)
        assertEquals(At.Battle, phone.at)
        assertTrue(phone.log.any { "unknown" in it })
    }

    @Test
    fun `an unknown question with buttons gets the first one`() {
        for (question in listOf(Question.TwoButtons, Question.ThreeButtons)) {
            val phone = phone { questions = listOf(question) }

            assertTrue(phone.use())
            assertEquals(listOf("answer 1", "skill 1 3"), phone.done)
        }
    }

    @Test
    fun `a question that stays open is cancelled`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start().apply {
            questions = listOf(Question.TwoButtons)
            greyed = setOf(0, 1)
        }

        assertFalse(phone.use(choice = choice(SkillChoice.Kind.choice2)))
        assertEquals(listOf("cancel"), phone.done)
        assertEquals(At.Battle, phone.at)
    }

    @Test
    fun `the question whether to use a skill is closed too if it is behind another one`() {
        val uses = listOf<BattlePhone.() -> Boolean>(
            { use() },
            { game.useMasterSkill(0, target = null) },
        )
        for (isUsed in uses) {
            val phone = phone {
                asksToConfirm = true
                isNested = true
                questions = listOf(Question.ThreePortraits)
            }

            assertFalse(phone.isUsed())
            assertEquals(listOf("cancel", "cancel use"), phone.done)
            assertEquals(At.Battle, phone.at)
        }
    }

    @Test
    fun `the close button is tapped where it is`() {
        val phone = phone {
            questions = listOf(Question.TwoButtons)
            greyed = setOf(0, 1)
            closeShift = 60
        }

        assertFalse(phone.use(choice = choice(SkillChoice.Kind.choice2)))
        assertEquals(listOf("cancel"), phone.done)
        assertEquals(At.Battle, phone.at)
    }

    @Test
    fun `a question that can't be closed ends the run`() {
        val phone = phone {
            questions = listOf(Question.ThreePortraits)
            canClose = false
        }

        assertFailsWith<ScreenLostException> { phone.use() }
        assertEquals(emptyList(), phone.done)
    }

    @Test
    fun `a long animation is waited for, but not forever`() {
        val slow = phone { animation = 15.seconds }
        assertTrue(slow.use())
        assertEquals(At.Battle, slow.at)

        assertFailsWith<ScreenLostException> { phone { animation = 60.seconds }.use() }
    }

    @Test
    fun `a master skill is used on the ally`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start().apply { questions = listOf(Question.ThreePortraits) }

        assertTrue(phone.game.useMasterSkill(1, target = 2))
        assertEquals(listOf("answer 3", "master 2"), phone.done)
    }

    /** The Mystic Code of some story quests has other skills than the one of the player. */
    @Test
    fun `a master skill that asks for something unknown is closed`() {
        val phone = phone { questions = listOf(Question.ThreePortraits) }

        assertFalse(phone.game.useMasterSkill(0, target = null))
        assertEquals(listOf("cancel"), phone.done)
        assertEquals(At.Battle, phone.at)
    }

    @Test
    fun `a Command Spell is used on the ally`() = BattlePhone.SIZES.forEach { size ->
        for ((i, spell) in AiAction.Spell.entries.withIndex()) {
            val phone = BattlePhone(size).start().apply { questions = listOf(Question.ThreePortraits) }

            assertTrue(phone.game.useCommandSpell(spell, target = 1))
            assertEquals(listOf("answer 2", "spell ${i + 1}"), phone.done)
            assertEquals(1, phone.okTaps)
            assertEquals(At.Battle, phone.at)
        }
    }

    @Test
    fun `Command Spells that a quest does not allow are left alone`() {
        val forbidden = phone { areSpellsForbidden = true }
        assertFalse(forbidden.game.useCommandSpell(AiAction.Spell.NobleGauge, target = 0))
        assertEquals(emptyList(), forbidden.done)

        val ignored = phone { isSpellIgnored = true }
        assertFalse(ignored.game.useCommandSpell(AiAction.Spell.FullHp, target = 0))
        assertEquals(listOf("close spells"), ignored.done)

        for (phone in listOf(forbidden, ignored)) {
            assertEquals(0, phone.okTaps)
            assertEquals(At.Battle, phone.at)
        }
    }

    @Test
    fun `a master skill that never comes back ends the run`() {
        val phone = phone { masterLeadsTo = At.Lost }

        assertFailsWith<ScreenLostException> { phone.game.useMasterSkill(0, target = null) }
    }
}
