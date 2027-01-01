package io.github.fate_grand_automata.scripts.modules

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.fgagent.BattleReads
import io.github.fate_grand_automata.scripts.fgagent.BattleValue
import io.github.fate_grand_automata.scripts.fgagent.HarnessApi
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.hud.BattleFacts
import io.github.fate_grand_automata.scripts.hud.BattleHud
import io.github.fate_grand_automata.scripts.hud.BattleHudLayout
import io.github.fate_grand_automata.scripts.hud.BuffIconReader
import io.github.fate_grand_automata.scripts.hud.BuffWindowReader
import io.github.fate_grand_automata.scripts.hud.ClassIconReader
import io.github.fate_grand_automata.scripts.hud.CommandSpellReader
import io.github.fate_grand_automata.scripts.hud.EnemyGaugeReader
import io.github.fate_grand_automata.scripts.hud.NumberFont
import io.github.fate_grand_automata.scripts.hud.NumberReader
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.skill1
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Reads HP, NP, gauges, stars and the wave from the battle screen while it waits for the player.
 */
@ScriptScope
class BattleHudReader @Inject constructor(api: HarnessApi) : HarnessApi by api {
    private val font by lazy { if (prefs.gameServer is GameServer.Jp) NumberFont.JAPANESE else NumberFont.KOREAN }
    private val numbers by lazy { NumberReader(font) { char -> pictures.glyph(char).use { it.pixels() } } }
    private val gauges = EnemyGaugeReader()
    private val classes by lazy { ClassIconReader(load("class_icons", isColor = false)) }
    val buffs by lazy { BuffIconReader(load("buffs", isColor = true)) }
    val buffWindow by lazy {
        BuffWindowReader(
            buffs,
            load("buff_window", isColor = false),
            if (prefs.gameServer is GameServer.Jp) BuffWindowReader.Layout.JAPANESE else BuffWindowReader.Layout.KOREAN,
        )
    }

    private fun load(folder: String, isColor: Boolean) =
        pictures.folder(folder, isColor).mapValues { (_, picture) -> picture.use { it.pixels() } }

    val layout by lazy {
        BattleHudLayout(
            isWide = locations.isWide,
            firstSkills = FieldSlot.list.map { locations.battle.locate(it.skill1()) },
            attack = locations.battle.attackClick,
            stageCountX = locations.battle.master.stageCountRegion.x +
                if (prefs.gameServer is GameServer.Jp) JAPANESE_COUNTER else 0,
        )
    }

    /** Whether everything on the battle screen can be read. Each server has a font of its own */
    val isSupported get() = MenuFont.isKnown(prefs.gameServer)

    /** The game area in color. Takes a new screenshot, so don't call this inside [useSameSnapIn]. */
    fun screenshot(): Pixels = useColor { locations.scriptArea.getPattern("HUD") }.use { it.pixels() }

    /** Only what [reads] has. @param screen a [screenshot] of the battle screen */
    fun facts(screen: Pixels, reads: BattleReads): BattleFacts =
        if (isSupported) facts(screen, layout, numbers, classes, reads) else BattleFacts()

    /** @param screen a [screenshot] of the battle screen */
    fun read(screen: Pixels = screenshot()): BattleHud = read(screen, layout, numbers, gauges)

    companion object {
        /**
         * FGA measures the place of the counters from the middle of its picture of the menu button. The Japanese picture has its middle
         * this much further left than the Korean one, and the counters are at the same place.
         */
        internal const val JAPANESE_COUNTER = 2

        fun facts(
            screen: Pixels,
            layout: BattleHudLayout,
            numbers: NumberReader,
            classes: ClassIconReader,
            reads: BattleReads = BattleReads(),
        ): BattleFacts {
            fun <T> bySlot(value: BattleValue, read: (slot: Int) -> T?): List<T?> =
                if (value in reads) (0..2).map(read) else BattleFacts.NOBODY

            return BattleFacts(
                allyLevels = bySlot(BattleValue.AllyLevels) { numbers.readAllyLevel(screen, layout.allyLevel(it)) },
                enemyLevels = bySlot(BattleValue.EnemyLevels) { numbers.readEnemyLevel(screen, layout.enemyLevel(it)) },
                enemyClasses = bySlot(BattleValue.EnemyClasses) { classes.read(screen, layout.enemyClass(it)) },
                enemiesLeft = if (BattleValue.EnemiesLeft in
                    reads
                ) {
                    numbers.readCount(
                        screen,
                        if (numbers.countsFromLeft) layout.enemiesLeftFromLeft else layout.enemiesLeft,
                    )
                } else {
                    null
                },
                turn = if (BattleValue.Turn in reads) {
                    numbers.readCount(
                        screen,
                        if (numbers.countsFromLeft) layout.turnCountFromLeft else layout.turnCount,
                    )
                } else {
                    null
                },
                commandSpells = if (BattleValue.CommandSpells in
                    reads
                ) {
                    CommandSpellReader.read(screen, layout)
                } else {
                    null
                },
            )
        }

        fun read(screen: Pixels, layout: BattleHudLayout, numbers: NumberReader, gauges: EnemyGaugeReader): BattleHud {
            val slots = 0..2

            return BattleHud(
                allyHp = slots.map { numbers.readHp(screen, layout.allyHp(it)) },
                allyNp = slots.map { numbers.readNp(screen, layout.allyNp(it)) },
                enemyHp = slots.map { numbers.readEnemyHp(screen, layout.enemyHp(it)) },
                enemies = slots.map { gauges.read(screen, layout, it) },
                stars = numbers.readStars(screen, layout.stars),
                wave = numbers.readWave(screen, layout.wave),
            )
        }
    }
}
