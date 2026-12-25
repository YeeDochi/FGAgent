package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The same cases as in `tests/test_story_battles.py` in FGAgent */
class StoryFinderTest {
    private fun enemy(hp: Int, className: String = "saber", maxCharge: Int = 3, breakBars: List<Int> = emptyList()) =
        BattleSetup.Enemy("Skeleton", className, hp, maxCharge, breakBars)

    private fun alone(enemy: BattleSetup.Enemy, slot: Int = 2) = StoryBattle.Wave(mapOf(slot to enemy))

    private fun battle(key: String, vararg waves: StoryBattle.Wave) =
        StoryBattle(key, "Battle $key", emptySet(), waves.toList())

    @Test
    fun placesAreThoseOfTheScreen() {
        val battle = bundled.single { it.key == "1000008/1" }
        val wave = battle.waves.single()

        assertEquals(mapOf(0 to 2207, 1 to 1004, 2 to 1807), wave.front.mapValues { it.value.maxHp })
        assertEquals(listOf(2207, 2207, 3227), wave.reserve.map { it.maxHp })
        assertEquals("마슈의 특훈 (1000008/1)", "$battle")
    }

    @Test
    fun modelKnowsAllClasses() {
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        val classes = bundled.flatMap { it.waves }.flatMap { it.front.values + it.reserve }.map { it.className }

        // Fails if a class is not in the table
        for (className in classes.toSet()) tables.classAdvantage(className, "saber")
    }

    @Test
    fun mostWavesAreKnownAtFirstSight() {
        var waves = 0
        var known = 0
        for (battle in bundled) {
            val finder = StoryFinder(bundled)
            for ((i, wave) in battle.waves.withIndex()) {
                waves++
                val found = finder.look(i + 1, battle.waves.size, wave.onScreen()) ?: continue
                known++
                assertEquals(wave.facts(), found.wave.facts())
                assertTrue(battle in found.battles)
            }
        }
        assertTrue(waves > 2100 && known > waves * 0.93, "$known of $waves")
    }

    @Test
    fun whatCannotBeReadDoesNotMatter() {
        val battle = bundled.single { it.key == "1000008/1" }
        val hud = battle.waves[0].onScreen { copy(breaks = null, maxCharge = null) }
        val found = StoryFinder(bundled).look(1, 1, hud.copy(enemyHp = listOf(null) + hud.enemyHp.drop(1)))

        assertEquals(listOf(battle), found?.battles)
        assertNull(StoryFinder(bundled).look(1, 1, hud.copy(enemyHp = List(3) { null })))
    }

    @Test
    fun whatDiffersIsAnotherBattle() {
        val boss = enemy(1000, breakBars = listOf(500))
        val finder = StoryFinder(listOf(battle("1/1", alone(boss))))
        val hud = alone(boss).onScreen()

        assertNotNull(finder.look(1, 1, hud))
        assertNull(finder.look(1, 2, hud))
        assertNull(finder.look(1, 1, hud.copy(enemyHp = listOf(null, null, 999))))
        assertNull(finder.look(1, 1, alone(boss, slot = 0).onScreen()))
        assertNull(finder.look(1, 1, alone(boss).onScreen { copy(breaks = 0) }))
    }

    @Test
    fun battlesThatStartAlike() {
        val start = alone(enemy(1000))
        val saber = alone(enemy(2000))
        val end = alone(enemy(3000), slot = 1)
        val finder = StoryFinder(
            listOf(
                battle("1/1", start, saber, end),
                battle("1/2", start, alone(enemy(2000, "archer")), end),
                battle("1/3", start, saber, end),
            ),
        )

        val found = finder.look(1, 3, start.onScreen())!!
        assertEquals("Battle 1/1 (1/1) or 2 more like it", "$found")
        assertEquals(start to emptyList(), found.wave to found.later)
        // The class cannot be read, so nothing is better than a guess
        assertNull(finder.look(2, 3, saber.onScreen()))
        assertEquals(end, finder.look(3, 3, end.onScreen())?.wave)
    }

    @Test
    fun gaugesDecideBetweenBattlesThatAreAlikeOtherwise() {
        val battles = listOf(5 to "saber", 3 to "archer", 0 to "lancer").map { (maxCharge, className) ->
            battle(className, alone(enemy(1000, className, maxCharge)))
        }
        for (battle in battles) {
            assertEquals(listOf(battle), StoryFinder(battles).look(1, 1, battle.waves[0].onScreen())?.battles)
        }
    }

    @Test
    fun laterWavesCorrectTheFirst() {
        val first = battle("1/1", alone(enemy(1000)), alone(enemy(1)))
        val other = battle("2/1", alone(enemy(7)), alone(enemy(2)))
        val finder = StoryFinder(listOf(first, other))

        assertEquals(listOf(first), finder.look(1, 2, first.waves[0].onScreen())?.battles)
        assertEquals(listOf(other), finder.look(2, 2, other.waves[1].onScreen())?.battles)
    }

    companion object {
        /** The battles that come with the app */
        val bundled by lazy {
            File("../app/src/main/assets/story").listFiles()!!.sorted().flatMap { StoryBattle.parse(it.readText()) }
        }

        /** What the screen shows before anybody was hurt */
        fun StoryBattle.Wave.onScreen(change: EnemyGauge.() -> EnemyGauge = { this }) = BattleHud(
            allyHp = List(3) { null },
            allyNp = List(3) { null },
            enemyHp = List(3) { front[it]?.maxHp },
            enemies = List(3) { slot ->
                front[slot]?.run { EnemyGauge(true, false, breakBars.size, 0, maxCharge.takeIf { it > 0 }).change() }
                    ?: EnemyGauge(false, false, null, null, null)
            },
            stars = null,
            wave = null,
        )
    }
}
