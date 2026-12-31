package io.github.fate_grand_automata.scripts.ai.laplace.v2

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.AllyState
import io.github.fate_grand_automata.scripts.ai.EnemyState
import io.github.fate_grand_automata.scripts.ai.HandCard
import io.github.fate_grand_automata.scripts.ai.legalActions
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import org.junit.jupiter.api.AfterEach
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotEquals
import kotlin.test.assertTrue

class GdnLaplaceTest {
    private val laplace = GdnLaplace(GDN_FILES).apply { prepare() }

    private fun ally(id: Int, np: Double = 0.0) = GDN_SERVANTS.servants.first { it.id == id }
        .let { AllyState(it, it.hp, np, List(3) { 5 }, buffs = emptyList(), level = 80) }

    private val battle = AiBattleState(
        front = listOf(ally(100200, np = 100.0), ally(100700), ally(800100)),
        reserve = listOf(ally(100100)),
        enemies = List(3) { EnemyState("lancer", hp = 20_000, maxHp = 20_000, charge = 0, maxCharge = 3) },
        target = 0,
        hand = listOf(0, 1, 2, 0, 1).map { HandCard(it, CardTypeEnum.Buster, stars = 0) },
        turn = 1,
        wave = 1,
        waves = 1,
        mysticCode = GDN_SERVANTS.mysticCodes.getValue("combat_uniform"),
        masterCooldowns = listOf(0, 0, 0),
        commandSpells = 3,
        waveTurn = 1,
        cardsLeft = 10,
    )

    private fun AiBattleState.cards() = legalActions().filter { GdnActions.slotOf(it) != null }

    private fun ask(state: AiBattleState, legal: List<AiAction> = state.legalActions()) =
        laplace.act(state, legal).action

    /** All three cards, as the harness asks for them */
    private fun attack(state: AiBattleState): List<AiAction> {
        val picked = mutableListOf<AiAction>()
        var now = state
        repeat(3) {
            val action = ask(now, now.cards())
            picked += action
            val card = when (action) {
                is AiAction.CommandCard -> CommandCard.Face.list[action.handIdx]
                is AiAction.NoblePhantasm -> CommandCard.NP.list[action.servantIdx]
                else -> throw AssertionError("$action is no card")
            }
            now = now.copy(selected = now.selected + card)
        }

        return picked
    }

    @AfterEach
    fun close() = laplace.close()

    /** The numbers of the file that comes with the model */
    @Test
    fun `the chains of three cards`() {
        val lookup = File("../app/src/main/assets/ai/v2_gdn_lookup.json").readText()
        val chains = Regex(
            "\\[(\\d),(\\d),(\\d)]",
        ).findAll(lookup.substringAfter("\"triples\":").substringBefore("]]") + "]")
            .map { chain -> chain.groupValues.drop(1).map { it.toInt() } }.toList()

        assertEquals(336, chains.size)
        assertEquals(chains, GdnActions.CHAINS)
    }

    @Test
    fun `every action has its own number`() {
        val actions = (0..2).flatMap { a ->
            (0..2).flatMap { b ->
                (0..2).map { AiAction.ServantSkill(a, b, it) } + AiAction.MasterSkill(a, b) + AiAction.OrderChange(a, b)
            } + AiAction.Spell.entries.map { AiAction.CommandSpell(it, a) } + AiAction.SetTarget(a)
        }
        // With Order Change, the third skill has no other targets
        val numbers = actions.filterNot { it is AiAction.MasterSkill && it.skillIdx == 2 }
            .map { checkNotNull(GdnActions.numberOf(it, orderChangeSkill = 2)) }

        assertEquals(numbers.size, numbers.toSet().size)
        assertTrue(numbers.all { it in 336 until 456 })
        assertEquals(336 + 27 + 18 + 3, GdnActions.numberOf(AiAction.ServantSkill(1, 2, 1), null))
        assertEquals(417 + 18 + 6 + 1, GdnActions.numberOf(AiAction.OrderChange(2, 1), 2))
        assertEquals(444, GdnActions.numberOf(AiAction.CommandSpell(AiAction.Spell.FullHp, 0), null))
        assertEquals(449, GdnActions.numberOf(AiAction.CommandSpell(AiAction.Spell.NobleGauge, 2), null))
        assertEquals(452, GdnActions.numberOf(AiAction.SetTarget(2), null))
    }

