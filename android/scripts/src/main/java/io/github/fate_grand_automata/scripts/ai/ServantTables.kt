package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.json.Json
import java.text.Normalizer

/**
 * Everything about servants, Mystic Codes and Craft Essences that the battle model needs and the screen doesn't show.
 *
 * The file `assets/ai/fgo_android_tables.json` comes from FGAgent (`python scripts/export_android_tables.py`).
 */
@Serializable
class ServantTables(
    @SerialName("obs_dim") val obsDim: Int,
    @SerialName("num_actions") val numActions: Int,
    @SerialName("max_turns") val maxTurns: Int,
    @SerialName("max_waves") val maxWaves: Int,
    @SerialName("class_affinity") private val classAffinity: Map<String, Map<String, Double>>,
    @SerialName("mystic_codes") val mysticCodes: Map<String, MysticCodeInfo>,
    @SerialName("craft_essences") val craftEssences: Map<String, CraftEssenceInfo>,
    /** Nicknames -> [ServantInfo.id] */
    private val aliases: Map<String, Int>,
    val servants: List<ServantInfo>,
) {
    @Transient
    private val classNames = classAffinity.keys.associateBy { it.lowercase() }

    @Transient
    private val byId = servants.associateBy { it.id }

    // Several servants can share a name, and "mash_base", the Mash of Part 1, has the same number as "mash". The first
    // one gets it, as in FGAgent; the others need their number or nickname.
    @Transient
    private val byNumber = servants.asReversed().filter { it.collectionNo > 0 }.associateBy { it.collectionNo }

    @Transient
    private val byName = servants.asReversed().associateBy { it.name.lowercase() }

    @Transient
    private val byPlainName = servants.asReversed().filter {
        plain(it.name).isNotEmpty()
    }.associateBy { plain(it.name) }

    /** Damage multiplier by class. Neutral for an [attacker] or [defender] that isn't in the tables. */
    fun classAdvantage(attacker: String, defender: String) =
        classAffinity[atlasName(attacker)]?.get(atlasName(defender)) ?: 1.0

    private fun atlasName(className: String) = classNames[className.replace("_", "").lowercase()] ?: className

    /**
     * @param spec collection number, Atlas ID, nickname or English name. Accents don't matter: "durga" finds "Durgā".
     */
    fun find(spec: String): ServantInfo? {
        val text = spec.trim().lowercase()
        val number = text.toIntOrNull()

        return if (number != null) {
            byNumber[number] ?: byId[number]
        } else {
            aliases[text]?.let { byId[it] } ?: byName[text] ?: byPlainName[plain(text)]
        }
    }

    companion object {
        fun parse(json: String): ServantTables = Json.decodeFromString(serializer(), json)

        private val accents = Regex("\\p{Mn}+")
        private val others = Regex("[^a-z0-9]+")

        /** Letters that Unicode doesn't take apart into a plain one and an accent */
        private val letters = mapOf(
            'ŋ' to "ng", 'æ' to "ae", 'œ' to "oe", 'ø' to "o", 'ł' to "l", 'đ' to "d", 'ð' to "d", 'þ' to "th",
            'ß' to "ss", 'ı' to "i",
        )

        /** Only what everybody can type: without accents, spaces and punctuation */
        private fun plain(name: String) = Normalizer.normalize(name.lowercase(), Normalizer.Form.NFD)
            .replace(accents, "")
            .map { letters[it] ?: it.toString() }
            .joinToString("")
            .replace(others, "")
    }
}

