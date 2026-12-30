package io.github.fate_grand_automata.scripts.fgagent

/**
 * What a battle can go on without reading. Whoever builds the app decides that, with `laplace.read.battle.*` in
 * `android/gradle.properties`, as for the values of the account. The model then gets what it gets if such a value can't be read.
 *
 * @param key what is behind `laplace.read.battle.`
 */
enum class BattleValue(val key: String) {
    /** The critical chance over each card. Without it, all cards share the stars. */
    CardStars("cardStars"),

    /** The command code on each card. Without it, only what the account says about own servants is known. */
    CardCodes("cardCodes"),

    /** The "Lv." of the servants in front */
    AllyLevels("allyLevels"),

    /** The "Lv." of the enemies */
    EnemyLevels("enemyLevels"),

    /** The icon next to the HP of an enemy. Without it, only the class of enemies that are listed is known. */
    EnemyClasses("enemyClasses"),

    /** The number next to "ENEMY" */
    EnemiesLeft("enemiesLeft"),

    /** The number next to "TURN". Without it, the turns are counted from where the run has started. */
    Turn("turn"),

    /** How many Command Spells are left */
    CommandSpells("commandSpells"),
}

/** Which of them are read */
class BattleReads(private val values: Set<BattleValue> = BattleValue.entries.toSet()) {
    operator fun contains(value: BattleValue) = value in values

    companion object {
        /** @param keys of those that are not read, with commas between them */
        fun allBut(keys: String): BattleReads {
            val off = keys.split(",").filter { it.isNotBlank() }
                .map { key -> requireNotNull(BattleValue.entries.find { it.key == key }) { "Nothing is called $key" } }

            return BattleReads(BattleValue.entries.toSet() - off.toSet())
        }
    }
}
