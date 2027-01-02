package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedItem
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** What an ascension or a level of a skill takes. @param items their keys in the catalog, or empty for those without a picture */
data class GrowthCost(val qp: Int, val items: Map<String, Int>)

/**
 * The costs of all servants. `python -m harness.port_account assets` in FGAgent makes the file, and the rules in here are those
 * of `harness/materials.py`.
 */
class GrowthCosts private constructor(private val servants: Map<Int, List<List<GrowthCost>>>) {
    /**
     * Of the next one after [done] ascensions.
     *
     * @return `null` if there is none, or if it takes no materials: Mash ascends with the story
     */
    fun ascension(servant: Int, done: Int) = servants[servant]?.get(0)?.getOrNull(done)

    /** From this level to the next. `null` at the highest one */
    fun skill(servant: Int, level: Int) = servants[servant]?.get(1)?.getOrNull(level - 1)

    /** With the servants that only [more] has */
    operator fun plus(more: GrowthCosts) = GrowthCosts(more.servants + servants)

    companion object {
        fun parse(text: String): GrowthCosts {
            val json = Json.parseToJsonElement(text).jsonObject
            val items = json.getValue("items").jsonArray.map { it.jsonPrimitive.content }
            fun cost(step: JsonElement) = step.jsonArray.map { it.jsonPrimitive.int }.let { numbers ->
                val parts = numbers.drop(1).chunked(2).groupBy({ items[it[0]] }, { it[1] })

                GrowthCost(numbers[0], parts.mapValues { it.value.sum() })
            }

            return GrowthCosts(
                json.getValue("servants").jsonObject.entries.associate { (number, kinds) ->
                    number.toInt() to kinds.jsonArray.map { it.jsonArray.map(::cost) }
                },
            )
        }
    }
}

/** What the account had when it was read. If its items were never read, there is enough for nothing. */
class Stock(private val qp: Long, private val items: Map<String, Int>) {
    constructor(account: Account) : this(
        account.qp ?: 0,
        account.items.groupBy({ it.key }, { it.count }).mapValues { it.value.sum() },
    )

    /** The items that are not there. Whether one without a picture is, nobody knows. */
    fun lacks(cost: GrowthCost) = cost.items.filter { (key, need) -> key.isEmpty() || need > (items[key] ?: 0) }.keys

    /** What is still to be got for it */
    fun missing(cost: GrowthCost) = GrowthCost(
        maxOf(cost.qp - qp, 0).toInt(),
        lacks(cost).associateWith { cost.items.getValue(it) - (items[it] ?: 0) },
    )

    fun has(cost: GrowthCost?) = cost != null && LORE !in cost.items && cost.qp <= qp && lacks(cost).isEmpty()
}

/** The last level of a skill takes it. It is never used, so nobody gets there by itself. */
internal const val LORE = "lore"
internal const val ASCENSIONS = 4
internal const val MAX_SKILL = 10

/** How many levels each ascension adds */
internal const val ASCENSION_LEVELS = 10

/** Of a servant that can get to [maxLevel] now, and to [natural] without grails */
internal fun ascensionsDone(natural: Int, maxLevel: Int) =
    (ASCENSIONS - Math.floorDiv(natural - maxLevel, ASCENSION_LEVELS)).coerceIn(0, ASCENSIONS)

/** The highest level of this servant without grails. `null` if the simulator doesn't know it */
internal fun DeckBook.naturalLevelOf(servant: Int) =
    servant(servant, DeckGrowth(level = 1))?.let { naturalLevel(it.rarity) }

/** The skills, from 1, that a level can be added to without Crystallized Lore */
internal fun openSkills(skills: List<Int>, locked: List<Int>) =
    (1..skills.size).filter { skills[it - 1] < MAX_SKILL - 1 && it !in locked }

/**
 * Whose training grounds have something that is missing for these, the most urgent first. They give gems, pieces and
 * monuments. Everything else comes from the story and its free quests.
 */
internal fun farmClasses(costs: List<GrowthCost>, stock: Stock, classes: List<String>) = costs
    .flatMap { cost -> cost.items.keys.filter { it in stock.lacks(cost) } }
    .filter { it.substringBeforeLast('_') in FROM_TRAINING }
    .map { it.substringAfterLast('_') }
    .filter { it in classes }
    .distinct()

private val FROM_TRAINING = setOf("skill_blue", "skill_red", "skill_gold", "piece", "monument")

/** After the best card of [servant] was raised to [level] with embers, which left [qp] */
internal fun Account.withLevelRaised(servant: Int, level: Int, qp: Long) = copy(
    qp = qp,
    raised = raised + servant,
    servants = servants.map { if (it.number == servant) it.copy(level = maxOf(it.level, level)) else it },
)

/** After [skill] of the best card of [servant] was raised by a level */
internal fun Account.withSkillRaised(servant: Int, skill: Int, cost: GrowthCost) = paid(cost).copy(
    raised = raised + servant,
    servants = servants.map { owned ->
        if (owned.number != servant) {
            owned
        } else {
            owned.copy(skills = owned.skills.mapIndexed { i, level -> if (i == skill - 1) level + 1 else level })
        }
    },
)

/** After the best card of [servant] was ascended. The first ascension opens the second skill, and the third one the last. */
internal fun Account.withAscension(servant: Int, natural: Int, cost: GrowthCost) = paid(cost).copy(
    raised = raised + servant,
    servants = servants.map { owned ->
        if (owned.number != servant) {
            owned
        } else {
            val cap = owned.maxLevel + ASCENSION_LEVELS
            val done = ascensionsDone(natural, cap)
            owned.copy(maxLevel = cap, lockedSkills = owned.lockedSkills.filter { done < (OPENED_BY[it] ?: 0) })
        }
    },
)

/** With the levels that this servant can still get. Whoever has none left is taken as ascended once. @param natural without grails */
internal fun Account.withLevelsLeft(servant: Int, natural: Int) = copy(
    servants = servants.map {
        if (it.number != servant) return@map it
        val cap = if (it.level < it.maxLevel) it.maxLevel else it.maxLevel + ASCENSION_LEVELS

        it.copy(level = maxOf(it.level, minOf(cap, natural)))
    },
)

private val OPENED_BY = mapOf(2 to 1, 3 to 3)

private fun Account.paid(cost: GrowthCost): Account {
    val left = cost.items.toMutableMap()

    return copy(
        qp = qp?.minus(cost.qp),
        items = items.mapNotNull { item ->
            val used = minOf(left[item.key] ?: 0, item.count)
            left[item.key] = (left[item.key] ?: 0) - used

            OwnedItem(item.key, item.count - used).takeIf { it.count > 0 || used == 0 }
        },
    )
}
