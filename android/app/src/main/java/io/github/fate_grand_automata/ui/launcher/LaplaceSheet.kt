package io.github.fate_grand_automata.ui.launcher

import androidx.annotation.StringRes
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.AnimationSpec
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.State
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.addOutline
import androidx.compose.ui.graphics.drawOutline
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipPath
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.painter.Painter
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.min
import androidx.compose.ui.unit.sp
import androidx.compose.ui.zIndex
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.runner.RunResult
import io.github.fate_grand_automata.ui.PreventRtl
import io.github.fate_grand_automata.ui.laplace.GlobeLook
import io.github.fate_grand_automata.ui.laplace.HexagonButton
import io.github.fate_grand_automata.ui.laplace.LaplaceIcons
import io.github.fate_grand_automata.ui.laplace.LaplaceLook
import io.github.fate_grand_automata.ui.laplace.LocalMotion
import io.github.fate_grand_automata.ui.laplace.NotchedShape
import io.github.fate_grand_automata.ui.laplace.Ornament
import io.github.fate_grand_automata.ui.laplace.gem
import io.github.fate_grand_automata.ui.laplace.moving
import io.github.fate_grand_automata.ui.laplace.stud
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * What Laplace can be asked to do.
 *
 * @param about what it does, if the title doesn't say enough
 * @param isTool whether that is only for one screen of the game, see [ScreenTool]
 */
enum class LaplaceRun(
    @StringRes val title: Int,
    @StringRes val about: Int?,
    val icon: ImageVector,
    val isTool: Boolean = false,
) {
    Summon(R.string.laplace_summon, null, LaplaceIcons.summon, isTool = true),
    Lottery(R.string.p_script_mode_lottery, null, LaplaceIcons.lottery, isTool = true),
    Presents(R.string.p_script_mode_gift_box, R.string.laplace_presents_about, LaplaceIcons.presents, isTool = true),
    Levels(R.string.laplace_levels, R.string.laplace_levels_about, LaplaceIcons.levels, isTool = true),
    Skills(R.string.laplace_skills, R.string.laplace_skills_about, LaplaceIcons.skills, isTool = true),
    Essences(R.string.laplace_essences, R.string.laplace_essences_about, LaplaceIcons.essences, isTool = true),
    Story(R.string.laplace_story, null, LaplaceIcons.story),
    Raise(R.string.laplace_raise, null, LaplaceIcons.levels),
    Quartz(R.string.laplace_quartz, null, LaplaceIcons.quartz),
    Interludes(R.string.laplace_interludes, null, LaplaceIcons.interludes),
    Daily(R.string.laplace_daily, null, LaplaceIcons.daily),
    Battle(R.string.laplace_battle, null, LaplaceIcons.battle),
    Farm(R.string.laplace_farm, null, LaplaceIcons.farm),
    Party(R.string.laplace_party, R.string.laplace_party_about, LaplaceIcons.party),
    Account(R.string.laplace_account, R.string.laplace_account_about, LaplaceIcons.account),
    ;

    companion object {
        /** Those that look for quests outside the main story */
        val quests = listOf(Raise, Quartz, Interludes, Daily)
    }
}

/**
 * How the sheet comes up: the rings of the globe swing into place, while the diamonds spread along its rim. All of it can be
 * used from the start.
 *
 * @param time in milliseconds. It is only read while something is drawn or placed.
 */
private class Entrance(private val time: State<Float>) {
    private fun part(from: Int, length: Int) =
        LaplaceLook.settles.transform(((time.value - from) / length).coerceIn(0f, 1f))

    val sheet get() = part(0, 200)

    /** How far the rings still have to turn. 1 = all of it */
    val turn get() = 1 - part(0, ENTERS_MS)

    /** @param steps from the diamond where all of them start */
    fun gem(steps: Int) = part(20 + 30 * steps, 320)
}

@Composable
private fun rememberEntrance(): Entrance {
    val moves = LocalMotion.current
    val time = remember { Animatable(if (moves) 0f else ENTERS_MS.toFloat()) }
    LaunchedEffect(time) { time.animateTo(ENTERS_MS.toFloat(), tween(ENTERS_MS, easing = LinearEasing)) }

    return remember { Entrance(time.asState()) }
}

