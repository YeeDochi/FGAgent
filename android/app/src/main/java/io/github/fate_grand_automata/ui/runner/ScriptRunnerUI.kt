package io.github.fate_grand_automata.ui.runner

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.RunButton
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.fate_grand_automata.ui.FGATheme
import io.github.fate_grand_automata.ui.prefs.remember
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.StateFlow
import kotlin.time.Duration.Companion.milliseconds

@Composable
fun ScriptRunnerUI(
    state: ScriptRunnerUIState,
    prefsCore: PrefsCore,
    completedRuns: StateFlow<Int>,
    updateState: (ScriptRunnerUIAction) -> Unit,
    onDrag: (Float, Float) -> Unit,
    enabled: Boolean,
    isRecording: Boolean,
    scan: ScanReport? = null,
    isLongScreen: Boolean = false,
    pixel: Float = 1f,
) {
    val hidePlayButton by prefsCore.hidePlayButton.remember()
    val script by prefsCore.scriptMode.remember()

    val completedRunsCount by completedRuns.collectAsState()

    FGATheme(
        darkTheme = true,
        background = Color.Transparent,
    ) {
        Row(
            modifier = Modifier
                .padding(5.dp),
        ) {
            val dragModifier = Modifier
                .pointerInput(Unit) {
                    detectDragGestures { change, dragAmount ->
                        change.consume()
                        onDrag(dragAmount.x, dragAmount.y)
                    }
                }

            Surface(
                color = when (state) {
                    ScriptRunnerUIState.Running ->
                        MaterialTheme.colorScheme.surface.copy(
                            alpha = if (hidePlayButton && script == ScriptModeEnum.Battle) 0f else 0.5f,
                        )

                    else -> MaterialTheme.colorScheme.surface
                },
                contentColor = when (state) {
                    ScriptRunnerUIState.Running -> {
                        val color = if (isRecording) MaterialTheme.colorScheme.error else Color.White
                        color.copy(
                            alpha = if (hidePlayButton && script == ScriptModeEnum.Battle) 0f else 0.5f,
                        )
                    }

                    else -> Color.White
                },
                tonalElevation = 5.dp,
                shape = CircleShape,
                onClick = {
                    val action = when (state) {
                        ScriptRunnerUIState.Idle -> ScriptRunnerUIAction.Start
                        is ScriptRunnerUIState.Paused -> ScriptRunnerUIAction.Resume
                        ScriptRunnerUIState.Running -> ScriptRunnerUIAction.Pause
                    }

                    updateState(action)
                },
                enabled = enabled,
                modifier = dragModifier,
            ) {
                BadgedBox(
                    badge = {
                        if (script == ScriptModeEnum.Battle && state == ScriptRunnerUIState.Running) {
                            Badge(
                                containerColor = Color.Transparent,
                                contentColor = Color(0xFFA6EEFF),
                                modifier = Modifier.offset(x = 8.dp),
                            ) {
                                Text(
                                    text = "$completedRunsCount",
                                    maxLines = 1,
                                )
                            }
                        }
                    },
                    modifier = Modifier.padding(18.dp, 10.dp),
                ) {
                    Icon(
                        painter = when (state) {
                            ScriptRunnerUIState.Idle, is ScriptRunnerUIState.Paused -> painterResource(
                                R.drawable.ic_play,
                            )

                            ScriptRunnerUIState.Running -> painterResource(R.drawable.ic_pause)
                        },
                        contentDescription = when (state) {
                            ScriptRunnerUIState.Idle -> "start"
                            is ScriptRunnerUIState.Paused -> "resume"
                            ScriptRunnerUIState.Running -> "pause"
                        },
                    )
                }
            }

            AnimatedVisibility(
                state is ScriptRunnerUIState.Paused,
                enter = fadeIn() + slideInHorizontally(),
                exit = fadeOut() + slideOutHorizontally(),
                modifier = Modifier
                    .offset(x = (-18).dp)
                    .zIndex(-1f),
            ) {
                Row {
                    val shape = RoundedCornerShape(0, 50, 50, 0)

                    Surface(
                        color = Color(0xFFCF6679),
                        contentColor = Color.White,
                        shape = shape,
                        onClick = { updateState(ScriptRunnerUIAction.Stop) },
                        modifier = dragModifier,
                    ) {
                        Icon(
                            painterResource(R.drawable.ic_stop),
                            contentDescription = "stop",
                            modifier = Modifier
                                .padding(18.dp, 10.dp)
                                .padding(start = 8.dp),
                        )
                    }

                    state.let {
                        if (it is ScriptRunnerUIState.Paused && it.pausedStatus != null) {
                            Surface(
                                color = MaterialTheme.colorScheme.secondary,
                                contentColor = MaterialTheme.colorScheme.onSecondary,
                                tonalElevation = 5.dp,
                                shape = shape,
                                onClick = { updateState(ScriptRunnerUIAction.Status(it.pausedStatus)) },
                                modifier = dragModifier
                                    .offset(x = (-18).dp)
                                    .zIndex(-2f),
                            ) {
                                Icon(
                                    painterResource(R.drawable.ic_info),
                                    contentDescription = "status",
                                    modifier = Modifier
                                        .padding(18.dp, 10.dp)
                                        .padding(start = 8.dp),
                                )
                            }
                        }
                    }
                }
            }

            scan?.let { ScanLabel(it, isLongScreen, pixel) }
        }
    }
}

/**
 * How far the reading of the account is. It is one line at the upper edge of the screen, because the titles of the menus and
 * the lists below it are read from the same screen.
 *
 * @param pixel how large a pixel of a screen with a height of 1080 is here
 */
@Composable
private fun ScanLabel(scan: ScanReport, isLongScreen: Boolean, pixel: Float) {
    // The clock goes on while nothing else changes, so that everybody sees that the app is alive
    val text by produceState(scan.text(!isLongScreen), scan, isLongScreen) {
        while (true) {
            value = scan.text(!isLongScreen)
            delay(500.milliseconds)
        }
    }
    val share = remember(text) { scan.share ?: 0.0 }

    with(LocalDensity.current) {
        Text(
            text = text,
            color = Color.White,
            fontSize = (RunButton.LINE_TEXT * pixel).toSp(),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier
                .offset(y = (-5).dp)
                .padding(start = 4.dp)
                .widthIn(max = (RunButton.lineWidth(isLongScreen) * pixel).toDp())
                .height((RunButton.LINE_HEIGHT * pixel).toDp())
                .clip(RoundedCornerShape(bottomStart = 8.dp, bottomEnd = 8.dp))
                .background(Color(0xE6101828))
                .drawBehind { drawRect(Color(0xFF2F6FB0), size = size.copy(width = size.width * share.toFloat())) }
                .padding(horizontal = (16 * pixel).toDp())
                .wrapContentHeight(),
        )
    }
}
