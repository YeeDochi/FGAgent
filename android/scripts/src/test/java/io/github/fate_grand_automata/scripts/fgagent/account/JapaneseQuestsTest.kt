package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.QuestRowReader
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle
import io.github.fate_grand_automata.scripts.fgagent.StoryMenuReader
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.mockk.mockk
import kotlinx.serialization.json.Json
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import java.io.File
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** What the Japanese game shows about daily quests, missions, summons and apples. */
class JapaneseQuestsTest {
    private fun picture(name: String) = JapaneseSamples.picture(name)
    private val menus get() = JapaneseSamples.readers.menus
    private val items get() = JapaneseSamples.readers.items

    @Test
    fun `daily quests`() {
        val reader = DailyQuestReader(JapaneseSamples.pictures("daily"))

        for (name in listOf("daily", "daily_end")) println(name + reader.read(picture(name)))
    }

    // -- free quests ------------------------------------------------------------------------------

    private val atlas by lazy { QuestAtlas(File(assets, "free_quests.json").readText()) }
    private val places by lazy { PlaceReader(QuestLetters(File(assets, "letters.bin").readBytes())) }
    private val free by lazy { FreeQuestReader(JapaneseSamples.pictures("free_quests")) }

    @Test
    fun `chapters on the Terminal`() {
        val chapters = ChapterReader(AccountSamples.pictures("banners", "Jp"))

        assertEquals(setOf(100, 101), chapters.read(picture("terminal_chapters")).keys)
        assertEquals(setOf(100), chapters.read(picture("terminal_interlude")).keys)
        assertPlace(1402, 574, "terminal_interlude", MenuWord.InterludeBanner)
    }

    @Test
    fun `places of a map`() {
        val war = atlas.wars.first { it.war == 100 }
        for ((name, seen) in listOf("map_fuyuki" to 3, "map_fuyuki_middle" to 3)) {
            val offset = places.locate(picture(name), war.places)
            println(
                "$name $offset " +
                    war.places.filter { offset != null && places.shows(picture(name), it, offset) }.map { it.name } +
                    seen,
            )
        }
    }

    @Test
    fun `a free quest in the list of a place`() {
        val rows = free.rows(picture("free_quest"))

        assertEquals(1, rows.size)
        assertEquals(1, free.quests(picture("free_quest")).size)
    }

    /** 前回実行 stands on a label close above the name. The mark swings up and down, so each of the screens has it elsewhere. */
    @Test
    fun `the name of a story quest below a label`() {
        val names = Json.decodeFromString<Map<Int, String>>(File(assets, "names.json").readText())
        val battles = File("../app/src/main/assets/story").listFiles()!!.sorted()
            .flatMap { StoryBattle.parse(it.readText(), names) }
        val quests = QuestRowReader(QuestLetters(File(assets, "letters.bin").readBytes()), battles)
        val menu = StoryMenuReader(
            BattleSamples.asset("Kr/marks/next.png"),
            BattleSamples.asset("Jp/marks/close_list.png"),
            BattleSamples.asset("Jp/marks/to_terminal.png"),
        )
        val seen = (1..5).map { i ->
            val screen = BattleSamples.load(
                BattleSamples.local(File("src/test/resources/battle-hud-jp/quest_last_$i.png")),
            )
            val at = checkNotNull(menu.nextQuest(screen))
            val next = quests.read(screen, at)
            val best = quests.steady(screen, at)?.let { quests.scores(screen, it).take(2) }

            "${next?.name} ${next?.phase} $at $best"
        }

        assertEquals(List(5) { "永遠の都 4" }, seen.map { it.split(' ').take(2).joinToString(" ") }, seen.toString())
    }

    // -- missions ---------------------------------------------------------------------------------

    private val assets = File("../app/src/main/assets/servers/Jp/quests")
    private val book = MissionBook(File(assets, "missions.json").readText())
    private val letters = QuestLetters(File(assets, "mission_letters.bin").readBytes())
    private val weekly by lazy {
        WeeklyReader(
            letters,
            book,
            JapaneseSamples.pictures("missions"),
            JapaneseSamples.pictures("mission_digits"),
            MenuFont.JAPANESE,
        )
    }

    @TestFactory
    fun `weekly missions`() = mapOf(
        "missions_weekly" to listOf("인 서번트 3/3", "모든 적 20/20", "모든 적 40/40"),
        "missions_weekly_middle" to listOf("모든 적 40/40", "all 3/6", "천 13/15"),
        "missions_weekly_end" to listOf("인간형 13/15", "초거대 0/5"),
    ).map { (name, missions) ->
        DynamicTest.dynamicTest(name) {
            assertEquals(missions, weekly.read(picture(name)).map { "${text(it.goal)} ${it.done}/${it.wanted}" })
        }
    }

