package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/** A phone that shows the details of a servant, whose box is much higher than the screen */
class SheetCameraTest {
    /**
     * @param classSkills so many are between the skills for battle and the append skills
     * @param below how much is behind the cards. The more there is, the further each pixel of the bar goes
     */
    private class Phone(val width: Int, classSkills: Int, below: Int, val hasBar: Boolean = true) : MenuScreen {
        private val right = MenuStage(width).shift(Side.Right)

        /** As measured at 2340x1080: only the bar is as far from the end of the screen as at 16:9. */
        private val box = if (width > 1920) 251 else 0
        private val appends = 1650 + 206 * classSkills
        private val np = appends + 80 + 206 * 5 + 200
        private val cards = np + 700
        private val length = cards + 400 + below
        private val sheet = DetailCanvas(1920, length).apply {
            put(BattleSamples.asset("Kr/account/detail_np.png"), 1140.0, 558.0)
            number("1,000/2,000", 1218.75)
            number("990/1,000", 1512.0)
            for ((i, level) in listOf(10, 9, 0).withIndex()) skill(i + 1, 990 + 206 * i, level, isOwn = true)
            repeat(classSkills) { skill(it % 5 + 1, 1600 + 206 * it, null, isOwn = false) }
            put(BattleSamples.asset("Kr/account/detail_appends.png"), 783.0, appends.toDouble())
            for ((i, level) in APPENDS.withIndex()) skill(i + 1, appends + 80 + 206 * i, level, isOwn = false)
            put(BattleSamples.asset("Kr/account/detail_np_level.png"), 1146.0, np.toDouble())
            put(DetailCanvas.digits.getValue("level_4"), 1373.0, np + 3.0)
            // What the Noble Phantasm does, its speed, and the pictures of the cards
            for (y in np + 60 until np + 240 step 30) fill(1140..1700, y..y + 12, 220, 220, 220)
            fill(820..1760, np + 420..np + 500, 40, 90, 200)
            put(BattleSamples.asset("Kr/account/detail_cards.png"), 776.0, cards.toDouble())
            for (i in 0..4) fill(815 + 207 * i..953 + 207 * i, cards + 79..cards + 264, 40, 40, 170)
            code(AccountSamples.codes.getValue("24"), 950 + 207 * 2, cards + 85)
        }.picture.screen

        override val stage = MenuStage(width)
        private val most = length - VIEW.count()
        private var offset = 0.0
        private var shown = 0.0
        val slides = mutableListOf<Int>()

        override fun look(): MenuPicture {
            val data = ByteArray(width * 1080 * 3) { 45 }
            val top = shown.toInt()
            // It has only gone a part of the way when the first picture is taken
            shown = if (offset - shown in -2.0..2.0) offset else (shown + offset) / 2
            for (y in VIEW) {
                for (x in 700 until 1860) {
                    val row = y + top
                    if (row >= sheet.height) continue
                    for (c in 0..2) data[(y * width + x + box) * 3 + c] = sheet[x, row, c].toByte()
                }
            }
            if (hasBar) {
                val first = 275 + (top * BAR_WAY / most)
                for (y in first..first + 98) {
                    for (x in 1868..1887) {
                        data.fill(
                            -1,
                            (y * width + x + right) * 3,
                            (y * width + x + right) * 3 + 3,
                        )
                    }
                }
            }

            return MenuPicture(Pixels(width, 1080, data))
        }

        override fun tap(x: Int, y: Int) = error("Nothing is tapped")

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            offset = (offset + fromY - toY).coerceIn(0.0, most.toDouble())
        }

        override fun slide(x: Int, fromY: Int, toY: Int) {
            val handle = 275 + shown * BAR_WAY / most
            assertTrue(x == 1877 + right && fromY.toDouble() in handle..handle + 98)
            slides += toY - fromY
            // The first pixels of a finger do nothing
            offset = (offset + (toY - fromY - 8) * most / BAR_WAY).coerceIn(0.0, most.toDouble())
        }

        override fun wait(duration: Duration) = Unit
    }

    private fun shoot(phone: Phone, values: Set<AccountValue> = AccountValue.ALL) =
        SheetCamera(phone, DetailCanvas.reader, { DetailCanvas.codes }, values).shoot().get()

    private fun expected(codes: List<Int>) =
        OwnedServant(12, 80, 90, 4, listOf(10, 9, 1), listOf(3), APPENDS, 1, ServantDetails(1000, 990, codes = codes))

    @TestFactory
    fun `everything is read, however long the details are`() = listOf(1920, 2340).flatMap { width ->
        listOf(0 to 300, 3 to 3000, 6 to 9000).map { (classes, below) -> Triple(width, classes, below) }
    }.map { (width, classes, below) ->
        DynamicTest.dynamicTest("$width, $classes class skills, $below") {
            val phone = Phone(width, classes, below)

            assertEquals(expected(listOf(0, 0, 24, 0, 0)), shoot(phone).servant(12, 80, 90))
            // About one for each screen down to the cards
            assertTrue(phone.slides.size <= 5 + classes / 3 + 1, "${phone.slides}")
        }
    }

    @Test
    fun `it ends early if no codes are needed`() {
        val phone = Phone(1920, classSkills = 3, below = 3000)
        val values = AccountValue.allBut("commandCodes")
        val servant = shoot(phone, values).servant(12, 80, 90, values = values)!!

        assertEquals(4 to APPENDS, servant.np to servant.appends)
        assertEquals(emptyList(), servant.details!!.codes)
    }

    @Test
    fun `without a scroll bar it leaves the rest to the slow way`() {
        val phone = Phone(1920, classSkills = 3, below = 3000, hasBar = false)

        assertNull(shoot(phone).servant(12, 80, 90))
        assertEquals(emptyList(), phone.slides)
    }

    private companion object {
        val VIEW = 275..1070
        const val BAR_WAY = 700
        val APPENDS = listOf(0, 10, 0, 1, 3)
    }
}
