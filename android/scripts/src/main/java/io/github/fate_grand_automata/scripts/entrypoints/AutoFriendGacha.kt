package io.github.fate_grand_automata.scripts.entrypoints

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.account.ItemListReader
import io.github.fate_grand_automata.scripts.fgagent.account.LiveMenuScreen
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFinder
import io.github.fate_grand_automata.scripts.fgagent.account.SummonReader
import io.github.fate_grand_automata.scripts.fgagent.account.SummonWalk
import io.github.fate_grand_automata.scripts.fgagent.account.pixels
import io.github.lib_automata.EntryPoint
import io.github.lib_automata.ExitManager
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Goes on summoning with Friend Points from the banner or the result on the screen, see [SummonWalk.summonMost]. The script
 * of FGA that this replaces tapped OK without reading what the dialog asks for.
 *
 * The digits that it reads were cut from the Korean game. If those of another server can't be read, nothing is summoned.
 */
@ScriptScope
class AutoFriendGacha @Inject constructor(
    exitManager: ExitManager,
    api: IFgoAutomataApi,
    private val screen: LiveMenuScreen,
) : EntryPoint(exitManager),
    IFgoAutomataApi by api {
    /** Every `count` is how many times it summoned, however many cards that gave. */
    sealed class ExitReason {
        object InventoryFull : ExitReason()
        class Limit(val count: Int) : ExitReason()
        class NoPoints(val count: Int) : ExitReason()

        /** It is not certain that summons take Friend Points here. Nothing was tapped then. */
        object WrongScreen : ExitReason()
    }

    class ExitException(val reason: ExitReason) : Exception()

    private var count = 0

    private val walk by lazy {
        val pictures = images.loadPictures("account").pixels()
        val menus = MenuFinder(pictures)
        val items =
            ItemListReader(emptyMap(), pictures.getValue("item_label"), images.loadPictures("item_digits").pixels())
        val icon = images[Images.FriendSummon].pixels()
        val reader = SummonReader(items, menus, images.loadPictures("card_digits").pixels(), icon)
        SummonWalk(screen, menus, reader) { images[Images.Menu] in locations.menuScreenRegion }
    }

    override fun script(): Nothing {
        stopIfFull()
        if (!walk.isOnFriendPoints()) throw ExitException(ExitReason.WrongScreen)

        while (true) {
            if (prefs.shouldLimitFP && count >= prefs.limitFP) throw ExitException(ExitReason.Limit(count))
            if (!walk.summonMost(::stopIfFull) { count++ }) throw ExitException(ExitReason.NoPoints(count))
        }
    }

    private fun stopIfFull() {
        if (isInventoryFull()) throw ExitException(ExitReason.InventoryFull)
    }
}
