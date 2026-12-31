package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Bronze
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Copper
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Gold
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.SQ
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum.Silver
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.assertThrows
import kotlin.math.abs
import kotlin.math.sqrt
import kotlin.random.Random
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.time.Duration

class FreeQuestTest {
    private val reader = FreeQuestReader(PICTURES)
    private val chapters = ChapterReader(BANNERS)

    /** The orange numbers and the free quests, by where they are */
    @TestFactory
    fun `maps and quest lists`() = AccountSamples.each("free_quests") { (file, badges, quests) ->
        val picture = AccountSamples.picture(file)

        assertEquals(badges, reader.badges(picture).joinToString(" | ") { "${it.x} ${it.y}" })
        assertEquals(quests, reader.quests(picture).joinToString(" | ") { "${it.x} ${it.y}" })
    }

    /** Real lists of chapters: which numbers are the same, whether the story is finished there, and the names of the records */
    @Test
    fun `numbers on the banners`() {
        class Number(val file: String, val picture: MenuPicture, val badge: FreeQuestReader.Badge)
        val numbers = (0..5).flatMap { i ->
            val file = "records-%02d.png".format(i)
            val picture = AccountSamples.picture(file)
            reader.badges(picture).filter { it.x - picture.stage.shift(Side.Right) in 1770..1850 && it.y in 150..860 }
                .map { Number(file, picture, it) }
        }
        val groups = mutableListOf<MutableList<Number>>()
        for (number in numbers) {
            val code = NumberLook(number.picture, number.badge.x, number.badge.y).code
            val group = groups.filter { group ->
                group.any { NumberLook(it.picture, it.badge.x, it.badge.y).isLike(code) }
            }
            if (group.isEmpty()) groups += mutableListOf(number) else group.single() += number
        }

        assertEquals(
            REAL_NUMBERS,
            groups.map { group ->
                group.joinToString(" ") {
                    it.file.removeSurrounding("records-", ".png") +
                        ":" +
                        it.badge.y
                }
            },
        )
        // The interludes of the story and the globe have no end
        assertEquals(
            listOf("01:765", "04:182"),
            numbers.filter { !reader.isCleared(it.picture, it.badge) }.map {
                it.file.removeSurrounding("records-", ".png") +
                    ":" +
                    it.badge.y
            },
        )
    }

    @Test
    fun `names of the main records`() {
        val finder = AccountSamples.readers.menus
        val names = mapOf("00" to 620, "01" to 450, "04" to 450).map { (file, middle) ->
            val picture = AccountSamples.picture("records-$file.png")
            val shift = picture.stage.shift(Side.Right)
            listOf(150..middle, middle..860).mapNotNull { rows ->
                finder.find(picture, MenuWord.RecordBanner, rows, 1035 + shift..1755 + shift)
                    ?.let { reader.nameOf(Look(picture.crop(1530 + shift, it.y - 30, 168, 60))) }
            }
        }

        assertEquals(listOf(listOf("record_1_5", "record_1"), listOf("record_1_5", "record_1"), emptyList()), names)
    }

    // -- the way to them --------------------------------------------------------------------------

    /**
     * @param rewards how many times each of its free quests has to be won until its reward is given
     * @param others quests of another kind that are open
     */
    private class Place(val x: Int, val y: Int, val rewards: MutableList<Int>, val others: Int = 0) {
        val isMarked get() = others > 0 || rewards.any { it > 0 }
    }

    /** Where its banner is: on the Terminal, in the main record there, or on the Terminal too but with the globe in between */
    private enum class At { Terminal, Record, Globe }

    /** @param war its number, if it has the banner of a real chapter */
    private class Chapter(
        vararg val places: Place,
        val at: At = At.Terminal,
        val war: Int? = null,
        val isCleared: Boolean = true,
    ) {
        val isMarked get() = left > 0
        val left get() = places.sumOf { it.others + it.rewards.count { times -> times > 0 } }
    }

    private class Notes : ChapterNotes {
        val saved = mutableMapOf<String, String>()
        override fun get(chapter: String) = saved[chapter]
        override fun save(chapter: String, number: String) {
            saved[chapter] = number
        }
    }

