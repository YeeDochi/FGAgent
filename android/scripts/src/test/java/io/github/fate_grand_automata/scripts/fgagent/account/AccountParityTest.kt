package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.test.assertEquals

/** The scan of the account has to read the same here as in FGAgent (`python -m harness.port_account samples`). */
class AccountParityTest {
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

    @TestFactory
    fun items() = AccountSamples.each("items") { (file, items) ->
        val seen = AccountSamples.readers.items.read(AccountSamples.picture(file))

        assertEquals(items, seen.joinToString(" | ") { "${it.key} ${it.count}" })
    }

    /** The capture of the whole screen shows our own button and the line behind it too. */
    @TestFactory
    fun `our own line covers no title`() = AccountSamples.each("menus") { (file, _) ->
        val picture = AccountSamples.picture(file)
        val screen = picture.screen
        val isLong = picture.stage.isWide
        val xs = RunButton.asideX(isLong)..RunButton.asideX(isLong) + WIDEST_BUTTON + RunButton.lineWidth(isLong)
        val data = screen.data.copyOf()
        for (y in 0 until (RunButton.LINE_HEIGHT * picture.scale).roundToInt()) {
            for (x in (xs.first * picture.scale).toInt()..(xs.last * picture.scale).toInt()) {
                // As much like letters as anything can be
                val color = if (x / 3 % 2 == 0 && y in 8..24) 255 else 20
                for (c in 0..2) data[(y * screen.width + x) * 3 + c] = color.toByte()
            }
        }
        val covered = MenuPicture(Pixels(screen.width, screen.height, data))
        val menus = AccountSamples.readers.menus

        for (mark in MenuMark.entries) assertEquals(menus.find(picture, mark), menus.find(covered, mark), "$mark")
    }

    @TestFactory
    fun menus() = AccountSamples.each("menus") { (file, marks) ->
        val picture = AccountSamples.picture(file)
        val expected = marks.split(" | ").filter { it.isNotEmpty() }.map { it.split(' ') }
            .associate { (name, x, y) -> name to (x.toInt() to y.toInt()) }
        val seen = MenuMark.entries.mapNotNull { mark ->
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

/** At 1080 pixels, on a phone that shows everything larger than usual */
private const val WIDEST_BUTTON = 245

object AccountSamples {
    val folder = File("src/test/resources/account")

    /** @param test gets the columns of a line */
    fun each(name: String, test: (List<String>) -> Unit) = lines(name).map { line ->
        val columns = line.split('\t')

        DynamicTest.dynamicTest(columns[0]) { test(columns) }
    }

    fun lines(name: String) = BattleSamples.local(folder.resolve("$name.tsv")).readLines()

    fun picture(file: String) = MenuPicture(BattleSamples.load(BattleSamples.local(folder.resolve(file))))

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
        val look = metal?.name?.lowercase() ?: "party"

        "$row $column $look ${level ?: "?"}/${maxLevel ?: "?"} ${skills?.joinToString(",") ?: "-"} $who"
    }

    private fun assets(path: String) = File("../app/src/main/assets/$path")
    private fun book(name: String) = FaceBook(BattleSamples.local(assets("faces/$name.bin")).readBytes())
    fun pictures(folder: String) = assets("Kr/$folder").listFiles()!!
        .associate { it.nameWithoutExtension to BattleSamples.asset("Kr/$folder/${it.name}") }

    val catalog = Catalog.parse(assets("account/catalog.json").readText())

    val readers by lazy {
        AccountReaders.of(
            catalog,
            servants = book("faces"),
            craftEssences = book("ces"),
            materials = book("materials"),
            pictures = ::pictures,
            itemPictures = catalog.items.keys.associateWith { BattleSamples.load(assets("Kr/items/$it.png")) },
        )
    }
}
