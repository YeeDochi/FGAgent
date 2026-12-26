package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import kotlin.math.max
import kotlin.math.min

/**
 * Turns a battle into the 1,611 numbers that `token_v1` (Attention policy) was trained on:
 * - First 338 floats: [ObsBuilder338] (unchanged)
 * - Next 1,273 floats: 1:1 port of `env/rich_obs.py` in FGAgent
 */
class ObsBuilder1611(private val tables: ServantTables) {
    private val base338 = ObsBuilder338(tables)

    fun build(state: AiBattleState): FloatArray {
        val obs = FloatArray(SIZE)
        base338.build(state).copyInto(obs, 0)

        var pos = ObsBuilder338.SIZE
        val front = List(FRONT) { state.front.getOrNull(it)?.takeIf { ally -> ally.isStanding() } }
        val foes = List(ENEMIES) { state.enemies.getOrNull(it)?.takeIf { enemy -> enemy.isStanding() } }
        val reserve = List(RESERVE) { state.reserve.getOrNull(it)?.takeIf { ally -> ally.isStanding() } }
        val target = state.enemies.getOrNull(state.target)

        // Chosen cards and their colors in selection order
        val colors = state.selected.mapNotNull { card ->
            when (card) {
                is CommandCard.Face -> state.hand.getOrNull(CommandCard.Face.list.indexOf(card))?.card
                is CommandCard.NP -> state.front.getOrNull(CommandCard.NP.list.indexOf(card))?.noblePhantasm?.card
            }
        }
        var npsBefore = 0
        for (card in state.selected.asReversed()) {
            if (card !is CommandCard.NP) break
            npsBefore++
        }

        // 1. GLOBAL_X (18)
        val leftSum = state.remainingWavesHp.sum().toDouble()
        val firstLeft = state.remainingWavesHp.firstOrNull()?.toDouble() ?: 0.0
        obs[pos++] = clip(leftSum / 1e6)
        obs[pos++] = clip(firstLeft / 5e5)
        obs[pos++] = (if (state.remainingWavesHp.isNotEmpty()) state.nextWaveEnemyCount / 3.0 else 0.0).toFloat()
        obs[pos++] = clip(foes.filterNotNull().sumOf { it.breakBarsRemaining } / 5.0)
        for (f in FIELDS) {
            obs[pos++] = if (f in state.field) 1f else 0f
        }
        for (k in 0 until 3) {
            val c = colors.getOrNull(k)
            for (color in COLORS) {
                obs[pos++] = if (c == color) 1f else 0f
            }
        }

        // 2. FRONT_X (3 * 195 = 585)
        for (i in 0 until FRONT) {
            val s = front[i]
            if (s == null) {
                pos += FRONT_X
                continue
            }
            val maxNp = maxNpOf(s.npLevel)
            val atkMod = state.total(s, BuffKind.ATK_UP) - state.total(s, BuffKind.ATK_DOWN)
            val npDmgMod = state.total(s, BuffKind.NP_DMG_UP) - state.total(s, BuffKind.NP_DMG_DOWN)
            obs[pos++] = clip(s.np / 300.0)
            obs[pos++] = clip(maxNp / 300.0)
            obs[pos++] = signed(atkMod)
            obs[pos++] = signed(npDmgMod)
            obs[pos++] = signed(state.total(s, BuffKind.BUSTER_UP))
            obs[pos++] = signed(state.total(s, BuffKind.ARTS_UP))
            obs[pos++] = signed(state.total(s, BuffKind.QUICK_UP))
            obs[pos++] = signed(state.total(s, BuffKind.CRIT_DMG_UP))
            obs[pos++] = clip(s.servant.starWeight / 200.0)
            obs[pos++] = clip(s.hp / 25000.0)
            obs[pos++] = if (state.has(s, BuffKind.GUTS)) 1f else 0f
            obs[pos++] = if (state.has(s, BuffKind.TAUNT)) 1f else 0f
            obs[pos++] = if (CommandCard.NP.list[i] in state.selected) 1f else 0f
            obs[pos++] = if (s.buffs.any { it.hasSubEffects }) 1f else 0f

            for (e in foes) {
                if (e == null) {
                    pos += 3
                    continue
                }
                val share = npDamage(state, s, e, npsBefore) / max(e.hp, 1)
                obs[pos++] = clip(tables.classAdvantage(s.servant.className, e.className) / 2.0)
                obs[pos++] = clip(share / 2.0)
                obs[pos++] = if (share * 0.9 >= 1.0) 1f else 0f
            }

            s.noblePhantasm.richCode(s.npLevel).copyInto(obs, pos)
            pos += CODE_DIM

            for (k in 0 until SKILLS) {
                val sk = s.servant.skills.getOrNull(k)
                if (sk != null) {
                    sk.richCode(s.skillLevels[k], state.field).copyInto(obs, pos)
                }
                pos += CODE_DIM
            }
        }

        // 3. RESERVE_X (3 * 140 = 420)
        for (i in 0 until RESERVE) {
            val r = reserve[i]
            if (r == null) {
                pos += RESERVE_X
                continue
            }
            val np = r.noblePhantasm
            obs[pos++] = clip(maxNpOf(r.npLevel) / 300.0)
            obs[pos++] = clip(np.damageMult(r.npLevel) / 12.0)
            for (color in COLORS) {
                obs[pos++] = if (np.card == color) 1f else 0f
            }
            for (e in foes) {
                obs[pos++] = if (e != null) clip(tables.classAdvantage(r.servant.className, e.className) / 2.0) else 0f
            }
            for (k in 0 until SKILLS) {
                val sk = r.servant.skills.getOrNull(k)
                if (sk != null) {
                    val cd = r.cooldowns.getOrElse(k) { 0 }
                    obs[pos++] = clip(cd.toDouble() / max(1, sk.cooldown(r.skillLevels[k])))
                    sk.richCode(r.skillLevels[k], state.field).copyInto(obs, pos)
                } else {
                    pos++
                }
                pos += CODE_DIM
            }
        }

        // 4. MASTER_X (3 * 43 = 129)
        for (k in 0 until SKILLS) {
            val sk = state.mysticCode?.skills?.getOrNull(k)
            if (sk != null) {
                sk.richCode(SkillInfo.MAX_LEVEL, state.field).copyInto(obs, pos)
            }
            pos += CODE_DIM
        }

        // 5. ENEMY_X (3 * 17 = 51)
        for (e in foes) {
            if (e == null) {
                pos += ENEMY_X
                continue
            }
            val breakHpLeft = e.breakBars.drop(e.barsBroken).sum().toDouble()
            val enemyAtkMod = state.total(e, BuffKind.ATK_UP) - state.total(e, BuffKind.ATK_DOWN)
            val enemyDefMod = state.total(e, BuffKind.DEF_UP) - state.total(e, BuffKind.DEF_DOWN)
            obs[pos++] = clip(e.breakBarsRemaining / 3.0)
            obs[pos++] = clip(breakHpLeft / 1e6)
            obs[pos++] = clip(e.hp / 1e6)
            obs[pos++] = clip(e.atk / 20000.0)
            obs[pos++] = if (e.npAoe) 1f else 0f
            obs[pos++] = clip(e.npMult / 10.0)
            obs[pos++] = clip(e.maxActions / 3.0)
            obs[pos++] = if (e.maxCharge > 0) clip((e.maxCharge - e.charge) / 5.0) else 1f
            obs[pos++] = signed(enemyAtkMod)
            obs[pos++] = signed(enemyDefMod)
            obs[pos++] = if (state.has(e, BuffKind.EVADE, BuffKind.INVULN, BuffKind.SPECIAL_INVULN)) 1f else 0f
            obs[pos++] = clip(e.critRate)
            obs[pos++] = clip(e.skillCount / 5.0)
            obs[pos++] = if (state.has(e, BuffKind.GUTS)) 1f else 0f
            for (s in front) {
                obs[pos++] = if (s != null) clip(tables.classAdvantage(e.className, s.servant.className) / 2.0) else 0f
            }
        }

        // 6. HAND_X (5 * 5 = 25)
        val position = min(state.selected.size + 1, 3)
        for (i in 0 until CARDS) {
            val card = state.hand.getOrNull(i)
            val user = card?.slot?.takeIf { it in 0 until FRONT }?.let { front[it] }
            if (card == null || user == null) {
                pos += HAND_X
                continue
            }
            var share = 0.0
            if (target != null && target.isStanding()) {
                val firstColor = colors.firstOrNull() ?: card.card
                share = cardDamage(state, user, target, card, position, firstColor) / max(target.hp, 1)
            }
            val npGain = user.servant.cardNpGain[card.card] ?: user.servant.npGain
            val hits = user.servant.cardHits[card.card] ?: 1
            val faceIdx = state.selected.indexOf(CommandCard.Face.list[i])
            obs[pos++] = clip(share)
            obs[pos++] = if (share * 0.9 >= 1.0) 1f else 0f
            obs[pos++] = clip(npGain / 2.0)
            obs[pos++] = clip(hits / 8.0)
            obs[pos++] = if (faceIdx >= 0) (faceIdx + 1) / 3f else 0f
        }

        // 7. FRONT_E (3 * 6 = 18)
        for (s in front) {
            if (s == null) {
                pos += FRONT_E
                continue
            }
            val nextTurnStronger = s.buffs
                .filter { it.kind in STRONGER && !(it.turns in 0.0..1.0) }
                .sumOf { it.value }
            val guards = s.buffs.filter { it.kind in GUARDS }
            val maxGuardTimes =
                guards.maxOfOrNull { if (it.times == null) 1.0 else clip(it.times / 5.0).toDouble() } ?: 0.0
            val maxGuardTurns = guards.maxOfOrNull { if (it.turns < 0) 1.0 else clip(it.turns / 5.0).toDouble() } ?: 0.0
            obs[pos++] = signed(nextTurnStronger)
            obs[pos++] = maxGuardTimes.toFloat()
            obs[pos++] = maxGuardTurns.toFloat()
            obs[pos++] = clip(state.total(s, BuffKind.HP_DRAIN) / 3000.0)
            obs[pos++] = clip(state.total(s, BuffKind.NP_REGEN) / 50.0)
            obs[pos++] = (s.npLevel / 5.0).toFloat()
        }

        // 8. RESERVE_E (3 * 9 = 27)
        for (r in reserve) {
            if (r == null) {
                pos += RESERVE_E
                continue
            }
            val rAtkMod = state.total(r, BuffKind.ATK_UP) - state.total(r, BuffKind.ATK_DOWN)
            obs[pos++] = signed(rAtkMod)
            obs[pos++] = signed(state.total(r, BuffKind.NP_DMG_UP))
            obs[pos++] = signed(state.total(r, BuffKind.BUSTER_UP))
            obs[pos++] = signed(state.total(r, BuffKind.ARTS_UP))
            obs[pos++] = signed(state.total(r, BuffKind.QUICK_UP))
            obs[pos++] = signed(state.total(r, BuffKind.CRIT_DMG_UP))
            obs[pos++] = clip(state.total(r, BuffKind.HP_DRAIN) / 3000.0)
            obs[pos++] = clip(state.total(r, BuffKind.NP_REGEN) / 50.0)
            obs[pos++] = (r.npLevel / 5.0).toFloat()
        }

        check(pos == SIZE) { "ObsBuilder1611 wrote $pos floats instead of $SIZE" }
        return obs
    }

