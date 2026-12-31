package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.lib_automata.Pixels
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds

/** The walk through the details of all servants, with cards that are not certain: 77 and 3 look a little more like 5. */
class DetailsWalkTest {
    private enum class Shown { Origins, Details, Menu, Skills, List }

    /** @param isClear whether everybody can tell who it is, on this page and if it is looked at again */
    private class Card(val number: Int, val level: Int, val isClear: (page: Int, isAgain: Boolean) -> Boolean)

    /**
     * A phone whose lists have these cards. It opens what is tapped, and always shows the same details.
     *
     * @param hasTotal whether the tab says how many cards there are
     * @param deafCloses so many taps on the button that closes the details do nothing
     * @param startsInDetails whether somebody is open already
     */
    private class Phone(
        private val cards: List<Card> = listOf(sure(5), doubt(77)),
        private val hasTotal: Boolean = false,
        private var deafCloses: Int = 0,
        startsInDetails: Boolean = false,
    ) : MenuScreen {
        override val stage = MenuStage(Drawing.WIDTH)
        private var shown = if (startsInDetails) Shown.Details else Shown.Origins
        private var isSorting = false
        private var isAgain = false

        /** How many servants were opened */
        var opened = 0
            private set

        /** On the first look, and if a page is looked at again */
        private val origins = listOf(false, true).map { isAgain ->
            list(ListLayout.Origins, MenuMark.TitleOrigins, MenuMark.HighestOriginFirst, isAgain) {
                mark(MenuMark.SortedByLevel)
                // The open tab
                fill(33..62, 158..227, 40, 180, 220)
                if (hasTotal) {
                    // The numbers are in the middle, so fewer than three digits are further to the left
                    val shift = (cards.size.toString().length - 3) * 8
                    number(cards.size, Point(125 + shift, 214), 1.23)
                    number(900, Point(207 + shift, 214), 1.23)
                }
            }
        }
        private val servants = list(ListLayout.Skills, MenuMark.TitleSkills, MenuMark.NewestFirst)
        private val details = DetailCanvas().apply { skill(1, 600, 9, isOwn = true) }.picture
        private val menu = Drawing(GRAY).apply {
            mark(MenuMark.TitleEnhance)
            paste(pictures.getValue(MenuMark.EntrySkills.file), ENTRY)
        }.toPicture()
        private val skills = Drawing(GRAY).apply { mark(MenuMark.TitleSkills) }.toPicture()

        private fun Drawing.mark(mark: MenuMark) = paste(pictures.getValue(mark.file), mark.at!!)

        private fun list(
            layout: ListLayout,
            title: MenuMark,
            order: MenuMark,
            isAgain: Boolean = false,
            more: Drawing.() -> Unit = {},
        ): CardListPhone {
            val rows = (cards.size + layout.columns - 1) / layout.columns

            return CardListPhone(layout, rows, cards = cards.size, metal = { Metal.Gold }) { corner ->
                mark(title)
                mark(order)
                more()
                val page = if (corner(0).y < layout.view.first) 1 else 0
                cards.forEachIndexed { i, card ->
                    val (x, y) = corner(i)
                    val other = if (card.number == 5) 77 else card.number
                    val face = if (card.isClear(page, isAgain)) face(card.number) else mixed(face(5), face(other))
                    fun at(place: Double) = (place * layout.zoom).roundToInt()
                    paste(face, x + at(FACE_X), y + at(FACE_Y), FACE_WIDTH * layout.zoom / face.width)
                    if (layout != ListLayout.Origins) return@forEachIndexed
                    // Only embers and the like have 1/1
                    val most = if (card.level == 1) 50 else card.level
                    "${card.level}/$most".reversed().forEachIndexed { place, char ->
                        val digit = digits.getValue(if (char == '/') "slash" else "$char")
                        val middle = x + LEVEL_X - LEVEL_PITCH * place
                        val left = (middle - (digit.width - 1) / 2.0).roundToInt()
                        paste(digit, left, (y + LEVEL_Y - (digit.height - 1) / 2.0).roundToInt(), isStencil = true)
                    }
                }
            }
        }

        private fun dialog(key: Point) = Drawing(GRAY).apply {
            mark(MenuMark.SortDialog)
            fill(key.x - 100..key.x - 71, key.y - 15..key.y + 14, 255)
        }.toPicture()

        private val byLevel = dialog(AccountWalk.BY_LEVEL)
        private val byDate = dialog(AccountWalk.BY_DATE)

        override fun look() = when (shown) {
            Shown.Origins -> if (isSorting) byLevel else origins.map { it.look() }[if (isAgain) 1 else 0]
            Shown.List -> if (isSorting) byDate else servants.look()
            Shown.Details -> details
            Shown.Menu -> menu
            Shown.Skills -> skills
        }

        override fun tap(x: Int, y: Int) {
            val isList = shown == Shown.Origins || shown == Shown.List
            when {
                isSorting -> isSorting = Point(x, y) != AccountWalk.SORT_OK

                isList && x == AccountWalk.SORT.x && y == AccountWalk.SORT.y -> isSorting = true

                y == 63 && shown == Shown.Details && deafCloses > 0 -> deafCloses--

                // The button that leaves a screen
                y == 63 -> shown = if (shown == Shown.Details) Shown.Origins else Shown.Menu

                shown == Shown.Origins && y in ListLayout.Origins.view -> {
                    shown = Shown.Details
                    opened++
                }

                shown == Shown.Menu -> shown = Shown.Skills

                shown == Shown.Skills -> shown = Shown.List
            }
        }

        override fun swipe(x: Int, fromY: Int, toY: Int) {
            isAgain = false
            if (shown == Shown.Origins) origins.forEach { it.swipe(x, fromY, toY) }
            if (shown == Shown.List) servants.swipe(x, fromY, toY)
        }

        /** Between two swipes, it only takes so long if a page is looked at again. */
        override fun wait(duration: Duration) {
            if (duration == 400.milliseconds) isAgain = true
        }
    }

