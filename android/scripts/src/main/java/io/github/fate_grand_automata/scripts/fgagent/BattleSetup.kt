package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.CraftEssenceInfo
import io.github.fate_grand_automata.scripts.ai.MysticCodeInfo
import io.github.fate_grand_automata.scripts.ai.ServantInfo
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.SkillInfo
import io.github.fate_grand_automata.scripts.ai.startingBuffs
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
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
     * different.
     *
     * @param levels by position in the party. What isn't in there stays as it is if this party has the servant too.
     */
    fun with(cards: PartyCards, levels: Map<Int, ServantLevels>, tables: ServantTables): BattleSetup {
        val seen = cards.members.map { it.servant }
        val isSameParty = party.isNotEmpty() &&
            (
                seen.all { it == null } ||
                    (
                        seen.size == party.size && seen.zip(party).all { (new, old) ->
                            new == null || tables.isSame(new, old)
                        }
                        )
                )
        val old = party.indices.toMutableList()
        val from = if (isSameParty) {
            old
        } else {
            seen.map { new -> old.firstOrNull { new != null && tables.isSame(new, party[it]) }?.also { old -= it } }
        }
        // The spelling of this one, because the choices of skills are listed by it
        val names = from.mapIndexed { i, place -> place?.let { party[it] } ?: seen[i] ?: BattlePlan.UNKNOWN }

        return arranged(from, names).let { new ->
            new.copy(
                npLevels = names.indices.map { levels[it]?.np ?: new.npLevels[it] },
                skillLevels = names.indices.map { levels[it]?.skills ?: new.skillLevels[it] },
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
     * @return `null` if one of them isn't in this party
     */
    fun withFront(front: List<String?>, tables: ServantTables): BattleSetup? {
        val left = party.indices.toMutableList()
        val known = front.map { name ->
            name?.let { left.firstOrNull { tables.looksLike(name, party[it]) } ?: return null }?.also { left -= it }
        }
        // Everybody else is most likely where they were in the beginning
        val slots = known.withIndex().map { (slot, member) -> member ?: slot.takeIf { left.remove(it) } }
        val order = slots.mapNotNull { it ?: left.removeFirstOrNull() } + left

        return arranged(order, order.map { party[it] })
    }

    /** @param from position in this party for each member of the new one */
    private fun arranged(from: List<Int?>, names: List<String>) = copy(
        party = names,
        npLevels = from.map { place -> place?.let { npLevels.getOrNull(it) } ?: 1 },
        skillLevels = from.map { place ->
            place?.let { skillLevels.getOrNull(it) }
                ?: List(SKILLS) { SkillInfo.MAX_LEVEL }
        },
        ces = from.map { place -> place?.let { ces.getOrNull(it) }.orEmpty() },
        choiceSkills = choiceSkills.filterKeys { it in names },
    )

    private fun ServantTables.isSame(one: String, other: String) =
        one == other || find(one)?.let { it.id == find(other)?.id } == true

    /** Mash has the same number in both of her forms. */
    private fun ServantTables.looksLike(one: String, other: String) =
        one == other || find(one)?.let { it.collectionNo == find(other)?.collectionNo } == true

    fun toJson() = json.encodeToString(serializer(), this)

    companion object {
        private const val SKILLS = 3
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
    ) {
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

        val servants = setup.party.map { name ->
            tables.find(name)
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
            )
        }
        mysticCode = setup.mysticCode.takeIf { it.isNotBlank() }?.let { key ->
            tables.mysticCodes[key] ?: throw BattleSetupException("There is no Mystic Code called '$key'")
        }
    }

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
