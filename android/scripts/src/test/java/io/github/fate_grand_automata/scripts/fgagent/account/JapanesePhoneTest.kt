package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.PartyNumberReader
import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces
import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CloseList
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.News
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleTerminal
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.mockk.mockk
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** As the phone shows it */
class JapanesePhoneTest : JapanesePhoneTests(size = "")

/** As the app looks at it: 720 pixels high */
class JapaneseSmallPhoneTest : JapanesePhoneTests(size = "small_")

/** An account that has played for years, on a phone with 2340x1080. The pictures were taken on 2027-01-02. */
abstract class JapanesePhoneTests(private val size: String) {
    private fun picture(name: String) = load(size + name)

    /** In the columns where the walk over the maps looks for them */
    private fun MenuPicture.has(title: MenuWord) =
        readers.menus.find(this, title, 0..110, 1200 + stage.shift(Side.Right)..stage.width) != null

    @TestFactory
    fun `marks and titles`() = mapOf(
        "rec1" to setOf(CloseList, MenuWord.RecordTitle),
        "rec15" to setOf(CloseList, MenuWord.RecordTitle),
        "rec2" to setOf(CloseList, MenuWord.RecordTitle),
        "ord" to setOf(MenuMark.ToTerminal, MenuWord.OrdealTitle),
        "cam" to setOf(MenuMark.ToTerminal),
        // A place of a map where the list of the interludes has led to
        "ql1" to setOf(CloseList, MenuMark.ToInterludes),
        "int4" to setOf(CloseList, MenuMark.TitleInterludes),
        "list3" to setOf(TitleTerminal, News),
        "room" to setOf(CloseList, MenuMark.TitleMyRoom),
        "pt3" to setOf(CloseList, MenuMark.TitleParty),
    ).map { (name, expected) ->
        DynamicTest.dynamicTest(name) {
            val picture = picture(name)
            val marks = MenuMark.entries.filter { readers.menus.find(picture, it) != null }
            val titles = listOf(MenuWord.RecordTitle, MenuWord.OrdealTitle).filter { picture.has(it) }

            assertEquals(expected, (marks + titles).toSet())
        }
    }

    @Test
    fun `banners of the main records`() {
        fun seen(name: String) = listOf(
            MenuWord.RecordBanner,
            MenuWord.BrightRecordBanner,
            MenuWord.InterludeBanner,
            MenuWord.OrdealBanner,
        ).mapNotNull { word -> readers.menus.find(picture(name), word, 170..860)?.let { word to it.y } }.toMap()
        val free = FreeQuestReader(JapaneseSamples.pictures("free_quests"))

        // The number is read as the walk over the maps does
        fun name(name: String, y: Int) = picture(name).let {
            free.nameOf(Look(it.crop(1530 + it.stage.shift(Side.Right), y - 30, 168, 60)))
        }

        assertEquals(mapOf(MenuWord.BrightRecordBanner to 465, MenuWord.OrdealBanner to 712), seen("list2"))
        assertEquals(mapOf(MenuWord.RecordBanner to 657), seen("list3"))
        assertEquals(
            listOf("record_2", "record_1", "record_1_5", "record_1_5"),
            listOf(name("list2", 465), name("list3", 657), name("list3", 404), name("b4", 591)),
        )
        val chapters = ChapterReader(AccountSamples.pictures("banners", "Jp"))
        assertEquals(setOf(106, 107), chapters.read(picture("rec1")).keys)
        assertEquals(setOf(202, 203, 204), chapters.read(picture("rec15")).keys)
        assertEquals(setOf(403, 404, 405), chapters.read(picture("rec2")).keys)
    }

    /** Those that are locked are dark, also if they only lead to a map. */
    @Test
    fun `open quests of servants`() {
        fun rows(name: String) = ServantQuestReader.read(picture(name)).map { it.y }

        assertEquals(listOf(735), rows("int1"))
        assertEquals(emptyList(), rows("int5"))
        val seen = rows("ru1")
        assertEquals(3, seen.size)
        assertTrue(seen.zip(listOf(173, 454, 735)).all { (at, expected) -> at in expected - 1..expected + 1 }, "$seen")
    }

