package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.fgagent.account.ScanReport
import kotlin.math.min

/** Our own button over the game, which pauses the run. During a run of the model it hangs at the upper edge, on a [RunLine]. */
interface RunButton {
    /** What the run is doing, to show it next to the button. `null` = there is no run that says it */
    var status: RunStatus?

    /** What is being read from the game right now, which is shown instead. `null` = nothing */
    var scan: ScanReport?
}

/**
 * @param wins battles that were won in this run
 * @param place how far the story is. `null` if this run isn't about the story, or nobody knows
 * @param party what goes into the battle that is about to start, during [RunActivity.Party]
 */
data class RunStatus(
    val activity: RunActivity,
    val wins: Int = 0,
    val place: StoryBattle.Place? = null,
    val party: PartyNews? = null,
)

/** Which party of the game goes, and why */
sealed interface PartyNews {
    /** From 1. `null` = the one that the game shows */
    val number: Int?

    /** It is only looked at, to choose a friend for it. */
    data class Looking(override val number: Int?) : PartyNews

    /** The best one would hardly be better. @param win how likely that is, 0 to 1 */
    data class Kept(override val number: Int, val win: Float) : PartyNews

    /**
     * @param before how likely the one of before would win. `null` if there was none
     * @param win `null` if the model doesn't say it
     */
    data class Changed(override val number: Int, val before: Float?, val win: Float?) : PartyNews

    /** Nobody changes it. @param win `null` if the battle isn't known, or the model doesn't say it */
    data class Fixed(override val number: Int?, val win: Float?) : PartyNews

    /** The chosen one could not be put into party [wanted], so this one goes, which was there before. */
    data class Instead(override val number: Int, val wanted: Int) : PartyNews
}

/** @param shape what the line has to look like then, as it may not cover what is read from this screen */
enum class RunActivity(val shape: RunLine.Shape) {
    /** Nothing was seen yet */
    Starting(RunLine.Shape.Folded),
    Battle(RunLine.Shape.Folded),

    /** The number of the party is told from the dots at the upper edge. */
    Party(RunLine.Shape.Slim),
    Support(RunLine.Shape.Open),
    Talk(RunLine.Shape.Open),
    Results(RunLine.Shape.Open),
    NextQuest(RunLine.Shape.Open),

    /** After a defeat: raising servants, farming and summoning. What there is of the currencies stands at the upper edge. */
    Comeback(RunLine.Shape.Slim),

    /** The same without a defeat */
    Raising(RunLine.Shape.Slim),

    /** After a battle that was won: raising servants, with the same at the upper edge */
    Growing(RunLine.Shape.Slim),

    /** At the missions, where it is the same */
    Rewards(RunLine.Shape.Slim),
    Account(RunLine.Shape.Flat),
}

/**
 * Where our line hangs at the upper edge of the game. On a phone longer than 16:9 the button on it stays at the same place for
 * the whole run: between the last enemy and the number of the wave, and left of the titles of the menus. `RunLineTest` checks
 * that everything that is read from the screen is still found with it.
 *
 * All sizes are in [UNITS]ths of the height of the screen.
 *
 * @param width of the screen, on its side
 */
class RunLine(private val width: Float) {
    /** @param isRound whether there is a round end around the button, which hangs down further than the line */
    enum class Shape(val height: Float, val isRound: Boolean) {
        /** Only the button, and if there is room the number of wins or how far the story is */
        Folded(30f, isRound = true),

        /** With what is going on, left of the button */
        Open(30f, isRound = true),

        /** The dialog for the order of a list begins just below. */
        Flat(30f, isRound = false),
        Slim(21f, isRound = false),
    }

    val isLong = width > WIDTH + 1

    /** Of the game. On a tablet it leaves bars above and below, and is smaller itself. */
    private val size = min(width / WIDTH, 1f)

    /** Left of the longest title, and of the place in front of it that has to be empty. Titles keep away from the camera. */
    private val inMenus = (if (isLong) width - TITLES_FROM_RIGHT else TITLES * size) - RADIUS

    /** The enemies are at the left end of the screen, and the number of the wave is at its right end. */
    private val inBattle =
        if (isLong) min(maxOf(inMenus, ENEMIES + RADIUS), width - WAVE_FROM_RIGHT - RADIUS) else BATTLE * size

    /** Of the button */
    fun center(shape: Shape) = if (shape == Shape.Folded) inBattle else inMenus

    /** Where the line begins */
    fun left(shape: Shape) = when {
        shape == Shape.Folded -> inBattle - RADIUS
        isLong -> 236f
        else -> 160 * size
    }

    fun right(shape: Shape, hasWins: Boolean) =
        center(shape) + if (shape == Shape.Folded && hasWins && hasRoomForWins) WINS else RADIUS

    /** In a battle, where they are on the other side of the button */
    val hasRoomForWins = isLong && inBattle + WINS <= width - WAVE_FROM_RIGHT

    companion object {
        const val UNITS = 540

        /** Of a screen of 16:9 */
        private const val WIDTH = 960f
        private const val TITLES = 581f
        private const val BATTLE = 619.5f

        /** On all that are longer */
        private const val TITLES_FROM_RIGHT = 443f
        private const val WAVE_FROM_RIGHT = 339f
        private const val ENEMIES = 640f

        /** Of the round end around the button, and how far below the edge its middle is */
        const val RADIUS = 31f
        const val MIDDLE = 20f

        /** From the middle of the button to the end of the wins */
        const val WINS = 84f

        /** While the run is paused, nothing is read. So there is room for buttons that are easy to hit. */
        const val PAUSED_HEIGHT = 54f
        const val PAUSED_RADIUS = 40f
        const val PAUSED_MIDDLE = 24f

        /** How far the light at the edges of the screen reaches into the game. Nothing may be read from there. */
        const val LIGHT = 5f

        /** At the edge itself. Android 12+ blocks touches to other apps below an overlay that is more opaque than this. */
        const val LIGHT_ALPHA = 0.8f
    }
}
