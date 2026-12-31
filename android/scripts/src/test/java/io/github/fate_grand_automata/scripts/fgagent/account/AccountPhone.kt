package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.time.Duration

/**
 * The menus from the Terminal to the lists of the account. The lists show [servants], in the order that was chosen in the sort
 * dialog, and are too short to scroll. A tap that is not on a button is an error.
 *
 * @param servants the newest first
 * @param isUp whether all lists begin with the lowest level at first
 * @param qp what the screen for skills shows, `null` = nothing
 * @param bag the items of My Room
 * @param isFiltered whether a filter hides all but the first card at first, and its button is orange
 * @param keepsFilter whether it stays on whatever is tapped
 * @param opens how many servants can be opened. After that, the screen shows nothing that is known
 */
internal class AccountPhone(
    private val servants: List<OwnedServant>,
    isUp: Boolean = false,
    private val qp: Int? = null,
    private val bag: ItemListPhone? = null,
    private val opens: Int = Int.MAX_VALUE,
    private var isFiltered: Boolean = false,
    private val keepsFilter: Boolean = false,
) : MenuScreen {
    enum class At {
        Terminal,
        Formation,
        Enhance,
        MyRoom,
        Skills,
        Appends,
        SkillList,
        AppendList,
        Origins,
        Details,
        Items,
        Lost,
    }

    /** How a list is sorted. @param isUp whether it begins with the lowest or the oldest */
    data class Order(val key: Point, val isUp: Boolean, val isSmart: Boolean)

    override val stage = MenuStage(Drawing.WIDTH)
    var at = At.Terminal
        private set
    private var hasBar = false

    /** What is chosen in the open sort dialog */
    private var dialog: Order? = null

    /** Whether the dialog of the filter is open, and whether all of it was reset there */
    private var hasFilters = false
    private var isReset = false
    val orders = LISTS.keys.associateWith { Order(BY_RARITY, isUp, isSmart = it != At.Origins) }.toMutableMap()

    /** The lists that were seen in an order of the scan, with the highest or newest first, e.g. "SkillList Level" */
    val seen = mutableListOf<String>()
    private var opened = 0

    /** The last few pictures, so that a screen that stands still is the same picture. All of them would not fit into the memory. */
    private val drawn = object : LinkedHashMap<Any, MenuPicture>() {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Any, MenuPicture>) = size > PICTURES_KEPT
    }

    override fun look(): MenuPicture {
        val order = orders[at]
        if (order != null && dialog == null && !order.isUp && order.key in NAMES) {
            val name = "$at ${NAMES[order.key]}"
            if (seen.lastOrNull() != name) seen += name
        }
        if (at == At.Items) return items()

        return drawn.getOrPut(listOf(at, hasBar, dialog, order, isFiltered, hasFilters)) {
            when {
                dialog != null -> sorting()
                hasFilters -> Drawing(GRAY).apply { mark(MenuMark.FilterDialog) }.toPicture()
                else -> draw()
            }
        }
    }

    private fun items(): MenuPicture {
        val list = bag!!.look()

        return drawn.getOrPut(list) {
            Drawing(GRAY).apply {
                paste(list.screen, 0, 0)
                mark(MenuMark.TitleItems)
            }.toPicture()
        }
    }

    private fun Drawing.mark(mark: MenuMark) = paste(PICTURES.getValue(mark.file), mark.at!!)
    private fun Drawing.entry(mark: MenuMark, y: Int) = paste(PICTURES.getValue(mark.file), 1150, y)

    private fun sorting() = Drawing(GRAY).apply {
        val (key, _, isSmart) = dialog!!
        mark(MenuMark.SortDialog)
        fill(key.x - 120..key.x + 120, key.y - 40..key.y + 40, 240)
        if (isSmart) fill(SMART.x - 42..SMART.x + 42, SMART.y - 30..SMART.y + 30, 20, 160, 250)
    }.toPicture()

    private fun draw() = LISTS[at]?.let { list(it, orders.getValue(at)) } ?: Drawing(GRAY).apply {
        when (at) {
            At.Terminal -> mark(MenuMark.TitleTerminal)

            At.Formation -> mark(MenuMark.TitleFormation)

            At.Enhance -> {
                mark(MenuMark.TitleEnhance)
                entry(MenuMark.EntrySkills, ENTRIES[0])
                entry(MenuMark.EntryAppends, ENTRIES[1])
            }

            At.MyRoom -> {
                mark(MenuMark.TitleMyRoom)
                entry(MenuMark.EntryItems, ENTRIES[0])
            }

            At.Skills, At.Appends -> {
                mark(if (at == At.Skills) MenuMark.TitleSkills else MenuMark.TitleAppends)
                val word = PICTURES.getValue(MenuWord.OwnedQp.file)
                paste(word, QP.x - word.width / 2, QP.y - word.height / 2)
                qp?.let { number(it, Point(QP.x + EnhancePlaces.QP_X, QP.y + EnhancePlaces.QP_Y), QP_SIZE) }
            }

            else -> Unit
        }
        if (hasBar) mark(MenuMark.CloseMenu)
    }.toPicture()

    private fun list(layout: ListLayout, order: Order): MenuPicture {
        val sorted = when (order.key) {
            AccountWalk.BY_LEVEL -> servants.sortedByDescending { it.level }
            BY_NP -> servants.sortedByDescending { it.np }
            else -> servants
        }
        val all = if (order.isUp) sorted.reversed() else sorted
        val cards = if (isFiltered && layout == ListLayout.Origins) all.take(1) else all

        return CardListPhone(layout, rows = 1, cards = cards.size, metal = { Metal.Gold }) { corner ->
            if (layout == ListLayout.Origins) {
                mark(MenuMark.TitleOrigins)
                // The open tab
                fill(33..62, 158..227, 40, 180, 220)
                val filter = AccountWalk.FILTER
                val y = filter.y - 40..filter.y + 40
                if (isFiltered) {
                    fill(filter.x - 70..filter.x + 70, y, 16, 120, 233)
                } else {
                    fill(filter.x - 70..filter.x + 70, y, 227, 100, 9)
                }
                if (order.key == AccountWalk.BY_LEVEL) mark(MenuMark.SortedByLevel)
                if (order.key == BY_NP) mark(MenuMark.SortedByNp)
            } else {
                mark(if (layout == ListLayout.Skills) MenuMark.TitleSkills else MenuMark.TitleAppends)
            }
            if (!order.isUp) {
                mark(
                    when {
                        order.key == AccountWalk.BY_DATE -> MenuMark.NewestFirst
                        layout == ListLayout.Origins -> MenuMark.HighestOriginFirst
                        else -> MenuMark.HighestFirst
                    },
                )
            }
            cards.forEachIndexed { i, servant -> card(servant, corner(i), layout, order.key == BY_NP) }
        }.look()
    }

    private fun Drawing.card(servant: OwnedServant, corner: Point, layout: ListLayout, isNp: Boolean) {
        val zoom = layout.zoom
        fun text(text: String, last: Double, y: Double, pitch: Double) {
            text.reversed().forEachIndexed { place, char ->
                val digit = DIGITS.getValue(mapOf('/' to "slash", '-' to "dash")[char] ?: "$char")
                paste(
                    digit,
                    (corner.x + (last - pitch * place - (digit.width - 1) / 2.0) * zoom).roundToInt(),
                    (corner.y + (y - (digit.height - 1) / 2.0) * zoom).roundToInt(),
                    zoom,
                    isStencil = true,
                )
            }
        }
        fun skills(levels: List<Int>) = levels.joinToString("/") { if (it == 0) "-" else "$it" }

        val face = face(servant.number)
        paste(
            face,
            corner.x + (37.0 * zoom).roundToInt(),
            corner.y + (51.4 * zoom).roundToInt(),
            110.4 * zoom / face.width,
        )
        text(if (isNp) "${servant.np}/5" else "${servant.level}/${servant.maxLevel}", 165.0, 22.8, 13.95)
        if (layout == ListLayout.Skills) text(skills(servant.skills), 166.4, 136.6, 14.2)
        if (layout == ListLayout.Appends) text(skills(servant.appends), 166.4, 136.6, 14.2)
    }

    override fun tap(x: Int, y: Int) {
        val tap = Point(x, y)
        fun isAt(point: Point) = abs(x - point.x) < 30 && abs(y - point.y) < 30
        val chosen = dialog
        when {
            chosen != null -> dialog = when {
                isAt(AccountWalk.SORT_OK) -> null.also { orders[at] = chosen }
                at != At.Origins && isAt(SMART) -> chosen.copy(isSmart = !chosen.isSmart)
                else -> chosen.copy(key = AccountWalk.ENHANCE_SORTING.keys.first(::isAt))
            }

            hasFilters && isAt(AccountWalk.FILTER_RESET) -> isReset = true

            hasFilters && isAt(AccountWalk.FILTER_OK) -> {
                hasFilters = false
                if (isReset && !keepsFilter) isFiltered = false
            }

            hasBar -> {
                hasBar = false
                at = ICONS.entries.first { (point, _) -> isAt(point) }.value
            }

            at in MENUS && isAt(MENU) -> hasBar = true

            at in BACK && isAt(CLOSE) -> at = BACK.getValue(at)

            at == At.Details && isAt(CLOSE_DETAILS) -> at = At.Origins

            at == At.Lost -> Unit

            at == At.Formation && isAt(ORIGINS) -> at = At.Origins

            at == At.Enhance && y in ENTRIES[0]..ENTRIES[0] + ENTRY_HEIGHT -> at = At.Skills

            at == At.Enhance && y in ENTRIES[1]..ENTRIES[1] + ENTRY_HEIGHT -> at = At.Appends

            at == At.MyRoom && y in ENTRIES[0]..ENTRIES[0] + ENTRY_HEIGHT -> at = At.Items

            at == At.Skills && isAt(CHOOSE_SERVANT) -> at = At.SkillList

            at == At.Appends && isAt(CHOOSE_SERVANT) -> at = At.AppendList

            at in LISTS && isAt(AccountWalk.SORT) -> dialog = orders.getValue(at)

            at == At.Origins && isAt(AccountWalk.FILTER) -> hasFilters = true

            at in LISTS && isAt(DIRECTION) -> orders.computeIfPresent(at) { _, order -> order.copy(isUp = !order.isUp) }

            at == At.Origins && isAt(SERVANT_TAB) -> Unit

            at == At.Origins && y in ListLayout.Origins.view -> at = if (opened++ < opens) At.Details else At.Lost

            else -> error("There is nothing at $tap of $at")
        }
    }

    override fun swipe(x: Int, fromY: Int, toY: Int) {
        if (at == At.Items) bag!!.swipe(x, fromY, toY) else check(at in LISTS || at == At.Details)
    }

    override fun wait(duration: Duration) = Unit

    companion object {
        private const val PICTURES_KEPT = 4

        /** None that the scan ever chooses */
        private val BY_RARITY = Point(798, 286)
        private val BY_NP = Point(1116, 286)
        private val NAMES = mapOf(AccountWalk.BY_LEVEL to "Level", BY_NP to "Np", AccountWalk.BY_DATE to "Date")
        private val SMART = AccountWalk.ENHANCE_SORTING.switches.first()

        private val MENU = Point(1845, 975)
        private val CLOSE = Point(137, 63)
        private val CLOSE_DETAILS = Point(57, 63)
        private val ORIGINS = Point(1430, 705)
        private val CHOOSE_SERVANT = Point(295, 600)
        private val DIRECTION = Point(1869, 200)
        private val SERVANT_TAB = Point(148, 193)
        private val ICONS = mapOf(
            Point(204, 890) to At.Terminal,
            Point(454, 890) to At.Formation,
            Point(708, 890) to At.Enhance,
            Point(1713, 895) to At.MyRoom,
        )
        private val MENUS = ICONS.values.toSet()
        private val LISTS = mapOf(
            At.SkillList to ListLayout.Skills,
            At.AppendList to ListLayout.Appends,
            At.Origins to ListLayout.Origins,
        )
        private val BACK = mapOf(
            At.Skills to At.Enhance,
            At.Appends to At.Enhance,
            At.SkillList to At.Skills,
            At.AppendList to At.Appends,
            At.Origins to At.Formation,
            At.Items to At.MyRoom,
        )
        private val ENTRIES = listOf(250, 550)
        private const val ENTRY_HEIGHT = 150

        /** The middle of the word, and how much smaller the digits beside it are than those of the items */
        private val QP = Point(1100, 960)
        private const val QP_SIZE = 1.23

        private val GRAY = intArrayOf(60, 60, 60)
        private val PICTURES by lazy { AccountSamples.pictures("account") }
        private val DIGITS by lazy { AccountSamples.pictures("list_digits") }

        /** From what the app knows portraits by, because a real screen shows somebody's account */
        private fun face(number: Int): Pixels = AccountSamples.faces.run {
            val face = numbers.indexOf(number)

            Pixels(columns, rows, ByteArray(columns * rows * 3) { value(face, it).toInt().toByte() })
        }
    }
}
