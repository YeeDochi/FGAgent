package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.NoblePhantasmInfo
import io.github.fate_grand_automata.scripts.ai.ObsBuilder1611
import io.github.fate_grand_automata.scripts.ai.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.fgagent.FakeBattle.Companion.hand
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.EnemyGauge
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertTrue

/**
 * The model has to be told the same about the enemies of story battles as in FGAgent, where the files come from:
 * `python -m harness.port_story`.
 */
class StoryEnemiesParityTest {
    @Serializable
    private class Suite(val config: JsonObject, val cards: String, val battles: List<Battle>)

    /** @param waves only if the setup lists them, because the battle isn't one of the story */
    @Serializable
    private class Battle(val key: String, val looks: List<Look>, val waves: List<List<BattleSetup.Enemy>>? = null)

    /** @param look HP, break bars left and length of the charge gauge by slot */
    @Serializable
    private class Look(val wave: List<Int>, val look: List<List<Int>?>, val expected: List<Float>) {
        val counter get() = BattleHud.Wave(wave[0], wave[1])

        fun hud() = BattleHud(
            allyHp = List(3) { null },
            allyNp = List(3) { null },
            enemyHp = look.map { it?.get(0) },
            enemies = look.map { enemy ->
                val maxCharge = enemy?.get(2)?.takeIf { it > 0 }
                EnemyGauge(
                    enemy != null,
                    targeted = false,
                    enemy?.get(1),
                    if (maxCharge ==
                        null
                    ) {
                        null
                    } else {
                        0
                    },
                    maxCharge,
                )
            },
            stars = null,
            wave = counter,
        )
    }

    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val builder = ObsBuilder1611(tables)
    private val skills = FakeBattle().look().skills

    @Test
    fun enemiesAndWavesToCome() {
        val files = File("src/test/resources/story").listFiles()!!.sorted()
        var looks = 0
        val wrong = mutableListOf<String>()
        for (suite in files.map { Json.decodeFromString<Suite>(it.readText()) }) {
            val setup = BattleSetup.parse("${suite.config}")
            for (battle in suite.battles) {
                val memory =
                    BattleMemory(
                        BattlePlan(setup.copy(waves = battle.waves ?: setup.waves), tables),
                        StoryFinder(StoryFinderTest.bundled),
                    )
                var last: BattleHud.Wave? = null
                for (look in battle.looks) {
                    memory.beginTurn(look.counter, isSameWave = look.counter == last)
                    memory.see(BattleView(look.hud(), skills))
                    last = look.counter
                    looks++

                    val obs = builder.build(memory.state(hand(suite.cards)))
                    val part =
                        obs.slice(ObsBuilder338.SIZE until ObsBuilder338.SIZE + 4) +
                            obs.slice(ENEMIES until ENEMIES + 3 * ENEMY)
                    part.zip(look.expected).withIndex().filter { (_, it) ->
                        abs(it.first - it.second) > 2e-5
                    }.forEach { (i, it) ->
                        val what = if (i < 4) "global $i" else "enemy ${(i - 4) / ENEMY} feature ${(i - 4) % ENEMY}"
                        wrong +=
                            "${battle.key} ${look.wave} ${look.look} (${memory.found}): $what is ${it.first}, not ${it.second}"
                    }
                }
            }
        }

        println("$looks looks, ${wrong.size} numbers differ")
        assertTrue(looks > 100)
        assertTrue(wrong.isEmpty(), wrong.take(40).joinToString("\n"))
    }

    private companion object {
        // As in `env/rich_obs.py` in FGAgent
        const val CODE = NoblePhantasmInfo.RICH_CODE_DIM
        const val GLOBAL = 18
        const val FRONT = 14 + 3 * 3 + 4 * CODE
        const val RESERVE = 5 + 3 + 3 * (1 + CODE)
        const val ENEMY = 14 + 3
        const val ENEMIES = ObsBuilder338.SIZE + GLOBAL + 3 * (FRONT + RESERVE + CODE)
    }
}
