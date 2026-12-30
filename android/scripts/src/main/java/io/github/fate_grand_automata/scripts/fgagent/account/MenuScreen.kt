package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.lib_automata.Location
import io.github.lib_automata.Swiper
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.math.roundToInt
import kotlin.time.Duration

/** What the scan can do in the game. All places are those of [MenuPicture]. */
interface MenuScreen {
    val stage: MenuStage

    fun look(): MenuPicture
    fun tap(x: Int, y: Int)

    /** The finger stops at the end, so that the list doesn't go on by itself. */
    fun swipe(x: Int, fromY: Int, toY: Int)

    /** Pulls the handle of a scroll bar. It is faster than [swipe], after which most lists would go on. */
    fun slide(x: Int, fromY: Int, toY: Int) = swipe(x, fromY, toY)
    fun wait(duration: Duration)
}

/** With something that can be moved in all directions */
interface MapScreen : MenuScreen {
    /** The finger stops at the end, as in [swipe]. */
    fun drag(fromX: Int, fromY: Int, toX: Int, toY: Int)
}

internal fun MenuScreen.tap(point: Point) = tap(stage.x(point), point.y)

@ScriptScope
class LiveMenuScreen @Inject constructor(
    api: HarnessApi,
    private val hud: BattleHudReader,
    private val swiper: Swiper,
) : HarnessApi by api,
    MapScreen {
    override val stage by lazy {
        MenuStage((locations.scriptArea.width * MenuStage.HEIGHT / locations.scriptArea.height.toDouble()).roundToInt())
    }

    override fun look() = MenuPicture(hud.screenshot())
    override fun tap(x: Int, y: Int) = place(x, y).click()
    override fun swipe(x: Int, fromY: Int, toY: Int) = drag(x, fromY, x, toY)
    override fun slide(x: Int, fromY: Int, toY: Int) = swiper.slide(place(x, fromY), place(x, toY))
    override fun drag(fromX: Int, fromY: Int, toX: Int, toY: Int) = swiper(place(fromX, fromY), place(toX, toY))
    override fun wait(duration: Duration) = duration.wait()

    private fun place(x: Int, y: Int) = Location((x * TO_SCRIPT).roundToInt(), (y * TO_SCRIPT).roundToInt())

    private companion object {
        const val TO_SCRIPT = 4 / 3.0
    }
}
