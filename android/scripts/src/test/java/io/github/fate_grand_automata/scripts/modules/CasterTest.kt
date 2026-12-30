package io.github.fate_grand_automata.scripts.modules

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand
import io.github.fate_grand_automata.scripts.models.Skill
import io.github.fate_grand_automata.scripts.models.battle.BattleState
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** With the skill commands of FGA's battle scripts, which can be imported from anywhere */
class CasterTest {
    private val taps = mutableListOf<Location>()
    private val screens = FakeScreens().apply {
        shown = { setOf(Images.BattleScreen) }
        onTap = { taps += it }
    }

    /** A battle in which every skill can be used at once */
    private val battle = object : IFgoAutomataApi by screens {
        override val locations = locations(Size(1920, 1080), withBattle = true)
        override fun Region.waitVanish(image: Pattern, timeout: Duration, similarity: Double?) = true
        override fun Duration.wait(applyMultiplier: Boolean) = Unit
    }

    private fun play(command: String) =
        AutoSkill(battle, AutoSkillCommand.parse(command), Caster(battle, BattleState(), mockk())).execute(0, 0)

    @Test
    fun `a battle script with a Command Spell stops there, before anything is tapped for it`() {
        // The last skill of the first servant, a Command Spell for the first one, and the first skill of the second
        val end = assertFailsWith<AutoBattle.BattleExitException> { play("co1d") }

        assertEquals(AutoBattle.ExitReason.CommandSpellForbidden, end.reason)
        val places = battle.locations.battle
        assertEquals(listOf(places.locate(Skill.Servant.A3), places.extraInfoWindowCloseClick), taps)
    }
}
