package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The details of a servant, drawn from the samples of the app because a real screen shows somebody's account */
class DetailReaderTest {
    private val reader = DetailCanvas.reader
    private val digits = DetailCanvas.digits

    private fun head(
        hp: String,
        atk: String,
        np: IntArray? = null,
        skills: List<IntArray> = emptyList(),
    ): DetailReader.Head? {
        val canvas = DetailCanvas()
        canvas.put(BattleSamples.asset("Kr/account/detail_np.png"), 1140.0, 558.0)
        // "스킬" is yellow too
        canvas.fill(1435..1488, 563..597, 0, 200, 250)
        canvas.number(hp, 1218.75)
        canvas.number(atk, 1512.0)
        np?.let { canvas.fill(1222..1262, 560..600, *it) }
        skills.forEachIndexed { i, coin ->
            val x = 1545 + (52.5 * i).roundToInt()
            canvas.fill(x - 20..x + 20, 560..600, *coin)
        }

        return reader.head(canvas.picture)
    }

    @Test
    fun `Fous of every length are read up to the slash`() {
        for ((text, count) in mapOf(
            "0/1,000" to 0,
            "50/1,000" to 50,
            "467/1,000" to 467,
            "1,000/2,000" to 1000,
            "1,389/2,000" to 1389,
            "2,000/2,000" to 2000,
        )) {
            assertEquals(DetailReader.Head(count, 0, 0, 0), head(text, "0/1,000"), text)
            assertEquals(DetailReader.Head(0, count, 0, 0), head("0/1,000", text), text)
        }
        assertNull(head("7,000/2,000", "0/1,000"))
        assertNull(head("", "0/1,000"))
    }

    @Test
    fun `only golden coins are quests that were cleared`() {
        val gold = intArrayOf(54, 195, 230)
        val gray = intArrayOf(105, 105, 106)

        assertEquals(DetailReader.Head(0, 0, 1, 2), head("0/1,000", "0/1,000", gold, listOf(gold, gold, gray)))
        assertEquals(DetailReader.Head(0, 0, 0, 0), head("0/1,000", "0/1,000", gray, listOf(gray)))
        assertNull(reader.head(DetailCanvas().picture))
    }

    /** Real ones have a row "그랜드 강화 1,000" more, which moves all below it by 47. */
    @Test
    fun `the Fous of a Grand Servant are in the row above`() {
        val canvas = DetailCanvas()
        canvas.put(BattleSamples.asset("Kr/account/detail_np.png"), 1140.0, 605.0)
        canvas.number("1,000/2,000", 1218.75)
        canvas.number("990/1,000", 1512.0)
        for (x in listOf(1315.0, 1610.0)) canvas.number("1,000", x, 577.4)
        canvas.fill(1525..1565, 607..647, 54, 195, 230)

        assertEquals(DetailReader.Head(1000, 990, 0, 1), reader.head(canvas.picture))
    }

    private fun skills(canvas: DetailCanvas) = reader.page(canvas.picture).skills.map {
        Triple(it.number, it.isOwn, it.level)
    }

    @Test
    fun `every level of a skill is read, wherever its name ends`() {
        for (level in 1..10) {
            for (end in listOf(420, 700, 985)) {
                val canvas = DetailCanvas().apply { skill(2, 500, level, isOwn = true, end) }

                assertEquals(listOf(Triple(2, true, level)), skills(canvas), "$level at $end")
            }
        }
    }

    @Test
    fun `the level behind a name that was made narrower`() {
        for (level in 1..10) {
            for (share in listOf(0.96, 0.94, 0.89, 0.83, 0.75)) {
                val canvas = DetailCanvas()
                canvas.skill(3, 700, null, isOwn = true)
                canvas.narrowLevel(level, 700, share)

                assertEquals(level, reader.page(canvas.picture).skills.single().level, "$level, $share")
            }
        }
    }

    @Test
    fun `skills for battle, class skills and append skills are told apart`() {
        val canvas = DetailCanvas().apply {
            skill(3, 290, 4, isOwn = true)
            skill(1, 500, null, isOwn = false)
            put(BattleSamples.asset("Kr/account/detail_appends.png"), 783.0, 600.0)
            skill(1, 680, 0, isOwn = false)
            skill(2, 890, 10, isOwn = false)
        }
        val page = reader.page(canvas.picture)

        assertEquals(
            listOf(Triple(3, true, 4), Triple(1, false, null), Triple(1, false, 0), Triple(2, false, 10)),
            page.skills.map { Triple(it.number, it.isOwn, it.level) },
        )
        assertEquals(620, page.appendsFrom)
        assertNull(page.np)
    }

    @Test
    fun `the level of the Noble Phantasm`() {
        for (np in 1..5) {
            val canvas = DetailCanvas()
            canvas.put(BattleSamples.asset("Kr/account/detail_np_level.png"), 1146.0, 700.0)
            canvas.put(digits.getValue("level_$np"), 1373.0, 703.0)

            assertEquals(np, reader.page(canvas.picture).np)
        }
        assertEquals(DetailReader.Page(emptyList(), null, null), reader.page(DetailCanvas().picture))
    }

