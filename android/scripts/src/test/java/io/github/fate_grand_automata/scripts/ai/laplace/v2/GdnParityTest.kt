package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AllyState
import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.ai.EnemyState
import io.github.fate_grand_automata.scripts.ai.HandCard
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.double
import org.junit.jupiter.api.assertAll
import java.io.File
import java.security.MessageDigest
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * The model gets the numbers here that it has learned from, and answers the same. The battles are from the engine Chaldeas, by
 * `scripts/export_laplace_v2_cases.py`, which has to run again after a change of the model.
 */
class GdnParityTest {
    private val suite = Json.decodeFromString<Suite>(File("src/test/resources/ai/laplace_v2_cases.json").readText())
    private val encoder = GdnEncoder(GDN_TABLES)

    @Test
    fun `the cases are of this model`() {
        val hash = MessageDigest.getInstance("SHA-256").digest(GDN_MODEL.readBytes())

        assertEquals(suite.model, hash.joinToString("") { "%02x".format(it) })
        assertTrue(suite.battles.size >= 5)
    }

    @Test
    fun `it gets the numbers of the engine`() = assertAll(
        suite.battles.flatMapIndexed { b, battle -> battle.mapIndexed { s, step -> Triple(b, s, step) } }
            .flatMap { (b, s, step) ->
                val input = encoder.encode(step.state.toState(), step.state.isFirstSkill).byName()
                assertEquals(step.inputs.keys, input.keys)

                step.inputs.map { (name, wanted) ->
                    {
                        val wrong = wanted.map { it.booleanOrNull?.let { yes -> if (yes) 1.0 else 0.0 } ?: it.double }
                            .zip(input.getValue(name)).withIndex()
                            .filter { (_, both) -> abs(both.first - both.second) > EXACT }
                        assertEquals(emptyList(), wrong, "battle $b, step $s, $name (wanted, is)")
                    }
                }
            },
    )

    /** One question after the other, so what it remembers has to agree as well. */
    @Test
    fun `it answers as in the engine`() = GdnNet(GDN_MODEL.readBytes()).use { net ->
        for ((b, battle) in suite.battles.withIndex()) {
            var memory = FloatArray(GdnNet.MEMORY)
            for ((s, step) in battle.withIndex()) {
                val answer = net.ask(encoder.encode(step.state.toState(), step.state.isFirstSkill), memory)
                assertEquals(step.action, step.legal.maxBy { answer.logits[it] }, "battle $b, step $s")
                assertEquals(step.win, answer.win, 1e-2f, "battle $b, step $s")
                memory = answer.memory
            }
        }
    }

    private fun GdnInput.byName() = mapOf(
        "global" to global.map { it.toDouble() },
        "unit_numbers" to numbers.map { it.toDouble() },
        "unit_class" to classes.map { it.toDouble() },
        "unit_attribute" to attributes.map { it.toDouble() },
        "unit_exists" to exists.map { if (it) 1.0 else 0.0 },
        "unit_effects" to effects.map { it.toDouble() },
        "buffs" to buffs.map { it.toDouble() },
        "buff_amount" to amounts.map { it.toDouble() },
        "buff_marks" to marks.map { it.toDouble() },
        "who" to who.map { it.toDouble() },
        "master" to master.map { it.toDouble() },
        "owner" to owner.map { it.toDouble() },
        "color" to color.map { it.toDouble() },
        "np_color" to npColor.map { it.toDouble() },
        "card" to card.map { it.toDouble() },
    )

    @Serializable
    private class Suite(val model: String, val battles: List<List<Step>>)

    @Serializable
    private class Step(
        val state: Seen,
        val action: Int,
        val win: Float,
        val legal: List<Int>,
        val inputs: Map<String, List<JsonPrimitive>>,
    )

    @Serializable
    private class Seen(
        val wave: Int,
        @SerialName("wave_turn") val waveTurn: Int,
        val turn: Int,
        val target: Int,
        @SerialName("enemies_left") val enemiesLeft: Int,
        @SerialName("first_skill") val isFirstSkill: Boolean,
        val spells: Int,
        @SerialName("cards_left") val cardsLeft: Int,
        @SerialName("mystic_code") val mysticCode: Int,
        @SerialName("master_cooldowns") val masterCooldowns: List<Int>,
        @SerialName("master_ready") val masterReady: List<Int>,
        val front: List<Ally?>,
        val reserve: List<Ally>,
        val enemies: List<Enemy?>,
        val later: List<List<Enemy?>>,
        val hand: List<Card>,
    ) {
        fun toState() = AiBattleState(
            front = front.map { it?.toState() },
            reserve = reserve.map { it.toState() },
            enemies = enemies.map { it?.toState() },
            target = target,
            hand = hand.map { HandCard(it.slot, cards[it.card], it.stars) },
            turn = turn,
            wave = wave,
            waves = wave + later.size,
            mysticCode = GDN_SERVANTS.mysticCodes.values.single { GDN_TABLES.names.mysticCodes[it.name] == mysticCode },
            // Those that the quest forbids are never ready in the app
            masterCooldowns = masterCooldowns.zip(masterReady) { n, ready -> if (n == 0 && ready == 0) 99 else n },
            enemiesLeft = enemiesLeft,
            commandSpells = spells,
            waveTurn = waveTurn,
            cardsLeft = cardsLeft,
            later = later.map { wave -> wave.map { it?.toState() } },
        )
    }

