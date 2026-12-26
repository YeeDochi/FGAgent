package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Pixels
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min

/**
 * Reads the break and charge gauges next to the HP of an enemy, and which enemy is targeted.
 *
 * This is a port of the enemy gauges in `harness/vision.py` in FGAgent. Both have to read the same from the same
 * picture.
 */
class EnemyGaugeReader {
    /** @param screen the game area at 720p, in color */
    fun read(screen: Pixels, layout: BattleHudLayout, slot: Int): EnemyGauge {
        val bar = barColor(screen, layout.enemyHpBar(slot))
        val charge = charge(screen, layout, slot)

        val breaks = bar?.let {
            val diamonds = countBreaks(screen, layout.enemyBreaks(slot))

            // The bar is purple while breaks remain and red on the last bar, so both signs have to agree
            when {
                bar == BarColor.Purple -> diamonds
                diamonds == null -> 0
                else -> null
            }
        }

        return EnemyGauge(
            present = bar != null || charge != null,
            targeted = isTargeted(screen, layout.enemyIcon(slot)),
            breaks = breaks,
            charge = charge?.first,
            maxCharge = charge?.second,
        )
    }

    private enum class BarColor { Purple, Red }

    private fun barColor(screen: Pixels, area: HudArea): BarColor? {
        val bar = HsvCrop(screen, area)
        val h = bar.h.median()
        val s = bar.s.median()
        val v = bar.v.median()
        if (s < 150 || v < 110) {
            return null
        }

        // The bar has a dark frame; without this check, a red or purple background would look like an enemy
        for (y in listOf(68.0, 100.0)) {
            val edge = HsvCrop(screen, HudArea(area.x, y, area.width, 12.0))
            if (edge.rows { edge.v[it] }.minOf { it.median() } > 0.5 * v) {
                return null
            }
        }

        return when {
            isPurple(h) -> BarColor.Purple
            isRed(h) -> BarColor.Red
            else -> null
        }
    }

    /** Counts lit diamonds. They must start at the left and be evenly spaced; dark ones are already broken. */
    private fun countBreaks(screen: Pixels, area: HudArea): Int? {
        val crop = HsvCrop(screen, area)
        val lit = BooleanArray(crop.h.size) {
            val h = crop.h[it].toDouble()
            (isPurple(h) || isRed(h)) && crop.s[it] > 140 && crop.v[it] > 80
        }

        val centers = connectedParts(lit, crop.width)
            .filter { it.size >= 15 }
            .map { part ->
                val xs = part.map { it % crop.width }
                val ys = part.map { it / crop.width }
                val width = xs.max() - xs.min() + 1
                val height = ys.max() - ys.min() + 1
                val isDiamond = width in 8..18 &&
                    height in 8..17 &&
                    part.size / (width * height).toDouble() in 0.35..0.8

                if (!isDiamond || abs(ys.average() - 9) > 3) {
                    // Something covers the row; a wrong count is worse than none
                    return null
                }

                xs.average()
            }
            .sorted()

        if (centers.isEmpty() || centers.size > MAX_BREAKS || abs(centers[0] - 10.5) > 3) {
            return null
        }

        val gaps = centers.zipWithNext { a, b -> b - a }
        if (gaps.isNotEmpty() && (gaps.max() - gaps.min() > 3 || gaps.max() > 26)) {
            return null
        }

        return centers.size
    }

    /** @property Full red, the whole gauge is charged */
    private enum class Pip { Empty, Filled, Full }

    private fun pip(screen: Pixels, area: HudArea): Pip? {
        // Every arrow has a black outline: to its right, above and below. Gray scenery does not.
        val right = HsvCrop(screen, HudArea(area.x + 17, area.y + 6, 10.0, 4.0))
        val above = HsvCrop(screen, HudArea(area.x + 2, area.y - 12, 8.0, 8.0))
        val below = HsvCrop(screen, HudArea(area.x + 2, area.y + 18, 8.0, 8.0))
        val isOutlined = right.rows { right.v[it] }.all { it.min() <= 60 } &&
            listOf(above, below).all { crop -> crop.columns { crop.v[it] }.all { it.min() <= 60 } }
        if (!isOutlined) {
            return null
        }

        val inside = HsvCrop(screen, area)
        val h = inside.h.median()
        val s = inside.s.median()
        val v = inside.v.median()

        return when {
            s < 70 -> Pip.Empty.takeIf { v in 70.0..135.0 }
            s < 110 || v < 150 -> null
            h in 8.0..38.0 -> Pip.Filled
            isRed(h) -> Pip.Full
            else -> null
        }
    }

    /** Current and maximum charge */
    private fun charge(screen: Pixels, layout: BattleHudLayout, slot: Int): Pair<Int, Int>? {
        val pips = (0 until MAX_PIPS)
            .asSequence()
            .map { pip(screen, layout.enemyChargePip(slot, it)) }
            .takeWhile { it != null }
            .toList()
        val filled = pips.takeWhile { it == Pip.Filled }.size

        return when {
            // A single match may be background
            pips.size < 2 -> null

            pips.all { it == Pip.Full } -> pips.size to pips.size

            pips.drop(filled).all { it == Pip.Empty } -> filled to pips.size

            else -> null
        }
    }

    /** The class icon of the current target has a bright blue outline. */
    private fun isTargeted(screen: Pixels, icon: HudArea): Boolean {
        val centerX = (icon.x + icon.width / 2) * SCRIPT_TO_IMAGE
        val centerY = (icon.y + icon.height / 2) * SCRIPT_TO_IMAGE
        val radius = 40

        val ring = (0..8).map { 0.15 + it * 0.0875 }.flatMap { u ->
            listOf(-1 to -1, -1 to 1, 1 to -1, 1 to 1).map { (sideX, sideY) ->
                val x = (centerX + sideX * radius * u).round()
                val y = (centerY + sideY * radius * (1 - u)).round()
                toHsv(screen[x, y, 0], screen[x, y, 1], screen[x, y, 2])
            }
        }

        return ring.count { (h, s, v) -> h in 93..114 && s > 120 && v > 170 } > 0.4 * ring.size
    }

    private fun isPurple(h: Double) = h in 122.0..160.0
    private fun isRed(h: Double) = h >= 165 || h <= 6

    private companion object {
        const val SCRIPT_TO_IMAGE = 0.5
        const val MAX_PIPS = 6
        const val MAX_BREAKS = 4
    }
}
