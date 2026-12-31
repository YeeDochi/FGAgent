package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.ai.AppendSkills
import io.github.fate_grand_automata.scripts.fgagent.decks.ARTS
import io.github.fate_grand_automata.scripts.fgagent.decks.BUSTER
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEffect
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEnemy
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.decks.QUICK
import io.github.fate_grand_automata.scripts.fgagent.decks.matches
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.min

const val DECK_SIZE = 6
const val FRONT_SIZE = 3

/** Servants in the order of the formation, the front line first, and what they wear. */
class Deck(val members: List<DeckServant>, val ces: List<DeckCeKey?>) {
    init {
        require(members.size in 1..DECK_SIZE && ces.size == members.size) {
            "${members.size} servants and ${ces.size} Craft Essences"
        }
    }
}

/**
 * Turns a party into the numbers that the party model takes. This is `DeckEncoder` of `deck_net.py` in FGAgent, and has to
 * give the same: the model has only learned from those. The order of the numbers is part of it.
 */
class DeckEncoder(private val book: DeckBook, private val quest: DeckQuest) {
    private val rules = book.rules
    private val enemies = quest.enemies

    /** Of the HP of the whole battle */
    private val hpShare = enemies.map {
        it.totalHp.toDouble()
    }.let { all -> all.map { it / all.sum() }.toDoubleArray() }

    /** Damage does not carry over to the next bar. */
    private val barHp = enemies.map { it.totalHp.toDouble() / (1 + it.bars.size) }

    /** Which enemies each wave has */
    private val waves = quest.waves.runningFold(0) { sum, wave -> sum + wave.size }.zipWithNext { from, to ->
        from until
            to
    }
    private val waveHp = quest.waves.map { wave -> wave.sumOf { it.totalHp }.toDouble() }
    private val boss = hpShare.indices.maxBy { hpShare[it] }

    /** Damage that the party takes per turn without class advantage: three actions, and Noble Phantasms as their turn comes */
    private val incoming = ATTACK_RATE * quest.waves.map { wave ->
        min(wave.sumOf { it.actions }, 3) * wave.map { it.atk }.average() +
            wave.filter { it.charge > 0 }.sumOf {
                it.atk * it.npMult * (if (it.npAoe) FRONT_SIZE else 1) /
                    (it.charge + 1)
            }
    }.average()

    private val questNumbers = questNumbers()
    private val servants = HashMap<DeckServant, ServantWorth>()
    private val craftEssences = HashMap<Pair<DeckCeKey, Boolean>, CeWorth>()
    private val nobody = ServantWorth(DoubleArray(STATS), Sums(), DoubleArray(enemies.size), DoubleArray(enemies.size))
    private val nothing = CeWorth(0.0, 0.0, 0.0, DoubleArray(KINDS.size), DoubleArray(KINDS.size))

    private fun questNumbers() = buildList {
        fun share(value: (DeckEnemy) -> Double) = enemies.indices.sumOf { hpShare[it] * value(enemies[it]) }
        val all = waveHp.sum()

        add(waves.size / 3.0)
        add(logHp(all))
        add(logHp(enemies.maxOf { it.totalHp }.toDouble()))
        add(enemies.sumOf { it.bars.size } / 3.0)
        book.classes.forEach { name -> add(share { if (it.className == name) 1.0 else 0.0 }) }
        repeat(3) { w ->
            // Later waves share the numbers of the third
            val found = if (w == 2) (2 until waves.size).toList() else listOf(w).filter { it < waves.size }
            add(if (found.isEmpty()) 0.0 else found.map { quest.waves[it].size }.average() / 3)
            add(if (found.isEmpty()) 0.0 else logHp(found.map { waveHp[it] }.average()))
        }
        add(waveHp.filterIndexed { w, _ -> quest.waves[w].size > 1 }.sum() / all)
        book.fieldTraits.forEach { add(if (it in quest.field) 1.0 else 0.0) }
        add(share { it.atk.toDouble() } / STAT)
        add(share { it.defence })
        add(share { if (it.charge > 0) it.npMult * (if (it.npAoe) 3 else 1) / it.charge else 0.0 } / 5)
        add(share { it.actions.toDouble() } / 3)
        add(share { it.crit })
    }

