package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.CubicSample
import io.github.fate_grand_automata.scripts.hud.Glyphs
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.median
import io.github.lib_automata.Pixels
import kotlin.time.Duration
import kotlin.time.Duration.Companion.milliseconds

/**
 * What a summon is paid with.
 *
 * @param counter the last digit of how much there is, at the top of every summon screen
 * @param price the last digit under the button, from what stands in front of it: the icon of the Friend Points, or a word. Of Friend
 * Points only the 0 of the free summon is found there
 * @param cost of ten with Friend Points, or of eleven with Saint Quartz
 * @param dialogSize how much smaller the digits in the dialog are than in the list of items. That for quartz has more to say
 */
enum class SummonKind(
    internal val counter: Point,
    internal val price: Point,
    val cost: Int,
    internal val dialogSize: Double,
) {
    FriendPoints(Point(1417, 67), Point(270, 3), 2000, 0.78),
    SaintQuartz(Point(746, 67), Point(159, 0), 30, 0.99),
}

/**
 * Reads the screens for summons.
 *
 * @param menus for the word in front of the price
 * @param cardDigits "0" to "9" as they are written on the cards of servants who are picked up
 * @param friendPoints the picture of FGA next to the price in Friend Points
 */
class SummonReader(
    private val items: ItemListReader,
    private val menus: MenuFinder,
    cardDigits: Map<String, Pixels>,
    friendPoints: Pixels,
) {
    enum class Screen { Banner, Result, Dialog }

    private val digits = Glyphs(List(10) { GrayImage.of(cardDigits.getValue(it.toString())) })
    private val icon = FgaPicture(friendPoints, MIN_ICON)

    /** How much there is. `null` if it isn't certain */
    fun counter(picture: MenuPicture, kind: SummonKind) =
        number(picture, picture.stage.x(kind.counter), kind.counter.y, COUNTER_SIZE)

    /** It stands a little higher on a longer screen, like all that belongs to the buttons. */
    fun price(picture: MenuPicture, kind: SummonKind): Int? {
        val (x, y) = when (kind) {
            SummonKind.FriendPoints -> icon.findIn(picture, PRICE_X, PRICE_Y)

            SummonKind.SaintQuartz -> {
                val middle = picture.stage.width / 2
                menus.find(picture, MenuWord.SummonPrice, PRICE_Y, middle + ELEVEN_X.first..middle + ELEVEN_X.last)
            }
        } ?: return null

        return number(picture, x + kind.price.x, y + kind.price.y, PRICE_SIZE)
    }

    /** Whether the banner for Friend Points has a button for a hundred at once. What that costs is in the dialog. */
    fun offersHundred(picture: MenuPicture) = icon.isIn(picture, HUNDRED_X, PRICE_Y)

    private fun number(picture: MenuPicture, x: Int, y: Int, size: Double) = OFFS.firstNotNullOfOrNull {
        items.count(picture, x + it / size, y, size)
    }

    /**
     * Banner and result only for a summon that takes this currency, whose icon at the top is lit then. The dialog looks the
     * same for all of them.
     */
    fun screen(picture: MenuPicture, kind: SummonKind): Screen? = when (kind) {
        SummonKind.FriendPoints -> when {
            picture.share(FP_ICON_X, FP_ICON_Y) { h, s, v -> h in 28..50 && s > 120 && v > 150 } >= MIN_FP_LIT ->
                if (icon.isIn(picture, PRICE_X, PRICE_Y)) Screen.Banner else Screen.Result

            picture.isWhite(OK_FACES, 40) -> Screen.Dialog

            else -> null
        }

        SummonKind.SaintQuartz -> when {
            picture.share(QUARTZ_X, QUARTZ_Y) { _, s, v -> v > 150 && s > 60 } < MIN_QUARTZ_LIT -> null
            price(picture, kind) == kind.cost -> Screen.Banner
            else -> Screen.Result
        }
    }

    /** Whether lines of the dialog for [kind] end with these numbers, one after the other from the top */
    fun says(picture: MenuPicture, kind: SummonKind, vararg numbers: Int): Boolean {
        val left = TEXT_X.first + picture.stage.shift(Side.Middle)
        val text = picture.crop(left, TEXT_Y.first, TEXT_X.count(), TEXT_Y.count())
        val ends = (0 until text.height).map { y -> (text.width - 1 downTo 0).firstOrNull { text[it, y] > MIN_INK } }
        val wanted = numbers.toMutableList()
        var top = 0
        for (row in 0..ends.size) {
            if (ends.getOrNull(row) != null) continue
            if (wanted.isNotEmpty() && row - top >= MIN_LINE) {
                val end = left + ends.subList(top, row).maxOf { it!! }
                val middle = TEXT_Y.first + (top + row - 1) / 2.0
                val isThere = (0 until MAX_UNIT step 3).any { back ->
                    LINE_OFFS.any { items.count(picture, end - back, middle + it, kind.dialogSize) == wanted[0] }
                }
                if (isThere) wanted.removeAt(0)
            }
            top = row + 1
        }

        return wanted.isEmpty()
    }

    // -- who is picked up -------------------------------------------------------------------------

    /** Whether the page about the servants who are picked up is open */
    fun isPageOpen(picture: MenuPicture) = picture.isWhite(CLOSE_FACES, 20)

    /** The collection numbers on that page. `null` if they aren't certain */
    fun pickup(picture: MenuPicture): List<Int>? {
        val middle = MenuStage.WIDTH / 2 + picture.stage.shift(Side.Middle)
        // The row is in the middle
        for (count in MAX_CARDS downTo 1) {
            val found = List(count) { cardNumber(picture, middle + (it - (count - 1) / 2.0) * CARD_PITCH) }
            if (found.first() != 0 &&
                found.last() != 0
            ) {
                return found.filterNotNull().takeIf { it.size == count && 0 !in it }
            }
        }

        return null
    }

    /** Of the card in this place. 0 if there is none, `null` if it isn't certain */
    private fun cardNumber(picture: MenuPicture, middle: Double): Int? {
        var text = ""
        for (place in 0 until MAX_DIGITS) {
            val scale = picture.scale
            val look = CubicSample(
                (middle + DIGIT_X - place * DIGIT_PITCH - (LOOK_WIDTH - 1) / 2 + .5) * scale - .5,
                (DIGIT_Y - (LOOK_HEIGHT - 1) / 2 + .5) * scale - .5,
                scale,
                LOOK_WIDTH,
                LOOK_HEIGHT,
            ).of(picture.gray)
            val scores = listOf(-2, 2)
                .map { digits.match(look, LOOK_WIDTH / 2 + it.toDouble(), LOOK_HEIGHT / 2.0 - .5) }
                .let { (a, b) -> a.zip(b) { one, other -> maxOf(one.score, other.score) } }
            val (first, second) = scores.withIndex().sortedByDescending { it.value }

            if (first.value < DIGIT_ABSENT) break
            if (first.value < DIGIT_PRESENT || first.value - second.value < DIGIT_LEAD) return null
            text = first.index.toString() + text
        }

        return text.ifEmpty { "0" }.toInt()
    }

    /** The colours of a part that goes with the middle of the screen */
    private fun MenuPicture.colors(xs: IntRange, ys: IntRange) =
        stage.shift(Side.Middle).let { hsv(xs.first + it..xs.last + it, ys) }

    private fun MenuPicture.share(xs: IntRange, ys: IntRange, isLit: (Int, Int, Int) -> Boolean) = colors(xs, ys)
        .let { all -> all.count { (h, s, v) -> isLit(h, s, v) } / all.size.toDouble() }

    /** @param faces parts of a button beside its text */
    private fun MenuPicture.isWhite(faces: List<IntRange>, maxColor: Int): Boolean = faces.all { xs ->
        val all = colors(xs, if (faces === OK_FACES) OK_Y else CLOSE_Y)
        all.map { it.second }.median() < maxColor && all.map { it.third }.median() > 190
    }

    private companion object {
        // How much smaller the digits are than in the list of items
        const val COUNTER_SIZE = 1.33
        const val PRICE_SIZE = 0.98

        /** Where a digit may be off by a pixel */
        val OFFS = listOf(0, -1, 1)

        val FP_ICON_X = 1148..1207
        val FP_ICON_Y = 34..93
        const val MIN_FP_LIT = 0.15
        val PRICE_X = 731..911

        /** The icons in front of the prices of one, ten and a hundred were found at 460, 820 and 1180. */
        val HUNDRED_X = 1091..1271
        val PRICE_Y = 841..978
        const val MIN_ICON = 0.70

        /** Under the button for eleven, from the middle of the screen. The other prices in quartz are to the left of it. */
        val ELEVEN_X = 200..440

        /** Bright on banners that take quartz: 0.65 of it, otherwise 0.02 */
        val QUARTZ_X = 480..529
        val QUARTZ_Y = 40..94
        const val MIN_QUARTZ_LIT = 0.4

        val OK_FACES = listOf(1110..1154, 1358..1402)
        val OK_Y = 848..877
        val CLOSE_FACES = listOf(810..869, 1050..1109)
        val CLOSE_Y = 845..871

        // The text is in the middle, so where a number ends depends on how long it is
        val TEXT_X = 300..1619
        val TEXT_Y = 200..639
        const val MIN_INK = 150
        const val MIN_LINE = 15
        val LINE_OFFS = listOf(-2.5, 0.0, 2.5)

        /** What stands behind a number, like "pt" */
        const val MAX_UNIT = 90

        // The last digit of the collection number, from the middle of a card
        const val CARD_PITCH = 256
        const val MAX_CARDS = 5
        const val MAX_DIGITS = 4
        const val DIGIT_X = 82.5
        const val DIGIT_Y = 358.5
        const val DIGIT_PITCH = 16.5
        const val LOOK_WIDTH = 29
        const val LOOK_HEIGHT = 37

        // Right ones reached 0.70 and led by 0.13; without a digit 0.42 at most
        const val DIGIT_PRESENT = 0.60
        const val DIGIT_LEAD = 0.05
        const val DIGIT_ABSENT = 0.50
    }
}

