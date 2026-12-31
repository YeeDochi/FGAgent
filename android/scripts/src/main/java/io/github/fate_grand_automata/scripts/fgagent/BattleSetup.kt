package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AppendSkills
import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.CraftEssenceInfo
import io.github.fate_grand_automata.scripts.ai.EnemyCast
import io.github.fate_grand_automata.scripts.ai.MysticCodeInfo
import io.github.fate_grand_automata.scripts.ai.ServantInfo
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.SkillInfo
import io.github.fate_grand_automata.scripts.ai.startingBuffs
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive

/** The [BattleSetup] can't be used. The message is for the user. */
class BattleSetupException(message: String, cause: Exception? = null) : Exception(message, cause)

/**
 * What the battle screen doesn't show. Whoever picks the party for a battle fills this in.
 *
 * As JSON it has the same names as the config of the harness in FGAgent, so a `harness_config.json` works here too.
 */
@Serializable
data class BattleSetup(
    /**
     * The front line from the left, then the reserve. Collection numbers, nicknames or English names, see
     * [ServantTables.find].
     */
    val party: List<String>,
    @SerialName("np_levels") val npLevels: List<Int> = emptyList(),
    /** Levels of the three skills of each servant. Level 10 if it isn't given. */
    @SerialName("skill_levels") val skillLevels: List<List<Int>> = emptyList(),
    /** Levels of the second append skill, which gives NP at the start. 0 = locked, or not known as with a support. */
    val append2: List<Int> = emptyList(),
    /** The same for the fifth one, which shortens the first cooldowns */
    val append5: List<Int> = emptyList(),
    /** Collection numbers of the command codes on the five cards of each servant, 0 = none. Empty if they aren't known. */
    val codes: List<List<Int>> = emptyList(),
    /**
     * How many Rank Up quests each servant has done for the three skills, then for the Noble Phantasm. Empty if that isn't known, as
     * with a support: then as many as there are in Korea.
     */
    @SerialName("rank_ups") val rankUps: List<List<Int>> = emptyList(),
    /**
     * Of the servants, as on the party screen. 0 = not known, as in the next two. None of them is in the JSON: later, the servants can
     * have grown or have another Craft Essence.
     */
    @Transient val levels: List<Int> = emptyList(),
    /** With Fous and the Craft Essence */
    @Transient val hp: List<Int> = emptyList(),
    @Transient val atk: List<Int> = emptyList(),
    /** Keys of [ServantTables.craftEssences], "" = none or one that isn't in there */
    val ces: List<String> = emptyList(),
    /** Key of [ServantTables.mysticCodes]. Without one, no master skill is used. */
    @SerialName("mystic_code") val mysticCode: String = "",
    /** From the left. Waves and enemies that aren't in here are played by what the screen shows. */
    val waves: List<List<Enemy>> = emptyList(),
    /** Atlas traits of the battlefield, e.g. "fieldSunlight" */
    val field: Set<String> = emptySet(),
    /**
     * Name in [party] -> "s1" to "s3" -> number of the option, or a whole [SkillChoice]. Those that aren't in here come
     * from [SkillChoice.of].
     */
    @SerialName("choice_skills") val choiceSkills: Map<String, JsonObject> = emptyMap(),
    /** Some story quests forbid Order Change */
    @SerialName("order_change") val orderChange: Boolean = true,
    @SerialName("max_turns") val maxTurns: Int = 50,
) {
    @Serializable
    data class Enemy(
        val name: String = "",
        /** Atlas name, e.g. "moonCancer" */
        @SerialName("class_name") val className: String = "",
        /** Of the first HP bar */
        @SerialName("max_hp") val maxHp: Int,
        @SerialName("charge_max") val maxCharge: Int = 3,
        /** HP of the other bars, in the order in which they appear */
        @SerialName("break_bars") val breakBars: List<Int> = emptyList(),
        // The rest is only known for battles of the story. Otherwise it is what the simulator takes for granted.
        val atk: Int = 10_000,
        /** Atlas name, e.g. "sky". `null` = neutral */
        val attribute: String? = null,
        @SerialName("np_aoe") val isNpAoe: Boolean = false,
        /** 3.0 = 300% */
        @SerialName("np_mult") val npMult: Double = 3.0,
        /** In one turn */
        @SerialName("max_actions") val maxActions: Int = 1,
        /** 0.1 = 10% */
        @SerialName("crit_rate") val critRate: Double = 0.0,
        @SerialName("skill_count") val skillCount: Int = 0,
        /** From its passive skills */
        val buffs: List<Buff> = emptyList(),
        /** What its skills and its Noble Phantasm can leave on somebody */
        val casts: List<EnemyCast> = emptyList(),
    ) {
        /** Of all bars */
        internal val totalHp get() = maxHp + breakBars.sum()

        /** What has to agree for two enemies to count as the same one. This is `_facts` in `story_battles.py`. */
        internal fun facts() = listOf(className, maxHp, maxCharge, breakBars)
    }

    /**
     * The same quest with the party that the party screen shows.
     *
     * Where the screen doesn't show for certain who it is, it is the servant of this party, but only if nobody else is
     * different. A support who can't be told is [BattlePlan.UNKNOWN] in [cards], and stays that.
     *
     * @param levels by position in the party. What isn't in there stays as it is if this party has the servant too. Only the level,
     * HP and ATK do not: the servant can have grown since, or have another Craft Essence.
     */
    fun with(cards: PartyCards, levels: Map<Int, ServantLevels>, tables: ServantTables): BattleSetup {
        val seen = cards.members.map { it.servant }
        val isSameParty = party.isNotEmpty() &&
            (
                seen.all { it == null } ||
                    (
                        seen.size == party.size && seen.zip(party).all { (new, old) ->
                            new == null || new == BattlePlan.UNKNOWN || tables.isSame(new, old)
                        }
                        )
                )
        val old = party.indices.toMutableList()
        val from: List<Int?> = if (isSameParty) {
            old.map { place -> place.takeIf { seen.getOrNull(it) != BattlePlan.UNKNOWN } }
        } else {
            seen.map { new -> old.firstOrNull { new != null && tables.isSame(new, party[it]) }?.also { old -= it } }
        }
        // The spelling of this one, because the choices of skills are listed by it
        val names = from.mapIndexed { i, place -> place?.let { party[it] } ?: seen[i] ?: BattlePlan.UNKNOWN }

        return arranged(from, names).let { new ->
            new.copy(
                npLevels = names.indices.map { levels[it]?.np ?: new.npLevels[it] },
                skillLevels = names.indices.map { levels[it]?.skills ?: new.skillLevels[it] },
                append2 = names.indices.map { levels[it]?.append2 ?: new.append2[it] },
                append5 = names.indices.map { levels[it]?.append5 ?: new.append5[it] },
                codes = names.indices.map { levels[it]?.codes ?: new.codes[it] },
                rankUps = names.indices.map { levels[it]?.rankUps ?: new.rankUps[it] },
                levels = names.indices.map { levels[it]?.level ?: 0 },
                hp = names.indices.map { levels[it]?.hp ?: 0 },
                atk = names.indices.map { levels[it]?.atk ?: 0 },
                ces = if (isSameParty &&
                    seen.all { it == null }
                ) {
                    new.ces
                } else {
                    cards.members.map { it.craftEssence.orEmpty() }
                },
                mysticCode = cards.mysticCode ?: mysticCode,
            )
        }
    }

    /**
     * This party with the servants of a battle in front, after some have fallen or were exchanged.
     *
     * @param front by slot, `null` where it isn't certain who it is
     * @param support slot of the support, if one is in front. It is another one in almost every battle, so nobody is taken for
     * the one of this party: it is who [front] says, or [BattlePlan.UNKNOWN].
     * @return `null` if one of them isn't in this party
     */
    fun withFront(front: List<String?>, tables: ServantTables, support: Int? = null): BattleSetup? {
        if (support != null && support in party.indices) {
            val friend = front[support]
            if (friend == null || party.none { tables.looksLike(friend, it) }) {
                val others = front.mapIndexed { slot, name -> name.takeIf { slot != support } }

                return withSupport(support, friend ?: BattlePlan.UNKNOWN).withFront(others, tables)
            }
        }
        val left = party.indices.toMutableList()
        val known = front.map { name ->
            name?.let { left.firstOrNull { tables.looksLike(name, party[it]) } ?: return null }?.also { left -= it }
        }
        // Everybody else is most likely where they were in the beginning
        val slots = known.withIndex().map { (slot, member) -> member ?: slot.takeIf { left.remove(it) } }
        val order = slots.mapNotNull { it ?: left.removeFirstOrNull() } + left

        return arranged(order, order.map { party[it] })
    }

    /**
     * This party with another support, for a quest that is repeated: the game shows no party screen then, only the list of
     * supports. Nothing is known about the new one but the name.
     *
     * @param front at the start of the battle, so that all others are where they were
     * @return `null` if it isn't just one place that is different
     */
    fun withNewSupport(front: List<String?>, tables: ServantTables): BattleSetup? {
        val new = front.withIndex().singleOrNull { (slot, name) ->
            name != null && party.getOrNull(slot)?.let { tables.looksLike(name, it) } != true
        } ?: return null
        if (new.index !in party.indices) return null

        return withSupport(new.index, new.value!!)
    }

    /**
     * This party without level, HP and ATK of the support, for a battle with another one who can be the same servant.
     *
     * @param slot of the support, `null` if it is somebody in the reserve. Nobody knows who, so all of them lose theirs.
     */
    fun withoutNumbersOfSupport(slot: Int?): BattleSetup {
        fun List<Int>.known() = mapIndexed { i, value -> if (i == slot || (slot == null && i >= FRONT)) 0 else value }

        return copy(levels = levels.known(), hp = hp.known(), atk = atk.known())
    }

    /** Nothing is known about the new one but the [name]. */
    private fun withSupport(place: Int, name: String) = arranged(
        party.indices.map { it.takeIf { it != place } },
        party.mapIndexed { i, old -> if (i == place) name else old },
    )

    /** @param from position in this party for each member of the new one */
    private fun arranged(from: List<Int?>, names: List<String>) = copy(
        party = names,
        npLevels = from.map { place -> place?.let { npLevels.getOrNull(it) } ?: 1 },
        skillLevels = from.map { place ->
            place?.let { skillLevels.getOrNull(it) }
                ?: List(SKILLS) { SkillInfo.MAX_LEVEL }
        },
        append2 = from.map { place -> place?.let { append2.getOrNull(it) } ?: 0 },
        append5 = from.map { place -> place?.let { append5.getOrNull(it) } ?: 0 },
        codes = from.map { place -> place?.let { codes.getOrNull(it) }.orEmpty() },
        rankUps = from.map { place -> place?.let { rankUps.getOrNull(it) }.orEmpty() },
        levels = from.map { place -> place?.let { levels.getOrNull(it) } ?: 0 },
        hp = from.map { place -> place?.let { hp.getOrNull(it) } ?: 0 },
        atk = from.map { place -> place?.let { atk.getOrNull(it) } ?: 0 },
        ces = from.map { place -> place?.let { ces.getOrNull(it) }.orEmpty() },
        choiceSkills = choiceSkills.filterKeys { it in names },
    )

    private fun ServantTables.isSame(one: String, other: String) =
        one == other || find(one)?.let { it.id == find(other)?.id } == true

    fun toJson() = json.encodeToString(serializer(), this)

    companion object {
        private const val SKILLS = 3
        private const val FRONT = 3
        private val json = Json {
            ignoreUnknownKeys = true
            isLenient = true
        }

        fun parse(text: String): BattleSetup = try {
            json.decodeFromString(serializer(), text)
        } catch (e: IllegalArgumentException) {
            throw BattleSetupException("The battle setup can't be read: ${e.message}")
        }

        internal fun choice(value: JsonElement): SkillChoice = json.decodeFromJsonElement(value)
    }
}

