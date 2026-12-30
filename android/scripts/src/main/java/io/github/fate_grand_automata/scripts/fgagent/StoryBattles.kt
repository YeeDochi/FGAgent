package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.hud.BattleHud
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.json.Json

/**
 * A battle of the main story. The files come from `python -m harness.story_battles` in FGAgent, one for each war.
 */
@Serializable
data class StoryBattle(
    /** "<quest id>/<phase>" of Atlas Academy */
    val key: String,
    /** Title of the quest */
    val name: String,
    /** Atlas traits of the battlefield */
    val field: Set<String>,
    val waves: List<Wave>,
    /** How many battles the quest has */
    val phases: Int = 1,
    /** Whether the game has rules for the party, so that not every one is allowed */
    val limited: Boolean = false,
    /** Where in the story it is */
    @Transient
    val place: Place? = null,
    /** The number of its chapter at Atlas Academy. Those go up with the story */
    @Transient
    val war: Int = 0,
) {
    /**
     * @param chapter its name
     * @param share how much of the chapter is over before this battle, from 0 to 1. Quests without a battle don't count.
     */
    data class Place(val chapter: String, val share: Double)

    /**
     * Whether somebody in it has a break bar, or begins with a buff that decides whether an attack works. Passive skills that only
     * make somebody a bit stronger are nothing special.
     */
    val isGimmick get() = waves.any { wave ->
        (wave.front.values + wave.reserve).any { enemy ->
            enemy.breakBars.isNotEmpty() || enemy.buffs.any { it.kind in GIMMICKS }
        }
    }

    internal val quest get() = key.substringBefore('/').toInt()

    /** Which battle of the quest this is, from 1 */
    val phase get() = key.substringAfter('/', "1").toInt()

    @Serializable
    data class Wave(
        /** By screen slot, from the left */
        val front: Map<Int, BattleSetup.Enemy>,
        /** They enter when there is room, in this order */
        val reserve: List<BattleSetup.Enemy> = emptyList(),
    ) {
        /** Two waves that only differ in what isn't in here count as the same one. */
        internal fun facts() = front.mapValues { (_, enemy) -> enemy.facts() } to reserve.map { it.facts() }

        /**
         * Whether this wave can be the one on the screen, before anybody was hurt. What could not be read fits always.
         */
        internal fun fits(hud: BattleHud): Boolean {
            val shown = hud.enemies.indices.filter { hud.enemies[it].present || hud.enemyHp[it] != null }

            return shown.toSet() == front.keys && front.all { (slot, enemy) ->
                val hp = hud.enemyHp[slot]
                val breaks = hud.enemies[slot].breaks
                (hp == null || hp == enemy.maxHp) && (breaks == null || breaks == enemy.breakBars.size)
            }
        }

        /** How many charge gauges look different. Part of one can be hidden, and some enemies have none. */
        internal fun otherGauges(hud: BattleHud) =
            front.count { (slot, enemy) -> (hud.enemies[slot].maxCharge ?: 0) != enemy.maxCharge }
    }

    override fun toString() = "$name ($key)"

    @Serializable
    private class War(val battles: List<StoryBattle>, val name: String = "", val war: Int = 0) {
        /** Their numbers are in the order of the story. */
        fun placed(): List<StoryBattle> {
            if (name.isEmpty()) return battles
            val quests = battles.associate { it.quest to it.phases }.toSortedMap()
            val before = quests.keys.zip(quests.values.runningFold(0, Int::plus)).toMap()
            val all = quests.values.sum().toDouble()

            return battles.map {
                it.copy(place = Place(name, (before.getValue(it.quest) + it.phase - 1) / all), war = war)
            }
        }
    }

    companion object {
        private val json = Json { ignoreUnknownKeys = true }
        private val GIMMICKS = setOf(
            BuffKind.EVADE,
            BuffKind.INVULN,
            BuffKind.SPECIAL_INVULN,
            BuffKind.GUTS,
            BuffKind.NP_SEAL,
            BuffKind.SKILL_SEAL,
        )

        /** @param war one of the files */
        fun parse(war: String): List<StoryBattle> = json.decodeFromString<War>(war).placed()
    }
}