    /**
     * The Terminal, the maps of the [chapters], the newest first, and the lists of their places. Everything looks a little like
     * the game, and lies where it does there.
     *
     * @param hasMore whether the Terminal also has the globe and the interludes of the story, both with a number
     */
    private class Game(
        private vararg val chapters: Chapter,
        private var chapter: Int? = null,
        private val hasMore: Boolean = false,
    ) : MapScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private var x = 500
        private var y = 200
        private var place: Int? = null
        private var scrolled = 0

        /** The list with the chapters that are finished is open. */
        private var isInRecord = false

        /** The chapter whose banner is beside the globe */
        private var onGlobe: Int? = null
        var records = 0
            private set

        /** The chapters whose maps were opened */
        val maps = mutableListOf<Int>()

        /** How often the list was moved to its lower end */
        var ends = 0
            private set

        /** The chapter, the place and the row of the quest whose support list is open */
        var quest: Triple<Int, Int, Int>? = null
            private set

        /** The party screen that opens from the menu. It has the same button as the list of a place. */
        var isParty = false

        fun win() {
            val (chapter, place, row) = quest!!
            chapters[chapter].places[place].rewards[row]--
            quest = null
        }

        fun lose() {
            quest = null
        }

        override fun look() = Drawing(intArrayOf(60, 50, 40)).apply {
            val chapter = chapter
            val place = place
            when {
                quest != null -> Unit

                isParty -> {
                    paste(MENUS.getValue("title_party"), 1490, 12)
                    paste(MENUS.getValue("close_list"), 37, 28)
                }

                chapter == null && onGlobe != null -> {
                    paste(MENUS.getValue("title_ordeal"), 1643, 10)
                    paste(MENUS.getValue("go_back"), 105, 42)
                    banner(onGlobe!!, 300)
                }

                chapter == null -> list()

                place == null -> map(chapter)

                else -> {
                    paste(MENUS.getValue("close_list"), 37, 28)
                    val it = chapters[chapter].places[place]
                    it.rewards.forEachIndexed { row, left ->
                        val top = 200 + 282 * row
                        paste(PICTURES.getValue("logo"), 975, top, 1.5)
                        pattern(chapter * 100 + place * 10 + row, 975 + 185, top - 27, 420, 51)
                        if (left > 0) paste(PICTURES.getValue("first_reward"), 975 + 687, top + 18, 1.5)
                    }
                }
            }
        }.toPicture()

        private fun chaptersAt(vararg at: At) = chapters.indices.filter { chapters[it].at in at }

        /** The chapters by their number, and the others by the words on them, from the top */
        private val banners: List<Any>
            get() = if (isInRecord) {
                chaptersAt(At.Record)
            } else {
                buildList {
                    if (hasMore) add("banner_ordeal")
                    addAll(chaptersAt(At.Terminal, At.Globe))
                    if (chaptersAt(At.Record).isNotEmpty()) add("banner_record")
                    if (hasMore) add("banner_interlude")
                }
            }

        private fun Drawing.list() {
            if (isInRecord) {
                paste(MENUS.getValue("title_record"), 1452, 4)
                paste(MENUS.getValue("close_list"), 37, 28)
            } else {
                paste(MENUS.getValue("title_terminal"), 1650, 8)
                if (300 - scrolled > 130) paste(MENUS.getValue("entry_gate"), 1450, 300 - scrolled)
            }
            banners.forEachIndexed { i, it ->
                val y = bannerY(i)
                if (y in 150..1000) banner(it, y)
            }
        }

        private fun Drawing.banner(what: Any, y: Int) {
            if (what is Int) {
                val chapter = chapters[what]
                val bar = chapter.war?.let { BANNERS.getValue("$it") }
                if (bar ==
                    null
                ) {
                    pattern(1000 + what, 1100, y - 60, 640, 120)
                } else {
                    paste(bar, 1047, y - bar.height * 3 / 2, 3.0)
                }
                if (chapter.isMarked) badge(1808, y - 80, chapter.left)
                if (chapter.isCleared) ribbon(y)
            } else {
                val word = MENUS.getValue(what as String)
                val left = if (what == "banner_record") chaptersAt(At.Record).sumOf { chapters[it].left } else 7
                fill(1050..1740, maxOf(y - 60, 0)..minOf(y + 60, 1079), 90, 60, 20)
                if (what == "banner_record") {
                    paste(word, 1188, y - word.height / 2)
                    paste(PICTURES.getValue("record_1"), 1530, y - 30, 1.5)
                } else {
                    paste(word, 1390 - word.width / 2, y - word.height / 2)
                }
                if (left > 0) badge(1808, y - 80, left)
                ribbon(y)
            }
        }

