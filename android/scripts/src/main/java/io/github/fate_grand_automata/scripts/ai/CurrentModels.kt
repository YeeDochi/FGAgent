package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.AiDecisionLoop
import io.github.fate_grand_automata.scripts.ai.laplace.PolicyInference
import io.github.fate_grand_automata.scripts.ai.laplace.index
import io.github.fate_grand_automata.scripts.ai.sheba.DeckLimit
import io.github.fate_grand_automata.scripts.ai.sheba.DeckNet
import io.github.fate_grand_automata.scripts.ai.sheba.DeckRoster
import io.github.fate_grand_automata.scripts.ai.sheba.StoryPlanner
import io.github.fate_grand_automata.scripts.ai.sheba.StoryWishes
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthDecider
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthNet
import io.github.fate_grand_automata.scripts.ai.trismegistus.NetAdviser
import io.github.fate_grand_automata.scripts.contract.BattleAnswer
import io.github.fate_grand_automata.scripts.contract.FriendSearch
import io.github.fate_grand_automata.scripts.contract.Models
import io.github.fate_grand_automata.scripts.contract.NextAnswer
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.PartyAnswer
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.SupporterChooser
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckFiles
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckGrowth
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckServant
import io.github.fate_grand_automata.scripts.fgagent.decks.Supporters
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/**
 * Where [CurrentModels] gets its nets from, see [NetFiles]. They can be replaced without a new app. The caller has to
 * close each of them.
 */
interface ModelFiles {
    /** Laplace, for the battles */
    fun openPolicy(): PolicyInference

    /** Sheba, for the parties */
    fun openDeckNet(): DeckNet

    /** Trismegistus, for what to do between the battles */
    fun openGrowthNet(): GrowthNet
}

/**
 * The models that come with the app. Nothing else knows that they are nets, or what those want to see.
 *
 * @param accounts only for what the game says about servants and Craft Essences. Whom somebody has is in the questions
 */
@ScriptScope
class CurrentModels @Inject constructor(
    private val nets: ModelFiles,
    private val files: AiFiles,
    private val decks: DeckFiles,
    private val accounts: AccountFiles,
) : Models {
    private var policy: PolicyInference? = null
    private val battle by lazy {
        AiDecisionLoop(files.tables, checkNotNull(policy) { "The models are not prepared" })
    }

    private val supporters by lazy { Supporters(decks.deckBook) }
    private val costs by lazy { PartyCosts(accounts.catalog) }

    /** The last ones, with the question that they are for. It takes a while to find them. */
    private var wishes: Pair<PartyQuestion, StoryWishes>? = null

    private val growth = GrowthDecider(NetAdviser(nets, files, decks, ::limit))

    /** The nets for parties and growth are opened again for each question. Here it only shows that they can be used. */
    override fun prepare() {
        files.tables.checkSize()
        nets.openDeckNet().close()
        nets.openGrowthNet().close()
        policy = nets.openPolicy()
    }

    override fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer {
        val excluded = BooleanArray(ActionMask56.SIZE) { true }
        val known = legal.filter(ActionMask56::knows)
        require(known.isNotEmpty()) { "The model knows none of these actions" }
        known.forEach { excluded[it.index] = false }
        val decision = battle.decide(state, excluded)

        return BattleAnswer(
            decision.action,
            note = "(%.0f%%, %.0f ms)".format(decision.confidence * 100, decision.latencyMs),
        )
    }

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
    private fun limit(question: PartyQuestion) = if (question.mayChange) limit(question.account) else null

    private fun limit(account: Account) =
        account.partyLimit?.let { DeckLimit(it) { servant, ce -> costs.of(servant.number, ce?.number) } }

    private fun nameOf(servant: Int) = accounts.catalog.servants[servant]?.name ?: "No.$servant"

    override fun next(question: NextQuestion): NextAnswer {
        // Nobody has taught them what one is worth
        require(question.revival == null) { "The models don't know yet when to go on with a lost battle" }

        return growth.next(question)
    }

    override fun close() {
        policy?.close()
    }

    private companion object {
        /**
         * To change the party takes most of a minute, so not even somebody who was just raised gets in for less than a
         * point.
         */
        const val KEEP_OUTDATED_WITHIN = .01
    }
}