    @Test
    fun `only what is legal`() {
        for (action in battle.legalActions()) {
            // Three cards belong together, so one alone can't be chosen
            if (GdnActions.slotOf(action) == null) assertEquals(action, ask(battle, listOf(action)))
        }
        assertEquals(3, attack(battle).distinct().size)
        assertFailsWith<IllegalArgumentException> { ask(battle, listOf(AiAction.CommandCard(0))) }
    }

    /** What was chosen for all three is not decided once more after the first one. */
    @Test
    fun `the cards of one attack belong together`() {
        val cards = attack(battle)
        val chain = cards.map { GdnActions.slotOf(it) }
        val best = GdnNet(GDN_MODEL.readBytes()).use { net ->
            val answer = net.ask(GdnEncoder(GDN_TABLES).encode(battle, isFirstSkill = true), FloatArray(GdnNet.MEMORY))
            val usable = battle.cards().map { GdnActions.slotOf(it) }
            GdnActions.CHAINS.withIndex().filter {
                usable.containsAll(it.value)
            }.maxBy { answer.logits[it.index] }.value
        }

        assertEquals(best, chain)
    }

    /** The harness asks for cards twice in a turn: before the card screen opens, and with what is on it. */
    @Test
    fun `an attack is only remembered once`() {
        fun nextTurn(before: () -> Unit): String {
            laplace.begin()
            before()
            attack(battle)
            return laplace.act(
                battle.copy(turn = 2, waveTurn = 2),
                battle.legalActions(),
            ).note.substringBefore(" ms").substringBeforeLast(",")
        }

        assertEquals(nextTurn { }, nextTurn { repeat(3) { ask(battle, battle.cards()) } })
    }

    @Test
    fun `it remembers the battle until the next one begins`() {
        fun note(state: AiBattleState) = laplace.act(state, state.legalActions()).note.substringBeforeLast(",")
        fun turn(n: Int) =
            battle.copy(turn = n, waveTurn = n, enemies = battle.enemies.map { it?.copy(charge = n % 4) })
        val later = turn(9)

        val fresh = note(later)
        laplace.begin()
        for (n in 1..8) attack(turn(n))
        val remembered = note(later)
        laplace.begin()

        assertNotEquals(fresh, remembered)
        assertEquals(fresh, note(later))
    }

    @Test
    fun `the first skill of a turn`() {
        val skill = AiAction.ServantSkill(0, 0, 0)
        val encoder = GdnEncoder(GDN_TABLES)
        fun win(isFirst: Boolean, memory: FloatArray) = GdnNet(GDN_MODEL.readBytes()).use {
            it.ask(encoder.encode(battle, isFirst), memory)
        }
        fun percent(answer: GdnAnswer) = "win %.0f%%".format(100 / (1 + kotlin.math.exp(-answer.win.toDouble())))

        val first = win(isFirst = true, FloatArray(GdnNet.MEMORY))
        assertContains(laplace.act(battle, listOf(skill)).note, percent(first))
        assertContains(laplace.act(battle, listOf(skill)).note, percent(win(isFirst = false, first.memory)))

        // One of the Mystic Code is none of them
        laplace.begin()
        laplace.act(battle, listOf(AiAction.MasterSkill(0, 0)))
        assertContains(laplace.act(battle, listOf(skill)).note, percent(win(isFirst = true, first.memory)))
    }

    @Test
    fun `other models are none of these`() {
        for (other in listOf("ai/fgo_sim_token_v1_best.onnx", "ai/deck_net.onnx", "ai/trismegistus_mlp_v2.onnx")) {
            val file = File("../app/src/main/assets", other)
            assertFailsWith<IllegalArgumentException>(other) { GdnLaplace.Format.open(file.readBytes()) }
        }
        GdnLaplace.Format.check(GDN_FILES)
    }
}
