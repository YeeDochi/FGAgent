package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.ScreenChange
import io.github.fate_grand_automata.scripts.hud.BuffIcon
import io.github.fate_grand_automata.scripts.hud.SeenBuff
import io.github.fate_grand_automata.scripts.models.CommandCard

/** The expected screen did not come back. Going on would mean tapping blindly. */
class ScreenLostException(message: String) : Exception(message)

/** The game starts no quest with a party that has less than two own servants in front. @param number `null` = the one that it shows */
class PartyTooSmallException(val number: Int?) :
    Exception("Party ${number ?: "of the game"} has less than two servants in front")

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

    /** Kinds of buffs that have an icon */
    val visibleBuffs: Set<BuffKind>

    /** The icons of the buffs that the last [look] has shown. `null` if they can't be read on this server. */
    fun buffIcons(): Map<BuffOwner, List<BuffIcon>>?

    /**
     * Opens the window that lists the buffs of [owner], which takes a few seconds. `null` if it can't be read.
     *
     * @param icons what [buffIcons] has for them. The list doesn't have to be moved any more once all of these were seen.
     */
    fun readBuffs(owner: BuffOwner, icons: List<BuffIcon>): List<SeenBuff>?

    /** Who stands in each slot. Opens the details of servants who weren't seen before, to know their cards. */
    fun members(): List<Int?>

    /** What their details have said, by member. Only of those who were in front, and whose ATK could be read. */
    fun atk(): Map<Int, Int>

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

    /** @return `false` if the game didn't let us, and then none was used */
    fun useCommandSpell(spell: AiAction.Spell, target: Int): Boolean

    fun pickTarget(slot: Int)

    /** What the skill that was just used has done to the numbers on the screen. Only for a game that can't show it. */
    fun expect(change: ScreenChange) = Unit
}
