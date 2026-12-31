package io.github.fate_grand_automata.scripts.contract

import io.github.fate_grand_automata.scripts.ai.AiAction
import io.github.fate_grand_automata.scripts.ai.AiBattleState
import io.github.fate_grand_automata.scripts.enums.SupportClass
import io.github.fate_grand_automata.scripts.fgagent.FarmQuest
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.SummonKind
import io.github.fate_grand_automata.scripts.fgagent.decks.DeckQuest
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.github.fate_grand_automata.scripts.fgagent.party.PartyMember
import io.github.fate_grand_automata.scripts.fgagent.party.SeenParty

/**
 * Everything that decides, see `docs/HARNESS_MODEL_CONTRACT.md`. The harness can't see how many models there are, or how they do
 * it, and only talks to them through [CheckedModels].
 *
 * One for each run. The answer comes from the question alone: whatever is remembered only makes it quicker or steadier. Only [act]
 * may also go by what it was asked since [begin].
 *
 * An [IllegalArgumentException] means that there is no answer, and its message goes to the log. Any other exception means that a
 * model is broken. That ends the run, except in [act], where the battle goes on without it.
 */
interface Models : AutoCloseable {
    /** Before anything is tapped. Throws if a model can't be used, with a message for the player */
    fun prepare() {}

    /**
     * The next [act] is about another battle, so nothing that was remembered of the last one counts any more. It may be under way
     * already. A battle that goes on after a [Revival] is still the same one, but one that goes on after the game has restarted
     * begins again.
     */
    fun begin() {}

    /**
     * What now?
     *
     * @param legal what the game accepts, never empty. The answer is one of these. Before the card screen is open, a card or Noble
     * Phantasm only means to go on to the cards
     */
    fun act(state: AiBattleState, legal: List<AiAction>): BattleAnswer

    /** Who fights, first part: where to look for a friend. [PartyQuestion.friends] is empty. */
    fun lookFor(question: PartyQuestion): FriendSearch

    /**
     * Who fights? It builds the party itself from [PartyQuestion.account].
     *
     * @return `null` = none of these friends is good enough, look on. Only if [PartyQuestion.canLookOn]
     */
    fun party(question: PartyQuestion): PartyAnswer?

    /** What next? One step, then it is asked again */
    fun next(question: NextQuestion): NextAnswer

    override fun close() {}
}

/** @param note for the log, e.g. "(87%, 3 ms)" */
class BattleAnswer(val action: AiAction, val note: String = "")

/**
 * @param account with the limit of the cost as the game has shown it last
 * @param battle `null` = nothing is known about the enemies
 * @param current the own servants who go if nobody changes them. `null` = nobody knows
 * @param mayChange `false` = only the friend is asked for
 * @param wasLost whether this battle was lost in this run
 * @param goodClasses which the game marks as good against the enemies
 * @param friends never empty in [Models.party]. While [canLookOn], those who are new in view, and in the end all who were seen
 */
data class PartyQuestion(
    val account: Account,
    val battle: DeckQuest?,
    val current: SeenParty?,
    val mayChange: Boolean,
    val wasLost: Boolean,
    val goodClasses: List<SupportClass> = emptyList(),
    val friends: List<StoryFriend> = emptyList(),
    val canLookOn: Boolean = false,
)

/** @param tabs of the support list, in the order in which to look through them. @param notes for the log */
class FriendSearch(val tabs: List<SupportClass>, val notes: List<String> = emptyList())

/**
 * @param friend one of [PartyQuestion.friends]
 * @param members the own servants, two for the front line first, each with the level that [PartyQuestion.account] has. One of them
 * may be the same servant as the friend. Empty = the party stays as it is
 * @param win how likely that is, 0 to 1, and [winNow] with [PartyQuestion.current]. Only shown to the player, and never needed
 * @param notes for the log
 */
class PartyAnswer(
    val friend: StoryFriend,
    val members: List<PartyMember> = emptyList(),
    val win: Float? = null,
    val winNow: Float? = null,
    val notes: List<String> = emptyList(),
)