    /** What the effects of a servant do for itself, for the others and altogether: once, and on average in every turn */
    private class Sums {
        val own = DoubleArray(KINDS.size)
        val given = DoubleArray(KINDS.size)
        val total = DoubleArray(KINDS.size)
        val ownRate = DoubleArray(KINDS.size)
        val givenRate = DoubleArray(KINDS.size)
    }

    private class ServantWorth(
        val stats: DoubleArray,
        val sums: Sums,
        val damage: DoubleArray,
        val counters: DoubleArray,
    )

    private class CeWorth(
        val np: Double,
        val atk: Double,
        val hp: Double,
        val own: DoubleArray,
        val ownRate: DoubleArray,
    )

    private fun share(traits: List<String>, all: Boolean) = enemies.indices.sumOf {
        if (enemies[it].matches(traits, all)) hpShare[it] else 0.0
    }

    /** How much of an effect counts on average */
    private fun chance(e: DeckEffect, owner: DeckServant?): Double {
        if (listOf(e.needsField, e.whileField).any { wanted ->
                wanted.isNotEmpty() && wanted.none { it in quest.field }
            }
        ) {
            return 0.0
        }
        var chance = min(e.chance, 1.0) * e.useRate * e.share
        if (e.versus.isNotEmpty()) chance *= share(e.versus, e.versusAll)
        if (e.needs.isNotEmpty()) {
            chance *= when {
                e.target in FOES -> share(e.needs, all = false)
                e.target == SELF && owner != null -> if (owner.matches(e.needs)) 1.0 else 0.0
                else -> UNSURE
            }
        }
        return chance
    }

    /** @param factor of a single use, and of the average per turn. NP that comes after a Noble Phantasm helps with the next one. */
    private fun Sums.add(
        effects: List<DeckEffect>,
        owner: DeckServant? = null,
        cooldown: Int = FIGHT,
        factor: Double = 1.0,
        isAfterNp: Boolean = false,
    ) {
        for (e in effects) {
            val (name, scale) = EFFECT_KINDS[e.type] ?: continue
            // To lower the own defence is a price and not a help
            if (e.other || (e.target in FOES) != (name in HURTS_FOES)) continue
            val kind = KIND.getValue(name)
            val value = (if (name in ON_OFF) 1.0 else e.value * scale) * chance(e, owner) * factor
            val once = value * if (e.type in EVERY_TURN) (if (e.turns > 0 && e.turns < LONG) e.turns else LONG) else 1.0
            val rate = value * if (e.turns < 0) 1.0 else min(max(e.turns, 1.0) / max(cooldown, 1), 1.0)
            val onceKind = if (isAfterNp && kind == CHARGE) REGEN else kind

            if (e.target in OWN) {
                own[onceKind] += once
                ownRate[kind] += rate
            }
            if (e.target in GIVEN) {
                given[onceKind] += once
                givenRate[kind] += rate
            }
            total[onceKind] += once
        }
    }

    private fun worth(s: DeckServant?): ServantWorth = if (s == null) {
        nobody
    } else {
        servants.getOrPut(s) {
            val sums = Sums()
            s.skills.forEach { sums.add(it.effects, s, it.cooldown) }
            sums.add(s.passives, s)
            sums.add(s.np.before + s.np.after, s, LONG.toInt(), NP_EFFECT_WORTH, isAfterNp = true)
            val damage = DoubleArray(enemies.size) {
                val isSpecial =
                    (if (s.np.own) s else enemies[it]).matches(s.np.traits, s.np.all) && s.np.traits.isNotEmpty()

                rules.phantasmDamage(1.0, s.np, s, enemies[it], if (isSpecial) s.np.special else 1.0)
            }
            val counters = DoubleArray(enemies.size) {
                if (s.np.deals &&
                    rules.advantage(s, enemies[it]) >= COUNTER
                ) {
                    1.0
                } else {
                    0.0
                }
            }

            ServantWorth(stats(s), sums, damage, counters)
        }
    }

