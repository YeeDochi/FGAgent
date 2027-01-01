package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.fgagent.StoryFinderTest.Companion.onScreen
import io.github.fate_grand_automata.scripts.fgagent.decks.known
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import io.mockk.every
import io.mockk.mockk
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The enemies of quests outside the story. All HP and classes on the screen are those that the game has shown. */
class KnownBattlesTest {
    private val quests = Decks.sideQuests

    private fun named(name: String, phase: Int = 1) =
        quests.quests.filter { it.name == name }.flatMap { it.battles }.filter { it.key.endsWith("/$phase") }
            .flatMap(quests::known)

    private fun finder(expected: List<StoryBattle>, isStory: Boolean = false): StoryFinder {
        val parties = mockk<StoryParties> { every { this@mockk.expected } returns expected }

        return KnownBattles(
            mockk {
                every { sideQuests } returns quests
            },
            parties,
        ).finder(StoryFinderTest.bundled, isStory)
    }

    /** At the beginning of a wave */
    private fun state(
        finder: StoryFinder,
        wave: Int,
        waves: Int,
        hp: List<Int?>,
        charge: List<Int?> = hp.map { 3 },
        classes: List<String?> = List(3) { null },
    ): AiBattleState {
        val memory = BattleMemory(BattlePlan(BattleSetup(listOf("2", "17", "37")), tables), finder)
        val view = FakeBattle().look()
        val gauges = hp.mapIndexed { i, it ->
            EnemyGauge(it != null, targeted = false, breaks = 0, charge = 0, maxCharge = charge[i])
        }
        repeat(wave) { memory.beginTurn(BattleHud.Wave(it + 1, waves), isSameWave = false) }
        memory.see(
            BattleView(
                view.hud.copy(enemyHp = hp, enemies = gauges),
                view.skills,
                view.cardStars,
                BattleFacts(enemyClasses = classes),
            ),
        )

        return memory.state(hand("A1 B1 Q2 B3 A3"))
    }

    private val tower = listOf(27_775, 22_745, 23_224)

    /** This went to the model with an ATK of 10,000 each, and with one enemy of 10,000 HP in both waves after it. */
    @Test
    fun `a free quest that this run has opened`() {
        val state = state(finder(named("탑 오브 더 문")), 1, 3, tower)

        assertEquals(listOf(5826, 5693, 5806), state.enemies.map { it!!.atk })
        assertEquals(List(3) { "assassin" }, state.enemies.map { it!!.className })
        assertTrue(state.enemies.all { it!!.attribute != null })
        assertEquals(listOf(31_119 + 29_815 + 24_468, 25_243 + 83_674 + 132_885), state.remainingWavesHp)
        assertEquals(3 to 3, state.nextWaveEnemyCount to state.waves)
        // From the left, as the first wave
        assertEquals(
            listOf(listOf(24_468, 29_815, 31_119), listOf(132_885, 83_674, 25_243)),
            state.later.map { enemies -> enemies.map { it!!.maxHp } },
        )
    }

    @Test
    fun `a free quest that the player has started`() {
        val opened = state(finder(named("탑 오브 더 문")), 1, 3, tower)

        assertEquals(opened, state(finder(emptyList()), 1, 3, tower))
        // Of so many battles, one can fit by chance if a number is missing
        assertNull(finder(emptyList()).look(1, 3, hud(listOf(27_775, null, 23_224))))
    }

    /** It was taken for 대성배 앞 of the story, with the waves of that. */
    @Test
    fun `a free quest that begins like a battle of the story`() {
        val cave = named("대동굴")
        val waves = cave.first { it.waves.size == 3 }.waves
        val hud = waves[0].onScreen()
        val unknown = finder(emptyList()).look(1, 3, hud)

        assertEquals(List(3) { 3_763 }, waves[0].front.values.map { it.maxHp })
        assertTrue(StoryFinder(StoryFinderTest.bundled).look(1, 3, hud)!!.battles.all { it.isStory })
        // Only the gauge of one enemy is different
        assertEquals(setOf("93000008"), unknown!!.battles.map { it.key.substringBefore('/') }.toSet())
        val found = finder(cave).look(1, 3, waves[0].onScreen { copy(maxCharge = null) })!!
        assertTrue(found.battles.none { it.isStory })
        assertEquals(waves.drop(1), found.later)
    }

