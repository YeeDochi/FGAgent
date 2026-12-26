package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.ServantTables
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.StoryMenuReader.WayBack
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Location
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** All screens before and between battles have to mean the same here as in FGAgent (`python -m harness.port_menus samples`). */
class MenuParityTest {
    private val tables = ServantTables.parse(File("../app/src/main/assets/ai/fgo_android_tables.json").readText())
    private val faces by lazy {
        FaceBook(BattleSamples.local(File("../app/src/main/assets/faces/faces.bin")).readBytes())
    }
    private val supports by lazy {
        SupportListReader(
            faces = faces,
            digits = pictures("Kr/list_digits"),
            setupButton = BattleSamples.asset("Kr/support_region_tool.png"),
            guestMark = BattleSamples.asset("En/guest.png"),
            allIcon = BattleSamples.asset("En/support_all.png"),
            extraIcon = BattleSamples.asset("En/support_extra.png"),
            findServant = tables::find,
        )
    }
    private val parties = PartyScreenReader(pictures("Kr/party_digits"))
    private val marks = pictures("Kr/marks")
    private val cards by lazy {
        PartyCardReader(faces, pictures("Kr/ces"), pictures("Kr/mystic_codes"), marks.getValue("limit_break"))
    }
    private val figures by lazy { FigureFinder(faces, FigureFinder.BATTLE) }
    private val quests by lazy {
        QuestRowReader(
            QuestLetters(File("../app/src/main/assets/quests/letters.bin").readBytes()),
            File("../app/src/main/assets/story").listFiles()!!.sorted().flatMap { StoryBattle.parse(it.readText()) },
        )
    }
    private val story =
        StoryMenuReader(marks.getValue("next"), marks.getValue("close_list"), marks.getValue("to_terminal"))

    private fun pictures(folder: String) = File("../app/src/main/assets/$folder").listFiles()!!
        .associate { it.nameWithoutExtension to BattleSamples.asset("$folder/${it.name}") }

    private fun samples(name: String, test: (List<String>) -> Unit) =
        BattleSamples.local(folder.resolve("$name.tsv")).readLines().map { line ->
            val columns = line.split('\t')

            DynamicTest.dynamicTest(columns[0]) { test(columns) }
        }

    @TestFactory
    fun supportLists() = samples("support") { (file, places, bar, tabs, rows) ->
        val screen = BattleSamples.load(folder.resolve(file))
        val (left, headerLeft) = places.split(' ').map { it.toInt() }
        val layout = SupportListLayout(left, headerLeft)
        val seenBar = when {
            !supports.areTabsVisible(screen, layout) -> "covered"
            supports.hasStoryTabs(screen, layout) -> "story"
            else -> "usual"
        }

        assertEquals(bar, seenBar)
        assertEquals(tabs, supports.goodClasses(screen, layout).joinToString(" ") { it.name.lowercase() })
        assertEquals(rows, supports.read(screen, layout).joinToString(" | ") { it.toText() })
    }

    private fun Support.toText() = listOfNotNull(
        place.y,
        level,
        listOfNotNull("up".takeIf { isGood }, "down".takeIf { isBad }).joinToString("").ifEmpty { "none" },
        servant?.collectionNo ?: "unknown",
        "guest".takeIf { isGuest },
    ).joinToString(" ")

    @TestFactory
    fun parties() = samples("party") { columns ->
        val (file, center, places, support, levels) = columns
        val (who, mysticCode) = columns.drop(5)
        val screen = BattleSamples.load(folder.resolve(file))
        val party = parties.read(screen, center.toInt())
        val seen = cards.read(screen, center.toInt(), party.places)

        assertEquals(places, party.places.joinToString(" "))
        assertEquals(support, (party.support ?: "none").toString())
        assertEquals(levels, (0..5).joinToString(" | ") { party.levels[it].toText() })
        assertEquals(who, seen.members.joinToString(" | ") { "${it.servant ?: "?"} ${it.craftEssence ?: "-"}" })
        assertEquals(mysticCode, seen.mysticCode ?: "-")
    }

    @TestFactory
    fun servantsInBattles() = samples("battle") { (file, _, skills, names) ->
        val screen = BattleSamples.load(folder.resolve(file))
        val seen = skills.split(' ').map { it.toInt() / 2.0 }.chunked(2) { (x, y) -> figures.find(screen, x, y) }

        assertEquals(names, seen.joinToString(" ") { if (it.isSure) it.name else "?" })
    }

    @TestFactory
    fun wayToTheNextQuest() = samples("menu") { (file, _, place, wayBack, quest) ->
        val screen = BattleSamples.load(folder.resolve(file))
        val seen = story.nextQuest(screen)
        val back = story.wayBack(screen)

        assertEquals(place, seen?.let { "${it.x} ${it.y}" } ?: "none")
        assertEquals(wayBack, back?.let { if (it == WayBack.CloseList) "close_list" else "to_terminal" } ?: "none")
        val next = seen?.takeIf { back == WayBack.CloseList }?.let { quests.read(screen, it) }
        assertEquals(quest, next?.let { "$it: ${it.battles.joinToString(" ") { battle -> battle.key }}" } ?: "none")
    }

    /** The mark swings up and down, and the row that it belongs to doesn't. */
    @Test
    fun `the name is found wherever the mark is`() {
        val rows = BattleSamples.local(folder.resolve("menu.tsv")).readLines().map { it.split('\t') }
            .filter { it.last() != "none" }
        assertTrue(rows.isNotEmpty())
        for ((file, _, place) in rows) {
            val screen = BattleSamples.load(folder.resolve(file))
            val (x, y) = place.split(' ').map { it.toInt() }
            val row = checkNotNull(quests.steady(screen, Location(x, y))).y

            for (off in -14..8 step 2) {
                // A line of letters can start half a pixel later
                assertTrue(abs(checkNotNull(quests.steady(screen, Location(x, row + off))).y - row) <= 2, "$file $off")
            }
            assertNull(quests.read(screen, Location(x, row + 300)))
        }
    }

    @Test
    fun `another file is no file with letters`() {
        assertFailsWith<IllegalArgumentException> { QuestLetters(ByteArray(0)) }
        assertFailsWith<IllegalArgumentException> { QuestLetters(ByteArray(100)) }
    }

    private fun ServantLevels?.toText() = "${this?.skills?.joinToString("/") ?: "?"} ${this?.np ?: "?"}"

    private companion object {
        val folder = File("src/test/resources/menus")
    }
}
