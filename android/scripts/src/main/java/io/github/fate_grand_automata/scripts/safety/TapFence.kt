package io.github.fate_grand_automata.scripts.safety

import io.github.fate_grand_automata.scripts.IImageLoader
import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.Marks
import io.github.fate_grand_automata.scripts.fgagent.Pictures
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.fate_grand_automata.scripts.locations.Locations
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Clicker
import io.github.lib_automata.ExitManager
import io.github.lib_automata.Location
import io.github.lib_automata.Pattern
import io.github.lib_automata.PlatformImpl
import io.github.lib_automata.RealClicker
import io.github.lib_automata.RealSwiper
import io.github.lib_automata.Region
import io.github.lib_automata.ScreenshotManager
import io.github.lib_automata.Swiper
import io.github.lib_automata.Transformer
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import javax.inject.Provider
import kotlin.math.abs
import kotlin.time.Duration.Companion.milliseconds

/** This tap could cost Saint Quartz or Command Spells. Nothing was tapped, and nobody may catch it and go on. */
class ForbiddenTapException(message: String) : IllegalStateException(message)

/** @param brightness of what is there, compared to the picture that was looked for */
class Seen(val region: Region, private val brightness: Double) {
    /** By a dialog. What lies under one has 0.4. */
    val isCovered get() = brightness < 0.7
}

/** What the screen shows right now. Each look takes one screenshot, however much is looked for in it. */
@ScriptScope
class FenceEyes @Inject constructor(
    private val screenshots: ScreenshotManager,
    private val transform: Transformer,
    private val images: IImageLoader,
    private val platform: PlatformImpl,
    private val pictures: Pictures,
) {
    /** @return looks for one of [Images] or [Marks] */
    fun look(): (Enum<*>, Region) -> Seen? {
        // It belongs to the ScreenshotManager, which closes it
        val screen = screenshots.getScreenshot()

        return { image, place ->
            val picture = when (image) {
                is Images -> images[image]
                is Marks -> pictures[image]
                else -> error("$image is no picture")
            }
            val least = leastFor(image)

            screen.crop(transform.toImage(place)).use { part ->
                part.findBestMatch(picture, least)?.let { match ->
                    Seen(
                        transform.fromImage(match.region) + place.location,
                        part.crop(match.region).use { it.brightness() } / picture.brightness(),
                    )
                }
            }
        }
    }

    private fun leastFor(image: Enum<*>) = when (image) {
        // These allow something. The other buttons have 0.62 at most, and another amount in the question has 0.93
        Marks.ReviveStone -> 0.8

        Marks.ReviveQuestion -> 0.95

        // What the player has set may be lower, but a high value there must not turn the fence off
        else -> minOf(platform.prefs.minSimilarity, if (image == Images.Stamina) 0.7 else 0.8)
    }

    private fun Pattern.brightness() = GrayImage.of(pixels()).mean()
}

/**
 * The last line of defence, right before every tap: on the screen of a defeat only what withdraws may be tapped, and in the
 * window for AP not the row of Saint Quartz. All other screens are not restricted, and whoever taps still has to know what is
 * there.
 *
 * In the story, the party may also be revived for as many Spirit Vein Stones as the player has allowed. The button and the
 * question have to name them, because those for Saint Quartz and Command Spells are right beside it.
 *
 * It doesn't care which apples are eaten: whoever chooses one looks at its name.
 */
