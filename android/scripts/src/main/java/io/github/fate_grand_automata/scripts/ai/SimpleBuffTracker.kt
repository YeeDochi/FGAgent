package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.SkillBuffEffect.Target
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.fgagent.NobleGauge

/**
 * What the game shows of a buff. How strong it is doesn't show.
 *
 * @param kinds what its icon can stand for, the most frequent first
 * @param turns and [times] as in [Buff]
 * @param isIcon if only the icon was seen, so [turns] and [times] are not known. The buff is there for one turn at least.
 */
data class ShownBuff(val kinds: List<BuffKind>, val turns: Double, val times: Int?, val isIcon: Boolean = false) {
    companion object {
        fun icon(kinds: List<BuffKind>) = ShownBuff(kinds, turns = 1.0, times = null, isIcon = true)
    }
}

/**
 * Remembers the buffs from skills and Noble Phantasms that were used, because the screen does not show how strong they are.
 * The tables know what each of them leaves on whom and for how long ([SkillInfo.appliedBuffs], [NoblePhantasmInfo.buffsBefore],
 * [NoblePhantasmInfo.buffsAfter]).
 *
 * What nobody can see is a guess: effects with a chance to fail work if that is more likely than not, and enemies have
 * none of the traits that some effects ask for.
 *
 * What enemies and triggered effects do, buffs that are removed and those that attacks of enemies use up are only known
 * once somebody has read them from the screen ([onAllyRead], [onEnemyRead]).
 *
 * Not tracked: what skills change about the battlefield ([AiBattleState.field]) or the NP
 * ([AllyState.npInUse]).
 */
class SimpleBuffTracker {
    /** @param attacks how many it is still good for, `null` = no limit */
    private data class Remembered(val buff: Buff, val attacks: Int?)

    private class Carrier(val servant: ServantInfo) {
        var turnsInFront = 0
        var buffs = emptyList<Remembered>()
    }

    /**
     * @param uses the kinds of buffs that take part in it
     * @param before what happens right before that, and [after] it
     */
    private class Attack(
        val by: Carrier,
        val uses: Set<BuffKind>,
        val before: () -> Unit = {},
        val after: () -> Unit = {},
    )

    private var front = emptyList<Carrier?>()
    private var reserve = emptyList<Carrier>()
    private val enemies = mutableMapOf<Int, List<Remembered>>()
    private val attacks = mutableListOf<Attack>()

    /** How many NPs are among the [attacks] */
    private var nps = 0
    private var wave = 0

    /**
     * Adds what is remembered to [state].
     *
     * @param state in which the servants only have their [startingBuffs], no matter how many turns have passed
     */
    fun addTo(state: AiBattleState): AiBattleState {
        follow(state)

        return state.copy(
            front = state.front.mapIndexed { i, ally -> front[i]?.let { ally?.withBuffsOf(it) } ?: ally },
            reserve = state.reserve.mapIndexed { i, ally -> ally.withBuffsOf(reserve[i]) },
            enemies = state.enemies.mapIndexed { i, enemy -> enemy?.withBuffsOf(i) },
        )
    }

    /**
     * Skills count at the level that [AllyState.skillLevels] says, those of the Mystic Code at level 10.
     *
     * @param state right before the [action], as for [addTo]
     * @param choice which option was picked if the skill has some ([SkillBuffEffect.choice]), 0-based
     */
    fun onUsed(action: AiAction, state: AiBattleState, choice: Int = 0) {
        follow(state)

        when (action) {
            is AiAction.ServantSkill -> {
                val user = state.front[action.servantIdx] ?: return
                val skill = user.servant.skills[action.skillIdx]
                val level = user.skillLevels[action.skillIdx]
                apply(skill.appliedBuffs, state, action.servantIdx, action.allyTargetIdx, choice, level)
            }

            is AiAction.MasterSkill -> {
                val skill = state.mysticCode?.skills?.get(action.skillIdx) ?: return
                apply(skill.appliedBuffs, state, user = null, action.allyTargetIdx, choice)
            }

            is AiAction.OrderChange -> {
                val leaving = front[action.frontIdx] ?: return
                val entering = reserve[action.backIdx]
                front = front.mapIndexed { i, it -> if (i == action.frontIdx) entering else it }
                reserve = reserve.mapIndexed { i, it -> if (i == action.backIdx) leaving else it }
            }

            is AiAction.CommandCard -> {
                val card = state.hand.getOrNull(action.handIdx) ?: return
                val attacker = card.slot?.let { front.getOrNull(it) } ?: return
                if (state.front[card.slot]?.let(state::isStunned) == true) return
                attacks += Attack(attacker, setOfNotNull(BuffKind.ATK_UP, cardBuff(card.card)))
            }

            is AiAction.NoblePhantasm -> {
                val attacker = front[action.servantIdx] ?: return
                val np = state.front[action.servantIdx]?.noblePhantasm ?: return
                val uses = setOf(BuffKind.OVERCHARGE_UP) +
                    if (np.isAttack) {
                        setOfNotNull(
                            BuffKind.ATK_UP,
                            BuffKind.NP_DMG_UP,
                            cardBuff(np.card),
                        )
                    } else {
                        emptySet()
                    }
                val level = state.front[action.servantIdx]?.npLevel ?: 1
                val earlier = nps++
                // An NP before this one can raise it
                var overcharge = 1
                fun leave(effects: List<SkillBuffEffect>) =
                    apply(effects, state, action.servantIdx, picked = action.servantIdx, choice = 0, level, overcharge)
                attacks += Attack(
                    attacker,
                    uses,
                    before = {
                        overcharge = overcharge(action.servantIdx, earlier, state)
                        leave(np.buffsBefore)
                    },
                    after = { leave(np.buffsAfter) },
                )
            }

            is AiAction.CommandSpell, is AiAction.SetTarget -> {}
        }
    }

