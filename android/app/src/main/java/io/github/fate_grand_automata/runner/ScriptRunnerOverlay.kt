package io.github.fate_grand_automata.runner

import android.annotation.SuppressLint
import android.app.Service
import android.graphics.PixelFormat
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.platform.ComposeView
import dagger.hilt.android.scopes.ServiceScoped
import io.github.fate_grand_automata.di.script.ScriptComponentBuilder
import io.github.fate_grand_automata.prefs.core.CompletedRunsHolder
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.ui.highlight.HighlightManager
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUI
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIAction
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIState
import io.github.fate_grand_automata.ui.runner.ScriptRunnerUIStateHolder
import io.github.fate_grand_automata.util.DisplayHelper
import io.github.fate_grand_automata.util.FakedComposeView
import io.github.fate_grand_automata.util.ScriptState
import io.github.fate_grand_automata.util.overlayType
import io.github.lib_automata.Location
import io.github.lib_automata.Region
import timber.log.Timber
import javax.inject.Inject
import kotlin.math.roundToInt

@ServiceScoped
class ScriptRunnerOverlay @Inject constructor(
    private val service: Service,
    private val display: DisplayHelper,
    private val windowManager: WindowManager,
    private val highlightManager: HighlightManager,
    private val prefsCore: PrefsCore,
    private val completedRunsHolder: CompletedRunsHolder,
    private val uiStateHolder: ScriptRunnerUIStateHolder,
    private val scriptManager: ScriptManager,
    private val screenshotServiceHolder: ScreenshotServiceHolder,
    private val scriptComponentBuilder: ScriptComponentBuilder,
    private val button: OverlayButton,
) {
    private val layout: ComposeView

    private val scriptCtrlBtnLayoutParams = WindowManager.LayoutParams().apply {
        type = overlayType
        format = PixelFormat.TRANSLUCENT
        flags =
            WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        width = WindowManager.LayoutParams.WRAP_CONTENT
        height = WindowManager.LayoutParams.WRAP_CONTENT
        @SuppressLint("RtlHardcoded")
        gravity = Gravity.LEFT or Gravity.TOP
        x = 0
        y = 0
        windowAnimations = android.R.style.Animation_Toast
    }

    init {
        require(service is ScriptRunnerService)

        layout = FakedComposeView(service) {
            // The button would cover the cards of the lists
            val isListMode = prefsCore.scriptMode.get() in listOf(ScriptModeEnum.AiAccount, ScriptModeEnum.AiParty)
            val isReading = (isListMode || button.isAside) && uiStateHolder.uiState != ScriptRunnerUIState.Idle
            LaunchedEffect(isReading) { if (isReading) stepAside() else stepBack() }

            ScriptRunnerUI(
                state = uiStateHolder.uiState,
                prefsCore = prefsCore,
                completedRuns = completedRunsHolder.completedRuns,
                updateState = { act(it) },
                isRecording = uiStateHolder.isRecording,
                enabled = uiStateHolder.isPlayButtonEnabled,
                onDrag = { x, y -> onDrag(x, y) },
                scan = button.scan,
                isLongScreen = isLongScreen,
                pixel = screenHeight / 1080f,
            )
        }.view

        // By default put the button on bottom-left corner
        val m = display.metrics
        scriptCtrlBtnLayoutParams.y = maxOf(m.widthPixels, m.heightPixels)
    }

    private fun setPlayBtnLocation(x: Int, y: Int) {
        val dragMaxLoc = getMaxBtnCoordinates()

        scriptCtrlBtnLayoutParams.x = x.coerceIn(0, dragMaxLoc.x)
        scriptCtrlBtnLayoutParams.y = y.coerceIn(0, dragMaxLoc.y)
    }

    private fun onDrag(x: Float, y: Float) {
        val targetX = scriptCtrlBtnLayoutParams.x + x.roundToInt()
        val targetY = scriptCtrlBtnLayoutParams.y + y.roundToInt()

        setPlayBtnLocation(targetX, targetY)

        windowManager.updateViewLayout(layout, scriptCtrlBtnLayoutParams)
    }

    /** Where the user had the button before [stepAside] */
    private var home: Location? = null

    /** The game has a button at the usual place, and the lists would be covered there. At the top, there is only a hint. */
    private fun stepAside() {
        home = Location(scriptCtrlBtnLayoutParams.x, scriptCtrlBtnLayoutParams.y)
        moveButton(Location(screenHeight * RunButton.asideX(isLongScreen) / 1080, 0))
    }

    private val screenHeight get() = display.metrics.let { minOf(it.widthPixels, it.heightPixels) }
    private val isLongScreen
        get() = display.metrics.let { maxOf(it.widthPixels, it.heightPixels) } * 9 > screenHeight * 16

    private fun stepBack() {
        home?.let(::moveButton)
        home = null
    }

    private fun moveButton(to: Location) {
        setPlayBtnLocation(to.x, to.y)
        if (shown) windowManager.updateViewLayout(layout, scriptCtrlBtnLayoutParams)
    }

    private fun restorePlayButtonLocation() {
        prefsCore.playBtnLocation.get().let { location ->
            // top-left corner is fallback value. ignore
            if (location != Location()) {
                setPlayBtnLocation(location.x, location.y)
            }
        }
    }

    private fun savePlayButtonLocation() {
        prefsCore.playBtnLocation.set(home ?: Location(scriptCtrlBtnLayoutParams.x, scriptCtrlBtnLayoutParams.y))
    }

    private var shown = false

    private val window = object : OverlayButton.Window {
        override val area
            get(): Region {
                val (x, y) = IntArray(2).also(layout::getLocationOnScreen)

                return Region(x, y, layout.width.coerceAtLeast(1), layout.height.coerceAtLeast(1))
            }

        override fun letTouchesThrough(isOn: Boolean) {
            layout.post {
                scriptCtrlBtnLayoutParams.run {
                    alpha = if (isOn) 0f else 1f
                    flags = if (isOn) {
                        flags or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                    } else {
                        flags and WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE.inv()
                    }
                }
                if (shown) windowManager.updateViewLayout(layout, scriptCtrlBtnLayoutParams)
            }
        }
    }

    fun show() {
        if (!shown && Settings.canDrawOverlays(service)) {
            restorePlayButtonLocation()

            highlightManager.show()

            try {
                windowManager.addView(layout, scriptCtrlBtnLayoutParams)
            } catch (e: Exception) {
                // The overlay permission can be revoked between the check above and this call,
                // and some ROMs reject the window for their own reasons. Either way it isn't
                // worth taking the service down over.
                Timber.e(e, "Failed to add the play button overlay")
                highlightManager.hide()
                return
            }

            shown = true
            button.window = window
        }
    }

    fun hide() {
        if (shown) {
            savePlayButtonLocation()

            // Don't gate this on canDrawOverlays: if the user revokes the permission while
            // the overlay is up, we still have to take the views down or they leak.
            runCatching { windowManager.removeView(layout) }
                .onFailure { Timber.w(it, "Failed to remove the play button overlay") }
            highlightManager.hide()

            shown = false
            button.window = null
        }
    }

    /**
     * Returns the maximum values of (X, Y) coordinates the [layout] can take.
     */
    private fun getMaxBtnCoordinates(): Location {
        val m = display.metrics

        val x = m.widthPixels - layout.measuredWidth
        val y = m.heightPixels - layout.measuredHeight

        return Location(x, y)
    }

    private fun act(action: ScriptRunnerUIAction) {
        when (action) {
            ScriptRunnerUIAction.Pause, ScriptRunnerUIAction.Resume -> {
                scriptManager.pause(ScriptManager.PauseAction.Toggle)
            }

            ScriptRunnerUIAction.Start -> {
                if (scriptManager.scriptState is ScriptState.Stopped) {
                    screenshotServiceHolder.screenshotService?.let {
                        scriptManager.startScript(service, it, scriptComponentBuilder)
                    }
                }
            }

            ScriptRunnerUIAction.Stop -> {
                if (scriptManager.scriptState is ScriptState.Started) {
                    scriptManager.stopScript()
                }
            }

            is ScriptRunnerUIAction.Status -> {
                scriptManager.showStatus(action.status)
            }
        }
    }
}