/** Mash has the same number in both of her forms. */
internal fun ServantTables.looksLike(one: String, other: String) =
    one == other || find(one)?.let { it.collectionNo == find(other)?.collectionNo } == true

/** A [BattleSetup] with everything that [ServantTables] knows about it. */
class BattlePlan(val setup: BattleSetup, tables: ServantTables) {
    class Member(
        /** As in [BattleSetup.party] */
        val name: String,
        val servant: ServantInfo,
        val npLevel: Int,
        val skillLevels: List<Int>,
        val craftEssence: CraftEssenceInfo?,
        /** By skill, 0-based */
        val choices: Map<Int, SkillChoice>,
        val startingBuffs: List<Buff>,
        /** In percent, from the Craft Essence and the second append skill */
        val startingNp: Double,
        /** How many skills per battle are ready a turn earlier, each only once */
        val reloads: Int,
        /** As in [BattleSetup.codes] */
        val codes: List<Int> = emptyList(),
        /** As on the party screen, `null` = not known. HP and ATK are with Fous and the Craft Essence. */
        val level: Int? = null,
        val hp: Int? = null,
        val atk: Int? = null,
    ) {
        /**
         * The code on the cards with this [color], `null` if it isn't known. The hand doesn't show which one of the same color it
         * is, so all of them have to have the same.
         */
        fun codeOn(color: CardTypeEnum) = codes.takeIf { it.size == servant.deck.size }
            ?.filterIndexed { i, _ -> servant.deck[i] == color }
            ?.distinct()?.singleOrNull()

        /** How many turns it takes until the skill is ready again */
        fun cooldown(skill: Int) = servant.skills.getOrNull(skill)?.cooldown(skillLevels[skill]) ?: UNKNOWN_COOLDOWN

        override fun toString() = name
    }

