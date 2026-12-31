package io.github.fate_grand_automata.scripts.ai.sheba.v2

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * What the model was told about servants, Craft Essences and Mystic Codes, all by their numbers at Atlas Academy. It has learned with
 * exactly these numbers, so they stay as they are, even where they are wrong: the profiles of all Craft Essences and Mystic Codes
 * and the last two numbers of every servant are zero.
 *
 * @param buckets which part of the enemies a class counts for
 * @param relation how much more damage the first class does to the second one
 */
@Serializable
class ShebaTables(
    @SerialName("class_bucket") private val buckets: Map<Int, Int>,
    @SerialName("class_relation") private val relation: Map<Int, Map<Int, Double>>,
    private val servants: Map<Int, Servant>,
    private val ces: Map<Int, CraftEssence>,
    @SerialName("mystic_codes") private val mysticCodes: Map<Int, List<Float>>,
) {
    /** @param number the collection number. @param profile colour of the Noble Phantasm, then five flags */
    @Serializable
    class Servant(
        @SerialName("cno") val number: Int,
        val classId: Int,
        val cost: Int,
        val rarity: Int,
        val lvMax: Int,
        val atkBase: Int,
        val atkMax: Int,
        val hpBase: Int,
        val hpMax: Int,
        val profile: List<Float>,
    )

    @Serializable
    class CraftEssence(val cost: Int, val rarity: Int, val atkMax: Int, val hpMax: Int, val profile: List<Float>)

    private val byNumber = servants.values.associateBy { it.number }

    val all: Collection<Servant> get() = byNumber.values

    fun servant(number: Int) = byNumber[number]

    fun craftEssence(id: Int) = ces[id]

    fun mysticCode(id: Int) = mysticCodes[id]

    /** @param enemy `null` = a class that the app has no number for */
    fun bucket(enemy: Int?) = buckets[enemy] ?: OTHER_CLASS

    fun relation(attacker: Int?, defender: Int?) = relation[attacker]?.get(defender) ?: 1.0

    companion object {
        private const val OTHER_CLASS = 15

        fun parse(text: String) = Json.decodeFromString<ShebaTables>(text)
    }
}
