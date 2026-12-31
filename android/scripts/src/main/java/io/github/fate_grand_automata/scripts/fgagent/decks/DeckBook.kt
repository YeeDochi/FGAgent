package io.github.fate_grand_automata.scripts.fgagent.decks

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.util.concurrent.ConcurrentHashMap
import kotlin.math.min

/**
 * Something that a skill, a Noble Phantasm or a Craft Essence does. The names are those of the simulator of FGAgent.
 *
 * @param turns -1 = for the whole battle
 * @param chance can be more than 1, to beat the resistance of enemies
 * @param share how often it is this one, of several things that can happen
 * @param other whether it belongs to another option of the skill than the one that the AI uses
 */
@Serializable
class DeckEffect(
    val type: String,
    val target: String,
    val value: Double = 0.0,
    val turns: Double = 0.0,
    val chance: Double = 1.0,
    val useRate: Double = 1.0,
    val share: Double = 1.0,
    val versus: List<String> = emptyList(),
    val versusAll: Boolean = false,
    val needs: List<String> = emptyList(),
    val needsField: List<String> = emptyList(),
    val whileField: List<String> = emptyList(),
    val other: Boolean = false,
)

interface Fighter {
    val className: String

    /** `null` = neutral */
    val attribute: String?
    val traits: Set<String>
}

internal fun Fighter.matches(wanted: List<String>, all: Boolean = false) =
    if (all) traits.containsAll(wanted) else wanted.any { it in traits }

/**
 * @param hp of the first bar, and [bars] of the others
 * @param defence what its passive skills take from all damage
 * @param charge turns until its Noble Phantasm, 0 = it has none
 */
@Serializable
class DeckEnemy(
    override val className: String,
    override val attribute: String? = null,
    override val traits: Set<String> = emptySet(),
    val hp: Int,
    val bars: List<Int> = emptyList(),
    val atk: Int,
    val defence: Double = 0.0,
    val charge: Int = 3,
    val npMult: Double = 3.0,
    val npAoe: Boolean = false,
    val actions: Int = 1,
    val crit: Double = 0.0,
) : Fighter {
    val totalHp get() = hp + bars.sum()
}

/** A battle that a party can be rated for */
class DeckQuest(val key: String, val field: Set<String>, val waves: List<List<DeckEnemy>>) {
    val enemies = waves.flatten()

    /** Who has the most HP */
    val boss = enemies.maxBy { it.totalHp }

    init {
        require(waves.isNotEmpty() && waves.all { it.isNotEmpty() }) { "$key has a wave without enemies" }
    }
}

/** One of the bosses of the mock battle, with texts for the player. They are those of `harness/mock_battle.py`. */
@Serializable
class DeckBoss(
    val key: String,
    val title: String,
    val chapter: String,
    /** Good against it */
    val classes: List<String>,
    val notes: String,
    /** What it can do in the game, but not in the simulator that the party model has learned from */
    val leftOut: String,
    val orderChange: Boolean,
    private val field: Set<String>,
    private val waves: List<List<DeckEnemy>>,
) {
    val quest get() = DeckQuest(key, field, waves)
}

/** How many Rank Up quests a servant has done for each of the three skills, and for the Noble Phantasm */
data class DeckRankUps(val skills: List<Int>, val np: Int)

/**
 * How far a servant was raised.
 *
 * @param level grails count too
 * @param lockedSkills from 1
 * @param append2 and the others are the levels of these append skills, 0 = not unlocked. Nothing looks at Extra attacks, which
 * the first one is for
 * @param fouAtk and [fouHp] what Fous have added
 * @param rankUps `null` = nobody has read them. Then all that Korea has count as done
 */
data class DeckGrowth(
    val level: Int,
    val np: Int = 1,
    val skills: List<Int> = List(3) { 1 },
    val lockedSkills: List<Int> = emptyList(),
    val append2: Int = 0,
    val append5: Int = 0,
    val fouAtk: Int = 0,
    val fouHp: Int = 0,
    val rankUps: DeckRankUps? = null,
    val append3: Int = 0,
    val append4: Int = 0,
)

class DeckSkill(val cooldown: Int, val effects: List<DeckEffect>)

/** @param own whether [traits] are looked for on the servant instead of the enemy, and [all] = it has to have all of them */
@Serializable
class DeckPhantasm(
    val card: String,
    val mult: Double,
    val aoe: Boolean,
    val before: List<DeckEffect> = emptyList(),
    val after: List<DeckEffect> = emptyList(),
    val special: Double = 1.0,
    val traits: List<String> = emptyList(),
    val own: Boolean = false,
    val all: Boolean = false,
) {
    val deals get() = mult > 0
}