/**
 * Summons with Friend Points, and with Saint Quartz only for a caller that the player's settings allow it.
 *
 * What a summon costs is looked at three times: on the banner before the first tap, in the dialog before OK, which says how
 * much there is and how much will be left, and on the counter afterwards. If one of them isn't as expected, nothing more is
 * tapped. "Summon again" on the result is never used: after the ten free ones of the day it means a hundred, for 20,000.
 *
 * Every `onSummon` is called once OK was tapped, because nothing can take a summon back then, whatever the screen shows next.
 *
 * @param hasMenu whether the MENU button is there
 */
class SummonWalk(
    screen: MenuScreen,
    menus: MenuFinder,
    private val reader: SummonReader,
    private val hasMenu: () -> Boolean,
) : MenuWalk(screen, menus) {
    override val findsWindows = false

    /** From any screen with the MENU button to the banner for Friend Points */
    fun open() {
        // From the summons themselves, the menu does not lead there
        val picture = shot()
        if (SummonKind.entries.none { reader.screen(picture, it) == SummonReader.Screen.Banner }) toSection(SUMMON)
        toFriendPoints()
    }

    /** From a banner or a result to the Terminal */
    fun leave() {
        repeat(LOOKS) {
            val picture = shot()
            when {
                hasMenu() -> {
                    toSection(TERMINAL)
                    waitFor(MenuMark.TitleTerminal)
                    return
                }

                SummonKind.entries.any { reader.screen(picture, it) == SummonReader.Screen.Result } -> act(CLOSE)

                else -> screen.wait(AFTER_ACT)
            }
        }

        throw ScreenLostException("The summon screen was not left")
    }

    /** How many times ten can be summoned from the Friend Point banner, with the free ones of the day */
    fun tens() = points() / SummonKind.FriendPoints.cost + if (isFree()) 1 else 0

    /** Not being able to read them is not the same as having none: then something else would be used up instead. */
    private fun points() = steady { reader.counter(it, SummonKind.FriendPoints) }
        ?: throw ScreenLostException("The number of Friend Points can't be read. Nothing more is tapped")

    /** Starts on the Friend Point banner. */
    fun summonTens(times: Int, onSummon: () -> Unit = {}) = repeat(times) { n ->
        if (n > 0) act(CLOSE)
        waitUntil("This is not the Friend Point banner") { isOn(it, SummonKind.FriendPoints) }
        summon(TEN, SummonKind.FriendPoints, if (isFree()) 0 else SummonKind.FriendPoints.cost, onSummon)
    }

    /** Whether this is the Friend Point banner or the result of such a summon, for certain. Taps nothing there. */
    fun isOnFriendPoints() = steady { picture ->
        reader.screen(picture, SummonKind.FriendPoints).takeIf {
            it != SummonReader.Screen.Dialog && reader.counter(picture, SummonKind.FriendPoints) != null
        }
    } != null

    /**
     * Summons once from where [isOnFriendPoints] is true, and ends on the result: the free ones of the day, or a hundred if
     * the banner has a button for that and there are enough points, or ten.
     *
     * @param lookOut called while the dialog is waited for. It may throw to end it, and nothing more is tapped then
     * @return whether there were enough points
     */
    fun summonMost(lookOut: () -> Unit, onSummon: () -> Unit): Boolean {
        if (steady { reader.screen(it, SummonKind.FriendPoints) } == SummonReader.Screen.Result) act(CLOSE)
        waitUntil("This is not the Friend Point banner") { isOn(it, SummonKind.FriendPoints) }
        val ten = SummonKind.FriendPoints.cost
        val points = points()
        when {
            isFree() -> summon(TEN, SummonKind.FriendPoints, 0, onSummon, lookOut)

            points >= ten * TENS_IN_HUNDRED && reader.offersHundred(shot()) ->
                summon(HUNDRED, SummonKind.FriendPoints, ten * TENS_IN_HUNDRED, onSummon, lookOut)

            points >= ten -> summon(TEN, SummonKind.FriendPoints, ten, onSummon, lookOut)

            else -> return false
        }

        return true
    }

    private fun isFree() = reader.price(shot(), SummonKind.FriendPoints) == 0

    /** On any banner */
    fun quartz() = steady { reader.counter(it, SummonKind.SaintQuartz) }

    /** Who is picked up on each quartz banner. Starts and ends on that for Friend Points, and summons nothing. */
    fun pickups(): List<List<Int>> {
        toFriendPoints()
        val found = mutableListOf<List<Int>>()
        repeat(MAX_BANNERS) {
            act(NEXT)
            if (isOn(shot(), SummonKind.FriendPoints)) return found
            found += pickup()
        }

        throw ScreenLostException("There is no end to the banners")
    }

    /**
     * Eleven summons on the banner that picks up just these. Starts on that for Friend Points. The caller has to know that the
     * player allows it.
     *
     * @param isAllowed asked again right before the last tap, as the way to the banner takes a while
     * @return how much quartz is left
     */
    fun summonEleven(pickup: List<Int>, onSummon: () -> Unit = {}, isAllowed: () -> Boolean): Int? {
        require(pickup.isNotEmpty()) { "Whose banner it is has to be said" }
        waitUntil("This is not the Friend Point banner") { isOn(it, SummonKind.FriendPoints) }
        repeat(MAX_BANNERS) {
            act(NEXT)
            if (isOn(shot(), SummonKind.FriendPoints)) {
                throw ScreenLostException("No banner picks up ${pickup.joinToString()} any more")
            }
            if (pickup() == pickup) {
                waitUntil("The banner did not come back") { isOn(it, SummonKind.SaintQuartz) }
                summon(ELEVEN, SummonKind.SaintQuartz, SummonKind.SaintQuartz.cost, onSummon, isAllowed = isAllowed)

                return quartz()
            }
        }

        throw ScreenLostException("There is no end to the banners")
    }

    /** Empty if nobody is picked up here, or if it can't be read */
    private fun pickup(): List<Int> {
        if (steady { reader.screen(it, SummonKind.SaintQuartz) } != SummonReader.Screen.Banner) return emptyList()
        val button =
            look { menus.find(it, MenuWord.SummonOwned, OWNED_ROWS, 0..it.stage.width / 3) } ?: return emptyList()
        screen.tap(button.x, button.y)
        screen.wait(AFTER_ACT)
        waitUntil("The page about the servants who are picked up did not open", reader::isPageOpen)
        val found = steady(reader::pickup)
        act(CLOSE_PAGE)

        return found.orEmpty()
    }

    /** From the banner to the result */
    private fun summon(
        button: Point,
        kind: SummonKind,
        cost: Int,
        onSummon: () -> Unit,
        lookOut: () -> Unit = {},
        isAllowed: () -> Boolean = { true },
    ) {
        val had = steady { reader.counter(it, kind) }
        if (had == null || had < cost) throw ScreenLostException("$cost of $kind are needed, and there are $had")
        act(button)
        waitUntil("The summon was not offered: a full inventory?") {
            lookOut()
            reader.screen(it, SummonKind.FriendPoints) == SummonReader.Screen.Dialog
        }
        try {
            waitUntil("The dialog does not say that this costs $cost of the $had of $kind. It was closed") {
                if (cost == 0) !reader.says(it, kind, had) else reader.says(it, kind, had, had - cost)
            }
            if (!isAllowed()) throw ScreenLostException("$kind may not be used any more. The dialog was closed")
        } catch (e: ScreenLostException) {
            act(CANCEL)
            throw e
        }
        screen.tap(OK)
        onSummon()
        screen.wait(AFTER_ACT)
        // The old screen stays visible for a moment
        repeat(MIN_SKIPS) { act(SKIP, AFTER_SKIP) }
        // A hundred may show ten times as many cards
        val maxSkips = MAX_SKIPS * (cost / kind.cost).coerceAtLeast(1)
        if (!(MIN_SKIPS until maxSkips).any {
                (reader.screen(shot(), kind) == SummonReader.Screen.Result).also { isDone ->
                    if (!isDone) act(SKIP, AFTER_SKIP)
                }
            }
        ) {
            throw ScreenLostException("The result of the summon did not appear")
        }
        val left = steady { reader.counter(it, kind) }
        if (left != had - cost) throw ScreenLostException("There were $had of $kind and now $left, not ${had - cost}")
    }

    // -- ways -------------------------------------------------------------------------------------

    private fun isOn(picture: MenuPicture, kind: SummonKind) =
        reader.screen(picture, kind) == SummonReader.Screen.Banner

    /** Only taps where the icon should be if the menu is there. A screen that is still coming in takes no taps. */
    private fun toSection(icon: Point) {
        repeat(MENU_TAPS) {
            waitUntil("The MENU button is not there") { hasMenu() }
            act(MENU)
            if (appears(listOf(MenuMark.CloseMenu), CHECKS) != null) return act(icon)
        }

        throw ScreenLostException("The menu did not open")
    }

    /** It is the last one, so the way there is backwards from the first. */
    private fun toFriendPoints() {
        var looks = 0
        var banners = 0
        while (looks < 2 * CHECKS && banners < MAX_BANNERS) {
            val picture = shot()
            if (isOn(picture, SummonKind.FriendPoints)) return
            // The arrows are nowhere else
            if (hasMenu() && SummonKind.entries.any { reader.screen(picture, it) != null }) {
                act(PREVIOUS)
                banners++
                looks = 0
            } else {
                looks++
                screen.wait(AFTER_ACT)
            }
        }

        throw ScreenLostException("The Friend Point banner was not found")
    }

    private fun act(point: Point, wait: Duration = AFTER_ACT) {
        screen.tap(point)
        screen.wait(wait)
    }

    private fun waitUntil(problem: String, isThere: (MenuPicture) -> Boolean) {
        repeat(CHECKS) {
            if (isThere(shot())) return
            screen.wait(AFTER_ACT)
        }

        throw ScreenLostException(problem)
    }

    private companion object {
        val SUMMON = Point(966, 890)
        val PREVIOUS = Point(469, 979)
        val NEXT = Point(1451, 979)

        /** Between one and a hundred, or the free ten of the day, which stand alone at the same place */
        val TEN = Point(960, 780)

        /** As far from it as their prices are from each other */
        val HUNDRED = Point(1320, 780)
        const val TENS_IN_HUNDRED = 10

        /** To the left of it are one for paid quartz and one for a ticket. */
        val ELEVEN = Point(1318, 828)

        /** In the part of OK that is below the button for a hundred, in case the dialog has not opened */
        val OK = Point(1252, 862)
        val CANCEL = Point(668, 862)
        val SKIP = Point(1890, 1050)
        val OWNED_ROWS = 880..1080
        val CLOSE_PAGE = Point(960, 857)

        const val CHECKS = 5
        const val MENU_TAPS = 3
        const val MAX_BANNERS = 40
        const val MIN_SKIPS = 10
        const val MAX_SKIPS = 120
        val AFTER_ACT = 1500.milliseconds
        val AFTER_SKIP = 300.milliseconds
    }
}
