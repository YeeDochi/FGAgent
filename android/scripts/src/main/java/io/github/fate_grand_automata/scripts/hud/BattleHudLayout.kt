package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Location

/**
 * Where the numbers and gauges of the battle screen are, in script coordinates. Measured on Korean 1080p screenshots.
 *
 * Each number is placed next to something that has known coordinates on wide screens too. What differs there comes
 * from the only wide Korean screenshot in `docs/reference-images`. [NumberReader] expects exactly the sizes given here.
 *
 * @param firstSkills the first skill of each ally
 * @param stageCountX left end of the wave counter
 */
class BattleHudLayout(
    private val isWide: Boolean,
    internal val firstSkills: List<Location>,
    internal val attack: Location,
    private val stageCountX: Int,
) {
    /** Six digits, right-aligned */
    fun allyHp(slot: Int) = status(slot, 263.6, 82.7, 180.0, 52.0)

    /** Three digits and the "%", right-aligned */
    fun allyNp(slot: Int) = status(slot, 308.3, 154.7, 126.0, 44.0)

    /** Eight digits, right-aligned over the end of the HP bar */
    fun enemyHp(slot: Int) = enemy(slot, 204.8, 78.6, 242.0, 57.2)

    /** Square around the class icon; its diamond-shaped outline glows on the targeted enemy */
    fun enemyIcon(slot: Int) = enemy(slot, 8.0, 6.0, 160.0, 160.0)

    /** Left end of the HP bar, the last part to empty */
    fun enemyHpBar(slot: Int) = enemy(slot, 174.0, 78.0, 20.0, 8.0)

    /** Strip under the HP bar that holds one diamond per remaining break */
    fun enemyBreaks(slot: Int) = enemy(slot, 150.0, 106.0, 170.0, 38.0)

    /** Inside of one arrow of the charge gauge; the gauge grows to the right */
    fun enemyChargePip(slot: Int, pip: Int) = enemy(slot, 342 + 33.2 * pip, 148.0, 12.0, 16.0)

    /** The number in brackets above "TOTAL", centered */
    val stars = if (isWide) {
        HudArea(attack.x - 139.7, attack.y + 107.1, 74.7, 35.2)
    } else {
        HudArea(attack.x - 169.7, attack.y + 157.1, 74.7, 35.2)
    }

    /** The "1/3" next to "BATTLE", centered on the slash */
    val wave = HudArea(stageCountX + (if (isWide) 1.1 else 8.1), 22.5, 102.4, 52.8)

    private fun status(slot: Int, x: Double, y: Double, width: Double, height: Double) = firstSkills[slot].let {
        HudArea(it.x + x - (if (isWide) 8.0 else 0.0), it.y + y - (if (isWide) 2.5 else 0.0), width, height)
    }

    private fun enemy(slot: Int, x: Double, y: Double, width: Double, height: Double) =
        HudArea(500 * slot + (if (isWide) 156 else 0) + x, y, width, height)
}
