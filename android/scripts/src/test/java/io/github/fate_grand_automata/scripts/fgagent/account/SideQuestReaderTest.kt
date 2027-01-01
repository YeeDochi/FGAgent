package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.ai.sheba.Decks
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.decks.SideQuest
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class SideQuestReaderTest {
    private val letters = QuestLetters(File(ASSETS, "quests/letters.bin").readBytes())
    private val reader = SideQuestReader(letters, Decks.sideQuests.quests)

    private fun names(quests: List<SideQuest>) = quests.associateBy { it.battles.first().key }

    /** Among all interludes and Rank Up Quests there are */
    @TestFactory
    fun `interludes on the screen`() = mapOf(
        "interludes-00.png" to listOf("드림 오디세이"),
        "interludes-01.png" to listOf("드림 오디세이"),
        // Another one has these words at the end of its name
        "interludes-02.png" to listOf("무리한 요구는 아닐걸요?"),
        "interludes-03.png" to listOf("무리한 요구는 아닐걸요?"),
        "interludes-04.png" to listOf("고르곤의 신부", "가치 있는 것"),
        "interludes-05.png" to listOf("가치 있는 것", "헤라클레스의 맹세"),
        "interludes-06.png" to listOf("무리한 요구는 아닐걸요?"),
        "interludes-12.png" to listOf("무리한 요구는 아닐걸요?"),
    ).map { (file, expected) ->
        DynamicTest.dynamicTest(file) {
            val rows = ServantQuestReader.read(AccountSamples.picture(file)).map { it.row }

            assertEquals(expected, rows.map { nameOf(it, SideQuest.Kind.Interlude, SideQuest.Kind.RankUp) })
        }
    }

    @Test
    fun `free quests on the screen`() {
        val lists = FreeQuestReader(AccountSamples.pictures("free_quests"))
        for ((file, name) in listOf("free_quests-02.png" to "예술의 도시", "free_quests-03.png" to "운명의 성채")) {
            val quest = lists.quests(AccountSamples.picture(file)).single()

            assertEquals(name, nameOf(quest.row, SideQuest.Kind.Free))
            // It does not say how often it was won, so any of its three battles can come
            assertEquals(3, reader.read(quest.row, setOf(SideQuest.Kind.Free)).size)
        }
    }

    /**
     * The titles of the first ones begin with the one of a campaign, and are squeezed. The others are as on most days. Those could not
     * be read at all while the dot and the brackets were too narrow, so the party was chosen for other embers.
     */
    @TestFactory
    fun `daily quests on the screen`() = (
        (0..4).map {
            "daily-0$it.png"
        } + (0..2).map { "daily_plain-0$it.png" }
        ).map { file ->
        DynamicTest.dynamicTest(file) {
            val picture = AccountSamples.picture(file)
            val quests = DailyQuestReader(AccountSamples.pictures("daily")).read(picture)
            for (quest in quests) {
                val row = QuestRow(picture, picture.stage.x(Point(1160, 0, Side.Right)), quest.y + 18)
                val battle = reader.read(quest, row).single()
                val found = names(Decks.sideQuests.quests).getValue(battle.key)

                assertEquals(quest.level, found.level)
                assertEquals(quest.className, found.className)
                if (quest.kind == DailyQuest.Kind.Embers) assertTrue(found.name.startsWith("종화 수집<검・기 편>"), found.name)
            }
            assertTrue(quests.isNotEmpty())
        }
    }

    /** Without its row, all quests for embers of that level are possible. */
    @Test
    fun `daily quests that cannot be read`() {
        val embers = reader.read(DailyQuest(DailyQuest.Kind.Embers, 40, 200), row = null)

        assertEquals(7, embers.size)
        assertEquals(1, reader.read(DailyQuest(DailyQuest.Kind.Qp, 40, 200), row = null).size)
        assertEquals(1, reader.read(DailyQuest(DailyQuest.Kind.Training, 40, 200, "caster"), row = null).size)
        assertEquals(emptyList(), reader.read(DailyQuest(DailyQuest.Kind.Qp, 7, 200), row = null))
    }

    @Test
    fun `most quests of the game data are known`() {
        val quests = Decks.sideQuests.quests
        val kinds = quests.groupingBy { it.kind }.eachCount()
        assertTrue(kinds.getValue(SideQuest.Kind.Free) > 300, "$kinds")
        assertTrue(kinds.getValue(SideQuest.Kind.Interlude) > 280, "$kinds")
        assertTrue(kinds.getValue(SideQuest.Kind.RankUp) > 350, "$kinds")
        for (level in listOf(10, 25, 40, 60, 80)) {
            for (name in DailyQuest.CLASSES) {
                assertEquals(
                    1,
                    reader.read(DailyQuest(DailyQuest.Kind.Training, level, 0, name), null).size,
                    "$name $level",
                )
            }
        }
        for (battle in quests.flatMap { it.battles }) {
            assertTrue(Decks.sideQuests.quest(battle).waves.isNotEmpty())
        }
        assertTrue(quests.all { letters.hasAll(it.name) })
    }

    /** The weekly missions choose free quests by their number. */
    @Test
    fun `free quests of the missions are known`() {
        val atlas = QuestAtlas(File(ASSETS, "quests/free_quests.json").readText())
        val known = Decks.sideQuests.quests.flatMap { it.battles }.map { it.key.substringBefore('/').toInt() }.toSet()
        val quests = atlas.wars.flatMap { it.places }.flatMap { it.quests }

        assertEquals(emptyList(), quests.filter { it.id !in known }.map { it.name })
    }

    private fun nameOf(row: QuestRow, vararg kinds: SideQuest.Kind) = reader.read(row, kinds.toSet())
        .map { names(Decks.sideQuests.quests)[it.key.substringBefore('/') + "/1"]?.name }.distinct().single()

    private companion object {
        val ASSETS = File("../app/src/main/assets")
    }
}
