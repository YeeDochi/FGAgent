package io.github.fate_grand_automata.scripts.fgagent.party

import io.github.fate_grand_automata.scripts.fgagent.decks.DeckCeKey

/**
 * In which order a party is turned into another one, with as few as possible taken out. What a tap in the list does, as seen in the
 * game on 2026-12-31:
 *
 * - Somebody new takes the place of another one, whose Craft Essence stays there. So it is best if both have the same.
 * - Somebody who is in the party already changes places with the other one. Both keep their Craft Essences. It is the same with an
 *   empty place.
 * - Whoever is taken out takes the Craft Essence along.
 *
 * The game writes over the picture of a Craft Essence who wears it, so it can't be found until that servant has got another one or
 * has left.
 *
 * @param stay those of [members] who are already where they should be, by place
 * @param others who else is there
 * @param isCertain whether the Craft Essences of [others] are known. If not, one who seems to have none may have any
 * @param bare the places where the screen says that somebody has none
 * @param known the party that was put in last. The screen doesn't tell limit breaks for certain
 * @param readable the Craft Essences that would have been recognised
 * @param mixed see [mixedCraftEssences]
 */
internal class Replacing(
    members: List<PartyMember>,
    support: Int,
    stay: Map<Int, PartyMember>,
    private val others: Map<Int, ShownMember>,
    private val known: List<PartyMember>,
    private val isCertain: Boolean,
    private val bare: Set<Int>,
    private val readable: Set<DeckCeKey>,
    private val costs: PartyCosts,
    private val mixed: Set<Int> = emptySet(),
) {
    /**
     * @param isThere whether the servant has this place already
     * @param isMoving whether the servant comes from another place of the party
     * @param isWearing whether the servant has the right Craft Essence already, or should have none
     * @param costBefore of all but those who stay, before this step
     */
    class Step(
        val place: Int,
        val member: PartyMember,
        val isThere: Boolean,
        val isMoving: Boolean,
        val isWearing: Boolean,
        val costBefore: Int,
    )

    /** @param from the place where they were at first, for those who aren't new */
    private class Now(val servant: Int, val craftEssence: Int?, val from: Int?, val isSure: Boolean) {
        val shown get() = ShownMember(servant, craftEssence)
    }

    /** The places that have to be empty before the first step */
    val emptied: Set<Int>
    val steps: List<Step>
    private val goals: Map<Int, PartyMember>
    private val wanted = members.map { it.servant }.toSet()

    init {
        val front = if (support < FRONT) FRONT - 1 else FRONT
        val (freeFront, freeReserve) = (PLACES - support - stay.keys).partition { it < FRONT }
        goals = goals(freeFront, members.take(front) - stay.values.toSet()) +
            goals(freeReserve, members.drop(front) - stay.values.toSet())

        val out = (others.keys - goals.keys).toMutableSet()
        var found = stepsWithout(out)
        while (found == null) {
            found = stepsWithout(out)
        }
        steps = found
        emptied = out
    }

    /**
     * Whoever is in one of these [places] already stays there. The others go where the right Craft Essence is, if that is known: it
     * stays there for them, and to look for one takes longer than anything else.
     */
    private fun goals(places: List<Int>, missing: List<PartyMember>): Map<Int, PartyMember> {
        val goals = mutableMapOf<Int, PartyMember>()
        fun match(isRight: (ShownMember?, Int, PartyMember) -> Boolean) {
            for (member in missing - goals.values.toSet()) {
                val place = places.find { it !in goals && isRight(others[it], it, member) } ?: continue
                goals[place] = member
            }
        }
        match { who, _, member -> who?.servant == member.servant }
        match { who, place, member -> who != null && who.servant !in wanted && who.at(place).suits(member) }
        match { _, _, _ -> true }

        return goals
    }

    private fun ShownMember.at(place: Int) =
        Now(servant, craftEssence, place, isCertain || craftEssence != null || place in bare)

    /** @param out the places that are emptied first. If that isn't enough, one more is put into it, and there is no result */
    private fun stepsWithout(out: MutableSet<Int>): List<Step>? {
        val now = others.filterKeys { it !in out }
            .mapValues { (place, who) -> who.at(place) }
            .toMutableMap()
        val waiting = goals.toMutableMap()
        val steps = mutableListOf<Step>()
        fun cost(place: Int) = now[place]?.run { costs.of(servant, craftEssence) } ?: 0
        while (waiting.isNotEmpty()) {
            val inTheWay = waiting.mapValues { (place, member) -> now.inTheWay(place, member, waiting.keys) }
            // Whoever makes the party cheaper goes first, so that it costs as little as possible on the way
            val place = waiting.keys.filter { inTheWay.getValue(it).isEmpty() }
                .minByOrNull { costs.of(listOf(waiting.getValue(it))) - cost(it) }
            if (place == null) {
                val blocking = inTheWay.values.flatten().mapNotNull { it.from }
                out += blocking.groupingBy { it }.eachCount().maxBy { it.value }.key

                return null
            }
            val member = waiting.remove(place)!!
            val from = now.entries.find { it.value.servant == member.servant }?.key
            val isMoving = from != null && from != place
            val isWearing = member.craftEssence == null || now[from ?: place]?.suits(member) == true
            steps += Step(place, member, from == place, isMoving, isWearing, now.keys.sumOf(::cost))
            if (isMoving) now.swap(place, from!!)
            now[place] = Now(member.servant, member.craftEssence, from = null, isSure = true)
        }

        return steps
    }

    private fun MutableMap<Int, Now>.swap(place: Int, from: Int) {
        val other = this[place]
        this[place] = getValue(from)
        if (other == null) remove(from) else this[from] = other
    }

    /**
     * Those because of whom this [member] can't get the [place] and the Craft Essence yet. Whoever is not in one of the places that
     * are [waiting] has got what they should have, and then the player has more than one of that Craft Essence.
     */
    private fun Map<Int, Now>.inTheWay(place: Int, member: PartyMember, waiting: Set<Int>): List<Now> {
        // The Craft Essence that is in the place once the servant is there
        val own = values.find { it.servant == member.servant } ?: this[place]
        if (own?.suits(member) == true) return emptyList()
        val isFree = if (member.craftEssence == null) {
            own == null || (own.isSure && own.craftEssence == null)
        } else {
            own?.mayWear(member) != true
        }

        return listOfNotNull(own.takeUnless { isFree }) +
            filterKeys { it in waiting }.values.filter { it !== own && it.mayWear(member) }
    }

    /** Whether this [member] can have what they wear, either as the same servant or as the one who takes the place */
    private fun Now.suits(member: PartyMember) = isSure && when {
        servant == member.servant -> shown.isRight(member, known, mixed)

        craftEssence == null -> member.craftEssence == null

        // Of another one's, only that party can tell the limit breaks
        else -> craftEssence == member.craftEssence && known.lastOrNull { it.shown == shown }?.isFull == member.isFull
    }

    private fun Now.mayWear(member: PartyMember) = when {
        member.craftEssence == null -> false
        craftEssence != null -> craftEssence == member.craftEssence
        else -> !isSure && DeckCeKey(member.craftEssence, member.isFull) !in readable
    }
}
