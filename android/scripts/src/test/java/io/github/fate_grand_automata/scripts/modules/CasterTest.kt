package io.github.fate_grand_automata.scripts.modules

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.entrypoints.AutoBattle
import io.github.fate_grand_automata.scripts.fgagent.FakeScreens
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.fate_grand_automata.scripts.models.AutoSkillCommand
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.ServantTarget
import io.github.fate_grand_automata.scripts.models.Skill
import io.github.fate_grand_automata.scripts.models.battle.BattleState
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.time.Duration

/** With the skill commands of FGA's battle scripts, which can be imported from anywhere */
class CasterTest {
    private val taps = mutableListOf<Location>()
    private val screens = FakeScreens().apply {
        shown = { setOf(Images.BattleScreen, Images.CommandSpell, Images.Cancel) }
        onTap = { taps += it }
    }

    private val spell = Location(1280, 700)
    private val icon = Region(2136, 242, 42, 22)

    /** A battle in which every skill can be used at once */
    private val battle = object : IFgoAutomataApi by screens {
        override val locations = locations(Size(1920, 1080), withBattle = true).apply {
            every { battle.master.commandSpellSearchRegion } returns icon
            every { battle.master.cancelCommandSpellRegion } returns Region(1078, 764, 95, 174)
            every { battle.master.locate(any<Skill.CommandSpell>()) } returns spell
        }
        override fun Region.waitVanish(image: Pattern, timeout: Duration, similarity: Double?) = true
        override fun Duration.wait(applyMultiplier: Boolean) = Unit
    }

    private val places = battle.locations.battle
    private val tracker = mockk<ServantTracker> {
        every { deployed } returns FieldSlot.list.associateWith { mockk() }
    }

    private fun play(command: String) =
        AutoSkill(battle, AutoSkillCommand.parse(command), Caster(battle, BattleState(), tracker)).execute(0, 0)

    @Test
    fun `a battle script uses its Command Spell`() {
        // The last skill of the first servant, a Command Spell for the first one, and the first skill of the second
        play("co1d")

        val expected = listOf(
            places.locate(Skill.Servant.A3),
            places.extraInfoWindowCloseClick,
            Location(icon.x, 150),
            spell,
            places.skillOkClick,
            places.locate(ServantTarget.A),
            places.extraInfoWindowCloseClick,
            places.locate(Skill.Servant.B1),
            places.extraInfoWindowCloseClick,
        )
        assertEquals(expected, taps)
    }

    @Test
    fun `a battle script ends if no Command Spell is left`() {
        screens.shown = { setOf(Images.BattleScreen, Images.CommandSpell) }
        val end = assertFailsWith<AutoBattle.BattleExitException> { play("o1d") }

        assertEquals(AutoBattle.ExitReason.OutOfCommandSpells, end.reason)
        assertEquals(listOf(Location(icon.x, 150), spell), taps)
    }
}