/**
 * The sheet over the game: a globe with what Laplace can do around it, and a plate about the one that is [selected].
 *
 * @param runs what there is, from the top
 * @param onStart `null` if there is nothing to start
 * @param news what there is to say, whatever is selected
 * @param plate what stands between the title and the buttons
 */
@Composable
fun LaplaceSheet(
    runs: List<LaplaceRun>,
    selected: LaplaceRun,
    onSelect: (LaplaceRun) -> Unit,
    onCancel: () -> Unit,
    onStart: (() -> Unit)?,
    news: @Composable () -> Unit,
    plate: @Composable ColumnScope.() -> Unit,
) = PreventRtl {
    val entrance = rememberEntrance()

    OverTheGame(onCancel) { screenWidth, screenHeight ->
        val isUpright = screenHeight > screenWidth
        val width = min(screenWidth - 24.dp, 880.dp)
        val height = min(screenHeight - 20.dp, if (isUpright) 560.dp else 400.dp)

        Box(Modifier.size(width, height).sheet(entrance)) {
            if (isUpright) {
                UprightSheet(width, runs, selected, onSelect, entrance) {
                    Plate(selected, onCancel, onStart, news, plate)
                }
            } else {
                WideSheet(width, height, runs, selected, onSelect, entrance) {
                    Plate(selected, onCancel, onStart, news, plate)
                }
            }
        }
    }
}

/**
 * What a script tells when it has ended. A long message can be scrolled.
 *
 * @param onCopy `null` if there is nothing to copy
 */
@Composable
fun MessageSheet(title: String, message: String, onClose: () -> Unit, onCopy: (() -> Unit)? = null) =
    EndSheet(onClose, onCopy, title = { Title(title) }) { Message(message, LaplaceLook.ink) }

/**
 * How a run has ended, with what came of it in rows
 *
 * @param onCopy see [MessageSheet]
 */
@Composable
fun ResultSheet(result: RunResult, onClose: () -> Unit, onCopy: (() -> Unit)?, onShowAccount: () -> Unit) =
    EndSheet(onClose, onCopy, title = { Title(result.title, isSentence = true) }) {
        if (result.notes.isNotEmpty()) Message(result.notes, LaplaceLook.muted)
        result.rows.forEach { row ->
            Fact(
                row.name,
                if (row.isInApp) "${row.value} · ${stringResource(R.string.result_in_app)}" else row.value,
                row.share,
                onShowAccount.takeIf { row.isInApp },
            )
        }
    }

@Composable
private fun Message(text: String, color: Color) = Text(
    text.typeset(),
    color = color,
    style = BODY.copy(fontSize = 15.sp, lineHeight = 22.sp),
    modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
)

@Composable
private fun EndSheet(
    onClose: () -> Unit,
    onCopy: (() -> Unit)?,
    title: @Composable () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) = PreventRtl {
    val entrance = rememberEntrance()

    OverTheGame(onClose) { screenWidth, screenHeight ->
        Column(
            Modifier
                .width(min(screenWidth - 24.dp, 460.dp))
                .heightIn(max = min(screenHeight - 20.dp, 400.dp))
                .sheet(entrance)
                .drawBehind { drawPaper() }
                .padding(horizontal = PADDING, vertical = 16.dp),
        ) {
            title()
            Column(
                Modifier.weight(1f, fill = false).fillMaxWidth().scrolling(rememberScrollState()),
                content = content,
            )
            Buttons {
                onCopy?.let { QuietButton(stringResource(R.string.laplace_copy), it) }
                HexagonButton(
                    stringResource(android.R.string.ok),
                    LaplaceIcons.check,
                    enabled = true,
                    onClick = onClose,
                    modifier = Modifier.padding(start = 6.dp),
                )
            }
        }
    }
}

/**
 * The whole window, with a sheet in its middle. All on it gets as big as the screen lets it be, for which [sheet] gets the size
 * that is left. A tap beside the sheet closes it, as with every dialog.
 */