/** The chapters that have battles, in the order of the story */
class StoryChapters(battles: List<StoryBattle>) {
    /** @param war its number, see [StoryBattle.war] */
    data class Chapter(val war: Int, val name: String)

    val all = battles.mapNotNull { battle -> battle.place?.let { Chapter(battle.war, it.chapter) } }
        .filter { it.war > 0 }.distinct().sortedBy { it.war }

    /** To choose the last one from. @param last what is chosen now. It can be one that is not known any more */
    fun choices(last: Int) =
        if (last == 0 || nameOf(last) != null) all else (all + Chapter(last, "$last")).sortedBy { it.war }

    fun warOf(name: String) = all.find { it.name == name }?.war
    fun nameOf(war: Int) = all.find { it.war == war }?.name
}

/** How far the story is from one battle to the next. Until the next quest is read, nothing else tells. */
class StoryProgress(battles: List<StoryBattle>) {
    private val battles = battles.filter { it.place != null }.sortedWith(compareBy({ it.quest }, { it.phase }))

    private fun next(place: StoryBattle.Place) = battles.indexOfFirst { it.place == place }.takeIf { it >= 0 }
        ?.let { battles.getOrNull(it + 1) }?.place

    /** After the battle at this [place] was won. The last one of a chapter leaves all of that behind. */
    fun after(place: StoryBattle.Place) = next(place)?.takeIf { it.chapter == place.chapter } ?: place.copy(share = 1.0)

    /**
     * Where the story goes on. A chapter that is over leads to the next one, but not from one part of the story to another: the
     * player can go on in several places there.
     */
    fun goOn(place: StoryBattle.Place): StoryBattle.Place {
        if (place.share < 1) return place
        val last = battles.lastOrNull { it.place?.chapter == place.chapter } ?: return place

        val next = battles.firstOrNull { it.quest > last.quest && it.quest / PART == last.quest / PART }

        // The first battle can come after some scenes, which count as a part of its quest
        return next?.place?.copy(share = 0.0) ?: place
    }

    private companion object {
        /** The numbers of quests begin with that of the part */
        const val PART = 1_000_000
    }
}

/**
 * Finds out which battle of the story is on the screen. Nobody has to say which one it is: the HP that the enemies have
 * on the first look at a wave tell most of the battles apart.
 *
 * This is a port of `harness/story_battles.py` in FGAgent, and both have to find the same. Use a new one for each battle.
 */
class StoryFinder(private val battles: List<StoryBattle>) {
    /** What is known about the current wave */
    class Found(
        /** More than one if they start alike */
        val battles: List<StoryBattle>,
        val wave: StoryBattle.Wave,
        /** The waves after it, empty if the [battles] do not agree */
        val later: List<StoryBattle.Wave>,
        /** The same */
        val field: Set<String>,
    ) {
        override fun toString() =
            battles.first().toString() + if (battles.size > 1) " or ${battles.size - 1} more like it" else ""
    }

    /** Those that fit all waves so far */
    private var left = battles

    /**
     * The first look at a wave.
     *
     * @param wave 1-based
     * @return `null` if no battle has such a wave, or if those that do disagree about it
     */
    fun look(wave: Int, waves: Int, hud: BattleHud): Found? {
        if (hud.enemyHp.all { it == null }) return null

        fun List<StoryBattle>.fitting(): List<StoryBattle> {
            val fits = filter { it.waves.size == waves && it.waves.getOrNull(wave - 1)?.fits(hud) == true }
            // The gauges only decide between battles that are alike otherwise
            val fewest = fits.minOfOrNull { it.waves[wave - 1].otherGauges(hud) }

            return fits.filter { it.waves[wave - 1].otherGauges(hud) == fewest }
        }

        // If the first waves were from another battle by chance, this one may still be known
        val fits = left.fitting().ifEmpty { battles.fitting() }
        left = fits.ifEmpty { battles }

        val ends = fits.map { battle -> battle.waves.drop(wave - 1).map { it.facts() } }
        if (ends.distinctBy { it.first() }.size != 1) return null
        val first = fits.first()

        return Found(
            battles = fits,
            wave = first.waves[wave - 1],
            later = if (ends.distinct().size == 1) first.waves.drop(wave) else emptyList(),
            field = if (fits.all { it.field == first.field }) first.field else emptySet(),
        )
    }
}