/** A servant with the numbers of its [growth] */
class DeckServant internal constructor(
    val number: Int,
    val rarity: Int,
    override val className: String,
    override val attribute: String?,
    override val traits: Set<String>,
    val growth: DeckGrowth,
    val atk: Int,
    val hp: Int,
    /** The five cards */
    val deck: List<String>,
    /** Of each card */
    val hits: Map<String, Int>,
    private val npGain: Double,
    private val cardNpGain: Map<String, Double>,
    /** Those that it doesn't have yet do nothing */
    val skills: List<DeckSkill>,
    val np: DeckPhantasm,
    val passives: List<DeckEffect>,
) : Fighter {
    fun npGain(card: String) = cardNpGain[card] ?: npGain
}

/**
 * @param full whether it has all four limit breaks
 * @param level `null` = nobody knows. Then it counts as raised to the highest one
 */
data class DeckCeKey(val number: Int, val full: Boolean, val level: Int? = null)

/** @param only collection numbers of the servants for whom it does something besides its [atk] and [hp]. Empty = all */
class DeckCe(
    private val np: Double,
    val atk: Int,
    val hp: Int,
    private val effects: List<DeckEffect>,
    private val only: List<Int> = emptyList(),
) {
    fun worksFor(servant: Int) = only.isEmpty() || servant in only

    /** NP at the start, in percent */
    fun np(servant: Int) = if (worksFor(servant)) np else 0.0

    fun effects(servant: Int) = if (worksFor(servant)) effects else emptyList()
}

/** What a Craft Essence does without or with all limit breaks */
@Serializable
private class DeckCeSkill(val np: Double, val effects: List<DeckEffect>)

/** @param atk and [hp] at level 1, and at [lvMax] */
@Serializable
private class DeckCeRow(
    val number: Int,
    val keys: List<String>,
    val lvMax: Int,
    val atk: List<Int>,
    val hp: List<Int>,
    val usual: DeckCeSkill,
    val full: DeckCeSkill,
    val only: List<Int> = emptyList(),
) {
    fun at(key: DeckCeKey): DeckCe {
        val level = (key.level ?: lvMax).coerceIn(1, lvMax)

        // Atlas has the values of every level: none is further than 3 points from this line
        fun stat(ends: List<Int>) = ends[0] + ((ends[1] - ends[0]) * (level - 1.0) / (lvMax - 1)).toInt()
        val skill = if (key.full) full else usual

        return DeckCe(skill.np, stat(atk), stat(hp), skill.effects, only)
    }
}

/**
 * Everything that is needed to rate parties. `python -m harness.port_decks assets` in FGAgent makes the file.
 */
class DeckBook private constructor(private val json: JsonObject) {
    private val servants = json.getValue("servants").jsonArray.map { it.jsonObject }
        .associateBy { it.getValue("number").jsonPrimitive.int }
    private val naturalLevels: Map<Int, Int> = read("naturalLevel")

    private val craftEssences = read<List<DeckCeRow>>("craftEssences").associateBy { it.number }
    private val craftEssenceNumbers =
        craftEssences.values.flatMap { row -> row.keys.map { it to row.number } }.toMap()
    private val knownCes = ConcurrentHashMap<DeckCeKey, DeckCe>()

    val rules = DeckRules(read("attack"), read("affinity"), read("attributes"))

    /** All that can be playable, and traits of a battlefield, in the order in which the model gets them */
    internal val classes: List<String> = read("classes")
    internal val fieldTraits: List<String> = read("fieldTraits")

    val bosses: List<DeckBoss> = read("bosses")

    private inline fun <reified T> read(name: String): T = format.decodeFromJsonElement(json.getValue(name))

    fun knows(servant: Int) = servant in servants

    /** Collection numbers of the servants with so many stars, in order. Without those who are not in Korea yet */
    fun servants(rarity: Int) = servants.filterValues {
        it.getValue("rarity").jsonPrimitive.int == rarity && it.getValue("isInKorea").jsonPrimitive.boolean
    }.keys.sorted()

    /** @return `null` if the simulator doesn't know this servant */
    fun className(servant: Int) = servants[servant]?.getValue("className")?.jsonPrimitive?.content

    /** @return `null` if nothing is known about it, because it is new */
    fun craftEssence(key: DeckCeKey) = craftEssences[key.number]?.let { row -> knownCes.getOrPut(key) { row.at(key) } }

    /** @param key its name in the simulator. There is another one for those with all limit breaks. */
    fun craftEssenceNumber(key: String) = craftEssenceNumbers[key]

    /**
     * Those that the party screen can be read for. Some only have a name with all limit breaks.
     *
     * @param pictures keys before and after all limit breaks with a "+" between them, as `PartyCardReader` gets them
     */
    fun readableCraftEssences(pictures: Collection<String>): Set<DeckCeKey> = pictures.flatMap { keys ->
        val parts = keys.split('+')

        listOf(parts.first() to false, parts.last() to true).mapNotNull { (key, isFull) ->
            craftEssenceNumber(key)?.let { DeckCeKey(it, isFull) }
        }
    }.toSet()

    /** Without grails */
    fun naturalLevel(rarity: Int) = naturalLevels.getValue(rarity)

