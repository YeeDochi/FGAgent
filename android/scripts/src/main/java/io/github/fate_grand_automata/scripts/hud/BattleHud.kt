package io.github.fate_grand_automata.scripts.hud

/**
 * Everything that was read from one battle screen. Lists are by screen slot, from the left.
 *
 * `null` always means "could not tell". It must not be used as zero.
 */
data class BattleHud(
    val allyHp: List<Int?>,
    /** NP in percent, 0 to 300 */
    val allyNp: List<Int?>,
    val enemyHp: List<Int?>,
    val enemies: List<EnemyGauge>,
    /** Critical stars that can be used this turn */
    val stars: Int?,
    val wave: Wave?,
) {
    /** @param current 1-based */
    data class Wave(val current: Int, val total: Int)
}

/** What the gauges of one enemy slot show. */
data class EnemyGauge(
    val present: Boolean,
    val targeted: Boolean,
    /** Break bars that are left. 0 if this is the last HP bar. */
    val breaks: Int?,
    val charge: Int?,
    val maxCharge: Int?,
)