    // ---------- FGO damage formulas (matching simulator/formulas.py + env/rich_obs.py) ----------

    private fun commonDamage(
        state: AiBattleState,
        user: AllyState,
        foe: EnemyState,
        ignoreDef: Boolean = false,
    ): Double {
        val atkMod = state.total(user, BuffKind.ATK_UP) - state.total(user, BuffKind.ATK_DOWN)
        val defUp = if (ignoreDef || state.has(user, BuffKind.IGNORE_DEF)) 0.0 else state.total(foe, BuffKind.DEF_UP)
        val defMod = defUp - state.total(foe, BuffKind.DEF_DOWN)
        val classAtk = CLASS_ATK_MOD[user.servant.className] ?: 1.0
        val classAdv = tables.classAdvantage(user.servant.className, foe.className)
        val attrAdv = attributeAdvantage(user.servant.attribute, foe.attribute)
        return user.atk * ATTACK_RATE * classAtk * classAdv * attrAdv * max(1.0 + atkMod - defMod, 0.0)
    }

    private fun flatDamage(state: AiBattleState, user: AllyState, foe: EnemyState): Double {
        val cut = if (state.has(user, BuffKind.IGNORE_DAMAGE_CUT)) 0.0 else state.total(foe, BuffKind.DAMAGE_CUT)
        return state.total(user, BuffKind.DAMAGE_PLUS) - cut + state.total(foe, BuffKind.DAMAGE_TAKEN_PLUS)
    }

