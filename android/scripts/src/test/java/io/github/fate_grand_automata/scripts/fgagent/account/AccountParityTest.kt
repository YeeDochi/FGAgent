package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals

/** The scan of the account has to read the same here as in FGAgent (`python -m harness.compare_account samples`). */
open class AccountParityTest {
    @TestFactory
    fun lists() = AccountSamples.each("lists") { (file, layout, kind, tiles) ->
        val list = when (layout) {
            "skill" -> ListLayout.Skills
            "append" -> ListLayout.Appends
            else -> ListLayout.Origins
        }
        val seen = with(AccountSamples.readers) {
            if (kind ==
                "ces"
            ) {
                lists.read(AccountSamples.picture(file), list, craftEssences)
            } else {
                lists.read(AccountSamples.picture(file), list)
            }
        }

        assertEquals(tiles.replace(" | ", "\n"), seen.joinToString("\n", transform = AccountSamples::text))
    }

    /** Where a scan of a phone lost its list, 12-31 12:37. The cards were all there, and nothing moved. */
    @Test
    fun `the list that a phone lost`() {
        val tiles = AccountSamples.readers.lists.read(AccountSamples.picture("lists-lost-wide.png"), ListLayout.Origins)

        assertEquals(
            List(5) { 80 to 80 } + List(7) { 70 to 80 } + (70 to 70) + List(2) { 70 to 80 } + (70 to 70),
            tiles.map { it.level to it.maxLevel },
        )
        assert(tiles.all { it.card != null })
    }

    /** Craft Essences where the same scan lost its list, 16:24 */
    @Test
    fun `the Craft Essences that a phone lost`() {
        val readers = AccountSamples.readers
        val tiles = readers.lists.read(
            AccountSamples.picture("lists-lost-wide-2.png"),
            ListLayout.Origins,
            readers.craftEssences,
        )

        assertEquals(24, tiles.size)
        assert(tiles.all { it.card != null && it.level in 13..15 })
    }

    /** The game does not count these on the tab: it said 712 for a list of 727. */
    @Test
    fun `the Craft Essences of bond level 10`() {
        val readers = AccountSamples.readers
        val tiles =
            readers.lists.read(AccountSamples.picture("bond-ces-wide.png"), ListLayout.Origins, readers.craftEssences)

        assertEquals(15, tiles.size)
        assert(tiles.all { it.card?.isBond == true })
        assert(
            readers.lists.read(
                AccountSamples.picture("lists-lost-wide-2.png"),
                ListLayout.Origins,
                readers.craftEssences,
            ).none {
                it.card!!.isBond
            },
        )
    }

    /** The window behind the button that is orange while a filter hides cards */
    @Test
    fun `the window of the filter`() {
        val menus = AccountSamples.readers.menus
        for (file in listOf("filter-on-wide.png", "filter-off-wide.png")) {
            // The direction of the list can still be seen beside it
            val marks = MenuMark.titles + MenuMark.SortDialog + MenuMark.EssenceDialog + MenuMark.FilterDialog
            val seen = marks.filter { menus.find(AccountSamples.picture(file), it) != null }

            assertEquals(listOf(MenuMark.FilterDialog), seen, file)
        }
        assertEquals(null, menus.find(AccountSamples.picture("lists-lost-wide.png"), MenuMark.FilterDialog))
    }

    /** The frames of these cards are dark, which must not be taken for the end of the cards. */
    @Test
    fun `a page of bronze cards on a longer screen`() {
        val picture = AccountSamples.picture("lists-bronze-wide.png")
        val tiles = AccountSamples.readers.lists.read(picture, ListLayout.Skills)

        assertEquals(
            List(3) { 20 to 1 } + List(2) { 30 to 1 } + List(2) { 25 to 1 } + List(3) { 20 to 1 },
            tiles.map {
                it.maxLevel to
                    it.level
            },
        )
        assertEquals(List(10) { listOf(1, 0, 0) }, tiles.map { it.skills })
        assert(tiles.all { it.card != null })
    }

    @TestFactory
    fun items() = AccountSamples.each("items") { (file, items) ->
        val seen = AccountSamples.readers.items.read(AccountSamples.picture(file))

        assertEquals(items, seen.joinToString(" | ") { "${it.key} ${it.count}" })
    }

