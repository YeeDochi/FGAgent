package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.Deck
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBuilder
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckEncoder
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckForecast
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckLimit
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckPlanner
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckRating
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckRoster
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.decks.FRONT_SIZE
import kotlin.math.max

/**
 * What is known besides the account.
 *
 * Which materials an ascension or a skill takes is in none of our files, so both are only recommended for servants who were
 * seen to have everything.
 *
 * @param losses how often the battle was lost since somebody was raised
 * @param ap `null` = not known
 * @param apples how many may be eaten
 * @param ascendable collection numbers of those who have the materials for it, and [skillable] the same for skills
 * @param needsMaterials whether somebody of the party was seen to need more of them
 */
data class GrowthFacts(
    val losses: Int = 0,
    val ap: Int? = null,
    val apples: Int = 0,
    val ascendable: Set<Int> = emptySet(),
    val skillable: Set<Int> = emptySet(),
    val needsMaterials: Boolean = false,
)

/**
 * What to do next for a battle.
 *
 * @param servant who should be raised, a collection number, and [level] = the one now
 * @param isAscension whether that takes an ascension, because the level is at its limit
 * @param gain how much more often the party wins with that servant raised as far as possible
 * @param farmLevel the hardest daily quest for this party: at most as high as its servants are on average
 * @param helps whether it is worth it: `false` if raising that servant hardly changes the battle, or if there is enough of what
 * would be farmed. The model farms embers for a hard battle even if there are plenty, because nobody it could raise has levels
 * left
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
) {
    /** Nothing here can do an ascension or raise a skill. */
    val isByHand get() = isAscension || action == GrowthAction.SkillUp
}

/**
 * Asks Trismegistus whether to fight, whom to raise or what to farm. This is `harness/growth.py` in FGAgent, and both have to
 * decide the same. Nothing here touches the game.
 *
 * @param rating Sheba, for the chances to win now and with raised servants
 */
class GrowthPlanner(private val book: DeckBook, private val rating: DeckRating, private val policy: GrowthPolicy) {
    /** @throws IllegalArgumentException if nobody of the account is known, or no party fits the limit */
    fun advise(
        account: Account,
        quest: DeckQuest,
        facts: GrowthFacts = GrowthFacts(),
        limit: DeckLimit? = null,
    ): GrowthAdvice {
        val state = state(account, quest, facts, limit)
        val (action, who) = state.action(policy.decide(state.observation(), state.mask()))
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
        )
    }

    internal fun state(account: Account, quest: DeckQuest, facts: GrowthFacts, limit: DeckLimit?): GrowthState {
        val roster = DeckRoster.of(account, book)
        require(roster.servants.isNotEmpty()) { "The account has no servant that the simulator knows" }
        val builder = DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit)
        val encoder = DeckEncoder(book, quest)
        val parties = builder.parties()
        require(parties.isNotEmpty()) { "No party of this account fits the cost of ${limit?.limit}" }
        val forecasts = rating.rate(parties.map(encoder::encode))
        val best = parties.indices.maxWith(compareBy(ORDER) { forecasts[it] })
        val party = parties[best]
        val now = forecasts[best]

        // The party comes first, as in the lessons of the model, then those who gain the most
        val others = DeckPlanner(book, rating).candidates(roster.servants, builder, quest, roster.servants.size).map {
            it.before
        }
        val chosen = (party.members + others.filter { it !in party.members }).take(GrowthState.SLOTS)
        val ways = chosen.map { servant ->
            raised(servant).map { new ->
                if (new ==
                    null
                ) {
                    emptyList()
                } else {
                    party.with(servant, new).filter {
                        limit == null ||
                            limit.fits(it.members, it.ces)
                    }
                }
            }
        }
        val rated = rating.rate(ways.flatten().flatten().map(encoder::encode)).iterator()
        val gains = ways.map { kinds -> kinds.map { kind -> Gain.of(kind.map { rated.next() }, now) } }

        val qp = account.qp ?: 0
        val embers = account.materials.embers.values.sum()
        val limits = account.servants.associate { it.number to it.maxLevel }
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
                ascension = (ASCENSIONS - Math.floorDiv(natural - cap, ASCENSION_LEVELS)).coerceIn(0, ASCENSIONS),
                skillLevel = growth.skills.average(),
                np = growth.np,
                advantage = book.rules.advantage(servant, quest.boss),
                levelWin = byLevel.win,
                levelStrength = byLevel.strength,
                skillWin = bySkill.win,
                canLevel = growth.level < minOf(cap, natural) && embers >= MIN_EMBERS && qp >= LEVEL_QP,
                canAscend =
                growth.level in cap until natural && servant.number in facts.ascendable && qp >= ASCENSION_QP,
                canSkill =
                growth.skills.min() < GrowthCandidate.MAX_SKILL && servant.number in facts.skillable &&
                    qp >= SKILL_QP,
                isSupport = !servant.np.deals,
            )
        }

        return GrowthState(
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
            needsEmbers = embers < MIN_EMBERS && candidates.any { it.level < it.naturalLevel },
            needsQp = qp < ASCENSION_QP,
            needsMaterials = facts.needsMaterials,
            losses = facts.losses,
            candidates = candidates,
        )
    }

    private class Gain(val win: Double, val strength: Double) {
        companion object {
            /** Nobody gets worse by it, and the model has never seen that. */
            fun of(forecasts: List<DeckForecast>, now: DeckForecast): Gain {
                val best = forecasts.maxWithOrNull(ORDER) ?: return Gain(0.0, 0.0)

                return Gain(max(best.win.toDouble() - now.win, 0.0), max(best.strength.toDouble() - now.strength, 0.0))
            }
        }
    }

    /** With all levels, then with the best skills. `null` if there is nothing left to raise */
    private fun raised(servant: DeckServant): List<DeckServant?> {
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
        )
    }

    /** Ways to use a raised servant: where it stands already, and in every place of the front line. Craft Essences stay. */
    private fun Deck.with(servant: DeckServant, raised: DeckServant): List<Deck> {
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
        const val ASCENSIONS = 4
        const val ASCENSION_LEVELS = 10
        const val PARTY = 6

        /** Raising somebody is worth it if the battle is won at least this much more often. */
        const val MIN_GAIN = 0.01
    }
}