    private val saved = Account(listOf(OwnedServant(5, 80, 80), OwnedServant(77, 60, 60)))

    /** The levels are only in the list, so nothing has to be on the page with the details. */
    private fun walk(
        account: Account,
        phone: Phone = Phone(),
        withCopies: Boolean = false,
        save: (Account) -> Unit = {},
    ) = AccountWalk(phone, AccountSamples.readers, account, ScanReport(3, say = {}), values = emptySet())
        .details(withCopies, save)

    private fun Account.levels() = servants.associate { it.number to it.level }
    private val answered = saved.copy(answers = mapOf(AccountPart.Servants to mapOf(5 to 77)))

    @Test
    fun `whom the user has recognized is opened like everybody else`() {
        val phone = Phone()
        val now = walk(answered, phone)

        assertEquals(2, phone.opened)
        assertEquals(listOf(5 to 90, 77 to 90), now.servants.map { it.number to it.level })
        assertEquals(emptyList(), now.unclear)
    }

    @Test
    fun `the details are closed again when the game did not take the tap`() {
        val phone = Phone(deafCloses = 2)
        val now = walk(answered, phone)

        assertEquals(2, phone.opened)
        assertEquals(listOf(5 to 90, 77 to 90), now.servants.map { it.number to it.level })
    }

    @Test
    fun `a scan can begin where somebody is open`() {
        val phone = Phone(startsInDetails = true)

        assertEquals(listOf(5 to 90, 77 to 90), walk(answered, phone).servants.map { it.number to it.level })
    }

    @Test
    fun `a card that is not certain comes with its picture`() {
        val now = walk(saved)
        val asked = now.unclear.single()

        assertEquals(listOf(5, false, 90, 90), asked.run { listOf(guess, isKnown, level, maxLevel) })
        assertNotNull(asked.look)
        assertEquals(listOf(5 to 90, 77 to 60), now.servants.map { it.number to it.level })
    }

    /** Three rows are on the first page, and the last ones of them on the second page as well. */
    @Test
    fun `the next page can show that it is not whom the user has recognized`() {
        val cards = List(16) { sure(2) } + Card(5, 90) { page, _ -> page > 0 } + List(7) { sure(2) } + sure(77, 60)
        val kept = mutableListOf<Account>()
        val now = walk(answered, Phone(cards)) { kept += it }

        assertEquals(mapOf(2 to 90, 5 to 90, 77 to 60), now.levels())
        assertEquals(emptyList(), now.unclear)
        // If the scan had stopped before
        assertEquals(setOf(60), kept.mapNotNull { it.levels()[77] }.toSet())
    }

    @Test
    fun `a card is looked at again before the answer of the user counts`() {
        val now = walk(answered, Phone(listOf(sure(2), Card(5, 90) { _, isAgain -> isAgain }, sure(77, 60))))

        assertEquals(mapOf(2 to 90, 5 to 90, 77 to 60), now.levels())
    }

    @Test
    fun `nobody gets the levels of another servant who looks the same`() {
        val account = answered.copy(servants = answered.servants + OwnedServant(3, 60, 60))
        val now = walk(account, Phone(listOf(sure(5), doubt(3), doubt(77, 60))))

        assertEquals(mapOf(5 to 90, 77 to 60, 3 to 60), now.levels())
        assertEquals(listOf(5 to false), now.unclear.map { it.guess to it.isKnown })
    }