        private fun Drawing.ribbon(y: Int) = paste(PICTURES.getValue("clear"), 1597, y + 62, 1.5)

        private fun bannerY(i: Int) = (if (isInRecord) 280 else 560) + 254 * i - scrolled

        /** The list can be moved until the last banner is at the upper end. */
        private val lastScroll get() = maxOf(0, bannerY(banners.lastIndex) + scrolled - 280)

        private fun Drawing.map(chapter: Int) {
            for (row in 0..13) {
                for (column in 0..24) {
                    val (left, top) = column * 80 - x % 80 to row * 80 - y % 80
                    val tile = Random((left + x) / 80 * 1000 + (top + y) / 80 + 7 * chapter)
                    val color = 60 + tile.nextInt(60)
                    fill(
                        maxOf(left, 0)..minOf(left + 79, Drawing.WIDTH - 1),
                        top..top + 79,
                        color,
                        color + 10,
                        color + 25,
                    )
                }
            }
            chapters[chapter].places.forEachIndexed { i, it ->
                val (left, top) = it.x - x to it.y - y
                if (left !in 100..1800 || top !in 60..1000) return@forEachIndexed
                pattern(chapter * 50 + i, left - 70, top - 60, 140, 100)
                if (it.isMarked) badge(left + 78, top - 58)
            }
            if (chapters[chapter].at == At.Globe) {
                paste(MENUS.getValue("go_back"), 105, 42)
            } else {
                paste(MENUS.getValue("to_terminal"), 37, 28)
            }
            // Presents that wait
            badge(660, 900)
        }

        /** @param count the number, which is only as many lines */
        private fun Drawing.badge(x: Int, y: Int, count: Int = 1) {
            for ((radius, color) in listOf(34 to intArrayOf(250, 250, 250), 29 to intArrayOf(20, 100, 235))) {
                for (row in -radius..radius) {
                    val half = sqrt((radius * radius - row * row).toDouble()).toInt()
                    fill(maxOf(x - half, 0)..minOf(x + half, Drawing.WIDTH - 1), y + row..y + row, *color)
                }
            }
            val lines = minOf(count, 3)
            repeat(lines) { i ->
                val left = x - 3 + 5 * (2 * i - lines + 1)
                fill(left..left + 5, y - 12..y + 12, 250)
            }
        }

        private fun Drawing.pattern(seed: Int, left: Int, top: Int, width: Int, height: Int) {
            val random = Random(seed)
            for (y in 0 until height step 17) {
                for (x in 0 until width step 20) {
                    val color = random.nextInt(30, 230)
                    val xs = maxOf(left + x, 0)..minOf(left + minOf(x + 19, width - 1), Drawing.WIDTH - 1)
                    fill(xs, top + y..top + minOf(y + 16, height - 1), color)
                }
            }
        }

        override fun tap(x: Int, y: Int) {
            val chapter = chapter
            val place = place
            val isBack = abs(x - 137) < 30 && abs(y - 63) < 30
            when {
                quest != null -> error("The quest is open already")

                isParty -> {
                    check(isBack)
                    isParty = false
                }

                chapter == null && onGlobe != null -> if (isBack) {
                    onGlobe = null
                } else {
                    check(abs(y - 300) < 40)
                    openMap(onGlobe!!)
                }

                chapter == null -> when {
                    x > 1870 -> {
                        scrolled = lastScroll
                        ends++
                    }

                    isBack -> {
                        check(isInRecord) { "These are the news" }
                        isInRecord = false
                        scrolled = before
                    }

                    else -> tapBanner(banners[banners.indices.single { abs(bannerY(it) - y) < 40 }])
                }

                place == null -> if (isBack) {
                    this.chapter = null
                    if (onGlobe == null && !isInRecord) scrolled = 0
                } else {
                    this.place = chapters[chapter].places.indexOfFirst {
                        abs(it.x - this.x - x) < 50 && abs(it.y - this.y - y) < 40
                    }.also { check(it >= 0) { "There is nothing at $x, $y" } }
                }

                isBack -> this.place = null

                else -> quest = Triple(chapter, place, (y - 200) / 282)
            }
        }

