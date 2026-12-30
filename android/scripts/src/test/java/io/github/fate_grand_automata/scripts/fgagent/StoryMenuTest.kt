package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.StoryMenu.Step
import io.github.fate_grand_automata.scripts.fgagent.account.AccountSamples
import io.github.fate_grand_automata.scripts.fgagent.account.Drawing
import io.github.fate_grand_automata.scripts.fgagent.party.StoryParties
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.Pixels
import io.github.lib_automata.Swiper
import io.mockk.every
import io.mockk.mockk
import io.mockk.verify
import kotlin.test.Test
import kotlin.test.assertEquals

/** On drawn screens, with the marks of the game. [MenuParityTest] has the real ones. */
class StoryMenuTest {
    private class Picture(private val pixels: Pixels) : Pattern by mockk(relaxed = true) {
        override fun pixels() = pixels
        override fun close() = Unit
    }

    private val done = mutableListOf<String>()
    private var last = 0
    private val fake = FakeScreens(
        mockk(relaxed = true) {
            every { gameServer } returns GameServer.Kr
            every { storyLastChapter } answers { last }
        },
    ).also { it.onTap = { (x, y) -> done += "tap $x $y" } }
    private val screens = object : IFgoAutomataApi by fake {
        override val images = mockk<IImageLoader> {
            every { loadPictures("marks", any()) } returns MARKS.mapValues { Picture(it.value) }
            every { loadPictures("banners", any()) } returns BANNERS.mapValues { Picture(it.value) }
            every { loadPictures("account", any()) } returns MENUS.mapValues { Picture(it.value) }
        }
    }
    private var screen = screen()

    /** Whether the name of the next quest can be read */
    private var isRead = true
    private val parties = mockk<StoryParties>(relaxUnitFun = true) {
        every { note(any(), any()) } answers { isRead }
        every { place } answers { chapter?.let { StoryBattle.Place(it, 0.0) } }
    }

    /** The chapter of the quest whose name was read last */
    private var chapter: String? = null
    private val menu = StoryMenu(
        screens,
        hud = mockk { every { screenshot() } answers { screen } },
        swipe = object : Swiper {
            override fun invoke(start: Location, end: Location) {
                done += if (end.y > start.y) "up" else "down"
            }

            override fun hold(location: Location) = error("Nothing is held here")
        },
        parties,
        files = mockk {
            every { storyBattles } returns
                listOf(101 to "오를레앙", 102 to "세프템", 103 to "오케아노스").map { (war, name) ->
                    StoryBattle(
                        key = "$war/1",
                        name = "",
                        field = emptySet(),
                        waves = emptyList(),
                        place = StoryBattle.Place(name, 0.0),
                        war = war,
                    )
                }
        },
    )

    private val back = fake.locations.menuBackClick.run { "tap $x $y" }

    /** @param marks what is on a screen that is 720 pixels high, by its upper left corner */
    private fun screen(vararg marks: Pair<String, Pair<Int, Int>>): Pixels {
        val data = ByteArray(WIDTH * 720 * 3) { 60 }
        for ((name, at) in marks) {
            val mark = MARKS.getValue(name)
            for (y in 0 until mark.height) {
                for (x in 0 until mark.width) {
                    for (c in 0..2) data[((at.second + y) * WIDTH + at.first + x) * 3 + c] = mark[x, y, 0].toByte()
                }
            }
        }

        return Pixels(WIDTH, 720, data)
    }

    /** The Terminal with the mark above the banners of the chapters [next], by their rows, and [others] without it */
    private fun terminal(vararg next: Pair<Int, Int>, others: List<Pair<Int, Int>> = emptyList()): Pixels {
        val screen = screen(*next.map { (_, row) -> "next" to (1050 to NEXT_Y + row * ROW) }.toTypedArray())
        // Its middle is where to tap
        val middle = NEXT_Y + MARKS.getValue("next").height / 2 + 187 / 2
        for ((war, row) in next.toList() + others) {
            val bar = BANNERS.getValue("$war")
            for (y in 0 until bar.height * 2) {
                for (x in 0 until bar.width * 2) {
                    val at = (middle + row * ROW - bar.height + y) * WIDTH + 700 + x
                    for (c in 0..2) screen.data[at * 3 + c] = bar[x / 2, y / 2, 0].toByte()
                }
            }
        }

        return screen
    }

    private val questList get() = screen("close_list" to (90 to 28), "next" to (800 to 200))

    @Test
    fun `it taps below the mark of the next quest`() {
        screen = screen("next" to (800 to 200))

        assertEquals(Step.Going, menu.step())
        // The middle of the mark, and as much below it as a banner
        assertEquals(listOf("tap ${(800 + 49) * 2} ${200 * 2 + 35 + 187}"), done)
    }

    /** The next one can be above the place where the list opens. */
    @Test
    fun `without a mark it looks up and down the list, and gives up`() {
        val steps = generateSequence { menu.step() }.takeWhile { it == Step.Going }.count()

        assertEquals(25, steps)
        assertEquals(List(5) { "up" } + List(14) { "down" }, done)
    }

    /** What is so far down is under a button of the game, or cut off. */
    @Test
    fun `it moves the list if the mark is too far down`() {
        screen = screen("next" to (800 to 500))
        menu.step()

        assertEquals(listOf("up"), done)
    }

    @Test
    fun `it goes back from a list without the next quest`() {
        screen = screen("close_list" to (90 to 28))
        repeat(7) { assertEquals(Step.Going, menu.step()) }

        // It may still be opening when it is seen first
        assertEquals(listOf(back), done)
    }

