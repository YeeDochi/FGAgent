package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.CancelChanges
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleEquipment
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark.TitleFormation
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.fate_grand_automata.scripts.safety.ForbiddenTapException
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.time.Duration.Companion.seconds

/**
 * Looks at the Mystic Codes on the screen of the Master Equipment, and changes the one of a party. That screen shows one of them,
 * and has a strip with small pictures of all below, where a tap brings another one. The one that is there when the screen is closed
 * is worn: there is no button for it.
 *
 * @param button the middle of the button of the party screen that opens it. `null` if it isn't there
 */
class EquipmentWalk(
    private val map: MapScreen,
    menus: MenuFinder,
    private val book: MysticCodeBook,
    private val button: (MenuPicture) -> Point?,
) : MenuWalk(map, menus) {
    /**
     * @param key `null` if nobody knows it, e.g. as it is new
     * @param place the middle of its small picture in the strip, counted from the left end of the screen. `null` if that isn't seen
     */
    private class Code(val key: String?, private val look: GrayImage, val place: Int?) {
        fun isSame(other: Code) = isSame(look, other.look)
    }

    /** The party screen before a battle has no title that is known. */
    override fun isKnown(picture: MenuPicture) = super.isKnown(picture) || button(picture) != null

    /** Opens the party screen from any screen that is known here, and changes nothing. @return the keys, also of unknown ones */
    fun owned(): List<String> {
        toMenu(TitleFormation, FORMATION)
        tap(PARTY)

        return visit { false }
    }

    /**
     * Changes that of the party on the party screen that is open. If there is no such one, the one of before stays.
     *
     * @return all that were seen on the way. Without [key], that is all there are
     */
    fun wear(key: String) = visit { it.key == key }

    private fun visit(isWanted: (Code) -> Boolean): List<String> {
        open()
        val codes = try {
            tour(isWanted).also { codes ->
                // Every party has its own, and this one may be in use
                if (codes.none(isWanted) && !codes[0].isSame(current()) &&
                    tour(codes[0]::isSame).none(codes[0]::isSame)
                ) {
                    throw ScreenLostException("The Mystic Code of before does not come back")
                }
            }
        } catch (e: Exception) {
            if (e !is ForbiddenTapException) close()
            throw e
        }
        close()

        return codes.mapNotNull { it.key }.distinct()
    }

    /** The party screen shows its button a moment before it takes a tap. */
    private fun open() {
        repeat(OPEN_TRIES) {
            follow({
                tapFound(
                    steady { picture -> button(picture) }
                        ?: throw ScreenLostException("The button for the Master Equipment is not on the screen"),
                )
            }) { appears(listOf(TitleEquipment), LOOKS / 2) }?.let { return }
        }

        throw ScreenLostException("The Master Equipment did not open")
    }

    private fun close() {
        follow({
            waitFor(TitleEquipment)
            tap(CLOSE)
        }) {
            look { picture ->
                picture.takeIf {
                    !it.shows(TitleEquipment) &&
                        (button(it) != null || it.shows(CancelChanges))
                }
            }
        } ?: throw ScreenLostException("The party screen did not come back from the Master Equipment")
    }

    /**
     * From the one that is there to the right until there are no more, and then to the left.
     *
     * @return all that were there, the one from before first. It ends with the first one that [isWanted], which is then on the screen
     */
    private fun tour(isWanted: (Code) -> Boolean): List<Code> {
        val codes = mutableListOf(current())
        if (isWanted(codes[0])) return codes
        for (way in listOf(RIGHT, LEFT)) {
            var here = current()
            // The way back goes over those that are known already
            for (count in 1..MAX_CODES) {
                val next = next(here, way) ?: break
                if (isWanted(next)) return codes.apply { if (none(next::isSame)) add(next) }
                if (codes.none(next::isSame)) {
                    codes += next
                } else if (way == RIGHT) {
                    // It goes round
                    if (next.isSame(codes[0])) return codes
                    break
                }
                here = next
            }
        }

        return codes
    }

    /** `null` if there is nothing more this way. The game ignores a touch now and then, so it tries again. */
    private fun next(from: Code, way: Int): Code? {
        var place = from.place
        for (count in 1..TRIES) {
            val beside = place?.plus(way * PITCH)
            when {
                // Only the last resort: this did not bring the next one on the phone of a player
                beside == null || count == TRIES -> drag(FROM, -way * SWIPE)

                beside - screen.stage.shift(Side.Middle) in STRIP -> screen.tap(beside, STRIP_Y + lower)

                else -> drag(Point(STRIP_X, STRIP_Y + lower), -way * SCROLL)
            }
            screen.wait(1.seconds)
            val now = current()
            if (!now.isSame(from)) return now
            place = now.place
        }

        return null
    }

    private fun drag(middle: Point, by: Int) {
        val x = screen.stage.x(middle)
        map.drag(x - by / 2, middle.y, x + by / 2, middle.y)
    }

    /** Once it stands still */
    private fun current(): Code {
        waitFor(TitleEquipment)
        var before: Code? = null
        repeat(LOOKS) {
            val picture = shot()
            val now = if (picture.shows(TitleEquipment)) {
                icon(picture).let { Code(book.which(it), it, place(picture)) }
            } else {
                null
            }
            if (now != null && before?.let { it.isSame(now) && isStill(it.place, now.place) } == true) return now
            before = now
            screen.wait(LOOK_WAIT)
        }

        throw ScreenLostException("The Master Equipment does not stand still")
    }

    /** As large as on the party screen at 720p */
    private fun icon(picture: MenuPicture): GrayImage {
        val area = picture.crop(screen.stage.x(ICON), ICON.y, ICON_SIZE, ICON_SIZE)
        val size = (ICON_SIZE * MysticCodeBook.SIZE / ICON_WIDTH).roundToInt()

        return area.resizeArea(size, size)
    }

    /** The strip may still move. The frame in it glows, so it may be missed once. */
    private fun isStill(before: Int?, now: Int?) = before == null || now == null || abs(before - now) <= STILL

    /** How much further down the strip is than on a long screen */
    private val lower get() = if (screen.stage.isWide) 0 else LOWER

    /** Where the one that is worn has its frame in the strip */
    private fun place(picture: MenuPicture): Int? {
        val shift = screen.stage.shift(Side.Middle)
        fun MenuPicture.glow(xs: IntRange, ys: IntRange) =
            color(xs.first + shift..xs.last + shift, ys.first + lower..ys.last + lower).let { (_, green, red) ->
                green -
                    red
            }

        return STRIP.map { x ->
            val left = picture.glow(x - 54..x - 52, FRAME_SIDES)
            // Most places have not even that one
            x to if (left < MIN_GLOW) {
                0.0
            } else {
                minOf(
                    left,
                    picture.glow(x + 51..x + 53, FRAME_SIDES),
                    picture.glow(x - 45..x + 44, FRAME_TOP),
                )
            }
        }.maxBy { it.second }.takeIf { it.second >= MIN_GLOW }?.let { it.first + shift }
    }

    private companion object {
        /** Entry of the Formation menu */
        val PARTY = Point(1430, 260, Side.Right)

        // The icon is 225 wide, and this is a little more
        val ICON = Point(870, 217)
        const val ICON_SIZE = 273
        const val ICON_WIDTH = 225.0

        /** Between the text and the skills, where nothing can be tapped */
        val FROM = Point(1323, 450)
        const val SWIPE = 474
        const val TRIES = 4
        const val OPEN_TRIES = 3
        const val RIGHT = 1
        const val LEFT = -1

        // The strip goes from 832 to 1815, and the worn one is in its middle at first. These are the places where a frame is whole
        val STRIP = 887..1760
        const val STRIP_X = 1323
        const val STRIP_Y = 948
        const val LOWER = 28
        const val PITCH = 120
        const val SCROLL = 3 * PITCH
        const val STILL = 4

        // The light blue frame is 110 wide. It is 96 more green than red, and anything else in the strip 29 at most
        val FRAME_SIDES = 905..995
        val FRAME_TOP = 895..898
        const val MIN_GLOW = 60.0

        /** There are 27 now. */
        const val MAX_CODES = 60

        // The two most alike have 0.77
        const val MIN_SAME = 0.93
        const val EDGE = 3

        /** The word on the upper right corner, which only the one has that is worn */
        const val BADGE = 12

        fun isSame(a: GrayImage, b: GrayImage) =
            MatchTemplate(a.part(EDGE, BADGE, a.width - 2 * EDGE, a.height - BADGE - EDGE)).findIn(b)!!.score >=
                MIN_SAME
    }
}