    private fun stats(s: DeckServant): DoubleArray {
        fun share(value: (DeckEnemy) -> Double) = enemies.indices.sumOf { hpShare[it] * value(enemies[it]) }

        return doubleArrayOf(
            1.0,
            share { rules.advantage(s, it) },
            rules.advantage(s, enemies[boss]),
            share { rules.advantage(it, s) },
            s.atk.toDouble(),
            s.hp.toDouble(),
            if (s.np.card == BUSTER) 1.0 else 0.0,
            if (s.np.card == ARTS) 1.0 else 0.0,
            if (s.np.card == QUICK) 1.0 else 0.0,
            if (s.np.deals && s.np.aoe) 1.0 else 0.0,
            if (s.np.deals && !s.np.aoe) 1.0 else 0.0,
            if (s.np.deals) 0.0 else 1.0,
            s.np.mult / 10,
            AppendSkills.startNp(s.growth.append2),
            AppendSkills.reloads(s.growth.append5) / 3.0,
            share { enemy -> s.deck.map { rules.cardDamage(1.0, it, s, enemy) }.average() },
            s.deck.map { rules.refund(s, it) }.average() / 100,
            s.deck.count { it == BUSTER } / s.deck.size.toDouble(),
            s.deck.count { it == ARTS } / s.deck.size.toDouble(),
            s.deck.count { it == QUICK } / s.deck.size.toDouble(),
            if (s.skills.isEmpty()) 1.0 else s.skills.map { it.cooldown }.average() / 10,
        )
    }

    private fun worth(ce: DeckCeKey?, wearer: DeckServant?): CeWorth = if (ce == null || wearer == null) {
        nothing
    } else {
        val it = requireNotNull(book.craftEssence(ce)) { "Nothing is known about $ce" }
        craftEssences.getOrPut(ce to it.worksFor(wearer.number)) {
            val sums = Sums().apply { add(it.effects(wearer.number)) }

            CeWorth(it.np(wearer.number), it.atk.toDouble(), it.hp.toDouble(), sums.own, sums.ownRate)
        }
    }

