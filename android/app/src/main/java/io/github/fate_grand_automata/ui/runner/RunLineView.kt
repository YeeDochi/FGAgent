package io.github.fate_grand_automata.ui.runner

import android.os.SystemClock
import androidx.annotation.StringRes
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.scripts.fgagent.PartyNews
import io.github.fate_grand_automata.scripts.fgagent.RunActivity
import io.github.fate_grand_automata.scripts.fgagent.RunLine
import io.github.fate_grand_automata.scripts.fgagent.RunStatus
import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import io.github.fate_grand_automata.ui.laplace.LaplaceIcons
import io.github.fate_grand_automata.ui.laplace.LaplaceLook
import io.github.fate_grand_automata.ui.laplace.LocalMotion
import io.github.fate_grand_automata.ui.laplace.gem
import io.github.fate_grand_automata.ui.laplace.stud
import kotlinx.coroutines.delay
import kotlin.math.PI
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.time.Duration.Companion.milliseconds

/** What our line shows, and which part of the upper edge of the game it takes. See [RunLine] for the units. */
class RunLineState(
    private val line: RunLine,
    val status: RunStatus,
    val scan: ScanReport?,
    private val state: ScriptRunnerUIState,
) {
    val isPaused get() = state is ScriptRunnerUIState.Paused
    val problem get() = (state as? ScriptRunnerUIState.Paused)?.pausedStatus
    val shape get() = status.activity.shape

    /** During the story, how far that is says more than the wins. */
    val hasCount
        get() = (status.wins > 0 || status.place != null) && (shape != RunLine.Shape.Folded || line.hasRoomForWins)
    val isLong get() = line.isLong
    val isFolded get() = !isPaused && shape == RunLine.Shape.Folded

    val left get() = line.left(if (isPaused) RunLine.Shape.Open else shape)
    val center get() = line.center(shape)
    val right get() = if (isPaused) center + RunLine.PAUSED_RADIUS else line.right(shape, hasCount)

    val height
        get() = when {
            isPaused -> RunLine.PAUSED_MIDDLE + RunLine.PAUSED_RADIUS
            shape.isRound -> RunLine.MIDDLE + RunLine.RADIUS
            else -> shape.height
        }
}

/**
 * The line that hangs at the upper edge during a run of the model. It is always dark, because the screen below it is read.
 *
 * @param unit how many pixels one unit of [RunLine] is. Everything here is measured in it, whatever letters the user has.
 */
@Composable
fun RunLineView(
    line: RunLineState,
    unit: Float,
    enabled: Boolean,
    isRecording: Boolean,
    updateState: (ScriptRunnerUIAction) -> Unit,
) = CompositionLocalProvider(LocalDensity provides Density(unit, fontScale = 1f)) {
    val middle = (line.center - line.left).dp

    // It unfolds from the button and never covers more on the way than in the end. But it folds up at once, as what was below
    // it is read right after that.
    val moves = LocalMotion.current
    val unfolded = remember(line.isFolded) { Animatable(if (line.isFolded || !moves) 1f else 0f) }
    LaunchedEffect(unfolded) { unfolded.animateTo(1f, tween(UNFOLDS_MS, easing = LaplaceLook.settles)) }
    val seat = middle - (if (line.isPaused) RunLine.PAUSED_RADIUS else RunLine.RADIUS).dp
    val start = { seat * (1 - unfolded.value) }

    Box(Modifier.size((line.right - line.left).dp, line.height.dp)) {
        when {
            line.isPaused -> {
                Ground(start, middle, RunLine.PAUSED_HEIGHT, RunLine.PAUSED_MIDDLE, RunLine.PAUSED_RADIUS)
                Uncovered(start) { Paused(line, updateState) }
                PauseButton(isPaused = true, enabled, Color.White, updateState, Modifier.offset(x = middle - 40.dp))
            }

            line.isFolded -> {
                Ground(start, middle, line.shape.height, RunLine.MIDDLE, RunLine.RADIUS)
                Spinner(middle)
                if (line.hasCount) Count(line.status, Modifier.align(Alignment.TopEnd).padding(end = 13.dp))
            }

            else -> {
                if (line.shape.isRound) {
                    Ground(start, middle, line.shape.height, RunLine.MIDDLE, RunLine.RADIUS)
                    Spinner(middle)
                } else {
                    Ground(start, middle, line.shape.height)
                }
                Uncovered(start) {
                    if (line.scan != null && line.shape == RunLine.Shape.Flat) Scan(line.scan, line) else Activity(line)
                }
            }
        }

        if (!line.isPaused) {
            val color = if (isRecording) RECORDING else Color.White
            PauseButton(isPaused = false, enabled, color, updateState, Modifier.offset(x = middle - 31.dp), line.shape)
        }
    }
}

