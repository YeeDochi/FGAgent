package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEffect
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.decks.matches
import kotlin.math.max
import kotlin.math.min

/** How much a party may cost, and what a servant costs with a Craft Essence */
class DeckLimit(val limit: Int, private val cost: (DeckServant, DeckCeKey?) -> Int) {
    /** The support takes the place of the last one, and costs nothing. */
    fun fits(members: List<DeckServant>, ces: List<DeckCeKey?>) =
        members.zip(ces).take(DECK_SIZE - 1).sumOf { (servant, ce) -> cost(servant, ce) } <= limit

    internal fun of(servant: DeckServant) = cost(servant, null)
}

/**
 * Rules of thumb for good parties, from `deck_builder.py` in FGAgent.
 *
 * @param roster everybody once
 * @param craftEssences one entry for each copy
 * @param limit `null` = parties can cost anything
 */
class DeckBuilder(
    private val book: DeckBook,
    private val quest: DeckQuest,
    private val roster: List<DeckServant>,
    private val craftEssences: List<DeckCeKey>,
    private val limit: DeckLimit? = null,
) {
    private val rules = book.rules

    /**
     * Which part of the first bars of a wave one Noble Phantasm and a few cards take away on average. It counts less for those
     * that the enemies are good against, and for a Noble Phantasm without damage.
     */
    fun attackScore(s: DeckServant): Double {
        val cardUp = s.ownTotal("${s.np.card}_UP")
        val atkUp = s.ownTotal("ATK_UP")
        val npUp = s.ownTotal("NP_DMG_UP")
        val ready = .55 + .45 * min(s.ownTotal("NP_CHARGE") / 100, 1.0)
        val scale = if (s.np.deals) 1.0 else .35

        return quest.waves.sumOf { wave ->
            val hp = max(wave.sumOf { it.hp }, 1).toDouble()
            // Damage does not carry over to the next enemy or bar
            val np = wave.map { enemy ->
                val special = if (enemy.matches(s.np.traits)) s.np.special else 1.0
                min(
                    rules.phantasmDamage(s.atk.toDouble(), s.np, s, enemy, special, cardUp, atkUp, npUp),
                    enemy.hp.toDouble(),
                )
            }
            val cards = wave.map { enemy ->
                s.deck.sumOf { rules.cardDamage(s.atk.toDouble(), it, s, enemy, atkUp / 2) }
            }
            val threat = wave.map { rules.advantage(it, s) }.average()

            val damage = ready * (if (s.np.aoe) np.sum() else np.max()) / hp + .5 * min(cards.max() / hp, 1.0)
            scale * damage / (.65 + .35 * threat)
        } / quest.waves.size
    }

    /** What the servant does for the others */
    fun supportScore(s: DeckServant) =
        s.skills.sumOf { worthForOthers(it.effects) } + .5 * worthForOthers(s.np.before + s.np.after)

    private fun worthForOthers(effects: List<DeckEffect>) = effects.sumOf {
        ((SUPPORT_VALUE[it.type] ?: 0.0) * it.value + (SUPPORT_FLAT[it.type] ?: 0.0)) *
            (SUPPORT_REACH[it.target] ?: 0.0) *
            min(it.chance, 1.0)
    }

    /** What the skills of the servant add to the Noble Phantasms of this [card] of the others */
    private fun colorScore(s: DeckServant, card: String) = s.skills.sumOf { skill ->
        skill.effects.filter { it.type == "${card}_UP" }
            .sumOf { it.value * (SUPPORT_REACH[it.target] ?: 0.0) * min(it.chance, 1.0) }
    }

    private fun DeckServant.ownTotal(type: String) = skills.sumOf { skill ->
        skill.effects.filter { it.type == type && it.target in OWN }.sumOf { it.value * min(it.chance, 1.0) }
    }

    /** @param burst prefers damage to a filled gauge */
    private fun fit(s: DeckServant, key: DeckCeKey, isFighter: Boolean, burst: Boolean): Double {
        val ce = book.craftEssence(key) ?: return 0.0
        val start = ce.np(s.number)
        fun total(type: String) = ce.effects(s.number)
            .filter { it.type == type && (it.needsField.isEmpty() || it.needsField.any(quest.field::contains)) }
            .sumOf { it.value }

        if (!isFighter) {
            return start / 200 + ce.hp / 3000.0 + total("NP_REGEN") / 10 + total("STAR_REGEN") / 20 -
                total("HP_DRAIN") / 500
        }
        val missing = max(100 - s.ownTotal("NP_CHARGE"), 0.0)
        val gauge = min(start, missing) + .3 * (start - missing).coerceIn(0.0, 100.0)
        val strength = total("NP_DMG_UP") + total("ATK_UP") + total("BUSTER_UP")

        return gauge / 100 * (if (burst) .3 else 3.0) + 1.5 * strength + ce.atk / 4000.0 + total("NP_REGEN") / 50
    }

    /** The best one for each servant. The [fighters] choose first, in their order. */
    private fun equip(members: List<Int>, fighters: List<Int>, burst: Boolean): List<DeckCeKey?> {
        val left = craftEssences.toMutableList()
        val given = HashMap<Int, DeckCeKey>()
        for (i in fighters.filter { it in members } + members.filter { it !in fighters }) {
            val best = left.maxByOrNull { fit(roster[i], it, i in fighters, burst) } ?: break
            left.remove(best)
            given[i] = best
        }

        return members.map(given::get)
    }

    /** Good parties of different kinds. There can be less than six in them if the account doesn't have more. */
    fun parties() = partyIndices().fitting(FRONT_SIZE)

    /**
     * The same for a battle with a support in the front line. They only have the own servants: two for the front line, then the
     * reserve.
     */
    fun partiesForSupport() = supportedIndices().fitting(FRONT_SIZE - 1)

    private fun List<Pair<List<Int>, List<DeckCeKey?>>>.fitting(front: Int): List<Deck> {
        val fitting = if (limit ==
            null
        ) {
            this
        } else {
            mapNotNull { (members, ces) -> affordable(members, ces, limit, front) }.distinct()
        }

        return fitting.map { (members, ces) -> Deck(members.map(roster::get), ces) }
    }

    /**
     * The party with as few changes as it takes to fit the cost: from the last place on, first cheap servants and no Craft
     * Essences in the reserve, then the same in the front line. `null` if even that costs too much.
     */
    private fun affordable(
        members: List<Int>,
        ces: List<DeckCeKey?>,
        limit: DeckLimit,
        front: Int,
    ): Pair<List<Int>, List<DeckCeKey?>>? {
        val who = members.toMutableList()
        val worn = ces.toMutableList()
        fun fits() = limit.fits(who.map(roster::get), worn)

        for (places in listOf(front until who.size, 0 until minOf(front, who.size))) {
            for (place in places.reversed()) {
                if (fits()) return who to worn
                worn[place] = null
            }
            for (place in places.reversed()) {
                if (fits()) return who to worn
                val others = who.filterIndexed { i, _ -> i != place }
                who[place] = roster.indices.filter { it !in others }.minBy { limit.of(roster[it]) }
            }
        }

        // Now they are the cheapest ones. The last place costs nothing, so the dearest of them goes there.
        if (who.size == DECK_SIZE) {
            val dearest = who.indices.maxBy { limit.of(roster[who[it]]) }
            who[dearest] = who.last().also { who[who.lastIndex] = who[dearest] }
        }

        return (who to worn).takeIf { fits() }
    }

    /** @param fighters who of the [members] deals the damage */
    private class Plan(val members: List<Int>, val fighters: List<Int>)

    internal fun partyIndices() = plans().equipped()

    /** Everybody of the front line gives way to the support once, and goes to the end if a small account leaves room there. */
    internal fun supportedIndices() = plans().flatMap { plan ->
        plan.members.take(FRONT_SIZE).map { Plan((plan.members - it + it).take(DECK_SIZE - 1), plan.fighters) }
    }.equipped()

    private fun List<Plan>.equipped(): List<Pair<List<Int>, List<DeckCeKey?>>> =
        listOf(false, true).flatMap { burst -> map { it.members to equip(it.members, it.fighters, burst) } }.distinct()

    /** Those that usually work */
    private fun plans(): List<Plan> {
        val attack = roster.map(::attackScore)
        val support = roster.map(::supportScore)
        val fighters = roster.indices.sortedByDescending { attack[it] }
        val helpers = roster.indices.sortedByDescending { support[it] }
        val (aoe, single) = fighters.partition { roster[it].np.aoe }

        /** With the best helpers for the first of them. Buffs for the colour of its Noble Phantasm count more. */
        fun helped(carries: List<Int>): Pair<List<Int>, List<Int>> {
            val card = roster[carries.firstOrNull() ?: return carries to helpers].np.card
            val scores = roster.mapIndexed { i, servant -> support[i] + COLOR_VALUE * colorScore(servant, card) }

            return carries to roster.indices.sortedByDescending { scores[it] }
        }

        // Who has to be in it, the most important first, and who fills up the front line
        val plans = listOf(
            helped(fighters.take(1)),
            helped(fighters.take(2)),
            fighters.take(3) to helpers,
            helped(fighters.drop(1).take(1)),
            helped(aoe.take(1) + single.take(1)),
            fighters.take(3) to fighters,
        )
        return plans.map { (carries, others) ->
            val members = LinkedHashSet<Int>()
            fun add(from: List<Int>, limit: Int) = from.forEach { if (members.size < limit) members += it }
            add(carries, FRONT_SIZE)
            add(others, FRONT_SIZE)
            // The reserve replaces those who fall, and has one more helper for Order Change
            add(fighters, DECK_SIZE - 1)
            add(others, DECK_SIZE)
            val all = members.toList()

            Plan(
                all,
                fighters =
                carries + all.drop(FRONT_SIZE).take(DECK_SIZE - 1 - FRONT_SIZE).filter { it !in carries },
            )
        }
    }

    private companion object {
        val OWN = setOf("SELF", "ONE_ALLY", "ALL_ALLIES")
        val SUPPORT_REACH = mapOf(
            "ONE_ALLY" to 1.0,
            "OTHER_ALLIES" to 1.3,
            "NOT_ONE_ALLY" to 1.0,
            "ALL_ALLIES" to 1.5,
            "ONE_ENEMY" to .8,
            "ALL_ENEMIES" to 1.0,
        )

        /** Of an effect for others, per point of its value */
        val SUPPORT_VALUE = mapOf(
            "NP_CHARGE" to 1 / 25.0,
            "NP_REGEN" to 1 / 25.0,
            "ATK_UP" to 3.0,
            "BUSTER_UP" to 2.5,
            "ARTS_UP" to 2.5,
            "QUICK_UP" to 2.5,
            "NP_DMG_UP" to 2.5,
            "POWER_UP" to 1.5,
            "CRIT_DMG_UP" to 1.0,
            "NP_GAIN_UP" to 1.5,
            "DEF_UP" to 1.5,
            "COOLDOWN_DOWN" to .7,
            "HEAL" to 1 / 8000.0,
            "DEF_DOWN" to 3.0,
            "ATK_DOWN" to 1.5,
            "CHARGE_DOWN" to .5,
        )

        /** The same for buffs of the colour that the damage dealer needs, on top of that */
        const val COLOR_VALUE = 4.0

        /** Or for those that are simply there */
        val SUPPORT_FLAT = mapOf(
            "INVULN" to .8,
            "EVADE" to .8,
            "SPECIAL_INVULN" to .8,
            "GUTS" to .5,
            "STUN" to .5,
            "CHARM" to .5,
        )
    }
}
