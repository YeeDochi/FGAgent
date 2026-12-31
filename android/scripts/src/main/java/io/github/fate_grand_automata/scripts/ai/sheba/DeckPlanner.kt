package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.OwnedServant
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckBook
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckRankUps
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import kotlin.math.max

/**
 * A servant that is worth raising.
 *
 * @param grails how many Holy Grails that takes. The app never uses any.
 * @param forecast of the best party with the raised servant
 */
class DeckUpgrade(
    val before: DeckServant,
    val after: DeckServant,
    val grails: Int,
    val countersBoss: Boolean,
    val isInParty: Boolean,
    val forecast: DeckForecast,
)

/** @param upgrades the best first. Each is rated on its own. */
class DeckPlan(val deck: Deck, val forecast: DeckForecast, val upgrades: List<DeckUpgrade>) {
    /** Whether to fight now, or to raise somebody first */
    val isReady get() = forecast.win >= READY

    companion object {
        const val READY = .8f
    }
}

/** What is needed from the account to rate its parties. */
class DeckRoster internal constructor(
    val servants: List<DeckServant>,
    val craftEssences: List<DeckCeKey>,
    /** Collection numbers of servants that nothing is known about, usually because they are new */
    val unknown: List<Int> = emptyList(),
) {
    companion object {
        fun of(account: Account, book: DeckBook): DeckRoster {
            val (known, unknown) = account.servants.partition { book.knows(it.number) }

            return DeckRoster(
                servants = known.mapNotNull { book.servant(it.number, it.growth()) },
                craftEssences = account.craftEssences.flatMap { ce ->
                    listOf(
                        DeckCeKey(ce.number, true, ce.level) to ce.fullCopies,
                        DeckCeKey(ce.number, false, ce.level) to ce.copies - ce.fullCopies,
                    )
                        .filter { (key, _) -> book.craftEssence(key) != null }
                        .flatMap { (key, count) -> List(count) { key } }
                },
                unknown = unknown.map { it.number },
            )
        }

        private fun OwnedServant.growth() = DeckGrowth(
            level = level,
            np = np,
            skills = skills,
            lockedSkills = lockedSkills,
            append2 = appends.getOrElse(1) { 0 },
            append3 = appends.getOrElse(2) { 0 },
            append4 = appends.getOrElse(3) { 0 },
            append5 = appends.getOrElse(4) { 0 },
            fouAtk = details?.fouAtk ?: 0,
            fouHp = details?.fouHp ?: 0,
            rankUps = details?.takeIf { AccountValue.RankUps !in it.unread }
                ?.let { DeckRankUps(it.skillUpgrades, it.npUpgrades) },
        )
    }
}

/**
 * Finds the party for a battle, and who should be raised for it: `plan_quest_attempt` of `orchestrator.py` in FGAgent.
 *
 * That one plays battles in the simulator. Here the party model says what would come out, which takes a moment instead of
 * minutes and is less certain. The model is better at telling good parties of a kind apart than at finding new ones, so it
 * chooses among the parties that the rules of thumb make.
 */
class DeckPlanner(private val book: DeckBook, private val rating: DeckRating) {
    /**
     * @param limit what the party may cost, if that is known
     * @throws IllegalArgumentException if nobody of the account is known, or no party fits the limit
     */
    fun plan(
        roster: DeckRoster,
        quest: DeckQuest,
        limit: DeckLimit? = null,
        maxUpgrades: Int = MAX_UPGRADES,
    ): DeckPlan {
        require(roster.servants.isNotEmpty()) { "The account has no servant that the simulator knows" }

        val builder = DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit)
        val encoder = DeckEncoder(book, quest)
        val parties = builder.parties()
        require(parties.isNotEmpty()) { "No party of this account fits the cost of ${limit?.limit}" }
        val forecasts = rating.rate(parties.map(encoder::encode))
        val best = parties.indices.maxWith(compareBy(ORDER) { forecasts[it] })
        val deck = parties[best]
        val now = forecasts[best]
        if (now.win >= DeckPlan.READY) return DeckPlan(deck, now, emptyList())

