package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum

/**
 * What FGAgent never does. No setting turns these off. The Python harness has the same rules in `harness/policy.py`.
 *
 * Command Spells are the third rule: `Caster.castCommandSpell` always refuses.
 */
object SafetyRules {
    /** AP is never refilled with Saint Quartz. `Locations.locate` does not even know where its row is. */
    val refills: List<RefillResourceEnum> = RefillResourceEnum.entries - RefillResourceEnum.SQ

    /** These use up embers, materials, QP or Craft Essences. */
    val blockedModes: Set<ScriptModeEnum> = setOf(
        ScriptModeEnum.ServantLevel,
        ScriptModeEnum.Skill,
        ScriptModeEnum.CEBomb,
    )

    /** Last line of defence. Whoever sees this has missed a check further up. */
    fun forbidden(what: String): Nothing = throw IllegalStateException("Forbidden by the safety rules: $what")
}