    /** One place in the party */
    private inner class Slot(servant: DeckServant?, wears: DeckCeKey?) {
        val worth = worth(servant)
        val ce = worth(wears, servant)
        val sums = worth.sums
        private val stats = worth.stats
        val present = stats[0]
        val advantage = stats[1]
        val bossAdvantage = stats[2]
        val risk = stats[3]
        val atk = stats[4] + ce.atk * present
        val hp = stats[5] + ce.hp * present
        val color = doubleArrayOf(stats[6], stats[7], stats[8])
        val aoe = stats[9]
        val single = stats[10]
        val support = stats[11]
        val npMult = stats[12]
        val append5 = stats[14]
        val cards = stats[15]
        val refund = stats[16]
        val deckColor = doubleArrayOf(stats[17], stats[18], stats[19])
        val cooldowns = stats[20]
        val deals = aoe + single
        val start = (ce.np + stats[13]) / 100
        val bulk = hp / max(risk, .5)

        // These need to know the others
        var solo = DoubleArray(0)
        var supported = DoubleArray(0)
        var steady = DoubleArray(0)
        var helped = DoubleArray(0)
        var readyWithHelp = 0.0
        var cardDamage = 0.0
        var npRate = 0.0
        var pace = 0.0

        val ready = min(start + sums.own[CHARGE], 1.0)
        val dodging get() = min(steady[EVADE] + steady[INVULN], 1.0)

        /** Of the HP of each wave, what one Noble Phantasm takes away */
        private fun waveShares(buffs: DoubleArray): DoubleArray {
            val power =
                atk * (1 + COLOR_KINDS.indices.sumOf { color[it] * buffs[COLOR_KINDS[it]] }) * (1 + buffs[NP_DMG])

            return DoubleArray(waves.size) { w ->
                val hits = waves[w].map {
                    min(power * worth.damage[it] * max(1 + buffs[ATK] - enemies[it].defence, 0.0), barHp[it])
                }
                (if (aoe > 0) hits.sum() else hits.max()) / waveHp[w]
            }
        }

        /** @param gifts and [giftRates] = what the front line gives, without this servant */
        fun play(gifts: DoubleArray, giftRates: DoubleArray) {
            val alone = sums.own + ce.own
            helped = gifts
            solo = waveShares(alone)
            supported = waveShares(alone + gifts)
            steady = sums.ownRate + ce.ownRate + giftRates
            readyWithHelp = min(start + sums.own[CHARGE] + gifts[CHARGE], 1.0)
            // In the long run each of the front line plays one of the three cards of a turn
            cardDamage =
                atk * cards * (1 + steady[ATK]) *
                (1 + COLOR_KINDS.indices.sumOf { deckColor[it] * steady[COLOR_KINDS[it]] })
            npRate = refund * (1 + steady[NP_GAIN]) + steady[CHARGE] + steady[REGEN]
            pace = cardDamage / waveHp.average() + npRate * supported.average()
        }

        fun numbers() = buildList {
            add(present)
            add(advantage / 2)
            add(bossAdvantage / 2)
            add(risk / 2)
            add(atk / STAT)
            add(hp / STAT)
            color.forEach(::add)
            add(aoe)
            add(single)
            add(support)
            add(npMult)
            add(sums.own[CHARGE])
            add(sums.given[CHARGE])
            KINDS.indices.forEach { if (it != CHARGE) add(sums.total[it]) }
            add(append5)
            add(start)
            add(ce.atk / 2000)
            add(ce.hp / 2000)
            add(ce.own[ATK])
            add(ce.own[NP_DMG])
            add(COLOR_KINDS.indices.sumOf { color[it] * ce.own[COLOR_KINDS[it]] })
            add(ce.own[REGEN])
            add(ce.own[KIND.getValue("stars")])
            add(ce.own[KIND.getValue("drain")])
            add(ready)
            add(readyWithHelp)
            add(solo.average())
            add(supported.average())
            add(supported.last())
            add(cardDamage / 5000)
            add(npRate)
            add(min(pace, 1.0))
            add(bulk / STAT)
            add(deckColor[0])
            add(deckColor[1])
            add(cooldowns)
            add(steady[ATK])
            add(steady[NP_DMG])
            add(dodging)
            add(steady[HEAL])
        }
    }

    /** [SIZE] numbers */
    fun encode(deck: Deck): FloatArray {
        val slots = List(DECK_SIZE) { Slot(deck.members.getOrNull(it), deck.ces.getOrNull(it)) }
        val front = slots.take(FRONT_SIZE)
        val gifts = front.map { it.sums.given }.reduce { a, b -> a + b }
        val giftRates = front.map { it.sums.givenRate }.reduce { a, b -> a + b }
        slots.forEachIndexed { i, slot ->
            if (i <
                FRONT_SIZE
            ) {
                slot.play(gifts - slot.sums.given, giftRates - slot.sums.givenRate)
            } else {
                slot.play(gifts, giftRates)
            }
        }
        val numbers = questNumbers + slots.flatMap { it.numbers() } + teamNumbers(slots, gifts)
        check(numbers.size == SIZE) { "${numbers.size} numbers instead of $SIZE" }

        return FloatArray(SIZE) { numbers[it].toFloat() }
    }