    val members: List<Member>
    val mysticCode: MysticCodeInfo?

    init {
        if (setup.party.size !in 1..PARTY_SIZE) {
            throw BattleSetupException("A party has 1 to $PARTY_SIZE servants, not ${setup.party.size}")
        }
        if (setup.waves.any { it.size !in 1..ENEMIES }) {
            throw BattleSetupException("A wave has 1 to $ENEMIES enemies")
        }
        (setup.choiceSkills.keys - setup.party.toSet()).firstOrNull()?.let {
            throw BattleSetupException("choice_skills: '$it' is not in the party (use the same spelling)")
        }

        val servants = setup.party.mapIndexed { i, name ->
            tables.find(name)?.after(setup.rankUps.getOrNull(i).orEmpty())
                ?: tables.standIn(name).takeIf { name == UNKNOWN || name.toIntOrNull() != null }
                ?: throw BattleSetupException("There is no servant called '$name'")
        }
        val craftEssences = servants.indices.map { i ->
            setup.ces.getOrNull(i)?.takeIf { it.isNotBlank() }?.let { key ->
                tables.craftEssences[key] ?: throw BattleSetupException("There is no Craft Essence called '$key'")
            }
        }
        val buffs = startingBuffs(servants.zip(craftEssences))

        members = servants.mapIndexed { i, servant ->
            Member(
                name = setup.party[i],
                servant = servant,
                npLevel = setup.npLevels.getOrElse(i) { 1 }.coerceIn(1, 5),
                skillLevels = List(SKILLS) { k ->
                    setup.skillLevels.getOrNull(i)?.getOrNull(k)?.coerceIn(1, MAX_SKILL_LEVEL) ?: MAX_SKILL_LEVEL
                },
                craftEssence = craftEssences[i],
                choices = choices(setup.party[i], servant),
                startingBuffs = buffs[i],
                startingNp = (craftEssences[i]?.np ?: 0).toDouble() + AppendSkills.startNp(setup.append2.level(i)),
                reloads = AppendSkills.reloads(setup.append5.level(i)),
                codes = setup.codes.getOrNull(i).orEmpty(),
                level = setup.levels.known(i),
                hp = setup.hp.known(i),
                atk = setup.atk.known(i),
            )
        }
        mysticCode = setup.mysticCode.takeIf { it.isNotBlank() }?.let { key ->
            tables.mysticCodes[key] ?: throw BattleSetupException("There is no Mystic Code called '$key'")
        }
    }

