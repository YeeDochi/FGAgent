package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.HudArea
import io.github.fate_grand_automata.scripts.hud.MatchTemplate
import io.github.fate_grand_automata.scripts.hud.gray
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import kotlin.math.floor

/** What a skill icon of a servant looks like on the battle screen. */
class SkillIcon internal constructor(
    /** `null` if there is no icon. The game shows none for a skill that isn't unlocked. */
    val look: Look?,
    /** The middle of the icon */
    internal val picture: GrayImage,
) {
    enum class Look { Ready, Cooldown }

    override fun toString() = "${look ?: "none"}"
}

/**
 * Finds out whether the skills are ready.
 *
 * This is a port of `skill_look` in `harness/vision.py` in FGAgent. Both have to read the same from the same picture.
 *
 * @param frames of an icon as usual and while it lights up
 */
class SkillIconReader(frames: List<Pixels>) {
    private val frames = frames.map { frame ->
        MatchTemplate(GrayImage.of(frame)) { x, y ->
            minOf(x, y, frame.width - 1 - x, frame.height - 1 - y) < FRAME_WIDTH
        }
    }

    /**
     * @param screen the game area at 720p
     * @param skill where a tap uses the skill, in script coordinates
     */
    fun read(screen: Pixels, skill: Location) = SkillIcon(
        look(screen.gray(HudArea(skill.x - 73.0, skill.y - 72.0, 146.0, 146.0))),
        screen.gray(HudArea(skill.x + 22.0, skill.y + 28.0, 30.0, 30.0)),
    )

    private fun look(area: GrayImage): SkillIcon.Look? {
        val frame = frames.mapNotNull { it.findIn(area) }.maxByOrNull { it.score }
        if (frame == null || frame.score < MIN_FRAME) {
            return null
        }

        // Without the lower third, where the number of turns is written
        val inside = (frame.y + FRAME_WIDTH + 1 until frame.y + frames[0].height * 3 / 5).flatMap { y ->
            (frame.x + FRAME_WIDTH + 1 until frame.x + frames[0].width - FRAME_WIDTH - 1).map { x -> area[x, y] }
        }

        return if (inside.quantile(0.98) >= MIN_READY_BRIGHT) SkillIcon.Look.Ready else SkillIcon.Look.Cooldown
    }

    private fun List<Float>.quantile(share: Double): Double {
        val sorted = sorted()
        val place = share * (size - 1)
        val before = floor(place).toInt()
        val after = (before + 1).coerceAtMost(size - 1)

        return sorted[before] + (place - before) * (sorted[after] - sorted[before])
    }

    private companion object {
        /** On 190 icons the score was at least 0.64, on 26 empty places at most 0.31 */
        const val MIN_FRAME = 0.55
        const val FRAME_WIDTH = 6

        /** The brightest parts of an icon were at most 124 on cooldown, and at least 168 when ready */
        const val MIN_READY_BRIGHT = 145
    }
}
