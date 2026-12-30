package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.hud.mean
import io.github.fate_grand_automata.scripts.hud.round
import io.github.lib_automata.Pixels

/**
 * Words in the middle of a screen, which can be a little higher or lower.
 *
 * @param picture of them, from a screen that is 720 pixels high
 * @param xs where to look, and [ys]
 */
internal class MenuLabel(
    picture: Pixels,
    private val xs: IntRange,
    private val ys: IntRange,
    private val minScore: Double,
) {
    private val sample = GrayImage.of(picture).let {
        it.resizeCubic((it.width * SAMPLE_SCALE).round(), (it.height * SAMPLE_SCALE).round())
    }

    /** @param x and [y] its middle, from the left end of the screen. @param isCovered whether it lies under a dialog */
    class Place(val x: Int, val y: Int, val isCovered: Boolean)

    fun find(picture: MenuPicture): Place? {
        val left = xs.first + picture.stage.shift(Side.Middle)
        val area = picture.crop(left, ys.first, xs.last - xs.first, ys.last - ys.first)
        val match = sample.findFast(area, 1)?.takeIf { it.score >= minScore } ?: return null
        val brightness = area.part(match.x, match.y, sample.width, sample.height).mean()

        return Place(
            left + match.x + sample.width / 2,
            ys.first + match.y + sample.height / 2,
            isCovered = brightness < MIN_IN_FRONT * sample.mean(),
        )
    }

    private companion object {
        const val SAMPLE_SCALE = 1.5

        /** Of the brightness of the picture. What lies under a dialog has 0.4 at most. */
        const val MIN_IN_FRONT = 0.7
    }
}
