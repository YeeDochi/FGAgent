package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum

/**
 * What FGAgent never does. No setting turns these off.
 *
 * Command Spells were the second rule until 2026-12-30. They come back every day, so the model and battle scripts may use them.
 * But nobody comes back from a defeat with them, see [TapFence].
 *
 * Enhancing was the third one until 2026-12-27. It starts from a screen of the Enhance menu now, if the player says so.
 */
object SafetyRules {
    /** AP is never refilled with Saint Quartz. `Locations.locate` does not even know where its row is. */
    val refills: List<RefillResourceEnum> = RefillResourceEnum.entries - RefillResourceEnum.SQ

    /** The last level of a skill takes a Crystallized Lore. */
    const val HIGHEST_SKILL = 9

    /** Last line of defence. Whoever sees this has missed a check further up. */
    fun forbidden(what: String): Nothing = throw IllegalStateException("Forbidden by the safety rules: $what")
}
