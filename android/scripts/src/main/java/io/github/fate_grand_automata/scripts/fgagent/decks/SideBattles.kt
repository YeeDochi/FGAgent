package io.github.fate_grand_automata.scripts.fgagent.decks

import io.github.fate_grand_automata.scripts.ai.Buff
import io.github.fate_grand_automata.scripts.ai.BuffKind
import io.github.fate_grand_automata.scripts.fgagent.BattleSetup
import io.github.fate_grand_automata.scripts.fgagent.StoryBattle

private const val SLOTS = 3

/**
 * Of a battle in which more enemies wait. There are 94 of those among the 2,934, and none has more waves. Some have a hundred enemies
 * in one wave, so there would be far too many ways otherwise.
 */
private const val MOST_WAVES = 3

/** The daily quests have other enemies each time. */
private val RANDOM = setOf(SideQuest.Kind.Embers, SideQuest.Kind.Training, SideQuest.Kind.Qp)

/**
 * The battle as the battle model needs it. The data have a wave of more than three enemies as several waves, and do not say which
 * ones belong together. So there is one for each way to put them together, and the number of waves on the screen decides.
 */
fun SideQuests.known(battle: DeckStoryBattle): List<StoryBattle> {
    val isRandom = quests.any { quest -> quest.kind in RANDOM && quest.battles.any { it.key == battle.key } }

    return together(quest(battle).waves.map { wave -> wave.map { it.inBattle() } }).map { waves ->
        StoryBattle(
            battle.key,
            battle.title,
            battle.field,
            waves.map(::wave),
            limited = battle.restricted,
            isStory = false,
            isRandom = isRandom,
        )
    }
}

/** Only after a full one there can be more of the same wave. */
private fun <T> together(waves: List<List<T>>): List<List<List<T>>> {
    val together = waves.drop(1).fold(listOf(waves.take(1))) { found, next ->
        found.filter { it.size < MOST_WAVES }.map { it + listOf(next) } +
            found.filter { it.last().size % SLOTS == 0 }.map { it.dropLast(1) + listOf(it.last() + next) }
    }

    return (listOf(waves) + together).distinctBy { found -> found.map { it.size } }
}

/** The first one stands on the right, and a lone enemy most often in the middle. */
private fun wave(enemies: List<BattleSetup.Enemy>): StoryBattle.Wave {
    val front = enemies.take(SLOTS)
    val right = if (front.size == 1) SLOTS - 2 else SLOTS - 1

    return StoryBattle.Wave(
        front.withIndex().associate { (i, enemy) -> right - i to enemy },
        enemies.drop(SLOTS),
        areSlotsKnown = false,
    )
}

private fun DeckEnemy.inBattle() = BattleSetup.Enemy(
    className = className,
    maxHp = hp,
    maxCharge = charge,
    breakBars = bars,
    atk = atk,
    attribute = attribute,
    isNpAoe = npAoe,
    npMult = npMult,
    maxActions = actions,
    critRate = crit,
    buffs = if (defence > 0) listOf(Buff(BuffKind.DEF_UP, value = defence)) else emptyList(),
)
