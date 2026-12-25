package io.github.fate_grand_automata.scripts.fgagent.growth

import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest

/**
 * What the player allows after a lost battle.
 *
 * @param maxDefeats how many lost tries of one battle to go on from. 0 = none
 * @param mayRaise whether embers and QP may be used. Without that nobody is raised, and nothing is farmed for it either
 */
data class ComebackRules(val maxDefeats: Int, val mayRaise: Boolean)

/** What [Comeback] needs of the game. Every step ends where the next one can start. */
interface ComebackGame {
    /** Leaves the lost battle. Its AP is gone, and nothing else is taken. */
    fun withdraw()

    /** What Trismegistus says about this battle. @throws IllegalArgumentException if it can't say anything */
    fun advise(battle: String, losses: Int): GrowthAdvice

    /** Of the best card of this servant, as far as is known */
    fun level(servant: Int): Int

    /**
     * Uses embers and QP, and reads what has changed of the account.
     *
     * @return `false` if there is no such card in the game, so that nothing was used
     */
    fun raise(servant: Int, level: Int): Boolean

    /** Reads the whole list of servants. Only that counts the embers. */
    fun readServants()
    fun readQp()

    /** Opens the hardest daily quest up to this level, up to the choice of a support. @return `null` if there is none today */
    fun openDaily(kind: DailyQuest.Kind, level: Int): DailyQuest?

    /** To where the story goes on */
    fun toStory()

    fun log(text: String)
}

/**
 * Goes on with the story after a lost battle: withdraws, asks Trismegistus what to do, and raises or farms until it says to
 * fight. The party model then chooses the friend and the party anew, so a servant who was raised can take part.
 *
 * It never revives the party. This is `harness/story_run.py` in FGAgent, without the summons.
 *
 * The daily quests are played by the script, like every battle. So [prepare] can end with one of them open, and has to be
 * called again when that battle is over.
 */
class Comeback(private val rules: ComebackRules, private val game: ComebackGame) {
    /** Why it does not try again */
    enum class End {
        /** The screen of the defeat stays for the player. */
        Stays,

        /** Nothing that can be done now makes the battle easy enough. */
        TooHard,

        /** Raising somebody would help, but the player has not allowed it. */
        NotAllowed,

        /** Embers were used, but the level stays the same. */
        RaiseFailed,
        NoDailyQuest,
    }

    /** Lost tries of each battle */
    private val tries = mutableMapOf<String, Int>()

    /** The same, since somebody was raised */
    private val losses = mutableMapOf<String, Int>()

    /** What all of this is for. `null` while the story goes on */
    private var battle: String? = null

    /** What is being played instead of the story */
    private var farm: DailyQuest? = null

    /** Servants raised and quests farmed since the defeat */
    private var steps = 0

    /** Daily quests are only played below this level, because this one was lost. */
    private var tooHard = Int.MAX_VALUE

    /** Who should have been raised the last time, but was not */
    private var stuck: Int? = null

    val isUnderway get() = battle != null

    /** For the report */
    var defeats = 0
        private set
    var farmed = 0
        private set
    val raised = mutableListOf<Int>()

    /**
     * After a defeat, while its screen is still there.
     *
     * @param lost the battle of the story, `null` if it isn't known or can't be won by raising somebody
     */
    fun onDefeat(lost: String?): End? {
        farm?.let {
            game.log("The daily quest of level ${it.level} was lost")
            tooHard = it.level!!
            farm = null
            game.withdraw()
            return null
        }

        defeats++
        if (lost == null) return End.Stays
        val tried = tries[lost] ?: 0
        if (tried >= rules.maxDefeats) {
            game.log("Lost $lost, and that is enough: $tried of ${rules.maxDefeats} tries were used")
            return End.Stays
        }
        tries[lost] = tried + 1
        losses[lost] = (losses[lost] ?: 0) + 1
        game.log("Lost $lost, try ${tried + 1} of ${rules.maxDefeats}")
        // Not before it is clear that this leads on: afterwards the player can't revive the party any more
        game.advise(lost, losses.getValue(lost)).end()?.let { return it }
        game.withdraw()
        battle = lost
        steps = 0

        return null
    }

