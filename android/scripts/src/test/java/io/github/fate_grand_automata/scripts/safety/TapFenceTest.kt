package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.fate_grand_automata.scripts.fgagent.places
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.fate_grand_automata.scripts.models.EnemyTarget
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.skills
import io.github.fate_grand_automata.scripts.modules.Withdraw
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.ExitManager
import io.github.lib_automata.GestureService
import io.github.lib_automata.Location
import io.github.lib_automata.Match
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.RealClicker
import io.github.lib_automata.RealSwiper
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.Runs
import io.mockk.every
import io.mockk.just
import io.mockk.mockk
import io.mockk.verify
import io.mockk.verifyOrder
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue
import kotlin.time.Duration

class TapFenceTest {
    private class Phone(size: Size = Size(1920, 1080)) {
        val places = locations(size, withBattle = true)
        val shown = mutableMapOf<Enum<*>, Seen>()
        var looks = 0
        var onWait: () -> Unit = {}
        val exitManager = mockk<ExitManager> {
            every { wait(any()) } answers { onWait() }
            every { checkExitRequested() } just Runs
        }
        val eyes = mockk<FenceEyes> {
            every { look() } answers {
                looks++
                val now = shown.toMap()
                val find = { image: Enum<*>, place: Region -> now[image]?.takeIf { it.region in place } }
                find
            }
        }
        val prefs = mockk<IPreferences> {
            every { isRehearsal } returns false
            every { scriptMode } returns ScriptModeEnum.AiBattle
            every { gameServer } returns GameServer.Kr
            every { storyRevivals } returns 0
        }
        val fence = TapFence({ places }, eyes, exitManager, prefs)
        val rehearsal = RehearsalFence(prefs, { places }, { places(size) })

        val button = with(places) { Region(-150, 640, 300, 60).xFromCenter() }
        val quartz = with(places) { Region(-590, 300, 100, 100).xFromCenter() }

        fun defeat() = show(Images.Withdraw, button, 1.0)
        fun dialog() = show(Images.Withdraw, button, 0.4)
        val stone = with(places) { Region(-760, 580, 106, 60).xFromCenter() }
        val revive = middle(480, 854)

        /** In the story, with this many stones that the player allows */
        fun offersStones(allowed: Int) {
            every { prefs.scriptMode } returns ScriptModeEnum.AiStory
            every { prefs.storyRevivals } returns allowed
            defeat()
            show(Marks.ReviveStone, stone)
        }

        fun asksForStone() {
            dialog()
            show(Marks.ReviveStone, stone, 0.2)
            show(Marks.ReviveQuestion, with(places) { Region(-592, 548, 256, 56).xFromCenter() })
        }

        fun show(image: Enum<*>, at: Region, brightness: Double = 1.0) {
            shown[image] = Seen(at, brightness)
        }

        fun refuses(at: Location) = assertFailsWith<ForbiddenTapException> { fence.check(at) }
        fun middle(x: Int, y: Int) = with(places) { Location(x, y).xFromCenter() }
    }

    private val phones get() = listOf(Size(1920, 1080), Size(2340, 1080)).map(::Phone)

    @Test
    fun `a Spirit Vein Stone may be used as often as the player allows`() = phones.forEach { phone ->
        repeat(2) {
            phone.shown.clear()
            phone.offersStones(allowed = 2)
            // The same for Command Spells and Saint Quartz
            phone.refuses(phone.middle(0, 606))
            phone.refuses(phone.middle(630, 606))
            phone.fence.check(phone.stone.center)
            phone.asksForStone()
            phone.refuses(phone.places.withdrawCloseClick)
            phone.fence.check(phone.revive)
            // Once
            phone.refuses(phone.revive)
        }
        phone.shown.clear()
        phone.offersStones(allowed = 2)
        phone.refuses(phone.stone.center)
    }