    /** The user has seen one card like that, and here 77 has another one for certain. */
    @Test
    fun `an answer does not give a second card to a servant who is certain`() {
        val account = answered.copy(servants = answered.servants + OwnedServant(3, 60, 60))
        for (cards in listOf(listOf(sure(5), doubt(3), sure(77, 60)), listOf(sure(5), sure(77, 60), doubt(3, 50)))) {
            val now = walk(account, Phone(cards))

            assertEquals(mapOf(5 to 90, 77 to 60, 3 to 60), now.levels())
            assertEquals(1, now.servants.single { it.number == 77 }.cards)
            assertEquals(listOf(5 to false), now.unclear.map { it.guess to it.isKnown })
        }
    }

    /** The first page can't tell whose the card in the third row is, but the second page can. */
    @Test
    fun `the best card of a servant counts, even if it was not certain at first`() {
        fun cards(first: Card, level: Int, last: Card): List<Card> {
            val late = Card(77, level) { page, _ -> page > 0 }

            return List(14) { sure(2) } + sure(5) + first + late + List(7) { sure(2) } + last
        }
        val better = cards(sure(2), 90, last = sure(77, 60))
        val worse = cards(sure(77), 60, last = sure(2))
        for (cards in listOf(better, worse)) {
            assertEquals(mapOf(2 to 90, 5 to 90, 77 to 90), walk(answered, Phone(cards)).levels())
            val now = walk(answered, Phone(cards), withCopies = true).servants.single { it.number == 77 }

            assertEquals(listOf(90, 60), listOf(now.level) + now.others.map { it.level })
            assertEquals(2, now.cards)
        }
        // Levels never fall, so the best card is another one
        val strong = answered.copy(servants = listOf(2, 5, 77).map { OwnedServant(it, 90, 90) })
        assertEquals(90, walk(strong, Phone(listOf(sure(2), sure(5), doubt(77, 60)))).levels()[77])
    }

    /** The best card of 77 looks like 5 in its outfit, and the user has said so. Then 77 is summoned again. */
    @Test
    fun `a lower copy does not replace a servant while a card is not certain`() {
        val best = OwnedServant(77, 90, 90, 5, List(3) { 10 }, cards = 2, details = ServantDetails(1000))
        val account = answered.copy(servants = listOf(OwnedServant(5, 90, 90), best))
        for (level in listOf(60, 1)) {
            val cards = listOf(sure(5), sure(2), sure(3), doubt(77), sure(77, level))
            val kept = mutableListOf<Account>()
            val now = walk(account, Phone(cards, hasTotal = true)) { kept += it }

            assertEquals(setOf(best), (kept + now).map { all -> all.servants.single { it.number == 77 } }.toSet())
            assertEquals(listOf(5 to false), now.unclear.map { it.guess to it.isKnown })
        }
    }

    @Test
    fun `a level gets lower at the end of a whole scan without any doubt`() {
        val account = Account(listOf(OwnedServant(5, 90, 90), OwnedServant(2, 90, 90), OwnedServant(77, 90, 90)))
        val cards = listOf(sure(5), sure(2), sure(3), sure(77, 60))
        val kept = mutableListOf<Account>()

        assertEquals(60, walk(account, Phone(cards, hasTotal = true)) { kept += it }.levels()[77])
        // If the scan had stopped before, 77 would be opened again
        assertEquals(90, kept.last().levels()[77])
        assertEquals(listOf(5, 2, 3), kept.last().opened)
        // Nobody knows whether these are all cards
        assertEquals(90, walk(account, Phone(cards)).levels()[77])
    }

    private companion object {
        fun sure(number: Int, level: Int = 90) = Card(number, level) { _, _ -> true }
        fun doubt(number: Int, level: Int = 90) = Card(number, level) { _, _ -> false }

        val GRAY = intArrayOf(60, 60, 60)
        val ENTRY = Point(1200, 400)

        // Where a card has its portrait and its level, see OriginListReader
        const val FACE_X = 37.0
        const val FACE_Y = 51.4
        const val FACE_WIDTH = 110.4
        const val LEVEL_X = 165.0
        const val LEVEL_Y = 22.8
        const val LEVEL_PITCH = 13.95

        val pictures by lazy { AccountSamples.pictures("account") }
        val digits by lazy { AccountSamples.pictures("list_digits") }

        /** From what the app knows portraits by, because a real screen shows somebody's account */
        fun face(number: Int): Pixels = AccountSamples.faces.run {
            val face = numbers.indexOf(number)

            Pixels(columns, rows, ByteArray(columns * rows * 3) { value(face, it).toInt().toByte() })
        }

        /** Nearly as much of the one as of the other, so that nobody can tell */
        fun mixed(first: Pixels, second: Pixels) = Pixels(
            first.width,
            first.height,
            ByteArray(first.width * first.height * 3) { i ->
                val (x, y) = i / 3 % first.width to i / 3 / first.width
                (0.54 * first[x, y, i % 3] + 0.46 * second[x, y, i % 3]).roundToInt().toByte()
            },
        )
    }
}
