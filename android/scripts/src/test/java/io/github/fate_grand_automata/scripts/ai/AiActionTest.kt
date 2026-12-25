package io.github.fate_grand_automata.scripts.ai

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

class AiActionTest {
    @Test
    fun everyActionKeepsItsNumber() {
        val actions = List(ActionMask56.SIZE) { AiAction.decode(it) }

        assertEquals(List(ActionMask56.SIZE) { it }, actions.map { it.index })
        assertEquals(ActionMask56.SIZE, actions.toSet().size)
    }

    @Test
    fun firstAndLastOfEveryKind() {
        val expected = mapOf(
            0 to AiAction.ServantSkill(servantIdx = 0, skillIdx = 0, allyTargetIdx = 0),
            14 to AiAction.ServantSkill(servantIdx = 1, skillIdx = 1, allyTargetIdx = 2),
            26 to AiAction.ServantSkill(servantIdx = 2, skillIdx = 2, allyTargetIdx = 2),
            27 to AiAction.MasterSkill(skillIdx = 0, allyTargetIdx = 0),
            35 to AiAction.MasterSkill(skillIdx = 2, allyTargetIdx = 2),
            36 to AiAction.OrderChange(frontIdx = 0, backIdx = 0),
            44 to AiAction.OrderChange(frontIdx = 2, backIdx = 2),
            45 to AiAction.SetTarget(enemyIdx = 0),
            47 to AiAction.SetTarget(enemyIdx = 2),
            48 to AiAction.CommandCard(handIdx = 0),
            52 to AiAction.CommandCard(handIdx = 4),
            53 to AiAction.NoblePhantasm(servantIdx = 0),
            55 to AiAction.NoblePhantasm(servantIdx = 2),
        )

        assertEquals(expected, expected.mapValues { AiAction.decode(it.key) })
    }

    @Test
    fun otherNumbersAreRefused() {
        assertFailsWith<IllegalArgumentException> { AiAction.decode(-1) }
        assertFailsWith<IllegalArgumentException> { AiAction.decode(ActionMask56.SIZE) }
    }
}
