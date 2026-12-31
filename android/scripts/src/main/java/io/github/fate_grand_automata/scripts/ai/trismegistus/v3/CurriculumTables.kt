package io.github.fate_grand_automata.scripts.ai.trismegistus.v3

import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.growth.ASCENSIONS
import io.github.fate_grand_automata.scripts.fgagent.growth.ASCENSION_LEVELS
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * What Trismegistus v3 has learned with and the app has nowhere else. `python scripts/export_v3_tables.py` in FGAgent makes the
 * file and says what is in it.
 */
@Serializable
class CurriculumTables private constructor(
    private val battles: Map<String, BattleChange>,
    private val skip: Set<String>,
    private val noLevel: Int,
    private val classes: Map<String, Int>,
    private val relation: Map<Int, Map<Int, Double>>,
    private val servants: Map<Int, List<Int>>,
    private val levels: List<Int>,
    private val caps: Map<Int, List<Int>>,
    private val exp: List<Int>,
    private val embers: List<Int>,
) {
    /** What is not as in `decks/story.json` */
    @Serializable
    private class BattleChange(
        val friend: Boolean = true,
        val places: Int = CurriculumBattle.PARTY,
        val waves: List<Int>? = null,
        val classes: Map<String, Int> = emptyMap(),
    )

    /** Whether such a battle was ever shown to the net */
    fun knows(battle: DeckQuest) = battle.key !in skip

    /** @param level the recommended one, `null` if the game does not say it */
    fun battle(quest: DeckQuest, level: Int?): CurriculumBattle {
        val change = battles[quest.key] ?: BattleChange()
        val sizes = change.waves ?: quest.waves.map { it.size }
        val enemies = quest.enemies.zip(sizes.flatMap { size -> List(size) { size } }) { enemy, size ->
            CurriculumBattle.Enemy(change.classes[enemy.className] ?: classes[enemy.className], enemy.totalHp, size)
        }

        return CurriculumBattle(
            level = level ?: noLevel,
            friend = change.friend,
            places = change.places,
            boss = quest.enemies.any { it.bars.isNotEmpty() },
            waves = sizes.size,
            enemies = enemies,
        )
    }

    /** @return `null` if nothing is known about this servant */
    fun servant(owned: OwnedServant): CurriculumServant? {
        val row = servants[owned.number] ?: return null
        val rarity = row[RARITY]
        val natural = levels[rarity]
        val caps = caps[owned.number] ?: List(ASCENSIONS + 1) { natural - ASCENSION_LEVELS * (ASCENSIONS - it) }
        val ascensions = caps.indexOfLast { it <= owned.maxLevel }.coerceAtLeast(0)
        val hits = row.drop(HITS)

        return CurriculumServant(
            owned = owned.withoutUnread(),
            rarity = rarity,
            ascensions = ascensions,
            cap = caps[ascensions],
            natural = natural,
            attackBase = row[ATTACK_BASE],
            attackMax = row[ATTACK_MAX],
            hits = hits.getOrElse(ascensions) { hits.first() },
            relation = relation[row[CLASS]].orEmpty(),
        )
    }

    /** Whatever was never read is 0 here, and can't be raised. */
    private fun OwnedServant.withoutUnread() = copy(
        np = if (AccountValue.NpLevels in unread) 0 else np,
        skills = if (AccountValue.Skills in unread) skills.map { 0 } else skills,
        lockedSkills = if (AccountValue.Skills in unread) skills.indices.map { it + 1 } else lockedSkills,
    )

    /** From the beginning of a level to that of another one. Nobody knows how much of it is there already. */
    fun experience(from: Int, to: Int) = if (from < to) exp[to - 1] - exp[from - 1] else 0

    /** How many embers of four stars these are worth. @param cards by names that begin with their stars */
    fun embers(cards: Map<String, Int>): Int {
        val all = cards.entries.sumOf { (name, count) ->
            embers[name.substringBefore('*').toInt() - 1].toLong() * count
        }

        return (all / embers[FOUR_STARS - 1]).toInt()
    }

    /** The same for what is missing, rounded up */
    fun embersFor(experience: Int) = embers[FOUR_STARS - 1].let { (experience + it - 1) / it }

    companion object {
        private const val CLASS = 0
        private const val RARITY = 1
        private const val ATTACK_BASE = 2
        private const val ATTACK_MAX = 3
        private const val HITS = 4
        private const val FOUR_STARS = 4

        /** @throws IllegalArgumentException if it is something else */
        fun parse(text: String) = Json.decodeFromString<CurriculumTables>(text)
    }
}

/**
 * A battle as the net knows it
 *
 * @param places in the party, with the friend
 */
class CurriculumBattle(
    val level: Int,
    val friend: Boolean,
    val places: Int,
    val boss: Boolean,
    val waves: Int,
    val enemies: List<Enemy>,
) {
    /** @param classId `null` if it is unknown. @param count how many there are in its wave */
    class Enemy(val classId: Int?, val hp: Int, val count: Int)

    val hp = enemies.sumOf { it.hp }.coerceAtLeast(1)

    companion object {
        const val PARTY = 6
    }
}

/**
 * @param cap the highest level now, and [natural] = after all ascensions. Both without grails
 * @param hits whom the Noble Phantasm does damage to: 0 = nobody, 1 = one, 2 = all
 * @param relation class of an enemy -> what the damage is multiplied with
 */
class CurriculumServant(
    val owned: OwnedServant,
    val rarity: Int,
    val ascensions: Int,
    val cap: Int,
    val natural: Int,
    private val attackBase: Int,
    private val attackMax: Int,
    private val hits: Int,
    private val relation: Map<Int, Double>,
) {
    /** Roughly how much damage it does in a battle: `strengths` of `chaldeas_curriculum.py` in FGAgent */
    fun strength(battle: CurriculumBattle, level: Int): Float {
        val attack = attackBase + (attackMax - attackBase) * level / natural.toDouble() + (owned.details?.fouAtk ?: 0)
        val against = battle.enemies.sumOf { enemy ->
            val phantasm = when (hits) {
                2 -> 0.5 * minOf(enemy.count, 3)
                1 -> 0.8
                else -> 0.0
            }

            (relation[enemy.classId] ?: 1.0) * enemy.hp * (1 + phantasm * (1 + owned.np / 10.0))
        } / battle.hp

        return (attack * (1 + owned.skills.sum() / 60.0) * (if (against > 0) against else 1.0)).toFloat()
    }
}