@Composable
private fun OverTheGame(onCancel: () -> Unit, sheet: @Composable (width: Dp, height: Dp) -> Unit) {
    BoxWithConstraints(
        contentAlignment = Alignment.Center,
        modifier = Modifier
            .fillMaxSize()
            .clickable(interactionSource = null, indication = null, onClick = onCancel)
            .safeDrawingPadding(),
    ) {
        val isUpright = maxHeight > maxWidth
        val scale = if (isUpright) 1f else minOf(maxHeight / 360.dp, maxWidth / 640.dp).coerceIn(.85f, 1.6f)
        val density = LocalDensity.current

        CompositionLocalProvider(
            LocalDensity provides Density(density.density * scale, density.fontScale.coerceAtMost(1.25f)),
        ) {
            sheet(maxWidth / scale, maxHeight / scale)
        }
    }
}

private fun Modifier.sheet(entrance: Entrance) = this
    .graphicsLayer {
        alpha = entrance.sheet
        scaleX = .96f + .04f * entrance.sheet
        scaleY = scaleX
    }
    // Nothing on the sheet closes it but its buttons
    .pointerInput(Unit) { detectTapGestures { } }

@Composable
private fun BoxScope.WideSheet(
    width: Dp,
    height: Dp,
    runs: List<LaplaceRun>,
    selected: LaplaceRun,
    onSelect: (LaplaceRun) -> Unit,
    entrance: Entrance,
    plate: @Composable ColumnScope.() -> Unit,
) {
    // The battle scripts of FGA have a list and many settings. The globe turns away for them.
    val isAside = selected == LaplaceRun.Farm
    val plateWidth = if (isAside) width * .72f else (width * .42f).coerceIn(236.dp, 330.dp)
    val names = if (isAside) 0.dp else 86.dp
    val radius = (height / 2 - 32.dp) / sin(44 * PI / 180).toFloat()
    val middleX by animateDpAsState(
        width - PADDING - plateWidth - names - 38.dp - radius,
        moving(MOVES_MS),
        label = "globe",
    )

    RunDial(
        DialPlace(DpOffset(middleX, height / 2), radius, isUpright = false),
        Modifier.size(middleX + radius + GEM / 2 + names, height),
        runs,
        selected,
        onSelect,
        hasNames = !isAside,
        entrance,
    )

    Column(
        Modifier
            .align(Alignment.CenterEnd)
            .fillMaxHeight()
            .padding(end = PADDING, top = 14.dp, bottom = 14.dp)
            .width(plateWidth),
        content = plate,
    )
}

/** On a phone that is held upright the globe hangs over the plate. */
@Composable
private fun UprightSheet(
    width: Dp,
    runs: List<LaplaceRun>,
    selected: LaplaceRun,
    onSelect: (LaplaceRun) -> Unit,
    entrance: Entrance,
    plate: @Composable ColumnScope.() -> Unit,
) {
    val radius = min(width * .6f, 260.dp)
    val front = 98.dp
    val height = front + GEM / 2 + 24.dp

    RunDial(
        DialPlace(DpOffset(width / 2, front - radius), radius, isUpright = true),
        Modifier.size(width, height),
        runs,
        selected,
        onSelect,
        hasNames = true,
        entrance,
    )
    Column(
        Modifier.fillMaxSize().padding(start = PADDING, top = height, end = PADDING, bottom = 14.dp),
        content = plate,
    )
}

/**
 * Where the globe is on the sheet.
 *
 * @param isUpright whether the run in front is below the middle of the globe, and not right of it
 */
private class DialPlace(val middle: DpOffset, val radius: Dp, val isUpright: Boolean) {
    /** Between two runs, in degrees */
    val step = if (isUpright) 22f else 16f

    /** How many steps from the front a run can no longer be seen */
    private val end = if (isUpright) 2.6f else 3.5f

    /** Where the front is, seen from the middle. 0 = right */
    val front = if (isUpright) 90f else 0f

    /** The angle of a run, [distance] steps after the one in front */
    fun angle(distance: Float) = front + distance * step * if (isUpright) -1 else 1

    fun isSeen(distance: Float) = abs(distance) < end

    fun alpha(distance: Float) = ((end - abs(distance)) / (end - 2).coerceAtLeast(1f)).coerceIn(0f, 1f)

    /** Side by side there is no room for the names of all */
    fun nameAlpha(distance: Float) = if (isUpright) (2 - abs(distance)).coerceIn(0f, 1f) else 1f
}

/**
 * The runs on the rim of the globe, which turns like a dial. After the last one comes the first again.
 *
 * @param count how many there are
 */