    @Test
    fun `a wave with somebody in reserve is one wave`() {
        val battle = quests.quests.flatMap { it.battles }.first { battle ->
            battle.waves.size == 2 && battle.waves[0].size == 3 &&
                quests.quest(battle).waves[0].all { it.bars.isEmpty() }
        }
        val (first, second) = quests.quest(battle).waves
        val hp = first.map { it.hp }.reversed()

        val one = state(finder(quests.known(battle)), 1, 1, hp, first.map { it.charge }.reversed())
        assertEquals(emptyList(), one.later)
        assertEquals(listOf(second.sumOf { it.totalHp }), one.remainingWavesHp)
        val two = state(finder(quests.known(battle)), 1, 2, hp, first.map { it.charge }.reversed())
        assertEquals(second.size, two.later.single().count { it != null })
    }

    /** 3, 3, 3 and 1 are listed. Whoever waits, the same ones are left after those in front. */
    @Test
    fun `it is not certain who waits`() {
        val known = quests.quests.flatMap { it.battles }.first { it.key == "91700101/2" }.let(quests::known)
        val hud = known.first().waves[0].onScreen()
        val sizes = known.filter { it.waves.size == 3 }.map { it.waves[0].all.size }.distinct()
        assertEquals(setOf(3, 6), sizes.toSet())

        for (isRead in listOf(false, true)) {
            for (size in sizes) {
                val found = finder(known).look(1, 3, hud, size.takeIf { isRead })!!
                val next = (
                    found.wave.reserve + found.later.flatMap {
                        it.front.values.reversed() + it.reserve
                    }
                    ).take(3)
                assertEquals(
                    quests.quest(
                        quests.quests.flatMap {
                            it.battles
                        }.first { it.key == "91700101/2" },
                    ).waves[1].map { it.hp }.toSet(),
                    next.map { it.maxHp }.toSet(),
                )
                if (isRead) assertEquals(size, found.wave.all.size)
            }
        }
    }

    /** A digit can be wrong, or somebody not there yet. */
    @Test
    fun `the next look is better than a guess`() {
        for (first in listOf(listOf(27_776, 22_745, 23_224), listOf(null, 22_745, 23_224))) {
            val memory =
                BattleMemory(BattlePlan(BattleSetup(listOf("2", "17", "37")), tables), finder(named("탑 오브 더 문")))
            val view = FakeBattle().look()
            fun see(hp: List<Int?>) =
                memory.see(BattleView(hud(hp, hp.map { it?.let { 3 } }), view.skills, view.cardStars))

            memory.beginTurn(BattleHud.Wave(1, 3), isSameWave = false)
            see(first)
            assertTrue(memory.found!!.isLikely)
            see(tower)
            assertFalse(memory.found!!.isLikely)
            assertEquals(List(3) { "assassin" }, memory.state(hand("A1 B1 Q2 B3 A3")).enemies.map { it!!.className })
            // And a bad look does not take it away
            see(first)
            assertFalse(memory.found!!.isLikely)
        }
    }

    /** One battle of the story and one interlude are the same to the model, but only one of them helps to try it again. */
    @Test
    fun `a run through the story finds battles of the story`() {
        val wall = StoryFinderTest.bundled.single { it.key == "1000607/5" }
        val hud = wall.waves[0].onScreen()

        assertEquals(listOf(wall), finder(emptyList(), isStory = true).look(1, 1, hud)!!.battles)
        assertTrue(finder(emptyList()).look(1, 1, hud)!!.battles.any { !it.isStory })
    }

    @Test
    fun `a hundred enemies in one wave`() {
        val battle = quests.quests.flatMap { it.battles }.maxBy { it.waves.size }
        val known = quests.known(battle)
        val one = known.single { it.waves.size == 1 }

        assertEquals(100, one.waves[0].front.size + one.waves[0].reserve.size)
        assertTrue(known.size < 1_000, "${known.size}")
        assertEquals(97, finder(known).look(1, 1, one.waves[0].onScreen())!!.wave.reserve.size)
    }