    private fun teamNumbers(slots: List<Slot>, gifts: DoubleArray): List<Double> {
        val front = slots.take(FRONT_SIZE)
        val reserve = slots.drop(FRONT_SIZE)
        val colorsMet = COLOR_KINDS.indices.map { c ->
            front.sumOf { it.color[c] * it.deals * it.helped[COLOR_KINDS[c]] }
        }
        val cleared = waves.indices.map { w -> min(front.sumOf { it.supported[w] * it.readyWithHelp }, 1.5) }
        val turns = waves.size / front.sumOf { it.pace }.coerceIn(.01, 1.0)
        val dodging = front.map { it.dodging }.average()
        // A fifth of the damage always gets through
        val loss = (1 - dodging) * (1 - front.map { it.steady[DEF_UP] }.average().coerceIn(0.0, .8))
        val damage = max(incoming, 1.0)
        val healing = 5000 * front.sumOf { it.steady[HEAL] } / damage
        val endurance = max(slots.sumOf { it.bulk } / damage / max(loss - healing, .2), .1)
        fun covered(who: List<Slot>) = enemies.indices.sumOf { e -> who.maxOf { it.worth.counters[e] } * hpShare[e] }

        return buildList {
            add(gifts[CHARGE])
            add(reserve.sumOf { it.sums.given[CHARGE] })
            add(front.sumOf { it.start })
            add(front.sumOf { if (it.ready >= 1) it.deals else 0.0 } / 3)
            add(front.sumOf { if (it.readyWithHelp >= 1) it.deals else 0.0 } / 3)
            addAll(colorsMet)
            add(colorsMet.sum())
            listOf(front, reserve).forEach { who ->
                add(who.sumOf { it.aoe } / 3)
                add(who.sumOf { it.single } / 3)
                add(who.sumOf { it.support } / 3)
            }
            add(covered(front))
            add(covered(slots))
            add(front.maxOf { it.advantage * it.deals } / 2)
            GIVEN_KINDS.forEach { add(gifts[KIND.getValue(it)]) }
            add(front.sumOf { it.sums.total[EVADE] + it.sums.total[INVULN] + it.sums.total[GUTS] } / 3)
            add(cleared.average())
            add(cleared.first())
            add(cleared.last())
            add(cleared.min())
            add(front.sumOf { it.hp } / STAT / 3)
            add(slots.sumOf { it.hp } / STAT / 6)
            add(slots.sumOf { it.atk } / STAT / 6)
            add(front.map { it.risk }.average() / 2)
            add(loss)
            add(min(healing, 1.0))
            add(front.sumOf { it.cardDamage } / 15_000)
            add(slots.sumOf { it.cardDamage } / 30_000)
            add(front.sumOf { it.bulk } / STAT / 3)
            add(slots.sumOf { it.bulk } / STAT / 6)
            add(log10(turns))
            add(log10(endurance))
            add(log10(endurance / turns))
        }
    }