    // -- servants ---------------------------------------------------------------------------------

    /** The first two are Grand Servants, with one more row of numbers */
    @Test
    fun `Fous and quests`() = assertEquals(
        listOf(
            DetailReader.Head(2000, 2000, doneNp = 1, doneSkills = 2),
            DetailReader.Head(1000, 1900, doneNp = 0, doneSkills = 0),
            DetailReader.Head(1000, 1000, doneNp = 0, doneSkills = 0),
            DetailReader.Head(0, 0, doneNp = 0, doneSkills = 0),
            DetailReader.Head(0, 1000, doneNp = 0, doneSkills = 0),
        ),
        listOf("d2_0", "code7", "d3_0", "d4_0", "d5_0").map { readers.details.head(picture(it)) },
    )

    @Test
    fun `levels of skills`() {
        fun page(name: String) = readers.details.page(picture(name))
        fun levels(name: String, isOwn: Boolean) = page(name).skills.filter { it.isOwn == isOwn }.map { it.level }

        assertEquals(listOf(10, 10, 7), levels("d3_1", isOwn = true))
        assertEquals(listOf(9, 10, 10), levels("d4_1", isOwn = true))
        assertEquals(listOf(10, 8, 10), levels("d5_1", isOwn = true))
        assertEquals(listOf(0, 1, 1), page("d2_1").skills.map { it.upgrades })
        // The name of the first one is long, and has a triangle behind its level
        assertEquals(listOf(10, 1, 8), levels("j129b", isOwn = true))
        assertEquals(listOf(1, 0, 0), page("j129b").skills.map { it.upgrades })
        // Append skills
        assertEquals(listOf(0, 10, 0, 0), levels("d5_3", isOwn = false))
        assertEquals(listOf(1, 2), listOf("d2_4", "d3_5").map { page(it).np })
    }

    @Test
    fun `Command Codes`() {
        fun codes(name: String) = picture(name).let { readers.codes.read(it, readers.codes.find(it)!!) }

        assertEquals(listOf(180, 197, 186, 78, 93), codes("code1"))
        assertEquals(List(5) { 0 }, codes("d3_6"))
    }

    @Test
    fun `the list of servants`() {
        val tiles = listOf("lv1", "lv2").flatMap { readers.lists.read(picture(it), ListLayout.Origins) }

        assertEquals(
            listOf(
                461, 302, 2, 450, 394, 15, 143, 478, 452, 385, 284, 474,
                199, 154, 247, 106, 418, 459, 441, 444, 417, 1, 402, 470,
            ),
            tiles.take(24).map { it.card?.number },
        )
        assertEquals(List(22) { 100 } + List(26) { 90 }, tiles.map { it.level })
        // Touko (490) and the two of Prelati on one card (467) came with the game data of 2027-01-02. Nobody is ever taken for
        // somebody else
        val late = tiles.drop(24).slice(5..6).map { it.card?.number }
        assertEquals(emptyList(), late.filter { it != null && it !in listOf(490, 467) })
        println("Touko and Prelati: $late")
        assertEquals(
            emptyList(),
            tiles.drop(24).withIndex().filter {
                it.value.card == null && it.index !in 5..6
            }.map { it.index },
        )
        assertEquals(803, readers.total(picture("lv1"), Point(148, 193, Side.Left)))
        assertEquals(869, readers.total(picture("ce1"), Point(430, 193, Side.Left)))
    }

    /** The game doesn't count these on its tab. One of them had another flag in the data, and the whole list was refused. */
    @Test
    fun `Craft Essences of bonds`() {
        val bonds = listOf("cea0", "cea1", "cea2", "cea3", "cea4").flatMap { page ->
            readers.lists.read(picture(page), ListLayout.Origins, readers.craftEssences)
        }.mapNotNull { it.card }.filter { it.isBond }.map { it.number }.toSet()

        // 897 cards in the list, and 873 on the tab
        assertEquals(24, bonds.size)
        assertTrue(2533 in bonds)
    }

