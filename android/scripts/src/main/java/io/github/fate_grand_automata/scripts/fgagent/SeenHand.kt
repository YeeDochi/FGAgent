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
        /** As the card itself shows them, 0 to 10. `null` if they couldn't be read */
        val stars: Int? = null,
        /** Collection number of its command code, 0 = none. `null` if it couldn't be told */
        val code: Int? = null,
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
            val owned = if (card.slot == null && same != null) card.copy(slot = same.slot) else card
            if (owned.code == null && same?.slot == owned.slot) owned.copy(code = same?.code) else owned
        },
    )

    /**
     * What the model gets.
     *
     * @param stars of all cards together, `null` if that couldn't be read
     * @param shown how many each card has, where [cards] don't know it themselves
     */
    fun forModel(stars: Int?, shown: List<Int?> = emptyList()): List<HandCard> {
        val shares = shares(stars, cards.mapIndexed { i, card -> card.stars ?: shown.getOrNull(i) })

        return cards.zip(shares) { card, share -> HandCard(card.slot, card.type, share, card.code) }
    }

    /**
     * If too little is clear, or the cards say more than there are, all of them get the same. The first ones get those that are
     * left over, to keep the sum right.
     */
    private fun shares(stars: Int?, shown: List<Int?>): List<Int> {
        if (stars == null) return shown.map { it ?: 0 }
        val all = stars.coerceIn(0, cards.size * MAX_CARD_STARS)
        val left = all - shown.sumOf { it ?: 0 }
        val unclear = shown.count { it == null }

        return when {
            unclear == 0 && left >= 0 -> shown.map { it ?: 0 }
            unclear == 1 && left in 0..MAX_CARD_STARS -> shown.map { it ?: left }
            else -> cards.indices.map { i -> all / cards.size + (if (i < all % cards.size) 1 else 0) }
        }
    }

    /** For when the stars may have changed since they were read */
    fun withoutStars() = SeenHand(cards.map { it.copy(stars = null) })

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
        val stars = card.stars?.takeIf { it > 0 }?.let { " ${it * 10}%" }.orEmpty()
        val code = card.code?.takeIf { it > 0 }?.let { " #$it" }.orEmpty()
        "$type${card.slot?.let { "(${it + 1})" } ?: "(?)"}$stars$code"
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