    @Test
    fun `no stone is used if the player has not allowed it, or in another run`() = phones.forEach { phone ->
        phone.offersStones(allowed = 0)
        phone.refuses(phone.stone.center)

        phone.offersStones(allowed = 1)
        for (mode in ScriptModeEnum.entries - ScriptModeEnum.AiStory) {
            every { phone.prefs.scriptMode } returns mode
            phone.refuses(phone.stone.center)
        }
        phone.offersStones(allowed = 1)
        every { phone.prefs.gameServer } returns GameServer.Jp.Original
        phone.refuses(phone.stone.center)
    }

    @Test
    fun `the question has to name one stone, and to come from the button`() = phones.forEach { phone ->
        phone.offersStones(allowed = 1)
        phone.asksForStone()
        phone.refuses(phone.revive)

        phone.offersStones(allowed = 1)
        phone.shown -= Marks.ReviveQuestion
        phone.fence.check(phone.stone.center)
        phone.asksForStone()
        phone.shown -= Marks.ReviveQuestion
        phone.refuses(phone.revive)
        phone.asksForStone()
        // The dialog to withdraw has another OK, and nobody asked for it
        phone.refuses(phone.places.withdrawAcceptClick)
        // The player has switched it off in the meantime
        every { phone.prefs.storyRevivals } returns 0
        phone.refuses(phone.revive)
        every { phone.prefs.storyRevivals } returns 1
        phone.fence.check(phone.middle(-480, 854))
        phone.refuses(phone.revive)
    }

    @Test
    fun `any other screen is not restricted`() = phones.forEach { phone ->
        phone.fence.check(phone.middle(485, 720))

        assertEquals(1, phone.looks)
    }

    @Test
    fun `a defeat only allows to withdraw`() = phones.forEach { phone ->
        phone.defeat()

        phone.refuses(phone.middle(-400, 670))
        phone.refuses(phone.places.withdrawAcceptClick)
        phone.fence.check(phone.button.center)
        phone.dialog()
        phone.refuses(phone.middle(-485, 720))
        phone.fence.check(phone.button.center)
        phone.fence.check(phone.places.withdrawAcceptClick)
        phone.fence.check(phone.places.withdrawCloseClick)
    }

    @Test
    fun `no other dialog over a defeat is answered`() = phones.forEach { phone ->
        phone.dialog()

        phone.refuses(phone.places.withdrawAcceptClick)
        phone.refuses(phone.places.withdrawCloseClick)
        phone.refuses(phone.button.center)
    }

    @Test
    fun `a withdrawal of the last battle does not count for this one`() {
        val phone = Phone().apply { defeat() }
        phone.fence.check(phone.button.center)
        phone.shown.clear()
        phone.fence.check(phone.middle(0, 0))

        phone.dialog()
        phone.refuses(phone.places.withdrawAcceptClick)
    }

    @Test
    fun `the button may be hidden for a moment during a withdrawal`() {
        val phone = Phone().apply { defeat() }
        phone.fence.check(phone.button.center)

        for (hidden in listOf(phone.places.withdrawAcceptClick, phone.places.withdrawCloseClick)) {
            phone.shown.clear()
            phone.fence.check(hidden)
            phone.dialog()
            phone.fence.check(phone.button.center)
            phone.fence.check(phone.places.withdrawAcceptClick)
            phone.fence.check(phone.places.withdrawCloseClick)
        }
    }

    @Test
    fun `waits for a dialog that is still opening`() {
        val phone = Phone().apply { defeat() }
        phone.fence.check(phone.button.center)
        phone.onWait = { phone.dialog() }

        phone.fence.check(phone.places.withdrawAcceptClick)
    }

    /** Whoever taps it again has looked right before the question came up. */
    @Test
    fun `the button of the stones may be tapped once more under its question`() {
        val phone = Phone().apply { offersStones(allowed = 1) }
        phone.fence.check(phone.stone.center)
        phone.asksForStone()
        val question = phone.shown.remove(Marks.ReviveQuestion)!!
        phone.fence.check(phone.stone.center)
        phone.shown[Marks.ReviveQuestion] = question
        phone.fence.check(phone.stone.center)
        phone.fence.check(phone.revive)

        // Not for another stone, and not if somebody else has opened it
        phone.refuses(phone.stone.center)
        Phone().run {
            offersStones(allowed = 1)
            asksForStone()
            refuses(stone.center)
        }
    }