        val (candidates, options) = candidates(roster.servants, builder, quest, MAX_CANDIDATES)
            .map { up -> up to deck.with(up).filter { limit == null || limit.fits(it.members, it.ces) } }
            .filter { (_, ways) -> ways.isNotEmpty() }
            .unzip()
        val rated = rating.rate(options.flatten().map(encoder::encode)).iterator()
        val upgrades = candidates.zip(options) { up, ways ->
            DeckUpgrade(
                up.before,
                up.after,
                up.grails,
                up.countersBoss,
                up.before in deck.members,
                ways.map {
                    rated.next()
                }.maxWith(ORDER),
            )
        }.filter {
            it.forecast.win >= now.win &&
                (it.forecast.win - now.win >= MIN_GAIN || it.forecast.strength - now.strength >= MIN_GAIN)
        }

        return DeckPlan(deck, now, upgrades.sortedWith(compareByDescending(ORDER) { it.forecast }).take(maxUpgrades))
    }

    internal class Candidate(
        val before: DeckServant,
        val after: DeckServant,
        val grails: Int,
        val countersBoss: Boolean,
    )

    /** Those with the largest gain as a fighter or for the others, and with an advantage over the boss */
    internal fun candidates(
        roster: List<DeckServant>,
        builder: DeckBuilder,
        quest: DeckQuest,
        limit: Int,
    ): List<Candidate> {
        val found = roster.mapNotNull { s ->
            val raised = raised(s)?.let { book.servant(s.number, it) } ?: return@mapNotNull null
            Candidate(s, raised, grails(s, raised.growth.level), book.rules.advantage(s, quest.boss) > 1)
        }
        fun gains(score: (DeckServant) -> Double): List<Double> {
            val after = found.map { score(it.after) }
            val top = max(after.maxOrNull() ?: 0.0, 1e-9)
            return found.zip(after) { up, now -> (now - score(up.before)) / top }
        }
        val attack = gains(builder::attackScore)
        val support = gains(builder::supportScore)

        return found.indices
            .sortedByDescending { attack[it] + support[it] + if (found[it].countersBoss) CLASS_BONUS else 0.0 }
            .take(limit)
            .map(found::get)
    }

    /** @return what to raise next, `null` if there is nothing left */
    private fun raised(s: DeckServant): DeckGrowth? {
        val now = s.growth

        return when {
            // Ascending also unlocks the skills
            now.level < TARGET_LEVEL || now.skills.min() < TARGET_SKILL ->
                now.copy(
                    level = max(now.level, TARGET_LEVEL),
                    skills = List(3) {
                        TARGET_SKILL
                    },
                    lockedSkills = emptyList(),
                )

            now.append2 < TARGET_APPEND -> now.copy(append2 = TARGET_APPEND)

            else -> null
        }
    }

    private fun grails(s: DeckServant, target: Int): Int {
        val natural = book.naturalLevel(s.rarity)
        val caps = listOf(natural) + GRAIL_CAPS.filter { it > natural }
        val now = caps.firstOrNull { it >= s.growth.level } ?: s.growth.level

        return caps.count { it in now + 1..target }
    }

    /** Ways to use a raised servant: where it stands already, and in every place of the front line. Craft Essences stay. */
    private fun Deck.with(up: Candidate): List<Deck> {
        val old = members.indexOf(up.before).takeIf { it >= 0 }
        val raised = members.map { if (it === up.before) up.after else it }

        return listOfNotNull(old?.let { Deck(raised, ces) }) +
            (0 until minOf(FRONT_SIZE, members.size)).filter { it != old }.map { slot ->
                Deck(
                    raised.toMutableList().also {
                        // It changes places with that servant
                        if (old != null) it[old] = raised[slot]
                        it[slot] = up.after
                    },
                    ces,
                )
            }
    }

    companion object {
        const val MAX_CANDIDATES = 8
        const val MAX_UPGRADES = 5
        private const val TARGET_LEVEL = 80
        private const val TARGET_SKILL = 10
        private const val TARGET_APPEND = 10
        private const val CLASS_BONUS = .5
        private const val MIN_GAIN = .01f

        /** Level caps up to [TARGET_LEVEL], one for each Holy Grail */
        private val GRAIL_CAPS = listOf(70, 75, 80)

        private val ORDER = compareBy<DeckForecast>({ it.strength }, { it.win })
    }
}