    @Test
    fun `a quest whose name can't be read is opened after some looks`() {
        isRead = false
        screen = screen("close_list" to (90 to 28), "next" to (800 to 200))
        repeat(3) { menu.step() }
        assertEquals(emptyList(), done)

        menu.step()
        assertEquals(1, done.size)
        verify(exactly = 1) { parties.warnOfUnknown() }
    }

    /** Steps until it is over. @return how it ended */
    private fun walk() = generateSequence { menu.step() }.take(60).first { it != Step.Going }

    /** With the last scene of a chapter, the next one is opened. Nobody would know its first scenes by their names. */
    @Test
    fun `no chapter after the last one is opened`() {
        last = 102
        screen = terminal(103 to 0)

        assertEquals(Step.PastLast, walk())
        // It looks for others in the list, and taps nothing
        assertEquals(setOf("up", "down"), done.toSet())
        assertEquals("세프템", menu.last)
    }

    /** Between the parts of the story, more than one chapter can be open. */
    @Test
    fun `a chapter before the end is found beside one after it`() {
        last = 102
        screen = terminal(103 to 0, 101 to 1)
        assertEquals(Step.Going, menu.step())
        screen = terminal(101 to 1)
        assertEquals(Step.Going, menu.step())

        // The same place, whether the other one is there or not
        assertEquals(1 to 2, done.toSet().size to done.size)
    }

    @Test
    fun `the last chapter itself is played, and what comes before it`() {
        last = 102
        for (next in listOf(101, 102)) {
            screen = terminal(next to 0, others = listOf(103 to -1))
            assertEquals(Step.Going, menu.step(), "$next")
        }

        assertEquals(2, done.size)
    }

    @Test
    fun `without a last chapter it goes on`() {
        screen = terminal(103 to 0)

        assertEquals(Step.Going, menu.step())
        assertEquals(1 to null, done.size to menu.last)
    }

    /** Some have no picture. Then the quest list tells it. */
    @Test
    fun `a banner that nobody knows is opened after some looks`() {
        last = 102
        screen = screen("next" to (1050 to NEXT_Y))
        repeat(2) { assertEquals(Step.Going, menu.step()) }
        assertEquals(emptyList<String>(), done)

        assertEquals(Step.Going, menu.step())
        assertEquals(1, done.size)

        // It was one after the end. Now it is left alone, and others are still found
        screen = questList
        chapter = "오케아노스"
        done.clear()
        assertEquals(Step.Going to listOf(back), menu.step() to done)
        screen = screen("next" to (1050 to NEXT_Y))
        done.clear()
        assertEquals(Step.PastLast, walk())
        assertEquals(setOf("up", "down"), done.toSet())
        screen = terminal(101 to 0)
        done.clear()
        assertEquals(Step.Going to 1, menu.step() to done.size)

        // And after a chapter that was played in between
        screen = screen("next" to (1050 to NEXT_Y))
        done.clear()
        assertEquals(Step.PastLast, walk())
        assertEquals(setOf("up", "down"), done.toSet())
    }

    /** The game can be in a chapter after the end when the run starts, and its scenes have names that nobody knows. */
    @Test
    fun `from a map or a quest list it goes to the Terminal first`() {
        last = 102
        isRead = false
        for (start in listOf(questList, screen("to_terminal" to (90 to 28), "next" to (800 to 200)))) {
            screen = start
            assertEquals(Step.Going, menu.step())
        }
        assertEquals(listOf(back, back), done)

        // Once it was chosen there, it goes on
        screen = terminal(102 to 0)
        menu.step()
        done.clear()
        isRead = true
        chapter = "세프템"
        screen = questList
        assertEquals(Step.Going, menu.step())
        assertEquals(1, done.count { it != back })
    }

    /** The maps of the Ordeal Call have another label on the button. They are no Terminal. */
    @Test
    fun `from a map beside the globe it goes to the Terminal too`() {
        last = 102
        screen = Drawing(intArrayOf(60, 60, 60)).apply { paste(MENUS.getValue("go_back"), 105, 42) }.toPicture().screen
        assertEquals(Step.Going to listOf(back), menu.step() to done)

        // After it was chosen there, one without a next quest is left like any other
        last = 0
        done.clear()
        repeat(7) { menu.step() }
        assertEquals(listOf(back), done)
    }

    /** That is how the account is reached after a battle there. */
    @Test
    fun `the way back works from a map, a quest list and a map beside the globe`() {
        val globe = Drawing(intArrayOf(60, 60, 60)).apply {
            paste(MENUS.getValue("go_back"), 105, 42)
        }.toPicture().screen
        for (from in listOf(screen("to_terminal" to (90 to 28)), questList, globe, screen())) {
            screen = from
            menu.goBack()
        }

        // There is none on the Terminal
        assertEquals(List(3) { back }, done)
    }

    @Test
    fun `only looks in a row count for a banner that nobody knows`() {
        last = 102
        val unknown = screen("next" to (1050 to NEXT_Y))
        for (next in listOf(unknown, unknown, terminal(103 to 0), unknown, unknown)) {
            screen = next
            assertEquals(Step.Going, menu.step())
        }

        assertEquals(emptyList<String>(), done)
    }

    @Test
    fun `it does not go back forever`() {
        last = 102
        screen = questList

        assertEquals(Step.NoQuest, walk())
        assertEquals(List(10) { back }, done)
    }

    private companion object {
        const val WIDTH = 1280

        /** The upper edge of the mark on the Terminal, and from one banner to the next, on a screen that is 720 pixels high */
        const val NEXT_Y = 300
        const val ROW = 169
        val MENUS by lazy { AccountSamples.pictures("account") }
        val BANNERS by lazy { AccountSamples.pictures("banners") }
        val MARKS by lazy { AccountSamples.pictures("marks") }
    }
}
