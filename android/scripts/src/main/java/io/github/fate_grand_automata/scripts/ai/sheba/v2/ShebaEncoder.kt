package io.github.fate_grand_automata.scripts.ai.sheba.v2

import io.github.fate_grand_automata.scripts.ai.sheba.growth
import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedCraftEssence
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import kotlin.math.ln
import kotlin.math.min

/** @param classId `null` = not known. @param hp of all bars. @param isBoss whether it has more than one */
class ShebaEnemy(val classId: Int?, val hp: Int, val isBoss: Boolean)

/** The waves as the game has them */
class ShebaBattle(val waves: List<List<ShebaEnemy>>) {
    companion object {
        fun of(battle: StoryBattle) = ShebaBattle(
            battle.waves.map { wave ->
                (wave.front.values + wave.reserve).map {
                    ShebaEnemy(CLASS_IDS[it.className], it.totalHp, it.breakBars.isNotEmpty())
                }
            },
        )

        /** Here a wave of more than three enemies is several waves. */
        fun of(quest: DeckQuest) = ShebaBattle(
            quest.waves.map { wave ->
                wave.map { ShebaEnemy(CLASS_IDS[it.className], it.totalHp, it.bars.isNotEmpty()) }
            },
        )

        /** Atlas Academy's numbers of the classes that enemies have in the data of the app */
        private val CLASS_IDS = mapOf(
            "saber" to 1,
            "archer" to 2,
            "lancer" to 3,
            "rider" to 4,
            "caster" to 5,
            "assassin" to 6,
            "berserker" to 7,
            "shielder" to 8,
            "ruler" to 9,
            "alterEgo" to 10,
            "avenger" to 11,
            "demonGodPillar" to 12,
            "beastII" to 20,
            "beastI" to 22,
            "moonCancer" to 23,
            "foreigner" to 25,
            "beastIIIL" to 26,
            "pretender" to 28,
        )
    }
}

/** One copy of a Craft Essence. @param level 1 if it isn't known */
data class ShebaCe(val number: Int, val isFull: Boolean, val level: Int) {
    companion object {
        /** As many copies as a party can wear. Only the level of the best one is known. */
        fun of(own: OwnedCraftEssence) = listOf(true to own.fullCopies, false to own.copies - own.fullCopies)
            .flatMap { (isFull, count) -> List(min(count, OWN_PLACES)) { isFull } }
            .mapIndexed { i, isFull -> ShebaCe(own.number, isFull, if (i == 0) own.level else 1) }
    }
}

/**
 * Whom and what the model can pick from.
 *
 * @param mysticCodes keys of [MysticCodeBook]
 * @param limit what the party may cost
 */
class ShebaChoices(
    val servants: List<OwnedServant>,
    val friends: List<StoryFriend>,
    val craftEssences: List<ShebaCe>,
    val mysticCodes: List<String>,
    val limit: Int,
)

/**
 * Turns the choices for a battle into the inputs of [ShebaNet], by the formulas in section 2 of `docs/MODELS_V2_V3_IO_SPEC.md`.
 *
 * @param idOf the number of a Craft Essence at Atlas Academy, by its collection number
 */
class ShebaEncoder(private val tables: ShebaTables, private val idOf: (craftEssence: Int) -> Int?) {
    fun knows(servant: Int) = tables.servant(servant) != null

    fun knows(ce: ShebaCe) = rowOf(ce) != null

    fun knowsMysticCode(key: String) = codeOf(key) != null

    fun costOf(servant: OwnedServant) = known(servant.number).cost

    fun costOf(ce: ShebaCe) = checkNotNull(rowOf(ce)).cost

    private fun known(servant: Int) = checkNotNull(tables.servant(servant))

    private fun rowOf(ce: ShebaCe) = idOf(ce.number)?.let(tables::craftEssence)

    private fun codeOf(key: String) = idOfMysticCode(key)?.let(tables::mysticCode)

    /** @param choices only those that the encoder knows */
    fun encode(battle: ShebaBattle, choices: ShebaChoices): ShebaInputs {
        val own = choices.servants.map { known(it.number) }
        val guests = choices.friends.map { known(it.servant) }
        val everybody = own + guests
        val enemies = battle.waves.flatten()
        val rows = choices.servants.zip(own) { servant, known ->
            known.row(
                DeckGrowth(
                    servant.level,
                    servant.np,
                    servant.skills,
                    append2 = servant.appends.getOrElse(1) { 0 },
                    append5 = servant.appends.getOrElse(4) { 0 },
                ),
                atkFous = servant.details?.fouAtk ?: 0,
                hpFous = servant.details?.fouHp ?: 0,
                enemies,
                isFriend = false,
            )
        } + choices.friends.zip(guests) { friend, known ->
            known.row(friend.growth.copy(append2 = FRIEND_APPEND), FRIEND_FOUS, FRIEND_FOUS, enemies, isFriend = true)
        }
        val ces = choices.craftEssences.map { checkNotNull(rowOf(it)) }

        return mapOf(
            "stage" to stage(battle, choices.limit),
            "svt_feats" to (rows + floatArrayOf(0f, 1f).copyOf(SERVANT_SIZE)).toTypedArray(),
            "svt_cno" to (everybody.map { it.number % NUMBERS } + 0L).toLongArray(),
            "svt_cost" to (own.map { it.cost.toLong() } + List(guests.size + 1) { 0L }).toLongArray(),
            "svt_is_friend" to BooleanArray(everybody.size + 1) { it in own.size until everybody.size },
            "svt_is_empty" to BooleanArray(everybody.size + 1) { it == everybody.size },
            "ce_feats" to (
                choices.craftEssences.zip(ces, ::row) + floatArrayOf(1f).copyOf(CE_SIZE)
                ).toTypedArray(),
            "ce_cost" to (ces.map { it.cost.toLong() } + 0L).toLongArray(),
            "ce_is_empty" to BooleanArray(ces.size + 1) { it == ces.size },
            // The level is not read. It would be the first number
            "mc_feats" to choices.mysticCodes.map { key ->
                (listOf(0f) + checkNotNull(codeOf(key))).toFloatArray().copyOf(MYSTIC_CODE_SIZE)
            }.toTypedArray(),
            "mc_ids" to choices.mysticCodes.map { checkNotNull(idOfMysticCode(it)) % NUMBERS }.toLongArray(),
            "cost_limit" to longArrayOf(choices.limit.toLong()),
            "places" to longArrayOf(min(own.size, OWN_PLACES) + 1L),
            "friend_allowed" to booleanArrayOf(true),
        )
    }