    /** Somebody wears these. The label about that touches the numbers of a card that can get to level 100. */
    @Test
    fun `levels below a label`() {
        val pages = (0..8).associateWith {
            readers.lists.read(picture("cea$it"), ListLayout.Origins, readers.craftEssences)
        }
        fun level(page: Int, number: Int) =
            pages.getValue(page).first { it.card?.number == number }.let { it.level to it.maxLevel }

        assertEquals(43 to 100, level(5, 2546))
        assertEquals(16 to 100, level(6, 2052))
        assertEquals(15 to 100, level(7, 2233))
        assertEquals(emptyList(), pages.values.flatten().filter { it.level == null }.map { it.likely?.name })
    }

    /**
     * Whoever has every skill at 10 is dark there, and the first rows are mostly Grand Servants, whose strips have a pattern. The app
     * looks at the screen at 720 pixels, and lost the list there.
     */
    @Test
    fun `the list of skills begins with dark Grand Servants`() =
        readers.lists.read(picture("sk0"), ListLayout.Skills).let { tiles ->

            assertEquals(listOf(284, 474, 199, 154, 247, 106, 418, 459, 441, 444), tiles.map { it.card?.number })
            assertEquals(listOf(8, 8, 8), tiles[3].skills)
            assertEquals(listOf(10, 7, 7), tiles[7].skills)
        }

    /** Without a star the strip is black, and that is no metal. At the end of a page he was left out, and the whole list was refused. */
    @Test
    fun `Angra Mainyu is the last one on a page`() =
        readers.lists.read(picture("angra"), ListLayout.Skills).let { tiles ->

            assertEquals(10, tiles.size)
            assertEquals(107, tiles[9].card?.number)
            assertEquals(55 to listOf(1, 1, 1), tiles[9].level to tiles[9].skills)
        }

    /** More than an Int holds */
    @Test
    fun `billions of QP`() {
        assertEquals(List(3) { 4_174_889_450 }, listOf("e2", "e4", "e6").map { readers.qp(picture(it)) })
        assertEquals(5_000_000, readers.neededQp(picture("e4")))
        val account = Account(qp = 4_174_889_450)
        assertEquals(account.qp, Account.parse(account.toJson()).qp)
    }

    // -- other screens ----------------------------------------------------------------------------

    @Test
    fun items() {
        fun items(name: String) =
            readers.items.read(picture(name)).filter { it.key.isNotEmpty() }.map { "${it.key} ${it.count}" }

        assertEquals(
            listOf(
                "saint_quartz 4",
                "saint_quartz 16",
                "sq_fragment 4",
                "mana_prism 5429",
                "pure_prism 14",
                "rare_prism 116",
                "pure_leaf 13070",
            ),
            items("items1"),
        )
        assertEquals(
            listOf("sapling 4014", "bronze_apple 174", "cobalt_apple 39", "silver_apple 52", "golden_apple 67"),
            items("items2").drop(1),
        )
    }

    @Test
    fun apples() {
        val walk =
            AppleWalk(mockk(), JapaneseSamples.pictures("apples"), listOf(BattleSamples.asset("Jp/ok.png"))) { true }
        fun rows(name: String) = (RefillResourceEnum.entries - RefillResourceEnum.SQ).mapNotNull { kind ->
            walk.row(picture(name), kind)?.let {
                kind to
                    it
            }
        }.toMap()

        assertEquals(mapOf(RefillResourceEnum.Silver to 706, RefillResourceEnum.Gold to 485), rows("ap1"))
        assertEquals(
            mapOf(RefillResourceEnum.Copper to 744, RefillResourceEnum.Bronze to 523, RefillResourceEnum.Silver to 301),
            rows("ap2"),
        )
    }

