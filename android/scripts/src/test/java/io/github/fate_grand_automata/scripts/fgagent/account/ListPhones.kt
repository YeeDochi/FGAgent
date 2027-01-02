package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sign
import kotlin.random.Random
import kotlin.time.Duration

/** A picture to draw on, which is 1080 pixels high. All places are those of a screen of 1920x1080. */
class Drawing(private val background: IntArray, private val stage: MenuStage = MenuStage(WIDTH)) {
    private val width = stage.width
    private val data = ByteArray(width * HEIGHT * 3) { background[it % 3].toByte() }

    /** Where everything goes on a longer screen that is drawn now */
    private var shift = 0

    fun on(side: Side, draw: Drawing.() -> Unit) {
        val before = shift
        shift = stage.shift(side)
        draw()
        shift = before
    }

    fun paste(picture: Pixels, at: Point) = on(at.side) { paste(picture, at.x, at.y) }

    fun fill(xs: IntRange, ys: IntRange, vararg color: Int) {
        for (y in max(ys.first, 0)..min(ys.last, HEIGHT - 1)) {
            for (x in xs) {
                for (c in 0..2) {
                    data[(y * width + x + shift) * 3 + c] = color[if (color.size == 1) 0 else c].toByte()
                }
            }
        }
    }

    /** @param size how large it gets. @param isStencil its black parts are left out */
    fun paste(picture: Pixels, left: Int, top: Int, size: Double = 1.0, isStencil: Boolean = false) {
        for (y in 0 until (picture.height * size).roundToInt()) {
            for (x in 0 until (picture.width * size).roundToInt()) {
                if (top + y !in 0 until HEIGHT) continue
                for (c in 0..2) {
                    val value = picture.between(
                        (x + .5) / size - .5,
                        (y + .5) / size - .5,
                        if (picture.channels ==
                            1
                        ) {
                            0
                        } else {
                            c
                        },
                    )
                    if (!isStencil || value > 0) data[((top + y) * width + left + x + shift) * 3 + c] = value.toByte()
                }
            }
        }
    }

    private fun Pixels.between(x: Double, y: Double, c: Int): Int {
        val left = x.coerceIn(0.0, width - 1.0)
        val top = y.coerceIn(0.0, height - 1.0)
        val (x0, y0) = left.toInt() to top.toInt()
        val (x1, y1) = min(x0 + 1, width - 1) to min(y0 + 1, height - 1)
        val upper = this[x0, y0, c] * (1 - (left - x0)) + this[x1, y0, c] * (left - x0)
        val lower = this[x0, y1, c] * (1 - (left - x0)) + this[x1, y1, c] * (left - x0)

        return (upper * (1 - (top - y0)) + lower * (top - y0)).roundToInt()
    }

    /** @param last the middle of its last digit. @param scale what turns it into the size of the counts of items */
    fun number(value: Int, last: Point, scale: Double) = "$value".reversed().forEachIndexed { place, char ->
        val digit = DIGITS.getValue(char)
        val x = last.x - (20.25 * place + 11 * (place / 3)) / scale

        paste(
            digit,
            (x - digit.width / scale / 2).roundToInt(),
            (last.y - digit.height / scale / 2).roundToInt(),
            1 / scale,
            isStencil = true,
        )
    }

    fun toPicture() = MenuPicture(Pixels(width, HEIGHT, data))

    companion object {
        const val WIDTH = 1920
        const val HEIGHT = 1080
        private val DIGITS by lazy { ('0'..'9').associateWith { BattleSamples.asset("Kr/item_digits/$it.png") } }
    }
}

/** A phone that shows a list and scrolls like the game. Nothing else can be tapped there. */
abstract class ListPhone(width: Int = Drawing.WIDTH) : MenuScreen {
    override val stage = MenuStage(width)

    /** What the swipes did */
    val moves = mutableListOf<Int>()

    /** While nothing moves, the picture stays the same. Drawing takes most of the time of a test. */
    private var last: Pair<Double, MenuPicture>? = null

    override fun look(): MenuPicture {
        val place = place()

        return (last?.takeIf { it.first == place } ?: (place to draw(place))).also { last = it }.second
    }

    /** How far the list is scrolled right now */
    protected abstract fun place(): Double
    protected abstract fun draw(place: Double): MenuPicture