    private fun cardMod(state: AiBattleState, user: AllyState, foe: EnemyState, card: CardTypeEnum): Double {
        val own = when (card) {
            CardTypeEnum.Buster -> state.total(user, BuffKind.BUSTER_UP)
            CardTypeEnum.Arts -> state.total(user, BuffKind.ARTS_UP)
            CardTypeEnum.Quick -> state.total(user, BuffKind.QUICK_UP)
            CardTypeEnum.Unknown -> 0.0
        }
        return own - state.total(foe, BuffKind.CARD_RES_UP) + state.total(foe, BuffKind.CARD_RES_DOWN)
    }

    private fun npDamage(state: AiBattleState, user: AllyState, foe: EnemyState, npsBefore: Int): Double {
        val np = user.noblePhantasm
        val mult = np.damageMult(user.npLevel)
        if (mult == 0.0) return 0.0
        val base = commonDamage(state, user, foe, ignoreDef = np.ignoreDef)
        val cMod = cardMod(state, user, foe, np.card)
        val powerMod = state.total(user, BuffKind.POWER_UP)
        val boost = 1.0 + state.total(user, BuffKind.NP_DMG_BOOST)
        val npDmgMod = state.total(user, BuffKind.NP_DMG_UP) * boost - state.total(user, BuffKind.NP_DMG_DOWN)
        val cardFirst = cardDamageMult(np.card, 1)
        val dmg = base * mult * cardFirst * max(1.0 + cMod, 0.0) * max(1.0 + powerMod + npDmgMod, 0.001)
        return max(dmg + flatDamage(state, user, foe), 0.0)
    }

