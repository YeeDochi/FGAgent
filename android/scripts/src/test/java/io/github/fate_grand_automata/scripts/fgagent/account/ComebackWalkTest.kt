package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest.Kind
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCost
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.safety.ForbiddenTapException
import io.github.fate_grand_automata.scripts.safety.ScreenFence
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.TestFactory
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

/** The ways that the app takes after a lost battle, on drawn screens and with real ones from FGAgent (`compare_account comeback`) */
class ComebackWalkTest {
    private val reader by lazy { DailyQuestReader(AccountSamples.pictures("daily")) }

    @TestFactory
    fun `daily quests as FGAgent reads them`() = AccountSamples.each("daily") { (file, quests) ->
        val seen = reader.read(AccountSamples.picture(file))
        val expected = quests.split(" | ").map { it.split(' ') }

        assertEquals(
            expected.map { listOf(it[0], it[1], it[3]) },
            seen.map { listOf(it.kind.name.lowercase(), "${it.level}", it.className ?: "-") },
        )
        for ((quest, line) in seen.zip(expected)) {
            assert(abs(quest.y - line[2].toInt()) <= 2) {
                "$quest instead of $line"
            }
        }
    }

    @TestFactory
    fun `lists of servants to raise as FGAgent reads them`() = AccountSamples.each("levels") { (file, isEmpty, tiles) ->
        val picture = AccountSamples.picture(file)
        val seen = AccountSamples.readers.lists.read(picture, ListLayout.Levels)

        assertEquals(isEmpty == "empty", AccountSamples.readers.menus.isAt(picture, MenuWord.NoServant, 296, 610))
        assertEquals(tiles.replace(" | ", "\n"), seen.joinToString("\n", transform = AccountSamples::text))
    }

    // -- the daily quests -------------------------------------------------------------------------