    /**
     * Gets ready for the next try, from a screen of the menus. Afterwards either the story goes on, or a daily quest is open.
     */
    fun prepare(): End? {
        val battle = battle ?: return null
        farm?.let(::onFarmed)
        while (steps < MAX_STEPS) {
            steps++
            val advice = game.advise(battle, losses[battle] ?: 0)
            advice.end()?.let { return it }
            if (!advice.isNext) return fight(advice)

            val servant = advice.servant
            game.log(
                "Before the next try: ${advice.action.key} ${servant?.let {
                    "No.$it Lv.${advice.level}"
                }.orEmpty()}",
            )
            if (servant != null) {
                raise(battle, servant, advice.level!!)?.let { return it }
            } else {
                return open(
                    if (advice.action ==
                        GrowthAction.FarmQp
                    ) {
                        DailyQuest.Kind.Qp
                    } else {
                        DailyQuest.Kind.Embers
                    },
                    advice.farmLevel,
                )
            }
        }
        game.log("$MAX_STEPS steps have not been enough for this battle")

        return End.TooHard
    }

    /** Whether this can be done, may be done and is worth it. Otherwise there is only the next try. */
    private val GrowthAdvice.isNext get() = isPossible && helps && rules.mayRaise

    /** For materials it isn't known here which training ground has them. */
    private val GrowthAdvice.isPossible
        get() = action != GrowthAction.Fight && action != GrowthAction.FarmMaterials && !isByHand

    /** Why it is no use to go on from here */
    private fun GrowthAdvice.end(): End? {
        if (action == GrowthAction.Fight || isNext || state.win >= RETRY_WIN) return null
        game.log(
            "Nothing leads on from here: expected chance to win ${state.percent}%, Trismegistus says ${action.key}",
        )

        return if (isPossible && helps) End.NotAllowed else End.TooHard
    }

    private val GrowthState.percent get() = (win * 100).toInt()

    private fun fight(advice: GrowthAdvice): End? {
        game.log("Trying again: expected chance to win ${advice.state.percent}%")
        battle = null
        game.toStory()

        return null
    }

    private fun raise(battle: String, servant: Int, level: Int): End? {
        val before = game.level(servant)
        val isDone = game.raise(servant, level)
        val after = game.level(servant)
        if (!isDone && after != before) {
            game.log("No.$servant was at level $after already, not $before")
            return null
        }
        if (after <= before) {
            game.log("No.$servant was to be raised, but is still at level $before")
            if (stuck == servant) return End.RaiseFailed
            // There may be fewer embers than was thought
            stuck = servant
            game.readServants()
            return null
        }
        stuck = null
        game.log("Raised No.$servant: level $before -> $after")
        raised += servant
        losses[battle] = 0

        return null
    }

    private fun open(kind: DailyQuest.Kind, hardest: Int): End? {
        val level = DailyQuest.LEVELS.lastOrNull { it <= hardest && it < tooHard } ?: return End.TooHard
        farm = game.openDaily(kind, level) ?: return End.NoDailyQuest
        game.log("Daily quest: ${kind.name} Lv.${farm?.level}")

        return null
    }

    /** Nobody sees the end of every battle, so all count that were not lost. */
    private fun onFarmed(quest: DailyQuest) {
        farm = null
        farmed++
        // Embers are cards in the list of servants
        if (quest.kind == DailyQuest.Kind.Embers) game.readServants() else game.readQp()
    }

    private companion object {
        /** A battle that is won at least this often is tried again even if nobody can be raised for it. */
        const val RETRY_WIN = 0.5
        const val MAX_STEPS = 12
    }
}