@Serializable
class ServantInfo(
    /** Atlas ID. The only thing that is different for every servant. */
    val id: Int,
    /** 0 for servants that can't be owned */
    @SerialName("no") val collectionNo: Int,
    val name: String,
    @SerialName("class") val className: String,
    val rarity: Int,
    /** At the highest natural level, without Fous */
    val hp: Int,
    val atk: Int,
    val deck: List<CardTypeEnum>,
    val attribute: String? = null,
    @SerialName("star_weight") val starWeight: Double = 100.0,
    @SerialName("np_gain") val npGain: Double = 0.0,
    @SerialName("card_np_gain") val cardNpGain: Map<CardTypeEnum, Double> = emptyMap(),
    @SerialName("card_hits") val cardHits: Map<CardTypeEnum, Int> = emptyMap(),
    val skills: List<SkillInfo>,
    /** The servant's own NP, then the ones that skills can change it to */
    val nps: List<NoblePhantasmInfo>,
    val passives: List<StartingBuff>,
    /** Place in [skills] -> what it is after so many Rank Up quests. Only of those that have some. */
    @SerialName("skill_versions") private val skillVersions: Map<Int, List<SkillInfo>> = emptyMap(),
    /** The same for the Noble Phantasm, empty if it has none */
    @SerialName("np_versions") private val npVersions: List<NpVersion> = emptyList(),
) {
    @Serializable
    class NpVersion(
        @SerialName("np_gain") val npGain: Double = 0.0,
        @SerialName("card_np_gain") val cardNpGain: Map<CardTypeEnum, Double> = emptyMap(),
        val nps: List<NoblePhantasmInfo>,
    )

    /**
     * This servant as somebody has raised them. Without that, all have done as many Rank Up quests as there are in Korea.
     *
     * @param rankUps how many are done for each of the three skills, then for the Noble Phantasm. Empty = nobody has read it
     */
    fun after(rankUps: List<Int>): ServantInfo {
        if (rankUps.size != RANK_UPS || (skillVersions.isEmpty() && npVersions.isEmpty())) return this
        // The game may have one more than this data, until the next update
        fun <T> List<T>.version(done: Int) = getOrNull(done.coerceIn(0, lastIndex.coerceAtLeast(0)))
        val phantasm = npVersions.version(rankUps.last())

        return ServantInfo(
            id = id,
            collectionNo = collectionNo,
            name = name,
            className = className,
            rarity = rarity,
            hp = hp,
            atk = atk,
            deck = deck,
            attribute = attribute,
            starWeight = starWeight,
            npGain = phantasm?.npGain ?: npGain,
            cardNpGain = phantasm?.cardNpGain ?: cardNpGain,
            cardHits = cardHits,
            skills = skills.mapIndexed { i, skill -> skillVersions[i]?.version(rankUps[i]) ?: skill },
            nps = phantasm?.nps ?: nps,
            passives = passives,
            skillVersions = skillVersions,
            npVersions = npVersions,
        )
    }

    override fun toString() = "$name ($className)"

    companion object {
        /** Three skills and the Noble Phantasm */
        const val RANK_UPS = 4
    }
}

@Serializable
class MysticCodeInfo(val name: String, val skills: List<SkillInfo>) {
    /** Index in [skills] */
    val orderChangeSkill get() = skills.indexOfFirst { it.isOrderChange }.takeIf { it >= 0 }
}

@Serializable
class CraftEssenceInfo(
    val name: String,
    val hp: Int,
    val atk: Int,
    /** NP at the start of the battle, in percent */
    val np: Double,
    val effects: List<StartingBuff>,
)

@Serializable
class NoblePhantasmInfo(
    val card: CardTypeEnum,
    private val features: Map<Int, List<Float>>,
    @SerialName("damage_mult") private val damageMult: List<Double> = listOf(0.0),
    @SerialName("ignore_def") val ignoreDef: Boolean = false,
    @SerialName("rich_code") private val richCode: Map<Int, List<Float>> = emptyMap(),
    /**
     * What it leaves on somebody before its damage, with "by level" being the level of the NP. As with [SkillInfo.appliedBuffs],
     * without what happens at once. What is over with the turn isn't in here either: nobody could look at it.
     */
    val buffsBefore: List<SkillBuffEffect> = emptyList(),
    /** The same for what comes after the damage */
    val buffsAfter: List<SkillBuffEffect> = emptyList(),
) {
    /** AoE damage, single target damage, support, strength, card */
    fun features(level: Int) = features.toVector(FEATURES, level)

    fun damageMult(level: Int) = damageMult.atLevel(level)

    fun richCode(level: Int) = richCode.toVector(RICH_CODE_DIM, level)

    val isAttack get() = SUPPORT !in features

    companion object {
        const val FEATURES = 5
        const val RICH_CODE_DIM = 43
        const val MAX_OVERCHARGE = 5
        private const val SUPPORT = 2
    }
}

