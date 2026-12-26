package io.github.fate_grand_automata.scripts.fgagent.decks

import kotlin.math.floor
import kotlin.math.max
import kotlin.math.round

/** Damage as in `simulator/formulas.py` of FGAgent, but only for the second card of a turn and without luck. */
class DeckRules(
    private val attack: Map<String, Double>,
    private val affinity: Map<String, Map<String, Double>>,
    private val attributes: Map<String, Map<String, Double>>,
) {
    fun advantage(attacker: Fighter, defender: Fighter) = affinity[attacker.className]?.get(defender.className) ?: 1.0

    private fun common(atk: Double, attacker: Fighter, defender: Fighter, atkUp: Double) =
        atk * ATTACK_RATE * (attack[attacker.className] ?: 1.0) * advantage(attacker, defender) *
            (attributes[attacker.attribute]?.get(defender.attribute) ?: 1.0) * max(1 + atkUp, 0.0)

    fun cardDamage(atk: Double, card: String, attacker: Fighter, defender: Fighter, atkUp: Double = 0.0) =
        common(atk, attacker, defender, atkUp) * SECOND_CARD_DAMAGE.getValue(card)

    /** @param special what it is multiplied with against some enemies */
    fun phantasmDamage(
        atk: Double,
        np: DeckPhantasm,
        attacker: Fighter,
        defender: Fighter,
        special: Double,
        cardUp: Double = 0.0,
        atkUp: Double = 0.0,
        npUp: Double = 0.0,
    ) = common(atk, attacker, defender, atkUp) * np.mult * special * FIRST_CARD_DAMAGE.getValue(np.card) *
        max(1 + cardUp, 0.0) * max(1 + npUp, 0.001)

    /** NP that the second card gives */
    fun refund(servant: DeckServant, card: String) =
        floor2(servant.npGain(card) * SECOND_CARD_NP.getValue(card)) * servant.hits.getValue(card)

    private companion object {
        const val ATTACK_RATE = 0.23
        val FIRST_CARD_DAMAGE = mapOf(BUSTER to 1.5, ARTS to 1.0, QUICK to .8, EXTRA to 1.0)
        val SECOND_CARD_DAMAGE = mapOf(BUSTER to 1.8, ARTS to 1.2, QUICK to .96, EXTRA to 1.0)
        val SECOND_CARD_NP = mapOf(BUSTER to 0.0, ARTS to 4.5, QUICK to 1.5, EXTRA to 1.0)

        /** Down to 0.01. The inner rounding takes care of 3.4399999. */
        fun floor2(x: Double) = floor(round(x * 100 * 1e6) / 1e6) / 100
    }
}

internal const val BUSTER = "BUSTER"
internal const val ARTS = "ARTS"
internal const val QUICK = "QUICK"
internal const val EXTRA = "EXTRA"
internal val COLORS = listOf(BUSTER, ARTS, QUICK)
