package io.github.fate_grand_automata.scripts.entrypoints

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.AutoSkillUpgrade.ExitReason
import io.github.fate_grand_automata.scripts.entrypoints.AutoSkillUpgrade.SkillResult
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.models.SkillUpgradeState
import io.github.fate_grand_automata.scripts.modules.ConnectionRetry
import io.github.fate_grand_automata.scripts.modules.EnhancementScreen
import io.github.fate_grand_automata.scripts.modules.SkillLevel
import io.github.fate_grand_automata.scripts.modules.SkillLevelReader
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

class AutoSkillUpgradeTest {
    /** The Skill Enhancement screen of a servant with these levels. There is enough for all, also for level 10. */
    private class Game(private vararg val levels: Int, private val fake: FakeScreens = FakeScreens()) :
        IFgoAutomataApi by fake {
        val taps = mutableListOf<Location>()

        /** Which skill went up to which level, in this order */
        val raised = mutableListOf<Pair<Int, Int>>()
        private var chosen = 1
        private var asks = false

        init {
            fake.shown = { setOf(if (asks) Images.Ok else Images.SkillMenuBanner, Images.Enhance) }
            fake.onTap = ::tap
        }

        private fun tap(place: Location) {
            taps += place
            val skill = (1..3).find { locations.skill.skillLocation(it) == place }
            when {
                asks -> if (place == locations.skill.confirmationDialogRegion.center) {
                    asks = false
                    raised += chosen to ++levels[chosen - 1]
                }

                skill != null -> chosen = skill

                place == locations.enhanceRegion.center -> asks = true
            }
        }

        /** Nobody is lent here, so there is no other question with OK. */
        override fun Region.contains(images: Collection<Pattern>) =
            this != locations.tempServantEnhancementRegion && images.any { exists(it) }

        override fun Region.detectText(outlinedText: Boolean, upscale: Boolean): String {
            val title = locations.enhancementBannerRegion
            val skill = (1..3).first { locations.skill.skillLevelRegion(it, title, hasFormBar = false) == this }

            return "Lv. ${levels[skill - 1]}/10"
        }

        override fun Duration.wait(applyMultiplier: Boolean) = Unit

        fun raise(vararg targets: Int): AutoSkillUpgrade.ExitException {
            val state = SkillUpgradeState().apply {
                currentLevels = levels.map(SkillLevel::Known)
                targetLevels = targets.toList()
            }
            val screen = EnhancementScreen(this)
            val reader = SkillLevelReader(this)
            val tool = AutoSkillUpgrade(ConnectionRetry(this), screen, reader, state, ExitManager(), this)

            return assertFailsWith<AutoSkillUpgrade.ExitException> {
                tool.script()
            }.also { if (it.reason is ExitReason.Unexpected) throw it }
        }
    }

    @Test
    fun `each skill goes up to its target, and the others stay as they are`() {
        val game = Game(4, 6, 1)
        val end = game.raise(6, 6, 2)

        assertEquals(ExitReason.Done, end.reason)
        assertEquals(listOf(1 to 5, 1 to 6, 3 to 2), game.raised)
        assertEquals(
            listOf(SkillResult.TargetReached, SkillResult.NotSelected, SkillResult.TargetReached),
            end.summaries.map { it.result },
        )
    }

    /** The last level takes a Crystallized Lore. */
    @Test
    fun `no skill goes above 9, whatever the target is`() {
        val game = Game(8, 9, 10)
        val end = game.raise(10, 10, 10)

        assertEquals(listOf(1 to 9), game.raised)
        assertEquals(listOf(9, 9, 10), end.summaries.map { it.endLevel })
    }

    @Test
    fun `nothing is tapped if only the last level is left`() {
        val game = Game(9, 9, 9)

        assertEquals(ExitReason.Done, game.raise(10, 10, 10).reason)
        assertEquals(emptyList(), game.taps)
    }
}
