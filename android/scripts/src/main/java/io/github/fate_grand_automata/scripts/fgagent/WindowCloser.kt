package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.TerminalWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.seconds

/**
 * Closes a window that nobody expected. The game explains many things the first time they come up, over whatever screen that
 * is, and waits until the explanation is closed. It also shows what a servant got, until there is a tap.
 */
@ScriptScope
class WindowCloser @Inject constructor(api: HarnessApi, private val screen: LiveMenuScreen) : HarnessApi by api {
    private val menus by lazy { MenuFinder(pictures.folder("account").pixels(), MenuFont.of(prefs.gameServer)) }
    private val words by lazy { TouchWords(pictures[Marks.TouchScreen].pixels()) }

    /**
     * To the Terminal, if the game is in a menu without quests. A run can be started from there.
     *
     * @return whether it was
     */
    fun leaveMenu(): Boolean {
        if (!MenuFont.isKnown(prefs.gameServer) || !TerminalWalk(screen, menus).leave()) return false
        talk.say("Went to the Terminal from another menu")

        return true
    }

    /**
     * Looks for words that ask for a tap, and for an X anywhere, which can take a second. So it is only for a screen that
     * nothing else explains.
     *
     * @return whether there was one
     */
    fun close(): Boolean {
        if (prefs.gameServer !is GameServer.Kr && !pictures.has(Marks.TouchScreen)) return false
        val picture = screen.look()
        if (words.areOn(picture.screen)) {
            talk.say("The screen asked for a tap")
            locations.middleOfScreenClick.click()
            1.seconds.wait()

            return true
        }
        val at = menus.findClose(picture, withButton = false) ?: return false
        talk.say("Closed a window that covered the screen")
        screen.tap(at.x, at.y)
        // It fades out
        1.seconds.wait()

        return true
    }
}