    /** What is remembered of the ally in this slot, as far as the screen can be compared with it */
    fun ofAlly(slot: Int): List<Buff> =
        front.getOrNull(slot)?.buffs.orEmpty().map { it.buff }.filterNot { it.hasOnlyName }

    /** The same for the enemy with this position in [AiBattleState.enemies] */
    fun ofEnemy(position: Int): List<Buff> = enemies[position].orEmpty().map { it.buff }.filterNot { it.hasOnlyName }

    /**
     * Call it with everything that the game lists for this ally. What was remembered without being there is forgotten, and what
     * nobody knew of counts from now on, with a value of 0 if the [casts] don't tell it.
     *
     * @param visible kinds of buffs that the game lists. All others stay.
     * @param state as for [addTo]
     * @param casts what the enemies can have left on this ally
     */
    fun onAllyRead(
        slot: Int,
        shown: List<ShownBuff>,
        visible: Set<BuffKind>,
        state: AiBattleState,
        casts: List<Buff> = emptyList(),
    ) {
        follow(state)
        val carrier = front[slot] ?: return
        val given = state.front[slot]?.buffs.orEmpty().mapNotNull { it.after(carrier.turnsInFront) }
        carrier.buffs = merge(carrier.buffs, shown, visible, given, casts)
    }

    /** The same for the enemy with this [position] in [AiBattleState.enemies] */
    fun onEnemyRead(
        position: Int,
        shown: List<ShownBuff>,
        visible: Set<BuffKind>,
        state: AiBattleState,
        casts: List<Buff> = emptyList(),
    ) {
        follow(state)
        enemies[position] =
            merge(enemies[position].orEmpty(), shown, visible, state.enemies[position]?.buffs.orEmpty(), casts)
    }

    /** @param given are in the state already, so they aren't added once more */
    private fun merge(
        remembered: List<Remembered>,
        shown: List<ShownBuff>,
        visible: Set<BuffKind>,
        given: List<Buff>,
        casts: List<Buff>,
    ): List<Remembered> {
        // Their icon can be the same as that of a buff that has a kind, and would be taken for it
        val (others, left) = remembered.partition { it.buff.hasOnlyName }.let { (named, rest) ->
            named to
                rest.toMutableList()
        }
        val known = given.toMutableList()
        val result = arrayOfNulls<Remembered>(shown.size)
        val open = shown.indices.toMutableList()

        // First those that are just as expected. Of the others only the kind has to be the same.
        for (isExact in listOf(true, false)) {
            fun ShownBuff.fits(buff: Buff) = buff.kind in kinds && (!isExact || (!isIcon && buff.turns == turns))
            open.removeAll { i ->
                val now = shown[i]
                val match = left.firstOrNull { now.fits(it.buff) }
                if (match != null) {
                    left -= match
                    result[i] = if (now.isIcon) {
                        match
                    } else {
                        Remembered(match.buff.copy(turns = now.turns, times = now.times), now.times)
                    }
                }

                match != null || known.firstOrNull { now.fits(it) }?.let { known.remove(it) } == true
            }
        }
        for (i in open) {
            result[i] = shown[i].explainedBy(casts)?.let { Remembered(it, it.times) }
        }

        return result.filterNotNull() + left.filter { it.buff.kind !in visible } + others
    }

