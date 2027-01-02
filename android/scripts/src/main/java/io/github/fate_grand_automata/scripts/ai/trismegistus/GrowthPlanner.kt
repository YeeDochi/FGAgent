package io.github.fate_grand_automata.scripts.ai.trismegistus

import io.github.fate_grand_automata.scripts.ai.sheba.Deck
import io.github.fate_grand_automata.scripts.ai.sheba.DeckBuilder
import io.github.fate_grand_automata.scripts.ai.sheba.DeckEncoder
import io.github.fate_grand_automata.scripts.ai.sheba.DeckForecast
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.DeckPlanner
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRating
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRoster
import io.github.fate_grand_automata.scripts.ai.sheba.FRONT_SIZE
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCost
import io.github.fate_grand_automata.scripts.fgagent.growth.GrowthCosts
import io.github.fate_grand_automata.scripts.fgagent.growth.Stock
import io.github.fate_grand_automata.scripts.fgagent.growth.ascensionsDone
import io.github.fate_grand_automata.scripts.fgagent.growth.farmClasses
import io.github.fate_grand_automata.scripts.fgagent.growth.openSkills
import kotlin.math.max

/**
 * What is known besides the account.
 *
 * @param losses how often the battle was lost since somebody was raised
 * @param ap `null` = not known
 * @param apples how many may be eaten
 * @param mayUseMaterials whether ascensions and skills may be paid for. Without that, and without farming for them, it looks
 * for another way
 */
data class GrowthFacts(
    val losses: Int = 0,
    val ap: Int? = null,
    val apples: Int = 0,
    val mayUseMaterials: Boolean = true,
)

/**
 * What to do next for a battle.
 *
 * @param servant who should be raised, a collection number, and [level] = the one now
 * @param isAscension whether that takes an ascension, because the level is at its limit
 * @param skill which one to raise, from 1
 * @param gain how much more often the party wins with that servant raised as far as possible
 * @param farmLevel the hardest daily quest for this party: at most as high as its servants are on average
 * @param helps whether it is worth it: `false` if raising that servant hardly changes the battle, or if there is enough of what
 * would be farmed. The model farms embers for a hard battle even if there are plenty, because nobody it could raise has levels
 * left
 * @param classes training grounds worth a visit, the best first. Not all are open every day
 * @param missing what is still to be got for each ascension and skill that would help the party, the most helpful first.
 * Trismegistus does not know about the materials that only free quests have
 */
data class GrowthAdvice(
    val action: GrowthAction,
    val servant: Int?,
    val level: Int?,
    val isAscension: Boolean,
    val gain: Double,
    val farmLevel: Int,
    val helps: Boolean,
    val state: GrowthState,
    val skill: Int? = null,
    val classes: List<String> = emptyList(),
    val missing: List<GrowthCost> = emptyList(),
)

/**
 * What Trismegistus gets to see, and what its answer needs besides.
 *
 * @param skills of each candidate, the one that helps most of those that can be raised now
 * @param classes training grounds with something that is missing for the party
 * @param missing see [GrowthAdvice]
 */
internal class GrowthOutlook(
    val state: GrowthState,
    val skills: List<Int?>,
    val classes: List<String>,
    val missing: List<GrowthCost>,
)

/**
 * Asks Trismegistus whether to fight, whom to raise or what to farm. This is `harness/growth.py` in FGAgent, and both have to
 * decide the same. Nothing here touches the game.
 *
 * @param rating Sheba, for the chances to win now and with raised servants
 */