/** What lies on the line, as far as it has unfolded */
@Composable
private fun Uncovered(start: () -> Dp, content: @Composable () -> Unit) = Box(
    Modifier.fillMaxSize().drawWithContent { clipRect(left = start().toPx()) { this@drawWithContent.drawContent() } },
) { content() }

/**
 * @param start its left end
 * @param middle and [radius] of the round end, which has its centre at [centerX]. 0 = there is none
 */
@Composable
private fun Ground(start: () -> Dp, centerX: Dp, height: Float, middle: Float = 0f, radius: Float = 0f) =
    Canvas(Modifier.fillMaxSize()) {
        val edge = EDGE.dp.toPx() / 2
        val seat = maxOf(radius.dp.toPx() - edge, 0f)
        val left = start().toPx() + edge
        val shape = hanging(
            // There is no room for the curves of a band that is shorter
            left = if (radius > 0 && centerX.toPx() - seat - left < BAND.dp.toPx()) centerX.toPx() - seat else left,
            right = size.width - edge,
            height = height.dp.toPx() - edge,
            middle = Offset(centerX.toPx(), middle.dp.toPx()),
            radius = seat,
            curve = CURVE.dp.toPx(),
        )
        drawPath(shape, LaplaceLook.night)
        drawPath(shape, LaplaceLook.gold, style = Stroke(2 * edge))
    }

/**
 * A band at the upper edge that is as wide as [left] and [right] say, with a round seat around [middle]. Where the band is not
 * wider than the seat, only the seat is there. The path is open at the edge.
 */
private fun hanging(left: Float, right: Float, height: Float, middle: Offset, radius: Float, curve: Float) =
    Path().apply {
        val corner = curve * .8f
        // How far from the middle the band turns into the seat, and how far the seat reaches at the edge
        val low = height + curve - middle.y
        val turn = sqrt(maxOf((radius + curve) * (radius + curve) - low * low, 0f))
        val top = sqrt(maxOf(radius * radius - middle.y * middle.y, 0f))
        val slope = degrees(atan2(low, turn))
        fun around(center: Offset, radius: Float, start: Float, sweep: Float) =
            arcTo(Rect(center, radius), start, sweep, false)

        if (radius > 0 && middle.x - left <= radius + 1) {
            moveTo(middle.x - top, 0f)
        } else {
            moveTo(left, 0f)
            lineTo(left, height - corner)
            around(Offset(left + corner, height - corner), corner, 180f, -90f)
        }
        if (radius > 0) {
            val rim = degrees(asin(middle.y / radius))
            val start = if (middle.x - left <= radius + 1) 180 + rim else 180 - slope
            val isLast = right - middle.x <= radius + 1
            val end = if (isLast) -rim else slope
            if (start < 180) around(Offset(middle.x - turn, height + curve), curve, -90f, 90 - slope)
            around(middle, radius, start, end - start)
            if (isLast) return@apply
            around(Offset(middle.x + turn, height + curve), curve, slope - 180, 90 - slope)
        }
        lineTo(right - corner, height)
        around(Offset(right - corner, height - corner), corner, 90f, -90f)
        lineTo(right, 0f)
    }

/**
 * A light that goes around the button for as long as the run does. It takes no more steps than the game itself, however fast
 * the screen is, and what was drawn is only turned for them. Without motion it is a ring that is lit all around.
 */
@Composable
private fun Spinner(centerX: Dp) {
    val moves = LocalMotion.current
    val turn = remember { mutableFloatStateOf(0f) }
    if (moves) {
        LaunchedEffect(turn) {
            while (true) {
                turn.floatValue = SystemClock.uptimeMillis() % TURNS_MS * 360f / TURNS_MS
                delay(STEP)
            }
        }
    }

    Canvas(
        Modifier
            .offset(x = centerX - SPINNER.dp, y = (RunLine.MIDDLE - SPINNER).dp)
            .size((2 * SPINNER).dp)
            .graphicsLayer { rotationZ = turn.floatValue },
    ) {
        val width = 2.8.dp.toPx()
        val radius = size.width / 2 - width
        val box = Rect(center, radius)
        drawCircle(LaplaceLook.unlit, radius, style = Stroke(1.3.dp.toPx()))
        if (moves) {
            val tail = Brush.sweepGradient(
                0f to LaplaceLook.lit.copy(alpha = 0f),
                TAIL / 360 to LaplaceLook.lit,
                center = center,
            )
            drawArc(tail, 0f, TAIL, false, box.topLeft, box.size, style = Stroke(width))
            val end = TAIL * PI / 180
            val head = center + Offset(cos(end).toFloat(), sin(end).toFloat()) * radius
            drawCircle(LaplaceLook.lit, width * .8f, head)
        } else {
            drawCircle(LaplaceLook.lit, radius, style = Stroke(width))
        }
    }
}

