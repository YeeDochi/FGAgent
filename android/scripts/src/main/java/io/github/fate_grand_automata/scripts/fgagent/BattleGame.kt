package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.models.CommandCard

/** The expected screen did not come back. Going on would mean tapping blindly. */
class ScreenLostException(message: String) : Exception(message)

/**
 * What [TurnPlayer] can see and do in a battle. [LiveBattleGame] is the real one.
 *
 * All positions are 0-based. A "slot" is a place on the screen, a "member" is a position in [BattlePlan.members].
 *
 * Every function that taps returns once the battle can be read again, or throws a [ScreenLostException].
 */
interface BattleGame {
    /** Takes a new screenshot of the battle screen. */
    fun look(): BattleView

    /** Who stands in each slot. Opens the details of servants who weren't seen before, to know their cards. */
    fun members(): List<Int?>

    /** Whether the wave counter looks like it did in the last turn. Call it once per turn. */
    fun isSameWave(): Boolean

    /** The hand from the cards over the Attack button. `null` if not all of them can be told. */
    fun smallHand(): SeenHand?

    fun openCards(): SeenHand

    /** NPs that the card screen offers. Only while it is open. */
    fun readyNps(): Set<CommandCard.NP>

    fun closeCards()

    /** Picks [cards] on the card screen. The third one starts the attack. */
    fun attack(cards: List<CommandCard>)

    /**
     * @param target slot of the ally, if the skill asks for one
     * @return `false` if the game didn't let us
     */
    fun useSkill(slot: Int, skill: Int, target: Int?, choice: SkillChoice?): Boolean

    /** @return `false` if the game didn't let us */
    fun useMasterSkill(skill: Int, target: Int?): Boolean

    /** @return `false` if [slot] still shows the same servant afterwards */
    fun changeOrder(slot: Int, back: Int): Boolean

    fun pickTarget(slot: Int)
}
