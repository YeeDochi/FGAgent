package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** Which row of the model's own table tells what a skill or a Noble Phantasm does. Comes with the model */
@Serializable
class GdnLookup(
    /** By Atlas id */
    val servants: Map<Int, Servant>,
    /** Atlas id -> its three skills at level 10 */
    @SerialName("mystic_codes") val mysticCodes: Map<Int, List<Int>>,
) {
    /** It only has the lowest and the highest level. */
    @Serializable
    class Servant(
        private val sk1: List<Int>,
        private val sk10: List<Int>,
        private val np1: Int,
        private val np5: Int,
    ) {
        fun skill(index: Int, level: Int) = nearest(level, 1 to sk1, 10 to sk10).getOrElse(index) { 0 }

        fun np(level: Int) = nearest(level, 1 to np1, 5 to np5)

        private fun <T> nearest(level: Int, low: Pair<Int, T>, high: Pair<Int, T>) =
            if (level - low.first < high.first - level) low.second else high.second
    }
}

/** What the engine that the model has learned from calls the things of the app. `scripts/export_laplace_v2_tables.py` makes it. */
@Serializable
class GdnNames(
    /** By [Buff.name] */
    private val buffs: Map<String, BuffType>,
    /** The marks of those that only differ in them, by one of [Buff.marks] */
    private val states: Map<String, List<Int>>,
    /** The name of a Mystic Code -> its Atlas id */
    val mysticCodes: Map<String, Int>,
) {
    /**
     * @param per its value for a [Buff.value] of 1
     * @param short whether it ends with our own turn, and not with that of the enemies
     * @param marks the traits that it has itself
     */
    @Serializable
    class BuffType(val type: Int, val per: Double, val short: Boolean, val marks: List<Int>)

    /** `null` if the model doesn't know such a buff */
    fun of(buff: Buff) = buffs[buff.name]

    fun marksOf(buff: Buff) = buff.marks.firstNotNullOfOrNull { states[it] } ?: of(buff)?.marks.orEmpty()
}

class GdnTables(val lookup: GdnLookup, val names: GdnNames) {
    companion object {
        private const val LOOKUP = "ai/v2_gdn_lookup.json"
        private const val NAMES = "ai/laplace_v2_tables.json"
        private val json = Json { ignoreUnknownKeys = true }

        fun read(files: ModelFiles) = GdnTables(
            json.decodeFromString(files.text(LOOKUP)),
            json.decodeFromString(files.text(NAMES)),
        )

        private fun ModelFiles.text(path: String) = asset(path).use { it.readBytes().decodeToString() }
    }
}
