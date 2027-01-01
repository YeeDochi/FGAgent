package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.hud.BattleHud
import kotlinx.serialization.Serializable
import kotlinx.serialization.Transient
import kotlinx.serialization.json.Json
import kotlin.math.abs

/**
 * A battle whose enemies are known, most often one of the main story. The files of those come from `python -m harness.story_battles` in FGAgent, one for each war.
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
    /** Whether it belongs to the main story. The others are those of [KnownBattles]. */
    @Transient
    val isStory: Boolean = true,
    /** Whether the game chooses the enemies anew each time, out of some that are alike. What is listed is one of these times. */
    @Transient
    val isRandom: Boolean = false,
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
        /** If not, [front] only has their order, and the places in it are those that are the most common */
        @Transient
        val areSlotsKnown: Boolean = true,
    ) {
        internal val all get() = front.values + reserve

        /** Two waves that only differ in what isn't in here count as the same one. */
        internal fun facts() = front.mapValues { (_, enemy) -> enemy.facts() } to reserve.map { it.facts() }

        /**
         * This wave, if it can be the one on the screen before anybody was hurt. What could not be read fits always.
         *
         * @return with the places of the screen
         */
        internal fun shownOn(hud: BattleHud): Wave? {
            val shown = hud.shownEnemies()
            val wave = if (areSlotsKnown || shown.size != front.size) {
                this
            } else {
                copy(front = shown.zip(front.toSortedMap().values).toMap())
            }

            return wave.takeIf {
                shown.toSet() == wave.front.keys && wave.front.all { (slot, enemy) ->
                    val hp = hud.enemyHp[slot]
                    val breaks = hud.enemies[slot].breaks
                    (hp == null || hp == enemy.maxHp) && (breaks == null || breaks == enemy.breakBars.size)
                }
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

        /**
         * @param war one of the files
         * @param names what the quests are called on another server than the Korean one, by their number
         */
        fun parse(war: String, names: Map<Int, String> = emptyMap()): List<StoryBattle> =
            json.decodeFromString<War>(war).placed().map { battle ->
                names[battle.quest]?.let { battle.copy(name = it) } ?: battle
            }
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

/** Slots where somebody stands, from the left */
private fun BattleHud.shownEnemies() = enemies.indices.filter { enemies[it].present || enemyHp[it] != null }

/**
 * Finds out which battle is on the screen. Nobody has to say which one it is: the HP that the enemies have
 * on the first look at a wave tell most of the battles apart.
 *
 * For the story this is a port of `harness/story_battles.py` in FGAgent, and both have to find the same. Use a new one for each
 * battle.
 *
 * @param battles of the story
 * @param expected those of the quest that was opened, empty if nobody knows which one that was. They are asked first.
 * @param others outside the story. They only count if nothing is [expected]
 */
class StoryFinder(
    battles: List<StoryBattle>,
    private val expected: List<StoryBattle> = emptyList(),
    others: () -> List<StoryBattle> = { emptyList() },
) {
    /** What is known about the current wave */
    class Found(
        /** More than one if they start alike */
        val battles: List<StoryBattle>,
        val wave: StoryBattle.Wave,
        /** The waves after it, empty if the [battles] do not agree */
        val later: List<StoryBattle.Wave>,
        /** The same */
        val field: Set<String>,
        /**
         * The quest is certain, but it has other enemies than the listed ones, or it isn't certain which of them wait for their turn.
         * Then all of this is only about enemies like them.
         */
        val isLikely: Boolean = false,
    ) {
        override fun toString() =
            battles.first().toString() + if (battles.size > 1) " or ${battles.size - 1} more like it" else ""
    }

    private class Pool(battles: List<StoryBattle>) {
        private val battles = battles.filterNot { it.isRandom }

        /** Those that fit all waves so far */
        private var left = this.battles

        fun look(wave: Int, waves: Int, hud: BattleHud, enemiesLeft: Int?): Found? {
            fun List<StoryBattle>.fitting(): List<Pair<StoryBattle, StoryBattle.Wave>> {
                val fits = filter { it.waves.size == waves }
                    .mapNotNull { battle -> battle.waves.getOrNull(wave - 1)?.shownOn(hud)?.let { battle to it } }
                // The gauges only decide between battles that are alike otherwise
                val fewest = fits.minOfOrNull { (_, shown) -> shown.otherGauges(hud) }

                return fits.filter { (_, shown) -> shown.otherGauges(hud) == fewest }
            }

            // If the first waves were from another battle by chance, this one may still be known
            val alike = left.fitting().ifEmpty { battles.fitting() }
            // They can differ only in how many wait for their turn
            val fits = alike.filter { (_, shown) -> shown.all.size == enemiesLeft }.ifEmpty { alike }
            left = fits.map { it.first }.ifEmpty { battles }

            if (fits.distinctBy { (_, shown) -> shown.facts() }.size != 1) return null
            val ends = fits.map { (battle, _) -> battle.waves.drop(wave).map { it.facts() } }
            val (first, shown) = fits.first()
            val isSameEnd = ends.distinct().size == 1
            // One battle whose waves can be put together in several ways: the same enemies come, but not when
            val isSameBattle = fits.distinctBy { (battle, _) -> battle.key }.size == 1

            return Found(
                battles = fits.map { it.first },
                wave = shown,
                later = if (isSameEnd || isSameBattle) first.waves.drop(wave) else emptyList(),
                field = if (fits.all { (battle, _) -> battle.field == first.field }) first.field else emptySet(),
                isLikely = !isSameEnd && isSameBattle,
            )
        }
    }

    private val expectedPool = Pool(expected)
    private val storyPool = Pool(battles)

    /** Some free quests begin with the enemies of a story battle. So without a quest, both have to agree. */
    private val everyPool by lazy { Pool(battles + others()) }

    /**
     * The first look at a wave.
     *
     * @param enemiesLeft how many of this wave still stand, with those who wait. `null` if that can't be read
     * @param wave 1-based
     * @return `null` if no battle has such a wave, or if those that do disagree about it
     */
    fun look(wave: Int, waves: Int, hud: BattleHud, enemiesLeft: Int? = null): Found? {
        if (hud.enemyHp.all { it == null }) return null

        return when {
            expected.isNotEmpty() ->
                expectedPool.look(wave, waves, hud, enemiesLeft)
                    ?: storyPool.takeIf { expected.all { it.isStory } }?.look(wave, waves, hud, enemiesLeft)
                    ?: like(wave, waves, hud)

            hud.isEveryHpRead() -> everyPool.look(wave, waves, hud, enemiesLeft)

            // Among all the others, one of three HP would fit somewhere by chance
            else -> storyPool.look(wave, waves, hud, enemiesLeft)
        }
    }

    /** The quest is certain, but these are not the enemies that are listed. */
    private fun like(wave: Int, waves: Int, hud: BattleHud): Found? {
        // The next look may read what is missing, and then it may be one that is listed
        if (!hud.isEveryHpRead()) return null
        val shown = hud.shownEnemies()
        val possible = expected.filter { it.waves.size == waves && wave in 1..waves }
        // Only how many wait is not certain. Whoever they are, they come after these
        possible.filterNot { it.isRandom }.firstNotNullOfOrNull { battle ->
            battle.waves[wave - 1].shownOn(hud)?.let {
                return Found(listOf(battle), it, battle.waves.drop(wave), battle.field, isLikely = true)
            }
        }
        val battle = possible.maxByOrNull { battle ->
            val listed = battle.waves[wave - 1].all.map { it.maxHp }.toMutableList()
            shown.count { listed.remove(hud.enemyHp[it]) }
        } ?: return null
        val now = battle.waves[wave - 1]

        return Found(
            battles = listOf(battle),
            wave = StoryBattle.Wave(shown.associateWith { slot -> like(battle, now, slot, hud) }),
            later = battle.waves.drop(wave),
            field = battle.field,
            isLikely = true,
        )
    }

    /** What is most likely true of the enemy in this slot. Those of a quest are alike: the more HP, the more ATK. */
    private fun like(battle: StoryBattle, wave: StoryBattle.Wave, slot: Int, hud: BattleHud): BattleSetup.Enemy {
        val hp = hud.enemyHp[slot]!!
        val gauge = hud.enemies[slot]
        val isListed = { enemy: BattleSetup.Enemy ->
            enemy.maxHp == hp && (gauge.breaks == null || gauge.breaks == enemy.breakBars.size)
        }
        val same = wave.all.filter(isListed).ifEmpty { battle.waves.flatMap { it.all }.filter(isListed) }
        if (same.isNotEmpty()) {
            val enemy = same.firstOrNull { it.maxCharge == (gauge.maxCharge ?: 0) } ?: same.first()

            return enemy.copy(
                className = enemy.className.takeIf { same.distinctBy { it.className }.size == 1 }.orEmpty(),
                attribute = enemy.attribute.takeIf { same.distinctBy { it.attribute }.size == 1 },
            )
        }
        val closest = wave.all.minBy { abs(it.maxHp - hp) }

        return BattleSetup.Enemy(
            maxHp = hp,
            maxCharge = gauge.maxCharge ?: closest.maxCharge,
            breakBars = List(gauge.breaks ?: 0) { hp },
            atk = closest.atk,
            isNpAoe = closest.isNpAoe,
            npMult = closest.npMult,
            maxActions = closest.maxActions,
            critRate = closest.critRate,
        )
    }

    private companion object {
        fun BattleHud.isEveryHpRead() = shownEnemies().all { enemyHp[it] != null }
    }
}
