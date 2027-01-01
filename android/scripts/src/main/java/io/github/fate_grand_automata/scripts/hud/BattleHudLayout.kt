package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Location

/**
 * Where the numbers and gauges of the battle screen are, in script coordinates. Measured on Korean 1080p screenshots.
 *
 * Each number is placed next to something that has known coordinates on wide screens too. What differs there comes
 * from the only wide Korean screenshot in `docs/reference-images`, and reads the same at 2340x1080. [NumberReader]
 * expects exactly the sizes given here.
 *
 * @param firstSkills where a tap uses the first skill of each ally
 * @param attack where a tap hits the Attack button
 * @param stageCountX left end of the wave counter
 */
class BattleHudLayout(
    private val isWide: Boolean,
    private val firstSkills: List<Location>,
    attack: Location,
    private val stageCountX: Int,
) {
    /**
     * The part of the Attack button that a tap hits on a 16:9 screen. On wide ones it hits another part, so everything that is
     * measured from the button has to use this instead.
     */
    val attackButton = attack + if (isWide) Location(30, -10) else Location()

    /** The part of the icon of the first skill that a tap hits on a 16:9 screen, like [attackButton] */
    fun firstSkill(slot: Int): Pair<Double, Double> {
        val (x, y) = firstSkills[slot]

        return if (isWide) Pair(x - 8.0, y - 2.5) else Pair(x.toDouble(), y.toDouble())
    }

    /** The whole icon with its frame, and a little more on each side */
    fun skillIcon(slot: Int, skill: Int) = status(slot, 176.0 * skill - 73, -72.0, 146.0, 146.0)

    /** Six digits, right-aligned */
    fun allyHp(slot: Int) = status(slot, 263.6, 82.7, 180.0, 52.0)

    /** Three digits and the "%", right-aligned */
    fun allyNp(slot: Int) = status(slot, 308.3, 154.7, 126.0, 44.0)

    /** The name of the servant, left-aligned, with some room around it. Measured where the ink begins: 250 pixels at 1920x1080 */
    fun allyName(slot: Int) = status(slot, 169.3, 218.0, 320.0, 64.0)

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

    /** One of the icons under the HP bar. They touch each other, and go on in the next row after [ENEMY_BUFFS]. */
    fun enemyBuff(slot: Int, place: Int) = enemy(
        slot,
        BUFFS_LEFT + BUFF_SIZE * (place % ENEMY_BUFFS),
        206.33 + BUFF_ROW * (place / ENEMY_BUFFS),
        BUFF_SIZE,
        BUFF_SIZE,
    )

    /** One of the icons over the skills. They touch each other, too. */
    fun allyBuff(slot: Int, place: Int) =
        status(slot, ALLY_BUFFS_LEFT + ALLY_BUFF_SIZE * place, -124.0, ALLY_BUFF_SIZE, ALLY_BUFF_SIZE)

    /** The number in brackets above "TOTAL", centered */
    val stars = HudArea(attackButton.x - 169.7, attackButton.y + if (isWide) 117.1 else 157.1, 74.7, 35.2)

    /** The "1/3" next to "BATTLE", centered on the slash */
    val wave = HudArea(stageCountX + (if (isWide) 1.1 else 8.1), 22.5, 102.4, 52.8)

    /** Up to three digits after the "Lv.", left-aligned. The name begins right behind them. */
    fun allyLevel(slot: Int) = status(slot, 98.5, 238.0, 80.0, 38.0)

    /** The same over the name of an enemy */
    fun enemyLevel(slot: Int) = enemy(slot, 162.6, 7.0, 80.0, 30.0)

    /** The upper left corner of the picture in the class icon, without the text below it */
    fun enemyClass(slot: Int) = enemy(slot, 14.0, 12.0, 0.0, 0.0)

    /** The digits of "앞으로 3명" next to "ENEMY", right-aligned */
    val enemiesLeft = rightOf(wave, 93.5)

    /** Those of "1턴" next to "TURN" */
    val turnCount = rightOf(wave, 161.5)

    /** The digits of "残り2体" and "2ターン" on the Japanese server, left-aligned. See [NumberFont.countersFromLeft] */
    val enemiesLeftFromLeft = enemiesLeft.copy(x = wave.x + wave.width / 2 + 30.3)
    val turnCountFromLeft = turnCount.copy(x = wave.x + wave.width / 2 - 62.0)

    /** The place in an image at 720p that is at [x], [y] of a 1280x720 screenshot */
    internal fun commandSpell(x: Int, y: Int) = HudArea(x + (wave.x - WAVE_AT_16_9) / 2, y.toDouble(), 0.0, 0.0)

    /** The middle of the last digit is 65.7 to the right of that of the wave counter. */
    private fun rightOf(wave: HudArea, y: Double) = HudArea(wave.x + wave.width / 2 - 40.0, y, 132.2, 56.0)

    private fun status(slot: Int, x: Double, y: Double, width: Double, height: Double): HudArea {
        val (left, top) = firstSkill(slot)

        return HudArea(left + x, top + y, width, height)
    }

    private fun enemy(slot: Int, x: Double, y: Double, width: Double, height: Double) =
        HudArea(ENEMY_PITCH * slot + (if (isWide) 156 else 0) + x, y, width, height)

    companion object {
        /** From one enemy to the next */
        private const val ENEMY_PITCH = 500

        // Measured on screenshots: 10.75 and 35.5 pixels at 1920x1080
        private const val BUFFS_LEFT = 14.33
        private const val BUFF_SIZE = 47.33

        /** From one row to the next: 32.25 pixels, where one icon was in both rows */
        private const val BUFF_ROW = 43.0

        /** So many icons fit in before the next enemy begins. A screenshot with 12 has as many in the first row. */
        const val ENEMY_BUFFS = ((ENEMY_PITCH - BUFFS_LEFT) / BUFF_SIZE).toInt()

        /** From one ally to the next. The places of their first skills are 634 and 636 apart. */
        private const val ALLY_PITCH = 634

        /** Where [wave] begins on a 16:9 screen */
        private const val WAVE_AT_16_9 = 1762.1

        // Measured on screenshots: 63.25 pixels left of the place of the first skill, and 39.6 wide
        private const val ALLY_BUFFS_LEFT = -84.33
        private const val ALLY_BUFF_SIZE = 52.8

        /** So many fit in before the next ally */
        const val ALLY_BUFFS = (ALLY_PITCH / ALLY_BUFF_SIZE).toInt()
    }
}
