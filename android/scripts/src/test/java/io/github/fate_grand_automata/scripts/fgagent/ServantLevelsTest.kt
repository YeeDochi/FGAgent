package io.github.fate_grand_automata.scripts.fgagent

import kotlin.test.Test
import kotlin.test.assertEquals

/** Same cases as `test_locked_skills` in `tests/test_support_pick.py` in FGAgent */
class ServantLevelsTest {
    @Test
    fun readsTheBar() {
        for ((bar, expected) in listOf(
            "7/10/1 2" to ServantLevels(listOf(7, 10, 1), 2),
            "10/10/105" to ServantLevels(listOf(10, 10, 10), 5),
            // Skills that are still locked
            "1/1/- 1" to ServantLevels(listOf(1, 1, 1), 1),
            "4/-/- 2" to ServantLevels(listOf(4, 1, 1), 2),
            "10/10/- 5" to ServantLevels(listOf(10, 10, 1), 5),
            "-/1/1 1" to ServantLevels(),
            "1/-/1 1" to ServantLevels(),
            "11/1/- 1" to ServantLevels(),
            "0/-/- 1" to ServantLevels(),
        )) {
            assertEquals(expected.skills, ServantLevels.parse(bar).skills, bar)
            if (expected.skills != null) assertEquals(expected.np, ServantLevels.parse(bar).np, bar)
        }
    }

    @Test
    fun laterLooksFillTheGaps() {
        val skills = ServantLevels(listOf(1, 2, 3))

        assertEquals(ServantLevels(listOf(1, 2, 3), 4), ServantLevels(np = 4).orElse(skills))
        assertEquals(skills, skills.orElse(null))
        val numbers = ServantLevels(level = 90, hp = 14_175, atk = 12_101)
        assertEquals(numbers.copy(skills = listOf(1, 2, 3)), skills.orElse(numbers))
    }
}