    /** The training ground for Archers at level 40. Only one of these was listed for this wave. */
    @Test
    fun `daily quests have other enemies each time`() {
        val expected = quests.quests.first { it.name == "궁의 수련장《상급》" }.battles.flatMap(quests::known)
        val listed = expected.first { it.waves.size == 3 }
        val state =
            state(finder(expected), 2, 3, listOf(7_161, 12_127, 8_396), classes = listOf("archer", null, "caster"))
        val known = listed.waves.flatMap { it.front.values + it.reserve }

        // An archer is listed with these HP, but the icon is another one
        assertNull(state.enemies[2]!!.attribute)
        // The icon says who it is, and the closest one how strong
        assertEquals(listOf("archer", "caster"), listOf(0, 2).map { state.enemies[it]!!.className })
        assertEquals(listOf(7_161, 12_127, 8_396), state.enemies.map { it!!.maxHp })
        assertTrue(state.enemies.all { enemy -> known.any { it.atk == enemy!!.atk } })
        // How much is left is about right, but who comes is not known
        assertEquals(listed.waves[2].front.values.sumOf { it.maxHp }, state.remainingWavesHp.single())
        assertEquals(listOf(emptyList()), state.later)

        assertTrue(finder(expected).look(2, 3, hud(listOf(7_161, 12_127, 8_396)))!!.isLikely)
        // The next look may read it
        assertNull(finder(expected).look(2, 3, hud(listOf(7_161, null, 8_396))))
        // Nobody has opened it, so it could be anything
        assertNull(finder(emptyList()).look(2, 3, hud(listOf(7_161, 12_127, 8_396))))
    }

    /** As many as there are on the screen, not only those that this test knows about */
    @Test
    fun `every battle is found in every wave`() {
        var waves = 0
        for (battle in quests.quests.flatMap { it.battles }) {
            val known = quests.known(battle)
            // There is a test of its own for those with hundreds of ways
            for (one in known.take(50)) {
                val finder = StoryFinder(emptyList(), known)
                for ((i, wave) in one.waves.withIndex()) {
                    waves++
                    val found =
                        assertNotNull(finder.look(i + 1, one.waves.size, wave.onScreen()), "$one, wave ${i + 1}")
                    val isOnlyOne = known.count { it.waves.size == one.waves.size } == 1
                    if (!one.isRandom && isOnlyOne) assertFalse(found.isLikely, "$one, wave ${i + 1}")
                    if (one.isRandom) assertTrue(found.isLikely)
                    assertEquals(wave.front.mapValues { it.value.maxHp }, found.wave.front.mapValues { it.value.maxHp })
                }
            }
        }
        assertTrue(waves > 8_000, "$waves")
    }

    /** The data only have the order. */
    @Test
    fun `the places are those of the screen`() {
        val battle = quests.quests.flatMap { it.battles }.first { it.waves[0].size == 2 }
        val (right, left) = quests.quest(battle).waves[0]
        val hud = hud(listOf(left.hp, null, right.hp), listOf(left.charge, null, right.charge))
        val found = StoryFinder(emptyList(), quests.known(battle)).look(1, battle.waves.size, hud)

        assertEquals(mapOf(0 to left.hp, 2 to right.hp), found?.wave?.front?.mapValues { it.value.maxHp })
    }

    /** What it is says nothing about the story, e.g. how far that is. */
    @Test
    fun `it is no battle of the story`() {
        assertFalse(named("탑 오브 더 문").any { it.isStory || it.place != null })
        assertTrue(StoryFinderTest.bundled.all { it.isStory && !it.isRandom })
    }

    private fun hud(hp: List<Int?>, charge: List<Int?> = hp.map { 3 }) = FakeBattle().look().hud.copy(
        enemyHp = hp,
        // Somebody is there, but the number can't be read
        enemies = hp.indices.map { i ->
            EnemyGauge(charge[i] != null, targeted = false, breaks = 0, charge = 0, maxCharge = charge[i])
        },
    )

    private companion object {
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    }
}