    @Serializable
    private class Ally(
        val id: Int,
        val level: Int,
        val hp: Int,
        @SerialName("max_hp") val maxHp: Int,
        val atk: Int,
        val np: Double,
        val cooldowns: List<Int>,
        @SerialName("skill_levels") val skillLevels: List<Int>,
        @SerialName("np_level") val npLevel: Int,
        val buffs: List<Carried>,
    ) {
        fun toState() = AllyState(
            servant = GDN_SERVANTS.servants.first { it.id == id },
            hp = hp,
            np = np,
            cooldowns = cooldowns,
            buffs = INNATE + buffs.map { it.toBuff() }.asReversed(),
            npLevel = npLevel,
            skillLevels = skillLevels,
            // The app has it without buffs
            maxHp = maxHp - buffs.filter { it.name == "MAX_HP_UP" }.sumOf { it.value }.toInt(),
            atk = atk,
            level = level,
        )
    }

    @Serializable
    private class Enemy(
        @SerialName("class") val classId: Int,
        val attribute: Int,
        val level: Int,
        val hp: Int,
        @SerialName("max_hp") val maxHp: Int,
        val atk: Int,
        val charge: Int,
        @SerialName("max_charge") val maxCharge: Int,
        @SerialName("np_all") val isNpAoe: Boolean,
        val breaks: Int,
        val crit: Double,
        val buffs: List<Carried>,
    ) {
        fun toState() = EnemyState(
            className = CLASSES.getValue(classId),
            hp = hp,
            maxHp = maxHp - buffs.filter { it.name == "MAX_HP_UP" }.sumOf { it.value }.toInt(),
            charge = charge,
            maxCharge = maxCharge,
            buffs = INNATE + buffs.map { it.toBuff() }.asReversed(),
            attribute = listOf("", "human", "sky", "earth", "star", "beast").getOrElse(attribute) { "void" },
            atk = atk,
            breakBars = List(breaks) { 1 },
            npAoe = isNpAoe,
            critRate = crit,
            level = level,
        )
    }

    @Serializable
    private class Card(val slot: Int, val card: Int, val stars: Int)

    @Serializable
    private class Carried(val name: String, val value: Double, val turns: Double, val times: Int?) {
        fun toBuff(): Buff {
            val kind = BuffKind.entries.find { it.name == name } ?: BuffKind.OTHER

            return Buff(kind, value, turns, times, type = if (kind == BuffKind.OTHER) name else "")
        }
    }

    private companion object {
        /** The cases have five decimals. */
        const val EXACT = 2e-5

        /** Nobody is to count it: the engine doesn't show those either. */
        val INNATE = listOf(Buff(BuffKind.ATK_UP, 0.1, isInnate = true))

        val cards = listOf(CardTypeEnum.Unknown, CardTypeEnum.Arts, CardTypeEnum.Buster, CardTypeEnum.Quick)

        val CLASSES = mapOf(
            0 to "unknown", 1 to "saber", 2 to "archer", 3 to "lancer", 4 to "rider", 5 to "caster", 6 to "assassin",
            7 to "berserker", 8 to "shielder", 9 to "ruler", 10 to "alterEgo", 11 to "avenger", 23 to "moonCancer",
            25 to "foreigner", 28 to "pretender", 33 to "beast",
        )
    }
}

private val ASSETS = File("../app/src/main/assets")
internal val GDN_MODEL = File(ASSETS, GdnLaplace.BUNDLED_MODEL)
internal val GDN_SERVANTS by lazy { ServantTables.parse(File(ASSETS, "ai/fgo_android_tables.json").readText()) }
internal val GDN_FILES = io.github.fate_grand_automata.scripts.ai.NetFiles({ File(ASSETS, it).inputStream() })
internal val GDN_TABLES by lazy { GdnTables.read(GDN_FILES) }