    @Test
    fun `an upgraded skill has triangles behind its name and not only in its text`() {
        val canvas = DetailCanvas()
        val orange = intArrayOf(20, 150, 255)
        for ((number, y) in listOf(1 to 300, 2 to 506, 3 to 866)) {
            canvas.skill(number, y, 9, isOwn = true)
            canvas.fill(1300..1330, y + 38..y + 65, *orange)
        }
        canvas.fill(1500..1524, 506..538, *orange)
        for (x in listOf(1500, 1545)) canvas.fill(x..x + 24, 866..898, *orange)

        assertEquals(listOf(0, 1, 2), reader.page(canvas.picture).skills.map { it.upgrades })
    }

    private fun skill(number: Int, level: Int?, isOwn: Boolean = false, y: Int = 700, upgrades: Int = 0) =
        DetailReader.Skill(y, number, isOwn, level, upgrades)

    @Test
    fun `what the build leaves out is not looked for in the details`() {
        val values = AccountValue.allBut("appendSkills,commandCodes,fous")
        val before = OwnedServant(12, appends = listOf(0, 10, 0, 0, 0), details = ServantDetails(fouHp = 500))
        val sheet = ServantSheet()
        sheet.head = DetailReader.Head(1000, 990, 1, 2)
        sheet.add(DetailReader.Page(listOf(skill(1, 10, true), skill(2, 9, true, upgrades = 2)), null, 3))
        assertFalse(sheet.isComplete(values))
        sheet.add(DetailReader.Page(listOf(skill(3, 1, true)), null, null))
        assertTrue(sheet.isComplete(values))
        assertFalse(sheet.isComplete(AccountValue.ALL))

        assertNull(sheet.servant(12, 80, 90))
        val old = sheet.servant(12, 80, 90, before, values)!!
        assertEquals(listOf(0, 10, 0, 0, 0) to emptySet(), old.appends to old.unread)
        assertEquals(ServantDetails(500, 0, listOf(0, 2, 0), 1), old.details)
        val new = sheet.servant(12, 80, 90, null, values)!!
        assertEquals(setOf(AccountValue.AppendSkills), new.unread)
        assertEquals(setOf(AccountValue.Fous, AccountValue.CommandCodes), new.details!!.unread)
    }

    @Test
    fun `a servant is put together from all pages`() {
        val sheet = ServantSheet()
        sheet.head = DetailReader.Head(1000, 990, 1, 2)
        sheet.add(DetailReader.Page(listOf(skill(1, 10, true), skill(2, 9, true, upgrades = 2)), null, null))
        assertNull(sheet.servant(12, 80, 90))
        // A class skill that is dark is no append skill
        val classes = listOf(skill(3, 0, true, y = 300), skill(1, null, y = 400), skill(2, 0, y = 500))
        sheet.add(DetailReader.Page(classes + listOf(skill(1, 0, y = 700), skill(2, 10, y = 900)), 600, null))
        sheet.add(DetailReader.Page(listOf(skill(2, 10), skill(3, 0), skill(4, 0), skill(5, 3)), null, null))
        assertNull(sheet.servant(12, 80, 90))
        assertEquals(listOf(10, 9, 0), sheet.unclear(12, 80, 90).skills)
        sheet.add(DetailReader.Page(emptyList(), null, 2))
        sheet.codes = listOf(0, 0, 7, 0, 0)

        assertEquals(
            OwnedServant(
                12, 80, 90, 2, listOf(10, 9, 1), listOf(3), listOf(0, 10, 0, 0, 3), 1,
                ServantDetails(1000, 990, listOf(0, 2, 0), 1, listOf(0, 0, 7, 0, 0)),
            ),
            sheet.servant(12, 80, 90),
        )
        // The top says that there are more upgrades
        sheet.head = DetailReader.Head(1000, 990, 1, 3)
        assertNull(sheet.servant(12, 80, 90))
    }

    @Test
    fun `the codes on the cards are known by their icons`() {
        val codes = CodeReader(MenuFinder(AccountSamples.pictures("account")), AccountSamples.codes)
        val canvas = DetailCanvas()
        canvas.put(BattleSamples.asset("Kr/account/detail_cards.png"), 776.0, 526.0)
        for (i in 0..4) canvas.fill(815 + 207 * i..953 + 207 * i, 605..790, 40, 40, 170)
        // The game never puts them at quite the same place
        for ((i, number) in listOf(0 to 122, 1 to 24, 3 to 40, 4 to 15)) {
            canvas.code(AccountSamples.codes.getValue("$number"), 950 + 207 * i + i % 3, 611 - i % 2)
        }
        val title = assertNotNull(codes.find(canvas.picture))

        assertEquals(listOf(122, 24, 0, 40, 15), codes.read(canvas.picture, title))
        assertNull(codes.find(DetailCanvas().picture))
    }

    /** The box begins further to the left there than its right end tells. These are real screens, from its top to its cards. */
    @Test
    fun `a servant is read on a longer screen`() {
        val sheet = ServantSheet()
        for (i in 0..6) {
            val picture = AccountSamples.picture("wide-details-0$i.png")
            assertEquals(2340, picture.stage.width)
            sheet.head = sheet.head ?: DetailCanvas.reader.head(picture)
            sheet.add(DetailCanvas.reader.page(picture))
        }
        val servant = assertNotNull(sheet.servant(47, 70, 70))

        assertEquals(1, servant.np)
        assertEquals(listOf(2, 1, 2), servant.skills)
        assertEquals(List(5) { 0 }, servant.appends)
    }
}