private class Dial(private val count: Int, start: Int) {
    /** The run in front. Between two of them while it turns, and it goes on after the last one */
    private val turned = Animatable(start.toFloat())

    val place get() = turned.value

    val front by derivedStateOf { turned.value.roundToInt().mod(count) }

    /** How many steps this one is after the front one, or before it if negative */
    fun distance(index: Int) = (index - turned.value + count / 2f).mod(count.toFloat()) - count / 2f

    suspend fun turnBy(steps: Float) = turned.snapTo(turned.value + steps)

    /** The shorter way */
    suspend fun turnTo(index: Int, how: AnimationSpec<Float>) {
        turned.animateTo((turned.value + distance(index)).roundToInt().toFloat(), how)
    }

    /** The run that comes to the front when it is let go. @param speed in steps per second */
    fun next(speed: Float) = (turned.value + (speed * .12f).coerceIn(-1.5f, 1.5f)).roundToInt().mod(count)
}

/** The paper of the sheet, the globe, and the runs around it. A run comes to the front by a tap, or when the dial is turned. */
@Composable
private fun RunDial(
    place: DialPlace,
    modifier: Modifier,
    runs: List<LaplaceRun>,
    selected: LaplaceRun,
    onSelect: (LaplaceRun) -> Unit,
    hasNames: Boolean,
    entrance: Entrance,
) {
    val dial = remember(runs) { Dial(runs.size, runs.indexOf(selected)) }
    val turns = moving<Float>(TURNS_MS)
    val scope = rememberCoroutineScope()
    val step = with(LocalDensity.current) { place.radius.toPx() } * place.step * PI.toFloat() / 180
    LaunchedEffect(dial, selected) { dial.turnTo(runs.indexOf(selected), turns) }

    Globe(place, { dial.place }) { entrance.turn }

    Box(
        modifier
            .draggable(
                rememberDraggableState { scope.launch { dial.turnBy(-it / step) } },
                if (place.isUpright) Orientation.Horizontal else Orientation.Vertical,
                onDragStopped = { speed ->
                    val next = dial.next(-speed / step)
                    onSelect(runs[next])
                    scope.launch { dial.turnTo(next, turns) }
                },
            )
            .selectableGroup(),
    ) {
        runs.forEachIndexed { i, run ->
            val isSeen by remember(dial, place.isUpright) { derivedStateOf { place.isSeen(dial.distance(i)) } }
            if (!isSeen) return@forEachIndexed

            RunGem(
                run,
                isSelected = run == selected,
                isInFront = i == dial.front,
                hasName = hasNames,
                onClick = { onSelect(run) },
                place = place,
                distance = { dial.distance(i) },
                arrival = { entrance.gem(abs(dial.distance(i)).roundToInt()) },
            )
        }
    }
}

/**
 * The paper, with the globe and its scale on one side
 *
 * @param turned how far the dial is turned, in steps
 * @param turn how far the rings are from their place, see [Entrance]
 */
@Composable
private fun Globe(place: DialPlace, turned: () -> Float, turn: () -> Float) {
    val look = GlobeLook.of(isSystemInDarkTheme())
    // From the back to the front, with the degrees that each one turns
    val globe = listOf(
        painterResource(R.drawable.laplace_wide_ring_back) to WIDE_TURN,
        painterResource(R.drawable.laplace_narrow_ring_back) to NARROW_TURN,
        painterResource(R.drawable.laplace_globe) to 0f,
        painterResource(R.drawable.laplace_narrow_ring_front) to NARROW_TURN,
        painterResource(R.drawable.laplace_wide_ring_front) to WIDE_TURN,
    )
    val ground = painterResource(R.drawable.laplace_ground)

    Canvas(Modifier.fillMaxSize()) {
        val middle = Offset(place.middle.x.toPx(), place.middle.y.toPx())
        val r = place.radius.toPx()
        val outline = Path().apply { addOutline(CORNERS.createOutline(size, layoutDirection, this@Canvas)) }
        val side = Path().apply {
            // Everything on this side of the rim
            addOval(circle(middle, r))
            if (!place.isUpright) addRect(Rect(0f, 0f, maxOf(middle.x, 0f), size.height))
        }

        drawPath(outline, LaplaceLook.paper)
        clipPath(outline) {
            clipPath(side) {
                val long = if (place.isUpright) size.width * 540 / 480 else size.height
                draw(ground, Offset.Zero, Size(maxOf(long * 480 / 540, middle.x + r), long))
                drawCircle(look.disc, r * .753f, middle, alpha = .92f)
                marks(middle, r - 7.dp.toPx(), place, turned(), look)
                drawCircle(LaplaceLook.gold, r * .753f, middle, alpha = .8f, style = Stroke(1.dp.toPx()))
                val size = r * 1.44f
                globe.forEach { (part, degrees) ->
                    rotate(degrees * turn(), middle) {
                        draw(part, middle - Offset(size / 2, size / 2), Size(size, size))
                    }
                }
                pointer(middle, r, place.front, look)
            }
            drawCircle(LaplaceLook.innerEdge, r + 4.dp.toPx(), middle, style = Stroke(.8.dp.toPx()))
            drawCircle(LaplaceLook.gold, r, middle, style = Stroke(2.2.dp.toPx()))
        }
        drawEdge()
    }
}

