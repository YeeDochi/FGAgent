package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.ai.HandCard
import io.github.fate_grand_automata.scripts.enums.CardAffinityEnum
import io.github.fate_grand_automata.scripts.enums.CardTypeEnum
import io.github.fate_grand_automata.scripts.models.CommandCard
import io.github.fate_grand_automata.scripts.models.FieldSlot
import io.github.fate_grand_automata.scripts.models.ParsedCard

/** The five command cards as far as they could be read, from the left. */
data class SeenHand(val cards: List<Card>) {
    data class Card(
        val type: CardTypeEnum,
        /** 0 to 2, or `null` if it couldn't be told whose card it is */
        val slot: Int?,
        val affinity: CardAffinityEnum = CardAffinityEnum.Normal,
        /** Its servant can't act. The card can be played, but does nothing. */
        val isStunned: Boolean = false,
    ) {
        val isKnown get() = type != CardTypeEnum.Unknown && slot != null
    }

    /** The model can't be told about cards that weren't recognized. */
    val isComplete get() = cards.all { it.isKnown }

    /** Slots of those who can't act, as far as their cards show it */
    val stunned get() = cards.filter { it.isStunned }.mapNotNull { it.slot }.toSet()

    fun looksLike(other: SeenHand) = cards.zip(other.cards).all { (a, b) -> a.type == b.type && a.slot == b.slot }

    /**
     * The small cards show whose they are more clearly than the big ones if somebody carries many buffs, and their color is not
     * covered if somebody is stunned.
     */
    fun withOwnersFrom(other: SeenHand?) = SeenHand(
        cards.mapIndexed { i, big ->
            val small = other?.cards?.get(i)
            val isCovered = big.isStunned && big.type == CardTypeEnum.Unknown
            // An Order Change doesn't change the colors, but a skill may
            val isSame = small != null && (big.slot == null || small.slot == null || big.slot == small.slot)
            val card = if (isCovered && isSame) big.copy(type = small!!.type) else big
            val same = small?.takeIf { it.type == card.type }
            if (card.slot == null && same != null) card.copy(slot = same.slot) else card
        },
    )

    /**
     * What the model gets.
     *
     * Which card gets how many of the [stars] shows only on the card screen, and as text that nobody reads yet. So all
     * cards get the same. The first ones get those that are left over, to keep the sum right.
     */
    fun forModel(stars: Int) = cards.mapIndexed { i, card ->
        val all = stars.coerceIn(0, cards.size * MAX_CARD_STARS)
        HandCard(card.slot, card.type, all / cards.size + (if (i < all % cards.size) 1 else 0))
    }

    /**
     * The next cards for when the model can't be asked: NPs, then like FGA does by default: weak before neutral before
     * resisting enemies, then Buster, Arts, Quick. Stunned ones come last.
     */
    fun byPriority(readyNps: Set<CommandCard.NP>): List<CommandCard> {
        val faces = CommandCard.Face.list.withIndex().sortedWith(
            compareBy(
                { (i, _) -> cards[i].isStunned },
                { (i, _) -> AFFINITIES.indexOf(cards[i].affinity) },
                { (i, _) -> TYPES.indexOf(cards[i].type) },
            ),
        ).map { it.value }

        return (CommandCard.NP.list.filter { it in readyNps } + faces).take(CARDS_PER_TURN)
    }

    override fun toString() = cards.joinToString(" ") { card ->
        val type = when {
            !card.isStunned -> card.type.name
            card.type == CardTypeEnum.Unknown -> "stunned"
            else -> "stunned-${card.type}"
        }
        "$type${card.slot?.let { "(${it + 1})" } ?: "(?)"}"
    }

    companion object {
        const val CARDS_PER_TURN = 3
        private const val MAX_CARD_STARS = 10
        private val AFFINITIES = listOf(CardAffinityEnum.Weak, CardAffinityEnum.Normal, CardAffinityEnum.Resist)
        private val TYPES = listOf(CardTypeEnum.Buster, CardTypeEnum.Arts, CardTypeEnum.Quick, CardTypeEnum.Unknown)

        fun of(cards: List<ParsedCard>) = SeenHand(
            CommandCard.Face.list.map { face ->
                val card = cards.first { it.card == face }
                Card(card.type, card.fieldSlot?.index, card.affinity, card.isStunned)
            },
        )
    }
}

/** 0-based */
internal val FieldSlot.index get() = position - 1