    private fun text(goal: MissionGoal?) = when (goal) {
        is MissionGoal.EnemyTrait -> goal.word
        MissionGoal.All -> "all"
        else -> "$goal"
    }

    @Test
    fun `every sentence and every word can be drawn`() {
        for (sentence in book.sentences) {
            assertTrue(letters.hasAll(sentence.text.replace(Regex("""\{\w+\}"""), "")), sentence.text)
        }
        for (word in book.traits.keys) assertTrue(letters.hasAll(word), word)
        assertTrue(letters.hasAll("0123456789"))
    }

    @Test
    fun `the missions and the shop`() {
        val reader = MissionReader(items)

        assertEquals(MissionReader.Tab.Daily, MissionReader.tab(picture("missions_daily")))
        assertEquals(MissionReader.Tab.Weekly, MissionReader.tab(picture("missions_weekly")))
        assertEquals(false, reader.hasRewards(picture("missions_weekly")))
        assertEquals(11 to 40, reader.counts(picture("missions_weekly")))
        assertEquals(1, reader.amount(picture("shop_offer")))
        assertPlace(1254, 934, "missions_receive", MenuWord.Receive)
        assertPlace(1218, 295, "shop", MenuWord.FragmentOffer)
    }

    private fun assertPlace(x: Int, y: Int, name: String, word: MenuWord) {
        val found = menus.find(picture(name), word, 100..1079)

        assertTrue(found != null && abs(found.x - x) < 12 && abs(found.y - y) < 12, "$word is at $found")
    }

    // -- summons ----------------------------------------------------------------------------------

    private val summons by lazy {
        SummonReader(
            items,
            menus,
            JapaneseSamples.pictures("card_digits"),
            BattleSamples.asset("En/friend_summon.png"),
            items.withDigits(AccountSamples.pictures("price_digits", "Jp")),
        )
    }

    @Test
    fun `a banner for quartz`() = with(SummonKind.SaintQuartz) {
        val banner = picture("summon")

        assertEquals(SummonReader.Screen.Banner, summons.screen(banner, this))
        assertEquals(30, summons.price(banner, this))
        assertEquals(11, summons.counter(banner, this))
        assertNull(summons.screen(banner, SummonKind.FriendPoints))
        assertPlace(154, 1048, "summon", MenuWord.SummonOwned)
        assertTrue(summons.isPageOpen(picture("summon_page")))
        assertEquals(listOf(490), summons.pickup(picture("summon_page")))
    }

    @Test
    fun `the banner for Friend Points`() = with(SummonKind.FriendPoints) {
        val banner = picture("summon_friends")

        assertEquals(SummonReader.Screen.Banner, summons.screen(banner, this))
        assertEquals(0, summons.price(banner, this))
        assertEquals(1520, summons.counter(banner, this))
        assertEquals(false, summons.offersHundred(banner))
        assertNull(summons.screen(banner, SummonKind.SaintQuartz))
    }

    // -- windows and buttons ----------------------------------------------------------------------

    /** The title is still there behind the question whether the battle goes on. */
    @TestFactory
    fun `windows and buttons`() = mapOf(
        "title" to setOf(Marks.TitleLink),
        "battle_goes_on" to setOf(Marks.TitleLink, Marks.ContinueBattle),
        "start_scene" to setOf(Marks.StartSceneQuestion, Marks.StartYes),
        "party_after_scene" to setOf(Marks.StartBattle),
        "stop_question" to setOf(Marks.StopQuestion),
        "defeat" to emptySet(),
        "gate" to emptySet(),
    ).map { (name, marks) ->
        DynamicTest.dynamicTest(name) {
            val shown = picture(name).gray

            assertEquals(marks, WINDOWS.filterValues { (it.findFast(shown)?.score ?: 0.0) > 0.8 }.keys)
        }
    }

    // -- apples -----------------------------------------------------------------------------------

    /** There are none on this account, so all of them are dark. */
    @Test
    fun `no apple is there`() {
        val walk =
            AppleWalk(mockk(), JapaneseSamples.pictures("apples"), listOf(BattleSamples.asset("Jp/ok.png"))) { true }

        for (name in listOf("apples", "apples_end")) {
            for (kind in RefillResourceEnum.entries - RefillResourceEnum.SQ) {
                assertNull(walk.row(picture(name), kind), "$kind in $name")
            }
        }
    }

    private companion object {
        val WINDOWS by lazy {
            listOf(
                Marks.TitleLink,
                Marks.ContinueBattle,
                Marks.StartSceneQuestion,
                Marks.StartYes,
                Marks.StartBattle,
                Marks.StopQuestion,
            ).associateWith { mark ->
                GrayImage.of(BattleSamples.asset("Jp/${mark.file}")).let {
                    it.resizeCubic(
                        it.width * 3 / 2,
                        it.height * 3 / 2,
                    )
                }
            }
        }
    }
}