private fun DrawScope.drawPaper() {
    drawOutline(CORNERS.createOutline(size, layoutDirection, this), LaplaceLook.paper)
    drawEdge()
}

private fun DrawScope.drawEdge() {
    drawOutline(CORNERS.createOutline(size, layoutDirection, this), LaplaceLook.gold, style = Stroke(2.2.dp.toPx()))
    drawOutline(
        INNER_CORNERS.createOutline(size, layoutDirection, this),
        LaplaceLook.innerEdge,
        alpha = .8f,
        style = Stroke(.8.dp.toPx()),
    )
    val x = size.width * .74f
    stud(Offset(x, 0f), 5.dp.toPx())
    stud(Offset(x, size.height), 5.dp.toPx())
}

private fun DrawScope.draw(painter: Painter, at: Offset, size: Size) = translate(at.x, at.y) {
    with(painter) { draw(size) }
}

/** As on an instrument, from [radius] inwards. They turn with the dial, and every run has a long one */
private fun DrawScope.marks(middle: Offset, radius: Float, place: DialPlace, turned: Float, look: GlobeLook) {
    val between = place.step / 10
    val moved = place.angle(-turned.mod(1f))
    for (i in -40..40) {
        rotate(moved + i * between, middle) {
            val length = if (i % 5 == 0) 6.dp else 3.5.dp
            drawLine(
                look.marks,
                middle + Offset(radius, 0f),
                middle + Offset(radius - length.toPx(), 0f),
                .8.dp.toPx(),
                alpha = .5f,
            )
        }
    }
}

/** From the globe to the run in front */
private fun DrawScope.pointer(middle: Offset, radius: Float, angle: Float, look: GlobeLook) {
    val inner = radius * .753f
    val box = circle(middle, inner)
    drawArc(look.lit, angle - 11, 22f, false, box.topLeft, box.size, style = Stroke(2.6.dp.toPx()))
    rotate(angle, middle) {
        drawLine(look.lit, middle + Offset(inner, 0f), middle + Offset(radius, 0f), 1.2.dp.toPx())
    }
}

/**
 * @param isInFront while the dial turns this may be another one than the selected
 * @param distance steps from the front. It and [arrival] are only read while it is placed and drawn
 * @param arrival how much of its way it has made. The name comes at the end, when it does not cross the others
 */