    companion object {
        const val SIZE = 445

        private const val STATS = 21
        private const val ATTACK_RATE = 0.23

        /** ATK and HP of a strong servant */
        private const val STAT = 15_000.0

        /** Turns that something without a limit is taken to last, and between two Noble Phantasms of a servant */
        private const val LONG = 5.0

        /** Turns of a long battle, in which something that works once counts for a tenth */
        private const val FIGHT = 10

        /** Of an effect that comes with a Noble Phantasm, next to one of a skill that is ready on the first turn */
        private const val NP_EFFECT_WORTH = .5

        /** Of an effect for allies with some trait, because it depends on the party who gets it */
        private const val UNSURE = .5

        /** Class advantage from which a servant is an answer to an enemy */
        private const val COUNTER = 1.5

        /** What effects are added up as */
        private val KINDS = listOf(
            "buster", "arts", "quick", "atk", "np_dmg", "charge", "regen", "cooldown",
            "evade", "invuln", "guts", "heal",
            "def_up", "taunt", "def_down", "control", "stars", "crit", "np_gain", "drain",
        )
        private val KIND = KINDS.withIndex().associate { it.value to it.index }
        private val COLOR_KINDS = intArrayOf(0, 1, 2)
        private val ATK = KIND.getValue("atk")
        private val NP_DMG = KIND.getValue("np_dmg")
        private val CHARGE = KIND.getValue("charge")
        private val REGEN = KIND.getValue("regen")
        private val EVADE = KIND.getValue("evade")
        private val INVULN = KIND.getValue("invuln")
        private val GUTS = KIND.getValue("guts")
        private val HEAL = KIND.getValue("heal")
        private val DEF_UP = KIND.getValue("def_up")
        private val NP_GAIN = KIND.getValue("np_gain")

        /** Effect -> what it is, and the factor that brings its value to about 0..1 */
        private val EFFECT_KINDS = mapOf(
            "BUSTER_UP" to ("buster" to 1.0),
            "ARTS_UP" to ("arts" to 1.0),
            "QUICK_UP" to ("quick" to 1.0),
            "ATK_UP" to ("atk" to 1.0),
            "NP_DMG_UP" to ("np_dmg" to 1.0),
            "POWER_UP" to ("np_dmg" to 1.0),
            "NP_CHARGE" to ("charge" to 1 / 100.0),
            "NP_REGEN" to ("regen" to 1 / 100.0),
            "COOLDOWN_DOWN" to ("cooldown" to 1 / 3.0),
            "EVADE" to ("evade" to 1.0),
            "INVULN" to ("invuln" to 1.0),
            "SPECIAL_INVULN" to ("invuln" to 1.0),
            "GUTS" to ("guts" to 1.0),
            "GUTS_RATE" to ("guts" to 1.0),
            "HEAL" to ("heal" to 1 / 5000.0),
            "HP_REGEN" to ("heal" to 1 / 5000.0),
            "DEF_UP" to ("def_up" to 1.0),
            "DAMAGE_CUT" to ("def_up" to 1 / 2000.0),
            "TAUNT" to ("taunt" to 1.0),
            "DEF_DOWN" to ("def_down" to 1.0),
            "STUN" to ("control" to 1.0),
            "CHARM" to ("control" to 1.0),
            "SKILL_SEAL" to ("control" to 1.0),
            "NP_SEAL" to ("control" to 1.0),
            "CHARGE_DOWN" to ("control" to 1.0),
            "STAR_GAIN" to ("stars" to 1 / 50.0),
            "STAR_REGEN" to ("stars" to 1 / 50.0),
            "CRIT_DMG_UP" to ("crit" to 1.0),
            "NP_GAIN_UP" to ("np_gain" to 1.0),
            "HP_DRAIN" to ("drain" to 1 / 5000.0),
            "HP_LOSS" to ("drain" to 1 / 5000.0),
        )

        /** These count as 1, because their value is something else. */
        private val ON_OFF = setOf("evade", "invuln", "guts", "taunt", "control")
        private val EVERY_TURN = setOf("NP_REGEN", "HP_REGEN", "STAR_REGEN", "HP_DRAIN")
        private val HURTS_FOES = setOf("def_down", "control")
        private val GIVEN_KINDS = listOf("atk", "np_dmg", "cooldown", "heal", "def_up", "def_down", "control", "stars")

        private const val SELF = "SELF"
        private val FOES = setOf("ONE_ENEMY", "ALL_ENEMIES")

        /** Targets that can be the user, and those that help the others */
        private val OWN = setOf(SELF, "ONE_ALLY", "ALL_ALLIES")
        private val GIVEN = setOf("ONE_ALLY", "ALL_ALLIES", "OTHER_ALLIES", "NOT_ONE_ALLY") + FOES

        private fun logHp(hp: Double) = log10(max(hp, 1.0)) / 6

        private operator fun DoubleArray.plus(other: DoubleArray) = DoubleArray(size) { this[it] + other[it] }
        private operator fun DoubleArray.minus(other: DoubleArray) = DoubleArray(size) { this[it] - other[it] }
    }
}
