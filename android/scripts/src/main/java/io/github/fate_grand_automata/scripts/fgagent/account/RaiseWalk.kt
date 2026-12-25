package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.round
import kotlin.time.Duration.Companion.milliseconds

/**
 * Raises the level of a servant with the embers that the game recommends. This uses up embers and QP, so nobody may call it
 * unless the player has allowed that.
 *
 * It is `ScreenWalk` in `harness/screens.py` and `enhance_servant_auto_embers` in `harness/menus.py` in FGAgent.
 */
class RaiseWalk(screen: MenuScreen, readers: AccountReaders) : AccountWalk(screen, readers, Account(), {}) {
    /**
     * Once, with up to 20 embers. Which ones may be used is what was last set in the dialog of the game.
     *
     * @param servant the collection number, and [level] = which of its cards
     */
    fun raise(servant: Int, level: Int) {
        toMenu(MenuMark.TitleEnhance, ENHANCE)
        openEntry(MenuMark.EntryLevels)
        openServants(MenuMark.TitleLevels, LIST)
        choose(servant, level)
        for (button in if (screen.stage.isWide) WIDE_BUTTONS else BUTTONS) {
            screen.tap(button)
            screen.wait(AFTER_BUTTON)
        }
    }

    private fun choose(servant: Int, level: Int) {
        var isFound = false
        ListScroller(screen, readers.lists, LIST).forEachPage { _, picture ->
            val card = readers.lists.read(picture, LIST)
                .firstOrNull { it.card?.number == servant && !it.isMaterial && it.level == level }
            if (card != null) {
                screen.tap(
                    ((card.x + CARD_WIDTH / 2.0) * LIST.zoom).round(),
                    ((card.y + CARD_HEIGHT / 2.0) * LIST.zoom).round(),
                )
                isFound = true
            }

            !isFound
        }
        if (!isFound) {
            throw ScreenLostException(
                "Servant No.$servant with level $level is not in the list. A filter may hide it",
            )
        }
        waitForServant()
    }

    /** The screen behind the list, with a servant on it. Nothing may be tapped there before. */
    private fun waitForServant() {
        repeat(LOOKS) {
            screen.wait(LOOK_WAIT)
            val picture = shot()
            if (
                picture.shows(MenuMark.TitleLevels) &&
                !menus.isAt(picture, MenuWord.NoServant, screen.stage.x(NO_SERVANT), NO_SERVANT.y) &&
                readers.lists.findTiles(picture, LIST).isEmpty()
            ) {
                return
            }
        }

        throw ScreenLostException("The servant was not chosen. Nothing more is tapped")
    }

    private companion object {
        val LIST = ListLayout.Levels
        val NO_SERVANT = Point(296, 610)
        const val CARD_WIDTH = 184
        const val CARD_HEIGHT = 201

        /** The recommended embers, OK in their dialog, Enhance, and OK in the question that follows */
        val BUTTONS = listOf(Point(1633, 255), Point(1260, 947), Point(1709, 1007), Point(1265, 881))

        /** Measured at 2340x1080 */
        val WIDE_BUTTONS = listOf(Point(1633, 225), Point(1260, 947), Point(1751, 963, Side.Right), Point(1265, 881))
        val AFTER_BUTTON = 1200.milliseconds
    }
}
