package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.fgagent.ScreenLostException
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels
import kotlin.time.Duration.Companion.milliseconds
import kotlin.time.Duration.Companion.seconds

/**
 * Eats an apple in the window that the game opens when there is too little AP for a quest.
 *
 * The first row of that window is Saint Quartz. So a row is only tapped if the name of the right apple can be read there, and
 * there is no picture of the name of Saint Quartz to look for.
 *
 * @param pictures the first word of every name, by the name of its kind in small letters, from a screen that is 720 pixels high
 * @param ok pictures of the button in the question that follows, see [RaiseButtons]
 * @param isShown whether the window is there
 */
class AppleWalk(
    private val screen: MenuScreen,
    pictures: Map<String, Pixels>,
    ok: List<Pixels>,
    private val isShown: () -> Boolean,
) {
    private val names = KINDS.associateWith { kind ->
        GrayImage.of(pictures.getValue(kind.name.lowercase())).let {
            it.resizeCubic((it.width * SAMPLE_SCALE).round(), (it.height * SAMPLE_SCALE).round())
        }
    }
    private val ok = ok.map { FgaPicture(it, MIN_OK) }

    /**
     * @param allowed what may be eaten, in the order in which it should be
     * @return what was eaten. `null` if the account has none of these
     */
    fun eat(allowed: List<RefillResourceEnum>): RefillResourceEnum? {
        for (kind in allowed) {
            require(kind in KINDS) { "$kind is never used for AP" }
            screen.tap(if (kind in AT_THE_END) LIST_END else LIST_START)
            screen.wait(AFTER_MOVE)
            val y = row(screen.look(), kind) ?: continue
            screen.tap(Point(ROW_X, y))
            val yes = waitForQuestion()
                ?: throw ScreenLostException("The game did not ask about the apple. Nothing more is tapped")

            screen.tap(yes.x, yes.y)
            repeat(LOOKS) {
                screen.wait(LOOK_WAIT)
                // The question covers the window
                if (findOk(screen.look()) == null && !isShown()) return kind
            }

            throw ScreenLostException("The apple was not eaten")
        }

        return null
    }

    /** The middle of the row, if there is one that is as bright as those that can be used */
    internal fun row(picture: MenuPicture, kind: RefillResourceEnum): Int? {
        val area = picture.crop(
            NAME_X.first + picture.stage.shift(Side.Middle),
            LIST.first,
            NAME_X.count(),
            LIST.count(),
        )
        val sample = names.getValue(kind)
        val match = sample.findFast(area)?.takeIf { it.score >= MIN_NAME } ?: return null
        val name = area.part(match.x, match.y, sample.width, sample.height).values.sortedArray()

        return (LIST.first + match.y + sample.height / 2 + TO_MIDDLE)
            .takeIf { name[(name.size * 0.95).toInt()] >= MIN_BRIGHT }
    }

    /** @return where to tap for one apple. The game asks how many it should be if more than one can be used, and begins with one. */
    private fun waitForQuestion(): Point? {
        repeat(LOOKS) {
            screen.wait(LOOK_WAIT)
            findOk(screen.look())?.let { return it }
        }

        return null
    }

    internal fun findOk(picture: MenuPicture) = ok.firstNotNullOfOrNull { it.findIn(picture, OK_X, OK_Y) }

    companion object {
        /** The small ones first, so that less of it is too much */
        val KINDS = RefillResourceEnum.entries - RefillResourceEnum.SQ

        private val AT_THE_END = listOf(RefillResourceEnum.Copper, RefillResourceEnum.Bronze)
        private const val SAMPLE_SCALE = 1.5

        /** The names of others score up to 0.78 */
        private const val MIN_NAME = 0.88
        private const val MIN_OK = 0.8

        /** 0..255, of the letters. Rows that can't be used have 95, others 235. */
        private const val MIN_BRIGHT = 180

        private val LIST = 165..830
        private val NAME_X = 670..860

        /** From the name of a row to its middle */
        private const val TO_MIDDLE = 48
        private const val ROW_X = 850

        /** On the scroll bar */
        private val LIST_START = Point(1522, 225)
        private val LIST_END = Point(1522, 780)
        private val OK_X = 1150..1330

        /** Its middle is at 842, and at 871 below the choice of how many */
        private val OK_Y = 790..925
        private val AFTER_MOVE = 1.seconds
        private val LOOK_WAIT = 500.milliseconds
        private const val LOOKS = 16
    }
}