/**
 * @param battle the one that was lost, or the one that was just won, as a sample of those to come
 * @param wonIn how many turns that took, `null` = it was lost. After a win only raising is possible
 * @param losses of this battle since somebody was raised or summoned
 * @param wasLost whether it was lost at all in this run
 * @param friends who was in the support list the last time. Empty = nobody knows
 * @param mayRaise whether embers and QP may be used for levels, and farmed
 * @param mayUseMaterials the same for ascensions and skills
 * @param summon what comes next in the order of the player, `null` = nothing is allowed or left
 * @param banners whom each of them picks up. The screen for [summon] is open then, and that is Saint Quartz: every step but
 * [NextStep.Summon] means that none of them is worth it, and is not carried out. `null` = it is not open
 * @param ahead nothing was lost or won: servants are raised for [battle] before it is tried, with what can be farmed for that. Then
 * [NextStep.Fight] means that nothing more can be done for it
 * @param revival the screen of the defeat is there, and the battle can go on: every step but [NextStep.Revive] means that it
 * is not worth it, and is not carried out. `null` = that is not possible, or the player has not allowed it
 * @param defeats of this battle in this run. Unlike [losses], they stay when somebody was raised or summoned
 * @param upcoming the battles of the main story after [battle], in order, up to the last one that is known. That is what somebody who is
 * raised now is for. Empty = [battle] is the last one, or not in the story
 */
data class NextQuestion(
    val account: Account,
    val battle: DeckQuest,
    val wonIn: Int?,
    val losses: Int,
    val wasLost: Boolean,
    val friends: List<StoryFriend>,
    val mayRaise: Boolean,
    val mayUseMaterials: Boolean,
    val summon: SummonKind? = null,
    val banners: List<List<Int>>? = null,
    val ahead: Ahead? = null,
    val revival: Revival? = null,
    val defeats: Int = 0,
    val upcoming: List<DeckQuest> = emptyList(),
)

/**
 * One Spirit Vein Stone brings the whole party back with full HP and NP. The enemies stay as they are.
 *
 * @param left how many of them the player still allows in this run, this one included
 * @param state of the battle, as it was when the last cards were to be chosen. `null` if nobody has seen it
 */
data class Revival(val left: Int, val state: AiBattleState?)

/**
 * What can be farmed to raise somebody ahead. What was lost or is not there now is left out.
 *
 * @param quests with what they drop
 * @param dailies the daily quests for embers and QP
 */
data class Ahead(val quests: List<FarmQuest>, val dailies: Set<DailyQuest.Kind>)

/**
 * @param notes for the log, whatever becomes of the [step]
 * @param note the same about the [step] itself, only for when it is carried out. After a defeat it is asked for twice: before
 * withdrawing and again in the menus
 */
class NextAnswer(val step: NextStep, val notes: List<String> = emptyList(), val note: String = "")

/** Servants are collection numbers. */
sealed interface NextStep {
    /** Nothing more to do before the next battle */
    data object Fight : NextStep

    /** Embers, as many as are there and fit. Only below the highest level that it can get to now */
    data class RaiseLevel(val servant: Int) : NextStep

    data class Ascend(val servant: Int) : NextStep

    /** By one level, up to 9. @param skill from 1, not a locked one */
    data class RaiseSkill(val servant: Int, val skill: Int) : NextStep

    /** @param maxLevel of the daily quest. @param classes of training grounds, the best first, see [DailyQuest.CLASSES] */
    data class Farm(val kind: DailyQuest.Kind, val maxLevel: Int, val classes: List<String> = emptyList()) : NextStep

    /** For materials, only with [NextQuestion.ahead]. @param quest one of [Ahead.quests]. @param times how often, up to [MAX_TIMES] */
    data class Collect(val quest: FarmQuest, val times: Int) : NextStep {
        companion object {
            const val MAX_TIMES = 10
        }
    }

    /** With [NextQuestion.summon]. @param banner one of [NextQuestion.banners], `null` as long as those are */
    data class Summon(val banner: List<Int>? = null) : NextStep

    /** Goes on with the battle that was lost, for one Spirit Vein Stone. Only with [NextQuestion.revival] */
    data object Revive : NextStep

    /** @param isForbidden something would help, but the player has not allowed it */
    data class GiveUp(val isForbidden: Boolean) : NextStep
}
