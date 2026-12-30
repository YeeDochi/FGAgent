package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** When a daily quest must not be opened, or was not. The ways that work are in [ComebackWalkTest]. */
class DailyWalkTest {
    /** The list of the quests for embers. @param levels the easiest first, `null` = something covers it */
    private class Phone(private vararg val levels: Int?) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        val quests = mutableListOf<Int?>()
        private val picture = Drawing(intArrayOf(120, 90, 40)).apply {
            val title = MenuMark.TitleDaily
            paste(PICTURES.getValue(title.file), title.at!!)
            levels.forEachIndexed { i, level ->
                val y = FIRST + PITCH * i
                fill(937..1840, y..y + 98, 30, 30, 170)
                fill(937..1840, y + 99..y + 200, 160)
                if (level != null) paste(LEVELS.getValue("level_$level"), 1728, y + 40)
            }
        }.toPicture()

        override fun look() = picture

        override fun tap(x: Int, y: Int) {
            // The scroll bar has nowhere to go
            if (x < 1850) quests += levels[(y - FIRST) / PITCH]
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = Unit
        override fun wait(duration: Duration) = Unit

        fun open(level: Int, isOpen: () -> Boolean) =
            DailyWalk(this, MenuFinder(PICTURES), DailyQuestReader(LEVELS), isOpen).open(DailyQuest.Kind.Embers, level)
    }

    /** It could be one that the party can't win. */
    @Test
    fun `no quest is opened while the level of one is not certain`() {
        for (levels in listOf(arrayOf(10, null, 40), arrayOf(null, 25, 40), arrayOf(10, 25, null))) {
            val phone = Phone(*levels)

            assertFailsWith<ScreenLostException>("${levels.toList()}") { phone.open(40) { true } }
            assertEquals(emptyList(), phone.quests)
        }
    }

    @Test
    fun `it ends if the list of supports does not come`() {
        val phone = Phone(10, 25, 40)

        assertFailsWith<ScreenLostException> { phone.open(25) { false } }
        assertEquals(listOf<Int?>(25), phone.quests)
    }

    private companion object {
        const val FIRST = 173
        const val PITCH = 281
        val PICTURES by lazy { AccountSamples.pictures("account") }
        val LEVELS by lazy { AccountSamples.pictures("daily") }
    }
}