    @Test
    fun `waits for the question about a stone too`() {
        val phone = Phone().apply { offersStones(allowed = 1) }
        phone.fence.check(phone.stone.center)
        phone.onWait = { phone.asksForStone() }

        phone.fence.check(phone.revive)
    }

    @Test
    fun `a lost connection can be tried again over a defeat`() {
        val phone = Phone().apply { dialog() }
        val retry = phone.places.retryRegion.center

        phone.refuses(retry)
        phone.show(Images.Retry, Region(retry.x - 50, retry.y - 20, 100, 40))
        phone.fence.check(retry)
        phone.refuses(phone.places.withdrawAcceptClick)
    }

    @Test
    fun `AP is not refilled with Saint Quartz`() = phones.forEach { phone ->
        phone.show(Images.Stamina, phone.quartz)

        phone.refuses(phone.quartz.center)
        phone.refuses(phone.middle(500, 350))
        SafetyRules.refills.flatMap { phone.places.locate(it) }.forEach { phone.fence.check(it) }
        phone.fence.check(phone.places.staminaOkClick)
        phone.fence.check(phone.places.staminaCloseClick)
    }

    @Test
    fun `FGA still withdraws`() {
        for (isAgain in listOf(false, true)) {
            val phone = Phone().apply { defeat() }
            val real = mockk<RealClicker> {
                every { this@mockk(any(), any()) } answers {
                    if (firstArg<Location>() == phone.button.center) phone.dialog()
                }
            }
            val click = FencedClicker(real, phone.fence, phone.rehearsal, phone.exitManager)
            val taps = listOf(phone.button.center, phone.places.withdrawAcceptClick, phone.places.withdrawCloseClick)

            // `Withdraw` begins anew if it takes long
            repeat(if (isAgain) 2 else 1) { taps.forEach { click(it) } }

            taps.forEach { verify(exactly = if (isAgain) 2 else 1) { real(it, 1) } }
        }
    }

    @Test
    fun `nothing is tapped if it is refused`() {
        val phone = Phone().apply { defeat() }
        val real = mockk<RealClicker>()
        val click = FencedClicker(real, phone.fence, phone.rehearsal, phone.exitManager)

        assertFailsWith<ForbiddenTapException> { click(phone.places.withdrawAcceptClick, 3) }

        verify(exactly = 0) { real(any(), any()) }
    }

    @Test
    fun `one look is enough for many taps, and comes after a pause`() {
        val phone = Phone()
        val real = mockk<RealClicker> { every { this@mockk(any(), any()) } just Runs }

        FencedClicker(real, phone.fence, phone.rehearsal, phone.exitManager)(Location(5, 5), 15)

        assertEquals(1, phone.looks)
        verifyOrder {
            phone.exitManager.checkExitRequested()
            real(Location(5, 5), 15)
        }
    }

    @Test
    fun `a pause during the look does not hold back a tap on what was seen`() {
        val phone = Phone()
        var isPaused = false
        every { phone.exitManager.checkExitRequested() } answers { check(!isPaused) { "The tap would wait here" } }
        every { phone.eyes.look() } answers {
            isPaused = true
            val find = { _: Enum<*>, _: Region -> null }
            find
        }
        val gestures = mockk<GestureService> { every { click(any(), any()) } just Runs }
        val real = RealClicker(gestures, mockk { every { toScreen(any<Location>()) } answers { firstArg() } })

        FencedClicker(real, phone.fence, phone.rehearsal, phone.exitManager)(Location(5, 5), 1)

        verify { gestures.click(Location(5, 5), 1) }
    }