    /** What the game says on the open tab: servants on the left, Craft Essences beside it */
    @TestFactory
    fun totals() = listOf(
        Triple("lists-00.png", 148, 625),
        Triple("lists-01.png", 148, 625),
        Triple("lists-10.png", 430, 681),
        Triple("lists-14.png", 148, 256),
        Triple("lists-15.png", 430, 55),
        Triple("tabs-00.png", 148, 371),
        Triple("terminal-event-00.png", 148, null),
        Triple("lists-04.png", 430, null),
    ).map { (file, tab, total) ->
        DynamicTest.dynamicTest(file) {
            val picture = AccountSamples.picture(file)

            assertEquals(total, AccountSamples.readers.total(picture, Point(tab, 193, Side.Left)))
        }
    }

    @TestFactory
    fun menus() = AccountSamples.each("menus") { (file, marks) ->
        val picture = AccountSamples.picture(file)
        val expected = marks.split(" | ").filter { it.isNotEmpty() }.map { it.split(' ') }
            .associate { (name, x, y) -> name to (x.toInt() to y.toInt()) }
        // FGAgent does not know the Terminal during an event
        val seen = (MenuMark.entries - MenuMark.News).mapNotNull { mark ->
            AccountSamples.readers.menus.find(picture, mark)?.let {
                mark to
                    it
            }
        }

        // Some that FGAgent knows are not used here
        assertEquals(
            expected.keys.filter { name ->
                MenuMark.entries.any { it.file == name }
            }.toSet(),
            seen.map { it.first.file }.toSet(),
        )
        for ((mark, point) in seen) {
            val (x, y) = expected.getValue(mark.file)
            assert(abs(point.x - x) <= 2 && abs(point.y - y) <= 2) { "$mark is at $point instead of $x, $y" }
        }
    }
}

object AccountSamples {
    val folder = File("src/test/resources/account")

    /** @param test gets the columns of a line */
    fun each(name: String, test: (List<String>) -> Unit) = lines(name).map { line ->
        val columns = line.split('\t')

        DynamicTest.dynamicTest(columns[0]) { test(columns) }
    }

    fun lines(name: String) = BattleSamples.local(folder.resolve("$name.tsv")).readLines()

    fun picture(file: String, during: RunActivity = RunActivity.Account) =
        MenuPicture(BattleSamples.screen(BattleSamples.local(folder.resolve(file)), during))

    /** As FGAgent writes it */
    fun text(tile: Tile): String = with(tile) {
        val who = when {
            card == null -> "?"

            card.kind != CardInfo.Kind.Card -> "m${catalog.materials.indexOf(
                card,
            ) + 1} ${card.kind.name.lowercase()} $className"

            isNpUp -> "${card.number} np_up"

            else -> card.number
        }
        val look = if (isInParty) "party" else metal?.name?.lowercase() ?: "unknown"

        "$row $column $look ${level ?: "?"}/${maxLevel ?: "?"} ${skills?.joinToString(",") ?: "-"} $who"
    }

    private fun assets(path: String) = File("../app/src/main/assets/$path")
    private fun book(name: String) = FaceBook(BattleSamples.local(assets("faces/$name.bin")).readBytes())

    /** None if this server has nothing of its own there */
    fun pictures(folder: String, server: String = "Kr") = assets("$server/$folder").listFiles().orEmpty()
        .associate { it.nameWithoutExtension to BattleSamples.asset("$server/$folder/${it.name}") }

    val catalog = Catalog.parse(
        assets("account/catalog.json").readText(),
        assets("account/command_codes.json").readText(),
    )

    val codes by lazy {
        assets("Kr/command_codes").listFiles()!!.associate { it.nameWithoutExtension to BattleSamples.load(it) }
    }

    /** The portraits of the servants */
    val faces by lazy { book("faces") }

    val readers by lazy { readers({ pictures(it) }, MenuFont.KOREAN) }

    fun readers(pictures: (String) -> Map<String, Pixels>, font: MenuFont) = AccountReaders.of(
        catalog,
        servants = faces,
        craftEssences = book("ces"),
        materials = book("materials"),
        pictures = pictures,
        codes = { codes },
        itemPictures = catalog.items.keys.associateWith { BattleSamples.load(assets("Kr/items/$it.png")) },
        font = font,
    )
}