/** Skill of a servant or a Mystic Code. The latter are always at level 10. */
@Serializable
class SkillInfo(
    private val cooldown: List<Int>,
    /** Whether the player has to pick an ally */
    @SerialName("needs_ally") val needsAlly: Boolean = false,
    @SerialName("order_change") val isOrderChange: Boolean = false,
    /** Whether all cards go back into the deck, and a new hand comes */
    @SerialName("card_shuffle") val isCardShuffle: Boolean = false,
    @SerialName("min_np") private val minNp: List<Double> = listOf(0.0),
    @SerialName("min_stars") private val minStars: List<Int> = listOf(0),
    /** What the effects ask of the battlefield, each time one of several traits */
    private val fields: List<List<String>> = emptyList(),
    /** For every combination of [fields] that are met, the first one being the lowest bit */
    private val features: List<Map<Int, List<Float>>>,
    /** 43-dim rich_obs effect code for every combination of [fields] that are met */
    @SerialName("rich_code") private val richCode: List<Map<Int, List<Float>>> = emptyList(),
    /**
     * The buffs and debuffs that the skill leaves on somebody, in the order in which they are applied. What happens at
     * once isn't in here: NP, HP, stars and charge are on the screen, and removed buffs and shorter cooldowns are not
     * buffs.
     */
    val appliedBuffs: List<SkillBuffEffect> = emptyList(),
    /** How it changes NP and stars at once. Only needed if the screen can't show it. */
    val shownAtOnce: List<SkillBuffEffect> = emptyList(),
    /** There is more of that than [shownAtOnce] can tell. */
    val showsMore: Boolean = false,
) {
    fun cooldown(level: Int) = cooldown.atLevel(level)

    /** NP that the servant must have to use the skill, in percent */
    fun minNp(level: Int) = minNp.atLevel(level)

    /** Critical stars that the party must have to use the skill */
    fun minStars(level: Int) = minStars.atLevel(level)

    /** What the skill does on a battlefield with the traits [field], as the model sees it. All between 0 and 1. */
    fun features(level: Int, field: Set<String>): FloatArray {
        val met = fields.foldIndexed(0) { i, met, wanted -> if (wanted.any { it in field }) met or (1 shl i) else met }

        return features[met].toVector(FEATURES, level)
    }

    /** 43-dim rich_obs effect code on a battlefield with [field]. */
    fun richCode(level: Int, field: Set<String>): FloatArray {
        if (richCode.isEmpty()) return FloatArray(NoblePhantasmInfo.RICH_CODE_DIM)
        val met = fields.foldIndexed(0) { i, met, wanted -> if (wanted.any { it in field }) met or (1 shl i) else met }

        return richCode[met].toVector(NoblePhantasmInfo.RICH_CODE_DIM, level)
    }

    companion object {
        const val FEATURES = 14
        const val MAX_LEVEL = 10
    }
}

/**
 * A buff or debuff that a skill or a Noble Phantasm leaves on somebody.
 *
 * For a [type] that isn't a [BuffKind], this doesn't tell everything: what a trigger does when it goes off is missing.
 */
