package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.account.MenuScreen
import io.github.fate_grand_automata.scripts.fgagent.locations
import io.github.fate_grand_automata.scripts.hud.BattleSamples
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.fate_grand_automata.scripts.hud.resizeArea
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import kotlin.math.roundToInt
import kotlin.time.Duration.Companion.milliseconds

private val PICTURES by lazy {
    mapOf<Enum<*>, String>(
        Images.Withdraw to "Kr/withdraw.png",
        Images.Retry to "Kr/retry.png",
        Images.Stamina to "En/stamina.png",
        Marks.LoadingTips to "En/loading_tips.png",
    ).mapValues { (_, file) -> BattleSamples.asset(file) }
}

/** The fence of the app over a screen on which the walks are tried */
internal class ScreenFence(private val screen: MenuScreen) {
    private val fence by lazy {
        val size = screen.look().screen.let { Size(it.width, it.height) }
        val places = locations(size)
        val eyes = mockk<FenceEyes> {
            every { look() } answers {
                val now = screen.look().screen
                val find = { image: Images, at: Region -> now.find(image, at) }
                find
            }
        }
        val exitManager = mockk<ExitManager> { every { wait(any()) } answers { screen.wait(500.milliseconds) } }

        TapFence({ places }, eyes, exitManager)
    }

    /** In the pixels of the walks, 1080 high */
    fun check(x: Int, y: Int) = fence.check(Location(x.toScript(), y.toScript()))

    private fun Int.toScript() = (this * 4 / 3.0).roundToInt()
}

/** What the fence sees of this picture on a screen */
internal fun Pixels.find(image: Enum<*>, place: Region): Seen? {
    // The pictures are for a screen 720 pixels high
    val scale = height / 720.0
    val part = GrayImage.of(
        this,
        (place.x / 2 * scale).roundToInt(),
        (place.y / 2 * scale).roundToInt(),
        (place.width / 2 * scale).roundToInt(),
        (place.height / 2 * scale).roundToInt(),
    ).resizeArea(place.width / 2, place.height / 2)
    val picture = GrayImage.of(PICTURES.getValue(image))
    val at = picture.findFast(part)?.takeIf { it.score >= if (image == Images.Stamina) 0.7 else 0.8 } ?: return null
    val found = (0 until picture.height).flatMap { y -> (0 until picture.width).map { x -> part[at.x + x, at.y + y] } }

    return Seen(
        Region(place.x + at.x * 2, place.y + at.y * 2, picture.width * 2, picture.height * 2),
        found.average() / picture.mean(),
    )
}