@Composable
private fun PauseButton(
    isPaused: Boolean,
    enabled: Boolean,
    color: Color,
    updateState: (ScriptRunnerUIAction) -> Unit,
    modifier: Modifier,
    shape: RunLine.Shape = RunLine.Shape.Open,
) {
    val description = if (isPaused) "resume" else "pause"
    val area = if (isPaused) {
        Modifier.size(
            80.dp,
            64.dp,
        )
    } else {
        Modifier.size(62.dp, if (shape.isRound) 51.dp else shape.height.dp)
    }
    val middle = if (isPaused) RunLine.PAUSED_MIDDLE else RunLine.MIDDLE

    Box(
        contentAlignment = if (shape.isRound) Alignment.TopCenter else Alignment.Center,
        modifier = modifier
            .then(area)
            .clickable(enabled = enabled, onClickLabel = description, role = Role.Button) {
                updateState(if (isPaused) ScriptRunnerUIAction.Resume else ScriptRunnerUIAction.Pause)
            },
    ) {
        if (isPaused) {
            Canvas(Modifier.offset(y = 1.dp).size(46.dp)) { gem(LaplaceLook.gold, LaplaceLook.button) }
        }
        val size = if (shape.isRound) 20.dp else 17.dp
        Icon(
            if (isPaused) LaplaceIcons.play else LaplaceIcons.pause,
            contentDescription = description,
            tint = color,
            modifier = Modifier.offset(y = if (shape.isRound) middle.dp - size / 2 else 0.dp).size(size),
        )
    }
}

/** How much of the chapter is over, or how many battles were won */
@Composable
private fun RunStatus.count(hasChapter: Boolean) = place?.let {
    val share = "${(it.share * 100).toInt()}%"

    if (hasChapter) "${it.chapter} $share" else share
} ?: stringResource(R.string.run_wins, wins)

@Composable
private fun Count(status: RunStatus, modifier: Modifier = Modifier) = Row(
    verticalAlignment = Alignment.CenterVertically,
    modifier = modifier.height(29.dp),
) {
    Text(
        status.count(hasChapter = false),
        color = LaplaceLook.onNight,
        fontFamily = LaplaceLook.serif(),
        fontSize = 15.sp,
        maxLines = 1,
    )
}

/** What the run is doing now, and below that how much of the chapter is over */
@Composable
private fun Activity(line: RunLineState) {
    val place = line.status.place?.takeIf { line.shape != RunLine.Shape.Slim }
    if (place != null) Ticks(place.share, line)

    ActivityRow(
        line,
        height = if (place != null) TICKS_FROM else line.shape.height - 1,
        size = if (line.shape == RunLine.Shape.Slim || place != null) 13.5.sp else 15.sp,
    )
}

@Composable
private fun ActivityRow(line: RunLineState, height: Float, size: TextUnit) = Row(
    verticalAlignment = Alignment.CenterVertically,
    horizontalArrangement = Arrangement.spacedBy(9.dp),
    modifier = Modifier
        .fillMaxWidth()
        .height(height.dp)
        .padding(start = 11.dp, end = (line.right - line.center + BEFORE_BUTTON).dp),
) {
    Stud()
    Text(
        line.status.party?.text() ?: stringResource(line.status.activity.text),
        color = LaplaceLook.onNight,
        fontSize = size,
        fontWeight = FontWeight.SemiBold,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier.weight(1f),
    )
    if (line.hasCount) {
        Text(
            line.status.count(hasChapter = true),
            color = LaplaceLook.onNight,
            fontFamily = LaplaceLook.serif(),
            fontSize = size,
            maxLines = 1,
        )
    }
}

/** How far the reading of the account is */
@Composable
private fun Scan(scan: ScanReport, line: RunLineState) {
    // The clock goes on while nothing else changes, so that everybody sees that the app is alive
    val text by produceState(scan.text(!line.isLong), scan, line.isLong) {
        while (true) {
            value = scan.text(!line.isLong)
            delay(500.milliseconds)
        }
    }
    val share = remember(text) { scan.share ?: 0.0 }
    val end = (line.right - line.center + BEFORE_BUTTON).dp

    Text(
        text,
        color = LaplaceLook.onNight,
        fontSize = 13.5.sp,
        lineHeight = 16.sp,
        fontWeight = FontWeight.SemiBold,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
        modifier = Modifier.padding(start = 14.dp, end = end, top = 2.dp),
    )
    Ticks(share, line)
}