    /** Each full gauge counts, the NPs [earlier] in this turn, and buffs. */
    private fun overcharge(slot: Int, earlier: Int, state: AiBattleState): Int {
        val ally = state.front[slot]?.let { ally -> front[slot]?.let { ally.withBuffsOf(it) } } ?: return 1
        val buffs = ally.buffs.filter { it.kind == BuffKind.OVERCHARGE_UP }.sumOf { it.value }

        return (ally.np / FULL_NP + earlier + buffs).toInt().coerceIn(1, NoblePhantasmInfo.MAX_OVERCHARGE)
    }

    /** Our half of the turn and that of the enemies are over. Buffs of those in reserve stand still. */
    fun onTurnEnd() {
        playAttacks()

        for (carrier in front.filterNotNull()) {
            carrier.turnsInFront++
            carrier.buffs = carrier.buffs.mapNotNull { it.after(1) }
        }
        for ((enemy, buffs) in enemies) enemies[enemy] = buffs.mapNotNull { it.after(1) }
    }

    /** @param user slot, `null` for a master skill */
    private fun apply(
        effects: List<SkillBuffEffect>,
        state: AiBattleState,
        user: Int?,
        picked: Int,
        choice: Int,
        level: Int = SkillInfo.MAX_LEVEL,
        overcharge: Int = 1,
    ) {
        var field = state.field
        for (effect in effects) {
            if (!isLikely(effect, state.copy(field = field), choice, effect.chance(level, overcharge))) continue
            field = field + effect.addsField

            val buff = effect.toBuff(level, overcharge)
            for (slot in reached(effect, state, user, picked)) {
                val new = Remembered(buff, effect.times(overcharge))
                if (effect.target.isEnemy) {
                    enemies[slot] = enemies[slot].orEmpty() + new
                } else {
                    front[slot]?.run { buffs += new }
                }
            }
        }
    }

    /** Looks at the buffs as they are now, because effects can depend on earlier ones of the same skill. */
    private fun reached(effect: SkillBuffEffect, state: AiBattleState, user: Int?, picked: Int): List<Int> {
        fun reaches(unit: BattleUnit) =
            effect.reaches(unit) && (effect.needsHp.isEmpty() || state.hpShare(unit) in effect.needsHp.range())

        val slots = slots(effect.target, state, user, picked).filter { slot ->
            if (effect.target.isEnemy) {
                state.enemies[slot]?.withBuffsOf(slot)?.let(::reaches)
            } else {
                front[slot]?.let { state.front[slot]?.withBuffsOf(it) }?.let(::reaches)
            } ?: false
        }

        return if (effect.onlyFirst) slots.take(1) else slots
    }

    /**
     * How a skill changes NP and stars, without what depends on chance. The real screen shows it. Call it before [onUsed].
     *
     * @param state as for [onUsed]
     */
    fun shownAtOnce(action: AiAction, state: AiBattleState, choice: Int = 0): ScreenChange {
        follow(state)
        if (action is AiAction.CommandSpell) {
            val np = if (action.spell == AiAction.Spell.NobleGauge) NobleGauge.FULL.toDouble() else 0.0
            return ScreenChange(state.front.indices.map { if (it == action.allyIdx) np else 0.0 }, stars = 0)
        }
        val user = (action as? AiAction.ServantSkill)?.servantIdx
        val (skill, picked) = when (action) {
            is AiAction.ServantSkill ->
                state.front[action.servantIdx]?.servant?.skills?.getOrNull(action.skillIdx) to action.allyTargetIdx

            is AiAction.MasterSkill -> state.mysticCode?.skills?.getOrNull(action.skillIdx) to action.allyTargetIdx

            else -> null to 0
        }
        val level = when (action) {
            is AiAction.ServantSkill -> state.front[action.servantIdx]?.skillLevels?.get(action.skillIdx)
            else -> null
        } ?: SkillInfo.MAX_LEVEL

        val np = MutableList(state.front.size) { 0.0 }
        var stars = 0
        for (effect in skill?.shownAtOnce.orEmpty()) {
            if (!isLikely(effect, state, choice, effect.chance(level))) continue
            val slots = reached(effect, state, user, picked)
            val value = effect.value(level)
            when (effect.type) {
                "NP_CHARGE" -> slots.forEach { np[it] += value }
                "NP_LOSS" -> slots.forEach { np[it] = maxOf(np[it] - value, -(state.front[it]?.np ?: 0.0)) }
                "STAR_GAIN" -> if (slots.isNotEmpty() || effect.needs.isEmpty()) stars += value.toInt()
                "STAR_LOSS" -> if (slots.isNotEmpty() || effect.needs.isEmpty()) stars -= value.toInt()
            }
        }

        return ScreenChange(np, stars)
    }