@Composable
private fun RunGem(
    run: LaplaceRun,
    isSelected: Boolean,
    isInFront: Boolean,
    hasName: Boolean,
    onClick: () -> Unit,
    place: DialPlace,
    distance: () -> Float,
    arrival: () -> Float,
) {
    val look = GlobeLook.of(isSystemInDarkTheme())
    val title = stringResource(run.title)
    val middle = if (place.isUpright) NAME / 2 else GEM / 2
    val modifier = Modifier
        .zIndex(if (isInFront) 1f else 0f)
        .offset {
            val turn = place.angle(distance() * arrival()) * PI / 180
            IntOffset(
                (place.middle.x + place.radius * cos(turn).toFloat() - middle).toPx().roundToInt(),
                (place.middle.y + place.radius * sin(turn).toFloat() - GEM / 2).toPx().roundToInt(),
            )
        }
        .graphicsLayer { alpha = place.alpha(distance()) }
        .selectable(isSelected, interactionSource = null, indication = null, role = Role.Tab, onClick = onClick)
        .semantics { contentDescription = title }

    val diamond = @Composable {
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier.size(GEM).graphicsLayer {
                val away = abs(distance())
                scaleX = 1 - .2f * away.coerceAtMost(1f) - .06f * (away - 1).coerceAtLeast(0f)
                scaleY = scaleX
            },
        ) {
            Canvas(Modifier.fillMaxSize()) {
                if (isInFront) {
                    gem(LaplaceLook.gold, LaplaceLook.button)
                } else {
                    gem(LaplaceLook.silver, look.diamond, LaplaceLook.innerEdge)
                }
            }
            Icon(
                run.icon,
                contentDescription = null,
                tint = if (isInFront) LaplaceLook.onNight else look.icon,
                modifier = Modifier.size(GEM * .4f),
            )
        }
    }
    val name = @Composable {
        Text(
            title,
            color = if (isInFront) LaplaceLook.ink else LaplaceLook.muted,
            fontFamily = LaplaceLook.serif(),
            fontSize = if (isInFront) 16.sp else 14.sp,
            lineHeight = 17.sp,
            maxLines = if (place.isUpright) 1 else 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier
                .graphicsLayer { alpha = ((arrival() - .7f) / .3f).coerceIn(0f, 1f) * place.nameAlpha(distance()) }
                .widthIn(max = NAME),
        )
    }

    if (place.isUpright) {
        Column(modifier.width(NAME), horizontalAlignment = Alignment.CenterHorizontally) {
            diamond()
            name()
        }
    } else {
        Row(modifier, Arrangement.spacedBy(3.dp), Alignment.CenterVertically) {
            diamond()
            if (hasName) name()
        }
    }
}

/** What is written about the selected one, and the buttons below it */
@Composable
private fun ColumnScope.Plate(
    selected: LaplaceRun,
    onCancel: () -> Unit,
    onStart: (() -> Unit)?,
    news: @Composable () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    Title(stringResource(selected.title))
    news()

    Column(Modifier.weight(1f).fillMaxWidth(), content = content)

    Buttons {
        QuietButton(stringResource(android.R.string.cancel), onCancel)
        HexagonButton(
            stringResource(R.string.laplace_start),
            LaplaceIcons.play,
            enabled = onStart != null,
            onClick = { onStart?.invoke() },
            modifier = Modifier.padding(start = 6.dp),
        )
    }
}

/** @param isSentence it can be long, so it is smaller and goes on in the next line */
@Composable
private fun Title(text: String, isSentence: Boolean = false) {
    Text(
        text.typeset(),
        color = LaplaceLook.ink,
        fontFamily = LaplaceLook.serif(),
        // The lines get about as long as each other
        style = TextStyle(lineBreak = LineBreak.Heading.copy(wordBreak = LineBreak.WordBreak.Phrase)),
        fontSize = if (isSentence) 20.sp else 25.sp,
        lineHeight = if (isSentence) 27.sp else 32.sp,
        maxLines = if (isSentence) 4 else 1,
        overflow = TextOverflow.Ellipsis,
    )
    Ornament(Modifier.padding(top = 3.dp, bottom = 5.dp))
}

@Composable
private fun Buttons(content: @Composable RowScope.() -> Unit) = Row(
    verticalAlignment = Alignment.CenterVertically,
    horizontalArrangement = Arrangement.End,
    modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
    content = content,
)

@Composable
private fun QuietButton(text: String, onClick: () -> Unit) = Box(
    contentAlignment = Alignment.Center,
    modifier = Modifier
        .clickable(role = Role.Button, onClick = onClick)
        .heightIn(min = 46.dp)
        .padding(horizontal = 18.dp),
) {
    Text(text, color = LaplaceLook.muted, fontFamily = LaplaceLook.serif(), fontSize = 15.sp)
}

private fun circle(middle: Offset, radius: Float) = Rect(middle, radius)

private const val MOVES_MS = 220
private const val TURNS_MS = 260
private const val ENTERS_MS = 480
private const val WIDE_TURN = -100f
private const val NARROW_TURN = 70f
private val GEM = 54.dp
private val NAME = 84.dp
private val PADDING = 20.dp
private val CORNERS = NotchedShape(14.dp, 1.dp)
private val INNER_CORNERS = NotchedShape(14.dp, 5.dp)