/** A scale at the lower edge of the line, up to the button */
@Composable
private fun Ticks(share: Double, line: RunLineState) = Canvas(
    Modifier.fillMaxSize().padding(start = 14.dp, end = (line.right - line.center + BEFORE_BUTTON).dp),
) {
    val step = 5.dp.toPx()
    val count = (size.width / step).toInt()
    for (i in 0..count) {
        val isDone = i < share * count
        drawLine(
            if (isDone) LaplaceLook.lit else LaplaceLook.unlit,
            Offset(i * step, (TICKS_FROM + if (isDone) 0 else 1).dp.toPx()),
            Offset(i * step, 26.dp.toPx()),
            (if (isDone) 1.7f else 1.2f).dp.toPx(),
        )
    }
}

@Composable
private fun Paused(line: RunLineState, updateState: (ScriptRunnerUIAction) -> Unit) = Row(
    verticalAlignment = Alignment.CenterVertically,
    modifier = Modifier
        .fillMaxWidth()
        .height((RunLine.PAUSED_HEIGHT - 1).dp)
        .padding(start = 13.dp, end = (2 * RunLine.PAUSED_RADIUS + 2).dp),
) {
    Stud()
    Text(
        stringResource(R.string.run_paused),
        color = LaplaceLook.onNight,
        fontFamily = LaplaceLook.serif(),
        fontSize = 17.sp,
        maxLines = 1,
        modifier = Modifier.weight(1f).padding(start = 9.dp),
    )
    line.problem?.let {
        LineButton(R.string.run_status, LaplaceIcons.log) { updateState(ScriptRunnerUIAction.Status(it)) }
        Stud()
    }
    LineButton(R.string.run_stop, LaplaceIcons.stop) { updateState(ScriptRunnerUIAction.Stop) }
}

@Composable
private fun LineButton(@StringRes text: Int, icon: ImageVector, onClick: () -> Unit) = Row(
    verticalAlignment = Alignment.CenterVertically,
    horizontalArrangement = Arrangement.spacedBy(6.dp),
    modifier = Modifier
        .clickable(role = Role.Button, onClick = onClick)
        .height((RunLine.PAUSED_HEIGHT - 1).dp)
        .padding(horizontal = 18.dp),
) {
    Icon(icon, contentDescription = null, tint = LaplaceLook.onNight, modifier = Modifier.size(20.dp))
    Text(
        stringResource(text),
        color = LaplaceLook.onNight,
        fontSize = 16.sp,
        fontWeight = FontWeight.SemiBold,
        maxLines = 1,
    )
}

@Composable
private fun Stud() = Canvas(Modifier.size(7.dp)) { stud(center, size.width / 2) }

@Composable
private fun PartyNews.text(): String {
    fun percent(win: Float) = "${(100 * win).roundToInt()}%"
    val name = number?.let { stringResource(R.string.run_party_number, it) } ?: stringResource(R.string.run_party_shown)

    return when (this) {
        is PartyNews.Looking -> stringResource(R.string.run_party_looking, name)

        is PartyNews.Kept -> stringResource(R.string.run_party_kept, name, percent(win))

        is PartyNews.Changed -> win?.let {
            stringResource(
                R.string.run_party_changed_win,
                name,
                listOfNotNull(before, it).joinToString("→", transform = ::percent),
            )
        } ?: stringResource(R.string.run_party_changed, name)

        is PartyNews.Fixed -> win?.let { stringResource(R.string.run_party_fixed_win, name, percent(it)) }
            ?: stringResource(R.string.run_party_fixed, name)

        is PartyNews.Instead -> stringResource(R.string.run_party_instead, wanted, name)
    }
}

private val RunActivity.text
    @StringRes get() = when (this) {
        RunActivity.Starting -> R.string.run_starting
        RunActivity.Battle -> R.string.run_battle
        RunActivity.Party -> R.string.run_party
        RunActivity.Support -> R.string.run_support
        RunActivity.Talk -> R.string.run_talk
        RunActivity.Results -> R.string.run_results
        RunActivity.NextQuest -> R.string.run_next
        RunActivity.Comeback -> R.string.run_comeback
        RunActivity.Raising -> R.string.run_raising
        RunActivity.Growing -> R.string.run_growing
        RunActivity.Rewards -> R.string.run_rewards
        RunActivity.Account -> R.string.run_account
    }

private fun degrees(angle: Float) = (angle * 180 / PI).toFloat()

private val RECORDING = Color(0xFFFFB4AB)

/** How thick the edge of the line is, and how wide the curve between it and its round end */
private const val EDGE = 1.4f
private const val CURVE = 10f

/** The shortest band that can have these curves */
private const val BAND = 16f

private const val UNFOLDS_MS = 240

/** How far the [Spinner] reaches from the middle of the button, how long its tail is, and how long it takes for a turn */
private const val SPINNER = 27.3f
private const val TAIL = 150f
private const val TURNS_MS = 1400L
private val STEP = 33.milliseconds

/** How far below the edge the [Ticks] begin */
private const val TICKS_FROM = 21f

/** The room between a text and the middle of the button */
private const val BEFORE_BUTTON = 40f