@Serializable
class SkillBuffEffect(
    val target: Target,
    /** Name of the `EffectType` in FGAgent's simulator, e.g. "ATK_UP". What pierces invincibility is "IGNORE_INVULN". */
    val type: String,
    /** At level 10. 0.3 = 30%, but NP is in percent, and HP, stars and flat damage are what they are. */
    val value: Double,
    /** By level, empty if all are the same. The last step is twice as big, so it can't be interpolated. */
    private val values: List<Double> = emptyList(),
    /** The turn in which the skill is used is the first one. `null` = no limit */
    val turns: Int? = null,
    /** How many attacks or hits it is good for, `null` = no limit */
    val times: Int? = null,
    /** Only for cards of this type: "B", "A", "Q" or "EX" */
    val card: String? = null,
    /** Atlas traits. Only counts against somebody with one of them. */
    val versus: List<String> = emptyList(),
    /** Only counts against somebody with all of [versus] */
    val versusAll: Boolean = false,
    /** Only for attacks with one of these Atlas traits, e.g. "faceCard" */
    val on: List<String> = emptyList(),
    /** Does something each time it goes off. What that is isn't in here. */
    val hasSubEffects: Boolean = false,
    /** Atlas traits. The battlefield needs one of them when the skill is used. */
    val whileField: List<String> = emptyList(),
    /** Atlas traits that the battlefield gets, which later effects of the same skill can ask for */
    val addsField: List<String> = emptyList(),
    /** By level, 1 = 100%. More than that beats resistance. */
    private val chance: List<Double> = listOf(1.0),
    /** The skill rolls one number from 0 to 1 for all of its effects. This one needs it to be in here (from, until). */
    val roll: List<Double> = emptyList(),
    /** Only if the player picks this option of the skill, 0-based */
    val choice: Int? = null,
    /** Critical stars that the party must have */
    val minStars: Int = 0,
    /** One of these servants ([ServantInfo.id]) has to be in front. Empty = nobody in particular. */
    val onlyWith: List<Int> = emptyList(),
    /** Only reaches servants with these [ServantInfo.id], or whoever fits [needs] because of a buff. `null` = all */
    val only: List<Int>? = null,
    /** Atlas traits. Only reaches those who have one of them. For servants, [only] already has the answer. */
    val needs: List<String> = emptyList(),
    /** Atlas traits. Doesn't reach those who have one of them. */
    val forbids: List<String> = emptyList(),
    /** Only reaches those whose share of HP is between these two */
    val needsHp: List<Double> = emptyList(),
    /** The rest is as in [Buff] */
    val whileHas: List<String> = emptyList(),
    val whileHp: List<Double> = emptyList(),
    /** By level */
    private val hpScale: List<List<Double>> = emptyList(),
    val perState: List<String> = emptyList(),
    val marks: List<String> = emptyList(),
    /** Of all who could get it, only the first one does */
    val onlyFirst: Boolean = false,
    /** Only for NPs, by Overcharge. If there are some, they count instead of those by level. */
    private val overchargedValues: List<Double> = emptyList(),
    private val overchargedChance: List<Double> = emptyList(),
    private val overchargedTimes: List<Int> = emptyList(),
) {
    @Serializable
    enum class Target {
        /** The servant who uses the skill */
        @SerialName("self")
        SELF,

        /** The ally whom the player picks */
        @SerialName("one_ally")
        ONE_ALLY,

        /** Those in front */
        @SerialName("all_allies")
        ALL_ALLIES,

        /** Everybody in front but the user */
        @SerialName("other_allies")
        OTHER_ALLIES,

        /** Everybody in front but the ally whom the player picks */
        @SerialName("not_one_ally")
        NOT_ONE_ALLY,

        @SerialName("one_enemy")
        ONE_ENEMY,

        @SerialName("all_enemies")
        ALL_ENEMIES,
    }

    val kind get() = BuffKind.entries.firstOrNull { it.name == type } ?: BuffKind.OTHER

    /** @param level of the skill or NP */
    fun value(level: Int = SkillInfo.MAX_LEVEL, overcharge: Int = 1) = when {
        overchargedValues.isNotEmpty() -> overchargedValues.atLevel(overcharge)
        values.isNotEmpty() -> values.atLevel(level)
        else -> value
    }

    /** 0 if the effect only comes with a higher level of the skill */
    fun chance(level: Int = SkillInfo.MAX_LEVEL, overcharge: Int = 1) =
        if (overchargedChance.isEmpty()) chance.atLevel(level) else overchargedChance.atLevel(overcharge)

    fun times(overcharge: Int = 1) = if (overchargedTimes.isEmpty()) times else overchargedTimes.atLevel(overcharge)

    /** Whether the effect doesn't pass over [unit]. Traits of enemies aren't known, so they count as having none. */
    fun reaches(unit: BattleUnit): Boolean {
        val fits = if (unit is AllyState) only == null || unit.servant.id in only else needs.isEmpty()

        return (fits || unit.countMarks(needs) > 0) && unit.countMarks(forbids) == 0
    }

    /** What the one who is reached carries afterwards, as far as the model or another buff looks at it */
    fun toBuff(level: Int = SkillInfo.MAX_LEVEL, overcharge: Int = 1): Buff {
        val turns = turns?.toDouble() ?: -1.0
        if (kind == BuffKind.OTHER) {
            return Buff(
                kind = kind,
                value = value(level, overcharge),
                turns = turns,
                times = times(overcharge),
                type = type,
                hasSubEffects = hasSubEffects,
                marks = marks,
            )
        }

        return Buff(
            kind = kind,
            value = value(level, overcharge),
            turns = turns,
            times = times(overcharge),
            hasSubEffects = hasSubEffects,
            whileHas = whileHas,
            whileHp = whileHp,
            hpScale = if (hpScale.isEmpty()) emptyList() else hpScale.atLevel(level),
            perState = perState,
            versus = versus,
            versusAll = versusAll,
            card = card,
            on = on,
            marks = marks,
        )
    }
}

/** Lists by level have a single entry if all levels are the same. */
private fun <T> List<T>.atLevel(level: Int) = this[level.coerceAtMost(size) - 1]

private fun Map<Int, List<Float>>.toVector(size: Int, level: Int) = FloatArray(size) { this[it]?.atLevel(level) ?: 0f }

/** A buff that is there from the start of the battle: from a passive or a Craft Essence. */
@Serializable
class StartingBuff(
    private val target: Target = Target.SELF,
    /** If not empty, only servants with these [ServantInfo.id] get it */
    private val only: List<Int> = emptyList(),
    val buff: Buff,
) {
    @Serializable
    enum class Target { SELF, ALL_ALLIES, OTHER_ALLIES }

    fun reaches(servant: ServantInfo, isOwner: Boolean) = (only.isEmpty() || servant.id in only) && when (target) {
        Target.SELF -> isOwner
        Target.ALL_ALLIES -> true
        Target.OTHER_ALLIES -> !isOwner
    }
}

/**
 * What everybody carries when the battle starts.
 *
 * @param party the servants and their Craft Essences, those in reserve too
 */
fun startingBuffs(party: List<Pair<ServantInfo, CraftEssenceInfo?>>): List<List<Buff>> {
    val passives = party.map { (servant, _) -> servant.passives }
    val craftEssences = party.map { (_, craftEssence) -> craftEssence?.effects.orEmpty() }

    return party.mapIndexed { member, (servant, _) ->
        (passives.withIndex() + craftEssences.withIndex()).flatMap { (owner, buffs) ->
            buffs.filter { it.reaches(servant, isOwner = owner == member) }.map { it.buff.copy(isInnate = true) }
        }
    }
}
