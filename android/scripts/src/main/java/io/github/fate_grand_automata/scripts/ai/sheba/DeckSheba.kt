package io.github.fate_grand_automata.scripts.ai.sheba

import io.github.fate_grand_automata.scripts.ai.AiModel
import io.github.fate_grand_automata.scripts.ai.ModelFiles
import io.github.fate_grand_automata.scripts.ai.ModelFormat
import io.github.fate_grand_automata.scripts.ai.ModelParts
import io.github.fate_grand_automata.scripts.ai.PartyModel
import io.github.fate_grand_automata.scripts.contract.FriendSearch
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.SupporterChooser
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.decks.Supporters
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts

/**
 * What a party of an account may cost
 *
 * @param accounts for what each servant and Craft Essence costs
 */
class DeckLimits(private val accounts: AccountFiles) {
    private val costs by lazy { PartyCosts(accounts.catalog) }

    /** `null` if the limit isn't known */
    fun of(account: Account) =
        account.partyLimit?.let { DeckLimit(it) { servant, ce -> costs.of(servant.number, ce?.number) } }
}

/**
 * Sheba as a [DeckNet], which rates one party after the other. The parties to rate come from [StoryPlanner].
 *
 * @param accounts only for what the game says about servants and Craft Essences. Whom somebody has is in the questions
 */
class DeckSheba(private val nets: ModelFiles, private val decks: DeckFiles, private val accounts: AccountFiles) :
    PartyModel {
    private val supporters by lazy { Supporters(decks.deckBook) }
    private val limits = DeckLimits(accounts)

    /** The last ones, with the question that they are for. It takes a while to find them. */
    private var wishes: Pair<PartyQuestion, StoryWishes>? = null

    /** It is opened again for each question. Here it only shows that it can be used. */
    override fun prepare() = nets.openDeckNet().close()

    override fun lookFor(question: PartyQuestion): FriendSearch {
        val battle = question.battle
        if (battle == null) {
            val leader = leader(question)
            val card = leader.np.card
            val names = supporters.of(card).take(3).joinToString(transform = ::nameOf)

            return FriendSearch(
                SupporterChooser(card, supporters).tabs(question.goodClasses),
                listOf("Looking for a supporter for the $card Noble Phantasm of ${nameOf(leader.number)}: $names"),
            )
        }
        val wishes = wishes(question, battle)

        return FriendSearch(
            listOf(SupportClass.All) + wishes.tabs(question.goodClasses),
            listOf(wishes.text(::nameOf)),
        )
    }

    override fun party(question: PartyQuestion): PartyAnswer? {
        val battle = question.battle ?: return supporter(question)
        val party = withPlanner(question, battle) {
            plan(
                DeckRoster.of(question.account, decks.deckBook),
                battle,
                question.friends,
                limit(question),
                current(question),
                isFixed = !question.mayChange,
                raised = question.account.raised,
            )
        }
        if (question.canLookOn && !wishes(question, battle).isNear(party)) return null

        return PartyAnswer(
            party.friend,
            if (question.mayChange) party.members else emptyList(),
            party.forecast.win,
            party.before?.win,
            party.reasons(::nameOf),
        )
    }

    /** For a battle that nothing is known about, only the friend can be chosen. */
    private fun supporter(question: PartyQuestion): PartyAnswer? {
        val chooser = SupporterChooser(leader(question).np.card, supporters)
        if (question.canLookOn) return chooser.chooseAtOnce(question.friends)?.let { PartyAnswer(it) }

        return PartyAnswer(requireNotNull(chooser.choose(question.friends)) { "None of the friends is a supporter" })
    }

    /** @throws IllegalArgumentException if there is nobody strong in the front line */
    private fun leader(question: PartyQuestion): DeckServant {
        val levels = question.account.servants.associate { it.number to it.level }
        val front = question.current?.run { members.take(front).map { it.servant } }.orEmpty()

        return requireNotNull(
            (front - supporters.numbers)
                .filter { (levels[it] ?: 0) >= SupporterChooser.RAISED }
                .mapNotNull { decks.deckBook.servant(it, DeckGrowth(levels.getValue(it))) }
                .filter { it.np.deals }
                .maxByOrNull { it.atk },
        ) { "Nobody in the front line is strong enough to look for a supporter" }
    }

    /** @throws IllegalArgumentException if there is no party for this battle */
    private fun wishes(question: PartyQuestion, battle: DeckQuest): StoryWishes {
        val key = question.copy(goodClasses = emptyList(), friends = emptyList(), canLookOn = false)
        wishes?.let { (asked, known) -> if (asked == key) return known }
        val servants = decks.deckBook.servants(rarity = 5).filter { it in accounts.catalog.servants }

        return withPlanner(question, battle) {
            wishes(
                DeckRoster.of(question.account, decks.deckBook),
                battle,
                servants,
                limit(question),
                current(question),
                isFixed = !question.mayChange,
            )
        }.also { wishes = key to it }
    }

    private fun <T> withPlanner(question: PartyQuestion, battle: DeckQuest, choose: StoryPlanner.() -> T) =
        nets.openDeckNet().use {
            val isStory = decks.deckStories.battle(battle.key) != null
            val first = if (isStory) emptySet() else supporters.numbers

            if (question.account.isPartyOutdated) {
                StoryPlanner(decks.deckBook, it, KEEP_OUTDATED_WITHIN, KEEP_OUTDATED_WITHIN, first).choose()
            } else {
                StoryPlanner(decks.deckBook, it, supporters = first).choose()
            }
        }

    /** Where the party has lost, the best one goes. But if it can't be changed, it goes again. */
    private fun current(question: PartyQuestion) =
        if (question.wasLost && question.mayChange) emptyList() else question.current?.members.orEmpty()

    /** A party that nobody can change does not cost too much. */
    private fun limit(question: PartyQuestion) = if (question.mayChange) limits.of(question.account) else null

    private fun nameOf(servant: Int) = accounts.catalog.servants[servant]?.name ?: "No.$servant"

    companion object Format : ModelFormat {
        /**
         * To change the party takes most of a minute, so not even somebody who was just raised gets in for less than a
         * point.
         */
        private const val KEEP_OUTDATED_WITHIN = .01

        override val kind get() = AiModel.Parties

        override fun open(model: ByteArray) = DeckNet(model)

        override fun check(files: ModelFiles) = files.openDeckNet().use {
            it.rate(listOf(FloatArray(DeckEncoder.SIZE)))
            Unit
        }

        override fun slot(parts: ModelParts) = DeckSheba(parts.nets, parts.decks, parts.accounts)
    }
}
