package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.At
import io.github.fate_grand_automata.scripts.fgagent.BattlePhone.Question
import io.mockk.unmockkAll
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue
import kotlin.time.Duration.Companion.milliseconds

/** Whether [FrontLine] knows who stands where after an Order Change */
class OrderChangeTest {
    @AfterTest
    fun realTime() = unmockkAll()

    @Test
    fun `the two servants who were meant change places`() = BattlePhone.SIZES.forEach { size ->
        val phone = BattlePhone(size).start()

        assertTrue(phone.game.changeOrder(slot = 2, back = 1))
        assertEquals(listOf("swap 3 2"), phone.done)
        assertEquals(listOf<Int?>(0, 1, 4), phone.game.members())
        assertEquals(phone.front, phone.game.members())
        assertEquals(At.Battle, phone.at)
    }

    @Test
    fun `whoever left waits at that place in the reserve`() {
        val phone = BattlePhone().start()
        phone.game.changeOrder(slot = 2, back = 1)

        // Two servants fall, and the next ones come
        phone.front[0] = 3
        assertEquals(listOf<Int?>(3, 1, 4), phone.game.members())
        phone.front[1] = 2
        assertEquals(listOf<Int?>(3, 2, 4), phone.game.members())
    }

    @Test
    fun `a slow phone may still show the old servant`() {
        val phone = BattlePhone().start().apply { isSlowFor = 1300.milliseconds }

        assertTrue(phone.game.changeOrder(slot = 0, back = 0))
        assertEquals(listOf<Int?>(3, 1, 2), phone.game.members())
    }

    /** All that the model decides afterwards would be for the wrong servants. */
    @Test
    fun `one that did nothing is not believed`() {
        val phone = BattlePhone().start().apply { masterLeadsTo = At.Battle }

        assertFalse(phone.game.changeOrder(slot = 2, back = 0))
        assertEquals(emptyList(), phone.done)
        assertEquals(listOf<Int?>(0, 1, 2), phone.game.members())
        assertEquals(At.Battle, phone.at)
    }

    @Test
    fun `two servants who look the same are not doubted`() {
        val phone = BattlePhone(party = listOf("Mash", "Cu", "Koyan", "Koyan", "Medusa")).start()

        assertTrue(phone.game.changeOrder(slot = 2, back = 0))
        assertEquals(listOf<Int?>(0, 1, 3), phone.game.members())
    }

    @Test
    fun `another skill in its place is closed even if two questions lie on each other`() {
        val phone = BattlePhone().start().apply {
            masterLeadsTo = At.Question
            questions = listOf(Question.ThreePortraits)
            asksToConfirm = true
            isNested = true
        }

        assertFalse(phone.game.changeOrder(slot = 1, back = 0))
        assertEquals(listOf("cancel", "cancel use"), phone.done)
        assertEquals(At.Battle, phone.at)
    }

    /** The third skill of another Mystic Code. Where the servants would be to swap, its dialog has allies. */
    @Test
    fun `another skill in its place is closed without an answer`() {
        for (question in listOf(Question.ThreePortraits, Question.TwoButtons)) {
            val phone = BattlePhone().start().apply {
                masterLeadsTo = At.Question
                questions = listOf(question)
            }

            assertFalse(phone.game.changeOrder(slot = 1, back = 0))
            assertEquals(listOf("cancel"), phone.done)
            assertEquals(listOf<Int?>(0, 1, 2), phone.game.members())
        }
    }

    @Test
    fun `one that never comes back ends the run`() {
        val phone = BattlePhone().start().apply { masterLeadsTo = At.Lost }

        assertFailsWith<ScreenLostException> { phone.game.changeOrder(slot = 1, back = 0) }
    }

    @Test
    fun `a servant who transforms is nobody else`() {
        val phone = BattlePhone().start().apply { onUsed = { looks[0] = "Melusine" } }
        phone.game.useSkill(0, 2, target = null, SkillChoice(SkillChoice.Kind.transform))

        assertEquals(listOf<Int?>(0, 1, 2), phone.game.members())
        // Their cards have the new face
        assertEquals(listOf<Int?>(0, 1, 2, 0, 1), phone.game.openCards().cards.map { it.slot })
    }
}