    override fun tap(x: Int, y: Int): Unit = error("There is nothing at $x, $y")
    override fun wait(duration: Duration) = Unit
}

/**
 * Cards that are told apart by their patterns.
 *
 * @param slide how much further than the finger the list goes
 * @param short how many pixels the scroll bar stays away from its end
 * @param handle length of the handle of the scroll bar
 * @param same rows that look like the one before
 * @param ignored which swipes do nothing
 * @param cards how many there are. The last row doesn't have to be full
 * @param isTaken whether a card is in the party, and has no metal
 * @param metal of a card, by its number. `null` = one that nobody knows
 * @param isDark whether a card can't be chosen, e.g. as its skills are at the highest level
 * @param width of the screen
 * @param off how far the cards are to the right of the middle on a longer screen. Each list of the game has its own way
 * @param worksBar whether a tap on the scroll bar does anything
 * @param extra what else is there. It gets the upper left corner of a card for its number, from the left end of the screen
 */
class CardListPhone(
    private val layout: ListLayout,
    private val rows: Int,
    scrolled: Int = 0,
    private val slide: Int = 0,
    private val short: Int = 0,
    private val hasBar: Boolean = true,
    private val handle: Int = 75,
    private val same: IntRange = IntRange.EMPTY,
    private val ignored: (Int) -> Boolean = { false },
    private val cards: Int = rows * layout.columns,
    private val isTaken: (Int) -> Boolean = { false },
    private val metal: (Int) -> Metal? = { METALS[it % layout.columns % METALS.size] },
    private val isDark: (Int) -> Boolean = { false },
    width: Int = Drawing.WIDTH,
    off: Int = 0,
    private val worksBar: Boolean = true,
    private val extra: Drawing.((Int) -> Point) -> Unit = {},
) : ListPhone(width) {
    var offset = scrolled.toDouble()
        private set

    /** On the scroll bar */
    var taps = 0
        private set

    /** Upper end of the first card at the top of the list */
    val first = layout.view.first + if (layout == ListLayout.Origins) 24 else 3
    private val longest = max(0.0, first + rows * PITCH * layout.zoom - layout.view.last + 10)
    private var isMoving = false
    private val barSide = when (layout) {
        ListLayout.Origins, ListLayout.PartyServants, ListLayout.PartyCraftEssences -> Side.Right
        else -> Side.Middle
    }
    private val left = layout.left + stage.shift(Side.Middle) + off

    /** Darker than all metals */
    private val patterns = Random(1).let { random ->
        val new = List(rows) { List(layout.columns) { List(PARTS * PARTS) { random.nextInt(80) } } }

        new.indices.map { row -> new[if (row in same) same.first - 1 else row] }
    }

    /** The upper left corner of a card on the screen */
    fun corner(card: Int, place: Double = offset) = Point(
        (left + PITCH_X * layout.zoom * (card % layout.columns)).roundToInt(),
        (first - place + PITCH * layout.zoom * (card / layout.columns)).roundToInt(),
    )

    /** It still goes on when it is first looked at. */
    override fun place() = (offset + if (isMoving) 7 else 0).also { isMoving = false }

    override fun draw(place: Double): MenuPicture {
        val zoom = layout.zoom
        val drawing = Drawing(BLUE, stage)
        for (row in 0 until rows) {
            val y = ((first - place) / zoom + PITCH * row).roundToInt()
            for (column in 0 until min(layout.columns, cards - row * layout.columns)) {
                val x = left / zoom + PITCH_X * column
                val card = row * layout.columns + column
                val light = if (isDark(card)) 0.41 else 1.0
                fun area(xs: IntRange, ys: IntRange, vararg color: Int) = drawing.fill(
                    ((x + xs.first) * zoom).roundToInt()..((x + xs.last) * zoom).roundToInt(),
                    ((y + ys.first) * zoom).roundToInt()..((y + ys.last) * zoom).roundToInt(),
                    *IntArray(color.size) { (color[it] * light).roundToInt() },
                )
                area(0..184, 0..200, 60)
                patterns[row][column].forEachIndexed { i, color ->
                    val (left, upper) = 4 + 35 * (i % PARTS) to 30 + 28 * (i / PARTS)
                    area(left..left + 35, upper..upper + 28, color)
                }
                if (isTaken(card)) continue
                val metal = metal(card)
                val color = metal?.color ?: PURPLE
                area(0..180, 181..198, *(FRAMES[metal] ?: color))
                area(4..176, 181..198, *color)
            }
        }
        drawing.fill(0 until stage.width, 0 until layout.view.first, *BLUE)
        drawing.fill(0 until stage.width, layout.view.last until Drawing.HEIGHT, *BLUE)
        drawing.extra { corner(it, place) }
        val bar = (layout.barX.first + stage.shift(barSide)).let { it..it + layout.barX.count() - 1 }
        drawing.fill(bar.first - 6..bar.last + 6, layout.view, 30)
        if (!hasBar) return drawing.toPicture()
        val way = layout.barY.last - short - layout.barY.first - handle
        val top = layout.barY.first + if (longest > 0) (way * (place / longest).coerceAtMost(1.0)).roundToInt() else 0
        drawing.fill(
            bar.first - 3..bar.last + 3,
            top..if (longest > 0) top + handle else layout.barY.last,
            230,
        )

        return drawing.toPicture()
    }

    /** The middle of the handle goes where the scroll bar is tapped. */
    override fun tap(x: Int, y: Int) {
        if (!hasBar || abs(x - layout.barMiddle(stage)) > 12 || y !in layout.barY) return super.tap(x, y)
        taps++
        if (!worksBar) return
        val way = layout.barY.last - short - layout.barY.first - handle
        offset = (longest * (y - layout.barY.first - handle / 2) / way).coerceIn(0.0, longest)
        isMoving = true
    }

    override fun swipe(x: Int, fromY: Int, toY: Int) {
        check(
            abs(x - layout.swipeX - left + layout.left) <= 2 && min(fromY, toY) > layout.view.first &&
                max(fromY, toY) < Drawing.HEIGHT,
        )
        val by = fromY - toY
        val isIgnored = ignored(moves.size)
        moves += if (isIgnored) 0 else by
        if (isIgnored) return
        offset = (offset + by + by.sign * slide).coerceIn(0.0, longest)
        isMoving = true
    }

    companion object {
        const val PITCH = 223.6
        private const val PITCH_X = 209.6
        private const val PARTS = 5
        private val BLUE = intArrayOf(120, 90, 40)

        private val PURPLE = intArrayOf(140, 40, 120)
        private val METALS = Metal.entries.filter { it.isFlat }

        /** What is around the strip. That of a golden card is like the strip. */
        private val FRAMES = mapOf<Metal?, IntArray>(
            Metal.Silver to intArrayOf(146, 146, 146),
            Metal.Bronze to intArrayOf(49, 79, 95),
        )
    }
}