    /** @param tap what the game does with it, after the fence has let it through */
    private fun withdraw(phone: Phone, tap: (Location) -> Unit): Withdraw {
        val api = mockk<IFgoAutomataApi> {
            every { prefs.withdrawEnabled } returns true
            every { locations } returns phone.places
            every { images[any(), any()] } returns mockk()
            every { any<Duration>().wait(any()) } answers { phone.onWait() }
            every { any<Region>().find(any<Pattern>(), any()) } answers {
                phone.shown[Images.Withdraw]?.let { Match(it.region, 0.9) }
            }
            every { any<Region>().click(any()) } answers { callOriginal() }
            every { any<Location>().click(any()) } answers {
                val at = args.filterIsInstance<Location>().single()
                phone.fence.check(at)
                tap(at)
            }
        }

        return Withdraw(api, phone.eyes)
    }

    @Test
    fun `FGA withdraws, also if the game does not take the first tap`() {
        for (missed in 0..1) {
            val phone = Phone().apply { defeat() }
            var left = missed
            val done = mutableListOf<String>()
            val withdraw = withdraw(phone) { at ->
                when (at) {
                    phone.button.center -> if (left-- <= 0) phone.dialog()

                    phone.places.withdrawAcceptClick -> {
                        done += "withdraw"
                        phone.shown.clear()
                    }

                    phone.places.withdrawCloseClick -> done += "close"
                }
            }

            repeat(missed) {
                withdraw.withdraw()
                assertEquals(0, withdraw.count)
            }
            withdraw.withdraw()

            assertEquals(1, withdraw.count)
            assertEquals(listOf("withdraw", "close"), done)
        }
    }

    @Test
    fun `FGA does not close anything while the button is still there`() {
        val phone = Phone().apply { defeat() }
        val taps = mutableListOf<Location>()

        val withdraw = withdraw(phone) { at ->
            taps += at
            if (at == phone.button.center) phone.dialog() else phone.defeat()
        }
        withdraw.withdraw()

        assertEquals(0, withdraw.count)
        assertEquals(listOf(phone.button.center, phone.places.withdrawAcceptClick), taps)
    }

    @Test
    fun `only a swipe as short as a tap is looked at`() {
        val phone = Phone().apply { defeat() }
        val from = phone.places.withdrawAcceptClick
        var share = 1.0
        val real = mockk<RealSwiper> {
            every { this@mockk(any(), any()) } just Runs
            every { endOf(any(), any()) } answers {
                val (start, end) = firstArg<Location>() to secondArg<Location>()
                start + (end - start) * share
            }
        }
        val swipe = FencedSwiper(real, phone.fence, phone.rehearsal, phone.exitManager)

        swipe(from, from + Location(0, 400))
        assertEquals(0, phone.looks)
        verify { phone.exitManager.checkExitRequested() }

        share = 0.1
        assertFailsWith<ForbiddenTapException> { swipe(from, from + Location(0, 400)) }
        verify(exactly = 1) { real(any(), any()) }
    }

    @Test
    fun `a long touch is looked at like a tap`() {
        val phone = Phone().apply { defeat() }
        val real = mockk<RealSwiper> { every { hold(any()) } just Runs }
        val swipe = FencedSwiper(real, phone.fence, phone.rehearsal, phone.exitManager)

        assertFailsWith<ForbiddenTapException> { swipe.hold(phone.places.withdrawAcceptClick) }
        verify(exactly = 0) { real.hold(any()) }
    }

