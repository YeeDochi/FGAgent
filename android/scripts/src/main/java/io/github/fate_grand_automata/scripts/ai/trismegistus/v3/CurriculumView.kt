package io.github.fate_grand_automata.scripts.ai.trismegistus.v3

import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.NextStep
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.growth.ASCENSIONS
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCost
import io.github.fate_grand_automata.scripts.fgagent.growth.Stock
import io.github.fate_grand_automata.scripts.fgagent.growth.openSkills
import kotlin.math.ceil
import kotlin.math.log10

/**
 * All that Trismegistus v3 gets to see of a question, and what its answers mean. [observation] and [mask] have to give the same
 * numbers as `VectorizedCurriculumEnv` of `trismegistus/train_v3_curriculum.py` in FGAgent, because the net has only learned from
 * those.
 *
 * What the player has not allowed only changes the [mask]: the net never saw anything else about that.
 *
 * @param dailies the daily quests, for the materials after a defeat
 * @param isEasy whether the account can clear a free quest. The training took that for granted
 * @throws IllegalArgumentException if nobody of the account is known
 */
class CurriculumView(
    private val question: NextQuestion,
    private val tables: CurriculumTables,
    private val decks: DeckFiles,
    dailies: List<FarmQuest>,
    private val isEasy: (FarmQuest) -> Boolean = { true },
) {
    private class Source(val quest: FarmQuest, val times: Int)

    /** What it takes to raise somebody, and what that is worth in each of [battles]. @param now as shares of the best one there */
    private inner class Candidate(val servant: CurriculumServant, val now: List<Float>, val raised: List<Float>) {
        val owned = servant.owned
        private val experience = tables.experience(owned.level, servant.cap)
        val embers = tables.embersFor(experience)
        val canLevel = embers > 0 && stockedEmbers >= minOf(embers, MIN_EMBERS) && qp >= MIN_QP

        /** Also `null` for Mash, who ascends with the story */
        val ascension = decks.growthCosts.ascension(owned.number, servant.ascensions)
            .takeIf { owned.level >= servant.cap && servant.ascensions < ASCENSIONS }
        val canAscend = stock.has(ascension)
        private val skillCosts = openSkills(owned.skills, owned.lockedSkills)
            .mapNotNull { skill ->
                decks.growthCosts.skill(owned.number, owned.skills[skill - 1])?.let { skill to it }
            }.toMap()
        val canRaiseSkills = (1..SKILLS).map { stock.has(skillCosts[it]) }

        /** What is farmed for: the ascension that is due, or else the cheapest skill that lacks materials */
        val goal = ascension?.takeIf { it.isLacking }
            ?: skillCosts.values.filter { it.isLacking }.minByOrNull { it.qp }
        val missing = goal?.let { stock.missing(it).items }.orEmpty()

        /** Those that have some of it, the best first */
        val sources = quests.filter { quest -> missing.keys.any { it in quest.useful } }
            .sortedByDescending { it.value(missing) }

        val source = sources.firstOrNull()?.let(::farming)

        /** Until the first item is there. Then it is decided again. */
        fun farming(quest: FarmQuest): Source {
            val useful = quest.useful
            val times = missing.filterKeys { it in useful }.minOf { (key, need) -> need / useful.getValue(key) }

            return Source(quest, ceil(times).toInt().coerceIn(1, NextStep.Collect.MAX_TIMES))
        }
    }

    private val known = question.account.servants.mapNotNull(tables::servant)

    init {
        require(known.isNotEmpty()) { "The account has no servant that Trismegistus knows" }
    }

    private val isAfterDefeat = question.wonIn == null && question.ahead == null
    private val mayFarm = question.wonIn == null && (question.mayRaise || question.mayUseMaterials)

    // Nobody knows whether an item without a picture is there
    private val stock = Stock(question.account.run { copy(items = items.filter { it.key.isNotEmpty() }) })
    private val qp = question.account.qp ?: 0
    private val stockedEmbers = tables.embers(question.account.materials.embers)

    /** Of those who do the fighting */
    private val mainLevel = known.map { it.owned.level }.sortedDescending().take(MAIN).average()

    /** The hardest daily quest that they are strong enough for */
    private val farmLevel = DailyQuest.LEVELS.lastOrNull { it <= mainLevel } ?: DailyQuest.LEVELS.first()

    /** What can be farmed for materials. The order decides between two that are as good, and it is that of the training. */
    private val quests = if (!mayFarm) {
        emptyList()
    } else {
        (question.ahead?.quests ?: dailies)
            .filter { it !is FarmQuest.Daily || (it.kind == DailyQuest.Kind.Training && it.level <= mainLevel) }
            .sortedBy { it is FarmQuest.Daily }
    }

    /** The battle to get ready for, and then those after it. A battle that was won leads to the next one. */
    private val battles: List<CurriculumBattle>

    init {
        val later = question.upcoming.filter(tables::knows)
        val all = if (question.wonIn == null || later.isEmpty()) listOf(question.battle) + later else later
        battles = all.take(1 + UPCOMING).map { tables.battle(it, decks.deckStories.battle(it.key)?.level) }
    }

    private val battle = battles.first()
    private val coming = battles.drop(1)

    /** Of a new battle there are none yet. No more than the training had before it was over */
    private val losses = if (question.wonIn == null) question.losses.coerceAtMost(MAX_DEFEATS) else 0
    private val defeats = if (question.wonIn == null) question.defeats.coerceAtMost(MAX_DEFEATS) else 0

    /** How strong the best one is in each battle */
    private val best: List<Float>

    /** Those who fight now, and then those who could be worth the most in the battles to come */
    private val slots: List<Candidate>

    /** How many of [slots] are the ones who fight */
    private val front: Int

    init {
        val now = known.map { servant -> battles.map { servant.strength(it, servant.owned.level) } }
        best = battles.indices.map { i -> now.maxOf { it[i] }.coerceAtLeast(1f) }
        fun shares(strengths: List<Float>) = strengths.zip(best) { strength, most -> strength / most }

        val rated = known.indices.map { i ->
            shares(now[i]) to shares(battles.map { known[i].strength(it, known[i].natural) })
        }
        val strongest = known.indices.sortedByDescending { rated[it].first.first() }.take(CurriculumBattle.PARTY)
        val others = (known.indices - strongest.toSet()).sortedByDescending { rated[it].second.later().average() }
        front = strongest.size
        slots = (strongest + others).take(SLOTS).map { Candidate(known[it], rated[it].first, rated[it].second) }
    }

    val servants get() = slots.map { it.owned.number }

    /** Of the battles after this one, or of this one if it is the last */
    private fun <T> List<T>.later() = if (size > 1) drop(1) else this
    private val GrowthCost.isLacking get() = stock.lacks(this).isNotEmpty()

    /** What it drops often enough to be farmed for */
    private val FarmQuest.useful get() = drops.filterValues { it >= MIN_DROP }

    /** Which share of what is missing it brings, for its AP */
    private fun FarmQuest.value(missing: Map<String, Int>) = useful.let { drops ->
        missing.entries.sumOf { (key, need) -> minOf((drops[key] ?: 0.0) / need, 1.0) } / ap.coerceAtLeast(1)
    }

    fun observation(): FloatArray {
        val numbers = listOf(
            mayFarm.number,
            (question.ahead != null).number,
            losses / MAX_LOSSES.toDouble(),
            defeats / MAX_DEFEATS.toDouble(),
            (log10(qp.coerceAtLeast(1).toDouble()) / 9).coerceAtMost(1.0),
            (log10(1.0 + stockedEmbers) / 4).coerceAtMost(1.0),
            (question.account.partyLimit ?: 0) / 120.0,
            (mainLevel / 90).coerceAtMost(1.0),
            (battle.level / 100.0).coerceAtMost(1.0),
            battle.friend.number,
            battle.boss.number,
            (battle.waves / 3.0).coerceAtMost(1.0),
            (log10(battle.hp.toDouble()) / 7).coerceAtMost(1.0),
            battle.places / CurriculumBattle.PARTY.toDouble(),
            log10(slots.take(MAIN).sumOf { it.now.first().toDouble() * best.first() }.coerceAtLeast(1.0)) / 6,
            log10(best.later().average().coerceAtLeast(1.0)) / 6,
        ) + about(coming.take(1)) + about(coming.take(SOON)) + about(coming) + coming.size / UPCOMING.toDouble() +
            slots.flatMapIndexed { slot, it -> numbersOf(it, isInFront = slot < front) }

        return FloatArray(OBS_SIZE) { numbers.getOrElse(it) { 0.0 }.toFloat() }
    }

    /** What a few battles are like: level, HP, and how many have a boss */
    private fun about(battles: List<CurriculumBattle>) = if (battles.isEmpty()) {
        List(3) { 0.0 }
    } else {
        listOf(
            battles.map { it.level }.average() / 100,
            battles.map { log10(it.hp.toDouble()) }.average() / 7,
            battles.count { it.boss } / battles.size.toDouble(),
        )
    }

    private fun numbersOf(it: Candidate, isInFront: Boolean) = listOf(
        1.0,
        it.servant.rarity / 5.0,
        it.owned.level / 90.0,
        it.owned.level / it.servant.cap.toDouble(),
        it.servant.ascensions / 4.0,
        it.owned.np / 5.0,
    ) + it.owned.skills.map { level -> level / 10.0 } + listOf(
        it.canLevel.number,
        it.canAscend.number,
    ) + it.canRaiseSkills.map { can -> can.number } + listOf(
        (log10(1.0 + it.embers) / 3).coerceAtMost(1.0),
        (it.ascension != null).number,
        it.missing.values.sum() / (it.goal?.items?.values?.sum() ?: 1).toDouble(),
        (it.goal != null && qp < it.goal.qp).number,
        (it.source != null).number,
        it.source?.run { (quest.ap * times / 200.0).coerceAtMost(1.0) } ?: 0.0,
        isInFront.number,
        it.now.first().share(2),
        it.raised.first().share(5),
        it.now.later().average().share(2),
        it.raised.later().average().share(5),
        it.raised.later().max().share(5),
    )

    /** Which actions are possible, without a word about whether to fight on after [MAX_LOSSES] */
    private fun preparations() = BooleanArray(ACTIONS).also { out ->
        slots.forEachIndexed { slot, it ->
            out[LEVEL + slot] = question.mayRaise && it.canLevel && it.owned.level < it.owned.maxLevel
            // The harness finds the price by the highest level, and only this book tells it
            out[ASCEND + slot] = question.mayUseMaterials && it.canAscend && decks.deckBook.knows(it.owned.number)
            it.canRaiseSkills.forEachIndexed { skill, can ->
                out[SKILL + SKILLS * slot + skill] =
                    question.mayUseMaterials && can
            }
            out[COLLECT + slot] = question.mayUseMaterials && it.source != null
        }
        fun canFarm(kind: DailyQuest.Kind) =
            mayFarm && question.mayRaise && question.ahead?.dailies?.contains(kind) != false
        out[EMBERS] = canFarm(DailyQuest.Kind.Embers)
        out[QP] = canFarm(DailyQuest.Kind.Qp)
    }

    /** After so many defeats without a change something else has to come first, if anything can. */
    fun mask() = preparations().also { out -> out[FIGHT] = losses < MAX_LOSSES || out.none { it } }

    /** Whether something else would have to come first, but the player has not allowed any of it: farming at least is always possible. */
    val isStuck get() = isAfterDefeat && losses >= MAX_LOSSES && preparations().none { it }

    /** Whether there is a quest for these materials. The mask doesn't know that: in the training every quest was easy enough. */
    private fun canDo(action: Int) = question.ahead == null || action !in COLLECT until EMBERS ||
        slots[action - COLLECT].sources.any { it is FarmQuest.Daily || isEasy(it) }

    /** What the net would like to do most of all that is possible. @param decide gets [observation] and [mask] */
    fun best(decide: (FloatArray, BooleanArray) -> Int): NextStep {
        val observation = observation()
        val mask = mask()
        while (true) {
            val action = decide(observation, mask)
            // Before a battle there is always the fight. Without this, it would come instead of all that is still possible
            if (canDo(action)) return step(action)
            mask[action] = false
        }
    }

    /** What the number of an action means */
    fun step(action: Int): NextStep = when (action) {
        FIGHT -> NextStep.Fight
        in LEVEL until ASCEND -> NextStep.RaiseLevel(servants[action - LEVEL])
        in ASCEND until SKILL -> NextStep.Ascend(servants[action - ASCEND])
        in SKILL until COLLECT -> (action - SKILL).let { NextStep.RaiseSkill(servants[it / SKILLS], it % SKILLS + 1) }
        in COLLECT until EMBERS -> collect(slots[action - COLLECT])
        EMBERS -> NextStep.Farm(DailyQuest.Kind.Embers, farmLevel)
        QP -> NextStep.Farm(DailyQuest.Kind.Qp, farmLevel)
        else -> throw IllegalArgumentException("There is no action $action")
    }

    /**
     * The best quest may be too hard, or not be there on this day. So the next ones of this servant follow, and after a defeat, where
     * only daily quests are possible, those of the others too.
     */
    private fun collect(candidate: Candidate): NextStep {
        require(candidate.sources.isNotEmpty()) { "There is nothing to farm for No.${candidate.owned.number}" }
        if (question.ahead != null) {
            val quest = candidate.sources.firstOrNull { it is FarmQuest.Daily || isEasy(it) } ?: return NextStep.Fight

            return candidate.farming(quest).run { NextStep.Collect(this.quest, times) }
        }
        val dailies = (listOf(candidate) + slots).flatMap { it.sources }.filterIsInstance<FarmQuest.Daily>()

        return NextStep.Farm(
            DailyQuest.Kind.Training,
            dailies.first().level,
            dailies.mapNotNull { it.className }.distinct(),
        )
    }

    companion object {
        const val OBS_SIZE = 338
        const val ACTIONS = 75

        /** Fight, for each slot a level, an ascension, three skills and its materials, and then embers and QP */
        private const val SLOTS = 12
        private const val SKILLS = 3
        private const val FIGHT = 0
        private const val LEVEL = 1
        private const val ASCEND = LEVEL + SLOTS
        private const val SKILL = ASCEND + SLOTS
        private const val COLLECT = SKILL + SKILLS * SLOTS
        private const val EMBERS = COLLECT + SLOTS
        private const val QP = EMBERS + 1

        // The limits of the training, see `chaldeas_curriculum.py`
        private const val UPCOMING = 30
        private const val SOON = 5
        private const val MAIN = 5
        private const val MAX_LOSSES = 3
        private const val MAX_DEFEATS = 5
        private const val MIN_EMBERS = 10
        private const val MIN_QP = 100_000
        private const val MIN_DROP = .05

        private val Boolean.number get() = if (this) 1.0 else 0.0
        private fun Number.share(most: Int) = (toDouble() / most).coerceAtMost(1.0)
    }
}
