package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.hud.BattleSamples.Sample
import io.github.fate_grand_automata.scripts.hud.EnemyGaugeReader
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/** The same pictures have to mean the same here as in FGAgent, where the [BattleSamples] come from. */
open class ScreenParityTest {
    private val icons = SkillIconReader(
        listOf("skill_frame", "skill_frame_lit").map { BattleSamples.asset("En/$it.png") },
    )
    private val smallCards = SmallCardReader(BattleSamples.asset("En/support_small.png"))

    private fun skills(sample: Sample) = List(3) { slot ->
        List(3) { icons.read(sample.picture, sample.layout.skillIcon(slot, it)) }
    }

    @TestFactory
    fun skillIcons() = BattleSamples.all.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            assertEquals(sample.skills, skills(sample).flatten().joinToString(" ").lowercase())
        }
    }

    @TestFactory
    fun smallCardColors() = BattleSamples.all.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            val colors = smallCards.colors(sample.picture, sample.layout.attackButton)

            assertEquals(sample.cards, colors?.joinToString(" ") { it.name.take(1) } ?: "null")
        }
    }

    @TestFactory
    fun smallCardOwners() = BattleSamples.all.map { sample ->
        DynamicTest.dynamicTest(sample.file) {
            val owners = smallCards.owners(sample.picture, sample.layout.attackButton, faces, support = SUPPORT)

            assertEquals(sample.owners, owners.joinToString(" "))
        }
    }

    /** Two readers that both see nothing read the same too. That hid for long that they looked beside the cards here. */
    @Test
    fun `everything is clear on long screens`() {
        val long = BattleSamples.all.filter { it.picture.width > 2 * it.picture.height }
        assertTrue(long.isNotEmpty())

        for (sample in long) {
            assertNotNull(smallCards.colors(sample.picture, sample.layout.attackButton), sample.file)
            // Everybody has at least one skill
            for (icons in skills(sample)) assertTrue(icons.any { it.look != null }, sample.file)
        }
    }

    /** All pictures one after the other, as if they were the turns of one battle. */
    @Test
    fun battleMemory() {
        val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
        val setup = BattleSetup.parse(BattleSamples.local(BattleSamples.folder.resolve("battle.json")).readText())
        val memory = BattleMemory(BattlePlan(setup, tables), StoryFinder(StoryFinderTest.bundled))
        val hand = SeenHand(List(5) { SeenHand.Card(CardTypeEnum.Arts, slot = 0) })

        val turns = BattleSamples.all.map { sample ->
            val hud = BattleHudReader.read(sample.picture, sample.layout, BattleSamples.numbers, EnemyGaugeReader())
            memory.beginTurn(hud.wave, sample.isSameWave)
            memory.see(BattleView(hud, skills(sample)))

            memory.state(hand).toText()
        }

        val recorded = BattleSamples.all.zip(turns) { sample, turn -> sample.battle.withoutGuesses(turn) }
        assertEquals(recorded.joinToString("\n"), turns.joinToString("\n"))
    }

    /** `harness/` took an enemy that nobody has listed for one like the first of the wave. Now its class is unknown. */
    private fun String.withoutGuesses(now: String) = split(" | ").zip(
        now.split(" | ").also {
            assertEquals(split(" | ").size, it.size, this)
        },
    ) { before, after ->
        if (after.startsWith("unknown ")) "unknown " + before.substringAfter(' ') else before
    }.joinToString(" | ")

    /** As the recorded turns are written */
    private fun AiBattleState.toText(): String {
        val parts = listOf("turn $turn wave $wave/$waves target $target stars ${hand.sumOf { it.stars }}") +
            front.filterNotNull().map { "${it.hp} ${it.np.roundToInt()}% ${it.cooldowns}" } +
            enemies.filterNotNull().map { "${it.className} ${it.hp}/${it.maxHp} ${it.charge}/${it.maxCharge}" }

        return parts.joinToString(" | ")
    }

    private companion object {
        const val SUPPORT = 2

        /** Of three servants whose cards are on many of the pictures, 30 rows each */
        val faces by lazy {
            val all = BattleSamples.load(
                BattleSamples.local(File("src/test/resources/battle-hud/faces.png")),
                channels = 1,
            )
            val size = all.width * all.height / 3

            (0..2).associateWith { i ->
                listOf(Pixels(all.width, all.height / 3, all.data.copyOfRange(i * size, (i + 1) * size)))
            }
        }
    }
}