    /** @return `null` if the simulator doesn't know this servant */
    fun servant(number: Int, growth: DeckGrowth): DeckServant? {
        val row = servants[number] ?: return null
        val phantasm = growth.rankUps?.let { row["npVersions"]?.jsonArray?.version(it.np)?.jsonObject } ?: row
        val upgraded = row["skillVersions"]?.jsonObject

        // The curve of Mash ends at level 90
        fun stat(name: String) =
            row.getValue(name).jsonArray.let { it[growth.level.coerceIn(1, it.size) - 1] }.jsonPrimitive.int
        fun <T> atNp(name: String, read: (JsonElement) -> T) = read(phantasm.getValue(name).at(growth.np))

        return DeckServant(
            number = number,
            rarity = row.getValue("rarity").jsonPrimitive.int,
            className = row.getValue("className").jsonPrimitive.content,
            attribute = row.getValue("attribute").takeIf { it != JsonNull }?.jsonPrimitive?.content,
            traits = format.decodeFromJsonElement(row.getValue("traits")),
            growth = growth,
            atk = stat("atkByLevel") + growth.fouAtk,
            hp = stat("hpByLevel") + growth.fouHp,
            deck = format.decodeFromJsonElement(row.getValue("deck")),
            hits = format.decodeFromJsonElement(row.getValue("hits")),
            npGain = atNp("npGain") { format.decodeFromJsonElement(it) },
            cardNpGain = atNp("cardNpGain") { format.decodeFromJsonElement(it) },
            skills = row.getValue("skills").jsonArray.mapIndexed { i, skill ->
                val version = growth.rankUps?.let {
                    upgraded?.get("${i + 1}")?.jsonArray?.version(it.skills[min(i, 2)])
                }
                val now = (version ?: skill).at(growth.skills[min(i, 2)]).jsonObject
                val isLocked = i + 1 in growth.lockedSkills

                DeckSkill(
                    now.getValue("cooldown").jsonPrimitive.int,
                    if (isLocked) emptyList() else format.decodeFromJsonElement(now.getValue("effects")),
                )
            },
            np = atNp("np") { format.decodeFromJsonElement(it) },
            passives =
            effects(row.getValue("passives")) + appends(row, "3", growth.append3) +
                appends(row, "4", growth.append4),
        )
    }

    private fun effects(json: JsonElement): List<DeckEffect> = format.decodeFromJsonElement(json)

    /** These work like passive skills. */
    private fun appends(row: JsonObject, number: String, level: Int) =
        if (level == 0) emptyList() else effects(row.getValue("appends").jsonObject.getValue(number).at(level))

    companion object {
        private val format = Json { ignoreUnknownKeys = true }

        /** Something that isn't the same at all levels is a list that starts with this. */
        private val BY_LEVEL = JsonPrimitive("=")

        fun parse(text: String) = DeckBook(Json.parseToJsonElement(text).jsonObject)

        /** After so many upgrades. Korea may have one more than this data, until the next update */
        private fun JsonArray.version(rankUps: Int) = get(rankUps.coerceIn(indices))

        private fun JsonElement.at(level: Int): JsonElement = when (this) {
            is JsonArray -> if (firstOrNull() ==
                BY_LEVEL
            ) {
                get(level.coerceIn(1, size - 1))
            } else {
                JsonArray(map { it.at(level) })
            }

            is JsonObject -> JsonObject(mapValues { (_, value) -> value.at(level) })

            else -> this
        }
    }
}

/**
 * Which battles the main story has.
 *
 * @param level the one that the game recommends
 * @param guest whether a servant of the story comes along, and [restricted] = there are rules for the party. A rating
 * ignores both.
 */
@Serializable
class DeckStoryBattle(
    val key: String,
    val title: String,
    val level: Int? = null,
    val guest: Boolean = false,
    val restricted: Boolean = false,
    internal val field: Set<String> = emptySet(),
    internal val waves: List<List<Int>>,
)

@Serializable
class DeckWar(val id: Int, val name: String, val battles: List<DeckStoryBattle>)

/** From the same source as [DeckBook] */
@Serializable
class DeckStories(val wars: List<DeckWar>, private val enemies: List<DeckEnemy>) {
    /** All of them, in the order in which they are played */
    private val order by lazy { wars.sortedBy { it.id }.flatMap { it.battles }.map(::quest) }

    fun battle(key: String) = wars.firstNotNullOfOrNull { war -> war.battles.find { it.key == key } }

    /** What comes after this one, up to the last chapter that is known. Empty if this one is not in the story */
    fun after(key: String): List<DeckQuest> {
        val at = order.indexOfFirst { it.key == key }

        return if (at < 0) emptyList() else order.drop(at + 1)
    }

    fun quest(battle: DeckStoryBattle) = DeckQuest(
        battle.key,
        battle.field,
        battle.waves.map { wave ->
            wave.map { enemies[it] }
        },
    )

    companion object {
        fun parse(text: String) = Json.decodeFromString<DeckStories>(text)
    }
}
