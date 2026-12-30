package io.github.fate_grand_automata.scripts.entrypoints

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.account.EssenceWalk
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.MenuMark
import io.github.fate_grand_automata.scripts.fgagent.account.RaiseButtons
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Raises the Craft Essence on the screen, see [EssenceWalk]. The script of FGA that this replaces tapped on places in the list
 * without looking at what was there.
 */
@ScriptScope
class AutoCraftEssence @Inject constructor(
    exitManager: ExitManager,
    api: HarnessApi,
    private val screen: LiveMenuScreen,
) : EntryPoint(exitManager),
    HarnessApi by api {
    /** @param times how often it was raised */
    class ExitException(val end: EssenceWalk.End, val times: Int) : Exception()

    private val menus by lazy { MenuFinder(pictures.folder("account").pixels()) }

    /** Whether this can start on this screen. Takes a new screenshot, so don't call this inside [useSameSnapIn]. */
    fun isHere() = prefs.gameServer is GameServer.Kr && menus.find(screen.look(), MenuMark.TitleEssences) != null

    override fun script(): Nothing {
        val buttons =
            RaiseButtons(listOf(Images.OkKR, Images.Ok).map { images[it].pixels() }, images[Images.Close].pixels())
        val walk = EssenceWalk(screen, menus, buttons)

        throw ExitException(walk.raise(), walk.times)
    }
}