    /** The contract always has a friend, and room for five own servants. */
    private fun stage(battle: ShebaBattle, limit: Int): FloatArray {
        val enemies = battle.waves.flatten()
        val total = enemies.sumOf { it.hp.toDouble() }
        val row = FloatArray(STAGE_SIZE)
        row[0] = battle.waves.size / 3f
        row[1] = logOf(total)
        row[2] = logOf(enemies.maxOf { it.hp }.toDouble())
        row[3] = if (enemies.any { it.isBoss }) 1f else 0f
        row[4] = 1f
        row[5] = 1f
        row[6] = limit / COST_SCALE.toFloat()
        row[7] = enemies.size / 9f
        battle.waves.take(3).forEachIndexed { i, wave ->
            row[8 + 2 * i] = wave.size / 3f
            row[9 + 2 * i] = logOf(wave.sumOf { it.hp.toDouble() })
        }
        enemies.forEach { row[14 + tables.bucket(it.classId)] += (it.hp / total).toFloat() }

        return row
    }

    private fun logOf(hp: Double) = (ln(1 + hp) / 16).toFloat()

    private fun ShebaTables.Servant.row(
        growth: DeckGrowth,
        atkFous: Int,
        hpFous: Int,
        enemies: List<ShebaEnemy>,
        isFriend: Boolean,
    ): FloatArray {
        val total = enemies.sumOf { it.hp.toDouble() }
        fun stat(first: Int, last: Int, fous: Int) =
            ((first + (last - first) * growth.level.toDouble() / lvMax + fous) / 15_000).toFloat()
        fun against(factor: (enemy: Int?) -> Double) =
            (enemies.sumOf { factor(it.classId) * it.hp } / total / 2).toFloat()
        val color = profile[0].toInt()

        return floatArrayOf(
            if (isFriend) 1f else 0f,
            0f,
            if (isFriend) 0f else cost / 16f,
            rarity / 5f,
            growth.level / 120f,
            stat(atkBase, atkMax, atkFous),
            stat(hpBase, hpMax, hpFous),
            growth.np / 5f,
            *FloatArray(3) { growth.skills[it] / 10f },
            growth.append2 / 10f,
            growth.append5 / 10f,
            *FloatArray(3) { if (it == color) 1f else 0f },
            *profile.subList(1, 4).toFloatArray(),
            against { tables.relation(classId, it) },
            against { tables.relation(it, classId) },
            *profile.subList(4, 6).toFloatArray(),
            // The gauge that the Craft Essence of a friend starts with. The support list doesn't tell, and the table has only zeros
            0f,
        )
    }

    private fun row(ce: ShebaCe, known: ShebaTables.CraftEssence) = floatArrayOf(
        0f,
        known.cost / 12f,
        known.rarity / 5f,
        if (ce.isFull) 1f else 0f,
        ce.level / 100f,
        known.atkMax / 2400f,
        known.hpMax / 3000f,
        *known.profile.toFloatArray(),
    )

    companion object {
        /** What the model gets the limit of the cost in parts of. If the limit isn't known, it is this one, about the highest there is. */
        const val COST_SCALE = 115

        private const val STAGE_SIZE = 36
        private const val SERVANT_SIZE = 24
        private const val CE_SIZE = 10
        private const val MYSTIC_CODE_SIZE = 8
        private const val NUMBERS = 512L

        /** All friends had these in the training of the model, and the support list doesn't show them. */
        private const val FRIEND_FOUS = 1000
        private const val FRIEND_APPEND = 10

        /** Atlas Academy's numbers of the Mystic Codes that have a name in [MysticCodeBook]. The others have it in their key. */
        private val MYSTIC_CODES = mapOf(
            "chaldea" to 1,
            "combat_uniform" to 20,
            "mages_association" to 30,
            "atlas_academy" to 40,
            "arctic" to 110,
            "decisive_battle" to 210,
            "normal_chaldea" to 440,
        )

        fun idOfMysticCode(key: String) = MYSTIC_CODES[key] ?: key.removePrefix(MysticCodeBook.OTHER).toIntOrNull()
    }
}

/** For own servants, besides the friend */
internal const val OWN_PLACES = 5