    private fun cardDamage(
        state: AiBattleState,
        user: AllyState,
        foe: EnemyState,
        card: HandCard,
        position: Int,
        first: CardTypeEnum,
    ): Double {
        val base = commonDamage(state, user, foe)
        val cMod = cardMod(state, user, foe, card.card)
        val cardValue = cardDamageMult(card.card, position) * max(1.0 + cMod, 0.0) +
            if (first == CardTypeEnum.Buster) FIRST_BUSTER_DAMAGE else 0.0
        val powerMod = state.total(user, BuffKind.POWER_UP)
        val flat = flatDamage(state, user, foe)
        val normal = max(base * cardValue * max(1.0 + powerMod, 0.001) + flat, 0.0)
        val chance = min(card.stars, 10) / 10.0
        if (chance == 0.0) return normal
        val critMod = state.total(user, BuffKind.CRIT_DMG_UP) - state.total(user, BuffKind.CRIT_DMG_DOWN)
        val crit = max(base * cardValue * max(1.0 + powerMod + critMod, 0.001) * CRIT_MULT + flat, 0.0)
        return (1.0 - chance) * normal + chance * crit
    }

    companion object {
        const val RICH_DIM = 1273
        const val SIZE = ObsBuilder338.SIZE + RICH_DIM

        private const val FRONT = 3
        private const val RESERVE = 3
        private const val SKILLS = 3
        private const val ENEMIES = 3
        private const val CARDS = 5
        private const val CODE_DIM = NoblePhantasmInfo.RICH_CODE_DIM

        private const val FRONT_X = 14 + 3 * 3 + CODE_DIM + 3 * CODE_DIM
        private const val RESERVE_X = 5 + 3 + 3 * (1 + CODE_DIM)
        private const val ENEMY_X = 14 + 3
        private const val HAND_X = 5
        private const val FRONT_E = 6
        private const val RESERVE_E = 9

        private const val ATTACK_RATE = 0.23
        private const val CRIT_MULT = 2.0
        private const val FIRST_BUSTER_DAMAGE = 0.5

        private val COLORS = listOf(CardTypeEnum.Buster, CardTypeEnum.Arts, CardTypeEnum.Quick)
        private val FIELDS = listOf("fieldSunlight", "fieldShore", "fieldCity", "fieldForest", "fieldBurning")
        private val STRONGER = setOf(
            BuffKind.ATK_UP,
            BuffKind.NP_DMG_UP,
            BuffKind.POWER_UP,
            BuffKind.BUSTER_UP,
            BuffKind.ARTS_UP,
            BuffKind.QUICK_UP,
        )
        private val GUARDS = setOf(BuffKind.EVADE, BuffKind.INVULN, BuffKind.SPECIAL_INVULN)

        private val CLASS_ATK_MOD = mapOf(
            "saber" to 1.0,
            "archer" to 0.95,
            "lancer" to 1.05,
            "rider" to 1.0,
            "caster" to 0.9,
            "assassin" to 0.9,
            "berserker" to 1.1,
            "ruler" to 1.1,
            "avenger" to 1.1,
            "shielder" to 1.0,
            "alterEgo" to 1.0,
            "moonCancer" to 1.0,
            "foreigner" to 1.0,
            "pretender" to 1.0,
        )

        private val ATTRIBUTE_AFFINITY = mapOf(
            "human" to mapOf("sky" to 1.1, "earth" to 0.9),
            "sky" to mapOf("earth" to 1.1, "human" to 0.9),
            "earth" to mapOf("human" to 1.1, "sky" to 0.9),
            "star" to mapOf("beast" to 1.1),
            "beast" to mapOf("star" to 1.1),
        )

        private fun attributeAdvantage(atkAttr: String?, defAttr: String?): Double {
            if (atkAttr == null || defAttr == null) return 1.0
            return ATTRIBUTE_AFFINITY[atkAttr]?.get(defAttr) ?: 1.0
        }

        private fun cardDamageMult(card: CardTypeEnum, position: Int): Double = when (card) {
            CardTypeEnum.Buster -> when (position) {
                1 -> 1.5
                2 -> 1.8
                else -> 2.1
            }

            CardTypeEnum.Arts -> when (position) {
                1 -> 1.0
                2 -> 1.2
                else -> 1.4
            }

            CardTypeEnum.Quick -> when (position) {
                1 -> 0.8
                2 -> 0.96
                else -> 1.12
            }

            CardTypeEnum.Unknown -> 1.0
        }

        private fun maxNpOf(npLevel: Int) = when {
            npLevel == 1 -> 100.0
            npLevel < 5 -> 200.0
            else -> 300.0
        }

        private fun clip(x: Double): Float = when {
            x < 0.0 -> 0f
            x > 1.0 -> 1f
            else -> x.toFloat()
        }

        private fun signed(x: Double): Float = clip(0.5 + x / 4.0)
    }
}
