package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.modules.BattleHudReader
import io.github.fate_grand_automata.scripts.modules.ConnectionRetry
import io.github.fate_grand_automata.scripts.modules.SupportScreen
import io.github.lib_automata.Pattern
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds
import kotlin.time.TimeSource

/** The support list on the screen. Reads and taps the same as `Navigator` in `harness/` in FGAgent. */
@ScriptScope
class LiveSupportList @Inject constructor(
    api: HarnessApi,
    private val files: AiFiles,
    private val hud: BattleHudReader,
    private val screen: SupportScreen,
    private val connectionRetry: ConnectionRetry,
    private val windows: WindowCloser,
) : HarnessApi by api,
    SupportList {
    private val layout by lazy {
        SupportListLayout(
            left = locations.support.listRegion.x + 24,
            headerLeft = locations.support.extraRegion.x - 1200,
        )
    }

    private val reader by lazy {
        SupportListReader(
            faces = files.faces,
            digits = pictures.folder("list_digits").mapValues { (_, picture) -> picture.use(Pattern::pixels) },
            setupButton = images[Images.SupportConfirmSetupButton].pixels(),
            guestMark = images[Images.Guest].pixels(),
            allIcon = pictures[Marks.SupportAll].pixels(),
            extraIcon = images[Images.SupportExtra].pixels(),
            findServant = files.tables::find,
        )
    }

    private var loadedAt = TimeSource.Monotonic.markNow()

    /** How many windows were closed that covered the list */
    private var closed = 0

    override fun open(tab: SupportClass): Boolean {
        waitUntilLoaded(isOnAnyTab = true)
        var isSomebodyThere: Boolean
        do {
            val before = closed
            layout.tab(tab, reader.hasStoryTabs(hud.screenshot(), layout)).click()
            TAP_WAIT.wait()
            isSomebodyThere = waitUntilLoaded()
            // A window that came up only now took the tap
        } while (closed != before)
        if (!isSomebodyThere) return false

        // It may have been left scrolled down
        screen.scrollToTop()
        TAP_WAIT.wait()

        return true
    }

    /** This already waits until the list stands still. */
    override fun scrollDown() = screen.scrollDown()

    override fun look() = reader.read(hud.screenshot(), layout)

    override fun goodClasses() = reader.goodClasses(hud.screenshot(), layout)

    /** Asks the game for other supports, as soon as it lets us. */
    fun refresh() {
        while (loadedAt.elapsedNow() < REFRESH_COOLDOWN && !screen.refreshAvailable()) TAP_WAIT.wait()
        screen.refresh()
        1.seconds.wait()
    }

    /**
     * @param isOnAnyTab whether it can be the tab with those whom the game recommends. Their cards don't have what tells that a list is
     * there. So it is enough if the tabs have been in view for a while, as another one is opened next anyway
     * @return `false` if nobody is in the list
     */
    private fun waitUntilLoaded(isOnAnyTab: Boolean = false): Boolean {
        var tabsSince: TimeSource.Monotonic.ValueTimeMark? = null
        val start = TimeSource.Monotonic.markNow()
        var looked = start
        while (start.elapsedNow() < LOADING_TIMEOUT) {
            if (connectionRetry.needsToRetry()) {
                connectionRetry.retry()
            } else if (!reader.areTabsVisible(hud.screenshot(), layout)) {
                tabsSince = null
                // The first time that somebody is recommended for a quest, the game explains that over the list
                if (looked.elapsedNow() >= COVERED_FOR) {
                    if (windows.close()) closed++
                    looked = TimeSource.Monotonic.markNow()
                }
            } else {
                val isSomebodyThere = useSameSnapIn {
                    if (screen.someSupportsPresent()) {
                        true
                    } else if (screen.noSupportsPresent()) {
                        false
                    } else {
                        null
                    }
                }
                if (isSomebodyThere != null) {
                    loadedAt = TimeSource.Monotonic.markNow()
                    return isSomebodyThere
                }
                val since = tabsSince ?: TimeSource.Monotonic.markNow().also { tabsSince = it }
                if (isOnAnyTab && since.elapsedNow() >= TABS_FOR) return false
            }
            200.milliseconds.wait()
        }

        throw ScreenLostException("The support list did not load")
    }

    private companion object {
        val TAP_WAIT = 500.milliseconds
        val LOADING_TIMEOUT = 60.seconds

        /** After so long without the tabs, it is no fading any more */
        val COVERED_FOR = 1.5.seconds

        /** A list takes up to two seconds */
        val TABS_FOR = 4.seconds
        val REFRESH_COOLDOWN = 10.seconds
    }
}
