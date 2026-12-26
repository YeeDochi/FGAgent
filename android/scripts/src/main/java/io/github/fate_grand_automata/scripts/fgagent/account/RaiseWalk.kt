package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCost
import io.github.fate_grand_automata.scripts.fgagent.growth.LORE
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.milliseconds

/**
 * Pictures of FGA for the buttons of dialogs
 *
 * @param ok the Korean game says "결정" or "확인", even in the same dialog on the same day
 * @param close in news such as a new story
 */
class RaiseButtons(ok: List<Pixels>, close: Pixels) {
    internal val ok = ok.map { FgaPicture(it, MIN_SCORE) }
    internal val close = FgaPicture(close, MIN_SCORE)

    private companion object {
        const val MIN_SCORE = 0.8
    }
}

/**
 * Raises a servant: its level with the embers that the game recommends, a skill, or the highest level with an ascension. This
 * uses up what the account has, so nobody may call it unless the player has allowed that.
 *
 * It is `ScreenWalk` in `harness/screens.py`, `enhance_servant_auto_embers` in `harness/menus.py` and `harness/raising.py` in
 * FGAgent.
 */
class RaiseWalk(screen: MenuScreen, readers: AccountReaders, private val buttons: RaiseButtons) :
    AccountWalk(screen, readers, Account(), ScanReport()) {
    override val closesDialogs = false

    /**
     * Once, with up to 20 embers. Which ones may be used is what was last set in the dialog of the game.
     *
     * @param servant the collection number, and [level] = which of its cards
     * @return whether that card is in the list. Otherwise the account has changed since it was read, or a filter hides it.
     */
    fun raise(servant: Int, level: Int): Boolean {
        if (!open(MenuMark.EntryLevels, MenuMark.TitleLevels, ListLayout.Levels, servant, level)) return false
        for (button in if (screen.stage.isWide) WIDE_BUTTONS else BUTTONS) {
            screen.tap(button)
            screen.wait(AFTER_BUTTON)
        }
        leaveResult(MenuMark.TitleLevels)

        return true
    }

    /**
     * One level of a skill. The game says how much QP it wants before it takes anything. Only if that is what [cost] says, and
     * if it is this skill that shines, the right thing is on the screen.
     *
     * @param level which of the servant's cards
     * @param skill from 1
     * @return whether it was done. If not, nothing was taken
     */
    fun raiseSkill(servant: Int, level: Int, skill: Int, cost: GrowthCost): Boolean {
        checkCost(cost)
        if (!open(MenuMark.EntrySkills, MenuMark.TitleSkills, ListLayout.Skills, servant, level)) return false
        repeat(MAX_CHOICES) {
            if (chosenSkill() == skill) return pay(MenuMark.TitleSkills, cost)
            tap(SKILLS[skill - 1])
        }

        throw ScreenLostException("Skill $skill was not chosen. Nothing more is tapped")
    }

    /** @return like that of [raiseSkill] */
    fun ascend(servant: Int, level: Int, cost: GrowthCost): Boolean {
        checkCost(cost)
        if (!open(MenuMark.EntryAscension, MenuMark.TitleAscension, ListLayout.Levels, servant, level)) return false

        return pay(MenuMark.TitleAscension, cost)
    }

    private fun checkCost(cost: GrowthCost) {
        require(LORE !in cost.items) { "Crystallized Lore is never used" }
        require(!screen.stage.isWide) { "The buttons are only known on a screen of 16:9" }
    }

    /** Its icon has a blue edge. The game chooses the first one by itself. */
    private fun chosenSkill(): Int? {
        val picture = shot()

        return SKILLS.indices.filter { i ->
            val (x, y) = SKILLS[i]
            val edges = listOf(-GLOW, GLOW).flatMap { picture.hsv(x + it..x + it, y - 60..y + 59) }
            edges.map { it.second }.average() >= MIN_GLOW
        }.singleOrNull()?.plus(1)
    }

    private fun pay(title: MenuMark, cost: GrowthCost): Boolean {
        steady { picture -> readers.items.neededQp(picture)?.takeIf { it == cost.qp } } ?: return false
        val before = qp()
        tap(ENHANCE_BUTTON)
        // Otherwise something is missing
        if (!(0 until LOOKS).any { isAsked().also { isThere -> if (!isThere) screen.wait(LOOK_WAIT) } }) return false
        tap(OK)
        leaveResult(title)
        // The title stays in view above it
        if (isAsked()) {
            tap(CANCEL)
            return false
        }

        return before - qp() == cost.qp
    }

    private fun isAsked() = shot().let { picture -> buttons.ok.any { it.isIn(picture, OK_X, OK_Y) } }

    /** @return whether this card is on the screen that raises it now */
    private fun open(entry: MenuMark, title: MenuMark, layout: ListLayout, servant: Int, level: Int): Boolean {
        // Always through the menu: a list to choose from has the title of its screen
        toMenu(MenuMark.TitleEnhance, ENHANCE)
        openEntry(entry)
        openServants(title, layout)

        return choose(title, layout, servant, level)
    }

    /**
     * Through the animation and the result, which waits for a tap, back to the servant. Without embers there is none of that,
     * and the screen just stays.
     */
    private fun leaveResult(title: MenuMark) {
        var gone = 0
        var back = 0
        repeat(RESULT_LOOKS) {
            val picture = shot()
            if (picture.shows(title)) {
                back++
            } else {
                gone++
                back = 0
                screen.tap(if (buttons.close.isIn(picture, CLOSE_X, CLOSE_Y)) CLOSE_NEWS else NOTHING)
            }
            if (back >= (if (gone >= STEADY_LOOKS) STEADY_LOOKS else START_LOOKS)) return
            screen.wait(RESULT_WAIT)
        }

        throw ScreenLostException("The result of the enhancement did not end")
    }

    private fun choose(title: MenuMark, layout: ListLayout, servant: Int, level: Int): Boolean {
        var isFound = false
        ListScroller(screen, readers.lists, layout, ::uncover).forEachPage { _, picture ->
            val card = readers.lists.read(picture, layout)
                .firstOrNull { it.card?.number == servant && !it.isMaterial && it.level == level }
            if (card != null) {
                screen.tap(
                    ((card.x + CARD_WIDTH / 2.0) * layout.zoom).round(),
                    ((card.y + CARD_HEIGHT / 2.0) * layout.zoom).round(),
                )
                isFound = true
            }

            !isFound
        }
        if (isFound) waitForServant(title, layout)

        return isFound
    }

    /** The screen behind the list, with a servant on it. Nothing may be tapped there before. */
    private fun waitForServant(title: MenuMark, layout: ListLayout) {
        repeat(LOOKS) {
            screen.wait(LOOK_WAIT)
            val picture = shot()
            if (
                picture.shows(title) &&
                !menus.isAt(picture, MenuWord.NoServant, screen.stage.x(NO_SERVANT), NO_SERVANT.y) &&
                readers.lists.findTiles(picture, layout).isEmpty()
            ) {
                return
            }
        }

        throw ScreenLostException("The servant was not chosen. Nothing more is tapped")
    }

    private companion object {
        const val CARD_WIDTH = 184
        const val CARD_HEIGHT = 201

        /** The recommended embers, OK in their dialog, Enhance, and OK in the question that follows */
        val BUTTONS = listOf(Point(1633, 255), Point(1260, 947), Point(1709, 1007), Point(1265, 881))

        /** Measured at 2340x1080 */
        val WIDE_BUTTONS = listOf(Point(1633, 225), Point(1260, 947), Point(1751, 963, Side.Right), Point(1265, 881))
        val AFTER_BUTTON = 1200.milliseconds

        val SKILLS = listOf(Point(706, 389), Point(1138, 389), Point(1570, 389))
        const val MAX_CHOICES = 3

        /** From the middle of an icon to its edge, and the saturation there: 130 if it is chosen, others up to 22 */
        const val GLOW = 92
        const val MIN_GLOW = 80
        val ENHANCE_BUTTON = Point(1709, 1007)
        val OK = Point(1264, 881)
        val CANCEL = Point(665, 881)
        val OK_X = 1201..1328
        val OK_Y = 844..918
        val CLOSE_NEWS = Point(959, 843)
        val CLOSE_X = 875..1043
        val CLOSE_Y = 814..871

        /** Neither the result nor the screen behind it has a button there. Notices of missions come down at the top. */
        val NOTHING = Point(960, 1050)
        val RESULT_WAIT = 500.milliseconds

        /** The game may have to wait for its server before the animation starts. */
        const val START_LOOKS = 14
        const val STEADY_LOOKS = 3
        const val RESULT_LOOKS = 80
    }
}
