package io.github.fate_grand_automata.scripts.contract

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.growth.openSkills
import io.github.fate_grand_automata.scripts.fgagent.party.PartyCosts
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** There is no answer, or one that breaks the contract. Nothing was tapped for it. */
class NoAnswerException(message: String, cause: Exception) : Exception(message, cause)

/**
 * The harness's side of the contract: what it gets here has passed all checks, everything else is a [NoAnswerException]. Only a
 * broken model has other exceptions, see [Models].
 *
 * It is no [Models] itself, so that nobody in the harness can use one without the checks by mistake.
 */
@ScriptScope
class CheckedModels @Inject constructor(private val models: Models) : AutoCloseable {
    fun prepare() = models.prepare()

    /** Before the first [act] of each battle */
    fun begin() = models.begin()

    /** A battle can't wait, so here a broken model is no answer either. */
    fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer = try {
        require(legal.isNotEmpty()) { "Nothing is legal" }

        models.act(state, legal).also { require(it.action in legal) { "${it.action} is not legal" } }
    } catch (e: Exception) {
        throw NoAnswerException("$e", e)
    }

    fun lookFor(question: PartyQuestion): FriendSearch = ask {
        models.lookFor(question).also {
            require(it.tabs.isNotEmpty() && SupportClass.None !in it.tabs && it.tabs.distinct() == it.tabs) {
                "There are no such tabs: ${it.tabs}"
            }
        }
    }

    fun party(question: PartyQuestion, costs: PartyCosts): PartyAnswer? = ask {
        val answer = models.party(question)
        if (answer == null) {
            require(question.canLookOn) { "Nobody was chosen, and there is nobody else" }
        } else {
            require(answer.friend in question.friends) { "${answer.friend} is not in the list" }
            if (answer.members.isNotEmpty()) {
                require(question.mayChange) { "This party is not to be changed" }
                check(answer.members, question.account, costs)
            }
        }

        answer
    }

    fun next(question: NextQuestion): NextAnswer = ask {
        models.next(question).also { require(question.allows(it.step)) { "${it.step} is not possible" } }
    }

    override fun close() = models.close()

    /** The party screen looks for exactly this level, and for a Craft Essence that is fully limit broken or not. */
    private fun check(members: List<PartyMember>, account: Account, costs: PartyCosts) {
        require(members.size in SIZES) { "${members.size} own servants" }
        require(members.distinctBy { it.servant }.size == members.size) { "Somebody is in it twice" }
        members.forEach { member ->
            require(account.servants.any { it.number == member.servant && it.level == member.level }) {
                "No.${member.servant} Lv.${member.level} is not there"
            }
        }
        members.filter { it.craftEssence != null }.groupBy { it.craftEssence }.forEach { (number, users) ->
            val own = account.craftEssences.find { it.number == number }
            val (full, others) = users.partition { it.isFull }
            require(own != null && full.size <= own.fullCopies && others.size <= own.copies - own.fullCopies) {
                "There are too few of Craft Essence $number"
            }
        }
        val limit = account.partyLimit ?: return
        val cost = costs.of(members)
        require(cost <= limit) { "It costs $cost of $limit" }
    }

    private fun NextQuestion.allows(step: NextStep): Boolean {
        // Anything else is not carried out, and means that nobody there is worth it
        if (banners != null) return step !is NextStep.Summon || step.banner in banners
        if (revival != null) return true
        fun owned(servant: Int) = account.servants.find { it.number == servant }
        val isLost = wonIn == null

        return when (step) {
            NextStep.Fight -> true

            // At its highest level it needs an ascension first
            is NextStep.RaiseLevel -> mayRaise && owned(step.servant)?.let { it.level < it.maxLevel } == true

            is NextStep.Ascend -> mayUseMaterials && owned(step.servant) != null

            is NextStep.RaiseSkill ->
                mayUseMaterials &&
                    owned(step.servant)?.let { step.skill in openSkills(it.skills, it.lockedSkills) } == true

            is NextStep.Farm -> isLost && (ahead == null || step.kind in ahead.dailies) &&
                if (step.kind == DailyQuest.Kind.Training) {
                    // The whole list is scrolled through for each of them
                    mayUseMaterials &&
                        step.classes.distinct() == step.classes &&
                        DailyQuest.CLASSES.containsAll(step.classes)
                } else {
                    mayRaise && step.classes.isEmpty()
                }

            is NextStep.Collect ->
                mayUseMaterials && ahead != null && step.quest in ahead.quests &&
                    step.times in 1..NextStep.Collect.MAX_TIMES

            is NextStep.Summon -> isLost && summon != null && step.banner == null

            is NextStep.GiveUp -> isLost

            NextStep.Revive -> false
        }
    }

    private inline fun <T> ask(question: () -> T): T = try {
        question()
    } catch (e: IllegalArgumentException) {
        throw NoAnswerException(e.message ?: "$e", e)
    }

    private companion object {
        /** The third one in the front line is the friend. */
        val SIZES = 2..5
    }
}