    @Test
    fun missions() {
        val assets = File("../app/src/main/assets/servers/Jp/quests")
        val weekly = WeeklyReader(
            QuestLetters(File(assets, "mission_letters.bin").readBytes()),
            MissionBook(File(assets, "missions.json").readText()),
            JapaneseSamples.pictures("missions"),
            JapaneseSamples.pictures("mission_digits"),
            MenuFont.JAPANESE,
        )
        val seen = listOf("wk1", "wk2", "wk3").flatMap { weekly.read(picture(it)) }

        assertEquals(listOf(6, 3, 15, 15, 5, 20, 40), seen.map { it.wanted })
        assertEquals(seen.map { it.wanted }, seen.map { it.done })
        assertEquals(20 to 4, MissionReader(readers.items).counts(picture("wk1")))
    }

    @Test
    fun summons() {
        val reader = SummonReader(
            readers.items,
            readers.menus,
            JapaneseSamples.pictures("card_digits"),
            BattleSamples.asset("En/friend_summon.png"),
            readers.items.withDigits(AccountSamples.pictures("price_digits", "Jp")),
        )
        val quartz = picture("sm2")
        val friends = picture("sm3")

        // The price is that of eleven, and not that of the daily one, which takes what was paid for
        assertEquals(SummonReader.Screen.Banner, reader.screen(quartz, SummonKind.SaintQuartz))
        assertEquals(
            30 to 20,
            reader.price(quartz, SummonKind.SaintQuartz) to reader.counter(quartz, SummonKind.SaintQuartz),
        )
        assertNull(reader.screen(quartz, SummonKind.FriendPoints))
        assertEquals(SummonReader.Screen.Banner, reader.screen(friends, SummonKind.FriendPoints))
        assertEquals(
            0 to 340_885,
            reader.price(friends, SummonKind.FriendPoints) to reader.counter(friends, SummonKind.FriendPoints),
        )
    }

    @Test
    fun `a party`() {
        val marks = JapaneseSamples.pictures("marks")
        val reader = PartyScreenReader(
            JapaneseSamples.pictures("party_digits"),
            PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code")),
            PartyNumberReader(
                JapaneseSamples.pictures("party_stat_digits"),
                JapaneseSamples.pictures("party_level_digits"),
            ),
        )
        val party = load("small_pt3").screen.let { reader.read(it, centerX = it.width) }

        assertEquals(
            listOf(
                "80 13527 9794 [1, 1, 1] 5",
                "90 14081 12616 [10, 10, 10] 1",
                "100 16619 11575 [10, 10, 10] 4",
                "90 14537 13016 [1, 1, 3] 1",
            ),
            listOf(0, 2, 4, 5).map { place -> party.levels.getValue(place).run { "$level $hp $atk $skills $np" } },
        )
    }

    internal companion object {
        fun load(name: String) = MenuPicture(
            BattleSamples.load(BattleSamples.local(File("src/test/resources/battle-hud-jp/phone-0102/$name.png"))),
        )

        /** With everything that only Japan has, as in the app */
        val readers by lazy {
            fun assets(path: String) = File("../app/src/main/assets/$path")
            fun catalog(at: String) = Catalog.parse(
                assets("$at/catalog.json").readText(),
                assets("$at/command_codes.json").readText(),
            )
            fun faces(path: String) = FaceBook(assets(path).readBytes())
            val korean = catalog("account")
            val added = catalog("servers/Jp/account")
            val catalog = korean + added
            val places = added.craftEssences.keys.toList()

            AccountReaders.of(
                catalog,
                servants = faces("faces/faces.bin").plus(faces("servers/Jp/faces/faces.bin")),
                craftEssences = faces("faces/ces.bin").plus(faces("servers/Jp/faces/ces.bin")) { place ->
                    places[place - 1].takeIf { it !in korean.craftEssences }?.let(catalog::placeOf)
                },
                materials = faces("faces/materials.bin"),
                pictures = JapaneseSamples::pictures,
                codes = {
                    listOf("Kr", "Jp").flatMap { assets("$it/command_codes").listFiles()!!.toList() }
                        .associate { it.nameWithoutExtension to BattleSamples.load(it) }
                },
                itemPictures = listOf("Kr", "Jp").flatMap { assets("$it/items").listFiles()!!.toList() }
                    .associate { it.nameWithoutExtension to BattleSamples.load(it) },
                font = MenuFont.JAPANESE,
            )
        }
    }
}