    private fun isLikely(effect: SkillBuffEffect, state: AiBattleState, choice: Int, chance: Double) = chance > EVEN &&
        (effect.roll.isEmpty() || (effect.roll[0] <= EVEN && EVEN < effect.roll[1])) &&
        (effect.choice == null || effect.choice == choice) &&
        state.heldStars >= effect.minStars &&
        (effect.whileField.isEmpty() || effect.whileField.any { it in state.field }) &&
        (effect.onlyWith.isEmpty() || front.any { it != null && it.servant.id in effect.onlyWith })

    /** Those who are aimed at and still standing */
    private fun slots(target: Target, state: AiBattleState, user: Int?, picked: Int) = when (target) {
        Target.SELF -> listOfNotNull(user)
        Target.ONE_ALLY -> listOf(picked)
        Target.ALL_ALLIES -> front.indices.toList()
        Target.OTHER_ALLIES -> front.indices - setOfNotNull(user)
        Target.NOT_ONE_ALLY -> front.indices - picked
        Target.ONE_ENEMY -> listOf(state.target)
        Target.ALL_ENEMIES -> state.enemies.indices.toList()
    }.filter { if (target.isEnemy) state.enemies.getOrNull(it).isStanding() else front.getOrNull(it) != null }

    /**
     * Uses up buffs "for the next 3 attacks", and leaves what NPs do. Only when the turn is over: all cards are picked before
     * the first attack.
     */
    private fun playAttacks() {
        val attackers = attacks.map { it.by }
        // Three cards of one servant come with an Extra Attack
        if (attackers.size == CARDS_PER_TURN && attackers.distinct().size == 1) {
            attacks += Attack(attackers[0], setOf(BuffKind.ATK_UP))
        }

        for (attack in attacks) {
            attack.before()
            attack.by.buffs = attack.by.buffs.mapNotNull {
                if (it.attacks == null || it.buff.kind !in attack.uses) {
                    it
                } else {
                    it.copy(attacks = it.attacks - 1).takeIf { left -> left.attacks != 0 }
                }
            }
            attack.after()
        }
        attacks.clear()
        nps = 0
    }

    /** Those who have fallen lose everything, and those from the reserve take their places. */
    private fun follow(state: AiBattleState) {
        if (state.wave != wave) enemies.clear()
        wave = state.wave
        enemies.keys.retainAll { state.enemies.getOrNull(it).isStanding() }

        val waiting = reserve.toMutableList()
        fun enter(servant: ServantInfo) =
            waiting.firstOrNull { it.servant.id == servant.id }?.also { waiting.remove(it) } ?: Carrier(servant)

        front = state.front.mapIndexed { i, ally ->
            when {
                ally == null || !ally.isStanding() -> null
                front.getOrNull(i)?.servant?.id == ally.servant.id -> front[i]
                else -> enter(ally.servant)
            }
        }
        reserve = state.reserve.map { enter(it.servant) }
    }

    private fun AllyState.withBuffsOf(carrier: Carrier) =
        copy(buffs = buffs.mapNotNull { it.after(carrier.turnsInFront) } + carrier.buffs.map { it.buff })

    private fun EnemyState.withBuffsOf(position: Int) = copy(
        buffs = buffs + enemies[position].orEmpty().map {
            it.buff
        },
    )

    private fun Buff.after(passed: Int) = if (turns < 0) this else copy(turns = turns - passed).takeIf { it.turns > 0 }

    private fun Remembered.after(passed: Int) = buff.after(passed)?.let { copy(buff = it) }

    /** Of these nothing is known but [Buff.type]. They only go away when their turns are over. */
    private val Buff.hasOnlyName get() = kind == BuffKind.OTHER && marks.isEmpty() && !hasSubEffects

    private fun List<Double>.range() = this[0]..this[1]

    private val Target.isEnemy get() = this == Target.ONE_ENEMY || this == Target.ALL_ENEMIES

    private fun cardBuff(card: CardTypeEnum) = when (card) {
        CardTypeEnum.Buster -> BuffKind.BUSTER_UP
        CardTypeEnum.Arts -> BuffKind.ARTS_UP
        CardTypeEnum.Quick -> BuffKind.QUICK_UP
        CardTypeEnum.Unknown -> null
    }

    private companion object {
        /** What the dice are expected to show */
        const val EVEN = 0.5
        const val CARDS_PER_TURN = 3
        const val FULL_NP = 100.0
    }
}
