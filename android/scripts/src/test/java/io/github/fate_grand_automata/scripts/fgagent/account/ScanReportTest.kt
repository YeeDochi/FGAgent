package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.lib_automata.Pixels
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue
import kotlin.time.Duration

class ScanReportTest {
    private var time = 0L
    private val said = mutableListOf<String>()
    private val report = ScanReport(steps = 6, said::add) { time }

    private fun after(seconds: Int, change: ScanReport.() -> Unit = {}) {
        time += seconds * 1000L
        report.change()
    }

    @Test
    fun `it says how far the list is and how long the rest takes`() {
        assertEquals("목록 여는 중 · 0:00", report.text())
        after(12) { begin("서번트 레벨") }
        assertEquals("1/6 서번트 레벨 · 0:12", report.text())
        after(3) { read(0.1, 24) }
        // One page says nothing about the time yet
        assertEquals("1/6 서번트 레벨 10% · 0:15 · 24개", report.text())
        after(30) { read(0.25, 60, unclear = 2, took = 600) }
        assertEquals("1/6 서번트 레벨 25% (약 3분 남음) · 0:45 · 60개 · 불확실 2개", report.text())
        assertEquals("1/6 서번트 레벨 25% (약 3분 남음) · 0:45 · 불확실 2개", report.text(isShort = true))
        assertEquals("1/6 서번트 레벨 25% · 0:45 · 60개 · 불확실 2개", report.text(isOver = true))
        after(75) { read(0.9, 200) }
        assertEquals("1/6 서번트 레벨 90% (약 10초 남음) · 2:00 · 200개", report.text())
        after(10) { end() }
        assertEquals("다음 목록 여는 중 (1/6) · 2:10", report.text())
        after(5) { begin("서번트 보구") }
        assertEquals("2/6 서번트 보구 · 2:15", report.text())
        assertEquals(listOf("1/6 서번트 레벨", "1/6 서번트 레벨: 화면 3개에서 200개, 1:55 (화면마다 읽기 0.2초)", "2/6 서번트 보구"), said)
    }

    @Test
    fun `it says when nothing changes any more`() {
        report.begin("서번트 레벨")
        after(1) { read(null, 24) }
        after(19)
        assertEquals("1/6 서번트 레벨 · 0:20 · 24개", report.text())
        after(1)
        assertEquals("1/6 서번트 레벨 · 20초째 그대로 · 0:21", report.text(isShort = true))
        after(4) { read(null, 40) }
        assertEquals("1/6 서번트 레벨 · 0:25 · 40개", report.text())
    }

    @Test
    fun `a single list has no number`() {
        val alone = ScanReport(steps = 1) { time }
        alone.begin("개념예장")
        assertEquals("개념예장 · 0:00", alone.text())
        alone.read(1.0, 5)
        alone.end()
        assertEquals("마무리하는 중 · 0:00", alone.text())
    }
}

class PageReaderTest {
    private val picture = MenuPicture(Pixels(16, 9, ByteArray(16 * 9 * 3)))
    private val card = CardInfo(1, "Somebody", 5, "saber")
    private val ember = CardInfo(2, "Ember", 4, "saber", kind = CardInfo.Kind.Ember)

    private inner class Screen : MenuScreen {
        override val stage = MenuStage(1920)
        var looks = 0
        override fun look() = picture.also { looks++ }
        override fun tap(x: Int, y: Int) = throw ScreenLostException("Nobody may tap here")
        override fun swipe(x: Int, fromY: Int, toY: Int) = throw ScreenLostException("Nobody may swipe here")
        override fun wait(duration: Duration) = Unit
    }

    private val screen = Screen()

    /** @param pages what is there at each look. "?" = a card that can't be read, "e" = an ember in a list without levels */
    private fun reader(vararg pages: String, servantsOnly: Boolean = false, y: (Int) -> Int = { 300 }): PageReader {
        var look = 0

        return PageReader(screen, ListLayout.Origins, servantsOnly = servantsOnly) {
            pages[look].mapIndexed { i, char ->
                Tile(
                    i / 8,
                    i % 8,
                    0,
                    y(look) + i / 8 * 224,
                    Metal.Gold,
                    level = 90.takeIf { char != 'e' },
                    maxLevel = 90.takeIf { char != 'e' },
                    card = when (char) {
                        '?' -> null
                        'e' -> ember
                        else -> card
                    },
                )
            }.also { look++ }
        }
    }

    @Test
    fun `what is clear is looked at once`() {
        val reader = reader("x".repeat(24))
        reader.add(0, picture)

        assertEquals(0, screen.looks)
        assertEquals(24, reader.cards)
        assertTrue(reader.unclear.isEmpty())
    }

    @Test
    fun `a card that light covers is read a moment later`() {
        val reader = reader("x?xxxxxx", "xx?xxxxx")
        reader.add(3, picture)

        assertEquals(1, screen.looks)
        assertTrue(reader.unclear.isEmpty())
        assertEquals(8, collect(reader.pages.map { ListPage(0, it.tiles) }, ListLayout.Origins).size)
        reader.checkAbove(9)
    }

    @Test
    fun `it stops as soon as nobody will see the card again`() {
        val reader = reader(*Array(9) { "x?xxxxxx" })
        reader.add(3, picture)

        assertEquals(3, screen.looks)
        assertEquals(listOf(25), reader.unclear)
        // The next page may still show it
        reader.checkAbove(3)
        val problem = assertFailsWith<ScanException> { reader.checkAbove(4) }
        assertTrue("row 4, column 2" in problem.message!!, problem.message)
    }

    @Test
    fun `materials don't matter behind the servants`() {
        val reader = reader("xxxxxeee", "x?xxxeee", "xxxxxeee", servantsOnly = true)
        reader.add(0, picture)
        assertEquals(0, screen.looks)
        reader.add(1, picture)
        assertEquals(1, screen.looks)
        assertTrue(reader.unclear.isEmpty())
    }

    @Test
    fun `a list that has moved meanwhile isn't mixed up`() {
        val reader = reader("x?xxxxxx", "xxxxxxxx") { if (it == 0) 300 else 320 }
        reader.add(0, picture)

        assertEquals(1, reader.pages.size)
        assertEquals(listOf(1), reader.unclear)
    }
}
