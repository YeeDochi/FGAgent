package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.IFgoAutomataApi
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
    api: IFgoAutomataApi,
    private val files: AiFiles,
    private val hud: BattleHudReader,
    private val screen: SupportScreen,
    private val connectionRetry: ConnectionRetry,
) : IFgoAutomataApi by api,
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
            digits = images.loadPictures("list_digits").mapValues { (_, picture) -> picture.use(Pattern::pixels) },
            setupButton = images[Images.SupportConfirmSetupButton].pixels(),
            guestMark = images[Images.Guest].pixels(),
            allIcon = images[Images.SupportAll].pixels(),
            extraIcon = images[Images.SupportExtra].pixels(),
            findServant = files.tables::find,
        )
    }

    private var loadedAt = TimeSource.Monotonic.markNow()

    override fun open(tab: SupportClass): Boolean {
        waitUntilLoaded()
        layout.tab(tab, reader.hasStoryTabs(hud.screenshot(), layout)).click()
        TAP_WAIT.wait()
        if (!waitUntilLoaded()) return false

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

    /** @return `false` if nobody is in the list */
    private fun waitUntilLoaded(): Boolean {
        val start = TimeSource.Monotonic.markNow()
        while (start.elapsedNow() < LOADING_TIMEOUT) {
            if (connectionRetry.needsToRetry()) {
                connectionRetry.retry()
            } else if (reader.areTabsVisible(hud.screenshot(), layout)) {
                // Otherwise a dialog covers the list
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
            }
            200.milliseconds.wait()
        }

        throw ScreenLostException("The support list did not load")
    }

    private companion object {
        val TAP_WAIT = 500.milliseconds
        val LOADING_TIMEOUT = 60.seconds
        val REFRESH_COOLDOWN = 10.seconds
    }
}
