package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.PartyCardReader
import io.github.fate_grand_automata.scripts.fgagent.PartyPlaces
import io.github.fate_grand_automata.scripts.fgagent.PartyScreenReader
import io.github.fate_grand_automata.scripts.fgagent.QuestAtlas
import io.github.fate_grand_automata.scripts.fgagent.QuestLetters
import io.github.fate_grand_automata.scripts.fgagent.TouchWords
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.PartyReaders
import io.github.fate_grand_automata.scripts.fgagent.party.PartyWalk
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import java.io.File
import kotlin.test.Test
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * Walks of the app in the real game, see [LivePhone]. Each of them does what its name says, and that can't be taken back. Start
 * one alone, on any screen with the MENU button:
 *
 *     LIVE_ADB=adb LIVE_SERIAL=127.0.0.1:16384 LIVE_WHO="12 50 2 1" gradlew :scripts:test --tests "*LiveGameTest*skill*" -i
 */
class LiveGameTest {
    private val phone = LivePhone()

    /** The numbers that a test asks for in the environment variable `LIVE_WHO` */
    private val who by lazy { assertNotNull(System.getenv("LIVE_WHO")).split(' ').map { it.toInt() } }

    private val costs = GrowthCosts.parse(File("../app/src/main/assets/account/costs.json").readText())
    private val menu = BattleSamples.asset("En/menu.png").let(GrayImage::of)

    private val buttons by lazy {
        RaiseButtons(
            listOf("ok-kr", "ok").map {
                BattleSamples.asset("Kr/$it.png")
            },
            BattleSamples.asset("Kr/close.png"),
        )
    }

    private fun raiseWalk() = RaiseWalk(phone, AccountSamples.readers, buttons, BattleSamples.asset("Kr/execute.png"))

    private fun missionWalk() = MissionWalk(
        phone,
        AccountSamples.readers.menus,
        MissionReader(AccountSamples.readers.items),
        TouchWords(BattleSamples.asset("Kr/touch_screen.png")),
    )

    private fun hasMenu(): Boolean {
        val picture = phone.look().screen
        val gray = GrayImage.of(picture)

        return (menu.findFast(gray)?.score ?: 0.0) > 0.8
    }

    private fun summonWalk(): SummonWalk {
        val reader = SummonReader(
            AccountSamples.readers.items,
            AccountSamples.readers.menus,
            AccountSamples.pictures("card_digits"),
            BattleSamples.asset("En/friend_summon.png"),
        )

        return SummonWalk(phone, AccountSamples.readers.menus, reader, ::hasMenu)
    }

    /** `LIVE_WHO`: collection number, level of the servant, which skill from 1 and its level */
    @Test
    fun `one level of a skill`() {
        val (servant, level, skill, from) = who
        val cost = assertNotNull(costs.skill(servant, from))
        println("It takes $cost")

        assertTrue(raiseWalk().raiseSkill(servant, level, skill, cost))
    }

    /** `LIVE_WHO`: collection number, level of the servant, and how often it has ascended */
    @Test
    fun `an ascension`() {
        val (servant, level, done) = who
        val cost = assertNotNull(costs.ascension(servant, done))
        println("It takes $cost")

        assertTrue(raiseWalk().ascend(servant, level, cost))
    }

    /** `LIVE_WHO`: collection number and level of the servant */
    @Test
    fun `embers for a servant`() {
        val (servant, level) = who

        assertTrue(raiseWalk().raise(servant, level))
    }

    /** Raises the Craft Essence that is chosen on the screen for that, with the ones that the dialog of the game allows */
    @Test
    fun `a Craft Essence`() {
        val walk = EssenceWalk(phone, AccountSamples.readers.menus, buttons)
        println("It ended with ${walk.raise()} after ${walk.times} times")
    }

    /** `LIVE_WHO`: how many times ten */
    @Test
    fun `summons with Friend Points`() = with(summonWalk()) {
        open()
        println("${tens()} times ten are possible, and there is ${quartz()} quartz")
        summonTens(who.single())
        leave()
    }

    @Test
    fun `mission rewards`() {
        val walk = missionWalk()
        println("They gave ${walk.visit()}")
    }

    /** `LIVE_WHO`: how much Saint Quartz there should be. What is missing comes from fragments */
    @Test
    fun `quartz from fragments`() {
        val walk = missionWalk()
        println(walk.visit(takes = false, quartz = who.single()))
    }

    /** Only looks */
    @Test
    fun `who is picked up`() = with(summonWalk()) {
        open()
        println(pickups())
        leave()
    }

    /** `LIVE_WHO`: who is picked up on the banner */
    @Test
    fun `eleven summons with quartz`() = with(summonWalk()) {
        open()
        println("${summonEleven(who) { true }} quartz are left")
        leave()
    }

    /** `LIVE_WHO`: which [DailyQuest.Kind], from 0, and its level. Opens it and stops there, which costs nothing */
    @Test
    fun `a daily quest`() {
        val (kind, level) = who
        val walk = DailyWalk(phone, AccountSamples.readers.menus, DailyQuestReader(AccountSamples.pictures("daily"))) {
            AccountSamples.readers.menus.find(phone.look(), MenuMark.TitleDaily) == null
        }

        println(walk.open(DailyQuest.Kind.entries[kind], level))
    }

    /** Opens the next one that was not cleared yet, and stops there, which costs nothing */
    @Test
    fun `a free quest`() {
        val walk =
            FreeQuestWalk(
                phone,
                AccountSamples.readers.menus,
                FreeQuestReader(AccountSamples.pictures("free_quests")),
                ChapterReader(AccountSamples.pictures("banners")),
                object : ChapterNotes {
                    override fun get(chapter: String) = null
                    override fun save(chapter: String, number: String) = Unit
                },
                ::println,
            ) {
                AccountSamples.readers.menus.find(phone.look(), MenuMark.CloseList) == null
            }

        println(walk.open())
    }

