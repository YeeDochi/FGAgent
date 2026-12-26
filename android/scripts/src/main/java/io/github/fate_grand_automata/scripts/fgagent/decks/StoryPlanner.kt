package io.github.fate_grand_automata.scripts.fgagent.decks

import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import java.util.Locale

/** A servant in the support list. */
data class StoryFriend(val servant: Int, val level: Int) {
    /** Only the level is read. Skills are usually raised along with it. */
    internal val growth get() = DeckGrowth(level, skills = List(3) { ((level + 5) / 10).coerceIn(1, 10) })
}

/**
 * Whom to take to a story battle.
 *
 * @param members the own servants, two for the front line first
 * @param friends the strength with each, the best first
 * @param before the chance to win with the party of the last battle, `null` = there is none
 * @param after and with the best one, which may be another
 * @param isKept whether it is still that party
 */
class StoryParty(
    val battle: String,
    val friend: StoryFriend,
    val members: List<PartyMember>,
    val forecast: DeckForecast,
    val friends: List<Pair<StoryFriend, Float>> = emptyList(),
    val before: Float? = null,
    val after: Float? = null,
    val isKept: Boolean = false,
) {
    /**
     * Why this friend, and why this party, for the player.
     *
     * @param name of a servant by its collection number
     */
    fun reasons(name: (Int) -> String): List<String> {
        fun percent(win: Float) = "${Math.rint(100.0 * win).toInt()}%"

        fun points(strength: Float) = "%.1f점".format(Locale.ROOT, 100.0 * strength)

        val others = friends.drop(1).take(2).joinToString { (friend, strength) ->
            "${name(friend.servant)} ${points(strength)}"
        }
        val why = "프렌드: ${name(friend.servant)} Lv.${friend.level}. 예상 승률 ${percent(forecast.win)}, " +
            "점수 ${points(forecast.strength)}(승률, 턴 수, 생존)" +
            if (others.isEmpty()) "" else "으로 ${friends.size}명 중 가장 높음. 다음 후보: $others"
        val party = if (before == null || after == null) {
            "파티: 이 전투에 맞춰 새로 짬"
        } else {
            "파티: ${if (isKept) "그대로 둠" else "바꿈"}. 예상 승률이 지금 파티로는 ${percent(before)}, 새로 짜면 ${percent(after)}"
        }

        return listOf(why, party)
    }
}

/**
 * Sheba's part before a story battle: which friend to borrow, and which own servants go with them.
 *
 * It rates the good parties that [DeckBuilder] makes of the account, each with every friend who was seen in the support list.
 * This is `plan` of `harness/story_party.py` in FGAgent, and both have to choose the same.
 */
class StoryPlanner(
    private val book: DeckBook,
    private val rating: DeckRating,
    private val keepWithin: Double = KEEP_WITHIN,
) {
    /**
     * @param limit what the own servants may cost, if that is known
     * @param current the own servants of the last battle. They stay if they are about as likely to win, because it takes the
     * game more than a minute to change them
     * @throws IllegalArgumentException if there is no such party
     */
    fun plan(
        roster: DeckRoster,
        quest: DeckQuest,
        friends: List<StoryFriend>,
        limit: DeckLimit? = null,
        current: List<PartyMember> = emptyList(),
    ): StoryParty {
        val guests = friends.mapNotNull { friend -> book.servant(friend.servant, friend.growth)?.let { friend to it } }
        require(guests.isNotEmpty()) { "There is nobody to borrow whom the simulator knows" }

        val same = current.takeIf { it.size >= FRIEND_PLACE }?.let { roster.same(it) }
            ?.takeIf { limit == null || limit.fits(it.members, it.ces) }
        val parties =
            listOfNotNull(same) +
                DeckBuilder(book, quest, roster.servants, roster.craftEssences, limit).partiesForSupport()
                    .filter { it.members.size >= FRIEND_PLACE && !it.isSame(same) }
        require(parties.isNotEmpty()) {
            "The account has too few servants for a party" + limit?.let { " that costs at most ${it.limit}" }.orEmpty()
        }

        val encoder = DeckEncoder(book, quest)
        val options = guests.flatMap { (friend, servant) ->
            parties.map { Triple(friend, it, encoder.encode(it.with(servant))) }
        }
        val forecasts = rating.rate(options.map { it.third })
        val order = compareBy<Int>({ forecasts[it].strength }, { forecasts[it].win })
        val new = options.indices.maxWith(order)
        // With each friend, it is the first one
        val old = same?.let { options.indices.step(parties.size).maxWith(order) }
        val isKept = old != null && forecasts[old].win.toDouble() >= forecasts[new].win - keepWithin
        val best = if (isKept) old else new
        val (friend, party, _) = options[best]
        // Of each friend with this party, or the best one for that friend
        val each = guests.indices.map {
            it * parties.size
        }.map { if (isKept) it else (it until it + parties.size).maxWith(order) }
        val members = party.members.zip(party.ces) { servant, ce ->
            PartyMember(servant.number, servant.growth.level, ce?.number, ce?.full == true)
        }

        return StoryParty(
            quest.key,
            friend,
            members,
            forecasts[best],
            friends = each.sortedWith(order.reversed()).map { options[it].first to forecasts[it].strength },
            before = old?.let { forecasts[it].win },
            after = old?.let { forecasts[new].win },
            isKept = isKept,
        )
    }

    /** These servants with their Craft Essences as they are today. `null` if the account does not have them all. */
    private fun DeckRoster.same(party: List<PartyMember>): Deck? {
        val left = craftEssences.toMutableList()
        val ces = party.map { member ->
            member.craftEssence?.let { number ->
                val ce = left.firstOrNull { it.number == number && it.full == member.isFull } ?: return null
                left.remove(ce)
                ce
            }
        }
        val members = party.map { member -> servants.firstOrNull { it.number == member.servant } ?: return null }

        return Deck(members, ces)
    }

    private fun Deck.isSame(other: Deck?) = other != null && members == other.members && ces == other.ces

    private fun Deck.with(friend: DeckServant) = Deck(
        members.take(FRIEND_PLACE) + friend + members.drop(FRIEND_PLACE),
        ces.take(FRIEND_PLACE) + null + ces.drop(FRIEND_PLACE),
    )
}

/** In the front line, from 0. The model rates every place in it the same. */
private const val FRIEND_PLACE = 2

/** How much less likely to win the party of the last battle may be if it stays. `harness/story_party.py` says why. */
private const val KEEP_WITHIN = .1