    @Test
    fun `a rehearsal looks things up, but does nothing`() = phones.forEach { phone ->
        every { phone.prefs.isRehearsal } returns true
        val tapped = mutableListOf<Location>()
        val real = mockk<RealClicker> { every { this@mockk(any(), any()) } answers { tapped += firstArg<Location>() } }
        val swiper = mockk<RealSwiper>(relaxed = true) { every { endOf(any(), any()) } answers { secondArg() } }
        val click = FencedClicker(real, phone.fence, phone.rehearsal, phone.exitManager)
        val swipe = FencedSwiper(swiper, phone.fence, phone.rehearsal, phone.exitManager)

        with(phone.places) {
            val looks =
                FieldSlot.list.map { battle.servantOpenDetailsClick(it) } + battle.attackClick + attack.backClick
            looks.forEach { click(it) }
            assertEquals(looks, tapped)
            EnemyTarget.list.forEach { swipe.hold(battle.locate(it)) }

            val acts = FieldSlot.list.flatMap { it.skills() }.map { battle.locate(it) } +
                EnemyTarget.list.map { battle.locate(it) } +
                (CommandCard.Face.list + CommandCard.NP.list).map { attack.clickLocation(it) } +
                menuStorySkipClick
            for (act in acts) assertFailsWith<RehearsalException>("$act") { click(act) }
            assertFailsWith<RehearsalException> { swipe(middleOfScreenClick, Location(0, 0)) }
            assertFailsWith<RehearsalException> { swipe.slide(middleOfScreenClick, Location(0, 0)) }
            assertEquals(looks, tapped)
        }

        // The setting is only for this kind of run
        every { phone.prefs.scriptMode } returns ScriptModeEnum.AiStory
        click(phone.places.middleOfScreenClick)
    }

    @Test
    fun `sees where a picture is and how bright, with one screenshot`() {
        fun gray(value: Int) = mockk<Pattern> {
            every { pixels() } returns Pixels(2, 1, ByteArray(2) { value.toByte() })
            every { close() } just Runs
        }
        val picture = gray(200)
        val found = Region(10, 20, 30, 40)
        val part = gray(0).also {
            every { it.findBestMatch(picture, 0.8) } returns Match(found, 0.9)
            every { it.crop(found) } returns gray(80)
        }
        val screen = mockk<Pattern> { every { crop(Region(50, 100, 200, 200)) } returns part }
        val eyes = FenceEyes(
            mockk { every { getScreenshot() } returns screen },
            mockk {
                every { toImage(any<Region>()) } answers { firstArg<Region>() * 0.5 }
                every { fromImage(any()) } answers { firstArg<Region>() * 2.0 }
            },
            mockk { every { this@mockk[Images.Withdraw, any()] } returns picture },
            mockk { every { prefs.minSimilarity } returns 0.95 },
            mockk(),
        )

        val seen = eyes.look()(Images.Withdraw, Region(100, 200, 400, 400))!!

        assertEquals(Region(120, 240, 60, 80), seen.region)
        assertTrue(seen.isCovered)
        verify { part.close() }
        verify(exactly = 0) { screen.close() }
    }

    /**
     * `app` is not part of these tests, so this only reads how it is put together. `Locations` need the Clicker, so without the
     * Provider it can't be built.
     */
    @Test
    fun `every tap goes through the fence`() {
        val sources = listOf("src/main/java", "../app/src/main/java", "../libautomata/src/main/java")
            .flatMap { root -> File(root).walk().filter { it.extension == "kt" } }

        assertTrue("Provider<Locations>" in sources.single { it.name == "TapFence.kt" }.readText())
        val module = sources.single { it.name == "LibAutomataModule.kt" }.readText()
        assertEquals(1, Regex("""\): Clicker\b""").findAll(module).count())
        assertEquals(1, Regex("""\(clicker: FencedClicker\): Clicker\b""").findAll(module).count())
        assertEquals(1, Regex("""\): Swiper\b""").findAll(module).count())
        assertEquals(1, Regex("""\(swiper: FencedSwiper\): Swiper\b""").findAll(module).count())
        assertEquals(
            setOf(
                "Clicker.kt",
                "Swiper.kt",
                "GestureService.kt",
                "AccessibilityGestures.kt",
                "ShizukuGestures.kt",
                "OverlayButton.kt",
                "ScriptsModule.kt",
            ),
            sources.filter {
                "GestureService" in it.readText().replace("AccessibilityService", "")
            }.map { it.name }.toSet(),
        )
        assertEquals(
            setOf("Clicker.kt", "Swiper.kt", "TapFence.kt"),
            sources.filter { Regex("RealClicker|RealSwiper").containsMatchIn(it.readText()) }.map { it.name }.toSet(),
        )
    }
}
