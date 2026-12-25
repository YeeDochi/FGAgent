package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.models.ServantTarget
import kotlinx.serialization.Serializable

/**
 * What to do when a skill lets the player choose.
 *
 * @param option 0-based, from the left
 */
@Serializable
data class SkillChoice(val kind: Kind, val option: Int = 0) {
    @Suppress("EnumEntryName", "ktlint:standard:enum-entry-name-case")
    @Serializable
    enum class Kind(internal val options: List<ServantTarget>) {
        /** Cards of an NP to choose from. They are where the allies are when a skill asks for one. */
        np2(listOf(ServantTarget.Left, ServantTarget.Right)),
        np3(listOf(ServantTarget.A, ServantTarget.B, ServantTarget.C)),

        /** Buttons */
        choice2(
            listOf(ServantTarget.SpecialTarget.Choice2OptionA, ServantTarget.SpecialTarget.Choice2OptionB),
        ),
        choice3(
            listOf(
                ServantTarget.SpecialTarget.Choice3OptionA,
                ServantTarget.SpecialTarget.Choice3OptionB,
                ServantTarget.SpecialTarget.Choice3OptionC,
            ),
        ),

        /** Nothing to choose, but the servant looks different afterwards */
        transform(emptyList()),

        /** Turns off an entry of [SkillChoice.known] */
        none(emptyList()),
    }

    init {
        require(option in kind.options.indices || (kind.options.isEmpty() && option == 0)) {
            "$kind has no option $option"
        }
    }

    val asksForNp get() = kind == Kind.np2 || kind == Kind.np3

    val target get() = kind.options.getOrNull(option)

    companion object {
        /**
         * By collection number and skill (0-based). The same as `BUILTIN` in `harness/choices.py` in FGAgent. If the card
         * type of an NP changes, it is Arts.
         */
        private val known = mapOf(
            (11 to 2) to SkillChoice(Kind.np2), // Emiya: Arts, Buster
            (421 to 2) to SkillChoice(Kind.np2), // BB Dubai
            (268 to 1) to SkillChoice(Kind.np3, 1), // Space Ishtar: Quick, Arts, Buster
            (373 to 0) to SkillChoice(Kind.choice2), // Kukulcan: keep the stars, spend 10 stars
            (373 to 1) to SkillChoice(Kind.choice2),
            (373 to 2) to SkillChoice(Kind.choice2),
            (391 to 2) to SkillChoice(Kind.choice2), // UDK-Barghest: NP for all enemies, NP for one
            (428 to 0) to SkillChoice(Kind.choice3, 1), // Van Gogh (Miner): Quick, Arts, Buster
            (424 to 2) to SkillChoice(Kind.choice3), // Kishinami Hakuno: Sky, Earth, Man
            (425 to 2) to SkillChoice(Kind.choice3),
            (414 to 2) to SkillChoice(Kind.choice3, 1), // Sizuki Soujyuro: Quick, Arts, Buster
            (259 to 2) to SkillChoice(Kind.choice3), // Charlotte Corday: Arts, critical damage, NP damage
            (312 to 2) to SkillChoice(Kind.transform), // Melusine
            (394 to 2) to SkillChoice(Kind.transform), // Ptolemaios
        )

        fun of(collectionNo: Int, skill: Int) = known[collectionNo to skill]
    }
}