    private fun List<Int>.known(member: Int) = getOrNull(member)?.takeIf { it > 0 }

    private fun List<Int>.level(member: Int) = getOrElse(member) { 0 }.coerceIn(0, MAX_SKILL_LEVEL)

    private fun choices(name: String, servant: ServantInfo): Map<Int, SkillChoice> {
        val overrides = setup.choiceSkills[name].orEmpty()
        (overrides.keys - SKILL_KEYS).firstOrNull()?.let {
            throw BattleSetupException("choice_skills.$name: use s1, s2 or s3, not '$it'")
        }

        return SKILL_KEYS.withIndex().mapNotNull { (skill, key) ->
            val known = SkillChoice.of(servant.collectionNo, skill)
            val choice = when (val override = overrides[key]) {
                null -> known

                else -> try {
                    if (override is JsonObject) {
                        BattleSetup.choice(override)
                    } else {
                        requireNotNull(known) { "it is not a known skill with a choice" }
                            .copy(option = override.jsonPrimitive.int)
                    }
                } catch (e: IllegalArgumentException) {
                    throw BattleSetupException("choice_skills.$name.$key: ${e.message}")
                }
            }

            choice?.takeIf { it.kind != SkillChoice.Kind.none }?.let { skill to it }
        }.toMap()
    }

    companion object {
        /** Name of a servant who isn't known. They fight without skills. */
        const val UNKNOWN = "?"
        const val PARTY_SIZE = 6

        private const val ENEMIES = 3
        private const val SKILLS = 3
        private const val MAX_SKILL_LEVEL = 10
        private const val UNKNOWN_COOLDOWN = 5
        private val SKILL_KEYS = listOf("s1", "s2", "s3")

        /** Somebody whose skills aren't known, e.g. because they are new. They look average to the model. */
        private fun ServantTables.standIn(name: String): ServantInfo? = find("mash")?.run {
            ServantInfo(
                id = 0,
                collectionNo = 0,
                name = name,
                className = className,
                rarity = rarity,
                hp = hp,
                atk = atk,
                deck = deck,
                attribute = attribute,
                starWeight = starWeight,
                npGain = npGain,
                cardNpGain = cardNpGain,
                cardHits = cardHits,
                skills = emptyList(),
                nps = nps,
                passives = emptyList(),
            )
        }
    }
}