    private val assets = File("../app/src/main/assets")
    private val atlas by lazy { QuestAtlas(File(assets, "quests/free_quests.json").readText()) }

    private fun farmWalk() = FarmWalk(
        phone,
        AccountSamples.readers.menus,
        ChapterReader(AccountSamples.pictures("banners")),
        PlaceReader(QuestLetters(File(assets, "quests/letters.bin").readBytes())),
        FreeQuestReader(AccountSamples.pictures("free_quests")),
        atlas,
    ) {
        AccountSamples.readers.menus.find(phone.look(), MenuMark.CloseList) == null
    }

    /** Only reads them */
    @Test
    fun `the weekly missions`() {
        val reader = WeeklyReader(
            QuestLetters(File(assets, "quests/mission_letters.bin").readBytes()),
            MissionBook(File(assets, "quests/missions.json").readText()),
            AccountSamples.pictures("missions"),
            AccountSamples.pictures("mission_digits"),
        )
        val walk = missionWalk()

        println(walk.weekly(reader))
    }

    /** Only looks for them */
    @Test
    fun `the chapters`() = println(farmWalk().chapters())

    /** `LIVE_WHO`: the number of the quest at Atlas Academy. Opens it and stops there, which costs nothing */
    @Test
    fun `a quest for the missions`() {
        val all = atlas.quests(atlas.wars.map { it.war }.toSet()).filterIsInstance<FarmQuest.Free>()

        println(farmWalk().open(all.single { it.quest.id == who.single() }))
    }

    /**
     * Takes everybody out of a party, puts others in, and saves it. `LIVE_WHO`: the number of the party, and of every member its
     * collection number, its level and its Craft Essence, 0 = none. If somebody isn't there, all is taken back.
     */
    @Test
    fun `a party`() {
        val members = who.drop(1).chunked(3) { (servant, level, craftEssence) ->
            PartyMember(servant, level, craftEssence.takeIf { it > 0 })
        }
        val readers = PartyReaders.of(AccountSamples.readers, AccountSamples.pictures("item_digits"))

        println(PartyWalk(phone, readers, PartyCosts(AccountSamples.catalog), ::println).put(who[0]) { members })
    }

    /** Only looks, and puts the sorting back. `LIVE_WHO`: 0 = servants, 1 = Craft Essences, 2 = embers, 3 = items */
    @Test
    fun `what the account has`() {
        val walk = AccountWalk(phone, AccountSamples.readers, Account(), ScanReport())

        println("It has " + listOf(walk::servants, walk::craftEssences, walk::embers, walk::items)[who.single()]())
    }

    /** Only looks, and puts the sorting back. Stops after so many pages: `LIVE_WHO` */
    @Test
    fun `the details of servants`() {
        val walk = AccountWalk(phone, AccountSamples.readers, Account(), ScanReport(say = ::println))
        var pages = 0
        val start = System.nanoTime()
        fun show(account: Account) = account.servants.forEach {
            println("${AccountSamples.catalog.servants[it.number]?.name}: $it")
        }
        try {
            walk.details {
                println(
                    "Page ${++pages} after ${(System.nanoTime() - start) / 1_000_000_000} s, unclear: ${it.unclear}",
                )
                if (pages == who.single()) {
                    show(it)
                    throw InterruptedException()
                }
            }.let(::show)
        } catch (_: InterruptedException) {
        }
    }

    /** Looks, and leaves the party with the one that it has */
    @Test
    fun `the Mystic Codes`() {
        val marks = AccountSamples.pictures("marks")
        val places = PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code"))
        val book = MysticCodeBook(AccountSamples.pictures("mystic_codes"))

        println(EquipmentWalk(phone, AccountSamples.readers.menus, book, places::equipmentButton).owned())
    }

    /** Only looks at the party screen that is there */
    @Test
    fun `who is in the party`() {
        val marks = AccountSamples.pictures("marks")
        val places = PartyPlaces(marks.getValue("party_cost"), marks.getValue("party_mystic_code"))
        val cards = PartyCardReader(
            faces = FaceBook(File(assets, "faces/faces.bin").readBytes()),
            craftEssences = AccountSamples.pictures("ces"),
            MysticCodeBook(AccountSamples.pictures("mystic_codes")),
            limitBreak = marks.getValue("limit_break"),
            places,
        )
        val screen = phone.look().screen
        val party = PartyScreenReader(AccountSamples.pictures("party_digits"), places).read(screen, screen.width)

        println("It has $party")
        println("It has ${cards.read(screen, screen.width, party.places)}")
    }

    /** Eats one in the window for AP, which has to be open. `LIVE_WHO`: which [RefillResourceEnum], from 0 */
    @Test
    fun `an apple`() {
        val title = BattleSamples.asset("En/stamina.png").let(GrayImage::of)
        val walk = AppleWalk(
            phone,
            AccountSamples.pictures("apples"),
            listOf("ok-kr", "ok").map { BattleSamples.asset("Kr/$it.png") },
        ) { (title.findFast(GrayImage.of(phone.look().screen))?.score ?: 0.0) > 0.8 }

        println(walk.eat(listOf(RefillResourceEnum.entries[who.single()])))
    }

    /** Only looks at the screen that is there */
    @Test
    fun `what the app sees`() {
        val picture = phone.look()

        println(
            MenuMark.entries.mapNotNull { mark ->
                AccountSamples.readers.menus.find(picture, mark)?.let { mark to it }
            },
        )
    }
}