/**
 * The items of My Room. Like the game, it takes no swipe that doesn't begin on a card.
 *
 * @param rows how far each swipe gets, and afterwards as far as it should
 */
class ItemListPhone(
    private val bag: List<Pair<String, Int>>,
    vararg rows: Double,
    private var offset: Int = 0,
    private val hasBar: Boolean = true,
    private val short: Int = 0,
    private val worksBar: Boolean = true,
) : ListPhone() {
    private val waiting = rows.toMutableList()
    private val longest = max(0, PITCH * ((bag.size + 1) / 2) - 900)
    private val handle = (849.0 * 900 / (900 + longest)).roundToInt()
    var dragged = 0
        private set

    override fun place() = offset.toDouble()

    override fun draw(place: Double): MenuPicture {
        val drawing = Drawing(intArrayOf(150, 110, 60))
        bag.forEachIndexed { i, (key, count) ->
            val x = if (i % 2 == 0) 278 else 943
            val y = 178 + PITCH * (i / 2) - offset
            if (y !in 0 until Drawing.HEIGHT) return@forEachIndexed
            val picture = item(key)
            drawing.paste(
                picture,
                x + 86 - (picture.width * 0.93).toInt(),
                y + 88 - (picture.height * 0.93).toInt(),
                1.86,
            )
            drawing.paste(LABEL, x + 208, y + 84)
            count.toString().reversed().forEachIndexed { place, char ->
                val digit = DIGITS.getValue(char)
                val middle = (x + 551 - 20.25 * place - 11 * (place / 3)).roundToInt()
                drawing.paste(digit, middle - digit.width / 2, y + 137 - digit.height / 2, isStencil = true)
            }
        }
        drawing.fill(0 until Drawing.WIDTH, 0..139, 200)
        if (hasBar) {
            drawing.fill(1866..1889, 176..1025, 40)
            val top = 176 + if (longest > 0) ((849 - short - handle) * offset / longest.toDouble()).roundToInt() else 0
            drawing.fill(1866..1889, top..top + handle, 230)
        }

        return drawing.toPicture()
    }

    override fun swipe(x: Int, fromY: Int, toY: Int) {
        val by = if (x > 1860) {
            dragged++
            if (worksBar) ((toY - fromY) * longest / (849.0 - handle)).roundToInt() else 0
        } else if (!isOnCard(x, fromY)) {
            0
        } else {
            ((waiting.removeFirstOrNull() ?: 2.0) * PITCH).roundToInt() * (fromY - toY).sign
        }
        moves += by
        offset = (offset + by).coerceIn(0, longest)
    }

    private fun isOnCard(x: Int, y: Int) = bag.indices.any {
        val left = if (it % 2 == 0) 278 else 943
        val top = 178 + PITCH * (it / 2) - offset
        x in left..left + 640 && y in top..top + 188
    }

    companion object {
        private const val PITCH = 216
        val LABEL = BattleSamples.asset("Kr/account/item_label.png")
        val DIGITS = ('0'..'9').associateWith { BattleSamples.asset("Kr/item_digits/$it.png") }
        private val pictures = mutableMapOf<String, Pixels>()

        fun item(key: String) = pictures.getOrPut(key) {
            BattleSamples.load(File("../app/src/main/assets/Kr/items/$key.png"))
        }
    }
}