class GrowthPlanner(
    private val book: DeckBook,
    private val costs: GrowthCosts,
    private val rating: DeckRating,
    private val policy: GrowthPolicy,
) {
    /**
     * @param isUseful whether to raise this servant at all, a collection number. If not, the model is asked again without them
     * @throws IllegalArgumentException if nobody of the account is known, or no party fits the limit
     */
    fun advise(
        account: Account,
        quest: DeckQuest,
        facts: GrowthFacts = GrowthFacts(),
        limit: DeckLimit? = null,
        isUseful: (Int) -> Boolean = { true },
    ): GrowthAdvice {
        val outlook = outlook(account, quest, facts, limit)
        val state = outlook.state
        val useless = mutableSetOf<Int>()
        fun ask() = state.action(policy.decide(state.observation(), state.mask(useless)))
        var answer = ask()
        while (answer.second?.let { !isUseful(it.servant) } == true) {
            useless += answer.second!!.servant
            answer = ask()
        }
        val (action, who) = answer
        val gain = (if (action == GrowthAction.SkillUp) who?.skillWin else who?.levelWin) ?: 0.0
        val levels = state.candidates.filter { it.isInParty }.map { it.level }

        return GrowthAdvice(
            action = action,
            servant = who?.servant,
            level = who?.level,
            isAscension = action == GrowthAction.LevelUp && who?.canLevel == false,
            gain = gain,
            farmLevel = DailyQuest.LEVELS.lastOrNull { it <= levels.average() } ?: DailyQuest.LEVELS.first(),
            helps = when (action) {
                GrowthAction.Fight -> true
                GrowthAction.LevelUp, GrowthAction.SkillUp -> gain >= MIN_GAIN
                GrowthAction.FarmEmbers -> state.needsEmbers
                GrowthAction.FarmQp -> state.needsQp
                GrowthAction.FarmMaterials -> state.needsMaterials
            },
            state = state,
            skill = who.takeIf { action == GrowthAction.SkillUp }?.let { outlook.skills[state.candidates.indexOf(it)] },
            classes = if (action == GrowthAction.FarmMaterials) outlook.classes else emptyList(),
            missing = outlook.missing,
        )
    }

    /** How often the best party of the account wins. It throws what [advise] throws. */
    fun chance(account: Account, quest: DeckQuest, limit: DeckLimit?) =
        Standing(account, quest, limit).now.win.toDouble()

    /** The best party of an account for a battle, as Sheba sees it. @param now how that one would do */
    private inner class Standing(account: Account, val quest: DeckQuest, val limit: DeckLimit?) {
        val roster = DeckRoster.of(account, book)
        val builder: DeckBuilder
        private val encoder = DeckEncoder(book, quest)
        val party: Deck
        val now: DeckForecast

        init {
            require(roster.servants.isNotEmpty()) { "The account has no servant that the simulator knows" }
            builder = DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit)
            val parties = builder.parties()
            require(parties.isNotEmpty()) { "No party of this account fits the cost of ${limit?.limit}" }
            val forecasts = rate(parties)
            val best = parties.indices.maxWith(compareBy(ORDER) { forecasts[it] })
            party = parties[best]
            now = forecasts[best]
        }

        fun rate(parties: List<Deck>) =
            if (parties.isEmpty()) emptyList() else rating.rate(parties.map(encoder::encode))

        /** Ways to use a raised or a new servant */
        fun ways(servant: DeckServant?, raised: DeckServant?) = if (raised == null) {
            emptyList()
        } else {
            party.with(servant, raised).filter { limit == null || limit.fits(it.members, it.ces) }
        }
    }

    /**
     * How much more often the battle is won after eleven summons on each banner. Whoever comes is taken as raised to its own
     * highest level, with skills at 1, because embers are the next thing to do.
     *
     * @param pickups collection numbers of those whom the banners pick up
     * @return only banners with somebody who helps. Those whom the account has already, and those that the simulator doesn't
     * know, count for nothing
     */
    fun ratePickups(
        account: Account,
        quest: DeckQuest,
        pickups: List<List<Int>>,
        limit: DeckLimit? = null,
    ): Map<List<Int>, Double> {
        val standing = Standing(account, quest, limit)
        val have = account.servants.map { it.number }.toSet()
        val gains = (pickups.flatten().toSet() - have).associateWith { number ->
            val rarity = book.servant(number, DeckGrowth(level = 1))?.rarity ?: return@associateWith 0.0
            val new = book.servant(number, DeckGrowth(level = book.naturalLevel(rarity)))
            val gain = Gain.of(standing.rate(standing.ways(null, new)), standing.now).win

            if (gain >= MIN_GAIN) gain * (PICKUP_CHANCE[rarity] ?: 0.0) else 0.0
        }

        return pickups.associateWith { banner -> ELEVEN * banner.sumOf { gains[it] ?: 0.0 } }.filterValues { it > 0 }
    }

    internal fun outlook(account: Account, quest: DeckQuest, facts: GrowthFacts, limit: DeckLimit?): GrowthOutlook {
        val standing = Standing(account, quest, limit)
        val roster = standing.roster
        val party = standing.party
        val now = standing.now
        val stock = Stock(account)
        fun isPayable(cost: GrowthCost?) = facts.mayUseMaterials && stock.has(cost)

        // The party comes first, as in the lessons of the model, then those who gain the most
        val others = DeckPlanner(
            book,
            rating,
        ).candidates(roster.servants, standing.builder, quest, roster.servants.size).map {
            it.before
        }
        val chosen = (party.members + others.filter { it !in party.members }).take(GrowthState.SLOTS)
        val qp = (account.qp ?: 0).coerceAtMost(Int.MAX_VALUE.toLong()).toInt()
        val embers = account.materials.embers.values.sum()
        val limits = account.servants.associate { it.number to it.maxLevel }
        // What stands between them and more levels
        val ascensions = chosen.map { servant ->
            val natural = book.naturalLevel(servant.rarity)
            val cap = limits.getValue(servant.number)
            costs.ascension(servant.number, ascensionsDone(natural, cap))
                .takeIf { servant.growth.level in cap until natural }
        }
        // The skills that can be raised now
        val ready = chosen.map { servant ->
            servant.growth.open().filter { qp >= SKILL_QP && isPayable(costs.skill(servant, it)) }
        }
        val ways = chosen.zip(ready).map { (servant, skills) ->
            raised(servant, skills).map { standing.ways(servant, it) }
        }
        val rated = standing.rate(ways.flatten().flatten()).iterator()
        val results = ways.map { kinds -> kinds.map { kind -> kind.map { rated.next() } } }
        val gains = results.map { kinds -> kinds.map { Gain.of(it, now) } }
        val skills = results.zip(ready).map { (kinds, skills) ->
            val best = kinds.drop(2).map { it.maxWithOrNull(ORDER) ?: DeckForecast(0f, 0f) }
            skills.indices.maxWithOrNull(compareBy(ORDER) { best[it] })?.let(skills::get)
        }

        val candidates = chosen.mapIndexed { i, servant ->
            val (byLevel, bySkill) = gains[i]
            val growth = servant.growth
            val natural = book.naturalLevel(servant.rarity)
            val cap = limits.getValue(servant.number)
            GrowthCandidate(
                servant = servant.number,
                isInParty = i < party.members.size,
                rarity = servant.rarity,
                level = growth.level,
                naturalLevel = natural,
                ascension = ascensionsDone(natural, cap),
                skillLevel = growth.skills.average(),
                np = growth.np,
                advantage = book.rules.advantage(servant, quest.boss),
                levelWin = byLevel.win,
                levelStrength = byLevel.strength,
                skillWin = bySkill.win,
                canLevel = growth.level < minOf(cap, natural) && embers >= MIN_EMBERS && qp >= LEVEL_QP,
                canAscend = qp >= ASCENSION_QP && isPayable(ascensions[i]),
                canSkill = ready[i].isNotEmpty(),
                isSupport = !servant.np.deals,
            )
        }

        val needsEmbers = embers < MIN_EMBERS && candidates.any { it.level < it.naturalLevel }
        // What the party still needs, for those whom it helps. In the lessons of the model QP and embers come before materials
        val members = candidates.indices.filter { candidates[it].isInParty }
        val wanted = members.map { candidates[it].levelWin to ascensions[it] } + members.flatMap { i ->
            chosen[i].growth.open().map { candidates[i].skillWin to costs.skill(chosen[i], it) }
        }
        val missing = wanted.filter { it.first >= MIN_GAIN }.sortedByDescending { it.first }.mapNotNull { it.second }
        val classes =
            if (facts.mayUseMaterials) farmClasses(missing, stock, DailyQuest.CLASSES) else emptyList()

        val state = GrowthState(
            win = now.win.toDouble(),
            strength = now.strength.toDouble(),
            questHp = quest.enemies.sumOf { it.totalHp },
            waves = quest.waves.size,
            breakBars = quest.enemies.sumOf { it.bars.size },
            // The others are battles of the story, "<quest id>/<phase>"
            isBoss = quest.boss.bars.isNotEmpty() || '/' !in quest.key,
            qp = qp,
            embers = embers,
            ap = facts.ap ?: UNKNOWN_AP,
            apples = facts.apples,
            servants = roster.servants.size,
            partyLevel = candidates.take(PARTY).map { minOf(it.level.toDouble() / it.naturalLevel, 1.0) }.average(),
            needsEmbers = needsEmbers,
            needsQp = qp < ASCENSION_QP,
            needsMaterials = classes.isNotEmpty() && !needsEmbers && qp >= ASCENSION_QP,
            losses = facts.losses,
            candidates = candidates,
        )

        val toGet = missing.takeIf { facts.mayUseMaterials }.orEmpty().map(stock::missing)
            .filter { it.qp > 0 || it.items.isNotEmpty() }

        return GrowthOutlook(state, skills, classes, toGet)
    }

    private fun DeckGrowth.open() = openSkills(skills, lockedSkills)
    private fun GrowthCosts.skill(servant: DeckServant, skill: Int) =
        skill(servant.number, servant.growth.skills[skill - 1])

    private class Gain(val win: Double, val strength: Double) {
        companion object {
            /** Nobody gets worse by it, and the model has never seen that. */
            fun of(forecasts: List<DeckForecast>, now: DeckForecast): Gain {
                val best = forecasts.maxWithOrNull(ORDER) ?: return Gain(0.0, 0.0)

                return Gain(max(best.win.toDouble() - now.win, 0.0), max(best.strength.toDouble() - now.strength, 0.0))
            }
        }
    }

    /**
     * With all levels, then with the best skills, then with only one of [skills] as good as it gets. `null` if there is
     * nothing left to raise
     */
    private fun raised(servant: DeckServant, skills: List<Int>): List<DeckServant?> {
        val now = servant.growth
        val natural = book.naturalLevel(servant.rarity)
        fun with(growth: DeckGrowth) = book.servant(servant.number, growth)

        return listOf(
            // Ascending unlocks the skills
            if (now.level < natural) with(now.copy(level = natural, lockedSkills = emptyList())) else null,
            if (now.skills.min() <
                GrowthCandidate.MAX_SKILL
            ) {
                with(now.copy(skills = List(3) { GrowthCandidate.MAX_SKILL }))
            } else {
                null
            },
        ) + skills.map { skill ->
            with(
                now.copy(
                    skills = now.skills.mapIndexed { i, level ->
                        if (i == skill - 1) GrowthCandidate.MAX_SKILL else level
                    },
                ),
            )
        }
    }

    /** Where it stands already, and in every place of the front line. Craft Essences stay. */
    private fun Deck.with(servant: DeckServant?, raised: DeckServant): List<Deck> {
        val old = members.indexOf(servant).takeIf { it >= 0 }

        return (listOfNotNull(old) + (0 until minOf(FRONT_SIZE, members.size)).filter { it != old }).map { slot ->
            val new = members.toMutableList()
            // They change places
            if (old != null) new[old] = members[slot]
            new[slot] = raised
            Deck(new, ces)
        }
    }

    private companion object {
        val ORDER = compareBy<DeckForecast>({ it.strength }, { it.win })

        // From when on the model has learned that there is enough of something
        const val MIN_EMBERS = 10
        const val LEVEL_QP = 100_000
        const val ASCENSION_QP = 300_000
        const val SKILL_QP = 500_000

        /** Half of what the model takes for full. It only matters whether that is enough for a quest. */
        const val UNKNOWN_AP = 70
        const val PARTY = 6

        /** Raising somebody is worth it if the battle is won at least this much more often. */
        const val MIN_GAIN = 0.01

        /** How often one summon is this servant if it is picked up, by its rarity */
        val PICKUP_CHANCE = mapOf(5 to .008, 4 to .015, 3 to .04)
        const val ELEVEN = 11
    }
}
