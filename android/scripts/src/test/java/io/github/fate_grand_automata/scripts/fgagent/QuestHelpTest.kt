package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Bronze
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Gold
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Silver
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.Drawing
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.prefs.IAppleAllowance
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.mockk.every
import io.mockk.mockk
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class QuestHelpTest {
    private class Picture(private val pixels: Pixels) : Pattern by mockk(relaxed = true) {
        override fun pixels() = pixels
        override fun close() = Unit
    }

    /** How many of each kind the player allows */
    private val allowed = mutableMapOf<RefillResourceEnum, Int>()
    private val fake = FakeScreens(
        mockk(relaxed = true) {
            every { gameServer } returns GameServer.Kr
            every { freeQuestApples } returns object : IAppleAllowance {
                override fun get(kind: RefillResourceEnum) = allowed[kind] ?: 0
                override fun set(kind: RefillResourceEnum, count: Int) {
                    allowed[kind] = count
                }
            }
        },
    )
    private val screens = object : HarnessApi by fake {
        override val images = mockk<IImageLoader> {
            every { get(any(), any()) } answers {
                when (val image = firstArg<Images>()) {
                    Images.OkKR, Images.Ok -> Picture(OK)
                    else -> fake.images[image, secondArg<GameServer?>()]
                }
            }
        }
        override val pictures = mockk<Pictures> {
            every { this@mockk[any()] } answers { fake.pictures[firstArg()] }
            every { has(any()) } returns true
            every { folder("apples", any()) } returns APPLES.mapValues { Picture(it.value) }
        }
    }

    /** The window for AP, with a row for Saint Quartz above the apples that this account has */
    private inner class ApWindow {
        private val rows = listOf(null, Gold, Silver)
        private var asked: Int? = null
        var isOpen = true

        /** `null` for Saint Quartz */
        val eaten = mutableListOf<RefillResourceEnum?>()
        val taps = mutableListOf<Pair<Int, Int>>()

        private val list = Drawing(intArrayOf(90, 60, 40)).apply {
            for ((i, kind) in rows.withIndex()) {
                if (kind != null) paste(APPLES.getValue(kind.name.lowercase()), 690, FIRST + i * ROW, 1.5)
            }
        }.toPicture().screen
        private val question = Drawing(intArrayOf(90, 60, 40)).apply {
            paste(OK, 1237 - OK.width * 3 / 4, 840 - OK.height * 3 / 4, 1.5)
        }.toPicture().screen

        fun look() = if (asked == null) list else question

        fun tap(x: Int, y: Int) {
            taps += x to y
            val row = asked
            when {
                row != null -> {
                    assertTrue(x in 1150..1330 && y in 790..890, "Not OK: $x, $y")
                    eaten += rows[row]
                    asked = null
                    isOpen = false
                }

                x == 1522 -> Unit

                y > 880 -> isOpen = false

                else -> asked = (y - FIRST + 20).floorDiv(ROW).also { check(it in rows.indices) { "A tap at $x, $y" } }
            }
        }
    }

    private val window = ApWindow()
    private val help = QuestHelp(
        screens,
        LiveMenuScreen(screens, hud = mockk { every { screenshot() } answers { window.look() } }, swiper = mockk()),
        scanner = mockk(),
    )

    init {
        fake.shown = { if (window.isOpen) setOf(Images.Stamina) else setOf(Images.Menu) }
        fake.onTap = { window.tap((it.x * .75).roundToInt(), (it.y * .75).roundToInt()) }
    }

    private fun eat(): Boolean {
        window.isOpen = true

        return help.eat()
    }

    @Test
    fun `no more apples are eaten than the player allows`() {
        allowed += mapOf(Silver to 2, Gold to 1)

        assertEquals(listOf(true, true, true), List(3) { eat() })
        assertEquals(listOf<RefillResourceEnum?>(Silver, Silver, Gold), window.eaten)
        assertEquals(mapOf(Silver to 0, Gold to 0), allowed.toMap())
        assertEquals(3, help.apples)

        window.taps.clear()
        assertFalse(eat())
        assertEquals(emptyList(), window.taps)
        assertEquals(3, help.apples)
    }

    @Test
    fun `the story has apples of its own`() {
        allowed += mapOf(Gold to 1)
        val story = mutableMapOf(Silver to 1)
        val allowance = object : IAppleAllowance {
            override fun get(kind: RefillResourceEnum) = story[kind] ?: 0
            override fun set(kind: RefillResourceEnum, count: Int) {
                story[kind] = count
            }
        }

        window.isOpen = true
        assertTrue(help.eat(allowance))
        window.isOpen = true
        assertFalse(help.eat(allowance))
        assertEquals(listOf<RefillResourceEnum?>(Silver), window.eaten)
        assertEquals(mapOf(Silver to 0) to mapOf(Gold to 1), story.toMap() to allowed.toMap())
    }

    @Test
    fun `a kind that the account does not have counts as not eaten`() {
        allowed += mapOf(Bronze to 5)

        assertFalse(eat())
        assertEquals(emptyList(), window.eaten)
        assertEquals(5 to 0, allowed[Bronze] to help.apples)
    }

    @Test
    fun `the window for AP is closed without using anything`() {
        help.closeRefill()

        assertFalse(window.isOpen)
        assertEquals(1 to 0, window.taps.size to window.eaten.size)
    }

    /** After a scene, the game asks whether to stop the quest. That is no question on the way back from the party. */
    @Test
    fun `from the party back to the menus`() {
        val taps = mutableListOf<Location>()
        val way = ArrayDeque(listOf(setOf(Images.StartQuest), setOf(Marks.StopQuestion), setOf(Images.Menu)))
        fake.shown = { way.first() }
        fake.onTap = {
            taps += it
            way.removeFirst()
        }
        help.leaveParty()

        assertEquals(listOf(BACK, fake.places.stopYesClick), taps)
    }

    @Test
    fun `it does not go back forever`() {
        val taps = mutableListOf<Location>()
        fake.shown = { setOf(Images.StartQuest) }
        fake.onTap = { taps += it }

        assertFailsWith<ScreenLostException> { help.leaveParty() }
        assertEquals(List(5) { BACK }, taps)
    }

    private companion object {
        /** Where the names of the rows begin, and how high a row is */
        const val FIRST = 190
        const val ROW = 220
        val APPLES by lazy { AccountSamples.pictures("apples") }
        val OK by lazy { BattleSamples.asset("Kr/ok-kr.png") }

        /** [QuestHelp.BACK] in script coordinates */
        val BACK = QuestHelp.BACK.run { Location((x * 4 / 3.0).roundToInt(), (y * 4 / 3.0).roundToInt()) }
    }
}