/** The dialog for the order of a list. A tap that is not on a button is an error. */
internal class SortDialog(private val stage: MenuStage, private val places: ListWalk.SortPlaces) {
    /** What is chosen in it. `null` while it is closed */
    var chosen: ListWalk.Sorting? = null
        private set
    private val drawn = mutableMapOf<ListWalk.Sorting, MenuPicture>()

    fun open(order: ListWalk.Sorting) {
        chosen = order
    }

    fun look() = drawn.getOrPut(chosen!!) {
        val (key, switches) = chosen!!
        Drawing(intArrayOf(90, 90, 90), stage).apply {
            paste(AccountSamples.pictures("account").getValue(MenuMark.SortDialog.file), MenuMark.SortDialog.at!!)
            val x = stage.x(key)
            fill(x - 120..x + 120, key.y - 40..key.y + 40, 240)
            for (switch in switches) {
                val middle = stage.x(switch)
                fill(middle - 42..middle + 42, switch.y - 30..switch.y + 30, 20, 160, 250)
            }
        }.toPicture()
    }

    /** @return the order of the list if the dialog was closed with that */
    fun tap(x: Int, y: Int): ListWalk.Sorting? {
        fun isAt(point: Point) = abs(x - stage.x(point)) < 30 && abs(y - point.y) < 30
        val now = chosen!!
        if (isAt(ListWalk.SORT_OK)) {
            chosen = null
            return now
        }
        val switch = places.switches.find(::isAt)
        chosen = if (switch == null) {
            now.copy(key = places.keys.first(::isAt))
        } else {
            now.copy(switches = if (switch in now.switches) now.switches - switch else now.switches + switch)
        }

        return null
    }
}

/** A [phone] whose list also has the dialog for its order. What the list shows doesn't depend on that. */
internal class Sortable(
    private val phone: MenuScreen,
    var order: ListWalk.Sorting = ListWalk.Sorting(ListWalk.BY_LEVEL, setOf(ListWalk.ENHANCE_SORTING.switches.first())),
    private val isList: () -> Boolean,
) : MenuScreen by phone {
    private val dialog = SortDialog(phone.stage, ListWalk.ENHANCE_SORTING)

    override fun look() = if (dialog.chosen != null) dialog.look() else phone.look()

    override fun tap(x: Int, y: Int) {
        val button = ListWalk.SORT
        when {
            dialog.chosen != null -> dialog.tap(x, y)?.let { order = it }
            isList() && abs(x - stage.x(button)) < 30 && abs(y - button.y) < 30 -> dialog.open(order)
            else -> phone.tap(x, y)
        }
    }
}
