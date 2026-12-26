package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.lib_automata.Pixels
import java.io.File
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sign
import kotlin.random.Random
import kotlin.time.Duration

/** A picture of 1920x1080 to draw on */
class Drawing(private val background: IntArray) {
    private val data = ByteArray(WIDTH * HEIGHT * 3) { background[it % 3].toByte() }

    fun fill(xs: IntRange, ys: IntRange, vararg color: Int) {
        for (y in max(ys.first, 0)..min(ys.last, HEIGHT - 1)) {
            for (x in xs) {
                for (c in 0..2) {
                    data[(y * WIDTH + x) * 3 + c] = color[if (color.size == 1) 0 else c].toByte()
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
                    if (!isStencil || value > 0) data[((top + y) * WIDTH + left + x) * 3 + c] = value.toByte()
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

    fun toPicture() = MenuPicture(Pixels(WIDTH, HEIGHT, data))

    companion object {
        const val WIDTH = 1920
        const val HEIGHT = 1080
        private val DIGITS by lazy { ('0'..'9').associateWith { BattleSamples.asset("Kr/item_digits/$it.png") } }
    }
}

/** A phone that shows a list and scrolls like the game. Nothing else can be tapped there. */
abstract class ListPhone : MenuScreen {
    override val stage = MenuStage(Drawing.WIDTH)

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

    override fun tap(x: Int, y: Int) = error("There is nothing at $x, $y")
    override fun wait(duration: Duration) = Unit
}

/**
 * Cards that are told apart by their patterns.
 *
 * @param slide how much further than the finger the list goes
 * @param short how many pixels the scroll bar stays away from its end
 * @param same rows that look like the one before
 * @param ignored which swipes do nothing
 * @param cards how many there are. The last row doesn't have to be full
 * @param isTaken whether a card is in the party, and has no metal
 * @param extra what else is there. It gets the upper left corner of a card for its number
 */
class CardListPhone(
    private val layout: ListLayout,
    private val rows: Int,
    scrolled: Int = 0,
    private val slide: Int = 0,
    private val short: Int = 0,
    private val hasBar: Boolean = true,
    private val same: IntRange = IntRange.EMPTY,
    private val ignored: (Int) -> Boolean = { false },
    private val cards: Int = rows * layout.columns,
    private val isTaken: (Int) -> Boolean = { false },
    private val extra: Drawing.((Int) -> Point) -> Unit = {},
) : ListPhone() {
    var offset = scrolled.toDouble()
        private set

    /** Upper end of the first card at the top of the list */
    val first = layout.view.first + if (layout == ListLayout.Origins) 24 else 3
    private val longest = max(0.0, first + rows * PITCH * layout.zoom - layout.view.last + 10)
    private var isMoving = false

    /** Darker than all metals */
    private val patterns = Random(1).let { random ->
        val new = List(rows) { List(layout.columns) { List(PARTS * PARTS) { random.nextInt(80) } } }

        new.indices.map { row -> new[if (row in same) same.first - 1 else row] }
    }

    /** The upper left corner of a card on the screen */
    fun corner(card: Int, place: Double = offset) = Point(
        (layout.left + PITCH_X * layout.zoom * (card % layout.columns)).roundToInt(),
        (first - place + PITCH * layout.zoom * (card / layout.columns)).roundToInt(),
    )

    /** It still goes on when it is first looked at. */
    override fun place() = (offset + if (isMoving) 7 else 0).also { isMoving = false }

    override fun draw(place: Double): MenuPicture {
        val zoom = layout.zoom
        val drawing = Drawing(BLUE)
        for (row in 0 until rows) {
            val y = ((first - place) / zoom + PITCH * row).roundToInt()
            for (column in 0 until min(layout.columns, cards - row * layout.columns)) {
                val x = Drawing.WIDTH / 2 / zoom + (layout.left - Drawing.WIDTH / 2) / zoom + PITCH_X * column
                fun area(xs: IntRange, ys: IntRange, vararg color: Int) = drawing.fill(
                    ((x + xs.first) * zoom).roundToInt()..((x + xs.last) * zoom).roundToInt(),
                    ((y + ys.first) * zoom).roundToInt()..((y + ys.last) * zoom).roundToInt(),
                    *color,
                )
                area(0..184, 0..200, 60)
                patterns[row][column].forEachIndexed { i, color ->
                    val (left, upper) = 4 + 35 * (i % PARTS) to 30 + 28 * (i / PARTS)
                    area(left..left + 35, upper..upper + 28, color)
                }
                if (!isTaken(row * layout.columns + column)) area(4..180, 181..198, *Metal.Gold.color)
            }
        }
        drawing.fill(0 until Drawing.WIDTH, 0 until layout.view.first, *BLUE)
        drawing.fill(0 until Drawing.WIDTH, layout.view.last until Drawing.HEIGHT, *BLUE)
        drawing.extra { corner(it, place) }
        drawing.fill(layout.barX.first - 6..layout.barX.last + 6, layout.view, 30)
        if (!hasBar) return drawing.toPicture()
        val way = layout.barY.last - short - layout.barY.first - BAR
        val top = layout.barY.first + if (longest > 0) (way * (place / longest).coerceAtMost(1.0)).roundToInt() else 0
        drawing.fill(
            layout.barX.first - 3..layout.barX.last + 3,
            top..if (longest >
                0
            ) {
                top + BAR
            } else {
                layout.barY.last
            },
            230,
        )

        return drawing.toPicture()
    }

    override fun swipe(x: Int, fromY: Int, toY: Int) {
        check(x == layout.swipeX && min(fromY, toY) > layout.view.first && max(fromY, toY) < Drawing.HEIGHT)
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
        private const val BAR = 75
        private const val PARTS = 5
        private val BLUE = intArrayOf(120, 90, 40)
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
