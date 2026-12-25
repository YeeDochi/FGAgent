package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull

/** What isn't covered by the pictures of [ScreenParityTest]. */
class BattleMemoryTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val battle = FakeBattle()
    private val hand = hand("A1 B1 Q2 B3 A3")

    private fun memory(
        vararg waves: List<BattleSetup.Enemy>,
        mysticCode: String = "combat_uniform",
        story: StoryFinder? = null,
    ) = BattleMemory(
        BattlePlan(
            BattleSetup(listOf("2", "17", "37", "3", "11"), mysticCode = mysticCode, waves = waves.toList()),
            tables,
        ),
        story,
    )

    private fun BattleMemory.turn(
        wave: BattleHud.Wave? = BattleHud.Wave(1, 1),
        hud: BattleHud.() -> BattleHud = {
            this
        },
    ) = battle.look().let { view ->
        beginTurn(wave, isSameWave = true)
        see(BattleView(view.hud.hud(), view.skills))
        state(hand)
    }

    private fun BattleHud.lastEnemy(gauge: EnemyGauge.() -> EnemyGauge) = copy(
        enemies =
        enemies.dropLast(1) + enemies.last().gauge(),
    )

    @Test
    fun enemiesThatNobodyListed() {
        val memory = memory()
        assertEquals(listOf(30_000, 40_000, 50_000), memory.turn().enemies.map { it!!.maxHp })

        battle.enemyHp[0] = 10_000
        battle.enemyHp[2] = null
        val state = memory.turn()
        assertEquals(listOf(10_000 to 30_000, 40_000 to 40_000, 0 to 50_000), state.enemies.map { it!!.hp to it.maxHp })
        // The game picks another target if the last one has fallen
        assertEquals(0, state.target)
    }

    @Test
    fun breakBars() {
        val boss = BattleSetup.Enemy(className = "saber", maxHp = 100_000, breakBars = listOf(80_000, 60_000))
        battle.enemyHp[0] = null
        battle.enemyHp[1] = null
        val memory = memory(listOf(boss))
        fun turn(breaks: Int, hp: Int?) = memory.turn {
            lastEnemy { copy(breaks = breaks) }.copy(enemyHp = listOf(null, null, hp))
        }.enemies.single()!!.let { it.hp to it.maxHp }

        assertEquals(90_000 to 100_000, turn(breaks = 2, hp = 90_000))
        assertEquals(80_000 to 80_000, turn(breaks = 1, hp = null))
        assertEquals(50_000 to 60_000, turn(breaks = 0, hp = 50_000))
        assertEquals(2, memory.slotOfEnemy(0))
    }

    private fun BattleMemory.enemies(vararg hp: Int?) = turn {
        copy(enemyHp = hp.toList(), enemies = hp.map(::gauge))
    }.run {
        enemies.filterNotNull().filter { it.hp > 0 }.map { Triple(it.className, it.hp, it.maxHp) } to (wave to waves)
    }

    private fun gauge(hp: Int?) = EnemyGauge(hp != null, targeted = false, breaks = 0, charge = 0, maxCharge = null)

    private val listed = listOf(BattleSetup.Enemy(className = "lancer", maxHp = 77))

    @Test
    fun enemiesOfStoryBattles() {
        val memory = memory(listed, story = StoryFinder(StoryFinderTest.bundled))
        // The reserve counts as another wave, as it did in the training
        assertEquals(
            listOf(Triple("saber", 2207, 2207), Triple("saber", 1004, 1004), Triple("saber", 1807, 1807)) to (1 to 2),
            memory.enemies(2207, 1004, 1807),
        )
        assertEquals("마슈의 특훈 (1000008/1)", "${memory.found}")
        assertEquals(emptySet(), memory.newEnemies())

        // The one in the middle was only hurt. Nobody can tell that the left one is new, but it is the same to the model
        assertEquals(
            listOf(Triple("saber", 2207, 2207), Triple("saber", 900, 1004), Triple("saber", 2207, 2207)) to (1 to 2),
            memory.enemies(2207, 900, 2207),
        )
        assertEquals(setOf(2), memory.newEnemies())
        assertEquals(emptySet(), memory.newEnemies())

        // Now there is room for one more, so nobody is left in reserve
        assertEquals(
            listOf(Triple("saber", 3227, 3227), Triple("saber", 10, 1004)) to (1 to 1),
            memory.enemies(3227, 10, null),
        )
    }

    @Test
    fun reserveEntersAnEmptyPlace() {
        val guard = BattleSetup.Enemy(className = "caster", maxHp = 500, maxCharge = 4)
        val boss = BattleSetup.Enemy(className = "ruler", maxHp = 9_000, maxCharge = 5)
        val battle = StoryBattle("1/1", "Boss", emptySet(), listOf(StoryBattle.Wave(mapOf(1 to boss), listOf(guard))))
        val memory = memory(listed, story = StoryFinder(listOf(battle)))
        memory.enemies(null, 9_000, null)

        assertEquals(
            listOf(Triple("ruler", 8_000, 9_000), Triple("caster", 500, 500)),
            memory.enemies(null, 8_000, 500).first,
        )
        assertEquals(1 to 2, memory.slotOfEnemy(0) to memory.slotOfEnemy(1))
    }

    @Test
    fun hugeReservesDoNotGoBeyondTheTraining() {
        val battle = StoryFinderTest.bundled.single { it.key == "1000008/1" }
        val wave = battle.waves[0].run { copy(reserve = List(5) { reserve }.flatten()) }
        val memory = memory(listed, story = StoryFinder(listOf(battle.copy(waves = listOf(wave)))))

        assertEquals(1 to 3, memory.enemies(2207, 1004, 1807).second)
    }

    @Test
    fun onlyTheFirstLookIsLookedUp() {
        val finder = StoryFinder(StoryFinderTest.bundled)
        val memory = memory(listed, story = finder)
        assertEquals(listOf(Triple("lancer", 5, 77)), memory.enemies(null, null, 5).first)
        assertEquals("lancer", memory.enemies(2207, 1004, 1807).first.first().first)
        assertNull(memory.found)
    }

    @Test
    fun hiddenChargeGoesOn() {
        val memory = memory()
        fun turn(charge: Int?) =
            memory.turn { lastEnemy { copy(charge = charge, maxCharge = charge?.let { 3 }) } }.enemies[2]!!.charge

        assertEquals(listOf(1, 2, 3, 0, 1), listOf(1, null, null, null, 1).map { turn(it) })
    }

    @Test
    fun fallenServantsAreReplaced() {
        val memory = memory()
        memory.turn()
        memory.follow(listOf(0, 3, 2))
        assertEquals(
            listOf(4),
            memory.state(hand).reserve.map { it.servant.collectionNo }.map {
                if (it ==
                    11
                ) {
                    4
                } else {
                    0
                }
            },
        )

        // An empty slot means that nobody is left to enter
        memory.follow(listOf(0, 3, null))
        val state = memory.state(hand)
        assertNull(state.front[2])
        assertEquals(emptyList(), state.reserve)
    }

    @Test
    fun masterSkillsComeBack() {
        val memory = memory()
        memory.turn()
        memory.masterSkillUsed(0)
        assertEquals(listOf(10, 0, 0), memory.state(hand).masterCooldowns)
        assertEquals(listOf(9, 0, 0), memory.turn().masterCooldowns)

        memory.turnOffMasterSkills()
        assertEquals(List(3) { BattleMemory.NEVER_READY }, memory.turn().masterCooldowns)
    }

    @Test
    fun npThatCantBeReadIsNoOldNp() {
        val memory = memory()
        battle.allyNp = listOf(80, 80, 80)
        assertEquals(80.0, memory.turn().front[0]!!.np)
        battle.allyNp = listOf(null, 90, 100)
        assertEquals(listOf(0.0, 90.0, 100.0), memory.turn().front.map { it!!.np })
    }

    @Test
    fun hpIsMeasuredAgainstTheFirstLook() {
        val memory = memory()
        val servant = memory.turn().front[0]!!
        assertEquals(10_000, servant.maxHp)
        // A servant of a lower level is weaker, too
        assertEquals(servant.servant.atk * 10_000.0 / servant.servant.hp, servant.atk.toDouble(), 1.0)

        assertEquals(10_000, memory.turn { copy(allyHp = listOf(2_000, null, 1)) }.front[0]!!.maxHp)
        assertEquals(listOf(2_000, 10_000, 1), memory.state(hand).front.map { it!!.hp })
    }
}