        /** How far the Terminal was moved when the record was opened */
        private var before = 0

        private fun tapBanner(what: Any) {
            when {
                what == "banner_record" -> {
                    isInRecord = true
                    records++
                    before = scrolled
                    scrolled = 0
                }

                what !is Int -> error("There are no free quests behind $what")

                chapters[what].at == At.Globe -> onGlobe = what

                else -> openMap(what)
            }
        }

        private fun openMap(chapter: Int) {
            this.chapter = chapter
            maps += chapter
            x = 500
            y = 200
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            if (chapter == null) scrolled = (scrolled + fromY - toY).coerceIn(0, lastScroll)
        }

        override fun drag(fromX: Int, fromY: Int, toX: Int, toY: Int) {
            check(chapter != null && place == null)
            x = (x + fromX - toX).coerceIn(0, 1500)
            y = (y + fromY - toY).coerceIn(0, 700)
        }

        override fun wait(duration: Duration) = Unit
    }

    private fun walk(game: Game, notes: Notes = Notes()) =
        FreeQuestWalk(game, AccountSamples.readers.menus, reader, chapters, notes, { }) { game.quest != null }

    /** Every quest until its reward is there, on one map after the other, the oldest first */
    @Test
    fun `all quests with a reward are opened`() {
        val game = Game(
            Chapter(Place(3000, 1300, mutableListOf(1))),
            Chapter(Place(700, 500, mutableListOf(0))),
            Chapter(
                Place(400, 300, mutableListOf(0, 2)),
                Place(1300, 700, mutableListOf(0), others = 1),
                Place(3100, 900, mutableListOf(1)),
            ),
        )
        val walk = walk(game)
        val opened = mutableListOf<Triple<Int, Int, Int>>()
        while (walk.open()) {
            opened += game.quest!!
            game.win()
        }

        assertEquals(listOf(Triple(2, 0, 1), Triple(2, 0, 1), Triple(2, 2, 0), Triple(0, 0, 0)), opened)
    }

    /** It must not be taken for the quests of a place, from where the way back leads to a map. */
    @Test
    fun `starts at the parties`() {
        val game = Game(Chapter(Place(700, 500, mutableListOf(1)))).apply { isParty = true }

        assertTrue(walk(game).open())
        assertEquals(Triple(0, 0, 0), game.quest)
    }

    /** The chapters of a finished part are in a list of their own, and those of the Ordeal Call behind the globe. */
    @Test
    fun `chapters that are not on the Terminal itself`() {
        val game = Game(
            Chapter(Place(1000, 600, mutableListOf(1)), at = At.Globe),
            Chapter(Place(900, 500, mutableListOf(0))),
            Chapter(Place(1000, 600, mutableListOf(1)), at = At.Record),
            Chapter(Place(700, 500, mutableListOf(0)), at = At.Record),
            Chapter(Place(700, 500, mutableListOf(0)), at = At.Record),
            // Something is left there, but no free quest
            Chapter(Place(1300, 700, mutableListOf(0), others = 1), at = At.Record),
            hasMore = true,
        )
        val walk = walk(game)
        val opened = mutableListOf<Triple<Int, Int, Int>>()
        while (walk.open()) {
            opened += game.quest!!
            game.win()
        }

        assertEquals(listOf(Triple(2, 0, 0), Triple(0, 0, 0)), opened)
        // It goes on where it was, instead of from the oldest chapter on
        assertEquals(1, game.records)
        assertEquals(2, game.ends)
    }

    /** What is left there is no free quest, so the next run does not look at it again, until the number changes. */
    @Test
    fun `chapters are remembered`() {
        fun other() = Place(1300, 700, mutableListOf(0), others = 1)
        val inRecord = Chapter(other(), Place(700, 500, mutableListOf(1)), at = At.Record, war = 106)
        val goesOn = Chapter(other(), war = 302, isCleared = false)
        val all =
            arrayOf(
                goesOn,
                Chapter(other(), war = 301),
                inRecord,
                Chapter(Place(700, 500, mutableListOf(0)), at = At.Record),
            )
        val notes = Notes()
        val first = Game(*all)
        val walk = walk(first, notes)
        assertTrue(walk.open())
        first.win()
        assertFalse(walk.open())
        assertEquals(setOf("106", "301", "record_1"), notes.saved.keys)

        val second = Game(*all)
        assertFalse(walk(second, notes).open())
        assertEquals(0, second.records)
        assertEquals(listOf(0), second.maps)

        inRecord.places[1].rewards[0] = 1
        val third = Game(*all)
        assertTrue(walk(third, notes).open())
        assertEquals(Triple(2, 1, 0), third.quest)
    }

    @Test
    fun `a chapter with a quest that was lost is not remembered`() {
        val all =
            arrayOf(
                Chapter(Place(1000, 600, mutableListOf(1)), war = 301),
                Chapter(Place(1000, 600, mutableListOf(1)), war = 201),
            )
        val notes = Notes()
        val game = Game(*all)
        val walk = walk(game, notes)
        assertTrue(walk.open())
        walk.leaveOut()
        game.lose()
        assertTrue(walk.open())
        game.win()
        assertFalse(walk.open())
        assertEquals(emptySet(), notes.saved.keys)
    }

    /** The button for the news on the Terminal looks like the one of a list, except for the word on it. */
    @Test
    fun `the Terminal is no list of quests`() {
        fun marks(file: String) = listOf(MenuMark.TitleTerminal, MenuMark.CloseList, MenuMark.ToTerminal)
            .filter { AccountSamples.readers.menus.find(AccountSamples.picture(file), it) != null }

        assertEquals(listOf(MenuMark.TitleTerminal), marks("free_quests-06.png"))
        // The points for the rewards of an event are where the title was
        assertEquals(listOf(MenuMark.TitleTerminal), marks("terminal-event-00.png"))
        assertEquals(listOf(MenuMark.CloseList), marks("free_quests-02.png"))
        assertEquals(listOf(MenuMark.ToTerminal), marks("free_quests-00.png"))
    }

    /** The button for the rewards of an event may be where its title was. */
    @Test
    fun `the Terminal is known without its title`() {
        for (width in listOf(1920, 2340)) {
            fun terminal(mark: MenuMark?) = Drawing(intArrayOf(60, 30, 10), MenuStage(width)).run {
                if (mark != null) paste(MENUS.getValue(mark.file), mark.at!!)
                AccountSamples.readers.menus.find(toPicture(), MenuMark.TitleTerminal)
            }

            assertNotNull(terminal(MenuMark.News))
            for (other in listOf(MenuMark.CloseList, MenuMark.ToTerminal, MenuMark.GoBack, null)) {
                assertNull(terminal(other), "$other")
            }
        }
    }

    @Test
    fun `a chapter whose map is open comes first`() {
        val game = Game(
            Chapter(Place(1000, 600, mutableListOf(1))),
            Chapter(Place(1000, 600, mutableListOf(1))),
            chapter = 0,
        )
        assertTrue(walk(game).open())
        assertEquals(Triple(0, 0, 0), game.quest)
    }

    @Test
    fun `a quest that was lost is left out, and others at its place are not`() {
        val game = Game(Chapter(Place(1000, 600, mutableListOf(1, 1))))
        val walk = walk(game)
        assertTrue(walk.open())
        game.lose()
        walk.leaveOut()
        assertTrue(walk.open())
        assertEquals(Triple(0, 0, 1), game.quest)
        game.win()
        assertFalse(walk.open())
    }

    // -- apples -----------------------------------------------------------------------------------

    private fun apples(screen: MenuScreen, isShown: () -> Boolean = { true }) = AppleWalk(
        screen,
        AccountSamples.pictures("apples"),
        listOf("ok-kr", "ok").map {
            BattleSamples.asset("Kr/$it.png")
        },
        isShown,
    )

    /**
     * The window as the game showed it.
     *
     * @param opens what comes up when a row is tapped, or `null` if that is nothing
     */
    private inner class ApWindow(private val opens: MenuPicture?) : MenuScreen {
        private val pictures = (0..2).map { AccountSamples.picture("apples-0$it.png") }
        override val stage = pictures[0].stage
        private var isAtEnd = false
        private var isAsking = false
        var isShown = true
            private set
        val rows = mutableListOf<Int>()

        override fun look() = if (isAsking) opens!! else pictures[if (isAtEnd) 1 else 0]

        override fun tap(x: Int, y: Int) {
            val fromMiddle = x - look().stage.width / 2
            when {
                isAsking -> {
                    // The middle of the button is at 300. The drawn one is at 277
                    check(fromMiddle in 270..305 && y in 835..875) { "Not OK: $fromMiddle, $y" }
                    isAsking = false
                    isShown = false
                }

                fromMiddle in 550..580 -> isAtEnd = y > 500

                else -> {
                    rows += y
                    isAsking = opens != null
                }
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) = error("Nothing is swiped here")
        override fun wait(duration: Duration) = Unit
    }

    /** The question comes with the same buttons as others of the game. */
    private val question by lazy {
        Drawing(intArrayOf(90, 60, 40), AccountSamples.picture("apples-00.png").stage).apply {
            val ok = BattleSamples.asset("Kr/ok-kr.png")
            on(Side.Middle) { paste(ok, 1237 - ok.width * 3 / 4, 840 - ok.height * 3 / 4, 1.5) }
        }.toPicture()
    }

    @Test
    fun `rows that can be used`() {
        val (top, end, notice) = (0..2).map { AccountSamples.picture("apples-0$it.png") }
        val walk = apples(ApWindow(null))
        fun rows(picture: MenuPicture) =
            AppleWalk.KINDS.mapNotNull { kind -> walk.row(picture, kind)?.let { kind to it } }

        assertEquals(listOf(Silver to 707, Gold to 485), rows(top))
        // There is none of the others
        assertEquals(listOf(Silver to 302), rows(end))
        assertEquals(emptyList(), rows(notice))
    }

    @Test
    fun `an apple is only eaten after the game has asked`() {
        val window = ApWindow(question)
        assertEquals(Silver, apples(window) { window.isShown }.eat(listOf(Copper, Bronze, Silver, Gold)))
        assertEquals(1, window.rows.size)
        assertFalse(window.isShown)

        // As if the AP were full
        val full = ApWindow(AccountSamples.picture("apples-02.png"))
        assertThrows<ScreenLostException> { apples(full).eat(listOf(Gold)) }
        assertTrue(full.isShown)
    }

    @Test
    fun `the game asks in two ways`() {
        // How many, if more than one can be used, and otherwise only whether
        for ((name, y) in listOf("apples-03.png" to 871, "apples-04.png" to 842)) {
            val picture = AccountSamples.picture(name)
            val ok = apples(ApWindow(null)).findOk(picture)!!
            assertTrue(abs(ok.y - y) <= 2 && abs(ok.x - 1260) <= 2, "$name: $ok")

            val window = ApWindow(picture)
            assertEquals(Silver, apples(window) { window.isShown }.eat(listOf(Silver)))
            assertFalse(window.isShown)
        }
    }

    @Test
    fun `an apple is not eaten while the game still asks`() {
        val stuck = object : MenuScreen by ApWindow(question) {
            private var taps = 0
            override fun tap(x: Int, y: Int) {
                taps++
            }

            override fun look() = if (taps < 2) AccountSamples.picture("apples-00.png") else question
        }
        assertThrows<ScreenLostException> { apples(stuck) { false }.eat(listOf(Silver)) }
    }

    @Test
    fun `without the right apples nothing is tapped`() {
        val window = ApWindow(question)
        assertNull(apples(window).eat(listOf(Copper, Bronze)))
        assertNull(apples(window).eat(emptyList()))
        assertEquals(emptyList(), window.rows)
    }

    @Test
    fun `Saint Quartz is no apple`() {
        assertFalse(SQ in AppleWalk.KINDS)
    }

    @Test
    fun `Saint Quartz is never used`() {
        val apples = apples(ApWindow(question))
        assertThrows<IllegalArgumentException> { apples.eat(listOf<RefillResourceEnum>(SQ)) }
    }

    private companion object {
        val PICTURES by lazy { AccountSamples.pictures("free_quests") }
        val MENUS by lazy { AccountSamples.pictures("account") }
        val REAL_NUMBERS = listOf("00:668 01:513 05:262", "01:765", "02:282 03:284 04:687", "04:182", "04:434")
        val BANNERS by lazy { AccountSamples.pictures("banners") }
    }
}
