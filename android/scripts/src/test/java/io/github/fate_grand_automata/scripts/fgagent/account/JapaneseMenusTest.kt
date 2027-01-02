package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseList
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseMenu
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseNotice
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntryAppends
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.EntrySkills
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.FilterDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.HighestFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.HighestOriginFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.NewestFirst
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.News
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortDialog
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortedByLevel
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.SortedByNp
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleAppends
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEnhance
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEquipment
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleItems
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleMyRoom
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleOrigins
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleParty
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleSkills
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleTerminal
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.ToTerminal
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The menus of the Japanese game are the same as the Korean ones, but for the words and numbers. */
class JapaneseMenusTest {
    private fun picture(name: String) = JapaneseSamples.picture(name)

    /** Korean has the mark over the arrow in two widths. The Japanese one is the same in all lists, so there it is both. */
    @TestFactory
    fun `marks on real screens`() = mapOf(
        "form2" to setOf(TitleFormation, CloseList),
        "cards" to setOf(TitleOrigins, SortedByLevel, HighestFirst, HighestOriginFirst, CloseList),
        "ces" to setOf(TitleOrigins, SortedByLevel, HighestFirst, HighestOriginFirst, CloseList),
        "sort2" to setOf(HighestFirst, HighestOriginFirst, SortDialog),
        "filter" to setOf(HighestFirst, HighestOriginFirst, FilterDialog),
        "enh2" to setOf(TitleEnhance, CloseList, MenuMark.EntryLevels, EntrySkills),
        // The entry for the items is only found a little further up
        "myroom" to setOf(TitleMyRoom, CloseList),
        "myroom_new_year" to setOf(TitleMyRoom, CloseList),
        "skills" to setOf(TitleSkills, CloseList),
        // What our button says covers the first letter
        "skills_running" to setOf(TitleSkills, CloseList),
        // A chapter is done, and the window about it covers the Terminal
        "chapter_reward" to setOf(TitleTerminal, News, CloseNotice),
        "news" to setOf(MenuMark.CloseNews),
        "login_bonus" to setOf(CloseNotice, ToTerminal),
        // The word on the button to sort is a little different there. So the order is always looked up, which is only slower
        "skills_list" to setOf(TitleSkills, HighestFirst, HighestOriginFirst, CloseList),
        "skills_newest" to setOf(TitleSkills, NewestFirst, CloseList),
        "appends_list" to setOf(TitleAppends, HighestFirst, HighestOriginFirst, CloseList),
        "origins_np" to setOf(TitleOrigins, SortedByNp, HighestFirst, HighestOriginFirst, CloseList),
        "enhance_end" to setOf(TitleEnhance, CloseList, EntryAppends),
        "equipment" to setOf(TitleEquipment, CloseList),
        "items" to setOf(TitleItems, CloseList),
        "party" to setOf(TitleParty, CloseList),
        "gate" to setOf(MenuMark.TitleGate, CloseList),
        // The horns of Darius III are beside the title
        "gate_horns" to setOf(MenuMark.TitleGate, MenuMark.EntryDaily, MenuMark.EntryInterludes, CloseList),
        "gate_daily" to setOf(MenuMark.TitleGate, MenuMark.EntryDaily, CloseList),
        "gate_interludes" to setOf(MenuMark.TitleGate, MenuMark.EntryInterludes, MenuMark.EntryRankUps, CloseList),
        "daily" to setOf(MenuMark.TitleDaily, CloseList),
        "interludes" to setOf(MenuMark.TitleInterludes, CloseList),
        "rank_ups" to setOf(MenuMark.TitleRankUps, CloseList),
        "levels" to setOf(MenuMark.TitleLevels, CloseList),
        "ascension" to setOf(MenuMark.TitleAscension, CloseList),
        "essence_empty" to setOf(MenuMark.TitleEssences, CloseList),
        "essence" to setOf(MenuMark.TitleEssences),
        "essence_dialog" to setOf(MenuMark.EssenceDialog),
        "terminal_gate" to setOf(TitleTerminal, News, MenuMark.EntryGate),
        "menu" to setOf(CloseMenu, ToTerminal),
        "term3" to setOf(TitleTerminal, News),
    ).map { (name, marks) ->
        DynamicTest.dynamicTest(name) {
            val picture = picture(name)

            assertEquals(
                marks,
                MenuMark.entries.filter {
                    JapaneseSamples.readers.menus.find(picture, it) != null
                }.toSet(),
            )
        }
    }

    @Test
    fun items() = assertEquals(
        listOf("saint_quartz 2", "sq_fragment 3", "mana_prism 100", "pure_prism 4", "sapling 6", "bone 2"),
        JapaneseSamples.readers.items.read(picture("items")).map { "${it.key} ${it.count}" },
    )