@ScriptScope
class TapFence @Inject constructor(
    // They need the Clicker themselves
    private val places: Provider<Locations>,
    private val eyes: FenceEyes,
    private val exitManager: ExitManager,
    private val prefs: IPreferences,
) {
    private val locations get() = places.get()

    /** Withdraw was tapped, so the dialog over it asks for that. The others there have OK in the same place. */
    private var isWithdrawing = false

    /** The same for the button of the Spirit Vein Stones */
    private var isReviving = false

    /** Stones that were used in this run */
    private var revivals = 0

    private val mayRevive
        get() = prefs.scriptMode == ScriptModeEnum.AiStory &&
            prefs.gameServer is GameServer.Kr &&
            revivals < prefs.storyRevivals

    /** @throws ForbiddenTapException if one of these must not be tapped now */
    fun check(vararg taps: Location) {
        // The dialog may still be opening
        repeat(LOOKS) { looks ->
            if (looks > 0) exitManager.wait(LOOK_WAIT)
            if (allows(eyes.look(), taps)) return
        }

        throw ForbiddenTapException(
            "Refused to tap ${taps.joinToString()}: it could cost Saint Quartz or Command Spells",
        )
    }

    private fun allows(find: (Enum<*>, Region) -> Seen?, taps: Array<out Location>): Boolean {
        val answers = listOf(
            around(locations.withdrawAcceptClick, 300, 100),
            around(locations.withdrawCloseClick, 300, 120),
        )
        val withdraw = find(Images.Withdraw, locations.withdrawRegion)
            ?: return find(Images.Stamina, locations.staminaScreenRegion).let { quartz ->
                // The button can be hidden for a moment between the dialogs
                if (taps.any { tap -> answers.none { tap in it } }) isWithdrawing = false
                quartz == null || taps.none { it in rowOf(quartz) }
            }
        val button = around(withdraw.region.center, 400, 120)

        if (!withdraw.isCovered) {
            val isOnWithdraw = taps.all { it in button }
            if (!isOnWithdraw && !(mayRevive && isOnStone(find, taps, isCovered = false))) return false
            // Only the dialog of the last button is answered
            isWithdrawing = isOnWithdraw
            isReviving = !isOnWithdraw

            return true
        }
        if (isReviving && mayRevive) {
            // The question may have come up right after somebody looked, so its button can be tapped again like that to withdraw
            if (isOnStone(find, taps)) return true
            if (find(Marks.ReviveQuestion, locations.withdrawRegion) != null) return answersRevival(taps)
        }

        if (isWithdrawing && taps.all { tap -> (answers + button).any { tap in it } }) return true
        val retry = around(locations.retryRegion.center, 300, 120)

        return taps.all { it in retry } && find(Images.Retry, locations.retryRegion) != null
    }

    private fun isOnStone(
        find: (Enum<*>, Region) -> Seen?,
        taps: Array<out Location>,
        isCovered: Boolean = true,
    ): Boolean {
        val stone = find(Marks.ReviveStone, locations.withdrawRegion)?.takeIf { it.isCovered == isCovered }
            ?: return false
        val button = around(stone.region.center, 200, 100)

        return taps.all { it in button }
    }

    /** One stone, so OK counts once. */
    private fun answersRevival(taps: Array<out Location>): Boolean {
        val (accept, cancel) = with(locations) {
            listOf(REVIVE, -REVIVE).map { around(Location(it, 854).xFromCenter(), 300, 100) }
        }
        val isPaid = taps.all { it in accept }
        if (!isPaid && !taps.all { it in cancel }) return false
        isReviving = false
        if (isPaid) revivals++

        return true
    }

    private fun rowOf(quartz: Seen) = with(locations) {
        Region(-700, quartz.region.center.y - 140, 1390, 280).xFromCenter()
    }

    private fun around(at: Location, width: Int, height: Int) =
        Region(at.x - width / 2, at.y - height / 2, width, height)

    private operator fun Region.contains(at: Location) = at.x in x until right && at.y in y until bottom

    private companion object {
        const val LOOKS = 5
        val LOOK_WAIT = 500.milliseconds

        /** From the middle to OK, and to Cancel on the other side */
        const val REVIVE = 480
    }
}

class FencedClicker @Inject constructor(
    private val real: RealClicker,
    private val fence: TapFence,
    private val rehearsal: RehearsalFence,
    private val exitManager: ExitManager,
) : Clicker {
    override fun invoke(location: Location, times: Int) {
        // The player may have done something during a pause
        exitManager.checkExitRequested()
        rehearsal.checkTap(location)
        fence.check(location)
        real(location, times)
    }
}

class FencedSwiper @Inject constructor(
    private val real: RealSwiper,
    private val fence: TapFence,
    private val rehearsal: RehearsalFence,
    private val exitManager: ExitManager,
) : Swiper {
    override fun invoke(start: Location, end: Location) {
        check(start, real.endOf(start, end))
        real(start, end)
    }

    override fun slide(start: Location, end: Location) {
        check(start, end)
        real.slide(start, end)
    }

    override fun hold(location: Location) {
        exitManager.checkExitRequested()
        rehearsal.checkHold(location)
        fence.check(location)
        real.hold(location)
    }

    private fun check(start: Location, stop: Location) {
        exitManager.checkExitRequested()
        rehearsal.checkSwipe(start)
        // The game takes it for a tap
        if (abs(stop.x - start.x) + abs(stop.y - start.y) < SHORT) {
            fence.check(start, stop)
        }
    }

    private companion object {
        const val SHORT = 100
    }
}