    /**
     * The menus from the Terminal to the daily quests, and the list of those with [quests]
     *
     * @param classes of the training grounds, one after the other
     */
    private class DailyPhone(
        private val quests: List<Pair<Kind, Int>>,
        var at: String = "terminal",
        private val classes: List<String> = emptyList(),
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private var offset = 0
        private val end = maxOf(FIRST + PITCH * quests.size - 1000, 0)
        var opened: Pair<Kind, Int>? = null
        var openedClass: String? = null
        var swipes = 0
            private set

        override fun look(): MenuPicture {
            val drawing = Drawing(intArrayOf(120, 90, 40))
            when (at) {
                "terminal" -> drawing.paste(MenuMark.TitleTerminal, MenuMark.EntryGate)
                "gate" -> drawing.paste(MenuMark.TitleGate, MenuMark.EntryDaily)
                "daily" -> drawing.banners()
            }

            return drawing.toPicture()
        }

        private fun Drawing.paste(title: MenuMark, entry: MenuMark) {
            paste(title)
            paste(PICTURES.getValue(entry.file), 1150, ENTRY_Y)
        }

        private fun Drawing.paste(title: MenuMark) = paste(PICTURES.getValue(title.file), title.at!!.x, title.at!!.y)

        private fun Drawing.banners() {
            quests.forEachIndexed { i, (kind, level) ->
                val y = FIRST + PITCH * i - offset
                fill(937..1840, y..y + 98, *COLORS.getValue(kind))
                fill(937..1840, y + 99..y + 200, 160)
                if (y in -90..1040) paste(LEVELS.getValue("level_$level"), 1728, y + 40)
                classOf(i)?.let { paste(LEVELS.getValue("class_$it"), 985, y + 60) }
            }
            fill(0 until Drawing.WIDTH, 0..110, 120, 90, 40)
            paste(MenuMark.TitleDaily)
        }

        private fun classOf(quest: Int) = if (quests[quest].first == Kind.Training) {
            classes.getOrNull(quests.take(quest).count { it.first == Kind.Training })
        } else {
            null
        }

        override fun tap(x: Int, y: Int) {
            when {
                y == 150 -> offset = 0

                y == 870 && at == "daily" -> offset = end

                at == "terminal" -> {
                    check(y in ENTRY_Y..ENTRY_Y + 150)
                    at = "gate"
                }

                at == "gate" -> {
                    check(y in ENTRY_Y..ENTRY_Y + 150)
                    at = "daily"
                }

                else -> {
                    val quest = (y + offset - FIRST) / PITCH
                    opened = quests[quest]
                    openedClass = classOf(quest)
                    at = "support"
                }
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            swipes++
            offset = (offset + fromY - toY).coerceIn(0, end)
        }

        override fun wait(duration: Duration) = Unit

        private companion object {
            const val ENTRY_Y = 400
            const val FIRST = 173
            const val PITCH = 281
            val COLORS = mapOf(
                Kind.Embers to intArrayOf(30, 30, 170),
                Kind.Training to intArrayOf(30, 170, 110),
                Kind.Qp to intArrayOf(20, 150, 200),
            )
            val PICTURES: Map<String, Pixels> by lazy { AccountSamples.pictures("account") }
            val LEVELS: Map<String, Pixels> by lazy { AccountSamples.pictures("daily") }
        }
    }

    private fun DailyPhone.open(kind: Kind, level: Int, className: String? = null) =
        DailyWalk(this, AccountSamples.readers.menus, reader) { at == "support" }.open(kind, level, className)

    private val today = DailyQuest.LEVELS.map { Kind.Embers to it } +
        listOf(10, 25, 40).map { Kind.Training to it } + listOf(5, 10, 25, 40).map { Kind.Qp to it }

    @Test
    fun `the quest is found from the Terminal`() {
        for (wanted in listOf(Kind.Embers to 25, Kind.Embers to 80, Kind.Qp to 40)) {
            val phone = DailyPhone(today)

            assertEquals(wanted.second, phone.open(wanted.first, wanted.second)?.level)
            assertEquals(wanted, phone.opened)
        }
    }

    @Test
    fun `the hardest one below is taken if there is none of this level`() {
        val phone = DailyPhone(today, at = "daily")

        assertEquals(40, phone.open(Kind.Qp, 80)?.level)
        assertEquals(Kind.Qp to 40, phone.opened)
    }

    /** With the training grounds of all classes it took more than two minutes to find a quest for QP. */
    @Test
    fun `a long list is not scrolled through`() {
        val training = List(7) { listOf(10, 25, 40, 60, 80).map { Kind.Training to it } }.flatten()
        val quests = today.filter { it.first == Kind.Embers && it.second < 80 } + training +
            today.filter { it.first == Kind.Qp }
        for ((wanted, level) in listOf(
            (Kind.Qp to 10) to 10,
            (Kind.Qp to 80) to 40,
            (Kind.Embers to 80) to 60,
        )) {
            val phone = DailyPhone(quests, at = "daily")

            assertEquals(level, phone.open(wanted.first, wanted.second)?.level)
            assertEquals(wanted.first to level, phone.opened)
            assertTrue(phone.swipes <= 6)
        }
    }

    @Test
    fun `fifty quests for embers are not scrolled through`() {
        val embers = List(8) { today.filter { it.first == Kind.Embers } }.flatten()
        val phone = DailyPhone(embers + today.filter { it.first != Kind.Embers }, at = "daily")

        assertEquals(40, phone.open(Kind.Training, 40)?.level)
        assertEquals(Kind.Training to 40, phone.opened)
        assertTrue(phone.swipes <= 6)
    }

    @Test
    fun `the training ground of a class`() {
        val levels = listOf(10, 25, 40, 60, 80)
        val quests = today.filter { it.first == Kind.Embers } + (levels + levels).map { Kind.Training to it } +
            today.filter { it.first == Kind.Qp }
        val classes = levels.map { "saber" } + levels.map { "rider" }
        for ((className, level) in listOf("saber" to 40, "rider" to 60, "rider" to 10)) {
            val phone = DailyPhone(quests, at = "daily", classes = classes)
            val opened = phone.open(Kind.Training, level, className)

            assertEquals(level to className, opened?.level to opened?.className)
            assertEquals(Kind.Training to level, phone.opened)
            assertEquals(className, phone.openedClass)
        }
        val phone = DailyPhone(quests, at = "daily", classes = classes)
        assertNull(phone.open(Kind.Training, 40, "caster"))
        assertNull(phone.opened)
    }

    @Test
    fun `nothing is opened if there is none of this kind`() {
        val phone = DailyPhone(today.filter { it.first != Kind.Qp }, at = "daily")

        assertNull(phone.open(Kind.Qp, 80))
        assertNull(phone.opened)
    }

    // -- raising ----------------------------------------------------------------------------------

    /**
     * The Enhance menu, and then real pictures: the empty screen, the top of the list, and somebody who was chosen there
     *
     * @param animation looks after the last button until the result is there, which waits for a tap. `null` without embers
     * @param waits looks before the animation starts
     * @param list instead of the real picture, which shows the top and doesn't move
     * @param then what is there after the button for the recommended embers, the one that uses them, and the one that raises
     * @param isRefused whether the question stays after OK
     */
    private class RaisePhone(
        private val takesTaps: Boolean = true,
        private var animation: Int? = null,
        private var waits: Int = 0,
        private val list: MenuScreen? = null,
        private val then: List<String> = listOf("embers", "servant", "question"),
        private val isRefused: Boolean = false,
        private val afterNotice: String = "servant",
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        var at = "menu"
            private set
        val cards = mutableListOf<Point>()
        val buttons = mutableListOf<Point>()
        val others = mutableListOf<Point>()
        val readers = AccountSamples.readers
        private val screens = listOf("empty", "list", "servant").withIndex()
            .associate { (i, name) -> name to AccountSamples.picture("levels-0$i.png") }

        override fun look() = when (at) {
            "list" -> list?.look() ?: screens.getValue(at)

            "servant" -> screens.getValue(at).also {
                if (buttons.size == 4 && animation != null && waits-- <= 0) at = "result"
            }

            "result" -> RESULT.also { animation = animation!! - 1 }

            "embers" -> EMBERS

            "question" -> QUESTION

            "notice" -> NOTICE

            else -> screens[at] ?: MENU
        }

        override fun tap(x: Int, y: Int) {
            when (at) {
                "result" -> {
                    others += Point(x, y)
                    if (animation!! < 0) {
                        animation = null
                        at = "servant"
                    }
                }

                "menu" -> at = "empty"

                "empty" -> at = "list"

                "list" -> {
                    cards += Point(x, y)
                    if (takesTaps) at = "servant"
                }

                "servant" -> if (Point(x, y) == CHOOSE_SERVANT) at = "list" else press(x, y)

                else -> press(x, y)
            }
        }

        private fun press(x: Int, y: Int) {
            val point = Point(x, y)
            buttons += point
            at = when {
                at == "servant" && point.isNear(RECOMMENDED) -> then[0]
                at == "embers" && point == USE -> then[1]
                at == "servant" && point.isNear(ENHANCE) -> then[2]
                at == "question" && point == RaiseButtons.OK -> if (isRefused) at else "servant"
                at == "question" && point == RaiseButtons.CANCEL -> "servant"
                at == "notice" && point == RaiseButtons.CLOSE_NEWS -> afterNotice
                at == "embers" && point == Point(660, 947) -> "servant"
                else -> error("$point of $at")
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            list?.swipe(x, fromY, toY)
        }

        override fun wait(duration: Duration) = Unit

        private companion object {
            val CHOOSE_SERVANT = Point(295, 600)
            val RECOMMENDED = Point(1633, 253)
            val USE = Point(1260, 947)
            val ENHANCE = Point(1711, 1003)
            val RESULT = Drawing(intArrayOf(60, 40, 20)).toPicture()

            // Nobody has recorded these, so they only have the words that are looked for
            val EMBERS = dialog(EXECUTE, USE)
            val NOTICE = dialog(CLOSE, RaiseButtons.CLOSE_NEWS)
            val QUESTION = dialog(OK, RaiseButtons.OK) {
                val title = MenuMark.TitleLevels
                paste(AccountSamples.pictures("account").getValue(title.file), title.at!!.x, title.at.y)
            }

            fun dialog(word: Pixels, at: Point, more: Drawing.() -> Unit = {}) = Drawing(intArrayOf(120, 90, 40)).run {
                paste(word, at.x - word.width * 3 / 4, at.y - word.height * 3 / 4, 1.5)
                more()

                toPicture()
            }

            val MENU = Drawing(intArrayOf(120, 90, 40)).run {
                val pictures = AccountSamples.pictures("account")
                val title = MenuMark.TitleEnhance
                paste(pictures.getValue(title.file), title.at!!.x, title.at!!.y)
                paste(pictures.getValue(MenuMark.EntryLevels.file), 1150, 300)

                toPicture()
            }
        }
    }

    private fun RaisePhone.walk() = RaiseWalk(Sortable(this) { at == "list" }, readers, BUTTONS, EXECUTE)
    private fun RaisePhone.raise(servant: Int, level: Int) = walk().raise(servant, level)

    /** The pictures don't change, so the level from before is a lower one here. */
    @Test
    fun `the new level and the QP are seen without reading the account`() {
        val phone = RaisePhone()
        val walk = phone.walk()
        assertTrue(walk.raise(47, 15))
        val qp = phone.readers.qp(AccountSamples.picture("levels-02.png"))

        assertNotNull(qp)
        assertEquals(15 to qp, walk.raised(47, 1))
    }

    @Test
    fun `a servant is chosen and gets the embers of the game`() {
        val phone = RaisePhone()
        assertTrue(phone.raise(47, 15))

        // The first card of the second row
        val (x, y) = phone.cards.single()
        assert(x in 113..360 && y in 580..850) { "$x, $y" }
        // The recommended embers, to use them, Enhance, OK
        assertEquals(4, phone.buttons.size)
        for ((button, tap) in listOf(
            Point(1633, 253),
            Point(1260, 947),
            Point(1711, 1003),
            Point(1264, 881),
        ).zip(phone.buttons)) {
            assertTrue(tap.isNear(button), "$tap instead of $button")
        }
    }

    @Test
    fun `nothing more is tapped if a dialog does not come`() {
        for ((then, taps) in listOf(
            listOf("servant", "servant", "question") to 1,
            listOf("embers", "servant", "servant") to 3,
        )) {
            val phone = RaisePhone(then = then)

            assertFalse(phone.raise(47, 15))
            assertEquals(taps, phone.buttons.size, "${phone.buttons}")
            assertEquals("servant", phone.at)
        }
    }

    @Test
    fun `nothing is raised if the game says why not`() {
        // In the Japanese game the dialog is still there below it
        val below = RaisePhone(then = listOf("embers", "notice", "question"), afterNotice = "embers")
        assertFalse(below.raise(47, 15))
        assertEquals("servant", below.at)

        val none = RaisePhone(then = listOf("embers", "notice", "question"))
        assertFalse(none.raise(47, 15))
        assertEquals(listOf(Point(1260, 947), Point(959, 843)), none.buttons.drop(1))
        assertEquals("servant", none.at)

        val refused = RaisePhone(isRefused = true)
        val walk = refused.walk()
        assertFalse(walk.raise(47, 15))
        assertFalse(walk.isMissing)
        assertEquals(listOf(Point(1264, 881), Point(665, 881)), refused.buttons.drop(3))
        assertEquals("servant", refused.at)
    }

    @Test
    fun `another question is not answered`() {
        for ((then, taps) in listOf(
            // It has OK, but nobody has asked for that yet
            listOf("question", "servant", "question") to 1,
            listOf("embers", "question", "question") to 2,
            listOf("embers", "embers", "question") to 2,
            // The game wants to know something else first
            listOf("embers", "servant", "embers") to 3,
        )) {
            val phone = RaisePhone(then = then)

            assertFailsWith<ScreenLostException> { phone.raise(47, 15) }
            assertEquals(taps, phone.buttons.size, "${phone.buttons}")
        }
    }

    @Test
    fun `the result of the enhancement is left`() {
        for ((animation, waits) in listOf(0 to 0, 25 to 0, 25 to 10)) {
            val phone = RaisePhone(animation = animation, waits = waits)

            assertTrue(phone.raise(47, 15))
            assertEquals("servant", phone.at)
            assertEquals(4, phone.buttons.size)
            // Where neither the servant nor the result has a button
            assertEquals(setOf(Point(960, 1050)), phone.others.toSet())
        }
    }

    @Test
    fun `a result that does not end is not waited for forever`() {
        val phone = RaisePhone(animation = 1000)

        assertFailsWith<ScreenLostException> { phone.raise(47, 15) }
    }

    private fun levels() = CardListPhone(
        ListLayout.Levels,
        4,
        extra = {
            for (mark in listOf(MenuMark.TitleLevels, MenuMark.SortedByLevel, MenuMark.HighestFirst)) {
                paste(AccountSamples.pictures("account").getValue(mark.file), mark.at!!)
            }
        },
    )

    @Test
    fun `nothing is enhanced if the servant is not there`() {
        val phone = RaisePhone(list = levels())
        val walk = phone.walk()

        assertFalse(walk.raise(47, 15))
        assertTrue(walk.isMissing)
        assertEquals(emptyList(), phone.cards + phone.buttons)
    }

    @Test
    fun `nothing is enhanced if the list was not seen to its end`() {
        for ((servant, level) in listOf(47 to 16, 200 to 1)) {
            val phone = RaisePhone()
            val walk = phone.walk()

            assertFailsWith<ScreenLostException> { walk.raise(servant, level) }
            assertFalse(walk.isMissing)
            assertEquals(emptyList(), phone.cards + phone.buttons)
        }
    }

    @Test
    fun `nothing is enhanced if the list stays open`() {
        val phone = RaisePhone(takesTaps = false)

        assertFailsWith<ScreenLostException> { phone.raise(47, 15) }
        assertEquals(emptyList(), phone.buttons)
    }

    // -- skills and ascensions --------------------------------------------------------------------

    /**
     * Real pictures of the screens for a skill or an ascension, one after the other
     *
     * @param takes how much QP is gone afterwards
     * @param asks whether the game offers it
     * @param isRefused whether the question stays after OK
     * @param news whether a window about a new story follows the animation
     * @param isRecorded a whole ascension as it was in the game, with its own titles
     */
    private class EnhancePhone(
        private val isSkill: Boolean,
        private val takes: Int,
        private val asks: Boolean = true,
        private val isRefused: Boolean = false,
        private val news: Boolean = false,
        private val takesChoice: Boolean = true,
        private val isRecorded: Boolean = false,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        val readers = AccountSamples.readers
        var at = "menu"
            private set
        val taps = mutableListOf<String>()
        private var skill = 1
        private var qp = QP
        private var animation = if (isRecorded) RECORDED.size else 5
        private var looksAfter = 0
        private val title = if (isSkill) MenuMark.TitleSkills else MenuMark.TitleAscension
        private val pictures = mutableMapOf<Any, MenuPicture>()

        override fun look() = if (isRecorded && at in listOf("servant", "dialog", "animation")) recorded() else drawn()

        private fun recorded() = AccountSamples.picture(
            when (at) {
                "dialog" -> "raises-05.png"

                "animation" -> RECORDED[RECORDED.size - animation]

                else -> if (qp == QP) {
                    "raises-03.png"
                } else if (looksAfter++ == 0) {
                    "raises-06.png"
                } else {
                    "raises-07.png"
                }
            },
        )

        private fun drawn() = pictures.getOrPut(listOf(at, skill, qp)) {
            when (at) {
                "menu" -> Drawing(BLUE).run {
                    paste(MenuMark.TitleEnhance)
                    val entry = if (isSkill) MenuMark.EntrySkills else MenuMark.EntryAscension
                    paste(MARKS.getValue(entry.file), 1150, 300)
                    toPicture()
                }

                "empty" -> titled("levels-00.png")

                "list" -> if (isSkill) AccountSamples.picture("lists-13.png") else titled("levels-01.png")

                "dialog" -> titled(if (isSkill) "raises-08.png" else "raises-04.png")

                "animation" -> Drawing(intArrayOf(60, 40, 20)).toPicture()

                "news" -> Drawing(intArrayOf(60, 40, 20)).run {
                    paste(CLOSE, 878, 816, 1.5)
                    toPicture()
                }

                else -> titled(
                    if (!isSkill) {
                        "raises-03.png"
                    } else if (skill == 3) {
                        "raises-02.png"
                    } else {
                        "raises-00.png"
                    },
                )
            }
        }

        private fun titled(file: String) = Drawing(BLUE).run {
            paste(AccountSamples.picture(file).screen, 0, 0, 1.5)
            fill(1300 until Drawing.WIDTH, 0..80, *BLUE)
            paste(title)
            if (qp != QP && at == "servant") {
                fill(1050..1320, 1014..1062, 20)
                number(qp, Point(1296, 1038), 1.23)
            }
            toPicture()
        }

        private fun Drawing.paste(mark: MenuMark) = paste(MARKS.getValue(mark.file), mark.at!!.x, mark.at.y)

        override fun tap(x: Int, y: Int) {
            val point = Point(x, y)
            when (at) {
                "menu" -> at = "empty"

                "empty" -> at = "list"

                "list" -> at = "servant"

                "servant" -> if (point.isNear(Point(1711, 1003))) {
                    taps += "enhance"
                    if (asks) at = "dialog"
                } else {
                    val chosen = listOf(706, 1138, 1570).indexOfFirst { point.isNear(Point(it, 389)) } + 1
                    check(isSkill && chosen > 0) { "$point" }
                    taps += "skill $chosen"
                    if (takesChoice) skill = chosen
                }

                "dialog" -> when (point) {
                    Point(1264, 881) -> {
                        taps += "ok"
                        if (!isRefused) at = "animation"
                    }

                    Point(665, 881) -> {
                        taps += "cancel"
                        at = "servant"
                    }

                    else -> error("$point in the dialog")
                }

                "animation" -> if (--animation <= 0) {
                    qp = QP - takes
                    at = if (news) "news" else "servant"
                }

                "news" -> if (point == Point(959, 843)) at = "servant"
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = Unit
        override fun wait(duration: Duration) = Unit
        fun walk() = RaiseWalk(Sortable(this) { at == "list" }, readers, BUTTONS, EXECUTE)

        private companion object {
            const val QP = 29_085_090

            /** From the light of the animation to the result, the words of the servant, the reward, and the way back */
            val RECORDED = (30..36).map { "summons-$it.png" }
            val BLUE = intArrayOf(120, 90, 40)
            val MARKS by lazy { AccountSamples.pictures("account") }
        }
    }

    /** What they take, the QP of the player, and whether there is a dialog with OK. The skill is chosen in the tests below. */
    @TestFactory
    fun `real screens of skills and ascensions as FGAgent reads them`() = AccountSamples.each("raises") { columns ->
        val picture = AccountSamples.picture(columns[0])
        val readers = AccountSamples.readers

        assertEquals(columns[1].toIntOrNull(), readers.neededQp(picture))
        assertEquals(columns[2].toLongOrNull(), readers.qp(picture))
        assertEquals(columns[4] == "ok", BUTTONS.isAsking(picture))
    }

    private val skillCost = GrowthCost(200_000, mapOf("skill_blue_saber" to 5))
    private val ascension = GrowthCost(100_000, mapOf("piece_saber" to 5))

    @Test
    fun `a skill is raised`() {
        val phone = EnhancePhone(isSkill = true, takes = 200_000)
        assertTrue(phone.walk().raiseSkill(47, 15, 1, skillCost))
        assertEquals(listOf("enhance", "ok"), phone.taps)

        val other = EnhancePhone(isSkill = true, takes = 200_000)
        assertTrue(other.walk().raiseSkill(47, 15, 3, skillCost))
        assertEquals(listOf("skill 3", "enhance", "ok"), other.taps)
    }

    @Test
    fun `somebody is ascended`() {
        for (news in listOf(false, true)) {
            val phone = EnhancePhone(isSkill = false, takes = 100_000, news = news)

            assertTrue(phone.walk().ascend(47, 15, ascension))
            assertEquals(listOf("enhance", "ok"), phone.taps)
        }
    }

    @Test
    fun `an ascension as it was in the game`() {
        val phone = EnhancePhone(isSkill = false, takes = 100_000, isRecorded = true)

        assertTrue(phone.walk().ascend(47, 15, ascension))
        assertEquals(listOf("enhance", "ok"), phone.taps)
        assertEquals("servant", phone.at)
    }

    @Test
    fun `nothing is tapped at another price or if another skill is chosen`() {
        val phone = EnhancePhone(isSkill = false, takes = 100_000)
        assertFalse(phone.walk().ascend(47, 15, ascension.copy(qp = 300_000)))
        assertEquals(emptyList(), phone.taps)

        val stuck = EnhancePhone(isSkill = true, takes = 200_000, takesChoice = false)
        assertFailsWith<ScreenLostException> { stuck.walk().raiseSkill(47, 15, 2, skillCost) }
        assertEquals(setOf("skill 2"), stuck.taps.toSet())
    }

    @Test
    fun `it says if nothing was raised`() {
        val short = EnhancePhone(isSkill = true, takes = 200_000, asks = false)
        assertFalse(short.walk().raiseSkill(47, 15, 1, skillCost))
        assertEquals(listOf("enhance"), short.taps)

        val refused = EnhancePhone(isSkill = false, takes = 100_000, isRefused = true)
        assertFalse(refused.walk().ascend(47, 15, ascension))
        assertEquals(listOf("enhance", "ok", "cancel"), refused.taps)

        // Something else than expected
        assertFalse(EnhancePhone(isSkill = true, takes = 400_000).walk().raiseSkill(47, 15, 1, skillCost))
    }

    @Test
    fun `Crystallized Lore is never used`() {
        val phone = EnhancePhone(isSkill = true, takes = 200_000)

        assertFailsWith<IllegalArgumentException> {
            phone.walk().raiseSkill(47, 15, 1, GrowthCost(200_000, mapOf("lore" to 1)))
        }
        assertEquals("menu", phone.at)
    }

    // -- leaving the battle -----------------------------------------------------------------------

    /**
     * The screen of a defeat and what follows. It fails the test if OK is tapped in a dialog that isn't about withdrawing.
     *
     * @param sticks how many taps on the button do nothing
     * @param loads how many looks the black screen takes that follows
     * @param isHidden whether Cancel lies over the button in a dialog, as with no Command Spells left
     */
    private class DefeatPhone(
        var at: String = "defeat",
        private var sticks: Int = 0,
        private var loads: Int = 0,
        private val isHidden: Boolean = false,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        val done = mutableListOf<String>()

        override fun look(): MenuPicture {
            if (at == "message" && loads-- > 0) return Drawing(intArrayOf(2, 2, 2)).toPicture()
            val drawing = Drawing(intArrayOf(40, 30, 30))
            val isAsking = at in listOf("question", "revive")
            if (at == "defeat" || (isAsking && !isHidden)) drawing.paste(BUTTON, LEFT, TOP, 1.5)
            if (at == "question" && isHidden) drawing.paste(QUESTION, 888, 219, 1.5)
            val picture = drawing.toPicture()

            return if (isAsking && !isHidden) picture.dark() else picture
        }

        private fun MenuPicture.dark() = MenuPicture(
            Pixels(
                screen.width,
                screen.height,
                ByteArray(screen.width * screen.height * 3) { i ->
                    (screen[i / 3 % screen.width, i / 3 / screen.width, i % 3] * 0.4).toInt().toByte()
                },
            ),
        )

        override fun tap(x: Int, y: Int) {
            fun isAt(left: Int, top: Int) = abs(x - left) < 60 && abs(y - top) < 40
            when (at) {
                "defeat" -> {
                    check(isAt(LEFT + BUTTON.width * 3 / 4, TOP + BUTTON.height * 3 / 4)) { "$x, $y" }
                    if (sticks-- <= 0) at = "question"
                }

                "question" -> {
                    check(isAt(1324, 540))
                    done += "withdraw"
                    at = "message"
                }

                "message" -> {
                    check(loads <= 0) { "Nothing is there yet" }
                    check(isAt(952, 855))
                    at = "menu"
                }

                else -> error("Tapped on $at")
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing scrolls here")
        override fun wait(duration: Duration) = Unit
        fun leave(screen: MenuScreen = this) = WithdrawWalk(screen, BUTTON, QUESTION) { at == "menu" }.leave()

        companion object {
            val BUTTON = BattleSamples.asset("Kr/withdraw.png")
            val QUESTION = BattleSamples.asset("Kr/withdraw_question.png")
            const val LEFT = 500
            const val TOP = 480
        }
    }

    @Test
    fun `the battle is left`() {
        for (sticks in listOf(0, 1, 2)) {
            val phone = DefeatPhone(sticks = sticks).apply { leave() }

            assertEquals("menu", phone.at)
            assertEquals(listOf("withdraw"), phone.done)
        }
    }

    @Test
    fun `the battle is left when the dialog hides the button`() {
        val phone = DefeatPhone(sticks = 1, isHidden = true).apply { leave() }
        assertEquals("menu" to listOf("withdraw"), phone.at to phone.done)

        // Another dialog hides it too
        val revive = DefeatPhone(at = "revive", isHidden = true)
        assertFailsWith<ScreenLostException> { revive.leave() }
        assertEquals("revive", revive.at)
    }

    /** From a battle that was lost with no Command Spells left */
    @Test
    fun `the battle is left on the real screens`() {
        val screens = (0..1).map { AccountSamples.picture("defeat-0$it.png") }
        val taps = mutableListOf<Point>()
        val phone = object : MenuScreen {
            override val stage = screens[0].stage
            override fun look() = screens[taps.size.coerceAtMost(1)]
            override fun tap(x: Int, y: Int) {
                taps += Point(x, y)
            }

            override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing scrolls here")
            override fun wait(duration: Duration) = Unit
        }
        WithdrawWalk(phone, DefeatPhone.BUTTON, DefeatPhone.QUESTION) { taps.size == 2 }.leave()

        assertEquals(2, taps.size)
        assertTrue(taps[0].isNear(Point(652, 488)), "${taps[0]}")
        assertEquals(1324 to 540, taps[1].x to taps[1].y)
    }

    @Test
    fun `the fence lets the battle be left, and nothing else be tapped`() {
        val phone = DefeatPhone(sticks = 1, loads = 2)
        val fence = ScreenFence(phone)
        assertFailsWith<ForbiddenTapException> { fence.check(1324, 540) }
        phone.leave(
            object : MenuScreen by phone {
                override fun tap(x: Int, y: Int) {
                    fence.check(x, y)
                    phone.tap(x, y)
                }
            },
        )

        assertEquals("menu", phone.at)
        assertEquals(listOf("withdraw"), phone.done)

        val asked = ScreenFence(DefeatPhone(at = "revive"))
        for ((x, y) in listOf(1324 to 540, 596 to 540, 952 to 855)) {
            assertFailsWith<ForbiddenTapException> { asked.check(x, y) }
        }
    }

    /** A defeat in the story, the question, and the battle again */
    private class StonePhone(vararg files: String, private val stones: Int = 1) : MenuScreen {
        private val screens = files.map { AccountSamples.picture(it) }
        private val fence = ScreenFence(this, stones)
        override val stage = screens[0].stage
        val taps = mutableListOf<Point>()
        var paidAt: Int? = null
        val walk = ReviveWalk(
            this,
            BattleSamples.asset("Kr/revive_stone.png"),
            BattleSamples.asset("Kr/revive_question.png"),
        )

        override fun look() = screens[taps.size.coerceAtMost(screens.lastIndex)]
        override fun tap(x: Int, y: Int) {
            fence.check(x, y)
            taps += Point(x, y)
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing scrolls here")
        override fun wait(duration: Duration) = Unit
        fun revive() = walk.revive { paidAt = taps.size }
    }

    @Test
    fun `a Spirit Vein Stone revives the party on the real screens`() {
        val phone = StonePhone("defeat-02.png", "defeat-03.png", "revived-00.png")
        assertTrue(phone.walk.isOffered())
        phone.revive()

        assertEquals(2, phone.taps.size)
        assertTrue(phone.taps[0].isNear(Point(429, 456)), "${phone.taps[0]}")
        assertEquals(1320 to 640, phone.taps[1].x to phone.taps[1].y)
        assertEquals(1, phone.paidAt)
    }

    @Test
    fun `no stone is offered elsewhere`() {
        // A daily quest, the question whether to withdraw from it, one that is open already, and a battle
        for (file in listOf("defeat-00.png", "defeat-01.png", "defeat-03.png", "revived-00.png")) {
            assertFalse(StonePhone(file).walk.isOffered(), file)
        }
    }

    @Test
    fun `no stone is used without the question about it`() {
        // Another window comes up
        val phone = StonePhone("defeat-02.png", "defeat-01.png")
        assertFailsWith<ScreenLostException> { phone.revive() }
        assertEquals(1 to null, phone.taps.size to phone.paidAt)

        val stuck = StonePhone("defeat-02.png", "defeat-03.png", "defeat-02.png")
        assertFailsWith<ScreenLostException> { stuck.revive() }
        assertEquals(2, stuck.taps.size)

        assertFailsWith<ForbiddenTapException> { StonePhone("defeat-02.png", stones = 0).revive() }
    }

    @Test
    fun `nothing is tapped while the game is loading`() {
        val phone = DefeatPhone(loads = 8).apply { leave() }

        assertEquals("menu", phone.at)
    }

    @Test
    fun `a dialog that was open before is not answered`() {
        val phone = DefeatPhone(at = "revive")

        assertFailsWith<ScreenLostException> { phone.leave() }
        assertEquals("revive", phone.at)
    }

    @Test
    fun `OK is not tapped if the question does not come`() {
        val phone = DefeatPhone(sticks = 99)

        assertFailsWith<ScreenLostException> { phone.leave() }
        assertEquals(emptyList(), phone.done)
    }

    private companion object {
        val CLOSE by lazy { BattleSamples.asset("Kr/close.png") }
        val OK by lazy { BattleSamples.asset("Kr/ok-kr.png") }
        val EXECUTE by lazy { BattleSamples.asset("Kr/execute.png") }
        val BUTTONS by lazy { RaiseButtons(listOf("ok-kr", "ok").map { BattleSamples.asset("Kr/$it.png") }, CLOSE) }
    }
}

/** Words are found to a pixel or two. */
private fun Point.isNear(other: Point) = abs(x - other.x) <= 5 && abs(y - other.y) <= 5