    /** As a scan reads them: the first row is above the view, and so is the end of the last card below it. */
    @Test
    fun `the end of the items`() = assertEquals(
        listOf("3", "1", "9", "5", "5", "5"),
        JapaneseSamples.readers.items.read(picture("items_end")).map { "${it.count}" },
    )

    @Test
    fun qp() = assertEquals(452_400L, JapaneseSamples.readers.qp(picture("skills")))

    @Test
    fun `an explanation with several pages`() {
        val next = JapaneseSamples.readers.menus.findClose(picture("help_next"), withButton = false)!!
        assertTrue(abs(next.x - 1704) < 10 && abs(next.y - 1012) < 10, "$next")
    }

    @TestFactory
    fun `lists of cards`() = listOf(
        Triple(
            "skills_list",
            ListLayout.Skills,
            SERVANTS.map { number -> "$number ${level(number)} ${if (number == 1) "1/1/0" else "1/0/0"}" },
        ),
        Triple("appends_list", ListLayout.Appends, SERVANTS.map { "$it ${level(it)} 0/0/0/0/0" }),
        Triple(
            "origins",
            ListLayout.Origins,
            listOf(
                "245", "saber", "saber", "archer", "71", "lancer", "lancer", "lancer",
                "23", "rider", "35", "caster", "assassin", "assassin", "56", "55",
                "49", "berserker", "1", "ALL", "ALL", "ALL", "ALL", "ALL",
            ).map { who -> "$who ${who.toIntOrNull()?.let(::level) ?: "1/1"} -" },
        ),
    ).map { (name, layout, expected) ->
        DynamicTest.dynamicTest(name) {
            val tiles = JapaneseSamples.readers.lists.read(picture(name), layout)

            assertEquals(
                expected,
                tiles.map { tile ->
                    val who = if (tile.isMaterial) tile.className else tile.card?.number
                    "$who ${tile.level}/${tile.maxLevel} ${tile.skills?.joinToString("/") ?: "-"}"
                },
            )
        }
    }

    @Test
    fun `how many cards there are`() {
        assertEquals(16, JapaneseSamples.readers.total(picture("cards"), Point(148, 193, Side.Left)))
        assertEquals(4, JapaneseSamples.readers.total(picture("ces"), Point(430, 193, Side.Left)))
    }

    @Test
    fun `details of a servant`() {
        assertEquals(
            DetailReader.Head(0, 0, doneNp = 0, doneSkills = 0),
            JapaneseSamples.readers.details.head(picture("detail")),
        )
        val pages = (1..6).map { JapaneseSamples.readers.details.page(picture("d$it")) }
        fun levels(isOwn: Boolean) = pages.flatMap { it.skills }.filter { it.isOwn == isOwn }
            .groupBy({ it.number }, { it.level })

        // The second and third one need an ascension
        assertEquals(
            mapOf(1 to setOf(1), 2 to setOf(0), 3 to setOf(0)),
            levels(isOwn = true).mapValues {
                it.value.toSet()
            },
        )
        assertEquals(setOf(0), (4..5).flatMap { levels(isOwn = false).getValue(it) }.toSet())
        assertEquals(728, pages[2].appendsFrom)
        assertEquals(1, pages[4].np)
        val cards = picture("d7")
        assertEquals(
            List(5) {
                0
            },
            JapaneseSamples.readers.codes.read(cards, JapaneseSamples.readers.codes.find(cards)!!),
        )
    }

    @Test
    fun `an account stays on its server`() {
        assertTrue(Account().isOn(GameServer.Jp.Original))
        // Before there was more than the Korean one
        val old = Account(servants = listOf(OwnedServant(2, level = 80, maxLevel = 90)))
        assertTrue(old.isOn(GameServer.Kr))
        assertFalse(old.isOn(GameServer.Jp.Original))
        val japanese = Account.parse(old.copy(server = "Jp").toJson())
        assertTrue(japanese.isOn(GameServer.Jp.Original))
        assertFalse(japanese.isOn(GameServer.Kr))
    }

    private companion object {
        /** In the order of the lists by level */
        val SERVANTS = listOf(245, 71, 23, 35, 56, 55, 49, 1)

        fun level(servant: Int) = if (servant == 245) "15/40" else "1/30"
    }
}

object JapaneseSamples {
    val folder = File("src/test/resources/account-jp")

    fun picture(name: String) = MenuPicture(BattleSamples.load(BattleSamples.local(folder.resolve("$name.png"))))

    /** As the app has them: those that are only for this server, and the Korean ones for the rest */
    fun pictures(folder: String) = AccountSamples.pictures(folder) +
        if (File("../app/src/main/assets/Jp/$folder").isDirectory) AccountSamples.pictures(folder, "Jp") else emptyMap()

    val readers by lazy { AccountSamples.readers(::pictures, MenuFont.JAPANESE) }
}
